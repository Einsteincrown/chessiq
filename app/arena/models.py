"""Persistent, append-oriented competition and debate records."""
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CompetitionRecord(Base):
    __tablename__ = "competitions"
    __table_args__ = (Index("ix_competitions_status_created", "status", "created_at"),)
    competition_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    challenge_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    challenge_public: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    evidence_snapshot_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    participant_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    configuration_version: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    integrity_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    failure_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class CompetitionParticipantRecord(Base):
    __tablename__ = "competition_participants"
    __table_args__ = (UniqueConstraint("competition_id", "agent_id", name="uq_competition_participant"),)
    participant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    competition_id: Mapped[UUID] = mapped_column(ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    research_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))


class CompetitionRoundRecord(Base):
    __tablename__ = "competition_rounds"
    __table_args__ = (UniqueConstraint("competition_id", "round_number", name="uq_competition_round"),)
    round_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    competition_id: Mapped[UUID] = mapped_column(ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False, index=True)
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    round_type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CompetitionSubmissionRecord(Base):
    __tablename__ = "competition_submissions"
    __table_args__ = (UniqueConstraint("competition_id", "agent_id", "submission_type", "version", name="uq_competition_submission"),
                      Index("ix_competition_submissions_comp", "competition_id", "created_at"))
    submission_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    competition_id: Mapped[UUID] = mapped_column(ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(30), nullable=False)
    submission_type: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    integrity_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    locked: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CompetitionEventRecord(Base):
    __tablename__ = "competition_events"
    __table_args__ = (UniqueConstraint("competition_id", "sequence_number", name="uq_competition_event_sequence"),
                      Index("ix_competition_events_comp_seq", "competition_id", "sequence_number"))
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    competition_id: Mapped[UUID] = mapped_column(ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
