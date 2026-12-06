"""Persist-before-broadcast attestation lifecycle. Retries reuse identical signed bytes."""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, Uuid, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.agents.api import authorize
from app.config import get_settings
from app.database import Base, get_db
from app.evaluation.api import attestation_payload
from app.evaluation.models import EvaluationRecord
from app.integrations.solana import SolanaClient, SolanaError


class AttestationRecord(Base):
    __tablename__ = "solana_attestations"
    competition_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("competition_evaluations.competition_id"), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    signature: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    signer: Mapped[str] = mapped_column(String(50), nullable=False)
    signed_transaction: Mapped[str] = mapped_column(Text, nullable=False)
    last_valid_block_height: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    verification: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


router = APIRouter(tags=["attestations"], dependencies=[Depends(authorize)])


def out(row):
    return {"competition_id": str(row.competition_id), "network": "devnet", "signature": row.signature,
            "signer": row.signer, "status": row.status, "payload": row.payload,
            "verification": row.verification, "explorer_url": f"https://explorer.solana.com/tx/{row.signature}?cluster=devnet"}


@router.post("/competitions/{competition_id}/attestation")
async def attest(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    evaluation = await db.scalar(select(EvaluationRecord).where(
        EvaluationRecord.competition_id == competition_id).with_for_update())
    if evaluation is None:
        raise HTTPException(404, "Evaluation not found")
    payload = await attestation_payload(competition_id, db)
    row = await db.get(AttestationRecord, competition_id)
    client = SolanaClient(get_settings())
    try:
        if row is None:
            prepared = await client.prepare(payload)
            row = AttestationRecord(competition_id=competition_id, payload=payload, status="prepared", **prepared)
            db.add(row)
            # Save signature and bytes before network submission, so an RPC timeout is recoverable.
            await db.commit()
        elif row.payload != payload:
            raise HTTPException(409, "Stored attestation commitment mismatch")
        row = await db.scalar(select(AttestationRecord).where(AttestationRecord.competition_id == competition_id)
                              .with_for_update().execution_options(populate_existing=True))
        verified = await client.verify(row)
        if verified:
            row.status, row.verification = "finalized", verified
            await db.commit()
            return out(row)
        if row.status == "finalized":
            raise HTTPException(503, "Previously finalized transaction is unavailable from this RPC")
        # An expired transaction is never silently replaced, which could create duplicate attestations.
        height = await client.rpc("getBlockHeight", [{"commitment": "finalized"}])
        if height > row.last_valid_block_height:
            raise HTTPException(409, "Attestation expired or requires archival RPC reconciliation; stored signature retained")
        await client.broadcast(row)
        row.status = "submitted"
        await db.commit()
        return out(row)
    except SolanaError as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        await client.close()


@router.get("/competitions/{competition_id}/attestation")
async def get_attestation(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(AttestationRecord, competition_id)
    if row is None:
        raise HTTPException(404, "Attestation not found")
    return out(row)


@router.get("/competitions/{competition_id}/attestation/verify")
async def verify_attestation(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.scalar(select(AttestationRecord).where(AttestationRecord.competition_id == competition_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Attestation not found")
    payload = await attestation_payload(competition_id, db)
    if row.payload != payload:
        raise HTTPException(409, "Attestation commitment mismatch")
    client = SolanaClient(get_settings())
    try:
        verification = await client.verify(row)
        if verification:
            row.status, row.verification = "finalized", verification
            await db.commit()
        return {**out(row), "currently_verified": verification is not None}
    except SolanaError as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        await client.close()
