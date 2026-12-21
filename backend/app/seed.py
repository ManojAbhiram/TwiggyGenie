"""Validate the full release before writing a single row."""

import asyncio
import json
import sys
from collections import Counter
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from . import db
from .dish_records import expand_dishes, group_dishes


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    rating: float = Field(ge=0, le=5)


class Restaurant(Row):
    id: str = Field(pattern=r"^R\d{3}$")
    city: str
    cuisine: str
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class Dish(Row):
    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[Literal["peanut", "tree_nut", "dairy", "egg", "soy", "gluten", "shellfish"]]
    price: int = Field(gt=0)
    prep_minutes: int = Field(ge=0)


cities = {}


def validate_release(restaurants, records):
    rs = [Restaurant.model_validate(row).model_dump() for row in restaurants]
    ds = [Dish.model_validate(row).model_dump() for row in expand_dishes(records)]
    if sorted(r["id"] for r in rs) != [f"R{i:03d}" for i in range(1, 121)]:
        raise ValueError("Incomplete or duplicate restaurants")
    if [d["id"] for d in ds] != [f"D{i:04d}" for i in range(1, 3001)]:
        raise ValueError("Incomplete or duplicate dish IDs")
    if Counter(d["restaurant_id"] for d in ds) != {r["id"]: 25 for r in rs}:
        raise ValueError("Each restaurant must retain its 25 source IDs")
    if group_dishes(ds) != sorted(records, key=lambda row: row["id"]):
        raise ValueError("Duplicate or noncanonical dish records. Group offers by restaurant and name.")
    return rs, ds


def read_release(folder=db.BASE / "data"):
    return validate_release(
        json.loads((folder / "restaurants.json").read_text("utf-8")),
        json.loads((folder / "dishes.json").read_text("utf-8")),
    )


async def seed(folder=db.BASE / "data"):
    rs, ds = read_release(folder)
    records = group_dishes(ds)
    ins = sqlite_insert if db.sqlite else pg_insert
    async with db.transaction() as conn:
        for table, rows, field in [(db.restaurants, rs, "city"), (db.dishes, records, "restaurant_id")]:
            stmt = ins(table)
            stmt = stmt.on_conflict_do_update(
                index_elements=["id"], set_={field: stmt.excluded[field], "data": stmt.excluded.data}
            )
            await conn.execute(stmt, [{"id": r["id"], field: r[field], "data": r} for r in rows])
        await conn.execute(
            ins(db.allowances).on_conflict_do_nothing(),
            [{"scope": k, "spent": 0} for k in ("hosted", "evaluation")],
        )
    print(f"Seeded {len(rs)} restaurants, {len(records):,} unique dishes and {len(ds):,} dish IDs.")


async def load():
    from .services.commerce import load_catalogue

    async with db.engine.connect() as conn:
        rs = list(await conn.scalars(select(db.restaurants.c.data).order_by(db.restaurants.c.id)))
        ds = list(await conn.scalars(select(db.dishes.c.data).order_by(db.dishes.c.id)))
    if not rs or not ds:
        raise RuntimeError("Missing catalogue. Run python -m app.seed")
    rs, ds = validate_release(rs, ds)
    for name in sorted({r["city"] for r in rs}):
        cities[name] = {k: round(mean(r[k] for r in rs if r["city"] == name), 6) for k in ("lat", "lng")}
    load_catalogue(rs, ds)


async def main():
    try:
        if "--cleanup" in sys.argv:
            await db.cleanup()
        else:
            await seed()
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
