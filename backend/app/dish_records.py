"""Lossless conversion between catalogue storage and the original per-ID commerce contract."""

OPTION_FIELDS = ("id", "spice_level", "price", "prep_minutes", "rating")


def menu_key(dish):
    return dish["restaurant_id"], dish["name"].strip().casefold()


def group_dishes(rows):
    """Keep the first ID, then store only differing offers and exact aliases."""
    grouped = {}
    offers = {}
    ids = set()
    for row in sorted(rows, key=lambda d: d["id"]):
        if row["id"] in ids or "variants" in row or "aliases" in row:
            raise ValueError("Expected a flat catalogue with distinct IDs")
        ids.add(row["id"])
        key = menu_key(row)
        dish = grouped.setdefault(key, dict(row))
        # Never infer that two different recipes have the same dietary restrictions.
        if any(dish.get(k) != v for k, v in row.items() if k not in OPTION_FIELDS):
            raise ValueError(f"Conflicting dish metadata for {row['id']}")
        offer_key = (key, *(row[field] for field in OPTION_FIELDS[1:]))
        if offer_key in offers:
            offers[offer_key].setdefault("aliases", []).append(row["id"])
        elif row["id"] == dish["id"]:
            offers[offer_key] = dish
        else:
            variant = {field: row[field] for field in OPTION_FIELDS}
            dish.setdefault("variants", []).append(variant)
            offers[offer_key] = variant
    return list(grouped.values())


def expand_dishes(records):
    """Expose old entry IDs to carts, receipts, evaluators and external clients."""
    rows = []
    for record in records:
        dish = dict(record)
        variants = dish.pop("variants", [])
        aliases = dish.pop("aliases", [])
        rows.append(dish)
        rows.extend({**dish, "id": alias} for alias in aliases)
        for option in variants:
            fields = dict(option)
            aliases = fields.pop("aliases", [])
            if fields.keys() != set(OPTION_FIELDS):
                raise ValueError(f"Invalid option fields for {dish['id']}")
            row = {**dish, **fields}
            rows.append(row)
            rows.extend({**row, "id": alias} for alias in aliases)
    rows.sort(key=lambda d: d["id"])
    return rows
