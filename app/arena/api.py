"""Bearer-protected competition lifecycle, event history, and deterministic replay APIs."""
from uuid import UUID, uuid4

import asyncio
import hmac
import json

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.api import authorize
from app.arena.models import (CompetitionEventRecord, CompetitionParticipantRecord, CompetitionRecord,
    CompetitionRoundRecord, CompetitionSubmissionRecord)
from app.arena.schemas import CompetitionCreate, CompetitionEventOut, CompetitionOut, CompetitionStatus
from app.arena.service import runtime, digest, TRANSITIONS
from app.challenges.models import Challenge, ChallengeGenerationConfig
from app.challenges.service import DEFAULT_TEMPLATES, ChallengeGenerationService
from app.evidence import snapshot_payload
from app.models import EvidenceSnapshot
from pydantic import BaseModel, Field
from app.challenges.service import challenge_integrity_hash
from app.database import get_db
from app.config import get_settings
from app.database import SessionLocal

router = APIRouter(prefix="/competitions", tags=["competitions"], dependencies=[Depends(authorize)])
stream_router = APIRouter(tags=["competitions"])
catalog_router = APIRouter(tags=["arena catalog"], dependencies=[Depends(authorize)])


@catalog_router.get("/challenges/templates")
async def challenge_templates():
    return list(DEFAULT_TEMPLATES)


class SnapshotCompetitionCreate(BaseModel):
    snapshot_id: UUID
    template_id: str
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")


@router.post("/from-snapshot", response_model=CompetitionOut, status_code=201)
async def create_from_snapshot(body: SnapshotCompetitionCreate, db: AsyncSession = Depends(get_db)):
    snapshot = await db.get(EvidenceSnapshot, body.snapshot_id)
    if snapshot is None:
        raise HTTPException(404, "Evidence snapshot not found")
    if digest(snapshot_payload(snapshot)) != snapshot.sha256:
        raise HTTPException(409, "Evidence snapshot integrity check failed")
    try:
        challenge, = ChallengeGenerationService().generate([snapshot], ChallengeGenerationConfig(
            seed=0, template_ids=[body.template_id], start_at=snapshot.retrieved_at,
        ))
    except ValueError as exc:
        raise HTTPException(422, "Snapshot cannot support the selected template") from exc
    return await create_competition(CompetitionCreate(challenge=challenge,
        evidence_snapshot_ids=[body.snapshot_id], idempotency_key=body.idempotency_key), db)


@catalog_router.get("/dashboard")
async def dashboard(db: AsyncSession = Depends(get_db)):
    counts = (await db.execute(select(CompetitionRecord.status, func.count()).group_by(
        CompetitionRecord.status))).all()
    return {"competition_count": sum(count for _, count in counts),
            "competitions_by_status": dict(counts)}


@catalog_router.get("/integrations")
async def integration_configuration():
    settings = get_settings()
    return {"configured": {
        "openai": bool(settings.agent_llm_api_key and settings.agent_llm_api_key.get_secret_value()),
        "coingecko": bool(settings.coingecko_api_key and settings.coingecko_api_key.get_secret_value()),
        "devnet_signer": bool(settings.solana_signer_key and settings.solana_signer_key.get_secret_value()),
    }}


@router.get("/{competition_id}/challenge")
async def competition_challenge(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(CompetitionRecord, competition_id)
    if row is None:
        raise HTTPException(404, "Competition not found")
    return Challenge.model_validate(row.challenge_public).model_dump(
        mode="json", exclude={"reference_answer", "integrity_sha256"})


def out(row):
    return CompetitionOut(competition_id=row.competition_id, challenge_id=row.challenge_id,
        participants=row.participant_ids, configuration_version=row.configuration_version, status=row.status,
        integrity_sha256=row.integrity_sha256, created_at=row.created_at, updated_at=row.updated_at,
        failure_message=row.failure_message)


@router.post("", response_model=CompetitionOut, status_code=201)
async def create_competition(body: CompetitionCreate, db: AsyncSession = Depends(get_db)):
    challenge = body.challenge
    if challenge_integrity_hash(challenge) != challenge.integrity_sha256:
        raise HTTPException(422, "Challenge integrity check failed")
    available = {item.snapshot_id for item in challenge.evidence}
    requested = set(body.evidence_snapshot_ids)
    if not requested or not requested.issubset(available):
        raise HTTPException(403, "Evidence scope must be a subset of challenge evidence")
    challenge_data = challenge.model_dump(mode="json")
    canonical = {"challenge_id": str(challenge.challenge_id), "evidence_snapshot_ids": sorted(map(str, requested)),
                 "participants": sorted(x.value for x in body.configuration.participants),
                 "configuration": body.configuration.model_dump(mode="json")}
    def match_existing(existing):
        if existing.integrity_sha256 != digest(canonical) or existing.challenge_public != challenge_data:
            raise HTTPException(409, "Idempotency key belongs to different competition inputs")
        return out(existing)

    existing = await db.scalar(select(CompetitionRecord).where(CompetitionRecord.idempotency_key == body.idempotency_key))
    if existing:
        return match_existing(existing)
    row = CompetitionRecord(competition_id=uuid4(), challenge_id=challenge.challenge_id, challenge_public=challenge_data,
        evidence_snapshot_ids=sorted(map(str, requested)), participant_ids=[x.value for x in body.configuration.participants],
        configuration=body.configuration.model_dump(mode="json"), configuration_version=body.configuration.version,
        status=CompetitionStatus.CREATED.value, integrity_sha256=digest(canonical), idempotency_key=body.idempotency_key)
    db.add(row)
    try:
        await db.flush()
        db.add(CompetitionEventRecord(competition_id=row.competition_id, sequence_number=1,
            event_type="competition_created", payload={"challenge_id": str(row.challenge_id), "participants": row.participant_ids}))
        for sequence, agent in enumerate(row.participant_ids, start=2):
            db.add(CompetitionParticipantRecord(competition_id=row.competition_id, agent_id=agent, status="joined"))
            db.add(CompetitionEventRecord(competition_id=row.competition_id, sequence_number=sequence,
                event_type="agent_joined", payload={"agent_id": agent}))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(CompetitionRecord).where(CompetitionRecord.idempotency_key == body.idempotency_key))
        if existing:
            return match_existing(existing)
        raise HTTPException(409, "Competition could not be created")
    return out(row)


@router.get("", response_model=list[CompetitionOut])
async def list_competitions(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(CompetitionRecord).order_by(CompetitionRecord.created_at.desc()).offset(offset).limit(limit))).all()
    return [out(x) for x in rows]


@router.get("/{competition_id}", response_model=CompetitionOut)
async def get_competition(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(CompetitionRecord, competition_id)
    if not row:
        raise HTTPException(404, "Competition not found")
    return out(row)


@router.post("/{competition_id}/start", response_model=CompetitionOut, status_code=202)
async def start_competition(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(CompetitionRecord, competition_id, with_for_update=True)
    if not row:
        raise HTTPException(404, "Competition not found")
    if row.status != CompetitionStatus.CREATED.value:
        raise HTTPException(409, "Competition is not in CREATED state")
    row.status = CompetitionStatus.INITIALIZING.value
    await db.flush()
    await db.refresh(row)
    await db.commit()
    await runtime.start(competition_id)
    return out(row)


@router.post("/{competition_id}/cancel", response_model=CompetitionOut)
async def cancel_competition(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(CompetitionRecord, competition_id)
    if not row:
        raise HTTPException(404, "Competition not found")
    if CompetitionStatus.CANCELLED not in TRANSITIONS[CompetitionStatus(row.status)]:
        raise HTTPException(409, "Competition cannot be cancelled in its current state")
    await runtime.cancel(competition_id)
    row.status = CompetitionStatus.CANCELLED.value
    db.add(CompetitionEventRecord(competition_id=competition_id,
        sequence_number=(await db.scalar(select(func.max(CompetitionEventRecord.sequence_number)).where(CompetitionEventRecord.competition_id == competition_id)) or 0)+1,
        event_type="competition_cancelled", payload={}))
    await db.flush()
    await db.refresh(row)
    await db.commit()
    return out(row)


@router.get("/{competition_id}/participants")
async def participants(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(CompetitionRecord, competition_id)
    if not row: raise HTTPException(404, "Competition not found")
    rows = (await db.scalars(select(CompetitionParticipantRecord).where(CompetitionParticipantRecord.competition_id == competition_id))).all()
    return [{"agent_id": x.agent_id, "status": x.status, "research_run_id": x.research_run_id} for x in rows]


@router.get("/{competition_id}/rounds")
async def rounds(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    if not await db.get(CompetitionRecord, competition_id): raise HTTPException(404, "Competition not found")
    rows = (await db.scalars(select(CompetitionRoundRecord).where(CompetitionRoundRecord.competition_id == competition_id).order_by(CompetitionRoundRecord.round_number))).all()
    return [{"round_id": x.round_id, "round_number": x.round_number, "round_type": x.round_type,
             "status": x.status, "payload": x.payload, "started_at": x.started_at, "completed_at": x.completed_at} for x in rows]


@router.get("/{competition_id}/submissions")
async def submissions(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(CompetitionRecord, competition_id)
    if not row: raise HTTPException(404, "Competition not found")
    if row.status in {CompetitionStatus.CREATED.value, CompetitionStatus.INITIALIZING.value, CompetitionStatus.RESEARCH.value}:
        # Do not reveal competing independent research before all initial submissions lock.
        return []
    rows = (await db.scalars(select(CompetitionSubmissionRecord).where(CompetitionSubmissionRecord.competition_id == competition_id).order_by(CompetitionSubmissionRecord.created_at))).all()
    return [{"submission_id": x.submission_id, "agent_id": x.agent_id, "submission_type": x.submission_type,
             "version": x.version, "payload": x.payload, "integrity_sha256": x.integrity_sha256,
             "locked": x.locked, "created_at": x.created_at} for x in rows]


@router.get("/{competition_id}/events", response_model=list[CompetitionEventOut])
async def events(competition_id: UUID, after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), db: AsyncSession = Depends(get_db)):
    if not await db.get(CompetitionRecord, competition_id): raise HTTPException(404, "Competition not found")
    rows = (await db.scalars(select(CompetitionEventRecord).where(CompetitionEventRecord.competition_id == competition_id,
        CompetitionEventRecord.sequence_number > after).order_by(CompetitionEventRecord.sequence_number).limit(limit))).all()
    return [CompetitionEventOut(sequence_number=x.sequence_number, event_type=x.event_type, payload=x.payload, created_at=x.created_at) for x in rows]


@router.get("/{competition_id}/replay")
async def replay(competition_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.get(CompetitionRecord, competition_id)
    if not row: raise HTTPException(404, "Competition not found")
    if row.status in {CompetitionStatus.CREATED.value, CompetitionStatus.INITIALIZING.value, CompetitionStatus.RESEARCH.value}:
        raise HTTPException(409, "Replay is unavailable until independent research is locked")
    rounds_rows = (await db.scalars(select(CompetitionRoundRecord).where(CompetitionRoundRecord.competition_id == competition_id).order_by(CompetitionRoundRecord.round_number))).all()
    events_rows = (await db.scalars(select(CompetitionEventRecord).where(CompetitionEventRecord.competition_id == competition_id).order_by(CompetitionEventRecord.sequence_number))).all()
    submissions_rows = (await db.scalars(select(CompetitionSubmissionRecord).where(CompetitionSubmissionRecord.competition_id == competition_id).order_by(CompetitionSubmissionRecord.created_at))).all()
    return {"competition": out(row), "timeline": [{"sequence_number": e.sequence_number, "event_type": e.event_type, "payload": e.payload, "created_at": e.created_at} for e in events_rows],
        "rounds": [{"round_number": r.round_number, "type": r.round_type, "status": r.status, "payload": r.payload} for r in rounds_rows],
        "submissions": [{"agent_id": s.agent_id, "type": s.submission_type, "version": s.version, "payload": s.payload, "integrity_sha256": s.integrity_sha256} for s in submissions_rows]}


@stream_router.websocket("/{competition_id}/stream")
async def stream_competition(websocket: WebSocket, competition_id: UUID, token: str = Query(...), after: int = Query(0, ge=0)):
    expected = get_settings().agent_execute_token
    if expected is None or not expected.get_secret_value() or not hmac.compare_digest(token, expected.get_secret_value()):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    cursor = after
    try:
        while True:
            async with SessionLocal() as db:
                if not await db.get(CompetitionRecord, competition_id):
                    await websocket.send_json({"error": "competition_not_found"})
                    await websocket.close(code=4404)
                    return
                rows = (await db.scalars(select(CompetitionEventRecord).where(
                    CompetitionEventRecord.competition_id == competition_id,
                    CompetitionEventRecord.sequence_number > cursor).order_by(CompetitionEventRecord.sequence_number).limit(100))).all()
                for row in rows:
                    cursor = row.sequence_number
                    await websocket.send_json({"sequence_number": cursor, "event_type": row.event_type,
                                               "payload": row.payload, "created_at": row.created_at.isoformat()})
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        return
