"""Rank eligible menu items by local mealtime, optional city weather and this user's orders."""

import asyncio
import math
import os
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Request

from .. import db
from ..auth import Profile, cookie, current_user
from ..errors import Problem
from ..seed import cities
from ..services.commerce import execute, orders
from ..services.rules import exceeds

router = APIRouter(prefix="/api", tags=["Recommendations"])
IST = timezone(timedelta(hours=5, minutes=30))
# Each key is one of the six supported cities. No address or customer GPS reaches the forecast API.
_cache = {}
_locks = defaultdict(asyncio.Lock)
MENU = {
    "Breakfast": ("idli", "dosa", "upma", "paratha", "vada", "poha"),
    "Lunch": ("thali", "rice", "biryani", "khichdi", "bowl", "dal"),
    "Afternoon": ("chaat", "puri", "pav", "vada", "tikka", "brownie", "roll"),
    "Dinner": ("thali", "dal", "biryani", "curry", "paneer", "noodles", "paratha"),
    "Late night": ("khichdi", "roll", "dosa", "idli", "upma", "soup"),
}
WEATHER = {
    "Rain": ("khichdi", "soup", "vada", "curry", "paratha", "pav bhaji"),
    "Cool": ("curry", "biryani", "paratha", "khichdi", "dal", "noodles"),
    "Hot": ("salad", "custard", "rasmalai", "bowl", "raita", "chaat"),
}


def mealtime(hour):
    if 5 <= hour < 11:
        return "Breakfast"
    if 11 <= hour < 15:
        return "Lunch"
    if 15 <= hour < 18:
        return "Afternoon"
    if 18 <= hour < 23:
        return "Dinner"
    return "Late night"


def conditions(current):
    temp = float(current["temperature_2m"])
    rain = float(current["precipitation"])
    code = int(current["weather_code"])
    if not (-60 <= temp <= 65 and 0 <= rain < 1000 and 0 <= code <= 99):
        raise ValueError("Invalid weather observation")
    label = "Mild"
    if rain > 0 or 51 <= code <= 99:
        label = "Rain"
    elif temp >= 30:
        label = "Hot"
    elif temp < 19:
        label = "Cool"
    return {"condition": label, "celsius": round(temp)}


async def weather_for(city):
    if os.getenv("TWIGGY_WEATHER", "1") == "0":
        return None
    async with _locks[city]:
        expiry, previous = _cache.get(city, (0, None))
        if expiry > time.monotonic():
            return previous
        center = cities[city]
        params = {
            "latitude": round(center["lat"], 1),
            "longitude": round(center["lng"], 1),
            "current": "temperature_2m,precipitation,weather_code",
            "timeformat": "unixtime",
        }
        try:
            async with asyncio.timeout(4), httpx.AsyncClient(trust_env=False, timeout=3) as client:
                response = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
                response.raise_for_status()
                current = response.json()["current"]
                age = time.time() - float(current["time"])
                if not math.isfinite(age) or not -1800 <= age <= 5400:
                    raise ValueError("Stale observation")
                value = conditions(current)
        except (httpx.HTTPError, TimeoutError, KeyError, TypeError, ValueError, OverflowError):
            value = None
        _cache[city] = (time.monotonic() + (1200 if value else 90), value)
        return value


def choose(state, slot, weather):
    cart = execute(state, "view_cart", {})
    if cart["warnings"] or cart["preview"] or cart["proposal"]:
        return []
    existing = {line["name"].casefold() for line in cart["lines"]}
    current = (cart["restaurant"] or {}).get("id")
    favorites = Counter(
        line["dish_id"]
        for receipt in orders(state)[:30]
        if receipt["status"] != "CANCELLED"
        for line in receipt["lines"]
    )
    condition = (weather or {}).get("condition")
    locations = execute(state, "search_restaurants", {"dish_limit": 25, "limit": 20})["restaurants"]
    candidates = []
    for restaurant in locations:
        if current and restaurant["id"] != current:
            continue
        for dish in restaurant["dishes"]:
            name = dish["name"].casefold()
            if not dish["available"] or name in existing:
                continue
            if exceeds(cart["total"] + dish["price"], cart["constraints"]):
                continue
            count = favorites[dish["id"]]
            seasonal = any(k in name for k in WEATHER.get(condition, ()))
            timely = any(k in name for k in MENU[slot])
            reason = (
                "Ordered before"
                if count
                else {
                    "Rain": "Rainy day pick",
                    "Hot": "For hot weather",
                    "Cool": "For cool weather",
                }.get(condition)
                if seasonal
                else None
            )
            score = (9 + min(count, 5) if count else 0) + 5 * seasonal + 3 * timely
            rank = (-score, -dish["rating"], dish["eta_minutes"], dish["price"], dish["id"])
            candidates.append((rank, dish, reason))
    picks, seen = [], set()
    for _, dish, reason in sorted(candidates):
        name = dish["name"].split(" (")[0].casefold()
        if name in seen:
            continue
        seen.add(name)
        picks.append({"dish": dish, "reason": reason})
        if len(picks) == 3:
            break
    return picks


@router.get("/recommendations")
async def recommend(request: Request, city: str = "Bengaluru", weather: bool = False):
    state = None
    if request.cookies.get(cookie):
        try:
            state = await db.snapshot(await current_user(request))
        except Problem as exc:
            if exc.status != 401:
                raise
    if state is None:
        state = db.initial(Profile(city=city).resolved())
    city = state["profile"]["city"]
    local = datetime.now(IST)
    slot = mealtime(local.hour)
    forecast = await weather_for(city) if weather else None
    return {
        "city": city,
        "slot": slot,
        "weather": forecast,
        "weather_enabled": os.getenv("TWIGGY_WEATHER", "1") != "0",
        "picks": choose(state, slot, forecast),
    }
