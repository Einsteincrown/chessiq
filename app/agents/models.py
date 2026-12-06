"""Relational persistence for autonomous research executions and replay records."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AgentProfileRecord(Base):
    __tablename__ = "agent_profiles"

    agent_id: Mapped[str] = mapped_column(String(30), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(100), nullable=False)
    strategy: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)


class AgentConfigRecord(Base):
    __tablename__ = "agent_configurations"

    config_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_profiles.agent_id"), nullable=False)
    model_identifier: Mapped[str] = mapped_column(String(200), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AgentExecutionRecord(Base):
    __tablename__ = "agent_executions"
    __table_args__ = (
        UniqueConstraint("agent_id", "challenge_id", "idempotency_key", name="uq_agent_run_idempotency"),
        Index("ix_agent_runs_state_created", "state", "created_at"),
        Index("ix_agent_runs_challenge_agent", "challenge_id", "agent_id"),
    )

    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_profiles.agent_id"), nullable=False)
    challenge_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(30), nullable=False)
    failure_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(Text)
    challenge_public: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    authorized_snapshot_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    model_identifier: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AgentCheckpointRecord(Base):
    __tablename__ = "agent_checkpoints"
    __table_args__ = (Index("ix_agent_checkpoints_run_created", "run_id", "created_at"),)

    checkpoint_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False)
    state: Mapped[str] = mapped_column(String(30), nullable=False)
    checkpoint_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ToolExecutionRecord(Base):
    __tablename__ = "agent_tool_executions"
    __table_args__ = (UniqueConstraint("run_id", "tool_execution_id", name="uq_run_tool_execution"),
                      Index("ix_agent_tools_run", "run_id"))

    record_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False)
    tool_execution_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    input_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ResearchSubmissionRecord(Base):
    __tablename__ = "research_submissions"
    __table_args__ = (UniqueConstraint("run_id", name="uq_submission_per_run"), Index("ix_submissions_challenge", "challenge_id"))

    submission_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(30), nullable=False)
    challenge_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    final_answer: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    calculation_results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    tool_execution_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    methodology: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    assumptions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    limitations: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    execution_duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    model_identifier: Mapped[str] = mapped_column(String(200), nullable=False)
    token_usage: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    integrity_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FactualClaimRecord(Base):
    __tablename__ = "agent_factual_claims"
    __table_args__ = (Index("ix_agent_claim_submission", "submission_id"),)

    claim_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    submission_id: Mapped[UUID] = mapped_column(ForeignKey("research_submissions.submission_id", ondelete="CASCADE"), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    value_json: Mapped[Any | None] = mapped_column(JSONB)
    unit: Mapped[str | None] = mapped_column(String(50))
    evidence_reference_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)


class AgentEvidenceReferenceRecord(Base):
    __tablename__ = "agent_evidence_references"
    __table_args__ = (Index("ix_agent_evidence_ref_snapshot", "snapshot_id"),)

    reference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    submission_id: Mapped[UUID] = mapped_column(ForeignKey("research_submissions.submission_id", ondelete="CASCADE"), nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("evidence_snapshots.id"), nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    metric: Mapped[str] = mapped_column(String(50), nullable=False)
    observation_timestamps: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    tool_execution_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))


class AgentExecutionEventRecord(Base):
    __tablename__ = "agent_execution_events"
    __table_args__ = (Index("ix_agent_events_run_created", "run_id", "created_at"),)

    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
