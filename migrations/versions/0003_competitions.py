"""Persist competitions, round checkpoints, locked submissions, and sequence events."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_competitions"
down_revision = "0002_agent_research"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("competitions",
        sa.Column("competition_id", sa.Uuid(), primary_key=True), sa.Column("challenge_id", sa.Uuid(), nullable=False),
        sa.Column("challenge_public", postgresql.JSONB(), nullable=False), sa.Column("evidence_snapshot_ids", postgresql.JSONB(), nullable=False),
        sa.Column("participant_ids", postgresql.JSONB(), nullable=False), sa.Column("configuration", postgresql.JSONB(), nullable=False),
        sa.Column("configuration_version", sa.String(30), nullable=False), sa.Column("status", sa.String(40), nullable=False),
        sa.Column("integrity_sha256", sa.String(64), nullable=False), sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("failure_message", sa.Text()), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_competitions_status_created", "competitions", ["status", "created_at"])
    op.create_index("ix_competitions_challenge_id", "competitions", ["challenge_id"])
    op.create_index("ix_competitions_status", "competitions", ["status"])
    op.create_table("competition_participants",
        sa.Column("participant_id", sa.Uuid(), primary_key=True),
        sa.Column("competition_id", sa.Uuid(), sa.ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.String(30), nullable=False), sa.Column("status", sa.String(30), nullable=False),
        sa.Column("research_run_id", sa.Uuid()),
        sa.UniqueConstraint("competition_id", "agent_id", name="uq_competition_participant"))
    op.create_index("ix_competition_participants_competition_id", "competition_participants", ["competition_id"])
    op.create_table("competition_rounds",
        sa.Column("round_id", sa.Uuid(), primary_key=True), sa.Column("competition_id", sa.Uuid(), sa.ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False), sa.Column("round_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(30), nullable=False), sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False), sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("competition_id", "round_number", name="uq_competition_round"))
    op.create_index("ix_competition_rounds_competition_id", "competition_rounds", ["competition_id"])
    op.create_table("competition_submissions",
        sa.Column("submission_id", sa.Uuid(), primary_key=True), sa.Column("competition_id", sa.Uuid(), sa.ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.String(30), nullable=False), sa.Column("submission_type", sa.String(30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False), sa.Column("source_run_id", sa.Uuid()), sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("integrity_sha256", sa.String(64), nullable=False), sa.Column("locked", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("competition_id", "agent_id", "submission_type", "version", name="uq_competition_submission"))
    op.create_index("ix_competition_submissions_comp", "competition_submissions", ["competition_id", "created_at"])
    op.create_table("competition_events",
        sa.Column("event_id", sa.Uuid(), primary_key=True), sa.Column("competition_id", sa.Uuid(), sa.ForeignKey("competitions.competition_id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False), sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("competition_id", "sequence_number", name="uq_competition_event_sequence"))
    op.create_index("ix_competition_events_comp_seq", "competition_events", ["competition_id", "sequence_number"])


def downgrade() -> None:
    op.drop_table("competition_events")
    op.drop_index("ix_competition_submissions_comp", table_name="competition_submissions")
    op.drop_table("competition_submissions")
    op.drop_table("competition_rounds")
    op.drop_index("ix_competition_participants_competition_id", table_name="competition_participants")
    op.drop_table("competition_participants")
    op.drop_index("ix_competitions_challenge_id", table_name="competitions")
    op.drop_index("ix_competitions_status", table_name="competitions")
    op.drop_index("ix_competitions_status_created", table_name="competitions")
    op.drop_table("competitions")
