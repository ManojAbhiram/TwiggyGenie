"""Queue order events atomically with the simulated receipt."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.create_table(
        "order_mail",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "owner",
            sa.String(48),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("order_id", sa.String(48), nullable=False),
        sa.Column("event", sa.String(16), nullable=False),
        sa.Column("due", sa.Float, nullable=False, index=True),
        sa.Column("attempts", sa.Integer, nullable=False),
    )


def downgrade():
    op.drop_table("order_mail")
