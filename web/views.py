from __future__ import annotations

from datetime import date, timedelta
from functools import wraps
import json
from math import ceil
import re
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.utils.text import slugify

from .forms import (
    AccommodationAdminForm,
    AdminLoginForm,
    BudgetPlannerForm,
    BudgetSourceAdminForm,
    ContactForm,
    DestinationAdminForm,
    DestinationBudgetProfileAdminForm,
    RoutePlannerForm,
    SignupForm,
    TransportOptionAdminForm,
    WeatherLookupForm,
)
from .ai_planner import build_ai_planner_response, planner_page_context
from .models import (
    Accommodation,
    BudgetEstimate,
    BudgetSource,
    ContactMessage,
    Destination,
    DestinationBudgetProfile,
    RouteSearch,
    DataSourceType,
    TransportOption,
    TravelStyle,
    TripPlan,
    TripPlanStatus,
    WeatherLookup,
    VerificationStatus,
)
from .public_catalog import public_destination_queryset
from .services import get_route_plan, get_route_plan_from_coordinates, get_weather_snapshot


def _build_destination_filters() -> tuple[list[str], list[str], dict[str, list[str]]]:
    province_and_districts = list(public_destination_queryset().values_list("province", "district"))
    provinces = sorted({province for province, _ in province_and_districts})
    all_districts = sorted({district for _, district in province_and_districts})
    districts_by_province = {
        province: sorted(
            {
                district
                for selected_province, district in province_and_districts
                if selected_province == province
            }
        )
        for province in provinces
    }
    return provinces, all_districts, districts_by_province


def _preferred_travel_style(request: HttpRequest) -> str:
    if not request.user.is_authenticated:
        return TravelStyle.STANDARD
    profile = getattr(request.user, "profile", None)
    return getattr(profile, "travel_style", "") or TravelStyle.STANDARD


def _default_destination(destinations: list[Destination]) -> Destination | None:
    if not destinations:
        return None
    return next((item for item in destinations if item.slug == "everest-base-camp"), destinations[0])


def _approved_budget_profile(destination: Destination | None) -> DestinationBudgetProfile | None:
    if destination is None:
        return None
    try:
        profile = destination.budget_profile
    except DestinationBudgetProfile.DoesNotExist:
        profile = None
    if profile and profile.verification_status == VerificationStatus.APPROVED:
        return profile
    return None


def _approved_accommodations(destination: Destination | None) -> list[Accommodation]:
    if destination is None:
        return []
    return list(
        destination.accommodations.filter(verification_status=VerificationStatus.APPROVED).select_related(
            "price_source"
        )
    )


def _active_transport_options(destination: Destination | None) -> list[TransportOption]:
    if destination is None:
        return []
    return list(
        destination.transport_options.filter(
            is_active=True,
            verification_status=VerificationStatus.APPROVED,
        ).select_related("price_source")
    )


def _recommended_transport(options: list[TransportOption], style: str) -> TransportOption | None:
    if not options:
        return None
    matched = next((option for option in options if option.best_for == style), None)
    return matched or options[0]


def _recommended_accommodation(accommodations: list[Accommodation], style: str) -> Accommodation | None:
    if not accommodations:
        return None
    if style == TravelStyle.BUDGET:
        return accommodations[0]
    if style == TravelStyle.LUXURY:
        return accommodations[-1]
    return accommodations[len(accommodations) // 2]


def _source_type_priority(source_type: str) -> int:
    return {
        DataSourceType.OFFICIAL: 3,
        DataSourceType.PROVIDER: 2,
        DataSourceType.COMMUNITY: 1,
        DataSourceType.ADMIN_REVIEWED: 1,
    }.get(source_type, 0)


def _source_type_badge(source_type: str) -> tuple[str, str]:
    if source_type == DataSourceType.OFFICIAL:
        return ("Official", "trust-badge trust-badge-official")
    if source_type == DataSourceType.PROVIDER:
        return ("Provider verified", "trust-badge trust-badge-provider")
    if source_type == DataSourceType.COMMUNITY:
        return ("Community map", "trust-badge trust-badge-fallback")
    if source_type == DataSourceType.ADMIN_REVIEWED:
        return ("Admin reviewed", "trust-badge trust-badge-admin")
    return ("Estimated", "trust-badge trust-badge-fallback")


def _record_source_details(
    source: BudgetSource | None,
    *,
    fallback_label: str,
    fallback_note: str,
    fallback_url: str = "",
    captured_on=None,
) -> dict[str, str]:
    if source is not None:
        badge_label, badge_class = _source_type_badge(source.source_type)
        return {
            "title": source.title,
            "provider_name": source.provider_name,
            "source_type": source.source_type,
            "source_type_label": badge_label,
            "source_badge_class": badge_class,
            "source_url": source.source_url,
            "captured_on": source.captured_on,
            "captured_on_display": source.captured_on.strftime("%b %d, %Y"),
            "note": source.citation or source.notes or fallback_note,
        }

    badge_label, badge_class = _source_type_badge("")
    captured_on_display = captured_on.strftime("%b %d, %Y") if captured_on else "Not yet reviewed"
    return {
        "title": fallback_label,
        "provider_name": "",
        "source_type": "",
        "source_type_label": badge_label,
        "source_badge_class": badge_class,
        "source_url": fallback_url,
        "captured_on": captured_on,
        "captured_on_display": captured_on_display,
        "note": fallback_note,
    }


def _primary_profile_source(profile: DestinationBudgetProfile | None) -> BudgetSource | None:
    if profile is None:
        return None
    sources = list(profile.sources.all())
    if not sources:
        return None
    sources.sort(key=lambda item: (_source_type_priority(item.source_type), item.captured_on), reverse=True)
    return sources[0]


def _extract_cost_values(raw_cost_text: str) -> list[int]:
    values: list[int] = []
    for raw_value in re.findall(r"\d[\d,]*", raw_cost_text or ""):
        try:
            values.append(int(raw_value.replace(",", "")))
        except ValueError:
            continue
    return values


def _daily_reference_cost_for(
    destination: Destination | None,
    style: str,
    budget_profile: DestinationBudgetProfile | None = None,
) -> int:
    if budget_profile is not None:
        return budget_profile.daily_cost_for(style)

    if destination is None:
        return {
            TravelStyle.BUDGET: 2200,
            TravelStyle.STANDARD: 4200,
            TravelStyle.LUXURY: 8200,
        }.get(style, 4200)

    extracted_values = _extract_cost_values(destination.estimated_daily_cost_npr)
    if not extracted_values:
        return {
            TravelStyle.BUDGET: 2400,
            TravelStyle.STANDARD: 4500,
            TravelStyle.LUXURY: 9000,
        }.get(style, 4500)

    low_cost = min(extracted_values)
    high_cost = max(extracted_values)
    if style == TravelStyle.BUDGET:
        return low_cost
    if style == TravelStyle.LUXURY:
        return high_cost
    return round((low_cost + high_cost) / 2)


def _season_profile_for_month(
    month: int,
    budget_profile: DestinationBudgetProfile | None = None,
) -> dict[str, object]:
    season_profiles = {
        "peak": {
            "months": {3, 4, 10, 11},
            "label": "Peak season (Spring/Autumn)",
            "multiplier": (
                budget_profile.season_multiplier_for_month(3) if budget_profile else 1.14
            ),
            "note": (
                "Approved destination profile raises rates for peak demand."
                if budget_profile
                else "Higher demand for stays, flights, and guides."
            ),
        },
        "shoulder": {
            "months": {2, 5, 9, 12},
            "label": "Shoulder season",
            "multiplier": (
                budget_profile.season_multiplier_for_month(2) if budget_profile else 1.05
            ),
            "note": (
                "Approved destination profile keeps shoulder-season pricing moderate."
                if budget_profile
                else "Balanced weather with moderate pricing."
            ),
        },
        "monsoon": {
            "months": {6, 7, 8},
            "label": "Monsoon season",
            "multiplier": (
                budget_profile.season_multiplier_for_month(6) if budget_profile else 0.90
            ),
            "note": (
                "Approved destination profile lowers rates, but weather risk still matters."
                if budget_profile
                else "Lower accommodation rates but weather disruptions can raise contingency."
            ),
        },
        "winter": {
            "months": {1},
            "label": "Winter season",
            "multiplier": (
                budget_profile.season_multiplier_for_month(1) if budget_profile else 0.93
            ),
            "note": (
                "Approved destination profile adjusts winter pricing for lower demand."
                if budget_profile
                else "Lower demand in colder regions, but mountain logistics stay costly."
            ),
        },
    }
    selected_month = month if 1 <= month <= 12 else timezone.localdate().month
    for profile in season_profiles.values():
        if selected_month in profile["months"]:
            return {
                "label": profile["label"],
                "multiplier": profile["multiplier"],
                "note": profile["note"],
            }
    fallback = season_profiles["shoulder"]
    return {
        "label": fallback["label"],
        "multiplier": fallback["multiplier"],
        "note": fallback["note"],
    }


def _province_cost_multiplier(destination: Destination | None) -> float:
    if destination is None:
        return 1.0
    return {
        "koshi": 1.08,
        "madhesh": 0.90,
        "bagmati": 1.00,
        "gandaki": 1.05,
        "lumbini": 0.95,
        "karnali": 1.18,
        "sudurpashchim": 1.10,
    }.get(destination.province.strip().lower(), 1.0)


def _category_cost_multiplier(destination: Destination | None) -> float:
    if destination is None:
        return 1.0
    return {
        "trekking": 1.20,
        "adventure": 1.22,
        "wildlife": 1.08,
        "heritage": 0.94,
        "spiritual": 0.92,
        "leisure": 1.00,
    }.get(destination.category.strip().lower(), 1.0)


def _elevation_cost_multiplier(destination: Destination | None) -> float:
    elevation = destination.elevation_m if destination else None
    if not elevation:
        return 1.0
    if elevation >= 5000:
        return 1.26
    if elevation >= 4000:
        return 1.18
    if elevation >= 3000:
        return 1.11
    if elevation >= 2000:
        return 1.06
    if elevation >= 1000:
        return 1.02
    return 1.0


def _local_mobility_per_day(
    style: str,
    destination: Destination | None,
    budget_profile: DestinationBudgetProfile | None = None,
) -> int:
    if budget_profile is not None:
        return budget_profile.local_mobility_for(style)

    category = (destination.category if destination else "").strip().lower()
    style_base = {
        TravelStyle.BUDGET: 380,
        TravelStyle.STANDARD: 620,
        TravelStyle.LUXURY: 1200,
    }.get(style, 620)
    category_addon = {
        "trekking": 380,
        "adventure": 420,
        "wildlife": 260,
        "heritage": 140,
        "spiritual": 120,
        "leisure": 180,
    }.get(category, 180)
    return style_base + category_addon


def _guide_and_porter_rates(
    style: str,
    budget_profile: DestinationBudgetProfile | None = None,
) -> tuple[int, int]:
    if budget_profile is not None:
        return budget_profile.guide_daily_for(style), budget_profile.porter_daily_for(style)

    guide_daily = {
        TravelStyle.BUDGET: 2800,
        TravelStyle.STANDARD: 3400,
        TravelStyle.LUXURY: 4700,
    }.get(style, 3400)
    porter_daily = {
        TravelStyle.BUDGET: 1800,
        TravelStyle.STANDARD: 2300,
        TravelStyle.LUXURY: 3000,
    }.get(style, 2300)
    return guide_daily, porter_daily


def _permit_cost_for(
    destination: Destination | None,
    duration_days: int,
    budget_profile: DestinationBudgetProfile | None = None,
) -> dict[str, object]:
    if budget_profile is not None:
        permit_total = budget_profile.permit_total_for_days(duration_days)
        notes = []
        if budget_profile.permit_flat_cost_npr:
            notes.append("Fixed entry and permit charges are included from the approved destination profile.")
        if budget_profile.permit_base_cost_npr:
            notes.append("Restricted-area or duration-based permit pricing has been applied from approved data.")
        if not notes:
            notes.append("No approved permit fee is required for this destination profile.")

        return {
            "per_traveler_cost": permit_total,
            "notes": notes,
            "restricted_area_cost": budget_profile.permit_base_cost_npr,
            "pricing_model": (
                f"NPR {budget_profile.permit_flat_cost_npr:,} fixed"
                if budget_profile.permit_base_cost_npr == 0
                else f"NPR {budget_profile.permit_base_cost_npr:,} for first {budget_profile.permit_base_days} day(s)"
            ),
            "source": _primary_profile_source(budget_profile),
        }

    if destination is None:
        return {
            "per_traveler_cost": 0,
            "notes": ["No destination permit profile available."],
            "restricted_area_cost": 0,
            "pricing_model": "No permit profile",
            "source": None,
        }

    category = destination.category.strip().lower()
    base_permit_cost = {
        "trekking": 3500,
        "adventure": 5000,
        "wildlife": 1800,
        "heritage": 1000,
        "spiritual": 800,
        "leisure": 0,
    }.get(category, 1200)

    notes = []
    if base_permit_cost > 0:
        notes.append("Standard park/area permits included.")
    else:
        notes.append("No standard permit required for this destination.")

    high_altitude_surcharge = 0
    if destination.elevation_m and destination.elevation_m >= 4500:
        high_altitude_surcharge = 1800
        notes.append("High-altitude entry/management surcharge included.")

    restricted_area_cost = 0
    slug_lower = destination.slug.lower()
    restricted_profiles = {
        "upper-mustang": 55000,
        "upper-dolpo": 50000,
        "manaslu": 22000,
        "kanchenjunga": 18000,
        "api-saipal": 12000,
    }
    for keyword, fee in restricted_profiles.items():
        if keyword in slug_lower:
            restricted_area_cost = fee
            notes.append("Restricted-area permit surcharge included.")
            break

    per_traveler_cost = base_permit_cost + high_altitude_surcharge + restricted_area_cost
    return {
        "per_traveler_cost": per_traveler_cost,
        "notes": notes,
        "restricted_area_cost": restricted_area_cost,
        "pricing_model": "Fallback permit heuristic",
        "source": None,
    }


def _register_source_card(
    source_catalog: dict[tuple[str, str, object], dict[str, object]],
    details: dict[str, object],
    component_label: str,
) -> None:
    key = (
        str(details.get("title") or ""),
        str(details.get("source_url") or ""),
        details.get("captured_on"),
    )
    if key not in source_catalog:
        source_catalog[key] = {**details, "components": []}
    components = source_catalog[key]["components"]
    if component_label not in components:
        components.append(component_label)


def _confidence_summary(
    source_catalog: dict[tuple[str, str, object], dict[str, object]],
    has_fallback: bool,
) -> dict[str, str]:
    source_types = {
        str(card.get("source_type") or "")
        for card in source_catalog.values()
        if card.get("source_type")
    }
    if has_fallback or not source_types:
        return {
            "label": "Estimated fallback",
            "class_name": "trust-panel trust-panel-fallback",
            "description": "Some parts of this budget still rely on modeled assumptions because approved source data is incomplete.",
        }
    if source_types == {DataSourceType.OFFICIAL}:
        return {
            "label": "Official-backed",
            "class_name": "trust-panel trust-panel-official",
            "description": "Every major budget input came from approved official sources.",
        }
    return {
        "label": "Mixed verified",
        "class_name": "trust-panel trust-panel-mixed",
        "description": "This estimate combines official fees with provider or admin-reviewed pricing baselines.",
    }


def _calculate_budget_estimate(
    destination: Destination | None,
    duration_days: int,
    travelers_count: int,
    style: str,
    accommodation: Accommodation | None,
    transport_option: TransportOption | None,
    travel_month: int | None,
    include_guide_porter: bool,
) -> dict[str, object]:
    budget_profile = _approved_budget_profile(destination)

    if accommodation is None and destination is not None:
        accommodation = _recommended_accommodation(_approved_accommodations(destination), style)

    if transport_option is None and destination is not None:
        transport_option = _recommended_transport(_active_transport_options(destination), style)

    selected_month = travel_month if travel_month and 1 <= travel_month <= 12 else timezone.localdate().month
    season_profile = _season_profile_for_month(selected_month, budget_profile)
    province_multiplier = _province_cost_multiplier(destination)
    category_multiplier = _category_cost_multiplier(destination)
    elevation_multiplier = _elevation_cost_multiplier(destination)
    season_multiplier = float(season_profile["multiplier"])

    if budget_profile is not None:
        destination_multiplier = round(season_multiplier, 3)
        reference_daily_cost = _daily_reference_cost_for(destination, style, budget_profile)
        food_misc_per_day = round(reference_daily_cost * season_multiplier)
        local_mobility_per_day = round(_local_mobility_per_day(style, destination, budget_profile) * season_multiplier)
    else:
        destination_multiplier = round(
            province_multiplier
            * category_multiplier
            * elevation_multiplier
            * season_multiplier,
            3,
        )
        reference_daily_cost = _daily_reference_cost_for(destination, style)
        style_daily_base = {
            TravelStyle.BUDGET: 1200,
            TravelStyle.STANDARD: 2300,
            TravelStyle.LUXURY: 4600,
        }.get(style, 2300)
        food_misc_per_day = max(style_daily_base, round(reference_daily_cost * 0.52))
        food_misc_per_day = round(food_misc_per_day * destination_multiplier)
        local_mobility_per_day = _local_mobility_per_day(style, destination)
        local_mobility_per_day = round(local_mobility_per_day * province_multiplier * season_multiplier)

    travelers_count = max(1, travelers_count)
    room_count = max(1, ceil(travelers_count / 2))
    nights = max(duration_days - 1, 1)
    accommodation_total = accommodation.nightly_cost_npr * nights * room_count if accommodation else 0
    accommodation_multiplier = 1 + ((season_multiplier - 1.0) * 0.65)
    accommodation_total = round(accommodation_total * accommodation_multiplier)

    food_misc_total = food_misc_per_day * duration_days * travelers_count
    local_mobility_total = local_mobility_per_day * duration_days * travelers_count

    permit_details = _permit_cost_for(destination, duration_days, budget_profile)
    permit_total = int(permit_details["per_traveler_cost"]) * travelers_count

    raw_transport_total = (transport_option.round_trip_cost_npr if transport_option else 0) * travelers_count
    if budget_profile is not None:
        transport_total = raw_transport_total
    else:
        transport_multiplier = 1 + ((elevation_multiplier - 1.0) * 0.5) + ((category_multiplier - 1.0) * 0.35)
        transport_total = round(raw_transport_total * max(1.0, transport_multiplier))

    category = (destination.category if destination else "").strip().lower()
    guide_porter_total = 0
    if include_guide_porter and category in {"trekking", "adventure"}:
        guide_daily, porter_daily = _guide_and_porter_rates(style, budget_profile)
        guide_units = max(1, ceil(travelers_count / 5))
        porter_units = max(1, ceil(travelers_count / 2))
        guide_porter_total = duration_days * ((guide_daily * guide_units) + (porter_daily * porter_units))
        if budget_profile is None and elevation_multiplier >= 1.11:
            guide_porter_total = round(guide_porter_total * 1.05)

    subtotal = (
        accommodation_total
        + food_misc_total
        + local_mobility_total
        + permit_total
        + transport_total
        + guide_porter_total
    )
    if budget_profile is not None:
        contingency_rate = max(0.0, budget_profile.contingency_rate_percent / 100)
    else:
        contingency_rate = 0.08
        if category in {"trekking", "adventure"}:
            contingency_rate = 0.11
        if season_multiplier < 1.0:
            contingency_rate += 0.01

    contingency_total = round(subtotal * contingency_rate)
    estimated_total = subtotal + contingency_total

    total_per_person_npr = round(estimated_total / travelers_count)
    daily_per_person_npr = round(estimated_total / max(1, travelers_count * duration_days))
    low_estimate_npr = round(estimated_total * 0.90)
    high_estimate_npr = round(estimated_total * 1.12)

    profile_source = _primary_profile_source(budget_profile)
    profile_source_details = _record_source_details(
        profile_source,
        fallback_label="Modeled destination baseline",
        fallback_note="This destination still uses internal fallbacks because no approved budget profile was found.",
        captured_on=budget_profile.last_verified_at if budget_profile else None,
    )
    accommodation_source_details = _record_source_details(
        accommodation.price_source if accommodation else None,
        fallback_label="Accommodation price not verified",
        fallback_note="The stay price has not been linked to an approved source yet.",
        captured_on=accommodation.last_verified_at if accommodation else None,
    )
    transport_source_details = _record_source_details(
        transport_option.price_source if transport_option else None,
        fallback_label="Transport fare not verified",
        fallback_note="This transport fare has not been linked to an approved source yet.",
        captured_on=transport_option.last_verified_at if transport_option else None,
    )
    permit_source_details = _record_source_details(
        permit_details["source"],
        fallback_label="Permit fallback rule",
        fallback_note="Permit pricing was modeled because no approved destination permit record was available.",
        captured_on=budget_profile.last_verified_at if budget_profile else None,
    )

    source_catalog: dict[tuple[str, str, object], dict[str, object]] = {}
    if budget_profile is not None:
        for profile_source_link in budget_profile.destinationbudgetprofilesource_set.select_related("source").all():
            _register_source_card(
                source_catalog,
                _record_source_details(
                    profile_source_link.source,
                    fallback_label="Destination profile source",
                    fallback_note="Approved destination profile source.",
                ),
                profile_source_link.components_text or "Destination profile",
            )
    if food_misc_total:
        _register_source_card(source_catalog, profile_source_details, "Daily spend")
    if local_mobility_total:
        _register_source_card(source_catalog, profile_source_details, "Local movement")
    if permit_total:
        _register_source_card(source_catalog, permit_source_details, "Permits")
    if accommodation_total and accommodation is not None:
        _register_source_card(source_catalog, accommodation_source_details, "Accommodation")
    if transport_total and transport_option is not None:
        _register_source_card(source_catalog, transport_source_details, "Arrival transport")
    if guide_porter_total:
        _register_source_card(source_catalog, profile_source_details, "Guide / porter")

    has_fallback_data = budget_profile is None
    if accommodation and (
        accommodation.verification_status != VerificationStatus.APPROVED or accommodation.price_source is None
    ):
        has_fallback_data = True
    if transport_option and (
        transport_option.verification_status != VerificationStatus.APPROVED or transport_option.price_source is None
    ):
        has_fallback_data = True
    if permit_total and permit_details["source"] is None:
        has_fallback_data = True

    confidence = _confidence_summary(source_catalog, has_fallback_data)

    source_cards = sorted(
        source_catalog.values(),
        key=lambda card: (
            _source_type_priority(str(card.get("source_type") or "")),
            card.get("captured_on") or date.min,
            str(card.get("title") or ""),
        ),
        reverse=True,
    )
    last_verified_dates = [
        item
        for item in [
            budget_profile.last_verified_at if budget_profile else None,
            accommodation.last_verified_at if accommodation else None,
            transport_option.last_verified_at if transport_option else None,
        ]
        if item is not None
    ]
    last_verified_at = max(last_verified_dates) if last_verified_dates else None
    approved_dates = [
        item
        for item in [
            budget_profile.approved_at if budget_profile else None,
            accommodation.approved_at if accommodation else None,
            transport_option.approved_at if transport_option else None,
        ]
        if item is not None
    ]
    latest_approval = max(approved_dates) if approved_dates else None
    approvers = [
        user.get_full_name() or user.get_username()
        for user in [
            budget_profile.approved_by if budget_profile else None,
            accommodation.approved_by if accommodation else None,
            transport_option.approved_by if transport_option else None,
        ]
        if user is not None
    ]

    breakdown_rows = [
        {
            "label": "Accommodation",
            "amount": accommodation_total,
            "source_label": accommodation_source_details["source_type_label"] if accommodation else "Not selected",
            "source_class": accommodation_source_details["source_badge_class"] if accommodation else "trust-badge",
            "note": accommodation_source_details["title"] if accommodation else "No stay selected",
        },
        {
            "label": "Food and daily spending",
            "amount": food_misc_total,
            "source_label": profile_source_details["source_type_label"],
            "source_class": profile_source_details["source_badge_class"],
            "note": profile_source_details["title"],
        },
        {
            "label": "Local transport and movement",
            "amount": local_mobility_total,
            "source_label": profile_source_details["source_type_label"],
            "source_class": profile_source_details["source_badge_class"],
            "note": profile_source_details["title"],
        },
        {
            "label": "Permits and entry fees",
            "amount": permit_total,
            "source_label": permit_source_details["source_type_label"],
            "source_class": permit_source_details["source_badge_class"],
            "note": str(permit_details["pricing_model"]),
        },
        {
            "label": "Arrival transport",
            "amount": transport_total,
            "source_label": transport_source_details["source_type_label"] if transport_option else "Not selected",
            "source_class": transport_source_details["source_badge_class"] if transport_option else "trust-badge",
            "note": transport_source_details["title"] if transport_option else "No transport selected",
        },
        {
            "label": "Guide and porter support",
            "amount": guide_porter_total,
            "source_label": profile_source_details["source_type_label"] if guide_porter_total else "Optional",
            "source_class": profile_source_details["source_badge_class"] if guide_porter_total else "trust-badge",
            "note": (
                f"Approved daily support rates from {profile_source_details['title']}"
                if guide_porter_total
                else "Only added when support is enabled"
            ),
        },
        {
            "label": "Contingency buffer",
            "amount": contingency_total,
            "source_label": "Planner rule",
            "source_class": "trust-badge trust-badge-admin",
            "note": f"{round(contingency_rate * 100)}% contingency policy",
        },
    ]

    if budget_profile is not None:
        cost_factors = [
            {
                "label": "Approved data profile",
                "value": destination.name if destination else "Destination profile",
                "multiplier": f"{budget_profile.source_count} source(s)",
            },
            {
                "label": "Seasonal adjustment",
                "value": str(season_profile["label"]),
                "multiplier": f"{season_multiplier:.2f}x",
            },
            {
                "label": "Permit model",
                "value": str(permit_details["pricing_model"]),
                "multiplier": "Approved rule",
            },
            {
                "label": "Evidence status",
                "value": confidence["label"],
                "multiplier": f"{len(source_cards)} source(s)",
            },
        ]
    else:
        cost_factors = [
            {
                "label": "Season",
                "value": str(season_profile["label"]),
                "multiplier": f"{season_multiplier:.2f}x",
            },
            {
                "label": "Province logistics",
                "value": destination.province if destination else "General Nepal baseline",
                "multiplier": f"{province_multiplier:.2f}x",
            },
            {
                "label": "Destination category",
                "value": destination.category if destination else "General",
                "multiplier": f"{category_multiplier:.2f}x",
            },
            {
                "label": "Altitude effect",
                "value": f"{destination.elevation_m} m" if destination and destination.elevation_m else "Low altitude",
                "multiplier": f"{elevation_multiplier:.2f}x",
            },
        ]

    evidence_warnings = []
    if budget_profile is None:
        evidence_warnings.append("No approved destination budget profile exists yet, so fallback modeling is still active.")
    if accommodation and accommodation.price_source is None:
        evidence_warnings.append("The selected accommodation has not been linked to a verifiable price source yet.")
    if transport_option and transport_option.price_source is None:
        evidence_warnings.append("The selected transport option has not been linked to a verifiable price source yet.")
    if permit_total and permit_details["source"] is None:
        evidence_warnings.append("Permit pricing is still using a fallback rule for this destination.")

    return {
        "accommodation_total": accommodation_total,
        "food_misc_total": food_misc_total,
        "local_mobility_total": local_mobility_total,
        "guide_porter_total": guide_porter_total,
        "permit_total": permit_total,
        "transport_total": transport_total,
        "contingency_total": contingency_total,
        "estimated_total": estimated_total,
        "room_count": room_count,
        "travel_month": selected_month,
        "season_label": str(season_profile["label"]),
        "season_note": str(season_profile["note"]),
        "destination_multiplier": destination_multiplier,
        "contingency_rate_percent": round(contingency_rate * 100),
        "daily_per_person_npr": daily_per_person_npr,
        "total_per_person_npr": total_per_person_npr,
        "low_estimate_npr": low_estimate_npr,
        "high_estimate_npr": high_estimate_npr,
        "cost_factors": cost_factors,
        "permit_notes": permit_details["notes"],
        "restricted_area_cost_npr": permit_details["restricted_area_cost"],
        "reference_daily_cost_npr": reference_daily_cost,
        "permit_pricing_model": permit_details["pricing_model"],
        "breakdown_rows": breakdown_rows,
        "source_cards": source_cards,
        "source_count": len(source_cards),
        "confidence_label": confidence["label"],
        "confidence_panel_class": confidence["class_name"],
        "confidence_description": confidence["description"],
        "last_verified_display": last_verified_at.strftime("%b %d, %Y") if last_verified_at else "Pending first review",
        "approved_display": latest_approval.strftime("%b %d, %Y") if latest_approval else "Pending approval",
        "approved_by_display": ", ".join(dict.fromkeys(approvers)) if approvers else "Admin review pending",
        "profile_summary": budget_profile.summary if budget_profile and budget_profile.summary else "No approved summary yet.",
        "public_notes": budget_profile.public_notes if budget_profile else "",
        "evidence_warnings": evidence_warnings,
        "uses_approved_profile": budget_profile is not None,
    }


def _supported_destination_for(query: str) -> Destination | None:
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        return None

    normalized = slugify(cleaned_query)
    return (
        public_destination_queryset().filter(
            Q(name__iexact=cleaned_query)
            | Q(slug=normalized)
            | Q(district__iexact=cleaned_query)
            | Q(name__icontains=cleaned_query)
        )
        .prefetch_related("transport_options")
        .first()
    )


def _is_admin_user(user: User) -> bool:
    return user.is_authenticated and (user.is_staff or user.is_superuser)


def _redirect_admin_user(request: HttpRequest) -> HttpResponse | None:
    if _is_admin_user(request.user):
        return redirect("admin_dashboard")
    return None


def user_portal_required(view_func):
    @wraps(view_func)
    def wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        admin_redirect = _redirect_admin_user(request)
        if admin_redirect is not None:
            return admin_redirect
        if not request.user.is_authenticated:
            login_url = f"{reverse('login')}?next={quote(request.get_full_path())}"
            return redirect(login_url)
        return view_func(request, *args, **kwargs)

    return wrapped


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if not request.user.is_authenticated:
            login_url = f"{reverse('login')}?next={quote(request.get_full_path())}"
            return redirect(login_url)
        if not _is_admin_user(request.user):
            messages.error(request, "Only admin accounts can access the admin portal.")
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)

    return wrapped


def _build_recent_activity(request: HttpRequest) -> list[dict[str, object]]:
    if not request.user.is_authenticated:
        return []

    activity_items: list[dict[str, object]] = []

    for trip_plan in request.user.trip_plans.select_related("destination")[:5]:
        activity_items.append(
            {
                "icon": "suitcase-rolling",
                "icon_color": "#8d6e63",
                "title": f"Saved trip plan for {trip_plan.destination.name}",
                "meta": f"{trip_plan.travelers_count} traveler(s) | NPR {trip_plan.estimated_total_npr:,}",
                "timestamp": trip_plan.updated_at,
            }
        )

    for estimate in request.user.budget_estimates.select_related("destination")[:5]:
        destination_name = estimate.destination.name if estimate.destination else "your trip"
        activity_items.append(
            {
                "icon": "calculator",
                "icon_color": "#0056b3",
                "title": f"Calculated budget for {destination_name}",
                "meta": f"NPR {estimate.estimated_total_npr:,}",
                "timestamp": estimate.created_at,
            }
        )

    for route_search in request.user.route_searches.all()[:5]:
        distance_label = f"{route_search.distance_km:.1f} km" if route_search.distance_km else "Route updated"
        activity_items.append(
            {
                "icon": "route",
                "icon_color": "#2e7d32",
                "title": f"Planned route from {route_search.origin} to {route_search.destination}",
                "meta": distance_label,
                "timestamp": route_search.created_at,
            }
        )

    for weather_lookup in request.user.weather_lookups.all()[:5]:
        condition = weather_lookup.condition or "Conditions reviewed"
        activity_items.append(
            {
                "icon": "cloud-sun",
                "icon_color": "#ff9800",
                "title": f"Checked weather for {weather_lookup.city}",
                "meta": condition,
                "timestamp": weather_lookup.created_at,
            }
        )

    activity_items.sort(key=lambda item: item["timestamp"], reverse=True)
    return activity_items[:6]


def _admin_dashboard_metrics() -> list[dict[str, object]]:
    recent_sign_in_cutoff = timezone.now() - timedelta(days=30)
    return [
        {"label": "Active user accounts", "value": User.objects.filter(is_active=True).count()},
        {
            "label": "Signed in during last 30 days",
            "value": User.objects.filter(last_login__gte=recent_sign_in_cutoff).count(),
        },
        {"label": "Saved trips by tourists", "value": TripPlan.objects.count()},
        {"label": "Budget saves", "value": BudgetEstimate.objects.count()},
        {"label": "Route saves", "value": RouteSearch.objects.count()},
        {"label": "Weather lookups", "value": WeatherLookup.objects.count()},
        {"label": "Managed destinations", "value": Destination.objects.count()},
        {
            "label": "Approved budget profiles",
            "value": DestinationBudgetProfile.objects.filter(
                verification_status=VerificationStatus.APPROVED
            ).count(),
        },
        {
            "label": "Pricing items pending review",
            "value": Accommodation.objects.filter(verification_status=VerificationStatus.PENDING).count()
            + TransportOption.objects.filter(verification_status=VerificationStatus.PENDING).count()
            + DestinationBudgetProfile.objects.filter(verification_status=VerificationStatus.PENDING).count(),
        },
        {"label": "Contact messages", "value": ContactMessage.objects.count()},
    ]


def _safe_next_url(request: HttpRequest, fallback: str) -> str:
    next_url = request.POST.get("next") or request.GET.get("next") or fallback
    if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}):
        return fallback
    return next_url


def _apply_approval_metadata(instance: object, user: User) -> None:
    verification_status = getattr(instance, "verification_status", "")
    if verification_status == VerificationStatus.APPROVED:
        if getattr(instance, "approved_by", None) is None:
            setattr(instance, "approved_by", user)
        if getattr(instance, "approved_at", None) is None:
            setattr(instance, "approved_at", timezone.now())
        if getattr(instance, "last_verified_at", None) is None:
            setattr(instance, "last_verified_at", timezone.localdate())
        return

    if hasattr(instance, "approved_by"):
        setattr(instance, "approved_by", None)
    if hasattr(instance, "approved_at"):
        setattr(instance, "approved_at", None)


def _budget_planner_state(
    form: BudgetPlannerForm,
    fallback_destination: Destination | None,
    default_style: str,
) -> dict[str, object]:
    if form.is_valid():
        destination = form.cleaned_data["destination"]
        days = form.cleaned_data["days"]
        style = form.cleaned_data["style"]
        travelers_count = form.cleaned_data["travelers_count"]
        travel_month = form.cleaned_data.get("travel_month") or timezone.localdate().month
        include_guide_porter = bool(form.cleaned_data.get("include_guide_porter"))
    else:
        destination = fallback_destination
        days = 7
        style = default_style
        travelers_count = 1
        travel_month = timezone.localdate().month
        destination_category = (destination.category if destination else "").strip().lower()
        include_guide_porter = destination_category in {"trekking", "adventure"}

    accommodation_options = _approved_accommodations(destination)
    transport_options = _active_transport_options(destination)

    if form.is_valid():
        accommodation = form.cleaned_data["accommodation"] or _recommended_accommodation(accommodation_options, style)
        transport = form.cleaned_data["transport"] or _recommended_transport(transport_options, style)
    else:
        accommodation = _recommended_accommodation(accommodation_options, style)
        transport = _recommended_transport(transport_options, style)

    estimate = _calculate_budget_estimate(
        destination,
        days,
        travelers_count,
        style,
        accommodation,
        transport,
        travel_month,
        include_guide_porter,
    )
    return {
        "destination": destination,
        "days": days,
        "style": style,
        "travelers_count": travelers_count,
        "travel_month": travel_month,
        "include_guide_porter": include_guide_porter,
        "accommodation_options": accommodation_options,
        "transport_options": transport_options,
        "selected_accommodation": accommodation,
        "selected_transport": transport,
        "estimate": estimate,
    }


def landing(request: HttpRequest) -> HttpResponse:
    admin_redirect = _redirect_admin_user(request)
    if admin_redirect is not None:
        return admin_redirect

    public_destinations = public_destination_queryset()
    featured_destinations = public_destinations.only(
        "slug",
        "name",
        "image_url",
        "province",
        "category",
        "summary",
        "typical_duration",
        "difficulty",
    ).order_by("name")[:6]
    return render(
        request,
        "web/landing.html",
        {
            "featured_destinations": featured_destinations,
            "summary_metrics": [
                {"label": "Destinations in the guide", "value": public_destinations.count()},
                {
                    "label": "Provinces represented",
                    "value": public_destinations.values("province").distinct().count(),
                },
                {
                    "label": "Stay options mapped",
                    "value": Accommodation.objects.filter(
                        verification_status=VerificationStatus.APPROVED,
                        destination__in=public_destinations,
                    ).count(),
                },
                {
                    "label": "Transport records tracked",
                    "value": TransportOption.objects.filter(
                        verification_status=VerificationStatus.APPROVED,
                        is_active=True,
                        destination__in=public_destinations,
                    ).count(),
                },
            ],
            "feature_cards": [
                {
                    "icon": "fa-map-location-dot",
                    "title": "Destinations",
                    "description": "Browse Nepal destinations with clearer summaries, duration hints, and travel style context.",
                },
                {
                    "icon": "fa-compass",
                    "title": "Trip Planner",
                    "description": "Build your trip plan by entering your days, budget, travel month, and weather preference.",
                },
                {
                    "icon": "fa-wallet",
                    "title": "Budget Calculator",
                    "description": "Estimate trip costs with destination profiles, stay options, and transport records.",
                },
                {
                    "icon": "fa-route",
                    "title": "Route Planner",
                    "description": "Check route distance and duration before you commit to a destination.",
                },
                {
                    "icon": "fa-cloud-sun",
                    "title": "Weather Checks",
                    "description": "Review current weather snapshots and safety notes before you travel.",
                },
                {
                    "icon": "fa-clock-rotate-left",
                    "title": "Saved History",
                    "description": "Keep your budget estimates, routes, weather lookups, and trip plans in one place.",
                },
            ],
            "planning_points": [
                "Compare destinations by region, duration, category, and difficulty without jumping across tabs.",
                "Use the trip planner to map your time, budget, season, and weather preferences.",
                "Estimate travel costs before you commit to a destination.",
                "Check route duration and weather updates before finalizing the trip.",
                "Save your plans to the dashboard after signing in.",
            ],
        },
    )


def ai_planner(request: HttpRequest) -> HttpResponse:
    admin_redirect = _redirect_admin_user(request)
    if admin_redirect is not None:
        return admin_redirect

    return render(
        request,
        "web/ai_planner.html",
        planner_page_context(),
    )


def ai_planner_chat(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "POST required."}, status=405)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"error": "Send a valid JSON body."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"error": "JSON body must be an object."}, status=400)

    return JsonResponse(build_ai_planner_response(payload))


def signup(request: HttpRequest) -> HttpResponse:
    admin_redirect = _redirect_admin_user(request)
    if admin_redirect is not None:
        return admin_redirect

    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, "Account created. Welcome!")
            return redirect("dashboard")
    else:
        form = SignupForm()

    return render(request, "web/signup.html", {"form": form})


def admin_login(request: HttpRequest) -> HttpResponse:
    next_url = _safe_next_url(request, reverse("admin_dashboard"))
    return redirect(f"{reverse('login')}?next={quote(next_url)}")


class UserLoginView(auth_views.LoginView):
    template_name = "web/login.html"
    redirect_authenticated_user = False

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        admin_redirect = _redirect_admin_user(request)
        if admin_redirect is not None:
            return admin_redirect
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self) -> str:
        if _is_admin_user(self.request.user):
            return reverse("admin_dashboard")
        return super().get_success_url()


@admin_required
def admin_dashboard(request: HttpRequest) -> HttpResponse:
    trip_status_counts = [
        {
            "label": label,
            "value": TripPlan.objects.filter(status=value).count(),
        }
        for value, label in TripPlanStatus.choices
    ]
    top_destinations = Destination.objects.annotate(
        saved_trip_count=Count("trip_plans", distinct=True),
        saved_budget_count=Count("budget_estimates", distinct=True),
    ).order_by("-saved_trip_count", "-saved_budget_count", "name")[:6]
    active_users = User.objects.filter(is_active=True).annotate(
        saved_trip_count=Count("trip_plans", distinct=True),
        budget_count=Count("budget_estimates", distinct=True),
        route_count=Count("route_searches", distinct=True),
        weather_count=Count("weather_lookups", distinct=True),
    ).order_by("-saved_trip_count", "-last_login", "-date_joined")[:8]
    recent_trips = TripPlan.objects.select_related("user", "destination").order_by("-updated_at")[:8]
    recent_messages = ContactMessage.objects.select_related("user").all()[:6]

    return render(
        request,
        "web/admin/dashboard.html",
        {
            "admin_metrics": _admin_dashboard_metrics(),
            "trip_status_counts": trip_status_counts,
            "top_destinations": top_destinations,
            "active_users": active_users,
            "recent_trips": recent_trips,
            "recent_messages": recent_messages,
        },
    )


@admin_required
def admin_activity(request: HttpRequest) -> HttpResponse:
    q_raw = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()
    destination_slug = (request.GET.get("destination") or "").strip()

    trip_plans = TripPlan.objects.select_related("user", "destination", "transport_option", "accommodation")
    users = User.objects.annotate(
        saved_trip_count=Count("trip_plans", distinct=True),
        budget_count=Count("budget_estimates", distinct=True),
        route_count=Count("route_searches", distinct=True),
        weather_count=Count("weather_lookups", distinct=True),
    )
    contact_messages = ContactMessage.objects.select_related("user").all()

    if q_raw:
        trip_plans = trip_plans.filter(
            Q(title__icontains=q_raw)
            | Q(user__username__icontains=q_raw)
            | Q(user__email__icontains=q_raw)
            | Q(destination__name__icontains=q_raw)
        )
        users = users.filter(
            Q(username__icontains=q_raw)
            | Q(email__icontains=q_raw)
            | Q(first_name__icontains=q_raw)
            | Q(last_name__icontains=q_raw)
        )
        contact_messages = contact_messages.filter(
            Q(name__icontains=q_raw)
            | Q(email__icontains=q_raw)
            | Q(subject__icontains=q_raw)
            | Q(message__icontains=q_raw)
        )

    if status:
        trip_plans = trip_plans.filter(status=status)

    if destination_slug:
        trip_plans = trip_plans.filter(destination__slug=destination_slug)

    return render(
        request,
        "web/admin/activity.html",
        {
            "trip_plans": trip_plans.order_by("-updated_at", "-created_at")[:30],
            "users": users.order_by("-is_staff", "-is_active", "-last_login", "-date_joined")[:30],
            "contact_messages": contact_messages[:20],
            "trip_status_options": TripPlanStatus.choices,
            "destination_options": Destination.objects.only("slug", "name"),
            "q": q_raw,
            "selected_status": status,
            "selected_destination_slug": destination_slug,
        },
    )


@admin_required
def admin_destinations(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    destination = get_object_or_404(Destination, pk=pk) if pk is not None else None
    form = DestinationAdminForm(request.POST or None, instance=destination)

    if request.method == "POST":
        if form.is_valid():
            saved_destination = form.save()
            messages.success(request, f"Destination '{saved_destination.name}' saved in the admin portal.")
            return redirect("admin_destinations")
        messages.error(request, "Please review the destination details and try again.")

    return render(
        request,
        "web/admin/destinations.html",
        {
            "form": form,
            "editing_object": destination,
            "destinations": Destination.objects.all(),
        },
    )


@admin_required
def admin_budget_data(
    request: HttpRequest,
    source_pk: int | None = None,
    profile_pk: int | None = None,
) -> HttpResponse:
    source = get_object_or_404(BudgetSource, pk=source_pk) if source_pk is not None else None
    profile = (
        get_object_or_404(DestinationBudgetProfile.objects.select_related("destination"), pk=profile_pk)
        if profile_pk is not None
        else None
    )

    source_form = BudgetSourceAdminForm(prefix="source", instance=source)
    profile_form = DestinationBudgetProfileAdminForm(prefix="profile", instance=profile)

    if request.method == "POST":
        intent = request.POST.get("intent")
        if intent == "save_source":
            source_form = BudgetSourceAdminForm(request.POST, prefix="source", instance=source)
            if source_form.is_valid():
                saved_source = source_form.save()
                messages.success(request, f"Source '{saved_source.title}' saved in the admin portal.")
                return redirect("admin_budget_data")
            messages.error(request, "Please review the source details and try again.")
        elif intent == "save_profile":
            profile_form = DestinationBudgetProfileAdminForm(request.POST, prefix="profile", instance=profile)
            if profile_form.is_valid():
                saved_profile = profile_form.save(commit=False)
                _apply_approval_metadata(saved_profile, request.user)
                saved_profile.save()
                profile_form.save_m2m()
                messages.success(
                    request,
                    f"Budget profile for '{saved_profile.destination.name}' saved in the admin portal.",
                )
                return redirect("admin_budget_data")
            messages.error(request, "Please review the budget profile details and try again.")

    return render(
        request,
        "web/admin/budget_data.html",
        {
            "source_form": source_form,
            "profile_form": profile_form,
            "editing_source": source,
            "editing_profile": profile,
            "sources": BudgetSource.objects.all(),
            "profiles": DestinationBudgetProfile.objects.select_related("destination", "approved_by").prefetch_related(
                "sources"
            ),
        },
    )


@admin_required
def admin_accommodations(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    accommodation = (
        get_object_or_404(Accommodation.objects.select_related("destination"), pk=pk)
        if pk is not None
        else None
    )
    form = AccommodationAdminForm(request.POST or None, instance=accommodation)

    if request.method == "POST":
        if form.is_valid():
            saved_accommodation = form.save(commit=False)
            _apply_approval_metadata(saved_accommodation, request.user)
            saved_accommodation.save()
            form.save_m2m()
            messages.success(request, f"Stay '{saved_accommodation.name}' saved in the admin portal.")
            return redirect("admin_accommodations")
        messages.error(request, "Please review the stay details and try again.")

    return render(
        request,
        "web/admin/accommodations.html",
        {
            "form": form,
            "editing_object": accommodation,
            "accommodations": Accommodation.objects.select_related("destination", "price_source"),
        },
    )


@admin_required
def admin_transport_options(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    transport_option = (
        get_object_or_404(TransportOption.objects.select_related("destination"), pk=pk)
        if pk is not None
        else None
    )
    form = TransportOptionAdminForm(request.POST or None, instance=transport_option)

    if request.method == "POST":
        if form.is_valid():
            saved_transport = form.save(commit=False)
            _apply_approval_metadata(saved_transport, request.user)
            saved_transport.save()
            form.save_m2m()
            messages.success(request, f"Transport option '{saved_transport.name}' saved in the admin portal.")
            return redirect("admin_transport_options")
        messages.error(request, "Please review the transport details and try again.")

    return render(
        request,
        "web/admin/transport.html",
        {
            "form": form,
            "editing_object": transport_option,
            "transport_options": TransportOption.objects.select_related("destination", "price_source"),
        },
    )


@login_required
def dashboard(request: HttpRequest) -> HttpResponse:
    admin_redirect = _redirect_admin_user(request)
    if admin_redirect is not None:
        return admin_redirect

    profile = getattr(request.user, "profile", None)
    travel_style = getattr(profile, "travel_style", "")
    upcoming_trip = (
        request.user.trip_plans.exclude(status="completed")
        .select_related("destination", "accommodation", "transport_option")
        .order_by("planned_start_date", "-updated_at")
        .first()
    )
    recent_trip_plans = request.user.trip_plans.select_related("destination")[:3]
    return render(
        request,
        "web/dashboard.html",
        {
            "display_name": request.user.get_full_name() or request.user.get_username(),
            "travel_style": travel_style,
            "trip_plan_count": request.user.trip_plans.count(),
            "budget_estimate_count": request.user.budget_estimates.count(),
            "route_search_count": request.user.route_searches.count(),
            "weather_lookup_count": request.user.weather_lookups.count(),
            "recent_activity": _build_recent_activity(request),
            "upcoming_trip": upcoming_trip,
            "recent_trip_plans": recent_trip_plans,
        },
    )


def destinations(request: HttpRequest) -> HttpResponse:
    q_raw = (request.GET.get("q") or "").strip()
    province = (request.GET.get("province") or "").strip()
    district = (request.GET.get("district") or "").strip()

    provinces, all_districts, districts_by_province = _build_destination_filters()
    available_districts = districts_by_province.get(province, all_districts) if province else all_districts

    if district and district not in available_districts:
        district = ""

    results = public_destination_queryset()
    if q_raw:
        results = results.filter(
            Q(name__icontains=q_raw)
            | Q(summary__icontains=q_raw)
            | Q(category__icontains=q_raw)
            | Q(province__icontains=q_raw)
            | Q(district__icontains=q_raw)
            | Q(top_highlights_text__icontains=q_raw)
            | Q(accommodations__name__icontains=q_raw)
            | Q(transport_options__name__icontains=q_raw)
        ).distinct()

    if province and province.lower() != "all":
        results = results.filter(province__iexact=province)

    if district and district.lower() != "all":
        results = results.filter(district__iexact=district)

    return render(
        request,
        "web/destinations.html",
        {
            "destinations": results,
            "provinces": provinces,
            "districts": available_districts,
            "districts_by_province": districts_by_province,
            "q": q_raw,
            "province": province,
            "district": district,
        },
    )


def destination_detail(request: HttpRequest, slug: str) -> HttpResponse:
    destination = get_object_or_404(
        public_destination_queryset(
            Destination.objects.prefetch_related("accommodations", "transport_options")
        ),
        slug=slug,
    )
    accommodations = destination.accommodations.filter(
        verification_status=VerificationStatus.APPROVED
    ).select_related("price_source")[:4]
    transport_options = destination.transport_options.filter(
        is_active=True,
        verification_status=VerificationStatus.APPROVED,
    ).select_related("price_source")[:3]

    nearby_destinations = public_destination_queryset().filter(
        Q(district=destination.district) | Q(province=destination.province)
    ).exclude(pk=destination.pk)[:3]

    return render(
        request,
        "web/destination_detail.html",
        {
            "destination": destination,
            "nearby_destinations": nearby_destinations,
            "accommodations": accommodations,
            "transport_options": transport_options,
        },
    )


def accommodations(request: HttpRequest) -> HttpResponse:
    public_destinations = public_destination_queryset()
    destination_options = public_destinations.only("slug", "name")
    selected_slug = (request.GET.get("destination") or "").strip()
    selected_district = (request.GET.get("district") or "").strip()
    accommodation_type = (request.GET.get("type") or "").strip()

    try:
        max_price = int(request.GET.get("max_price") or 0)
    except ValueError:
        max_price = 0

    listings = Accommodation.objects.select_related("destination").filter(
        verification_status=VerificationStatus.APPROVED,
        destination__in=public_destinations,
    )
    if selected_slug:
        listings = listings.filter(destination__slug=selected_slug)
    if selected_district:
        listings = listings.filter(destination__district__iexact=selected_district)
    if accommodation_type:
        listings = listings.filter(accommodation_type__iexact=accommodation_type)
    if max_price > 0:
        listings = listings.filter(nightly_cost_npr__lte=max_price)

    return render(
        request,
        "web/accommodations.html",
        {
            "accommodations": listings,
            "destinations": destination_options,
            "selected_destination_slug": selected_slug,
            "selected_district": selected_district,
            "selected_type": accommodation_type,
            "max_price": max_price or "",
            "districts": sorted(
                {
                    option
                    for option in Accommodation.objects.filter(
                        verification_status=VerificationStatus.APPROVED,
                        destination__in=public_destinations,
                    ).values_list("destination__district", flat=True)
                    if option
                }
            ),
            "accommodation_types": sorted(
                {
                    option
                    for option in Accommodation.objects.filter(
                        verification_status=VerificationStatus.APPROVED,
                        destination__in=public_destinations,
                    ).values_list("accommodation_type", flat=True)
                }
            ),
        },
    )


@user_portal_required
def budget(request: HttpRequest) -> HttpResponse:
    destination_queryset = public_destination_queryset(
        Destination.objects.prefetch_related(
            "accommodations__price_source",
            "transport_options__price_source",
            "budget_profile__sources",
        )
    )
    destination_options = list(destination_queryset)
    default_destination = _default_destination(destination_options)
    selected_slug = (request.POST.get("destination") or request.GET.get("destination") or "").strip()
    selected_destination = next((item for item in destination_options if item.slug == selected_slug), None) or default_destination

    form = BudgetPlannerForm(
        request.POST if request.method == "POST" else request.GET or None,
        destinations=destination_queryset,
        selected_destination=selected_destination,
        initial={
            "style": _preferred_travel_style(request),
            "days": 7,
            "travelers_count": 1,
            "travel_month": timezone.localdate().month,
        },
    )

    state = _budget_planner_state(form, selected_destination, _preferred_travel_style(request))

    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Log in to save budget estimates and trip plans.")
            return redirect(f"{reverse('login')}?next={reverse('budget')}")

        if not form.is_valid():
            messages.error(request, "We could not save this trip yet. Please review the planner details.")
        else:
            intent = request.POST.get("intent")
            selected_transport = state["selected_transport"]
            selected_accommodation = state["selected_accommodation"]
            estimate = state["estimate"]
            destination = state["destination"]

            if intent == "save_trip":
                weather_summary = get_weather_snapshot(destination.name)["condition"] if destination else ""
                TripPlan.objects.create(
                    user=request.user,
                    title=form.cleaned_data.get("title") or "",
                    origin="Kathmandu",
                    destination=destination,
                    accommodation=selected_accommodation,
                    transport_option=selected_transport,
                    duration_days=state["days"],
                    travelers_count=state["travelers_count"],
                    travel_style=state["style"],
                    planned_start_date=form.cleaned_data.get("planned_start_date"),
                    estimated_total_npr=estimate["estimated_total"],
                    weather_summary=weather_summary,
                    notes=form.cleaned_data.get("notes") or "",
                )
                messages.success(request, "Trip plan saved to your dashboard and history.")
                return redirect("history")

            BudgetEstimate.objects.create(
                user=request.user,
                destination=destination,
                accommodation=selected_accommodation,
                duration_days=state["days"],
                travel_style=state["style"],
                transport_name=selected_transport.name if selected_transport else "",
                transport_cost_npr=estimate["transport_total"],
                accommodation_cost_npr=estimate["accommodation_total"],
                food_misc_cost_npr=(
                    estimate["food_misc_total"]
                    + estimate["local_mobility_total"]
                    + estimate["guide_porter_total"]
                ),
                permit_cost_npr=estimate["permit_total"],
                estimated_total_npr=estimate["estimated_total"],
            )
            messages.success(request, "Budget estimate saved to your trip history.")
            return redirect("history")

    return render(
        request,
        "web/budget.html",
        {
            "form": form,
            **state,
        },
    )


@user_portal_required
def route(request: HttpRequest) -> HttpResponse:
    form = RoutePlannerForm(request.POST if request.method == "POST" else request.GET or None)

    if form.is_valid():
        origin = form.cleaned_data["origin"]
        destination_name = form.cleaned_data["destination"]
    else:
        origin = (request.POST.get("origin") or request.GET.get("origin") or "Kathmandu").strip() or "Kathmandu"
        destination_name = (request.POST.get("destination") or request.GET.get("destination") or "Pokhara").strip() or "Pokhara"

    route_plan = get_route_plan(origin, destination_name)
    destination_record = _supported_destination_for(destination_name)
    transport_options = _active_transport_options(destination_record)[:4]
    route_suggestions = list(
        dict.fromkeys(
            [
                "Kathmandu",
                "Pokhara",
                "Lukla (Everest Region)",
                "Sauraha",
                "Lumbini",
                *public_destination_queryset().values_list("name", flat=True),
                *public_destination_queryset().values_list("district", flat=True),
            ]
        )
    )

    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Log in to save route searches to your history.")
            return redirect(f"{reverse('login')}?next={reverse('route')}")

        if not form.is_valid():
            messages.error(request, "We could not save this route. Please check the route details.")
        else:
            raw_origin_latitude = request.POST.get("origin_lat")
            raw_origin_longitude = request.POST.get("origin_lng")
            origin_label = (request.POST.get("origin_label") or origin).strip() or origin
            route_plan_to_save = route_plan

            if raw_origin_latitude not in (None, "") and raw_origin_longitude not in (None, ""):
                try:
                    route_plan_to_save = get_route_plan_from_coordinates(
                        float(raw_origin_latitude),
                        float(raw_origin_longitude),
                        destination_name,
                        origin_name=origin_label,
                    )
                    origin = origin_label
                except (TypeError, ValueError):
                    messages.warning(
                        request,
                        "The live GPS position could not be saved, so we stored the typed route instead.",
                    )

            RouteSearch.objects.create(
                user=request.user,
                origin=origin,
                destination=destination_name,
                distance_km=route_plan_to_save["distance_km"],
                duration_minutes=route_plan_to_save["duration_minutes"],
                route_source=route_plan_to_save["source"],
            )
            messages.success(request, "Route saved to your trip history.")
            return redirect("history")

    return render(
        request,
        "web/route.html",
        {
            "form": form,
            "origin": origin,
            "destination": destination_name,
            "transport_options": transport_options,
            "route_plan": route_plan,
            "destination_record": destination_record,
            "route_suggestions": route_suggestions,
        },
    )


@user_portal_required
def route_live_data(request: HttpRequest) -> JsonResponse:
    destination_name = (request.GET.get("destination") or "").strip()
    if not destination_name:
        return JsonResponse({"error": "Destination is required."}, status=400)

    raw_latitude = request.GET.get("origin_lat")
    raw_longitude = request.GET.get("origin_lng")
    origin_label = (request.GET.get("origin_label") or "Current location").strip() or "Current location"

    if raw_latitude not in (None, "") and raw_longitude not in (None, ""):
        try:
            route_plan = get_route_plan_from_coordinates(
                float(raw_latitude),
                float(raw_longitude),
                destination_name,
                origin_name=origin_label,
            )
        except (TypeError, ValueError):
            return JsonResponse({"error": "Latitude and longitude must be valid numbers."}, status=400)
    else:
        origin_name = (request.GET.get("origin") or "").strip()
        if not origin_name:
            return JsonResponse({"error": "Origin or live coordinates are required."}, status=400)
        route_plan = get_route_plan(origin_name, destination_name)

    return JsonResponse({"route_plan": route_plan})


@user_portal_required
def weather(request: HttpRequest) -> HttpResponse:
    form = WeatherLookupForm(request.POST if request.method == "POST" else request.GET or None)
    city = form.cleaned_data["city"] if form.is_valid() else (request.POST.get("city") or request.GET.get("city") or "Kathmandu").strip() or "Kathmandu"
    weather_data = get_weather_snapshot(city)

    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Log in to save weather lookups to your history.")
            return redirect(f"{reverse('login')}?next={reverse('weather')}")

        if not form.is_valid():
            messages.error(request, "We could not save this weather lookup. Please review the location.")
        else:
            WeatherLookup.objects.create(
                user=request.user,
                city=weather_data["location_name"],
                temperature_c=weather_data["temperature"],
                condition=weather_data["condition"],
                alert_level=weather_data["alert_level"],
            )
            messages.success(request, "Weather lookup saved to your trip history.")
            return redirect("history")

    now = timezone.localtime()
    suggested_locations = [
        "Kathmandu",
        "Pokhara",
        "Lukla (Everest Region)",
        *list(public_destination_queryset().values_list("name", flat=True)[:6]),
    ]
    deduped_locations = list(dict.fromkeys(suggested_locations))
    return render(
        request,
        "web/weather.html",
        {
            "form": form,
            "city": weather_data["location_name"],
            "now": now,
            "temperature": weather_data["temperature"],
            "condition": weather_data["condition"],
            "wind_speed": weather_data["wind_speed"],
            "humidity": weather_data["humidity"],
            "safety_alert": weather_data["safety_alert"],
            "forecast": weather_data["forecast"],
            "weather_icon": weather_data["icon"],
            "weather_icon_color": weather_data["icon_color"],
            "source": weather_data["source"],
            "alert_level": weather_data["alert_level"],
            "suggested_locations": deduped_locations,
        },
    )


@login_required
def history(request: HttpRequest) -> HttpResponse:
    admin_redirect = _redirect_admin_user(request)
    if admin_redirect is not None:
        return admin_redirect

    return render(
        request,
        "web/history.html",
        {
            "trip_plans": request.user.trip_plans.select_related("destination", "accommodation", "transport_option")[:12],
            "budget_estimates": request.user.budget_estimates.select_related("destination", "accommodation")[:12],
            "route_searches": request.user.route_searches.all()[:12],
            "weather_lookups": request.user.weather_lookups.all()[:12],
        },
    )


@user_portal_required
def contact(request: HttpRequest) -> HttpResponse:
    initial = {}
    if request.user.is_authenticated:
        initial = {
            "name": request.user.get_full_name() or request.user.get_username(),
            "email": request.user.email,
        }

    if request.method == "POST":
        form = ContactForm(request.POST)
        if form.is_valid():
            contact_message: ContactMessage = form.save(commit=False)
            if request.user.is_authenticated:
                contact_message.user = request.user
            contact_message.save()
            messages.success(request, "Your message has been saved. We can now track it inside the project.")
            return redirect("contact")
    else:
        form = ContactForm(initial=initial)

    return render(
        request,
        "web/contact.html",
        {
            "form": form,
            "recent_messages": request.user.contact_messages.all()[:3] if request.user.is_authenticated else [],
        },
    )
