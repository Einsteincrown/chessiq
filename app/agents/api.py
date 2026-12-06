"""Bearer-protected agent profile, execution and run-inspection endpoints."""

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import (AgentExecutionEventRecord, AgentExecutionRecord, AgentProfileRecord,
    AgentEvidenceReferenceRecord, FactualClaimRecord, ResearchSubmissionRecord)
from app.agents.runtime import ensure_profiles, runtime
from app.agents.schemas import (AgentEventOut, AgentExecutionRequest, AgentId, AgentProfileOut,
    AgentRunCreated, AgentRunOut, AgentRunState, ResearchSubmission)
from app.challenges.models import Challenge
from app.challenges.service import challenge_integrity_hash
from app.config import get_settings
from app.database import get_db


router = APIRouter(tags=["agents"])
bearer = HTTPBearer(auto_error=False)


async def authorize(credentials: HTTPAuthorizationCredentials | None = Security(bearer)):
    settings = get_settings()
    expected = settings.agent_execute_token
    if expected is None or not expected.get_secret_value():
        raise HTTPException(503, "Agent execution authorization is not configured")
    if credentials is None or not __import__("hmac").compare_digest(credentials.credentials, expected.get_secret_value()):
        raise HTTPException(401, "Invalid or missing bearer token", headers={"WWW-Authenticate": "Bearer"})


def _run_out(run: AgentExecutionRecord) -> AgentRunOut:
    return AgentRunOut(run_id=run.run_id, agent_id=AgentId(run.agent_id), challenge_id=run.challenge_id,
        state=AgentRunState(run.state), failure_code=run.failure_code, created_at=run.created_at,
        updated_at=run.updated_at, error_message=run.error_message)


def _public_challenge(challenge: Challenge, requested_refs: set[UUID]) -> dict:
    public = challenge.model_dump(mode="json", exclude={"reference_answer", "integrity_sha256"})
    public["evidence"] = [item.model_dump(mode="json") for item in challenge.evidence
                          if item.snapshot_id in requested_refs]
    return public


async def _create_or_resume(agent_id: AgentId, request: AgentExecutionRequest, session: AsyncSession) -> AgentRunCreated:
    await ensure_profiles(session)
    try:
        challenge = Challenge.model_validate(request.challenge)
    except Exception as exc:
        raise HTTPException(422, "Invalid challenge payload") from exc
    if challenge_integrity_hash(challenge) != challenge.integrity_sha256:
        raise HTTPException(422, "Challenge integrity check failed")
    challenge_id = challenge.challenge_id
    challenge_refs = {item.snapshot_id for item in challenge.evidence}
    requested_refs = set(request.evidence_snapshot_ids)
    if not requested_refs or not requested_refs.issubset(challenge_refs):
        raise HTTPException(403, "Evidence scope must be a subset of challenge evidence")
    profile = await session.get(AgentProfileRecord, agent_id.value)
    if profile is None or not profile.enabled:
        raise HTTPException(404, "Agent not found or disabled")
    existing = await session.scalar(select(AgentExecutionRecord).where(
        AgentExecutionRecord.agent_id == agent_id.value,
        AgentExecutionRecord.challenge_id == challenge_id,
        AgentExecutionRecord.idempotency_key == request.idempotency_key))
    if existing:
        if existing.state in {AgentRunState.FAILED.value, AgentRunState.TIMEOUT.value}:
            if not runtime.has_capacity():
                raise HTTPException(429, "Agent execution capacity is full")
            existing.state = AgentRunState.CREATED.value
            existing.failure_code = None
            existing.error_message = None
            existing.challenge_public = _public_challenge(challenge, requested_refs)
            existing.authorized_snapshot_ids = [str(value) for value in request.evidence_snapshot_ids]
            await session.commit()
            await runtime.start(existing.run_id)
        return AgentRunCreated(run_id=existing.run_id, agent_id=agent_id, challenge_id=challenge_id,
                               state=AgentRunState(existing.state))
    public_challenge = _public_challenge(challenge, requested_refs)
    run = AgentExecutionRecord(run_id=uuid4(), agent_id=agent_id.value, challenge_id=challenge_id,
        idempotency_key=request.idempotency_key, state=AgentRunState.CREATED.value,
        challenge_public=public_challenge, authorized_snapshot_ids=[str(value) for value in request.evidence_snapshot_ids],
        model_identifier=get_settings().agent_llm_model)
    if not runtime.has_capacity():
        raise HTTPException(429, "Agent execution capacity is full")
    try:
        session.add(run)
        await session.flush()
        await session.commit()
    except IntegrityError:
        await session.rollback()
        duplicate = await session.scalar(select(AgentExecutionRecord).where(
            AgentExecutionRecord.agent_id == agent_id.value, AgentExecutionRecord.challenge_id == challenge_id,
            AgentExecutionRecord.idempotency_key == request.idempotency_key))
        if duplicate is None:
            raise HTTPException(409, "Execution could not be created")
        run = duplicate
    await runtime.start(run.run_id)
    return AgentRunCreated(run_id=run.run_id, agent_id=agent_id, challenge_id=challenge_id, state=AgentRunState(run.state))


@router.get("/agents", response_model=list[AgentProfileOut], dependencies=[Depends(authorize)])
async def list_agents(session: AsyncSession = Depends(get_db)):
    await ensure_profiles(session)
    rows = (await session.scalars(select(AgentProfileRecord).order_by(AgentProfileRecord.agent_id))).all()
    return [AgentProfileOut(agent_id=row.agent_id, name=row.name, role=row.role, strategy=row.strategy) for row in rows]


@router.get("/agents/{agent_id}", response_model=AgentProfileOut, dependencies=[Depends(authorize)])
async def get_agent(agent_id: AgentId, session: AsyncSession = Depends(get_db)):
    await ensure_profiles(session)
    row = await session.get(AgentProfileRecord, agent_id.value)
    if row is None:
        raise HTTPException(404, "Agent not found")
    return AgentProfileOut(agent_id=row.agent_id, name=row.name, role=row.role, strategy=row.strategy)


@router.post("/agents/{agent_id}/execute", response_model=AgentRunCreated, status_code=202,
             dependencies=[Depends(authorize)])
async def execute_agent(agent_id: AgentId, body: AgentExecutionRequest, session: AsyncSession = Depends(get_db)):
    return await _create_or_resume(agent_id, body, session)


@router.post("/challenges/{challenge_id}/execute-agents", response_model=list[AgentRunCreated], status_code=202,
             dependencies=[Depends(authorize)])
async def execute_agents(challenge_id: UUID, body: AgentExecutionRequest, session: AsyncSession = Depends(get_db)):
    try:
        challenge = Challenge.model_validate(body.challenge)
    except Exception as exc:
        raise HTTPException(422, "Invalid challenge payload") from exc
    if challenge.challenge_id != challenge_id:
        raise HTTPException(422, "Path challenge ID does not match payload")
    if len(body.idempotency_key) > 100:
        raise HTTPException(422, "Base idempotency key is too long for multi-agent execution")
    results = []
    for agent_id in AgentId:
        scoped = body.model_copy(update={"idempotency_key": f"{body.idempotency_key}:{agent_id.value}"})
        results.append(await _create_or_resume(agent_id, scoped, session))
    return results


@router.get("/agent-runs/{run_id}", response_model=AgentRunOut, dependencies=[Depends(authorize)])
async def get_run(run_id: UUID, session: AsyncSession = Depends(get_db)):
    run = await session.get(AgentExecutionRecord, run_id)
    if run is None:
        raise HTTPException(404, "Agent run not found")
    return _run_out(run)


@router.get("/agent-runs/{run_id}/events", response_model=list[AgentEventOut], dependencies=[Depends(authorize)])
async def get_events(run_id: UUID, session: AsyncSession = Depends(get_db)):
    if await session.get(AgentExecutionRecord, run_id) is None:
        raise HTTPException(404, "Agent run not found")
    rows = (await session.scalars(select(AgentExecutionEventRecord).where(
        AgentExecutionEventRecord.run_id == run_id).order_by(AgentExecutionEventRecord.created_at))).all()
    return [AgentEventOut(event_id=row.event_id, run_id=row.run_id, event_type=row.event_type,
                          created_at=row.created_at, metadata=row.metadata_json) for row in rows]


@router.get("/agent-runs/{run_id}/submission", response_model=ResearchSubmission, dependencies=[Depends(authorize)])
async def get_submission(run_id: UUID, session: AsyncSession = Depends(get_db)):
    row = await session.scalar(select(ResearchSubmissionRecord).where(ResearchSubmissionRecord.run_id == run_id))
    if row is None:
        raise HTTPException(404, "Submission not available")
    claims = (await session.scalars(select(FactualClaimRecord).where(FactualClaimRecord.submission_id == row.submission_id))).all()
    refs = (await session.scalars(select(AgentEvidenceReferenceRecord).where(
        AgentEvidenceReferenceRecord.submission_id == row.submission_id))).all()
    return {"submission_id": row.submission_id, "agent_id": row.agent_id, "challenge_id": row.challenge_id,
        "final_answer": row.final_answer, "methodology": row.methodology, "assumptions": row.assumptions,
        "calculation_results": row.calculation_results, "tool_execution_ids": row.tool_execution_ids,
        "limitations": row.limitations, "confidence": row.confidence, "summary": row.summary,
        "model_identifier": row.model_identifier, "token_usage": row.token_usage,
        "execution_duration_ms": row.execution_duration_ms, "submitted_at": row.submitted_at,
        "integrity_sha256": row.integrity_sha256,
        "claims": [{"claim_id": item.claim_id, "statement": item.statement, "value": item.value_json,
                    "unit": item.unit, "evidence_reference_ids": item.evidence_reference_ids} for item in claims],
        "evidence_references": [{"reference_id": item.reference_id, "snapshot_id": item.snapshot_id,
            "snapshot_sha256": item.snapshot_sha256, "metric": item.metric,
            "observation_timestamps": item.observation_timestamps, "tool_execution_id": item.tool_execution_id} for item in refs]}


@router.post("/agent-runs/{run_id}/cancel", response_model=AgentRunOut, dependencies=[Depends(authorize)])
async def cancel_run(run_id: UUID, session: AsyncSession = Depends(get_db)):
    run = await session.get(AgentExecutionRecord, run_id)
    if run is None:
        raise HTTPException(404, "Agent run not found")
    if run.state in {AgentRunState.COMPLETED.value, AgentRunState.FAILED.value, AgentRunState.CANCELLED.value,
                     AgentRunState.TIMEOUT.value}:
        raise HTTPException(409, "Agent run is already terminal")
    if not await runtime.cancel(run_id):
        raise HTTPException(409, "Agent run is not active in this worker")
    run.state = AgentRunState.CANCELLED.value
    run.failure_code = "cancelled"
    run.error_message = "Execution cancelled by request"
    await session.commit()
    return _run_out(run)
