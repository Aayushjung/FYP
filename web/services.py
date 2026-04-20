from __future__ import annotations

import copy
import hashlib
import json
import math
from datetime import datetime
from typing import Callable, TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.utils.text import slugify

from .public_catalog import public_destination_queryset

REQUEST_HEADERS = {
    "User-Agent": "GuideForNepal/1.0 (Academic project route and weather integration)",
    "Accept": "application/json",
}

KNOWN_LOCATIONS = {
    "kathmandu": {"name": "Kathmandu", "latitude": 27.7172, "longitude": 85.3240},
    "pokhara": {"name": "Pokhara", "latitude": 28.2096, "longitude": 83.9856},
    "lukla": {"name": "Lukla", "latitude": 27.6881, "longitude": 86.7314},
    "lukla-everest-region": {
        "name": "Lukla (Everest Region)",
        "latitude": 27.6881,
        "longitude": 86.7314,
    },
    "sauraha": {"name": "Sauraha", "latitude": 27.5773, "longitude": 84.4968},
    "lumbini": {"name": "Lumbini", "latitude": 27.4844, "longitude": 83.2760},
    "patan-durbar-square": {
        "name": "Patan Durbar Square",
        "latitude": 27.6730,
        "longitude": 85.3256,
    },
    "swayambhunath": {
        "name": "Swayambhunath",
        "latitude": 27.7149,
        "longitude": 85.2900,
    },
}

FALLBACK_WEATHER = {
    "Kathmandu": {
        "location_name": "Kathmandu",
        "temperature": 22,
        "condition": "Sunny and clear",
        "icon": "sun",
        "icon_color": "#ff9800",
        "wind_speed": "5 km/h",
        "humidity": "45%",
        "alert_level": "notice",
        "safety_alert": "Conditions are currently stable, but recheck mountain routes before departure.",
        "forecast": [
            {"day": "Mon", "icon": "sun", "temp": 22, "icon_color": "#ff9800"},
            {"day": "Tue", "icon": "cloud-sun", "temp": 21, "icon_color": "#ff9800"},
            {"day": "Wed", "icon": "cloud-rain", "temp": 19, "icon_color": "#4f5b66"},
            {"day": "Thu", "icon": "cloud", "temp": 20, "icon_color": "#607d8b"},
            {"day": "Fri", "icon": "sun", "temp": 23, "icon_color": "#ff9800"},
        ],
        "source": "Local fallback",
    },
    "Pokhara": {
        "location_name": "Pokhara",
        "temperature": 24,
        "condition": "Partly cloudy",
        "icon": "cloud-sun",
        "icon_color": "#ff9800",
        "wind_speed": "7 km/h",
        "humidity": "57%",
        "alert_level": "notice",
        "safety_alert": "Lake and mountain weather can change quickly in the afternoon, so keep a flexible plan.",
        "forecast": [
            {"day": "Mon", "icon": "cloud-sun", "temp": 24, "icon_color": "#ff9800"},
            {"day": "Tue", "icon": "cloud", "temp": 23, "icon_color": "#607d8b"},
            {"day": "Wed", "icon": "cloud-rain", "temp": 21, "icon_color": "#4f5b66"},
            {"day": "Thu", "icon": "sun", "temp": 25, "icon_color": "#ff9800"},
            {"day": "Fri", "icon": "cloud-sun", "temp": 24, "icon_color": "#ff9800"},
        ],
        "source": "Local fallback",
    },
    "Lukla (Everest Region)": {
        "location_name": "Lukla (Everest Region)",
        "temperature": 11,
        "condition": "Cold and windy",
        "icon": "wind",
        "icon_color": "#607d8b",
        "wind_speed": "14 km/h",
        "humidity": "38%",
        "alert_level": "warning",
        "safety_alert": "Flight delays and rapid temperature drops are common in the Everest region. Keep a buffer day.",
        "forecast": [
            {"day": "Mon", "icon": "wind", "temp": 10, "icon_color": "#607d8b"},
            {"day": "Tue", "icon": "cloud-sun", "temp": 12, "icon_color": "#ff9800"},
            {"day": "Wed", "icon": "snowflake", "temp": 8, "icon_color": "#4a90e2"},
            {"day": "Thu", "icon": "sun", "temp": 13, "icon_color": "#ff9800"},
            {"day": "Fri", "icon": "wind", "temp": 11, "icon_color": "#607d8b"},
        ],
        "source": "Local fallback",
    },
}

WEATHER_CODE_MAP = {
    0: ("Clear sky", "sun", "#ff9800"),
    1: ("Mainly clear", "sun", "#ff9800"),
    2: ("Partly cloudy", "cloud-sun", "#ff9800"),
    3: ("Overcast", "cloud", "#607d8b"),
    45: ("Fog", "smog", "#607d8b"),
    48: ("Depositing rime fog", "smog", "#607d8b"),
    51: ("Light drizzle", "cloud-rain", "#4f5b66"),
    53: ("Drizzle", "cloud-rain", "#4f5b66"),
    55: ("Dense drizzle", "cloud-rain", "#4f5b66"),
    61: ("Light rain", "cloud-rain", "#4f5b66"),
    63: ("Rain", "cloud-rain", "#4f5b66"),
    65: ("Heavy rain", "cloud-showers-heavy", "#355070"),
    71: ("Light snow", "snowflake", "#4a90e2"),
    73: ("Snow", "snowflake", "#4a90e2"),
    75: ("Heavy snow", "snowflake", "#4a90e2"),
    80: ("Rain showers", "cloud-rain", "#4f5b66"),
    81: ("Heavy showers", "cloud-showers-heavy", "#355070"),
    82: ("Violent rain showers", "cloud-showers-heavy", "#355070"),
    95: ("Thunderstorm", "bolt", "#d97706"),
    96: ("Thunderstorm with hail", "bolt", "#d97706"),
    99: ("Severe thunderstorm", "bolt", "#d97706"),
}

T = TypeVar("T")
_CACHE_MISS = object()
_LOCATION_CACHE_TIMEOUT = getattr(
    settings, "LOCATION_LOOKUP_CACHE_TIMEOUT", 60 * 60 * 24
)
_ROUTE_PLAN_CACHE_TIMEOUT = getattr(settings, "ROUTE_PLAN_CACHE_TIMEOUT", 60 * 60)
_WEATHER_CACHE_TIMEOUT = getattr(settings, "WEATHER_SNAPSHOT_CACHE_TIMEOUT", 15 * 60)


def _build_cache_key(prefix: str, payload: dict[str, object]) -> str:
    serialized_payload = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    )
    digest = hashlib.sha256(serialized_payload.encode("utf-8")).hexdigest()
    return f"travel-data:{prefix}:{digest}"


def _get_or_set_cached_value(key: str, timeout: int, builder: Callable[[], T]) -> T:
    cached_value = cache.get(key, _CACHE_MISS)
    if cached_value is not _CACHE_MISS:
        return copy.deepcopy(cached_value)

    value = builder()
    cache.set(key, value, timeout=timeout)
    return copy.deepcopy(value)


def _fetch_json(
    url: str, params: dict[str, object], timeout: int = 6
) -> dict[str, object] | None:
    if getattr(settings, "TESTING", False):
        return None

    query_string = urlencode(
        {key: value for key, value in params.items() if value not in (None, "")}
    )
    request = Request(f"{url}?{query_string}", headers=REQUEST_HEADERS)

    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError):
        return None


def _coerce_location_payload(
    name: str, latitude: float, longitude: float
) -> dict[str, object]:
    return {
        "name": name,
        "latitude": round(float(latitude), 5),
        "longitude": round(float(longitude), 5),
    }


def build_location_payload(
    name: str, latitude: float, longitude: float
) -> dict[str, object] | None:
    try:
        latitude_value = float(latitude)
        longitude_value = float(longitude)
    except (TypeError, ValueError):
        return None

    if not (-90 <= latitude_value <= 90 and -180 <= longitude_value <= 180):
        return None

    location_name = (name or "").strip() or "Current location"
    return _coerce_location_payload(location_name, latitude_value, longitude_value)


def _resolve_location_uncached(
    cleaned_name: str,
    *,
    allow_live: bool = True,
) -> dict[str, object] | None:
    normalized = slugify(cleaned_name)
    known = KNOWN_LOCATIONS.get(normalized)
    if known:
        return known

    destination = (
        public_destination_queryset()
        .filter(
            name__iexact=cleaned_name, latitude__isnull=False, longitude__isnull=False
        )
        .only("name", "latitude", "longitude")
        .first()
    )
    if destination:
        return _coerce_location_payload(
            destination.name, destination.latitude, destination.longitude
        )

    slug_match = (
        public_destination_queryset()
        .filter(slug=normalized, latitude__isnull=False, longitude__isnull=False)
        .only("name", "latitude", "longitude")
        .first()
    )
    if slug_match:
        return _coerce_location_payload(
            slug_match.name, slug_match.latitude, slug_match.longitude
        )

    district_match = (
        public_destination_queryset()
        .filter(
            district__iexact=cleaned_name,
            latitude__isnull=False,
            longitude__isnull=False,
        )
        .only("district", "latitude", "longitude")
        .first()
    )
    if district_match:
        return _coerce_location_payload(
            district_match.district, district_match.latitude, district_match.longitude
        )

    if not allow_live:
        return None

    geocoding = _fetch_json(
        "https://geocoding-api.open-meteo.com/v1/search",
        {"name": cleaned_name, "count": 5, "language": "en", "format": "json"},
    )
    if not geocoding:
        return None

    results = geocoding.get("results") or []
    if not results:
        return None

    preferred = next(
        (item for item in results if item.get("country_code") == "NP"), results[0]
    )
    return _coerce_location_payload(
        preferred.get("name") or cleaned_name,
        preferred["latitude"],
        preferred["longitude"],
    )


def resolve_location(name: str, *, allow_live: bool = True) -> dict[str, object] | None:
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        return None

    cache_key = _build_cache_key(
        "location",
        {"name": slugify(cleaned_name) or cleaned_name.lower()},
    )
    cached_value = cache.get(cache_key, _CACHE_MISS)
    if cached_value is not _CACHE_MISS:
        return copy.deepcopy(cached_value)

    resolved = _resolve_location_uncached(cleaned_name, allow_live=allow_live)
    if resolved is not None:
        cache.set(cache_key, resolved, timeout=_LOCATION_CACHE_TIMEOUT)
        return copy.deepcopy(resolved)
    return None


def _haversine_distance_km(
    origin: dict[str, object], destination: dict[str, object]
) -> float:
    lat1 = math.radians(float(origin["latitude"]))
    lon1 = math.radians(float(origin["longitude"]))
    lat2 = math.radians(float(destination["latitude"]))
    lon2 = math.radians(float(destination["longitude"]))
    d_lat = lat2 - lat1
    d_lon = lon2 - lon1
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(d_lon / 2) ** 2
    )
    c = 2 * math.asin(math.sqrt(a))
    return 6371 * c


def format_duration(minutes: int | None) -> str:
    if not minutes:
        return "Not available"
    hours, remainder = divmod(int(minutes), 60)
    if not hours:
        return f"{remainder} mins"
    if not remainder:
        return f"{hours} hr"
    return f"{hours} hr {remainder} mins"


def _build_route_plan(
    origin: dict[str, object] | None,
    destination: dict[str, object] | None,
    *,
    allow_live: bool = True,
) -> dict[str, object]:
    fallback = {
        "origin": origin,
        "destination": destination,
        "distance_km": None,
        "duration_minutes": None,
        "duration_label": "Unavailable",
        "geometry": [],
        "source": "Unavailable",
        "estimated": True,
        "preview_only": False,
        "error": "We could not resolve one of the locations yet.",
    }
    if not origin or not destination:
        return fallback

    route_data = None
    if allow_live:
        route_data = _fetch_json(
            f"https://router.project-osrm.org/route/v1/driving/{origin['longitude']},{origin['latitude']};{destination['longitude']},{destination['latitude']}",
            {"overview": "full", "geometries": "geojson", "steps": "false"},
        )

    if route_data and route_data.get("routes"):
        route = route_data["routes"][0]
        duration_minutes = max(1, round(route["duration"] / 60))
        return {
            "origin": origin,
            "destination": destination,
            "distance_km": round(route["distance"] / 1000, 1),
            "duration_minutes": duration_minutes,
            "duration_label": format_duration(duration_minutes),
            "geometry": route.get("geometry", {}).get("coordinates", []),
            "source": "OSRM road routing",
            "estimated": False,
            "preview_only": False,
            "error": "",
        }

    straight_distance = _haversine_distance_km(origin, destination)
    estimated_minutes = max(30, round((straight_distance / 32) * 60))
    if allow_live:
        source = "Approximate fallback estimate"
        error = "Live routing was unavailable, so the route summary is estimated from known coordinates."
    else:
        source = "Estimated route"
        error = ""

    return {
        "origin": origin,
        "destination": destination,
        "distance_km": round(straight_distance, 1),
        "duration_minutes": estimated_minutes,
        "duration_label": format_duration(estimated_minutes),
        "geometry": [
            [origin["longitude"], origin["latitude"]],
            [destination["longitude"], destination["latitude"]],
        ],
        "source": source,
        "estimated": True,
        "preview_only": not allow_live,
        "error": error,
    }


def _get_route_plan_uncached(
    origin_name: str,
    destination_name: str,
    *,
    allow_live: bool = True,
) -> dict[str, object]:
    origin = resolve_location(origin_name, allow_live=allow_live)
    destination = resolve_location(destination_name, allow_live=allow_live)
    return _build_route_plan(origin, destination, allow_live=allow_live)


def get_route_plan(
    origin_name: str,
    destination_name: str,
    *,
    allow_live: bool = True,
) -> dict[str, object]:
    cleaned_origin = (origin_name or "").strip()
    cleaned_destination = (destination_name or "").strip()
    cache_key = _build_cache_key(
        "route-plan",
        {
            "origin": cleaned_origin.lower(),
            "destination": cleaned_destination.lower(),
            "allow_live": allow_live,
        },
    )
    return _get_or_set_cached_value(
        cache_key,
        _ROUTE_PLAN_CACHE_TIMEOUT,
        lambda: _get_route_plan_uncached(
            cleaned_origin,
            cleaned_destination,
            allow_live=allow_live,
        ),
    )


def get_route_plan_from_coordinates(
    origin_latitude: float,
    origin_longitude: float,
    destination_name: str,
    *,
    origin_name: str = "Current location",
    allow_live: bool = True,
) -> dict[str, object]:
    cleaned_destination = (destination_name or "").strip()
    origin = build_location_payload(origin_name, origin_latitude, origin_longitude)
    if origin is None:
        return {
            "origin": None,
            "destination": resolve_location(cleaned_destination),
            "distance_km": None,
            "duration_minutes": None,
            "duration_label": "Unavailable",
            "geometry": [],
            "source": "Unavailable",
            "estimated": True,
            "preview_only": False,
            "error": "The current location coordinates were not valid.",
        }

    cache_key = _build_cache_key(
        "route-plan-live",
        {
            "origin_latitude": round(float(origin["latitude"]), 4),
            "origin_longitude": round(float(origin["longitude"]), 4),
            "destination": cleaned_destination.lower(),
            "allow_live": allow_live,
        },
    )
    return _get_or_set_cached_value(
        cache_key,
        _ROUTE_PLAN_CACHE_TIMEOUT,
        lambda: _build_route_plan(
            origin,
            resolve_location(cleaned_destination, allow_live=allow_live),
            allow_live=allow_live,
        ),
    )


def _weather_meta(code: int | None) -> tuple[str, str, str]:
    if code is None:
        return "Weather unavailable", "cloud", "#607d8b"
    return WEATHER_CODE_MAP.get(code, ("Mixed conditions", "cloud-sun", "#ff9800"))


def _build_safety_alert(
    location_name: str,
    weather_code: int | None,
    temperature: float | None,
    wind_speed: float | None,
) -> tuple[str, str]:
    lowered_name = location_name.lower()

    if weather_code in {95, 96, 99}:
        return (
            "warning",
            "Thunderstorm conditions are expected. Delay exposed hikes and check local advisories before departure.",
        )
    if weather_code in {65, 81, 82}:
        return (
            "warning",
            "Heavy rain can trigger slippery roads and delayed transport. Keep extra travel time and waterproof gear.",
        )
    if weather_code in {71, 73, 75} or (temperature is not None and temperature <= 2):
        return (
            "warning",
            "Cold conditions are expected. Pack layered clothing and confirm high-altitude access before traveling.",
        )
    if wind_speed is not None and wind_speed >= 28:
        return (
            "warning",
            "Strong winds are expected. Mountain flights and exposed viewpoints may face disruption.",
        )
    if any(
        token in lowered_name
        for token in ("everest", "lukla", "annapurna", "mustang", "poon hill")
    ):
        return (
            "notice",
            "Mountain weather can change quickly. Carry a buffer day and download key route details before leaving coverage.",
        )
    return (
        "notice",
        "Conditions look generally stable, but recheck transport and local advisories before your trip.",
    )


def _weather_fallback_snapshot(location_name: str) -> dict[str, object]:
    lowered = (location_name or "").strip().lower()
    if "pokhara" in lowered:
        base = FALLBACK_WEATHER["Pokhara"]
    elif any(
        token in lowered
        for token in (
            "everest",
            "lukla",
            "annapurna",
            "mustang",
            "poon hill",
            "langtang",
            "gosaikunda",
            "manang",
        )
    ):
        base = FALLBACK_WEATHER["Lukla (Everest Region)"]
    else:
        base = FALLBACK_WEATHER["Kathmandu"]

    snapshot = copy.deepcopy(base)
    if location_name:
        snapshot["location_name"] = location_name
    return snapshot


def _get_weather_snapshot_uncached(location_name: str) -> dict[str, object]:
    fallback = _weather_fallback_snapshot(location_name)
    resolved = resolve_location(location_name)
    if not resolved:
        return fallback

    weather_data = _fetch_json(
        "https://api.open-meteo.com/v1/forecast",
        {
            "latitude": resolved["latitude"],
            "longitude": resolved["longitude"],
            "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max",
            "forecast_days": 5,
            "timezone": "auto",
        },
    )
    if not weather_data:
        fallback["location_name"] = resolved["name"]
        return fallback

    current = weather_data.get("current") or {}
    daily = weather_data.get("daily") or {}
    times = daily.get("time") or []
    codes = daily.get("weather_code") or []
    temps = daily.get("temperature_2m_max") or []

    forecast = []
    for index, raw_day in enumerate(times[:5]):
        try:
            label = datetime.fromisoformat(raw_day).strftime("%a")
        except ValueError:
            label = raw_day
        condition, icon, icon_color = _weather_meta(
            codes[index] if index < len(codes) else None
        )
        forecast.append(
            {
                "day": label,
                "condition": condition,
                "icon": icon,
                "icon_color": icon_color,
                "temp": round(float(temps[index])) if index < len(temps) else "--",
            }
        )

    weather_code = current.get("weather_code")
    condition, icon, icon_color = _weather_meta(weather_code)
    alert_level, safety_alert = _build_safety_alert(
        resolved["name"],
        weather_code,
        current.get("temperature_2m"),
        current.get("wind_speed_10m"),
    )
    return {
        "location_name": resolved["name"],
        "temperature": round(
            float(current.get("temperature_2m", fallback["temperature"]))
        ),
        "condition": condition,
        "icon": icon,
        "icon_color": icon_color,
        "wind_speed": f"{round(float(current.get('wind_speed_10m', 0)))} km/h",
        "humidity": f"{round(float(current.get('relative_humidity_2m', 0)))}%",
        "alert_level": alert_level,
        "safety_alert": safety_alert,
        "forecast": forecast or fallback["forecast"],
        "source": "Open-Meteo",
    }


def get_weather_snapshot(
    location_name: str, *, allow_live: bool = True
) -> dict[str, object]:
    cleaned_location = (location_name or "").strip()
    cache_key = _build_cache_key(
        "weather-snapshot",
        {"location": cleaned_location.lower()},
    )
    if not allow_live:
        cached_value = cache.get(cache_key, _CACHE_MISS)
        if cached_value is not _CACHE_MISS:
            return copy.deepcopy(cached_value)
        return _weather_fallback_snapshot(cleaned_location or "Kathmandu")

    return _get_or_set_cached_value(
        cache_key,
        _WEATHER_CACHE_TIMEOUT,
        lambda: _get_weather_snapshot_uncached(cleaned_location or "Kathmandu"),
    )
