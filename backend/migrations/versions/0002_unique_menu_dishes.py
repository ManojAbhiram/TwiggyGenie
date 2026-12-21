"""Group same-name menu offers while retaining every historical dish ID."""

import sqlalchemy as sa
from alembic import op

from app.dish_records import expand_dishes, group_dishes

revision = "0002"
down_revision = "0001"
INDEX = "uq_menu_dish_name"
dishes = sa.table(
    "dishes",
    sa.column("id", sa.String),
    sa.column("restaurant_id", sa.String),
    sa.column("data", sa.JSON),
)


def read(conn):
    rows = {}
    for key, restaurant, row in conn.execute(sa.select(dishes)):
        if row["id"] != key or row["restaurant_id"] != restaurant:
            raise ValueError(f"Dish key mismatch for {key}. Repair before migration.")
        rows[key] = row
    return rows


def update(conn, records):
    if records:
        conn.execute(
            dishes.update()
            .where(dishes.c.id == sa.bindparam("target"))
            .values(data=sa.bindparam("record")),
            [{"target": row["id"], "record": row} for row in records],
        )


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        conn.execute(sa.text("LOCK TABLE dishes IN SHARE ROW EXCLUSIVE MODE"))
    previous = read(conn)
    grouped = group_dishes(previous.values())
    if {row["id"]: row for row in expand_dishes(grouped)} != previous:
        raise ValueError("The normalized menu must reproduce every original offer.")
    merged = sorted(previous.keys() - {row["id"] for row in grouped})
    update(conn, [row for row in grouped if row != previous[row["id"]]])
    if merged:
        conn.execute(dishes.delete().where(dishes.c.id.in_(merged)))
    op.create_index(
        INDEX, "dishes", ["restaurant_id", sa.text("lower(trim(data ->> 'name'))")], unique=True
    )


def downgrade():
    conn = op.get_bind()
    op.drop_index(INDEX, table_name="dishes")
    grouped = read(conn)
    rows = expand_dishes(grouped.values())
    update(conn, [row for row in rows if row["id"] in grouped and row != grouped[row["id"]]])
    extras = [
        {"id": row["id"], "restaurant_id": row["restaurant_id"], "data": row}
        for row in rows
        if row["id"] not in grouped
    ]
    if extras:
        conn.execute(dishes.insert(), extras)
