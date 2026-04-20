from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.http import HttpRequest
from django.utils import timezone

from ..models import (
    Accommodation,
    BudgetEstimate,
    ContactMessage,
    Destination,
    DestinationBudgetProfile,
    RouteSearch,
    TransportOption,
    TripPlan,
    WeatherLookup,
    VerificationStatus,
)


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
        destination_name = (
            estimate.destination.name if estimate.destination else "your trip"
        )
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
        distance_label = (
            f"{route_search.distance_km:.1f} km"
            if route_search.distance_km
            else "Route updated"
        )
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
        {
            "label": "Active user accounts",
            "value": User.objects.filter(is_active=True).count(),
        },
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
            "value": Accommodation.objects.filter(
                verification_status=VerificationStatus.PENDING
            ).count()
            + TransportOption.objects.filter(
                verification_status=VerificationStatus.PENDING
            ).count()
            + DestinationBudgetProfile.objects.filter(
                verification_status=VerificationStatus.PENDING
            ).count(),
        },
        {"label": "Contact messages", "value": ContactMessage.objects.count()},
    ]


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
