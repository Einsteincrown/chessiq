"""Validated, versioned domain schemas for reproducible research challenges."""

from datetime import UTC, datetime
from enum import StrEnum
from math import isfinite
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ChallengeCategory(StrEnum):
    PRICE_MOVEMENT = "price_movement"
    MARKET_CAP_MOVEMENT = "market_cap_movement"
    VOLUME_MOVEMENT = "volume_movement"
    CROSS_ASSET_COMPARISON = "cross_asset_comparison"
    VOLATILITY = "volatility"
    DATA_QUALITY = "data_quality"


class ChallengeDifficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    EXPERT = "expert"


class ChallengeStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"


class ChallengeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChallengeEvidence(ChallengeModel):
    snapshot_id: UUID
    asset_identifiers: list[str] = Field(min_length=1)
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    schema_version: str = Field(min_length=1, max_length=30)

    @field_validator("asset_identifiers")
    @classmethod
    def unique_assets(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("asset identifiers must not be empty")
        if len(set(value)) != len(value):
            raise ValueError("asset identifiers must be unique")
        return value


class ReferenceAnswer(ChallengeModel):
    answer: dict[str, Any]
    methodology: str = Field(min_length=1, max_length=4000)
    evidence_snapshot_ids: list[UUID] = Field(min_length=1)
    calculated_at: datetime

    @field_validator("calculated_at")
    @classmethod
    def utc_calculation_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("calculated_at must be timezone-aware")
        return value.astimezone(UTC)


class VerificationCriteria(ChallengeModel):
    answer_schema: dict[str, Any]
    required_fields: list[str] = Field(min_length=1)
    tolerance: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    comparison: str = Field(default="absolute", pattern=r"^(absolute|relative|exact)$")
    criteria_version: str = Field(default="1.0", min_length=1, max_length=30)

    @model_validator(mode="after")
    def tolerance_matches_comparison(self):
        if self.comparison == "exact" and self.tolerance is not None:
            raise ValueError("exact comparison cannot define a numerical tolerance")
        if self.comparison != "exact" and self.tolerance is None:
            raise ValueError("absolute and relative comparisons require a tolerance")
        if not self.required_fields or len(set(self.required_fields)) != len(self.required_fields):
            raise ValueError("required_fields must be non-empty and unique")
        return self


class ScoringRubric(ChallengeModel):
    max_score: float = Field(default=100, gt=0, allow_inf_nan=False)
    accuracy_weight: float = Field(default=0.7, ge=0, le=1, allow_inf_nan=False)
    evidence_weight: float = Field(default=0.2, ge=0, le=1, allow_inf_nan=False)
    reasoning_weight: float = Field(default=0.1, ge=0, le=1, allow_inf_nan=False)
    rubric_version: str = Field(default="1.0", min_length=1, max_length=30)

    @model_validator(mode="after")
    def weights_sum_to_one(self):
        if abs(self.accuracy_weight + self.evidence_weight + self.reasoning_weight - 1.0) > 1e-9:
            raise ValueError("scoring weights must sum to 1")
        return self


class ChallengeTemplate(ChallengeModel):
    template_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.-]+$")
    version: str = Field(min_length=1, max_length=30)
    category: ChallengeCategory
    difficulty: ChallengeDifficulty
    title_template: str = Field(min_length=1, max_length=200)
    description_template: str = Field(min_length=1, max_length=2000)
    question_template: str = Field(min_length=1, max_length=1000)
    answer_schema: dict[str, Any]
    required_fields: list[str] = Field(min_length=1)
    tolerance: float = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def valid_required_fields(self):
        if len(set(self.required_fields)) != len(self.required_fields):
            raise ValueError("required_fields must be unique")
        if not set(self.required_fields).issubset(self.answer_schema.get("required", [])):
            raise ValueError("required_fields must appear in answer_schema.required")
        return self


class ChallengeGenerationConfig(ChallengeModel):
    seed: int = Field(ge=0, le=2**63 - 1)
    template_ids: list[str] = Field(min_length=1)
    challenge_count: int = Field(default=1, ge=1, le=100)
    start_at: datetime
    scoring_rubric: ScoringRubric = Field(default_factory=ScoringRubric)

    @field_validator("start_at")
    @classmethod
    def utc_start_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("start_at must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("template_ids")
    @classmethod
    def unique_templates(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("template_ids must be unique")
        return value


class Challenge(ChallengeModel):
    challenge_id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    category: ChallengeCategory
    difficulty: ChallengeDifficulty
    asset_identifiers: list[str] = Field(min_length=1)
    historical_start: datetime
    historical_end: datetime
    evidence: list[ChallengeEvidence] = Field(min_length=1)
    research_question: str = Field(min_length=1, max_length=1000)
    expected_response_schema: dict[str, Any]
    reference_answer: ReferenceAnswer
    verification_criteria: VerificationCriteria
    scoring_rubric: ScoringRubric
    generation_seed: int = Field(ge=0, le=2**63 - 1)
    template_id: str = Field(min_length=1, max_length=100)
    template_version: str = Field(min_length=1, max_length=30)
    created_at: datetime
    integrity_sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    status: ChallengeStatus = ChallengeStatus.DRAFT

    @field_validator("historical_start", "historical_end", "created_at")
    @classmethod
    def utc_timestamps(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("challenge timestamps must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("asset_identifiers")
    @classmethod
    def valid_assets(cls, value: list[str]) -> list[str]:
        if any(not asset.strip() for asset in value) or len(set(value)) != len(value):
            raise ValueError("asset identifiers must be non-empty and unique")
        return value

    @model_validator(mode="after")
    def consistent_evidence_and_range(self):
        if self.historical_start >= self.historical_end:
            raise ValueError("historical_start must precede historical_end")
        if self.reference_answer.evidence_snapshot_ids != [item.snapshot_id for item in self.evidence]:
            raise ValueError("reference answer evidence IDs must match challenge evidence")
        evidence_assets = {asset for item in self.evidence for asset in item.asset_identifiers}
        if not set(self.asset_identifiers).issubset(evidence_assets):
            raise ValueError("challenge assets must be present in associated evidence")
        if not set(self.verification_criteria.required_fields).issubset(self.expected_response_schema.get("required", [])):
            raise ValueError("verification fields must be required by the expected response schema")
        return self


def finite_number(value: Any, field_name: str) -> float:
    """Convert an answer value into a finite float with a useful validation error."""
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be numeric") from exc
    if not isfinite(result):
        raise ValueError(f"{field_name} must be finite")
    return result
