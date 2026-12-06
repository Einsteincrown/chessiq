"""One immutable, versioned evaluation per competition."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class EvaluationRecord(Base):
    __tablename__ = "competition_evaluations"
    competition_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("competitions.competition_id"), primary_key=True)
    evaluator_version: Mapped[str] = mapped_column(String(30), nullable=False)
    report: Mapped[dict] = mapped_column(JSONB, nullable=False)
    result_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
