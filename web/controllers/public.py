from __future__ import annotations

import json

from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render

from ..ai_planner import build_ai_planner_response, planner_page_context
from ..models import (
    Accommodation,
    Destination,
    TransportOption,
    VerificationStatus,
)
from ..public_catalog import public_destination_queryset


from .access import _redirect_admin_user
from .query_helpers import _build_destination_filters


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
                {
                    "label": "Destinations in the guide",
                    "value": public_destinations.count(),
                },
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


def destinations(request: HttpRequest) -> HttpResponse:
    q_raw = (request.GET.get("q") or "").strip()
    province = (request.GET.get("province") or "").strip()
    district = (request.GET.get("district") or "").strip()

    provinces, all_districts, districts_by_province = _build_destination_filters()
    available_districts = (
        districts_by_province.get(province, all_districts)
        if province
        else all_districts
    )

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

    results = results.only(
        "slug",
        "name",
        "image_url",
        "province",
        "district",
        "category",
        "summary",
        "typical_duration",
        "difficulty",
        "best_time_text",
        "top_highlights_text",
    )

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

    nearby_destinations = (
        public_destination_queryset()
        .filter(Q(district=destination.district) | Q(province=destination.province))
        .exclude(pk=destination.pk)
        .only("slug", "name", "image_url", "district", "province", "category")[:3]
    )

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
