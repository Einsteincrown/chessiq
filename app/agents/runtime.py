"""In-process bounded worker manager; authoritative progress remains in PostgreSQL."""

import asyncio
import structlog
from uuid import UUID

from sqlalchemy import select

from app.agents.models import (
    AgentCheckpointRecord, AgentExecutionEventRecord, AgentExecutionRecord, AgentProfileRecord,
    AgentEvidenceReferenceRecord, FactualClaimRecord, ResearchSubmissionRecord, ToolExecutionRecord,
)
from app.agents.providers import ProviderFailure, provider_from_settings
from app.agents.schemas import AgentId, AgentRunFailure, AgentRunState, PROFILES
from app.agents.service import AgentResearchService, AgentWorkflowError
from app.agents.tools import ResearchToolRegistry
from app.config import get_settings
from app.database import SessionLocal

log = structlog.get_logger(__name__)


class AgentRuntime:
    def __init__(self):
        self.settings = get_settings()
        self.semaphore = asyncio.Semaphore(self.settings.agent_max_concurrency)
        self.tasks: dict[UUID, asyncio.Task] = {}

    def has_capacity(self) -> bool:
        return len(self.tasks) < self.settings.agent_max_concurrency * 4

    async def start(self, run_id: UUID) -> None:
        active = self.tasks.get(run_id)
        if active is not None and not active.done():
            return
        task = asyncio.create_task(self._run(run_id), name=f"agent-run-{run_id}")
        self.tasks[run_id] = task
        task.add_done_callback(lambda _: self.tasks.pop(run_id, None))

    async def recover_pending(self) -> None:
        """Restart unfinished runs from their challenge input; prior checkpoints remain for replay."""
        try:
            async with SessionLocal() as session:
                result = await session.scalars(select(AgentExecutionRecord).where(AgentExecutionRecord.state.in_(
                    [AgentRunState.CREATED.value, AgentRunState.PLANNING.value, AgentRunState.RESEARCHING.value,
                     AgentRunState.TOOL_EXECUTION.value, AgentRunState.VALIDATING.value, AgentRunState.SUBMITTING.value])))
                rows = result.all()
                run_ids = [row.run_id for row in rows]
                for row in rows:
                    row.state = AgentRunState.CREATED.value
                await session.commit()
            for run_id in run_ids:
                await self.start(run_id)
        except Exception:
            log.exception("agent_recovery_query_failed")

    async def stop_all(self) -> None:
        active = list(self.tasks.values())
        for task in active:
            task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)

    async def cancel(self, run_id: UUID) -> bool:
        task = self.tasks.get(run_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    async def _run(self, run_id: UUID) -> None:
        async with self.semaphore:
            try:
                async with SessionLocal() as session:
                    run = await session.scalar(select(AgentExecutionRecord).where(AgentExecutionRecord.run_id == run_id))
                    if run is None or run.state in {AgentRunState.COMPLETED.value, AgentRunState.CANCELLED.value}:
                        return
                    run.state = AgentRunState.PLANNING.value
                    await session.commit()

                    async def event(name, metadata):
                        session.add(AgentExecutionEventRecord(run_id=run_id, event_type=name, metadata_json=metadata))
                        await session.commit()

                    async def checkpoint(state, payload):
                        run.state = state.value
                        session.add(AgentCheckpointRecord(run_id=run_id, state=state.value, checkpoint_json=payload))
                        await session.commit()

                    async def tool_record(tool_id, name, arguments, result):
                        session.add(ToolExecutionRecord(run_id=run_id, tool_execution_id=tool_id,
                            tool_name=name, input_json=arguments, result_json=result))
                        await session.commit()

                    provider = provider_from_settings(self.settings)
                    service = AgentResearchService(provider=provider, tool_registry=ResearchToolRegistry(),
                        max_iterations=self.settings.agent_max_iterations,
                        max_tool_calls=self.settings.agent_max_tool_calls,
                        timeout_seconds=self.settings.agent_execution_timeout_seconds)
                    try:
                        submission = await asyncio.wait_for(service.execute(session=session,
                            agent_id=AgentId(run.agent_id), challenge=run.challenge_public,
                            authorized_snapshot_ids=[UUID(value) for value in run.authorized_snapshot_ids],
                            run_id=run_id, event=event, checkpoint=checkpoint, tool_record=tool_record),
                            timeout=self.settings.agent_execution_timeout_seconds + 5)
                        await checkpoint(AgentRunState.SUBMITTING, {"submission_id": str(submission.submission_id)})
                        session.add(ResearchSubmissionRecord(submission_id=submission.submission_id, run_id=run_id,
                            agent_id=submission.agent_id.value, challenge_id=submission.challenge_id,
                            final_answer=submission.final_answer,
                            calculation_results=[item.model_dump(mode="json") for item in submission.calculation_results],
                            tool_execution_ids=[str(value) for value in submission.tool_execution_ids],
                            methodology=submission.methodology,
                            assumptions=submission.assumptions, limitations=submission.limitations,
                            confidence=submission.confidence, summary=submission.summary,
                            execution_duration_ms=submission.execution_duration_ms, model_identifier=submission.model_identifier,
                            token_usage=submission.token_usage, integrity_sha256=submission.integrity_sha256,
                            submitted_at=submission.submitted_at))
                        await session.flush()
                        for claim in submission.claims:
                            session.add(FactualClaimRecord(claim_id=claim.claim_id, submission_id=submission.submission_id,
                                statement=claim.statement, value_json=claim.value, unit=claim.unit,
                                evidence_reference_ids=[str(value) for value in claim.evidence_reference_ids]))
                        for ref in submission.evidence_references:
                            session.add(AgentEvidenceReferenceRecord(reference_id=ref.reference_id,
                                submission_id=submission.submission_id, snapshot_id=ref.snapshot_id,
                                snapshot_sha256=ref.snapshot_sha256, metric=ref.metric,
                                observation_timestamps=[value.isoformat() for value in ref.observation_timestamps],
                                tool_execution_id=ref.tool_execution_id))
                        run.state = AgentRunState.COMPLETED.value
                        run.failure_code = None
                        run.error_message = None
                        await session.commit()
                        await event("agent_completed", {"submission_id": str(submission.submission_id)})
                    finally:
                        try:
                            await provider.close()
                        except Exception:
                            pass
            except asyncio.CancelledError:
                await self._mark_terminal(run_id, AgentRunState.CANCELLED, AgentRunFailure.CANCELLED, "Execution cancelled")
                raise
            except AgentWorkflowError as exc:
                if exc.failure in {AgentRunFailure.PROVIDER_TIMEOUT, AgentRunFailure.EXECUTION_TIMEOUT}:
                    await self._mark_terminal(run_id, AgentRunState.TIMEOUT, exc.failure, exc.message)
                    return
                await self._mark_terminal(run_id, AgentRunState.FAILED, exc.failure, exc.message)
            except asyncio.TimeoutError:
                await self._mark_terminal(run_id, AgentRunState.TIMEOUT, AgentRunFailure.EXECUTION_TIMEOUT, "Execution time budget exhausted")
            except ProviderFailure as exc:
                failure = AgentRunFailure.PROVIDER_RATE_LIMIT if exc.code == "provider_rate_limit" else (
                    AgentRunFailure.PROVIDER_TIMEOUT if exc.code == "provider_timeout" else AgentRunFailure.PROVIDER_ERROR)
                await self._mark_terminal(run_id, AgentRunState.FAILED, failure, exc.message)
            except Exception:
                await self._mark_terminal(run_id, AgentRunState.FAILED, AgentRunFailure.DATABASE_FAILURE, "Agent execution failed; inspect persisted events and server logs")

    async def _mark_terminal(self, run_id, state, failure, message):
        try:
            async with SessionLocal() as session:
                run = await session.scalar(select(AgentExecutionRecord).where(AgentExecutionRecord.run_id == run_id))
                if run:
                    run.state, run.failure_code, run.error_message = state.value, failure.value, message[:500]
                    event_type = "agent_timeout" if state == AgentRunState.TIMEOUT else (
                        "agent_cancelled" if state == AgentRunState.CANCELLED else "agent_failure")
                    session.add(AgentExecutionEventRecord(run_id=run_id, event_type=event_type,
                        metadata_json={"failure_code": failure.value, "message": message[:300]}))
                    await session.commit()
        except Exception:
            log.exception("agent_terminal_state_persist_failed")
            return


runtime = AgentRuntime()


async def ensure_profiles(session):
    for profile in PROFILES:
        row = await session.get(AgentProfileRecord, profile.agent_id.value)
        if row is None:
            session.add(AgentProfileRecord(agent_id=profile.agent_id.value, name=profile.name,
                role=profile.role, strategy=profile.strategy, enabled=True))
    await session.commit()
