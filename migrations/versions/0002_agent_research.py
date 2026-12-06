"""Persist independent autonomous agent research executions."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_agent_research"
down_revision = "0001_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("agent_profiles",
        sa.Column("agent_id", sa.String(30), primary_key=True), sa.Column("name", sa.String(100), nullable=False),
        sa.Column("role", sa.String(100), nullable=False), sa.Column("strategy", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.bulk_insert(sa.table("agent_profiles", sa.column("agent_id", sa.String()), sa.column("name", sa.String()),
        sa.column("role", sa.String()), sa.column("strategy", sa.Text()), sa.column("enabled", sa.Boolean())), [
        {"agent_id": "knight", "name": "Knight", "role": "Research Agent", "strategy": "Explore evidence broadly and trace claims to source observations.", "enabled": True},
        {"agent_id": "bishop", "name": "Bishop", "role": "Analytical Agent", "strategy": "Emphasize quantitative comparisons, statistics, and calculation methodology.", "enabled": True},
        {"agent_id": "rook", "name": "Rook", "role": "Critical Agent", "strategy": "Probe data quality, missing observations, assumptions, and alternatives.", "enabled": True},
    ])
    op.create_table("agent_configurations",
        sa.Column("config_id", sa.Uuid(), primary_key=True),
        sa.Column("agent_id", sa.String(30), sa.ForeignKey("agent_profiles.agent_id"), nullable=False),
        sa.Column("model_identifier", sa.String(200), nullable=False), sa.Column("config_json", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_table("agent_executions",
        sa.Column("run_id", sa.Uuid(), primary_key=True),
        sa.Column("agent_id", sa.String(30), sa.ForeignKey("agent_profiles.agent_id"), nullable=False),
        sa.Column("challenge_id", sa.Uuid(), nullable=False), sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("state", sa.String(30), nullable=False), sa.Column("failure_code", sa.String(50)),
        sa.Column("error_message", sa.Text()), sa.Column("challenge_public", postgresql.JSONB(), nullable=False),
        sa.Column("authorized_snapshot_ids", postgresql.JSONB(), nullable=False),
        sa.Column("model_identifier", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("agent_id", "challenge_id", "idempotency_key", name="uq_agent_run_idempotency"))
    op.create_index("ix_agent_runs_state_created", "agent_executions", ["state", "created_at"])
    op.create_index("ix_agent_runs_challenge_agent", "agent_executions", ["challenge_id", "agent_id"])
    op.create_table("agent_checkpoints",
        sa.Column("checkpoint_id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("state", sa.String(30), nullable=False), sa.Column("checkpoint_json", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_agent_checkpoints_run_created", "agent_checkpoints", ["run_id", "created_at"])
    op.create_table("agent_tool_executions",
        sa.Column("record_id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("tool_execution_id", sa.Uuid(), nullable=False), sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("input_json", postgresql.JSONB(), nullable=False), sa.Column("result_json", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", "tool_execution_id", name="uq_run_tool_execution"))
    op.create_index("ix_agent_tools_run", "agent_tool_executions", ["run_id"])
    op.create_table("research_submissions",
        sa.Column("submission_id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.String(30), nullable=False), sa.Column("challenge_id", sa.Uuid(), nullable=False),
        sa.Column("final_answer", postgresql.JSONB(), nullable=False), sa.Column("methodology", postgresql.JSONB(), nullable=False),
        sa.Column("calculation_results", postgresql.JSONB(), nullable=False), sa.Column("tool_execution_ids", postgresql.JSONB(), nullable=False),
        sa.Column("assumptions", postgresql.JSONB(), nullable=False), sa.Column("limitations", postgresql.JSONB(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False), sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("execution_duration_ms", sa.Integer(), nullable=False), sa.Column("model_identifier", sa.String(200), nullable=False),
        sa.Column("token_usage", postgresql.JSONB()), sa.Column("integrity_sha256", sa.String(64), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", name="uq_submission_per_run"))
    op.create_index("ix_submissions_challenge", "research_submissions", ["challenge_id"])
    op.create_table("agent_factual_claims",
        sa.Column("claim_id", sa.Uuid(), primary_key=True),
        sa.Column("submission_id", sa.Uuid(), sa.ForeignKey("research_submissions.submission_id", ondelete="CASCADE"), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False), sa.Column("value_json", postgresql.JSONB()),
        sa.Column("unit", sa.String(50)), sa.Column("evidence_reference_ids", postgresql.JSONB(), nullable=False))
    op.create_index("ix_agent_claim_submission", "agent_factual_claims", ["submission_id"])
    op.create_table("agent_evidence_references",
        sa.Column("reference_id", sa.Uuid(), primary_key=True),
        sa.Column("submission_id", sa.Uuid(), sa.ForeignKey("research_submissions.submission_id", ondelete="CASCADE"), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), sa.ForeignKey("evidence_snapshots.id"), nullable=False),
        sa.Column("snapshot_sha256", sa.String(64), nullable=False), sa.Column("metric", sa.String(50), nullable=False),
        sa.Column("observation_timestamps", postgresql.JSONB(), nullable=False), sa.Column("tool_execution_id", sa.Uuid()))
    op.create_index("ix_agent_evidence_ref_snapshot", "agent_evidence_references", ["snapshot_id"])
    op.create_table("agent_execution_events",
        sa.Column("event_id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_executions.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False), sa.Column("metadata", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_agent_events_run_created", "agent_execution_events", ["run_id", "created_at"])


def downgrade() -> None:
    for table in ("agent_execution_events", "agent_evidence_references", "agent_factual_claims", "research_submissions",
                  "agent_tool_executions", "agent_checkpoints", "agent_executions", "agent_configurations", "agent_profiles"):
        op.drop_table(table)
