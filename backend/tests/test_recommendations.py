"""Ranking only uses eligible options. All forecasts in this suite are synthetic."""

import time
from copy import deepcopy

import httpx
import pytest

from app import db, seed
from app.api import recommendations as picks
from app.services.commerce import execute, load_catalogue


@pytest.fixture
def state(monkeypatch):
    rs, ds = seed.read_release()
    load_catalogue(rs, ds)
    monkeypatch.setattr(picks, "_cache", {})
    monkeypatch.setenv("TWIGGY_WEATHER", "1")
    return db.initial(
        {
            "city": "Bengaluru",
            "address": "Test",
            "lat": 12.96313,
            "lng": 77.59911,
            "diet": "veg",
            "allergens": ["peanut"],
        }
    )


@pytest.mark.parametrize(
    ("hour", "slot"),
    [
        (1, "Late night"),
        (5, "Breakfast"),
        (11, "Lunch"),
        (15, "Afternoon"),
        (18, "Dinner"),
        (23, "Late night"),
    ],
)
def test_mealtime_boundaries(hour, slot):
    assert picks.mealtime(hour) == slot


def test_offers_are_eligible_and_contextual(state):
    state["profile"]["budget"] = 320
    morning = picks.choose(state, "Breakfast", None)
    assert len(morning) == 3
    assert all(p["dish"]["price"] <= 320 for p in morning)
    assert all(p["dish"]["veg_type"] == "veg" for p in morning)
    assert all("peanut" not in p["dish"]["allergens"] for p in morning)
    assert morning != picks.choose(state, "Dinner", None)
    rainy = picks.choose(state, "Breakfast", {"condition": "Rain"})
    assert rainy[0]["reason"] == "Rainy day pick"
    assert rainy != morning
    assert not state.get("lines")


def test_skip_cart_conflicts_and_respect_combined_price(state):
    state["profile"]["budget"] = 400
    execute(state, "add_to_cart", {"dish_id": "D0001"})
    assert not picks.choose(state, "Dinner", None)
    state["profile"]["budget"] = 650
    options = picks.choose(state, "Breakfast", None)
    assert options and all(p["dish"]["restaurant_id"] == "R001" for p in options)
    assert all(p["dish"]["price"] + 343 <= 650 for p in options)
    execute(state, "preview_order", {})
    assert not picks.choose(state, "Dinner", None)


def test_order_history_is_per_owner_and_rechecked(state):
    other = deepcopy(state)
    execute(state, "add_to_cart", {"dish_id": "D0001"})
    preview = execute(state, "preview_order", {})
    order = execute(state, "place_order", {"confirmation_id": preview["confirmation_id"]})
    first = picks.choose(state, "Dinner", None)[0]
    assert first["dish"]["id"] == "D0001" and first["reason"] == "Ordered before"
    assert all(not p["reason"] for p in picks.choose(other, "Dinner", None))
    state["profile"]["budget"] = 300
    assert all(p["dish"]["id"] != "D0001" for p in picks.choose(state, "Dinner", None))
    state["profile"]["budget"] = None
    execute(state, "cancel_order", {"order_id": order["order_id"]})
    assert picks.choose(state, "Dinner", None) == picks.choose(other, "Dinner", None)


@pytest.mark.parametrize(
    "payload, expected",
    [
        ({"temperature_2m": 34, "precipitation": 0, "weather_code": 1}, "Hot"),
        ({"temperature_2m": 12, "precipitation": 0, "weather_code": 0}, "Cool"),
        ({"temperature_2m": 24, "precipitation": 0.4, "weather_code": 61}, "Rain"),
        ({"temperature_2m": 24, "precipitation": 0, "weather_code": 1}, "Mild"),
        ({"temperature_2m": 1234, "precipitation": 0, "weather_code": 1}, None),
        ({"time": 123, "temperature_2m": 30, "precipitation": 0, "weather_code": 1}, None),
        ({}, None),
    ],
)
async def test_weather_uses_coarse_coordinates_and_caches_failures(
    state, monkeypatch, payload, expected
):
    monkeypatch.setattr(picks, "cities", {"Bengaluru": {"lat": 12.97781, "lng": 77.61372}})
    calls = []

    async def get(self, url, params):
        calls.append(params)
        return httpx.Response(
            200, request=httpx.Request("GET", url), json={"current": {"time": time.time(), **payload}}
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    first = await picks.weather_for("Bengaluru")
    assert (first or {}).get("condition") == expected
    assert await picks.weather_for("Bengaluru") == first and len(calls) == 1
    assert calls[0]["latitude"] == 13.0 and calls[0]["longitude"] == 77.6
    assert set(calls[0]) == {"latitude", "longitude", "current", "timeformat"}
    monkeypatch.setenv("TWIGGY_WEATHER", "0")
    assert await picks.weather_for("Bengaluru") is None
