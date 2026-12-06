from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.challenges import ChallengeGenerationConfig, ChallengeGenerationService, ScoringRubric, VerificationCriteria
from app.challenges.models import ChallengeStatus
from app.challenges.service import challenge_integrity_hash, verify_challenge_integrity


def snapshot():
    return {
        "id": uuid4(),
        "asset_identifiers": ["solana"],
        "sha256": "a" * 64,
        "schema_version": "1.0",
        "normalized_dataset": {
            "prices": [
                {"timestamp": "2024-01-02T00:00:00Z", "value": 120.0},
                {"timestamp": "2024-01-01T00:00:00Z", "value": 100.0},
            ],
            "market_caps": [
                {"timestamp": "2024-01-01T00:00:00Z", "value": 1000.0},
                {"timestamp": "2024-01-02T00:00:00Z", "value": 1100.0},
            ],
            "total_volumes": [
                {"timestamp": "2024-01-01T00:00:00Z", "value": 200.0},
                {"timestamp": "2024-01-02T00:00:00Z", "value": 250.0},
            ],
        },
    }


def config(**overrides):
    values = {
        "seed": 42,
        "template_ids": ["price-return-v1"],
        "challenge_count": 1,
        "start_at": datetime(2025, 1, 1, tzinfo=UTC),
    }
    values.update(overrides)
    return ChallengeGenerationConfig(**values)


def test_generator_calculates_price_return_and_hash_deterministically():
    source = snapshot()
    service = ChallengeGenerationService()
    first = service.generate([source], config())[0]
    second = service.generate([source], config())[0]

    assert first.challenge_id == second.challenge_id
    assert first.integrity_sha256 == second.integrity_sha256
    assert first.reference_answer.answer == {
        "start_price": 100.0,
        "end_price": 120.0,
        "price_return_pct": 20.0,
    }
    assert first.historical_start == datetime(2024, 1, 1, tzinfo=UTC)
    assert first.historical_end == datetime(2024, 1, 2, tzinfo=UTC)
    assert first.status == ChallengeStatus.DRAFT
    assert verify_challenge_integrity(first)
    assert challenge_integrity_hash(first) == first.integrity_sha256


def test_seed_changes_deterministic_challenge_identity():
    source = snapshot()
    service = ChallengeGenerationService()
    one = service.generate([source], config(seed=1))[0]
    two = service.generate([source], config(seed=2))[0]
    assert one.challenge_id != two.challenge_id
    assert one.reference_answer.answer == two.reference_answer.answer


def test_generator_selects_market_cap_and_volume_calculators():
    source = snapshot()
    service = ChallengeGenerationService()
    cap = service.generate([source], config(template_ids=["market-cap-change-v1"]))[0]
    volume = service.generate([source], config(template_ids=["volume-change-v1"]))[0]
    assert cap.reference_answer.answer["market_cap_change_pct"] == pytest.approx(10.0)
    assert volume.reference_answer.answer["volume_change_pct"] == pytest.approx(25.0)


def test_generator_rejects_missing_or_unsupported_evidence():
    service = ChallengeGenerationService()
    with pytest.raises(ValueError, match="at least one evidence"):
        service.generate([], config())
    invalid = snapshot()
    invalid["normalized_dataset"]["prices"] = [{"timestamp": "2024-01-01T00:00:00Z", "value": 100}]
    with pytest.raises(ValueError, match="enough valid data"):
        service.generate([invalid], config())


def test_domain_validation_checks_weights_tolerance_and_tampering():
    with pytest.raises(ValidationError, match="sum to 1"):
        ScoringRubric(accuracy_weight=0.8, evidence_weight=0.2, reasoning_weight=0.2)
    with pytest.raises(ValidationError, match="require a tolerance"):
        VerificationCriteria(answer_schema={}, required_fields=["value"], comparison="relative")
    challenge = ChallengeGenerationService().generate([snapshot()], config())[0]
    tampered = challenge.model_copy(update={"title": "Modified challenge"})
    assert challenge_integrity_hash(tampered) != challenge.integrity_sha256
    assert not verify_challenge_integrity(tampered)
