"""Immutable deterministic evaluation records and locked competition submissions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_evaluation"
down_revision = "0003_competitions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("competition_evaluations",
        sa.Column("competition_id", sa.Uuid(), sa.ForeignKey("competitions.competition_id"), primary_key=True),
        sa.Column("evaluator_version", sa.String(30), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.Column("result_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.execute("""CREATE FUNCTION reject_chessiq_locked_mutation() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'locked ChessIQ records are immutable'; END;
        $$ LANGUAGE plpgsql""")
    op.execute("""CREATE TRIGGER evaluation_immutable BEFORE UPDATE OR DELETE ON competition_evaluations
        FOR EACH ROW EXECUTE FUNCTION reject_chessiq_locked_mutation()""")
    op.execute("""CREATE TRIGGER submission_immutable BEFORE UPDATE OR DELETE ON competition_submissions
        FOR EACH ROW WHEN (OLD.locked) EXECUTE FUNCTION reject_chessiq_locked_mutation()""")


def downgrade():
    op.execute("DROP TRIGGER submission_immutable ON competition_submissions")
    op.execute("DROP TRIGGER evaluation_immutable ON competition_evaluations")
    op.execute("DROP FUNCTION reject_chessiq_locked_mutation()")
    op.drop_table("competition_evaluations")
