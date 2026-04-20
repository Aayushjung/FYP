from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import TypeAlias

from django.contrib.auth.models import User

from .models import (
    Accommodation,
    BudgetSource,
    Destination,
    DestinationBudgetProfile,
    TransportMode,
    TransportOption,
    TravelStyle,
    VerificationStatus,
)


def _approved_budget_profile(
    destination: Destination | None,
) -> DestinationBudgetProfile | None:
    if destination is None:
        return None
    try:
        profile = destination.budget_profile
    except DestinationBudgetProfile.DoesNotExist:
        profile = None
    if profile and profile.verification_status == VerificationStatus.APPROVED:
        return profile
    return None


def _round_to_hundred(value: int | float) -> int:
    return max(0, int(round(float(value) / 100.0) * 100))


def _planner_fallback_note(destination: Destination, field_value: str) -> str:
    details = (field_value or "").strip()
    if not details:
        details = f"Representative planning baseline for {destination.name}."
    if details.endswith("."):
        details = details[:-1]
    return (
        f"{details}. This is a planner-generated fallback option for {destination.name} "
        "until a reviewed record is added."
    )


@dataclass(frozen=True)
class GeneratedAccommodationOption:
    key: str
    destination_id: int
    name: str
    accommodation_type: str
    area: str
    nightly_cost_npr: int
    summary: str
    amenities_text: str = ""
    booking_notes: str = ""
    price_source: BudgetSource | None = None
    verification_status: str = VerificationStatus.PENDING
    approved_by: User | None = None
    approved_at: datetime | None = None
    last_verified_at: date | None = None

    @property
    def id(self) -> str:
        return f"generated-accommodation:{self.destination_id}:{self.key}"

    @property
    def amenities(self) -> list[str]:
        return [item.strip() for item in self.amenities_text.split("|") if item.strip()]


@dataclass(frozen=True)
class GeneratedTransportOption:
    key: str
    destination_id: int
    name: str
    mode: str
    origin_label: str
    details: str
    estimated_duration: str
    one_way_cost_npr: int
    best_for: str
    booking_notes: str = ""
    display_order: int = 0
    is_active: bool = True
    price_source: BudgetSource | None = None
    verification_status: str = VerificationStatus.PENDING
    approved_by: User | None = None
    approved_at: datetime | None = None
    last_verified_at: date | None = None

    @property
    def id(self) -> str:
        return f"generated-transport:{self.destination_id}:{self.key}"

    @property
    def round_trip_cost_npr(self) -> int:
        return self.one_way_cost_npr * 2


BudgetAccommodationOption: TypeAlias = Accommodation | GeneratedAccommodationOption
BudgetTransportSelection: TypeAlias = TransportOption | GeneratedTransportOption


def budget_option_value(
    option: BudgetAccommodationOption | BudgetTransportSelection | None,
) -> str:
    if option is None:
        return ""
    return str(option.id)


def is_persisted_accommodation(
    option: BudgetAccommodationOption | None,
) -> Accommodation | None:
    return option if isinstance(option, Accommodation) else None


def is_persisted_transport(
    option: BudgetTransportSelection | None,
) -> TransportOption | None:
    return option if isinstance(option, TransportOption) else None


def accommodation_option_label(option: BudgetAccommodationOption) -> str:
    fallback_suffix = " | Planner fallback" if isinstance(option, GeneratedAccommodationOption) else ""
    return (
        f"{option.name} | {option.accommodation_type} | "
        f"NPR {option.nightly_cost_npr}/night{fallback_suffix}"
    )


def transport_option_label(option: BudgetTransportSelection) -> str:
    fallback_suffix = " | Planner fallback" if isinstance(option, GeneratedTransportOption) else ""
    return (
        f"{option.name} | {option.estimated_duration} | "
        f"NPR {option.one_way_cost_npr} one way{fallback_suffix}"
    )


def recommended_accommodation_option(
    options: list[BudgetAccommodationOption],
    style: str,
) -> BudgetAccommodationOption | None:
    if not options:
        return None
    if style == TravelStyle.BUDGET:
        return options[0]
    if style == TravelStyle.LUXURY:
        return options[-1]
    return options[len(options) // 2]


def recommended_transport_option(
    options: list[BudgetTransportSelection],
    style: str,
) -> BudgetTransportSelection | None:
    if not options:
        return None
    matched = next((option for option in options if option.best_for == style), None)
    if matched is not None:
        return matched
    if style == TravelStyle.BUDGET:
        return options[0]
    if style == TravelStyle.LUXURY:
        return options[-1]
    return options[len(options) // 2]


def budget_accommodation_options(
    destination: Destination | None,
) -> list[BudgetAccommodationOption]:
    if destination is None:
        return []

    approved_options = list(
        destination.accommodations.filter(
            verification_status=VerificationStatus.APPROVED
        ).select_related("price_source")
    )
    if approved_options:
        return approved_options

    profile = _approved_budget_profile(destination)
    budget_daily = profile.budget_daily_cost_npr if profile else 2500
    standard_daily = profile.standard_daily_cost_npr if profile else 4500
    luxury_daily = profile.luxury_daily_cost_npr if profile else 8500
    category = (destination.category or "").strip().lower()
    area = destination.district or destination.name
    summary = _planner_fallback_note(destination, destination.stay_info)

    if category in {"trekking", "adventure"}:
        templates = [
            ("budget", "Trail Tea House", "Tea House", budget_daily * 0.42, "Shared lounge|Hot meal|Basic room"),
            ("standard", "Mountain Lodge", "Mountain Lodge", standard_daily * 0.50, "Private room|Hot shower|Dining hall"),
            ("luxury", "Comfort Trek Base", "Comfort Lodge", luxury_daily * 0.58, "Heated room|Attached bath|Gear support"),
        ]
    elif category in {"heritage", "spiritual"}:
        templates = [
            ("budget", "Local Guesthouse", "Guesthouse", budget_daily * 0.40, "WiFi|Breakfast|Walkable location"),
            ("standard", "City Hotel", "Hotel", standard_daily * 0.50, "Private room|Breakfast|Front desk"),
            ("luxury", "Boutique Heritage Stay", "Boutique Hotel", luxury_daily * 0.62, "Premium room|Restaurant|Quiet courtyard"),
        ]
    else:
        templates = [
            ("budget", "Budget Guesthouse", "Guesthouse", budget_daily * 0.40, "WiFi|Hot shower|Local support"),
            ("standard", "Standard Hotel", "Hotel", standard_daily * 0.52, "Private room|Breakfast|Central access"),
            ("luxury", "Scenic Comfort Stay", "Resort", luxury_daily * 0.64, "Premium room|Restaurant|Viewpoint access"),
        ]

    generated_options: list[BudgetAccommodationOption] = []
    for key, name, accommodation_type, nightly_cost, amenities_text in templates:
        generated_options.append(
            GeneratedAccommodationOption(
                key=key,
                destination_id=destination.id,
                name=name,
                accommodation_type=accommodation_type,
                area=area,
                nightly_cost_npr=max(900, _round_to_hundred(nightly_cost)),
                summary=summary,
                amenities_text=amenities_text,
                booking_notes="Generated from destination stay guidance and budget profile.",
                last_verified_at=profile.last_verified_at if profile else None,
            )
        )
    return generated_options


def budget_transport_options(
    destination: Destination | None,
) -> list[BudgetTransportSelection]:
    if destination is None:
        return []

    approved_options = list(
        destination.transport_options.filter(
            is_active=True,
            verification_status=VerificationStatus.APPROVED,
        ).select_related("price_source")
    )
    if approved_options:
        return approved_options

    profile = _approved_budget_profile(destination)
    category = (destination.category or "").strip().lower()
    access_text = (destination.access_info or "").strip()
    access_lower = access_text.lower()
    remote = (
        destination.province in {"Karnali", "Sudurpashchim"}
        or (destination.elevation_m or 0) >= 2500
        or category in {"trekking", "adventure"}
    )
    has_air_access = any(
        keyword in access_lower
        for keyword in ("flight", "airport", "air access", "fly ", "airstrip")
    )

    province_road_cost = {
        "Bagmati": 1000,
        "Gandaki": 1600,
        "Koshi": 2200,
        "Madhesh": 1800,
        "Lumbini": 1900,
        "Karnali": 3200,
        "Sudurpashchim": 3600,
    }.get(destination.province, 2200)
    road_cost = province_road_cost
    if remote:
        road_cost = round(road_cost * 1.8)
    if (destination.elevation_m or 0) >= 4000:
        road_cost = round(road_cost * 1.3)

    road_duration = "1-4 hrs"
    if remote:
        road_duration = "1-2 travel days"
    elif destination.province not in {"Bagmati"}:
        road_duration = "6-10 hrs"

    generated_options: list[BudgetTransportSelection] = [
        GeneratedTransportOption(
            key="budget-road",
            destination_id=destination.id,
            name="Road arrival from Kathmandu",
            mode=TransportMode.MIXED if remote else TransportMode.BUS,
            origin_label="Kathmandu",
            details=_planner_fallback_note(destination, access_text),
            estimated_duration=road_duration,
            one_way_cost_npr=max(800, _round_to_hundred(road_cost)),
            best_for=TravelStyle.BUDGET,
            booking_notes="Generated from destination access guidance until a reviewed transport record is added.",
            display_order=1,
            last_verified_at=profile.last_verified_at if profile else None,
        )
    ]

    if has_air_access:
        flight_cost = 6500
        if "lukla" in access_lower or destination.district == "Solukhumbu":
            flight_cost = 18000
        elif "jomsom" in access_lower or destination.district == "Mustang":
            flight_cost = 11000
        elif any(keyword in access_lower for keyword in ("talcha", "jufal", "nepalgunj")):
            flight_cost = 9000
        elif any(
            keyword in access_lower
            for keyword in ("pokhara", "bharatpur", "bhairahawa", "janakpur", "biratnagar")
        ):
            flight_cost = 5000

        generated_options.extend(
            [
                GeneratedTransportOption(
                    key="standard-air",
                    destination_id=destination.id,
                    name="Flight + local transfer",
                    mode=TransportMode.FLIGHT,
                    origin_label="Kathmandu",
                    details=_planner_fallback_note(destination, access_text),
                    estimated_duration="25-60 mins + local transfer",
                    one_way_cost_npr=_round_to_hundred(flight_cost),
                    best_for=TravelStyle.STANDARD,
                    booking_notes="Generated fast-arrival option based on the destination access notes.",
                    display_order=2,
                    last_verified_at=profile.last_verified_at if profile else None,
                ),
                GeneratedTransportOption(
                    key="flex-air",
                    destination_id=destination.id,
                    name="Flexible air arrival",
                    mode=TransportMode.FLIGHT,
                    origin_label="Kathmandu",
                    details=_planner_fallback_note(destination, access_text),
                    estimated_duration="Fastest same-day arrival window",
                    one_way_cost_npr=_round_to_hundred(flight_cost * 1.35),
                    best_for=TravelStyle.LUXURY,
                    booking_notes="Generated premium buffer option for destinations commonly reached by air.",
                    display_order=3,
                    last_verified_at=profile.last_verified_at if profile else None,
                ),
            ]
        )
    else:
        private_name = "Private jeep arrival" if remote else "Private vehicle arrival"
        standard_cost = _round_to_hundred(road_cost * (1.9 if remote else 2.2))
        generated_options.extend(
            [
                GeneratedTransportOption(
                    key="standard-private",
                    destination_id=destination.id,
                    name=private_name,
                    mode=TransportMode.JEEP if remote else TransportMode.PRIVATE,
                    origin_label="Kathmandu",
                    details=_planner_fallback_note(destination, access_text),
                    estimated_duration="Flexible same-day road arrival",
                    one_way_cost_npr=max(1600, standard_cost),
                    best_for=TravelStyle.STANDARD,
                    booking_notes="Generated comfort-road option based on the destination access notes.",
                    display_order=2,
                    last_verified_at=profile.last_verified_at if profile else None,
                ),
                GeneratedTransportOption(
                    key="luxury-private",
                    destination_id=destination.id,
                    name="Flexible private transfer",
                    mode=TransportMode.JEEP if remote else TransportMode.PRIVATE,
                    origin_label="Kathmandu",
                    details=_planner_fallback_note(destination, access_text),
                    estimated_duration="Premium direct arrival option",
                    one_way_cost_npr=max(2200, _round_to_hundred(standard_cost * 1.35)),
                    best_for=TravelStyle.LUXURY,
                    booking_notes="Generated premium transport fallback until a reviewed arrival record is added.",
                    display_order=3,
                    last_verified_at=profile.last_verified_at if profile else None,
                ),
            ]
        )

    return generated_options
