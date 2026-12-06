"""Create immutable evidence snapshot storage."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_evidence"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evidence_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("source_endpoint", sa.String(500), nullable=False),
        sa.Column("request_parameters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("asset_identifiers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_response", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("normalized_dataset", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("schema_version", sa.String(30), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute("""
      CREATE OR REPLACE FUNCTION reject_evidence_snapshot_mutation() RETURNS trigger AS $$
      BEGIN RAISE EXCEPTION 'completed evidence snapshots are immutable'; END;
      $$ LANGUAGE plpgsql;
    """)
    op.execute("""
      CREATE TRIGGER evidence_snapshots_immutable BEFORE UPDATE OR DELETE ON evidence_snapshots
      FOR EACH ROW EXECUTE FUNCTION reject_evidence_snapshot_mutation();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS evidence_snapshots_immutable ON evidence_snapshots")
    op.execute("DROP FUNCTION IF EXISTS reject_evidence_snapshot_mutation()")
    op.drop_table("evidence_snapshots")
