"""Public competition contracts; private reference answers are stripped at ingress."""
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agents.schemas import AgentId
from app.challenges.models import Challenge


class CompetitionStatus(StrEnum):
    CREATED = "CREATED"
    INITIALIZING = "INITIALIZING"
    RESEARCH = "RESEARCH"
    CROSS_EXAMINATION = "CROSS_EXAMINATION"
    DEFENSE = "DEFENSE"
    CORRECTION = "CORRECTION"
    FINAL_SUBMISSION = "FINAL_SUBMISSION"
    AWAITING_EVALUATION = "AWAITING_EVALUATION"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class CompetitionConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str = Field(default="1.0", min_length=1, max_length=30)
    participants: list[AgentId] = Field(default_factory=lambda: list(AgentId), min_length=2, max_length=3)
    per_agent_token_budget: int = Field(default=4800, ge=256, le=16000)
    total_token_budget: int = Field(default=14400, ge=512, le=48000)
    round_timeout_seconds: int = Field(default=300, ge=10, le=1800)
    max_objections_per_agent: int = Field(default=5, ge=1, le=12)
    temperature: float = Field(default=0.2, ge=0, le=1)

    @field_validator("participants")
    @classmethod
    def unique_agents(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("participants must be unique")
        return value

    @model_validator(mode="after")
    def sufficient_total_budget(self):
        if self.total_token_budget < self.per_agent_token_budget:
            raise ValueError("total token budget must be at least the per-agent budget")
        return self


class CompetitionCreate(BaseModel):
    challenge: Challenge
    evidence_snapshot_ids: list[UUID] = Field(min_length=1, max_length=8)
    configuration: CompetitionConfiguration = Field(default_factory=CompetitionConfiguration)
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")


class CompetitionOut(BaseModel):
    competition_id: UUID
    challenge_id: UUID
    participants: list[str]
    configuration_version: str
    status: CompetitionStatus
    integrity_sha256: str
    created_at: datetime
    updated_at: datetime
    failure_message: str | None = None


class CompetitionEventOut(BaseModel):
    sequence_number: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class CompetitionParticipant(BaseModel):
    agent_id: AgentId
    status: str = "joined"
    research_run_id: UUID | None = None


class CompetitionRound(BaseModel):
    round_number: int = Field(ge=1, le=5)
    round_type: str
    status: str
    payload: dict[str, Any] = Field(default_factory=dict)


class AgentSubmission(BaseModel):
    agent_id: AgentId
    submission_id: UUID
    claims: list[dict[str, Any]] = Field(default_factory=list)
    evidence_references: list[dict[str, Any]] = Field(default_factory=list)
    integrity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ClaimChallenge(BaseModel):
    claim_id: UUID
    explanation: str = Field(min_length=1, max_length=2000)
    evidence_reference_ids: list[UUID] = Field(default_factory=list)


class AgentRebuttal(BaseModel):
    claim_id: UUID
    action: str = Field(pattern=r"^(DEFEND|ACKNOWLEDGE_ERROR|REQUEST_CLARIFICATION|PROVIDE_ADDITIONAL_EVIDENCE|WITHDRAW_CLAIM)$")
    explanation: str = Field(min_length=1, max_length=2000)
    evidence_reference_ids: list[UUID] = Field(default_factory=list)


class ClaimCorrection(BaseModel):
    claim_id: UUID
    original_claim: dict[str, Any]
    revised_claim: dict[str, Any] | None = None
    reason: str = Field(min_length=1, max_length=2000)
    objection_id: UUID | None = None
    version: int = Field(ge=2)
    corrected_at: datetime


class FinalSubmission(BaseModel):
    agent_id: AgentId
    factual_claims: list[dict[str, Any]]
    verified_evidence_references: list[dict[str, Any]]
    final_answer: dict[str, Any]
    withdrawn_claims: list[dict[str, Any]] = Field(default_factory=list)
    remaining_uncertainties: list[str] = Field(default_factory=list)
    methodology: list[str]
    execution_statistics: dict[str, Any] = Field(default_factory=dict)
    integrity_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class CompetitionEvent(BaseModel):
    competition_id: UUID
    sequence_number: int = Field(ge=1)
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class CompetitionTranscript(BaseModel):
    competition: CompetitionOut
    timeline: list[CompetitionEvent]
    rounds: list[CompetitionRound]
    submissions: list[AgentSubmission] = Field(default_factory=list)


class CompetitionStart(BaseModel):
    pass
