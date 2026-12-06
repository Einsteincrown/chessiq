"""Offline fixtures are synthetic; these tests make no live-provider claims."""
import copy
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.challenges.models import ChallengeGenerationConfig
from app.challenges.service import ChallengeGenerationService, challenge_integrity_hash
from app.evaluation.engine import digest, evaluate, matches
from app.evidence import snapshot_payload


def fixture():
    now = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2024, 1, 2, tzinfo=UTC)
    s = SimpleNamespace(id=uuid4(), provider="coingecko", source_endpoint="/fixture", request_parameters={},
                        asset_identifiers=["solana"], range_start=now, range_end=end, retrieved_at=now,
                        raw_response={}, schema_version="1.0", normalized_dataset={"prices": [
                            {"timestamp": now.isoformat(), "value": 100}, {"timestamp": end.isoformat(), "value": 120}]})
    s.sha256 = digest(snapshot_payload(s))
    challenge = ChallengeGenerationService().generate([vars(s)], ChallengeGenerationConfig(
        seed=1, template_ids=["price-return-v1"], start_at=end))[0]
    refs = [{"reference_id": "ref-1", "snapshot_id": str(s.id), "snapshot_sha256": s.sha256,
             "metric": "prices", "observation_timestamps": [now.isoformat(), end.isoformat()]}]
    payload = {"final_answer": {"start_price": 100, "end_price": 120, "price_return_pct": 20},
               "claims": [{"claim_id": "claim-1", "value": {"field": "price_return_pct", "value": 20},
                           "evidence_reference_ids": ["ref-1"]}], "evidence_references": refs}
    subs = []
    for agent in ["knight", "bishop"]:
        for kind in ["initial", "final"]:
            p = copy.deepcopy(payload)
            p["execution_statistics"] = {agent: 500}
            subs.append({"agent_id": agent, "submission_type": kind, "payload": p,
                         "integrity_sha256": digest(p), "locked": True})
    return challenge, {str(s.id): s}, subs


def run(challenge, snapshots, subs):
    return evaluate(challenge, snapshots, ["knight", "bishop"], subs, 1000)


def rehash(sub):
    sub["integrity_sha256"] = digest(sub["payload"])


def test_reproducibility_ties_and_order_independence():
    c, s, subs = fixture()
    report = run(c, s, subs)
    assert report == run(c, s, list(reversed(subs)))
    assert report["winner_ids"] == ["bishop", "knight"]
    assert all(r["rank"] == 1 and r["score"] == "97.500000" for r in report["rankings"])


def test_wrong_answer_and_inconsistent_claim_lose_without_llm():
    c, s, subs = fixture()
    subs[1]["payload"]["final_answer"]["price_return_pct"] = 99
    rehash(subs[1])
    report = run(c, s, subs)
    assert report["winner_ids"] == ["bishop"]
    knight = report["rankings"][1]
    assert not knight["verification"]["answer_fields"]["price_return_pct"]
    assert not knight["verification"]["claims"][0]["consistent"]


@pytest.mark.parametrize("target", ["evidence", "submission", "challenge"])
def test_tampering_fails_closed(target):
    c, s, subs = fixture()
    if target == "evidence":
        next(iter(s.values())).raw_response = {"tampered": True}
    elif target == "submission":
        subs[1]["payload"]["final_answer"]["price_return_pct"] = 99
    else:
        c = c.model_copy(update={"title": "tampered"})
    with pytest.raises(ValueError, match="integrity"):
        run(c, s, subs)


def test_self_consistent_forged_reference_answer_rejected():
    c, s, subs = fixture()
    ref = c.reference_answer.model_copy(update={"answer": {"start_price": 1, "end_price": 2, "price_return_pct": 100}})
    c = c.model_copy(update={"reference_answer": ref})
    c = c.model_copy(update={"integrity_sha256": challenge_integrity_hash(c)})
    with pytest.raises(ValueError, match="disagrees"):
        run(c, s, subs)


def test_unverifiable_prose_and_invalid_citations_are_not_verified():
    c, s, subs = fixture()
    subs[1]["payload"]["claims"][0]["value"] = 20
    subs[1]["payload"]["claims"][0]["evidence_reference_ids"] = ["invented"]
    rehash(subs[1])
    report = run(c, s, subs)
    claim = next(r for r in report["rankings"] if r["agent_id"] == "knight")["verification"]["claims"][0]
    assert claim["status"] == "unverifiable"
    assert not claim["evidence_valid"]


def test_correction_rewards_repaired_fields_and_missing_usage_gets_no_credit():
    c, s, subs = fixture()
    subs[0]["payload"]["final_answer"]["price_return_pct"] = 99
    subs[1]["payload"].pop("execution_statistics")
    rehash(subs[0]); rehash(subs[1])
    r = next(r for r in run(c, s, subs)["rankings"] if r["agent_id"] == "knight")
    assert r["components"]["error_correction"] == "10.000000"
    assert r["components"]["execution_efficiency"] == "0.000000"


def test_duplicate_unlocked_and_missing_submissions_rejected():
    c, s, subs = fixture()
    with pytest.raises(ValueError, match="ambiguous"):
        run(c, s, subs + [subs[0]])
    subs[0]["locked"] = False
    with pytest.raises(ValueError, match="unlocked"):
        run(c, s, subs)
    with pytest.raises(ValueError, match="requires"):
        run(c, s, subs[1:])


def test_numeric_tolerance_boundaries_and_strict_types():
    c, _, _ = fixture()
    crit = c.verification_criteria
    assert matches(20.01, 20, crit)
    assert not matches(20.01001, 20, crit)
    assert not matches(True, 1, crit)
    assert not matches("20", 20, crit)
    assert not matches(float("nan"), 20, crit)


def test_rehashed_challenge_cannot_change_scoring_tolerance():
    challenge, snapshots, submissions = fixture()
    criteria = challenge.verification_criteria.model_copy(update={"tolerance": 1000})
    changed = challenge.model_copy(update={"verification_criteria": criteria})
    changed = changed.model_copy(update={"integrity_sha256": challenge_integrity_hash(changed)})
    with pytest.raises(ValueError, match="pinned evaluation policy"):
        run(changed, snapshots, submissions)
