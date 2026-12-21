"""Read-only catalogue indexes. Deliberately omit all free-text marketing descriptions."""

from collections import defaultdict

from app.errors import Problem

from .rules import effective, evaluate, patch_limits
from .schemas import Filters, Menu, Restaurant, Search


class Catalogue:
    def __init__(self, restaurants: list[dict], dishes: list[dict]):
        self.restaurants = {r["id"]: Restaurant.model_validate(r).model_dump() for r in restaurants}
        self.by_city = defaultdict(list)
        self.menus = defaultdict(list)
        for restaurant in self.restaurants.values():
            self.by_city[restaurant["city"]].append(restaurant)
        self.dishes = {}
        for dish in dishes:
            self.dishes[dish["id"]] = dish
            self.menus[dish["restaurant_id"]].append(dish)
        for menu in self.menus.values():
            menu.sort(key=lambda d: d["id"])

    def dish(self, dish_id: str) -> dict:
        if dish_id not in self.dishes:
            raise Problem("DISH_NOT_FOUND", "Unknown dish ID. Fetch the restaurant menu again.", 404)
        return self.dishes[dish_id]

    def _matches(self, state: dict, restaurant: dict, filters: Filters, search: bool) -> list:
        profile = state["profile"]
        if restaurant["city"] != profile["city"]:
            raise Problem("CITY_MISMATCH", "Choose a restaurant in the delivery city.")
        if filters.city and profile["city"].casefold() != filters.city.casefold():
            raise Problem(
                "CITY_MISMATCH", "Change the delivery city in your profile before searching here."
            )
        if filters.min_rating > restaurant["rating"]:
            return []
        if filters.cuisine and filters.cuisine.casefold() not in restaurant["cuisine"].casefold():
            return []
        patch = filters.model_dump(
            include={"diet", "exclude_allergens", "max_eta", "min_spice", "max_spice"}, exclude_none=True
        )
        if filters.max_price is not None:
            patch["max_total"] = filters.max_price
        limits = effective(state, patch_limits(state, patch, browsing=True))
        term = filters.query.casefold()
        all_names = any(term in restaurant[k].casefold() for k in ("id", "name", "cuisine"))
        matches = []
        for d in self.menus.get(restaurant["id"], []):
            if not (all_names or term in d["name"].casefold() or term == d["id"].casefold()):
                continue
            if d["price"] < filters.min_price:
                continue
            result = evaluate(
                profile,
                limits,
                restaurant,
                d,
                filters.quantity,
                allow_closed=search and not restaurant["is_open"],
            )
            if search and result["reason"] not in (None, "RESTAURANT_CLOSED", "LOCATION_REQUIRED"):
                continue
            matches.append(result)
        return matches

    def menu(self, state: dict, filters: Menu) -> dict:
        restaurant = self.restaurants.get(filters.restaurant_id)
        if not restaurant:
            raise Problem(
                "RESTAURANT_NOT_FOUND", "Unknown restaurant. Search in the delivery city again.", 404
            )
        return {"restaurant": restaurant, "dishes": self._matches(state, restaurant, filters, False)}

    def search(self, state: dict, filters: Search) -> dict:
        term = filters.query.casefold()

        def relevance(item):
            return 0 if term and term in (item["id"].casefold(), item["name"].casefold()) else 1

        def dish_key(item):
            return relevance(item), item["eta_minutes"] or 10**6, -item["rating"], item["id"]

        results = []
        for restaurant in self.by_city.get(state["profile"]["city"], []):
            if filters.open_only and not restaurant["is_open"]:
                continue
            matches = self._matches(state, restaurant, filters, True)
            if matches:
                matches.sort(key=dish_key)
                results.append(
                    {
                        **restaurant,
                        "dishes": matches[: filters.dish_limit],
                        "matching_count": len(matches),
                    }
                )
        results.sort(
            key=lambda r: (
                not r["is_open"],
                relevance(r),
                dish_key(r["dishes"][0])[:2],
                -r["rating"],
                r["id"],
            )
        )
        end = filters.offset + filters.limit
        return {
            "restaurants": results[filters.offset : end],
            "total": len(results),
            "has_more": end < len(results),
        }
