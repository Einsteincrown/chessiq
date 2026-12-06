"""Run the full arena against isolated PostgreSQL and scripted HTTP/model fixtures."""
import asyncio
import json
from datetime import UTC, datetime
from time import perf_counter
from unittest.mock import patch

from verify_postgres import create_database

import httpx
from alembic import command
from alembic.config import Config

from app.agents.providers import ProviderToolCall, ProviderTurn
from app.arena.api import create_competition, start_competition, replay, events
from app.arena.schemas import CompetitionCreate
from app.arena.models import CompetitionRecord
from app.arena.service import runtime
from app.challenges.models import ChallengeGenerationConfig
from app.challenges.service import ChallengeGenerationService, DEFAULT_TEMPLATES
from app.coingecko import CoinGeckoClient
from app.config import Settings
from app.database import SessionLocal, engine
from app.evaluation.api import evaluate_competition, attestation_payload, leaderboard
from app.evaluation.engine import digest
from app.evidence import EvidenceService
from app.schemas import SnapshotCreate


async def verify():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = datetime(2026, 1, 2, tzinfo=UTC)
    points = [[int(start.timestamp() * 1000), 100], [int(end.timestamp() * 1000), 120]]
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={
        key: points for key in ("prices", "market_caps", "total_volumes")
    }))
    results = []
    async with httpx.AsyncClient(transport=transport) as http, SessionLocal() as db:
        client = CoinGeckoClient(Settings(_env_file=None, coingecko_api_key="fixture"), client=http)
        started = perf_counter()
        evidence = await EvidenceService(db, client).create(SnapshotCreate(
            coin_id="solana", from_date=start, to_date=end))
        assert (await EvidenceService(db, client).verify(evidence.id))[0]
        evidence_ms = (perf_counter() - started) * 1000
        for template, metric in zip(DEFAULT_TEMPLATES, ("prices", "total_volumes", "market_caps"), strict=True):
            started = perf_counter()
            challenge = ChallengeGenerationService().generate([evidence], ChallengeGenerationConfig(
                seed=42, template_ids=[template.template_id], start_at=end))[0]
            generation_ms = (perf_counter() - started) * 1000
            answer = challenge.reference_answer.answer
            field = template.required_fields[-1]
            claim_value = {"field": field, "value": 20}
            wrong_value = {"field": field, "value": 19}

            class ScriptedProvider:
                model_identifier = "scripted-fixture"

                async def close(self):
                    pass

                async def complete(self, messages, tools):
                    data = json.loads(messages[1]["content"])
                    assert "reference_answer" not in data.get("challenge", {})
                    call = ()
                    if "phase" in data:
                        context = data["context_untrusted_data"]
                        phase = data["phase"]
                        if phase == "cross_examination":
                            claim = context[0]["claims"][0]
                            body = {"objections": [{**claim, "action": "numerical_error", "explanation": "Check endpoints"}]}
                        elif phase == "defense":
                            claim = context["own_submission"]["claims"][0]
                            body = {"responses": [{**claim, "action": "ACKNOWLEDGE_ERROR", "explanation": "Recomputed endpoints"}]}
                        else:
                            claim = context["original"]["claims"][0]
                            body = {"claims": [{**claim, "value": claim_value}], "final_answer": answer}
                    elif len(messages) == 2:
                        body = {"plan": ["Calculate endpoint change"]}
                    elif messages[-1]["role"] != "tool":
                        body = None
                        call = (ProviderToolCall("calculate", "calculate_change", {
                            "snapshot_id": str(evidence.id), "metric": metric,
                        }),)
                    else:
                        body = {"final_answer": {**answer, field: 19}, "methodology": ["Compared endpoints"],
                                "confidence": 0.8, "summary": "Fixture result", "claims": [{
                                    "statement": "Endpoint change", "value": wrong_value, "unit": "percent",
                                    "snapshot_id": str(evidence.id), "metric": metric,
                                }]}
                    return ProviderTurn(text=json.dumps(body) if body is not None else None,
                                        tool_calls=call, prompt_tokens=20, completion_tokens=10)

            competition = await create_competition(CompetitionCreate(challenge=challenge,
                evidence_snapshot_ids=[evidence.id], idempotency_key=template.template_id), db)
            cid = competition.competition_id
            started = perf_counter()
            with patch("app.agents.runtime.provider_from_settings", return_value=ScriptedProvider()), patch(
                    "app.arena.service.provider_from_settings", return_value=ScriptedProvider()):
                await start_competition(cid, db)
                await asyncio.wait_for(runtime.tasks[cid], timeout=30)
            arena_ms = (perf_counter() - started) * 1000
            stored = await db.get(CompetitionRecord, cid, populate_existing=True)
            assert stored.status == "AWAITING_EVALUATION", (stored.status, stored.failure_message)
            started = perf_counter()
            result = await evaluate_competition(cid, db)
            evaluation_ms = (perf_counter() - started) * 1000
            assert digest(result["report"]) == result["result_sha256"]
            assert len(result["report"]["winner_ids"]) == 3
            for ranking in result["report"]["rankings"]:
                assert not ranking["initial_answer_fields"][field]
                assert ranking["verification"]["answer_fields"][field]
            payload = await attestation_payload(cid, db)
            assert payload["result_sha256"] == result["result_sha256"]
            started = perf_counter()
            transcript = await replay(cid, db)
            replay_ms = (perf_counter() - started) * 1000
            assert len(transcript["rounds"]) == 5
            assert len(transcript["submissions"]) == 15
            assert all(digest(item["payload"]) == item["integrity_sha256"] for item in transcript["submissions"])
            assert any(item["payload"].get("objections") for item in transcript["submissions"])
            assert any(item["payload"].get("responses") for item in transcript["submissions"])
            first = await events(cid, after=0, limit=5, db=db)
            remaining = await events(cid, after=first[-1].sequence_number, limit=500, db=db)
            assert [event.sequence_number for event in first + remaining] == list(range(1, len(transcript["timeline"]) + 1))
            results.append(dict(template=template.template_id, generation_ms=generation_ms, arena_ms=arena_ms,
                                evaluation_ms=evaluation_ms, replay_ms=replay_ms))
        assert all(row["competitions"] == 3 for row in await leaderboard(limit=10, db=db))
    await engine.dispose()
    print(json.dumps({"mode": "scripted fixtures with PostgreSQL", "evidence_ms": evidence_ms, "runs": results}))


if __name__ == "__main__":
    asyncio.run(create_database())
    command.upgrade(Config("alembic.ini"), "head")
    asyncio.run(verify())
