"""Menu storage and the original ordering contract must agree on every ID."""

import csv
import hashlib
import json
import os
import sqlite3
import subprocess
import sys

import pytest

from app import db, seed
from app.dish_records import expand_dishes, group_dishes, menu_key

DATA = db.BASE / "data"


def test_grouped_menu_matches_csv_and_original_offers():
    records = json.loads((DATA / "dishes.json").read_text("utf-8"))
    assert len(records) == len({menu_key(row) for row in records}) == 2118
    with (DATA / "dishes.csv").open(encoding="utf-8", newline="") as source:
        for row, record in zip(csv.DictReader(source), records, strict=True):
            variants = json.loads(row.pop("variants") or "[]")
            aliases = row.pop("aliases")
            assert variants == record.get("variants", [])
            assert aliases == ";".join(record.get("aliases", []))
            row["allergens"] = row["allergens"].split(";") if row["allergens"] else []
            assert all(str(value) == str(record[key]) for key, value in row.items())

    _, dishes = seed.read_release()
    assert expand_dishes(records) == dishes
    assert group_dishes(dishes) == records
    # Digest of the supplied flat release after parsing and sorting the JSON keys.
    assert hashlib.sha256(json.dumps(dishes, sort_keys=True).encode()).hexdigest() == (
        "9896063b875c9a03a7d79b759ff5fd5c6bfbb514878874c46c341e387f36cf9b"
    )


def test_exact_duplicates_are_aliases_and_distinct_prices_remain_selectable():
    records = {r["id"]: r for r in json.loads((DATA / "dishes.json").read_text("utf-8"))}
    assert records["D0763"]["aliases"] == ["D0774"]
    assert records["D2284"]["aliases"] == ["D2286"]
    assert records["D0003"]["price"] == 343
    assert [(v["id"], v["price"]) for v in records["D0003"]["variants"]] == [("D0004", 286)]
    original = records["D0001"]
    with pytest.raises(ValueError, match="Conflicting"):
        group_dishes([original, {**original, "id": "D9998", "allergens": ["peanut"]}])


def test_existing_flat_database_migrates_and_rolls_back(tmp_path):
    path = tmp_path / "migration.sqlite"
    env = {
        **os.environ,
        "DATABASE_URL": "sqlite+aiosqlite:///" + path.as_posix(),
        "APP_ENV": "test",
    }

    def migrate(action, version):
        subprocess.run(
            [sys.executable, "-m", "alembic", action, version],
            check=True,
            env=env,
            cwd=db.BASE / "backend",
            timeout=40,
        )

    def rows(conn):
        return [json.loads(row[0]) for row in conn.execute("SELECT data FROM dishes ORDER BY id")]

    restaurants, original = seed.read_release()
    migrate("upgrade", "0001")
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.executemany(
                "INSERT INTO restaurants VALUES (?,?,?)",
                [(r["id"], r["city"], json.dumps(r)) for r in restaurants],
            )
            conn.executemany(
                "INSERT INTO dishes VALUES (?,?,?)",
                [(d["id"], d["restaurant_id"], json.dumps(d)) for d in original],
            )
        migrate("upgrade", "head")
        assert rows(conn) == group_dishes(original)
        with pytest.raises(sqlite3.IntegrityError), conn:
            conn.execute(
                "INSERT INTO dishes VALUES (?,?,?)",
                (
                    "D9999",
                    "R001",
                    json.dumps({**original[0], "id": "D9999", "name": " MYSORE MASALA DOSA "}),
                ),
            )
        migrate("downgrade", "0001")
        assert rows(conn) == original
    finally:
        conn.close()
