"""SQLite checks API/persistence wiring only; it does not verify PostgreSQL locking/triggers."""
import io
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import create_app
from app.agents.api import authorize
from app.arena.models import CompetitionRecord, CompetitionSubmissionRecord
from app.database import Base, get_db
from app.evaluation.models import EvaluationRecord
from app.models import EvidenceSnapshot
from test_evaluation import fixture


@compiles(JSONB, "sqlite")
def sqlite_json(type_, compiler, **kwargs):
    return "JSON"


@pytest.mark.asyncio
async def test_evaluation_persistence_idempotency_leaderboard_and_commitment(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    c, snapshots, submissions = fixture()
    cid = uuid4()
    async with sessions() as db:
        # Hold the identity objects so SQLite's lack of timezone-aware timestamps doesn't
        # alter this UTC fixture; production uses PostgreSQL timestamptz.
        evidence = EvidenceSnapshot(**vars(next(iter(snapshots.values()))))
        competition = CompetitionRecord(competition_id=cid, challenge_id=c.challenge_id,
            challenge_public=c.model_dump(mode="json"), evidence_snapshot_ids=list(snapshots),
            participant_ids=["knight", "bishop"], configuration={"per_agent_token_budget": 1000},
            configuration_version="1.0", status="AWAITING_EVALUATION", integrity_sha256="a"*64,
            idempotency_key="offline-fixture")
        db.add_all([evidence, competition])
        for s in submissions:
            db.add(CompetitionSubmissionRecord(competition_id=cid, version=1, **s))
        await db.commit()
        app = create_app()
        async def session_override():
            yield db
        async def authorized():
            pass
        app.dependency_overrides[get_db] = session_override
        app.dependency_overrides[authorize] = authorized
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            request = {"snapshot_id": str(evidence.id), "template_id": "price-return-v1",
                       "idempotency_key": "arena-snapshot-fixture"}
            created = await client.post("/api/v1/competitions/from-snapshot", json=request)
            assert created.status_code == 201, created.text
            assert "reference_answer" not in created.json()
            again = await client.post("/api/v1/competitions/from-snapshot", json=request)
            assert again.json()["competition_id"] == created.json()["competition_id"]
            result = await client.post(f"/api/v1/competitions/{cid}/evaluate")
            assert result.status_code == 200, result.text
            assert competition.status == "COMPLETED"
            assert (await client.post(f"/api/v1/competitions/{cid}/evaluate")).json() == result.json()
            assert (await client.get(f"/api/v1/competitions/{cid}/evaluation")).json() == result.json()
            payload = (await client.get(f"/api/v1/competitions/{cid}/attestation-payload")).json()
            assert payload["result_sha256"] == result.json()["result_sha256"]
            assert payload["network"] == "devnet"
            from app.evaluation.attestations import AttestationRecord
            from app.integrations.solana import build_transaction
            from solders.keypair import Keypair
            from solders.hash import Hash
            counters = {"prepare": 0, "broadcast": 0}
            class OfflineSolana:
                def __init__(self, settings): pass
                async def prepare(self, p):
                    counters["prepare"] += 1
                    signer = Keypair()
                    encoded, signature = build_transaction(p, signer, str(Hash.default()))
                    return {"signed_transaction": encoded, "signature": signature, "signer": str(signer.pubkey()),
                            "last_valid_block_height": 100}
                async def verify(self, row):
                    return {"slot": 42, "commitment": "finalized"} if counters["broadcast"] else None
                async def rpc(self, method, params): return 1
                async def broadcast(self, row):
                    # Observe the committed transaction through another session before a send.
                    async with sessions() as observer:
                        saved = await observer.get(AttestationRecord, cid)
                        assert saved.signature == row.signature
                    counters["broadcast"] += 1
                async def close(self): pass
            monkeypatch.setattr("app.evaluation.attestations.SolanaClient", OfflineSolana)
            pending = await client.post(f"/api/v1/competitions/{cid}/attestation")
            assert pending.status_code == 200, pending.text
            assert pending.json()["status"] == "submitted"
            finalized = await client.post(f"/api/v1/competitions/{cid}/attestation")
            assert finalized.json()["status"] == "finalized"
            assert finalized.json()["signature"] == pending.json()["signature"]
            assert counters == {"prepare": 1, "broadcast": 1}
            verified = await client.get(f"/api/v1/competitions/{cid}/attestation/verify")
            assert verified.json()["currently_verified"] is True
            assert "reference_answer" not in result.text
            board = (await client.get("/api/v1/leaderboard")).json()
            assert len(board) == 2 and all(row["rank"] == 1 for row in board)
            assert (await client.get(f"/api/v1/competitions/{uuid4()}/evaluation")).status_code == 404
        saved = await db.get(EvaluationRecord, cid)
        saved.report = {**saved.report, "winner_ids": ["forged"]}
        await db.commit()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get(f"/api/v1/competitions/{cid}/evaluation")).status_code == 409
    await engine.dispose()


@pytest.mark.asyncio
async def test_new_routes_require_authorization_before_db_access():
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        cid = uuid4()
        for path in ["leaderboard", f"competitions/{cid}/evaluation", f"competitions/{cid}/attestation"]:
            assert (await client.get("/api/v1/" + path)).status_code in {401, 503}
        assert (await client.post(f"/api/v1/competitions/{cid}/evaluate")).status_code in {401, 503}
        assert (await client.post(f"/api/v1/competitions/{cid}/attestation")).status_code in {401, 503}


def test_complete_migration_chain_renders_postgres_sql():
    buffer = io.StringIO()
    config = Config("alembic.ini", output_buffer=buffer)
    command.upgrade(config, "head", sql=True)
    sql = buffer.getvalue()
    assert "CREATE TABLE competition_evaluations" in sql
    assert "CREATE TABLE solana_attestations" in sql
    assert "CREATE TRIGGER submission_immutable" in sql
    assert "attestation_commitment_immutable" in sql
