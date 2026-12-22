"""Optional Google identity and single-use sign-in state. End legacy long web sessions."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.add_column("accounts", sa.Column("google_sub", sa.String(255)))
    op.create_index("ix_accounts_google_sub", "accounts", ["google_sub"], unique=True)
    op.create_table(
        "google_flows",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("expires", sa.Float, nullable=False, index=True),
    )
    op.execute("DELETE FROM credentials WHERE kind = 'web' AND expires - created > 600")


def downgrade():
    op.drop_table("google_flows")
    op.drop_index("ix_accounts_google_sub", table_name="accounts")
    op.drop_column("accounts", "google_sub")
