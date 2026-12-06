"""Agent execution states and public structured research result schemas."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.challenges.models import Challenge


class AgentId(StrEnum):
    KNIGHT = "knight"
    BISHOP = "bishop"
    ROOK = "rook"


class AgentRunState(StrEnum):
    CREATED = "created"
    PLANNING = "planning"
    RESEARCHING = "researching"
    TOOL_EXECUTION = "tool_execution"
    VALIDATING = "validating"
    SUBMITTING = "submitting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class AgentRunFailure(StrEnum):
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_RATE_LIMIT = "provider_rate_limit"
    PROVIDER_ERROR = "provider_error"
    INVALID_MODEL_RESPONSE = "invalid_model_response"
    TOOL_ARGUMENTS = "tool_arguments"
    EVIDENCE_UNAVAILABLE = "evidence_unavailable"
    EVIDENCE_CORRUPTED = "evidence_corrupted"
    TOOL_FAILURE = "tool_failure"
    DATABASE_FAILURE = "database_failure"
    BUDGET_EXHAUSTED = "budget_exhausted"
    EXECUTION_TIMEOUT = "execution_timeout"
    CANCELLED = "cancelled"


class AgentProfile(BaseModel):
    model_config = ConfigDict(frozen=True)
    agent_id: AgentId
    name: str
    role: str
    strategy: str


PROFILES = (
    AgentProfile(agent_id=AgentId.KNIGHT, name="Knight", role="Research Agent",
                 strategy="Explore the evidence broadly; identify relevant observations and trace claims to source data."),
    AgentProfile(agent_id=AgentId.BISHOP, name="Bishop", role="Analytical Agent",
                 strategy="Emphasize quantitative comparisons, statistical checks, and calculation methodology."),
    AgentProfile(agent_id=AgentId.ROOK, name="Rook", role="Critical Agent",
                 strategy="Probe data quality, missing observations, assumptions, and alternative interpretations."),
)


class AgentExecutionRequest(BaseModel):
    challenge: Challenge
    evidence_snapshot_ids: list[UUID] = Field(min_length=1, max_length=8)
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")


class FactualClaim(BaseModel):
    claim_id: UUID = Field(default_factory=uuid4)
    statement: str = Field(min_length=1, max_length=1000)
    value: Any | None = None
    unit: str | None = Field(default=None, max_length=50)
    evidence_reference_ids: list[UUID] = Field(min_length=1)


class EvidenceReference(BaseModel):
    reference_id: UUID = Field(default_factory=uuid4)
    snapshot_id: UUID
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    metric: str = Field(min_length=1, max_length=50)
    observation_timestamps: list[datetime] = Field(default_factory=list)
    tool_execution_id: UUID | None = None

    @field_validator("observation_timestamps")
    @classmethod
    def timestamps_utc(cls, values: list[datetime]) -> list[datetime]:
        if any(value.tzinfo is None or value.utcoffset() is None for value in values):
            raise ValueError("observation timestamps must be timezone-aware")
        return [value.astimezone(UTC) for value in values]


class CalculationResult(BaseModel):
    tool_execution_id: UUID
    operation: str
    result: dict[str, Any]
    evidence_reference_ids: list[UUID] = Field(min_length=1)


class ResearchSubmission(BaseModel):
    submission_id: UUID = Field(default_factory=uuid4)
    agent_id: AgentId
    challenge_id: UUID
    final_answer: dict[str, Any]
    claims: list[FactualClaim] = Field(min_length=1)
    evidence_references: list[EvidenceReference] = Field(min_length=1)
    methodology: list[str] = Field(min_length=1, max_length=30)
    calculation_results: list[CalculationResult] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    limitations: list[str] = Field(default_factory=list, max_length=30)
    confidence: float = Field(ge=0, le=1)
    tool_execution_ids: list[UUID] = Field(default_factory=list)
    execution_duration_ms: int = Field(ge=0)
    model_identifier: str = Field(min_length=1, max_length=200)
    token_usage: dict[str, int] | None = None
    submitted_at: datetime
    integrity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    summary: str = Field(min_length=1, max_length=4000)

    @field_validator("submitted_at")
    @classmethod
    def submitted_at_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("submitted_at must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("token_usage")
    @classmethod
    def nonnegative_tokens(cls, value: dict[str, int] | None) -> dict[str, int] | None:
        if value is not None and any(item < 0 for item in value.values()):
            raise ValueError("token usage must be non-negative")
        return value

    @model_validator(mode="after")
    def factual_claims_reference_evidence(self):
        reference_ids = {ref.reference_id for ref in self.evidence_references}
        for claim in self.claims:
            if not set(claim.evidence_reference_ids).issubset(reference_ids):
                raise ValueError("every factual claim must reference attached evidence")
        return self


class AgentRunOut(BaseModel):
    run_id: UUID
    agent_id: AgentId
    challenge_id: UUID
    state: AgentRunState
    failure_code: AgentRunFailure | None = None
    created_at: datetime
    updated_at: datetime
    error_message: str | None = None


class AgentEventOut(BaseModel):
    event_id: UUID
    run_id: UUID
    event_type: str
    created_at: datetime
    metadata: dict[str, Any]


class AgentRunCreated(BaseModel):
    run_id: UUID
    agent_id: AgentId
    challenge_id: UUID
    state: AgentRunState


class AgentProfileOut(AgentProfile):
    pass


def profile_for(agent_id: AgentId) -> AgentProfile:
    return next(profile for profile in PROFILES if profile.agent_id == agent_id)
