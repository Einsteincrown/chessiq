from datetime import UTC, datetime
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import Cache
from app.coingecko import CoinGeckoClient
from app.config import get_settings
from app.database import engine, get_db
from app.evidence import EvidenceService
from app.exceptions import SnapshotNotFound, UpstreamError
from app.logging_config import configure_logging
from app.schemas import Coin, HistoryResponse, SnapshotCreate, SnapshotOut, VerifyOut
from app.agents.api import router as agents_router
from app.arena.api import router as competitions_router, stream_router as competition_stream_router
from app.arena.api import catalog_router
from app.arena import models as competition_models  # noqa: F401
from app.evaluation.api import router as evaluation_router
from app.evaluation.attestations import router as attestation_router

settings = get_settings()
configure_logging(settings.log_level)
log = structlog.get_logger(__name__)
api = APIRouter(prefix=settings.api_v1_prefix)


def get_cache(request: Request) -> Cache:
    return request.app.state.cache


def get_client(request: Request) -> CoinGeckoClient:
    return request.app.state.coingecko


@api.get("/market/coins", response_model=list[Coin], summary="List coins with current market metadata")
async def list_coins(vs_currency: str = Query("usd", min_length=2, max_length=20),
                     per_page: int = Query(100, ge=1, le=250), page: int = Query(1, ge=1),
                     category: str | None = Query(None, max_length=100), client: CoinGeckoClient = Depends(get_client)):
    return await client.list_coins(vs_currency, per_page, page, category)


@api.get("/market/coins/{coin_id}", summary="Get coin metadata and current market data")
async def get_coin(coin_id: str, client: CoinGeckoClient = Depends(get_client)):
    try:
        return await client.get_coin(coin_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@api.get("/market/coins/{coin_id}/history", response_model=HistoryResponse,
         summary="Get historical price, market cap, and volume")
async def get_history(coin_id: str, from_date: datetime = Query(..., description="ISO 8601 timestamp with timezone"),
                      to_date: datetime = Query(..., description="ISO 8601 timestamp with timezone"),
                      vs_currency: str = Query("usd", min_length=2, max_length=20),
                      client: CoinGeckoClient = Depends(get_client)):
    try:
        history, _ = await client.history(coin_id, vs_currency, from_date, to_date)
        return history
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@api.post("/evidence/snapshots", response_model=SnapshotOut, status_code=201,
          summary="Create an immutable evidence snapshot")
async def create_snapshot(body: SnapshotCreate, db: AsyncSession = Depends(get_db), client: CoinGeckoClient = Depends(get_client)):
    try:
        return await EvidenceService(db, client).create(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@api.get("/evidence/snapshots/{snapshot_id}", response_model=SnapshotOut, summary="Retrieve an evidence snapshot")
async def get_snapshot(snapshot_id: UUID, db: AsyncSession = Depends(get_db), client: CoinGeckoClient = Depends(get_client)):
    try:
        return await EvidenceService(db, client).get(snapshot_id)
    except SnapshotNotFound as exc:
        raise HTTPException(404, "Evidence snapshot not found") from exc


@api.get("/evidence/snapshots/{snapshot_id}/verify", response_model=VerifyOut,
         summary="Verify an evidence snapshot integrity hash")
async def verify_snapshot(snapshot_id: UUID, db: AsyncSession = Depends(get_db), client: CoinGeckoClient = Depends(get_client)):
    try:
        valid, expected, actual = await EvidenceService(db, client).verify(snapshot_id)
        return VerifyOut(snapshot_id=snapshot_id, valid=valid, expected_sha256=expected, actual_sha256=actual)
    except SnapshotNotFound as exc:
        raise HTTPException(404, "Evidence snapshot not found") from exc


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name, version="0.1.0", description="CoinGecko market data and reproducible evidence API")
    app.state.cache = Cache()
    app.state.coingecko = CoinGeckoClient(cache=app.state.cache)
    app.include_router(api)
    app.include_router(agents_router, prefix=settings.api_v1_prefix)
    app.include_router(evaluation_router, prefix=settings.api_v1_prefix)
    app.include_router(attestation_router, prefix=settings.api_v1_prefix)
    app.include_router(competitions_router, prefix=settings.api_v1_prefix)
    app.include_router(catalog_router, prefix=settings.api_v1_prefix)
    app.include_router(competition_stream_router, prefix=f"{settings.api_v1_prefix}/competitions")

    @app.on_event("startup")
    async def recover_agent_runs():
        from app.agents.runtime import runtime as agent_runtime
        await agent_runtime.recover_pending()
        from app.arena.service import runtime as competition_runtime
        await competition_runtime.recover_pending()

    @app.exception_handler(UpstreamError)
    async def upstream_error_handler(request: Request, exc: UpstreamError):
        log.error("upstream_error", method=request.method, path=request.url.path, message=exc.message, status=exc.status_code)
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "upstream": "coingecko"}, headers=headers)

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        log.exception("unhandled_exception", method=request.method, path=request.url.path, error=str(exc))
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    @app.get("/health", tags=["operations"], summary="Liveness probe")
    async def health():
        return {"status": "ok", "timestamp": datetime.now(UTC)}

    @app.get("/ready", tags=["operations"], summary="Readiness probe for database and cache")
    async def ready():
        checks = {"database": False, "redis": False}
        try:
            async with engine.connect() as connection:
                await connection.exec_driver_sql("SELECT 1")
            checks["database"] = True
        except Exception:
            log.exception("readiness_database_failed")
        try:
            checks["redis"] = await app.state.cache.ping()
        except Exception:
            log.exception("readiness_redis_failed")
        status = 200 if all(checks.values()) else 503
        return JSONResponse(status_code=status, content={"status": "ready" if status == 200 else "not_ready", "checks": checks})

    @app.on_event("shutdown")
    async def shutdown():
        from app.agents.runtime import runtime as agent_runtime
        from app.arena.service import runtime as competition_runtime
        for competition_id in list(competition_runtime.tasks):
            await competition_runtime.cancel(competition_id)
        await agent_runtime.stop_all()
        await app.state.coingecko.close()
        await app.state.cache.close()
        await engine.dispose()

    return app


app = create_app()
