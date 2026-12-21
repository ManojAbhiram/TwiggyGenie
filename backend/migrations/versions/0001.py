"""Initial account, credential, operation and catalogue storage."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    col = sa.Column
    op.create_table(
        "accounts",
        col("id", sa.String(48), primary_key=True),
        col("email", sa.String(254), unique=True),
        col("password_hash", sa.String),
        col("expires", sa.Float, index=True),
        col("state", sa.JSON, nullable=False),
    )

    def owner():
        return col(
            "owner",
            sa.String(48),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )

    op.create_table(
        "credentials",
        col("digest", sa.String(64), primary_key=True),
        owner(),
        col("id", sa.String(48), nullable=False, unique=True),
        col("kind", sa.String, nullable=False),
        col("created", sa.Float, nullable=False),
        col("expires", sa.Float, index=True, nullable=False),
    )
    op.create_table(
        "operations",
        owner(),
        col("id", sa.String(128), primary_key=True),
        col("fingerprint", sa.String(64)),
        col("created", sa.Float),
        col("result", sa.JSON, nullable=False),
    )
    op.create_table(
        "allowances", col("scope", sa.String, primary_key=True), col("spent", sa.Integer, nullable=False)
    )
    op.create_table(
        "restaurants",
        col("id", sa.String, primary_key=True),
        col("city", sa.String, index=True),
        col("data", sa.JSON),
    )
    op.create_table(
        "dishes",
        col("id", sa.String, primary_key=True),
        col("restaurant_id", sa.String, sa.ForeignKey("restaurants.id"), index=True),
        col("data", sa.JSON),
    )


def downgrade():
    for name in ("dishes", "restaurants", "allowances", "operations", "credentials", "accounts"):
        op.drop_table(name)
