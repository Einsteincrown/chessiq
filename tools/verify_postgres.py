"""Live PostgreSQL integration against the isolated local fixture cluster only.

Uses synthetic research fixtures, never live AI/provider data or blockchain receipts.
Creates a fresh database; preserves it for inspection. Does not access configured production DB.
"""
import asyncio
import os
from datetime import UTC, datetime
from uuid import uuid4

import asyncpg

DATABASE = "chessiq_verify_" + uuid4().hex[:12]
URL = f"postgresql+asyncpg://chessiq_test@127.0.0.1:55432/{DATABASE}"
os.environ["DATABASE_URL"] = URL


async def create_database():
    connection = await asyncpg.connect(host="127.0.0.1", port=55432, user="chessiq_test", database="postgres")
    # DATABASE is generated exclusively from a fixed prefix and UUID hex.
    await connection.execute(f'CREATE DATABASE "{DATABASE}"')
    await connection.close()


async def verify():
    from sqlalchemy import select, text
    from sqlalchemy.exc import DBAPIError
    from app.database import SessionLocal, engine
    from app.evidence import EvidenceService
    from app.schemas import HistoryResponse, SnapshotCreate
    from app.challenges.models import ChallengeGenerationConfig
    from app.challenges.service import ChallengeGenerationService
    from app.arena.api import create_competition
    from app.arena.schemas import CompetitionCreate
    from app.arena.models import CompetitionRecord, CompetitionSubmissionRecord
    from app.evaluation.api import evaluate_competition, attestation_payload
    from app.evaluation.attestations import AttestationRecord
    from app.evaluation.engine import digest
    from app.integrations.solana import build_transaction
    from solders.keypair import Keypair
    from solders.hash import Hash

    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC)
    points = [{"timestamp": start, "value": 100}, {"timestamp": end, "value": 120}]
    class FixtureData:
        async def history(self, *args):
            return HistoryResponse(coin_id="solana", vs_currency="usd", from_date=start, to_date=end,
                prices=points, market_caps=points, total_volumes=points), {"fixture": "synthetic integration data"}

    async with SessionLocal() as db:
        snapshot = await EvidenceService(db, FixtureData()).create(SnapshotCreate(
            coin_id="solana", from_date=start, to_date=end))
        assert (await EvidenceService(db, FixtureData()).verify(snapshot.id))[0]
        challenge = ChallengeGenerationService().generate([snapshot], ChallengeGenerationConfig(
            seed=42, template_ids=["price-return-v1"], start_at=end))[0]
        created = await create_competition(CompetitionCreate(challenge=challenge,
            evidence_snapshot_ids=[snapshot.id], idempotency_key="postgres-fixture"), db)
        cid = created.competition_id
        row = await db.get(CompetitionRecord, cid)
        row.status = "AWAITING_EVALUATION"
        for agent in row.participant_ids:
            payload = {"final_answer": {"start_price": 100, "end_price": 120, "price_return_pct": 20},
                "claims": [{"claim_id": str(uuid4()), "value": {"field": "price_return_pct", "value": 20},
                            "evidence_reference_ids": ["ref"]}],
                "evidence_references": [{"reference_id": "ref", "snapshot_id": str(snapshot.id),
                    "snapshot_sha256": snapshot.sha256, "metric": "prices",
                    "observation_timestamps": [start.isoformat(), end.isoformat()]}],
                "execution_statistics": {agent: 500}}
            for kind in ("initial", "final"):
                db.add(CompetitionSubmissionRecord(competition_id=cid, agent_id=agent, submission_type=kind,
                    version=1, payload=payload, locked=True, integrity_sha256=digest(payload)))
        await db.commit()
    # Concurrent evaluators on independent connections must return a single identical report.
    async def score():
        async with SessionLocal() as db:
            return await evaluate_competition(cid, db)
    first, second = await asyncio.gather(score(), score())
    assert first["result_sha256"] == second["result_sha256"]
    assert len(first["report"]["winner_ids"]) == 3
    assert "reference_answer" not in str(first)
    async with SessionLocal() as db:
        payload = await attestation_payload(cid, db)
        signer = Keypair()
        encoded, signature = build_transaction(payload, signer, str(Hash.default()))
        db.add(AttestationRecord(competition_id=cid, payload=payload, signature=signature,
            signer=str(signer.pubkey()), signed_transaction=encoded, last_valid_block_height=10, status="prepared"))
        await db.commit()
        submission = await db.scalar(select(CompetitionSubmissionRecord).where(
            CompetitionSubmissionRecord.competition_id == cid))
        submission_id = submission.submission_id
    failures = 0
    checks = [
        ("UPDATE evidence_snapshots SET sha256 = :value WHERE id = :id", snapshot.id, "a"*64),
        ("DELETE FROM evidence_snapshots WHERE id = :id", snapshot.id, ""),
        ("UPDATE competition_submissions SET payload = '{}'::jsonb WHERE submission_id = :id", submission_id, ""),
        ("DELETE FROM competition_submissions WHERE submission_id = :id", submission_id, ""),
        ("UPDATE competition_evaluations SET result_sha256 = :value WHERE competition_id = :id", cid, "b"*64),
        ("DELETE FROM competition_evaluations WHERE competition_id = :id", cid, ""),
        ("UPDATE solana_attestations SET signer = :value WHERE competition_id = :id", cid, "forged"),
        ("DELETE FROM solana_attestations WHERE competition_id = :id", cid, ""),
    ]
    for sql, identifier, value in checks:
        async with SessionLocal() as db:
            try:
                await db.execute(text(sql), {"id": identifier, "value": value})
                await db.commit()
            except DBAPIError:
                await db.rollback()
                failures += 1
    assert failures == len(checks), "an immutable record accepted mutation"
    async with SessionLocal() as db:
        await db.execute(text("UPDATE solana_attestations SET status = 'finalized' WHERE competition_id = :id"), {"id": cid})
        await db.commit()
    async with SessionLocal() as db:
        try:
            await db.execute(text("UPDATE solana_attestations SET status = 'submitted' WHERE competition_id = :id"), {"id": cid})
            await db.commit()
        except DBAPIError:
            await db.rollback()
        else:
            raise AssertionError("finalized attestation status was downgraded")
    await engine.dispose()
    print("PASS: migrations 0001–0005, evidence creation/hash, persisted evaluation, concurrent idempotency,")
    print("three-way tie, private-answer exclusion, 8 mutation/deletion guards, finalized-status guard.")
    print("Isolated fixture database retained: " + DATABASE)


if __name__ == "__main__":
    asyncio.run(create_database())
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config("alembic.ini"), "head")
    asyncio.run(verify())
