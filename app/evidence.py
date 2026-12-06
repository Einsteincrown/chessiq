from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.coingecko import CoinGeckoClient, _canonical
from app.exceptions import SnapshotNotFound
from app.models import EvidenceSnapshot
from app.schemas import SnapshotCreate, SnapshotOut


def snapshot_payload(snapshot: EvidenceSnapshot | SnapshotOut) -> dict:
    return {"id": str(snapshot.id), "provider": snapshot.provider, "source_endpoint": snapshot.source_endpoint,
            "request_parameters": snapshot.request_parameters, "asset_identifiers": snapshot.asset_identifiers,
            "range_start": snapshot.range_start.astimezone(UTC).isoformat(),
            "range_end": snapshot.range_end.astimezone(UTC).isoformat(),
            "retrieved_at": snapshot.retrieved_at.astimezone(UTC).isoformat(),
            "raw_response": snapshot.raw_response, "normalized_dataset": snapshot.normalized_dataset,
            "schema_version": snapshot.schema_version}


class EvidenceService:
    def __init__(self, db: AsyncSession, client: CoinGeckoClient):
        self.db, self.client = db, client

    async def create(self, request: SnapshotCreate) -> EvidenceSnapshot:
        history, raw = await self.client.history(request.coin_id, request.vs_currency, request.from_date, request.to_date)
        snapshot = EvidenceSnapshot(id=uuid4(), provider="coingecko", source_endpoint=f"/coins/{request.coin_id}/market_chart/range",
            request_parameters={"vs_currency": request.vs_currency.lower(), "from": int(history.from_date.timestamp()),
                                "to": int(history.to_date.timestamp())},
            asset_identifiers=[request.coin_id], range_start=history.from_date, range_end=history.to_date,
            retrieved_at=datetime.now(UTC), raw_response=raw, normalized_dataset=history.model_dump(mode="json"),
            schema_version="1.0")
        snapshot.sha256 = "0" * 64
        snapshot.sha256 = __import__("hashlib").sha256(_canonical(snapshot_payload(snapshot))).hexdigest()
        self.db.add(snapshot)
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raise
        await self.db.refresh(snapshot)
        return snapshot

    async def get(self, snapshot_id: UUID) -> EvidenceSnapshot:
        snapshot = await self.db.scalar(select(EvidenceSnapshot).where(EvidenceSnapshot.id == snapshot_id))
        if snapshot is None:
            raise SnapshotNotFound(str(snapshot_id))
        return snapshot

    async def verify(self, snapshot_id: UUID) -> tuple[bool, str, str]:
        snapshot = await self.get(snapshot_id)
        actual = __import__("hashlib").sha256(_canonical(snapshot_payload(snapshot))).hexdigest()
        return actual == snapshot.sha256, snapshot.sha256, actual
