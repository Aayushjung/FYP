from __future__ import annotations

from datetime import date
from math import ceil
import re

from django.utils import timezone

from ..budget_options import (
    BudgetAccommodationOption,
    BudgetTransportSelection,
    budget_accommodation_options,
    budget_transport_options,
    recommended_accommodation_option,
    recommended_transport_option,
)
from ..forms import (
    BudgetPlannerForm,
)
from ..models import (
    BudgetSource,
    Destination,
    DestinationBudgetProfile,
    DataSourceType,
    TravelStyle,
    VerificationStatus,
)


from .query_helpers import (
    _approved_budget_profile,
)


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
    captured_on_display = (
        captured_on.strftime("%b %d, %Y") if captured_on else "Not yet reviewed"
    )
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


def _primary_profile_source(
    profile: DestinationBudgetProfile | None,
) -> BudgetSource | None:
    if profile is None:
        return None
    sources = list(profile.sources.all())
    if not sources:
        return None
    sources.sort(
        key=lambda item: (_source_type_priority(item.source_type), item.captured_on),
        reverse=True,
    )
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
                budget_profile.season_multiplier_for_month(3)
                if budget_profile
                else 1.14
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
                budget_profile.season_multiplier_for_month(2)
                if budget_profile
                else 1.05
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
                budget_profile.season_multiplier_for_month(6)
                if budget_profile
                else 0.90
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
                budget_profile.season_multiplier_for_month(1)
                if budget_profile
                else 0.93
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
        return budget_profile.guide_daily_for(style), budget_profile.porter_daily_for(
            style
        )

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
            notes.append(
                "Fixed entry and permit charges are included from the approved destination profile."
            )
        if budget_profile.permit_base_cost_npr:
            notes.append(
                "Restricted-area or duration-based permit pricing has been applied from approved data."
            )
        if not notes:
            notes.append(
                "No approved permit fee is required for this destination profile."
            )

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

    per_traveler_cost = (
        base_permit_cost + high_altitude_surcharge + restricted_area_cost
    )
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
    accommodation: BudgetAccommodationOption | None,
    transport_option: BudgetTransportSelection | None,
    travel_month: int | None,
    include_guide_porter: bool,
) -> dict[str, object]:
    budget_profile = _approved_budget_profile(destination)

    if accommodation is None and destination is not None:
        accommodation = recommended_accommodation_option(
            budget_accommodation_options(destination), style
        )

    if transport_option is None and destination is not None:
        transport_option = recommended_transport_option(
            budget_transport_options(destination), style
        )

    selected_month = (
        travel_month
        if travel_month and 1 <= travel_month <= 12
        else timezone.localdate().month
    )
    season_profile = _season_profile_for_month(selected_month, budget_profile)
    province_multiplier = _province_cost_multiplier(destination)
    category_multiplier = _category_cost_multiplier(destination)
    elevation_multiplier = _elevation_cost_multiplier(destination)
    season_multiplier = float(season_profile["multiplier"])

    if budget_profile is not None:
        destination_multiplier = round(season_multiplier, 3)
        reference_daily_cost = _daily_reference_cost_for(
            destination, style, budget_profile
        )
        food_misc_per_day = round(reference_daily_cost * season_multiplier)
        local_mobility_per_day = round(
            _local_mobility_per_day(style, destination, budget_profile)
            * season_multiplier
        )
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
        local_mobility_per_day = round(
            local_mobility_per_day * province_multiplier * season_multiplier
        )

    travelers_count = max(1, travelers_count)
    room_count = max(1, ceil(travelers_count / 2))
    nights = max(duration_days - 1, 1)
    accommodation_total = (
        accommodation.nightly_cost_npr * nights * room_count if accommodation else 0
    )
    accommodation_multiplier = 1 + ((season_multiplier - 1.0) * 0.65)
    accommodation_total = round(accommodation_total * accommodation_multiplier)

    food_misc_total = food_misc_per_day * duration_days * travelers_count
    local_mobility_total = local_mobility_per_day * duration_days * travelers_count

    permit_details = _permit_cost_for(destination, duration_days, budget_profile)
    permit_total = int(permit_details["per_traveler_cost"]) * travelers_count

    raw_transport_total = (
        transport_option.round_trip_cost_npr if transport_option else 0
    ) * travelers_count
    if budget_profile is not None:
        transport_total = raw_transport_total
    else:
        transport_multiplier = (
            1
            + ((elevation_multiplier - 1.0) * 0.5)
            + ((category_multiplier - 1.0) * 0.35)
        )
        transport_total = round(raw_transport_total * max(1.0, transport_multiplier))

    category = (destination.category if destination else "").strip().lower()
    guide_porter_total = 0
    if include_guide_porter and category in {"trekking", "adventure"}:
        guide_daily, porter_daily = _guide_and_porter_rates(style, budget_profile)
        guide_units = max(1, ceil(travelers_count / 5))
        porter_units = max(1, ceil(travelers_count / 2))
        guide_porter_total = duration_days * (
            (guide_daily * guide_units) + (porter_daily * porter_units)
        )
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
    daily_per_person_npr = round(
        estimated_total / max(1, travelers_count * duration_days)
    )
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
        for (
            profile_source_link
        ) in budget_profile.destinationbudgetprofilesource_set.select_related(
            "source"
        ).all():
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
        _register_source_card(
            source_catalog, accommodation_source_details, "Accommodation"
        )
    if transport_total and transport_option is not None:
        _register_source_card(
            source_catalog, transport_source_details, "Arrival transport"
        )
    if guide_porter_total:
        _register_source_card(source_catalog, profile_source_details, "Guide / porter")

    has_fallback_data = budget_profile is None
    if accommodation and (
        accommodation.verification_status != VerificationStatus.APPROVED
        or accommodation.price_source is None
    ):
        has_fallback_data = True
    if transport_option and (
        transport_option.verification_status != VerificationStatus.APPROVED
        or transport_option.price_source is None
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
            "source_label": accommodation_source_details["source_type_label"]
            if accommodation
            else "Not selected",
            "source_class": accommodation_source_details["source_badge_class"]
            if accommodation
            else "trust-badge",
            "note": accommodation_source_details["title"]
            if accommodation
            else "No stay selected",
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
            "source_label": transport_source_details["source_type_label"]
            if transport_option
            else "Not selected",
            "source_class": transport_source_details["source_badge_class"]
            if transport_option
            else "trust-badge",
            "note": transport_source_details["title"]
            if transport_option
            else "No transport selected",
        },
        {
            "label": "Guide and porter support",
            "amount": guide_porter_total,
            "source_label": profile_source_details["source_type_label"]
            if guide_porter_total
            else "Optional",
            "source_class": profile_source_details["source_badge_class"]
            if guide_porter_total
            else "trust-badge",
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
                "value": destination.province
                if destination
                else "General Nepal baseline",
                "multiplier": f"{province_multiplier:.2f}x",
            },
            {
                "label": "Destination category",
                "value": destination.category if destination else "General",
                "multiplier": f"{category_multiplier:.2f}x",
            },
            {
                "label": "Altitude effect",
                "value": f"{destination.elevation_m} m"
                if destination and destination.elevation_m
                else "Low altitude",
                "multiplier": f"{elevation_multiplier:.2f}x",
            },
        ]

    evidence_warnings = []
    if budget_profile is None:
        evidence_warnings.append(
            "No approved destination budget profile exists yet, so fallback modeling is still active."
        )
    if accommodation and accommodation.price_source is None:
        evidence_warnings.append(
            "The selected accommodation has not been linked to a verifiable price source yet."
        )
    if transport_option and transport_option.price_source is None:
        evidence_warnings.append(
            "The selected transport option has not been linked to a verifiable price source yet."
        )
    if permit_total and permit_details["source"] is None:
        evidence_warnings.append(
            "Permit pricing is still using a fallback rule for this destination."
        )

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
        "last_verified_display": last_verified_at.strftime("%b %d, %Y")
        if last_verified_at
        else "Pending first review",
        "approved_display": latest_approval.strftime("%b %d, %Y")
        if latest_approval
        else "Pending approval",
        "approved_by_display": ", ".join(dict.fromkeys(approvers))
        if approvers
        else "Admin review pending",
        "profile_summary": budget_profile.summary
        if budget_profile and budget_profile.summary
        else "No approved summary yet.",
        "public_notes": budget_profile.public_notes if budget_profile else "",
        "evidence_warnings": evidence_warnings,
        "uses_approved_profile": budget_profile is not None,
    }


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
        travel_month = (
            form.cleaned_data.get("travel_month") or timezone.localdate().month
        )
        include_guide_porter = bool(form.cleaned_data.get("include_guide_porter"))
    else:
        destination = fallback_destination
        days = 7
        style = default_style
        travelers_count = 1
        travel_month = timezone.localdate().month
        destination_category = (
            (destination.category if destination else "").strip().lower()
        )
        include_guide_porter = destination_category in {"trekking", "adventure"}

    accommodation_options = budget_accommodation_options(destination)
    transport_options = budget_transport_options(destination)

    if form.is_valid():
        accommodation = form.cleaned_data[
            "accommodation"
        ] or recommended_accommodation_option(accommodation_options, style)
        transport = form.cleaned_data["transport"] or recommended_transport_option(
            transport_options, style
        )
    else:
        accommodation = recommended_accommodation_option(accommodation_options, style)
        transport = recommended_transport_option(transport_options, style)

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
