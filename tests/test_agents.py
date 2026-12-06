import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.agents.providers import OpenAICompatibleProvider, ProviderFailure, ProviderTurn, ProviderToolCall
from app.agents.schemas import AgentId, AgentRunState, EvidenceReference, FactualClaim, ResearchSubmission
from app.agents.service import AgentResearchService, AgentWorkflowError
from app.agents.tools import ResearchToolRegistry, ToolContext, ToolInputError
from app.challenges.service import _canonical
from app.evidence import snapshot_payload
import hashlib


@pytest.mark.asyncio
async def test_openai_compatible_provider_parses_tool_calls_and_usage():
    async def handler(request):
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "call-1", "function": {"name": "get_snapshot", "arguments": '{"snapshot_id":"00000000-0000-0000-0000-000000000001"}'}}
        ]}}], "usage": {"prompt_tokens": 12, "completion_tokens": 3}})
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleProvider(base_url="https://llm.test/v1", api_key="secret-test", model="test-model",
        temperature=0, max_output_tokens=256, timeout_seconds=2, max_retries=0, client=client)
    turn = await provider.complete([], [])
    assert isinstance(turn, ProviderTurn)
    assert turn.tool_calls[0] == ProviderToolCall("call-1", "get_snapshot", {"snapshot_id": "00000000-0000-0000-0000-000000000001"})
    assert turn.prompt_tokens == 12
    await client.aclose()


@pytest.mark.asyncio
async def test_provider_rate_limit_is_classified():
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(429)))
    provider = OpenAICompatibleProvider(base_url="https://llm.test/v1", api_key="x", model="test",
        temperature=0, max_output_tokens=128, timeout_seconds=2, max_retries=0, client=client)
    with pytest.raises(ProviderFailure) as error:
        await provider.complete([], [])
    assert error.value.code == "provider_rate_limit"
    await client.aclose()


def test_profiles_share_registry_and_states_are_explicit():
    names = [schema["function"]["name"] for schema in ResearchToolRegistry().schemas()]
    assert {"inspect_series", "statistics", "historical_volatility", "compare_snapshots",
            "missing_observations", "detect_anomalies", "validate_evidence_reference"}.issubset(names)
    assert {state.value for state in AgentRunState} == {
        "created", "planning", "researching", "tool_execution", "validating", "submitting",
        "completed", "failed", "cancelled", "timeout"}
    assert AgentId.KNIGHT != AgentId.BISHOP != AgentId.ROOK


@pytest.mark.asyncio
async def test_tool_registry_rejects_unknown_and_unauthorized_evidence():
    registry = ResearchToolRegistry()
    context = ToolContext(session=AsyncMock(), authorized_snapshot_ids=frozenset(), timeout_seconds=1)
    with pytest.raises(ToolInputError, match="not available"):
        await registry.execute("shell", {}, context)
    with pytest.raises(ToolInputError, match="not authorized"):
        await registry.execute("get_snapshot", {"snapshot_id": str(uuid4())}, context)
    with pytest.raises(ToolInputError, match="invalid tool arguments"):
        await registry.execute("calculate_change", {"start_value": 0, "end_value": 2, "unexpected": "ignored"}, context)


def test_submission_rejects_claim_without_evidence_reference():
    ref_id = uuid4()
    with pytest.raises(ValidationError, match="every factual claim"):
        ResearchSubmission(
            agent_id=AgentId.KNIGHT,
            challenge_id=uuid4(),
            final_answer={"value": 1},
            claims=[FactualClaim(statement="A fact", value=1, evidence_reference_ids=[ref_id])],
            evidence_references=[EvidenceReference(snapshot_id=uuid4(), snapshot_sha256="b" * 64, metric="prices")],
            methodology=["Compared observations"],
            confidence=0.5,
            execution_duration_ms=1,
            model_identifier="test-double",
            submitted_at=datetime.now(UTC),
            integrity_sha256="a" * 64,
            summary="Offline unit-test result",
        )


@pytest.mark.asyncio
async def test_agent_dynamically_uses_authorized_tool_and_hides_reference_answer():
    snapshot_id = uuid4()
    now = datetime(2024, 1, 1, tzinfo=UTC)
    snapshot = SimpleNamespace(id=snapshot_id, provider="coingecko", source_endpoint="/coins/solana/market_chart/range",
        request_parameters={}, asset_identifiers=["solana"], range_start=now, range_end=datetime(2024, 1, 2, tzinfo=UTC),
        retrieved_at=now, raw_response={"prices": [[1, 10], [2, 12]]}, normalized_dataset={
            "prices": [{"timestamp": "2024-01-01T00:00:00Z", "value": 10},
                       {"timestamp": "2024-01-02T00:00:00Z", "value": 12}]}, schema_version="1.0", sha256="")
    snapshot.sha256 = hashlib.sha256(_canonical(snapshot_payload(snapshot))).hexdigest()

    class Provider:
        model_identifier = "test-double"
        seen_messages = []
        async def complete(self, messages, tools):
            self.seen_messages.append(json.dumps(messages))
            if len(self.seen_messages) == 1:
                return ProviderTurn(text=json.dumps({"plan": ["Inspect authorized price observations"]}), tool_calls=())
            if len(self.seen_messages) == 2:
                return ProviderTurn(text=None, tool_calls=(ProviderToolCall("call-1", "inspect_series",
                    {"snapshot_id": str(snapshot_id), "metric": "prices"}),))
            return ProviderTurn(text=json.dumps({"final_answer": {"price_return_pct": 20},
                "claims": [{"statement": "Price rose 20 percent", "value": 20,
                    "snapshot_id": str(snapshot_id), "metric": "prices"}],
                "methodology": ["Compared first and last observed prices"], "assumptions": [],
                "limitations": [], "confidence": 0.7, "summary": "Measured a 20 percent increase"}), tool_calls=())
        async def close(self):
            return None

    provider = Provider()
    session = AsyncMock()
    session.scalar.return_value = snapshot
    service = AgentResearchService(provider=provider, tool_registry=ResearchToolRegistry(),
        max_iterations=3, max_tool_calls=2, timeout_seconds=3)
    callback = AsyncMock()
    challenge_id = uuid4()
    result = await service.execute(session=session, agent_id=AgentId.KNIGHT,
        challenge={"challenge_id": str(challenge_id), "research_question": "What changed?",
                   "reference_answer": {"private": "never show this"}},
        authorized_snapshot_ids=[snapshot_id], run_id=uuid4(), event=callback,
        checkpoint=callback, tool_record=callback)
    assert result.agent_id == AgentId.KNIGHT
    assert result.claims[0].evidence_reference_ids == [result.evidence_references[0].reference_id]
    assert "never show this" not in provider.seen_messages[-1]
