from __future__ import annotations

import calendar
import hashlib
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from .models import Destination, VerificationStatus
from .public_catalog import public_destination_queryset
from .services import get_weather_snapshot

GEMINI_REQUEST_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
}
GEMINI_TRIP_PLANNER_INSTRUCTIONS = (
    "You are a Nepal trip planning assistant inside a travel website. "
    "Use only the destination facts, budget estimates, and current weather context provided by the app. "
    "Do not invent destinations, prices, routes, or future weather forecasts. "
    "Be concise, practical, helpful, and write in plain text without Markdown formatting."
)

WEATHER_OPTIONS = [
    ("any", "Any weather"),
    ("mild", "Mild and balanced"),
    ("warm", "Warm and sunny"),
    ("cool", "Cool and crisp"),
    ("dry", "Dry and low-rain"),
]

WEATHER_LABELS = dict(WEATHER_OPTIONS)
WEATHER_PREFERENCE_GUIDE = ", ".join(label.lower() for _, label in WEATHER_OPTIONS)
REQUIRED_FIELDS = ("days", "budget_npr", "travel_month", "weather_preference")
COLLECTION_FIELD_HINTS = {
    "days": ("day", "days", "duration", "long"),
    "budget_npr": ("budget", "npr", "rs", "rupees", "spend"),
    "travel_month": ("month", "season", "travel", "when"),
    "weather_preference": ("weather", "warm", "sunny", "cool", "mild", "dry", "rain"),
}
COLLECTION_RECOMMENDATION_PATTERNS = (
    r"\bi recommend\b",
    r"\byou should (?:go|visit|travel)\b",
    r"\bbest fit\b",
    r"\btop pick\b",
    r"\bperfect trip\b",
    r"\bgo to\b",
    r"\bvisit\b",
    r"\bconsider\b",
    r"\btry\b",
)

STARTER_PROMPTS = [
    "I have 5 days and a budget of 30000 rs. Where should I go in Nepal?",
    "I want a calm couple trip in autumn with mild weather and a medium budget.",
    "Suggest a short wildlife or heritage trip for my family with easy travel.",
]

MONTH_ALIASES = {
    calendar.month_name[index].lower(): index
    for index in range(1, 13)
}
MONTH_ALIASES.update(
    {
        calendar.month_abbr[index].lower(): index
        for index in range(1, 13)
    }
)
MONTH_ALIASES.update(
    {
        # Representative Gregorian months for the matching Nepali months.
        "baishakh": 4,
        "baisakh": 4,
        "baisak": 4,
        "jestha": 5,
        "jeth": 5,
        "asar": 6,
        "ashadh": 6,
        "shrawan": 7,
        "srawan": 7,
        "saun": 7,
        "bhadra": 8,
        "bhadau": 8,
        "ashwin": 9,
        "ashoj": 9,
        "asoj": 9,
        "kartik": 10,
        "mansir": 11,
        "mangsir": 11,
        "poush": 12,
        "paush": 12,
        "push": 12,
        "magh": 1,
        "falgun": 2,
        "phalgun": 2,
        "chaitra": 3,
        "chait": 3,
    }
)
MONTH_TOKEN_PATTERN = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, MONTH_ALIASES.keys()), key=len, reverse=True)) + r")\b"
)
SEASON_TO_MONTH = {
    "spring": 4,
    "summer": 7,
    "monsoon": 7,
    "autumn": 10,
    "fall": 10,
    "winter": 1,
}

PREFERENCE_RULES = [
    {
        "keywords": ("trek", "trekking", "hike", "hiking", "mountain", "base camp", "trail", "adventure"),
        "categories": {"Trekking", "Adventure"},
        "difficulties": {"Moderate", "Challenging"},
        "reason": "It lines up with the mountain or trekking style you described.",
    },
    {
        "keywords": ("relax", "relaxing", "chill", "peaceful", "calm", "lake", "romantic", "couple"),
        "categories": {"Leisure", "Spiritual", "Heritage"},
        "difficulties": {"Easy", "Moderate"},
        "reason": "It suits a slower and more relaxed kind of trip.",
    },
    {
        "keywords": ("family", "kids", "children", "parents", "easy", "comfortable"),
        "categories": {"Leisure", "Wildlife", "Heritage", "Spiritual"},
        "difficulties": {"Easy", "Moderate"},
        "reason": "It is easier to manage for a family-friendly or low-stress trip.",
    },
    {
        "keywords": ("culture", "cultural", "heritage", "history", "historic", "temple", "spiritual", "pilgrimage"),
        "categories": {"Heritage", "Spiritual"},
        "difficulties": {"Easy", "Moderate"},
        "reason": "It matches the cultural or spiritual experience you mentioned.",
    },
    {
        "keywords": ("wildlife", "safari", "jungle", "nature", "animals"),
        "categories": {"Wildlife"},
        "difficulties": {"Easy", "Moderate"},
        "reason": "It fits a wildlife-focused trip well.",
    },
]
PLANNER_EXCLUDED_CATEGORIES = {"District Guide"}


def planner_page_context() -> dict[str, object]:
    featured_destinations = list(
        public_destination_queryset()
        .only("slug", "name", "province", "category", "summary")
        .order_by("name")[:4]
    )
    return {
        "starter_prompts": STARTER_PROMPTS,
        "featured_destinations": featured_destinations,
        "gemini_configured": bool(settings.GEMINI_API_KEY),
        "gemini_model": settings.GEMINI_MODEL,
    }


def build_ai_planner_response(payload: dict[str, object]) -> dict[str, object]:
    conversation = _normalize_conversation(payload.get("conversation"))
    message = str(payload.get("message") or "").strip()
    user_messages = [item["content"] for item in conversation if item["role"] == "user"]
    if message:
        user_messages.append(message)
    combined_user_text = " ".join(user_messages).strip()
    collected = _collect_constraints_from_user_messages(user_messages)

    days = _coerce_int(payload.get("days"), minimum=1, maximum=30) or collected["days"]
    budget_npr = _coerce_int(payload.get("budget_npr"), minimum=1000, maximum=2_000_000) or collected["budget_npr"]
    travel_month = _coerce_int(payload.get("travel_month"), minimum=1, maximum=12) or collected["travel_month"]
    travelers_count = (
        _coerce_int(payload.get("travelers_count"), minimum=1, maximum=20)
        or collected["travelers_count"]
        or 1
    )
    weather_preference = _normalize_weather_preference(
        str(payload.get("weather_preference") or collected["weather_preference"] or "")
    )

    summary = _build_summary(
        days=days,
        budget_npr=budget_npr,
        travelers_count=travelers_count,
        travel_month=travel_month,
        weather_preference=weather_preference,
    )
    missing_fields = _missing_fields(summary)
    if missing_fields:
        inferred_values = _infer_missing_details_from_follow_up(
            message=message,
            missing_fields=missing_fields,
        )
        days = days or inferred_values["days"]
        budget_npr = budget_npr or inferred_values["budget_npr"]
        travel_month = travel_month or inferred_values["travel_month"]
        weather_preference = weather_preference or inferred_values["weather_preference"]
        travelers_count = travelers_count or inferred_values["travelers_count"] or 1

    if not message:
        message = _default_message(days, budget_npr, travel_month, weather_preference)

    summary = _build_summary(
        days=days,
        budget_npr=budget_npr,
        travelers_count=travelers_count,
        travel_month=travel_month,
        weather_preference=weather_preference,
    )

    missing_fields = _missing_fields(summary)
    if missing_fields:
        answer = _build_follow_up_answer(summary, missing_fields)
        assistant_mode = "collection"
        assistant_label = "Trip detail collection"

        if settings.GEMINI_API_KEY and not getattr(settings, "TESTING", False):
            gemini_prompt = _build_gemini_collection_prompt(
                message=message,
                conversation=conversation,
                summary=summary,
                missing_fields=missing_fields,
            )
            gemini_answer = _call_gemini_trip_planner(gemini_prompt)
            if _is_safe_collection_answer(gemini_answer, missing_fields):
                answer = gemini_answer
                assistant_mode = "gemini"
                assistant_label = f"Gemini API ({settings.GEMINI_MODEL})"

        return {
            "answer": answer,
            "assistant_mode": assistant_mode,
            "assistant_label": assistant_label,
            "recommendations": [],
            "summary": summary,
            "gemini_configured": bool(settings.GEMINI_API_KEY),
            "needs_more_info": True,
            "missing_fields": missing_fields,
        }

    recommendations = _rank_destinations(
        message=message,
        combined_user_text=combined_user_text or message,
        days=days,
        budget_npr=budget_npr,
        travel_month=travel_month,
        travelers_count=travelers_count,
        weather_preference=weather_preference,
    )

    answer = _build_builtin_answer(
        message=message,
        summary=summary,
        recommendations=recommendations,
    )
    assistant_mode = "built-in"
    assistant_label = "Built-in trip planner"

    return {
        "answer": answer,
        "assistant_mode": assistant_mode,
        "assistant_label": assistant_label,
        "recommendations": recommendations,
        "summary": summary,
        "gemini_configured": bool(settings.GEMINI_API_KEY),
        "needs_more_info": False,
        "missing_fields": [],
    }


def _build_summary(
    *,
    days: int | None,
    budget_npr: int | None,
    travelers_count: int,
    travel_month: int | None,
    weather_preference: str,
) -> dict[str, object]:
    return {
        "days": days,
        "budget_npr": budget_npr,
        "travelers_count": travelers_count,
        "travel_month": travel_month,
        "travel_month_label": calendar.month_name[travel_month] if travel_month else "Not shared yet",
        "season_label": _season_label(travel_month) if travel_month else "Not shared yet",
        "weather_preference": weather_preference,
        "weather_preference_label": WEATHER_LABELS.get(weather_preference, "Not shared yet")
        if weather_preference
        else "Not shared yet",
    }


def _missing_fields(summary: dict[str, object]) -> list[str]:
    missing: list[str] = []
    for field_name in REQUIRED_FIELDS:
        value = summary.get(field_name)
        if value in (None, ""):
            missing.append(field_name)
    return missing


def _build_follow_up_answer(summary: dict[str, object], missing_fields: list[str]) -> str:
    followups: list[str] = []
    if "days" in missing_fields:
        followups.append("how many days you have")
    if "budget_npr" in missing_fields:
        followups.append("your total budget in NPR")
    if "travel_month" in missing_fields:
        followups.append("which month or season you want to travel")
    if "weather_preference" in missing_fields:
        followups.append(f"your preferred weather ({WEATHER_PREFERENCE_GUIDE})")

    known_bits = []
    if summary["days"]:
        known_bits.append(f"{summary['days']} days")
    if summary["budget_npr"]:
        known_bits.append(f"a budget of NPR {summary['budget_npr']:,}")
    if summary["travel_month"]:
        known_bits.append(f"traveling around {summary['travel_month_label']}")
    if summary["weather_preference"]:
        known_bits.append(f"{summary['weather_preference_label'].lower()} weather")

    opening = "I can help with that."
    if known_bits:
        opening = f"I've already noted {', '.join(known_bits)}."

    if len(followups) == 1:
        ask = followups[0]
    elif len(followups) == 2:
        ask = f"{followups[0]} and {followups[1]}"
    else:
        ask = ", ".join(followups[:-1]) + f", and {followups[-1]}"

    return (
        f"{opening} Before I recommend the best trip, tell me {ask}. "
        "If you are traveling alone, I will assume 1 traveler unless you mention a group."
    )


def _build_gemini_collection_prompt(
    *,
    message: str,
    conversation: list[dict[str, str]],
    summary: dict[str, object],
    missing_fields: list[str],
) -> str:
    history_lines = [
        f"{item['role'].title()}: {item['content']}"
        for item in conversation
    ]
    known_details = [
        f"- Days: {summary['days'] or 'Not shared yet'}",
        f"- Budget: {'NPR ' + format(summary['budget_npr'], ',') if summary['budget_npr'] else 'Not shared yet'}",
        f"- Travelers: {summary['travelers_count']}",
        f"- Travel month: {summary['travel_month_label']}",
        f"- Preferred weather: {summary['weather_preference_label']}",
    ]
    missing_detail_labels = {
        "days": "trip length in days",
        "budget_npr": "total budget in NPR",
        "travel_month": "travel month or season",
        "weather_preference": "preferred weather",
    }
    missing_lines = [f"- {missing_detail_labels[field]}" for field in missing_fields]

    return "\n".join(
        [
            "You are the AI trip planner inside a Nepal travel website.",
            "Reply like a natural, friendly travel assistant, not a form validator.",
            "The user may ask side questions like your name or what you do. Answer those briefly if needed, then guide the chat back to trip planning.",
            "You are still collecting trip details, so do not recommend destinations yet.",
            "Do not suggest places, routes, itineraries, or specific destination names.",
            "Stop after asking for the missing details.",
            "Ask only for the missing details listed below, preferably in one short conversational reply.",
            "Do not mention internal field names, validation, JSON, or that you are following rules.",
            "Keep the reply under 90 words and plain text only.",
            "",
            f"Latest user message: {message}",
            "",
            "Known trip details:",
            *known_details,
            "",
            "Still missing:",
            *missing_lines,
            "",
            "Recent conversation:",
            *(history_lines or ["No earlier conversation."]),
        ]
    )


def _normalize_conversation(raw_conversation: object) -> list[dict[str, str]]:
    if not isinstance(raw_conversation, list):
        return []

    normalized: list[dict[str, str]] = []
    for item in raw_conversation[-12:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        content = str(item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        normalized.append({"role": role, "content": content[:800]})
    return normalized


def _infer_missing_details_from_follow_up(
    *,
    message: str,
    missing_fields: list[str],
) -> dict[str, object]:
    direct = _extract_constraints(message)
    inferred = {
        "days": direct["days"],
        "budget_npr": direct["budget_npr"],
        "travel_month": direct["travel_month"],
        "travelers_count": direct["travelers_count"],
        "weather_preference": direct["weather_preference"],
    }

    normalized = (message or "").strip().lower()
    if not normalized:
        return inferred

    numeric_match = re.fullmatch(
        r"(?:npr|rs\.?|rupees?)?\s*([\d,.]+k?)\s*(?:npr|rs\.?|rupees?)?",
        normalized,
    )
    numeric_value = _budget_token_to_npr(numeric_match.group(1)) if numeric_match else None
    if numeric_value is None:
        return inferred

    if len(missing_fields) == 1:
        field_name = missing_fields[0]
        if field_name == "days" and 1 <= numeric_value <= 30:
            inferred["days"] = numeric_value
        elif field_name == "budget_npr" and 1000 <= numeric_value <= 2_000_000:
            inferred["budget_npr"] = numeric_value
        elif field_name == "travel_month" and 1 <= numeric_value <= 12:
            inferred["travel_month"] = numeric_value
        return inferred

    if "days" in missing_fields and inferred["days"] is None and 1 <= numeric_value <= 30:
        inferred["days"] = numeric_value
    elif "budget_npr" in missing_fields and inferred["budget_npr"] is None and 1000 <= numeric_value <= 2_000_000:
        inferred["budget_npr"] = numeric_value

    return inferred


def _collect_constraints_from_user_messages(user_messages: list[str]) -> dict[str, object]:
    state = {
        "days": None,
        "budget_npr": None,
        "travel_month": None,
        "travelers_count": None,
        "weather_preference": "",
    }

    for raw_message in user_messages:
        extracted = _extract_constraints(raw_message)
        if extracted["days"] is not None:
            state["days"] = extracted["days"]
        if extracted["budget_npr"] is not None:
            state["budget_npr"] = extracted["budget_npr"]
        if extracted["travel_month"] is not None:
            state["travel_month"] = extracted["travel_month"]
        if extracted["travelers_count"] is not None:
            state["travelers_count"] = extracted["travelers_count"]
        if extracted["weather_preference"]:
            state["weather_preference"] = extracted["weather_preference"]

        missing_fields = [
            field_name
            for field_name in REQUIRED_FIELDS
            if state[field_name] in (None, "")
        ]
        if not missing_fields:
            continue

        inferred = _infer_missing_details_from_follow_up(
            message=raw_message,
            missing_fields=missing_fields,
        )
        if state["days"] is None and inferred["days"] is not None:
            state["days"] = inferred["days"]
        if state["budget_npr"] is None and inferred["budget_npr"] is not None:
            state["budget_npr"] = inferred["budget_npr"]
        if state["travel_month"] is None and inferred["travel_month"] is not None:
            state["travel_month"] = inferred["travel_month"]
        if state["travelers_count"] is None and inferred["travelers_count"] is not None:
            state["travelers_count"] = inferred["travelers_count"]
        if not state["weather_preference"] and inferred["weather_preference"]:
            state["weather_preference"] = inferred["weather_preference"]

    return state


def _is_safe_collection_answer(answer: str, missing_fields: list[str]) -> bool:
    normalized = _clean_assistant_text(answer)
    if not normalized:
        return False

    lowered = normalized.lower()
    for pattern in COLLECTION_RECOMMENDATION_PATTERNS:
        if re.search(pattern, lowered):
            return False

    destination_names = public_destination_queryset().values_list("name", flat=True)
    if any(name and name.lower() in lowered for name in destination_names):
        return False

    for field_name in missing_fields:
        hints = COLLECTION_FIELD_HINTS[field_name]
        if not any(hint in lowered for hint in hints):
            return False

    return True


def _coerce_int(raw_value: object, *, minimum: int, maximum: int) -> int | None:
    try:
        if raw_value in (None, ""):
            return None
        value = int(str(raw_value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if value < minimum or value > maximum:
        return None
    return value


def _budget_token_to_npr(token: str) -> int | None:
    cleaned = (token or "").strip().lower().replace(",", "")
    if not cleaned:
        return None
    multiplier = 1000 if cleaned.endswith("k") else 1
    numeric_part = cleaned[:-1] if multiplier == 1000 else cleaned
    try:
        value = float(numeric_part)
    except ValueError:
        return None
    return int(value * multiplier)


def _extract_constraints(message: str) -> dict[str, object]:
    lowered = (message or "").lower()
    days = None
    budget_npr = None
    travel_month = None
    travelers_count = None

    day_match = re.search(r"\b(\d{1,2})\s*(?:day|days|d|night|nights)\b", lowered)
    if day_match:
        days = int(day_match.group(1))
    else:
        week_match = re.search(r"\b(\d{1,2})\s*(?:week|weeks|wk|wks)\b", lowered)
        if week_match:
            days = int(week_match.group(1)) * 7

    traveler_match = re.search(
        r"\b(\d{1,2})\s*(?:traveler|travelers|traveller|travellers|people|persons|person|pax)\b",
        lowered,
    )
    if traveler_match:
        travelers_count = int(traveler_match.group(1))

    budget_patterns = [
        r"\bbudget(?:\s+of|\s+is|\s*:)?\s*([\d,.]+k?)\b",
        r"\bbudget\s*([\d,.]+k?)\b",
        r"\b([\d,.]+k?)\s*budget\b",
        r"\b([\d,.]+k?)\s*(?:rs\.?|npr|rupees?)\b",
        r"\b(?:rs\.?|npr|rupees?)\s*([\d,.]+k?)\b",
    ]
    for pattern in budget_patterns:
        budget_match = re.search(pattern, lowered)
        if budget_match:
            budget_npr = _budget_token_to_npr(budget_match.group(1))
            break

    month_tokens = [MONTH_ALIASES[token.group(1)] for token in MONTH_TOKEN_PATTERN.finditer(lowered)]
    if month_tokens:
        travel_month = month_tokens[0]
    else:
        for season_name, month_number in SEASON_TO_MONTH.items():
            if re.search(rf"\b{season_name}\b", lowered):
                travel_month = month_number
                break

    weather_preference = ""
    if any(token in lowered for token in ("cool", "cold", "crisp", "chilly")):
        weather_preference = "cool"
    elif any(token in lowered for token in ("warm", "sunny", "hot")):
        weather_preference = "warm"
    elif any(token in lowered for token in ("mild", "pleasant", "balanced")):
        weather_preference = "mild"
    elif any(token in lowered for token in ("dry", "low rain", "rain-free", "without rain")):
        weather_preference = "dry"
    elif any(token in lowered for token in ("any weather", "no weather preference", "weather doesn't matter", "weather does not matter")):
        weather_preference = "any"

    return {
        "days": days,
        "budget_npr": budget_npr,
        "travel_month": travel_month,
        "travelers_count": travelers_count,
        "weather_preference": weather_preference,
    }


def _normalize_weather_preference(raw_value: str) -> str:
    normalized = (raw_value or "").strip().lower()
    if normalized in WEATHER_LABELS:
        return normalized
    return ""


def _default_message(
    days: int | None,
    budget_npr: int | None,
    travel_month: int | None,
    weather_preference: str,
) -> str:
    bits = ["Suggest a Nepal trip that fits me"]
    if days:
        bits.append(f"for {days} days")
    if budget_npr:
        bits.append(f"with a budget of NPR {budget_npr:,}")
    if travel_month:
        bits.append(f"around {calendar.month_name[travel_month]}")
    if weather_preference:
        bits.append(f"with {WEATHER_LABELS[weather_preference].lower()} conditions")
    return " ".join(bits) + "."


def _rank_destinations(
    *,
    message: str,
    combined_user_text: str,
    days: int | None,
    budget_npr: int | None,
    travel_month: int,
    travelers_count: int,
    weather_preference: str,
) -> list[dict[str, object]]:
    destinations = _planner_candidate_destinations()
    ranked = [
        _destination_match(
            destination=destination,
            message=message,
            combined_user_text=combined_user_text,
            days=days,
            budget_npr=budget_npr,
            travel_month=travel_month,
            travelers_count=travelers_count,
            weather_preference=weather_preference,
        )
        for destination in destinations
    ]
    ranked.sort(key=lambda item: (item["fit_score"], -item["estimated_total_npr"]), reverse=True)
    return ranked[:3]


def _destination_match(
    *,
    destination: Destination,
    message: str,
    combined_user_text: str,
    days: int | None,
    budget_npr: int | None,
    travel_month: int,
    travelers_count: int,
    weather_preference: str,
) -> dict[str, object]:
    score = 50
    positives: list[tuple[int, str]] = []
    cautions: list[tuple[int, str]] = []

    min_days, max_days = _parse_duration_range(destination.typical_duration)
    cost_estimate = _estimate_trip_cost(destination, days or max_days, travelers_count)
    weather_snapshot = get_weather_snapshot(destination.name, allow_live=False)

    duration_score, duration_reason, duration_caution = _duration_fit(min_days, max_days, days)
    score += duration_score
    if duration_reason:
        positives.append((duration_score, duration_reason))
    if duration_caution:
        cautions.append((abs(duration_score), duration_caution))

    budget_score, budget_label, budget_reason, budget_caution = _budget_fit(
        cost_estimate["estimated_total_npr"],
        budget_npr,
    )
    score += budget_score
    if budget_reason:
        positives.append((budget_score, budget_reason))
    if budget_caution:
        cautions.append((abs(budget_score), budget_caution))

    season_score, season_label, season_reason, season_caution = _season_fit(destination, travel_month)
    score += season_score
    if season_reason:
        positives.append((season_score, season_reason))
    if season_caution:
        cautions.append((abs(season_score), season_caution))

    weather_score, weather_reason, weather_caution = _weather_fit(weather_snapshot, weather_preference)
    score += weather_score
    if weather_reason:
        positives.append((weather_score, weather_reason))
    if weather_caution:
        cautions.append((abs(weather_score), weather_caution))

    preference_score, preference_reasons, preference_cautions = _preference_fit(combined_user_text, destination)
    score += preference_score
    positives.extend(preference_reasons)
    cautions.extend(preference_cautions)

    approved_stays = [
        stay
        for stay in destination.accommodations.all()
        if stay.verification_status == VerificationStatus.APPROVED
    ]
    active_transport = [
        option
        for option in destination.transport_options.all()
        if option.is_active and option.verification_status == VerificationStatus.APPROVED
    ]
    if approved_stays:
        score += 4
        positives.append((4, f"{len(approved_stays)} approved stay option(s) are already mapped for this place."))
    if active_transport:
        score += 4
        positives.append((4, f"{len(active_transport)} approved transport option(s) are available for planning."))

    if weather_snapshot.get("alert_level") == "warning":
        score -= 4
        cautions.append((4, weather_snapshot.get("safety_alert") or "Current weather needs extra caution."))

    match_label = _match_label(score)
    reasons = [text for _, text in sorted(positives, key=lambda item: item[0], reverse=True)[:3]]
    caution = next((text for _, text in sorted(cautions, key=lambda item: item[0], reverse=True)), "")

    return {
        "slug": destination.slug,
        "name": destination.name,
        "province": destination.province,
        "category": destination.category,
        "summary": destination.summary,
        "typical_duration": destination.typical_duration,
        "difficulty": destination.difficulty,
        "best_time_text": destination.best_time_text.replace("|", " | "),
        "estimated_total_npr": cost_estimate["estimated_total_npr"],
        "daily_average_npr": cost_estimate["daily_average_npr"],
        "transport_total_npr": cost_estimate["transport_total_npr"],
        "permit_total_npr": cost_estimate["permit_total_npr"],
        "fit_score": score,
        "match_label": match_label,
        "budget_fit_label": budget_label,
        "season_fit_label": season_label,
        "current_weather": f"{weather_snapshot.get('temperature', '--')}C, {weather_snapshot.get('condition', 'Unavailable')}",
        "weather_alert_level": weather_snapshot.get("alert_level", ""),
        "weather_note": weather_snapshot.get("safety_alert", ""),
        "reasons": reasons,
        "caution": caution,
        "detail_url": reverse("destination_detail", kwargs={"slug": destination.slug}),
    }


def _planner_candidate_destinations() -> list[Destination]:
    candidates = list(
        public_destination_queryset(
            Destination.objects.annotate(
                approved_stay_count=Count(
                    "accommodations",
                    filter=Q(accommodations__verification_status=VerificationStatus.APPROVED),
                    distinct=True,
                ),
                active_transport_count=Count(
                    "transport_options",
                    filter=Q(
                        transport_options__verification_status=VerificationStatus.APPROVED,
                        transport_options__is_active=True,
                    ),
                    distinct=True,
                ),
            )
        )
        .filter(Q(approved_stay_count__gt=0) | Q(active_transport_count__gt=0))
        .exclude(category__in=PLANNER_EXCLUDED_CATEGORIES)
        .exclude(name__iendswith="District Guide")
        .prefetch_related("accommodations", "transport_options")
        .order_by("name")
    )
    if candidates:
        return candidates

    return list(
        public_destination_queryset(
            Destination.objects.prefetch_related("accommodations", "transport_options")
        ).order_by("name")
    )


def _parse_duration_range(raw_duration: str) -> tuple[int, int]:
    text = (raw_duration or "").lower()
    if "half day" in text:
        return (1, 1)

    values = [int(item) for item in re.findall(r"\d+", text)]
    if not values:
        return (2, 5)
    if len(values) == 1:
        value = max(1, values[0])
        return (value, value)
    return (min(values), max(values))


def _parse_cost_range(raw_cost: str) -> tuple[int, int]:
    values: list[int] = []
    for match in re.findall(r"\d[\d,]*", raw_cost or ""):
        values.append(int(match.replace(",", "")))
    if not values:
        return (2500, 7000)
    if len(values) == 1:
        return (values[0], values[0])
    return (min(values), max(values))


def _estimate_trip_cost(destination: Destination, days: int, travelers_count: int) -> dict[str, int]:
    cost_low, cost_high = _parse_cost_range(destination.estimated_daily_cost_npr)
    daily_average_npr = round((cost_low + cost_high) / 2)

    transport_costs = [
        option.one_way_cost_npr
        for option in destination.transport_options.all()
        if option.is_active and option.verification_status == VerificationStatus.APPROVED
    ]
    transport_total_npr = (min(transport_costs) * 2 * travelers_count) if transport_costs else 0
    permit_total_npr = _permit_cost_heuristic(destination) * travelers_count

    return {
        "daily_average_npr": daily_average_npr,
        "transport_total_npr": transport_total_npr,
        "permit_total_npr": permit_total_npr,
        "estimated_total_npr": (daily_average_npr * days * travelers_count) + transport_total_npr + permit_total_npr,
    }


def _permit_cost_heuristic(destination: Destination) -> int:
    slug = destination.slug.lower()
    if "upper-mustang" in slug:
        return 55000
    if "everest" in slug:
        return 3500
    if destination.category.lower() == "trekking":
        return 2500
    if destination.category.lower() == "adventure":
        return 4500
    if destination.category.lower() == "wildlife":
        return 1200
    return 0


def _duration_fit(min_days: int, max_days: int, days: int | None) -> tuple[int, str, str]:
    if days is None:
        return (0, "", "")
    if min_days <= days <= max_days:
        return (
            16,
            f"The typical trip length ({min_days}-{max_days} days) matches your available time well.",
            "",
        )
    if days < min_days:
        short_by = min_days - days
        if short_by == 1:
            return (
                4,
                "You are slightly shorter than the usual trip length, but it can still be workable.",
                "",
            )
        return (
            -14,
            "",
            f"This place usually needs at least {min_days} days, so your timeline may feel rushed.",
        )
    extra_days = days - max_days
    if extra_days <= 2:
        return (
            8,
            "You have a little extra buffer time, which can make the trip more comfortable.",
            "",
        )
    return (
        4,
        "You have more days than the usual minimum, so you could slow the pace or add nearby stops.",
        "",
    )


def _budget_fit(estimated_total_npr: int, budget_npr: int | None) -> tuple[int, str, str, str]:
    if not budget_npr:
        return (0, "Budget open", "The destination stays in the shortlist because you did not set a firm budget.", "")

    if estimated_total_npr <= budget_npr:
        if estimated_total_npr <= budget_npr * 0.82:
            return (
                18,
                "Comfortable fit",
                f"The rough total of NPR {estimated_total_npr:,} sits comfortably inside your budget.",
                "",
            )
        return (
            12,
            "Within budget",
            f"The rough total of NPR {estimated_total_npr:,} is still within your target budget.",
            "",
        )

    if estimated_total_npr <= budget_npr * 1.12:
        return (
            5,
            "Slight stretch",
            "It is close enough to your budget that a cheaper stay or transport choice might make it work.",
            "",
        )

    return (
        -16,
        "Above budget",
        "",
        f"The rough total is about NPR {estimated_total_npr:,}, which is noticeably above your stated budget.",
    )


def _season_fit(destination: Destination, travel_month: int) -> tuple[int, str, str, str]:
    best_months = _best_months_for(destination.best_time_text)
    month_label = calendar.month_name[travel_month]
    if travel_month in best_months:
        return (
            12,
            "In season",
            f"{month_label} is inside the destination's usual best-time window.",
            "",
        )

    if destination.category.lower() in {"heritage", "spiritual"}:
        return (
            3,
            "Flexible season",
            f"{destination.name} can still work outside its main season if you want a city or culture-focused trip.",
            "",
        )

    return (
        -8,
        "Trade-off season",
        "",
        f"{month_label} falls outside the destination's usual best-time window, so weather and logistics may be less ideal.",
    )


def _weather_fit(weather_snapshot: dict[str, object], weather_preference: str) -> tuple[int, str, str]:
    if weather_preference == "any":
        return (0, "", "")

    temperature = weather_snapshot.get("temperature")
    if temperature is None:
        return (0, "", "")
    temperature_value = int(temperature)
    condition = str(weather_snapshot.get("condition") or "").lower()

    if weather_preference == "warm":
        if temperature_value >= 22 and "rain" not in condition:
            return (8, f"Current conditions look warm at around {temperature_value}C.", "")
        if temperature_value >= 18:
            return (4, f"Current conditions are fairly warm at around {temperature_value}C.", "")
        return (-4, "", "Current temperatures are cooler than your weather preference.")

    if weather_preference == "cool":
        if temperature_value <= 18:
            return (8, f"Current conditions are on the cooler side at around {temperature_value}C.", "")
        if temperature_value <= 22:
            return (4, f"Current conditions are still relatively fresh at around {temperature_value}C.", "")
        return (-4, "", "Current temperatures are warmer than your weather preference.")

    if weather_preference == "mild":
        if 16 <= temperature_value <= 25:
            return (8, f"Current conditions are in a comfortable mild range at about {temperature_value}C.", "")
        return (-3, "", "Current temperatures are less balanced than the mild weather you asked for.")

    if weather_preference == "dry":
        if any(token in condition for token in ("rain", "drizzle", "storm", "shower")):
            return (-7, "", "Current weather looks wetter than your stated preference.")
        return (7, "Current weather does not show obvious rain-heavy conditions.", "")

    return (0, "", "")


def _preference_fit(message: str, destination: Destination) -> tuple[int, list[tuple[int, str]], list[tuple[int, str]]]:
    lowered = (message or "").lower()
    category = destination.category.strip().title()
    difficulty = destination.difficulty.strip().title()

    score = 0
    positives: list[tuple[int, str]] = []
    cautions: list[tuple[int, str]] = []

    for rule in PREFERENCE_RULES:
        if not any(keyword in lowered for keyword in rule["keywords"]):
            continue
        if category in rule["categories"]:
            score += 8
            positives.append((8, rule["reason"]))
        elif difficulty in rule["difficulties"]:
            score += 4
            positives.append((4, f"{destination.name} still partially matches the trip style you described."))
        else:
            score -= 2
            cautions.append((2, f"{destination.name} is less aligned with the vibe you described than some alternatives."))

    return (score, positives, cautions)


def _best_months_for(best_time_text: str) -> set[int]:
    normalized = (best_time_text or "").lower()
    if "year-round" in normalized or "year round" in normalized:
        return set(range(1, 13))

    months: set[int] = set()
    for segment in (part.strip() for part in normalized.split("|")):
        segment_months = _months_in_segment(segment)
        months.update(segment_months)
    return months or {timezone.localdate().month}


def _months_in_segment(segment: str) -> set[int]:
    month_hits = [MONTH_ALIASES[token.group(1)] for token in MONTH_TOKEN_PATTERN.finditer(segment)]
    ordered_months = list(dict.fromkeys(month_hits))
    if not ordered_months:
        return set()
    if len(ordered_months) == 1:
        return {ordered_months[0]}
    return _expand_month_range(ordered_months[0], ordered_months[1])


def _expand_month_range(start_month: int, end_month: int) -> set[int]:
    if start_month <= end_month:
        return set(range(start_month, end_month + 1))
    return set(range(start_month, 13)).union(range(1, end_month + 1))


def _season_label(month: int) -> str:
    if month in {3, 4, 5}:
        return "Spring"
    if month in {6, 7, 8}:
        return "Monsoon / Summer"
    if month in {9, 10, 11}:
        return "Autumn"
    return "Winter"


def _match_label(score: int) -> str:
    if score >= 82:
        return "Excellent match"
    if score >= 68:
        return "Strong match"
    if score >= 56:
        return "Possible fit"
    return "Stretch option"


def _build_builtin_answer(
    *,
    message: str,
    summary: dict[str, object],
    recommendations: list[dict[str, object]],
) -> str:
    if not recommendations:
        return "I could not find a strong match yet. Try adding your days, budget, and travel month so I can narrow the trip down better."

    top_choice = recommendations[0]
    alternatives = recommendations[1:]
    parts = [
        (
            f"For {summary['days'] or 'a flexible number of'} days with "
            f"{'a budget of NPR ' + format(summary['budget_npr'], ',') if summary['budget_npr'] else 'an open budget'}, "
            f"{top_choice['name']} looks like the best fit right now."
        ),
        " ".join(top_choice["reasons"][:2]),
    ]

    if alternatives:
        alternative_names = ", ".join(item["name"] for item in alternatives[:2])
        parts.append(f"If you want a different vibe, I would also compare {alternative_names}.")

    if top_choice["caution"]:
        parts.append(f"One trade-off to keep in mind: {top_choice['caution']}")

    parts.append(
        "Season fit is based on each destination's stored best travel window, while the weather note reflects current conditions."
    )
    return " ".join(part for part in parts if part)


def _build_gemini_prompt(
    *,
    message: str,
    conversation: list[dict[str, str]],
    summary: dict[str, object],
    recommendations: list[dict[str, object]],
) -> str:
    history_lines = [
        f"{item['role'].title()}: {item['content']}"
        for item in conversation
    ]
    ranked_lines = []
    for index, recommendation in enumerate(recommendations, start=1):
        ranked_lines.append(
            (
                f"{index}. {recommendation['name']} ({recommendation['category']}, {recommendation['province']}) | "
                f"Typical duration: {recommendation['typical_duration']} | "
                f"Estimated total: NPR {recommendation['estimated_total_npr']:,} | "
                f"Best time: {recommendation['best_time_text']} | "
                f"Current weather: {recommendation['current_weather']} | "
                f"Reasons: {'; '.join(recommendation['reasons']) or 'No additional reasons'} | "
                f"Caution: {recommendation['caution'] or 'No major caution'}."
            )
        )

    return "\n".join(
        [
            "You are the AI trip planner inside a Nepal travel website.",
            "Use only the destinations and figures provided below.",
            "Do not invent destinations, prices, route facts, or future weather forecasts.",
            "Current weather notes describe present conditions only.",
            "Season fit comes from each destination's stored best-time data.",
            "",
            "Traveler request:",
            f"- Latest user message: {message}",
            f"- Days available: {summary['days'] or 'Not specified'}",
            f"- Budget: {'NPR ' + format(summary['budget_npr'], ',') if summary['budget_npr'] else 'Not specified'}",
            f"- Travelers: {summary['travelers_count']}",
            f"- Travel month: {summary['travel_month_label']} ({summary['season_label']})",
            f"- Preferred weather: {summary['weather_preference_label']}",
            "",
            "Recent conversation:",
            *history_lines,
            "",
            "Ranked shortlist:",
            *ranked_lines,
            "",
            "Write a concise answer under 180 words.",
            "Explain the top recommendation, mention one alternative, and include one clear trade-off if relevant.",
            "Keep the tone practical and warm.",
            "Write in plain text only. Do not use Markdown, bullets, or headings.",
        ]
    )


def _call_gemini_trip_planner(prompt: str) -> str:
    cache_key = "ai-trip-planner:" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    cached_response = cache.get(cache_key)
    if cached_response:
        return str(cached_response)

    request = Request(
        f"{settings.GEMINI_BASE_URL}/models/{settings.GEMINI_MODEL}:generateContent",
        data=json.dumps(
            {
                "system_instruction": {
                    "parts": [{"text": GEMINI_TRIP_PLANNER_INSTRUCTIONS}],
                },
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": prompt}],
                    }
                ],
                "generationConfig": {
                    "temperature": 0.55,
                    "maxOutputTokens": 640,
                    "thinkingConfig": {
                        "thinkingBudget": 0,
                    },
                },
            }
        ).encode("utf-8"),
        headers={
            **GEMINI_REQUEST_HEADERS,
            "x-goog-api-key": settings.GEMINI_API_KEY,
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=18) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError):
        return ""

    text = _extract_gemini_response_text(payload)
    if text:
        cache.set(cache_key, text, timeout=settings.AI_TRIP_PLANNER_CACHE_TIMEOUT)
    return text


def _extract_gemini_response_text(payload: dict[str, object]) -> str:
    collected: list[str] = []
    for item in payload.get("candidates", []) or []:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, dict):
            continue
        for part in content.get("parts", []) or []:
            if not isinstance(part, dict):
                continue
            if part.get("text"):
                collected.append(str(part["text"]).strip())
    return _clean_assistant_text("\n".join(part for part in collected if part).strip())


def _clean_assistant_text(text: str) -> str:
    normalized = (text or "").strip()
    for token in ("**", "__", "`"):
        normalized = normalized.replace(token, "")
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()
