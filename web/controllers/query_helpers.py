from __future__ import annotations


from django.db.models import Count, Q
from django.http import HttpRequest
from django.utils.text import slugify

from ..models import (
    Accommodation,
    Destination,
    DestinationBudgetProfile,
    TransportOption,
    TravelStyle,
    VerificationStatus,
)
from ..public_catalog import public_destination_queryset


def _build_destination_filters() -> tuple[list[str], list[str], dict[str, list[str]]]:
    province_and_districts = list(
        public_destination_queryset().values_list("province", "district")
    )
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
    return next(
        (item for item in destinations if item.slug == "everest-base-camp"),
        destinations[0],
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


def _approved_accommodations(destination: Destination | None) -> list[Accommodation]:
    if destination is None:
        return []
    return list(
        destination.accommodations.filter(
            verification_status=VerificationStatus.APPROVED
        ).select_related("price_source")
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


def _recommended_transport(
    options: list[TransportOption], style: str
) -> TransportOption | None:
    if not options:
        return None
    matched = next((option for option in options if option.best_for == style), None)
    return matched or options[0]


def _recommended_accommodation(
    accommodations: list[Accommodation], style: str
) -> Accommodation | None:
    if not accommodations:
        return None
    if style == TravelStyle.BUDGET:
        return accommodations[0]
    if style == TravelStyle.LUXURY:
        return accommodations[-1]
    return accommodations[len(accommodations) // 2]


def _destination_match_rank(destination: Destination, normalized_query: str) -> int:
    if not normalized_query:
        return 0

    name_slug = slugify(destination.name)
    district_slug = slugify(destination.district)
    query_tokens = [token for token in normalized_query.split("-") if token]
    name_tokens = {token for token in name_slug.split("-") if token}

    if destination.slug == normalized_query or name_slug == normalized_query:
        return 6
    if name_slug.startswith(f"{normalized_query}-") or destination.slug.startswith(
        f"{normalized_query}-"
    ):
        return 5
    if query_tokens and all(token in name_tokens for token in query_tokens):
        return 4
    if normalized_query in name_slug or normalized_query in destination.slug:
        return 3
    if district_slug == normalized_query:
        return 2
    if normalized_query in district_slug:
        return 1
    return 0


def _supported_destination_for(query: str) -> Destination | None:
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        return None

    normalized = slugify(cleaned_query)
    candidates = list(
        public_destination_queryset()
        .annotate(
            active_transport_count=Count(
                "transport_options",
                filter=Q(
                    transport_options__is_active=True,
                    transport_options__verification_status=VerificationStatus.APPROVED,
                ),
                distinct=True,
            )
        )
        .filter(
            Q(name__iexact=cleaned_query)
            | Q(slug=normalized)
            | Q(district__iexact=cleaned_query)
            | Q(name__icontains=cleaned_query)
            | Q(district__icontains=cleaned_query)
        )
    )
    if not candidates:
        return None

    # Prefer the closest matching destination that already has approved transport
    # rows so broad searches like "Pokhara" surface useful transport options.
    transport_ready_candidates = [
        destination
        for destination in candidates
        if getattr(destination, "active_transport_count", 0) > 0
    ]
    ranked_candidates = transport_ready_candidates or candidates
    return max(
        ranked_candidates,
        key=lambda destination: (
            _destination_match_rank(destination, normalized),
            getattr(destination, "active_transport_count", 0),
            -len(destination.name),
            destination.name.lower(),
        ),
    )
