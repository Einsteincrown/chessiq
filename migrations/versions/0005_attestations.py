"""Persist signed devnet commitments before broadcasting."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_attestations"
down_revision = "0004_evaluation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("solana_attestations",
        sa.Column("competition_id", sa.Uuid(), sa.ForeignKey("competition_evaluations.competition_id"), primary_key=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("signature", sa.String(100), nullable=False, unique=True),
        sa.Column("signer", sa.String(50), nullable=False),
        sa.Column("signed_transaction", sa.Text(), nullable=False),
        sa.Column("last_valid_block_height", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("verification", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.execute("""CREATE FUNCTION protect_attestation_commitment() RETURNS trigger AS $$
        BEGIN
        IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'attestations cannot be deleted'; END IF;
        IF NEW.payload IS DISTINCT FROM OLD.payload OR NEW.signature <> OLD.signature
           OR NEW.signer <> OLD.signer OR NEW.signed_transaction <> OLD.signed_transaction
           OR NEW.competition_id <> OLD.competition_id
           OR NEW.last_valid_block_height <> OLD.last_valid_block_height
           OR NEW.created_at <> OLD.created_at
           OR (OLD.status = 'finalized' AND NEW.status <> 'finalized') THEN
           RAISE EXCEPTION 'attestation commitments are immutable';
        END IF;
        RETURN NEW;
        END; $$ LANGUAGE plpgsql""")
    op.execute("""CREATE TRIGGER attestation_commitment_immutable BEFORE UPDATE OR DELETE ON solana_attestations
        FOR EACH ROW EXECUTE FUNCTION protect_attestation_commitment()""")


def downgrade():
    op.execute("DROP TRIGGER attestation_commitment_immutable ON solana_attestations")
    op.execute("DROP FUNCTION protect_attestation_commitment()")
    op.drop_table("solana_attestations")
