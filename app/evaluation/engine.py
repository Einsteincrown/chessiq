"""Versioned deterministic verification. No provider calls or natural-language judging."""
import hashlib
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any

from app.challenges.models import Challenge
from app.challenges.service import DEFAULT_TEMPLATES, _canonical, challenge_integrity_hash
from app.evidence import snapshot_payload

VERSION = "1.0"
WEIGHTS = {"factual_accuracy": 40, "evidence_quality": 25,
           "analytical_consistency": 20, "error_correction": 10, "execution_efficiency": 5}
METRICS = {"price-return-v1": ("prices", "price", "price_return_pct"),
           "volume-change-v1": ("total_volumes", "volume", "volume_change_pct"),
           "market-cap-change-v1": ("market_caps", "market_cap", "market_cap_change_pct")}


def digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("a finite JSON number is required")
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("invalid number") from exc
    if not result.is_finite():
        raise ValueError("non-finite number")
    return result


def matches(actual, expected, criteria):
    try:
        a, b = number(actual), number(expected)
    except ValueError:
        return False
    if criteria.comparison == "exact":
        return a == b
    tolerance = Decimal(str(criteria.tolerance))
    return abs(a - b) <= (tolerance * abs(b) if criteria.comparison == "relative" else tolerance)


def reference_values(challenge, snapshots):
    """Recompute supported answers independently of the private answer supplied by callers."""
    if challenge_integrity_hash(challenge) != challenge.integrity_sha256:
        raise ValueError("challenge integrity check failed")
    if challenge.template_id not in METRICS or challenge.template_version != "1.0" or len(challenge.evidence) != 1:
        raise ValueError("unsupported evaluator template/version or evidence cardinality")
    metric, prefix, change = METRICS[challenge.template_id]
    template = next(item for item in DEFAULT_TEMPLATES if item.template_id == challenge.template_id)
    criteria = challenge.verification_criteria
    if (criteria.comparison != "absolute" or criteria.tolerance != template.tolerance
            or criteria.criteria_version != "1.0" or challenge.category != template.category
            or challenge.difficulty != template.difficulty or criteria.answer_schema != template.answer_schema
            or challenge.expected_response_schema != template.answer_schema):
        raise ValueError("challenge differs from the pinned evaluation policy")
    evidence = challenge.evidence[0]
    snapshot = snapshots.get(str(evidence.snapshot_id))
    if snapshot is None or snapshot.sha256.lower() != evidence.sha256.lower():
        raise ValueError("challenge evidence is missing or mismatched")
    if digest(snapshot_payload(snapshot)) != snapshot.sha256:
        raise ValueError("evidence integrity check failed")
    if not set(challenge.asset_identifiers).issubset(snapshot.asset_identifiers):
        raise ValueError("evidence asset mismatch")
    from datetime import datetime
    points = snapshot.normalized_dataset.get(metric, [])
    ordered = sorted(points, key=lambda x: datetime.fromisoformat(x["timestamp"].replace("Z", "+00:00")))
    if len(ordered) < 2:
        raise ValueError("insufficient observations")
    stamps = [datetime.fromisoformat(p["timestamp"].replace("Z", "+00:00")) for p in ordered]
    if any(s.tzinfo is None for s in stamps) or len(set(stamps)) != len(stamps):
        raise ValueError("invalid or duplicate observation timestamps")
    if stamps[0] != challenge.historical_start or stamps[-1] != challenge.historical_end:
        raise ValueError("challenge observation range mismatch")
    first, last = number(ordered[0]["value"]), number(ordered[-1]["value"])
    if first == 0:
        raise ValueError("zero initial observation")
    expected = {f"start_{prefix}": first, f"end_{prefix}": last, change: (last-first)/first*100}
    if set(challenge.verification_criteria.required_fields) != set(expected):
        raise ValueError("unsupported verification fields")
    # A self-consistent client-supplied hash is not a trusted answer key.
    if any(not matches(challenge.reference_answer.answer.get(k), v, challenge.verification_criteria) for k, v in expected.items()):
        raise ValueError("private reference answer disagrees with evidence")
    return expected, metric, stamps


def verify_payload(payload, expected, metric, stamps, challenge, snapshots):
    criteria = challenge.verification_criteria
    answer = payload.get("final_answer", {})
    if not isinstance(answer, dict) or not isinstance(payload.get("claims", []), list) or not isinstance(payload.get("evidence_references", []), list):
        raise ValueError("invalid structured submission")
    fields = {key: matches(answer.get(key), value, criteria) for key, value in expected.items()}
    refs = payload.get("evidence_references", [])
    ref_ids = [str(r.get("reference_id")) for r in refs if isinstance(r, dict)]
    valid_refs = set()
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        snap = snapshots.get(str(ref.get("snapshot_id")))
        if snap is None or str(ref.get("snapshot_id")) not in {str(e.snapshot_id) for e in challenge.evidence}:
            continue
        try:
            from datetime import datetime
            cited = [datetime.fromisoformat(t.replace("Z", "+00:00")) for t in ref.get("observation_timestamps", [])]
        except (TypeError, ValueError):
            continue
        rid = str(ref.get("reference_id"))
        if (rid != "None" and ref_ids.count(rid) == 1 and ref.get("metric") == metric
                and ref.get("snapshot_sha256") == snap.sha256 and all(t in stamps for t in cited)
                and stamps[0] in cited and stamps[-1] in cited):
            valid_refs.add(rid)
    claims = payload.get("claims", [])
    reports = []
    claim_ids = [str(c.get("claim_id")) for c in claims if isinstance(c, dict)]
    for claim in claims:
        if not isinstance(claim, dict):
            reports.append({"status": "unverifiable", "evidence_valid": False, "consistent": False})
            continue
        value = claim.get("value")
        field = value.get("field") if isinstance(value, dict) else None
        field = field if isinstance(field, str) else None
        actual = value.get("value") if isinstance(value, dict) else None
        citations = claim.get("evidence_reference_ids", [])
        evidence_valid = isinstance(citations, list) and bool(citations) and set(map(str, citations)).issubset(valid_refs)
        unique = claim_ids.count(str(claim.get("claim_id"))) == 1 and claim.get("claim_id") is not None
        supported = field in expected and unique
        correct = supported and evidence_valid and matches(actual, expected[field], criteria)
        consistent = supported and evidence_valid and matches(actual, answer.get(field), criteria) if field in answer else False
        reports.append({"claim_id": claim.get("claim_id"), "field": field,
                        "status": "verified" if correct else ("incorrect" if supported else "unverifiable"),
                        "evidence_valid": evidence_valid, "consistent": bool(consistent)})
    count = max(len(reports), 1)
    return {"answer_fields": fields, "claims": reports,
            "answer_accuracy": sum(fields.values()) / len(fields),
            "claim_accuracy": sum(r["status"] == "verified" for r in reports) / count,
            "evidence_quality": sum(r["evidence_valid"] for r in reports) / count,
            "analytical_consistency": sum(r["consistent"] for r in reports) / count}


def evaluate(challenge: Challenge, snapshots: dict, participants: list[str], submissions: list[dict], token_budget: int):
    expected, metric, stamps = reference_values(challenge, snapshots)
    if len(set(participants)) != len(participants) or token_budget <= 0:
        raise ValueError("invalid participants or budget")
    grouped = {}
    commitments = []
    for sub in submissions:
        key = (sub["agent_id"], sub["submission_type"])
        if key in grouped or sub["agent_id"] not in participants or not sub.get("locked"):
            raise ValueError("ambiguous, unauthorized, or unlocked submission")
        if digest(sub["payload"]) != sub["integrity_sha256"]:
            raise ValueError("submission integrity check failed")
        grouped[key] = sub["payload"]
        commitments.append({"agent_id": key[0], "type": key[1], "sha256": sub["integrity_sha256"]})
    results = []
    for agent in sorted(participants):
        if (agent, "initial") not in grouped or (agent, "final") not in grouped:
            raise ValueError("each participant requires locked initial and final submissions")
        initial = verify_payload(grouped[agent, "initial"], expected, metric, stamps, challenge, snapshots)
        final_payload = grouped[agent, "final"]
        final = verify_payload(final_payload, expected, metric, stamps, challenge, snapshots)
        bad_fields = [key for key, ok in initial["answer_fields"].items() if not ok]
        correction = (sum(final["answer_fields"][k] for k in bad_fields) / len(bad_fields)
                      if bad_fields else final["answer_accuracy"])
        # Usage is attached by the server, never accepted from agent assertions.
        statistics = final_payload.get("execution_statistics", {})
        tokens = statistics.get(agent) if isinstance(statistics, dict) else None
        efficiency = 0
        if isinstance(tokens, int) and not isinstance(tokens, bool) and 0 <= tokens <= token_budget:
            efficiency = (1 - tokens / token_budget) * final["answer_accuracy"]
        components = {"factual_accuracy": (final["answer_accuracy"] + final["claim_accuracy"]) / 2,
                      "evidence_quality": final["evidence_quality"],
                      "analytical_consistency": final["analytical_consistency"],
                      "error_correction": correction, "execution_efficiency": efficiency}
        weighted = {k: str((Decimal(str(v)) * WEIGHTS[k]).quantize(Decimal("0.000001"), rounding=ROUND_HALF_EVEN))
                    for k, v in components.items()}
        score = sum(Decimal(v) for v in weighted.values())
        results.append({"agent_id": agent, "score": str(score), "components": weighted,
                        "verification": final, "initial_answer_fields": initial["answer_fields"]})
    results.sort(key=lambda r: (-Decimal(r["score"]), r["agent_id"]))
    for i, item in enumerate(results):
        item["rank"] = 1 + sum(Decimal(other["score"]) > Decimal(item["score"]) for other in results)
    report = {"evaluator_version": VERSION, "weights": WEIGHTS, "challenge_sha256": challenge.integrity_sha256,
              "evidence_commitments": sorted([{"snapshot_id": str(e.snapshot_id), "sha256": e.sha256} for e in challenge.evidence], key=lambda e: e["snapshot_id"]),
              "submission_commitments": sorted(commitments, key=lambda c: (c["agent_id"], c["type"])),
              "rankings": results, "winner_ids": [r["agent_id"] for r in results if r["rank"] == 1],
              "limitations": ["Only structured numeric claims with value={field,value} are factually verifiable; prose is not judged.",
                              "Consistency checks compare structured claims with answers, not prose methodology.",
                              "Correction measures initially incorrect answer fields repaired in the final submission."]}
    return report
