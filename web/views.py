from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import ContactForm, SignupForm
from .models import Accommodation, BudgetEstimate, ContactMessage, Destination, RouteSearch, TravelStyle, WeatherLookup
from .services import get_route_plan, get_weather_snapshot


def _build_destination_filters() -> tuple[list[str], list[str], dict[str, list[str]]]:
    province_and_districts = list(Destination.objects.values_list("province", "district"))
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


def _transport_options_for(destination: str) -> list[dict[str, object]]:
    destination_lower = destination.lower()
    if "lukla" in destination_lower or "everest" in destination_lower:
        return [
            {
                "value": "mountain-flight",
                "icon": "plane",
                "name": "Mountain Flight",
                "details": "Kathmandu or Ramechhap to Lukla, then trek",
                "cost": "NPR 18,000",
                "cost_npr": 18000,
                "duration": "35 mins + trek",
                "best_for": TravelStyle.STANDARD,
            },
            {
                "value": "jeep-plus-flight",
                "icon": "car",
                "name": "Jeep + Flight",
                "details": "Road transfer plus mountain flight buffer plan",
                "cost": "NPR 22,000",
                "cost_npr": 22000,
                "duration": "Flexible",
                "best_for": TravelStyle.LUXURY,
            },
            {
                "value": "budget-jeep-trek",
                "icon": "bus",
                "name": "Budget Jeep + Trek",
                "details": "Longer approach with lower up-front cost",
                "cost": "NPR 9,000",
                "cost_npr": 9000,
                "duration": "2 days+",
                "best_for": TravelStyle.BUDGET,
            },
        ]
    if "mustang" in destination_lower:
        return [
            {
                "value": "shared-jeep",
                "icon": "car",
                "name": "Shared Jeep",
                "details": "Best road option for Upper Mustang access",
                "cost": "NPR 4,500",
                "cost_npr": 4500,
                "duration": "9-10 hrs",
                "best_for": TravelStyle.BUDGET,
            },
            {
                "value": "flight-to-jomsom",
                "icon": "plane",
                "name": "Flight to Jomsom",
                "details": "Fastest seasonal access option",
                "cost": "NPR 12,000",
                "cost_npr": 12000,
                "duration": "25 mins",
                "best_for": TravelStyle.STANDARD,
            },
            {
                "value": "private-4wd",
                "icon": "car",
                "name": "Private 4WD",
                "details": "Flexible remote-area travel with stopovers",
                "cost": "NPR 18,500",
                "cost_npr": 18500,
                "duration": "Full day",
                "best_for": TravelStyle.LUXURY,
            },
        ]
    return [
        {
            "value": "local-bus",
            "icon": "bus",
            "name": "Local / Tourist Bus",
            "details": "Most affordable intercity option",
            "cost": "NPR 1,200",
            "cost_npr": 1200,
            "duration": "7-8 hrs",
            "best_for": TravelStyle.BUDGET,
        },
        {
            "value": "domestic-flight",
            "icon": "plane",
            "name": "Domestic Flight",
            "details": "Fastest point-to-point transfer",
            "cost": "NPR 4,500",
            "cost_npr": 4500,
            "duration": "25 mins",
            "best_for": TravelStyle.STANDARD,
        },
        {
            "value": "private-jeep",
            "icon": "car",
            "name": "Private Jeep",
            "details": "Comfortable reserve vehicle with stops",
            "cost": "NPR 15,000",
            "cost_npr": 15000,
            "duration": "Full reserve",
            "best_for": TravelStyle.LUXURY,
        },
    ]


def _recommended_transport(options: list[dict[str, object]], style: str) -> dict[str, object] | None:
    if not options:
        return None
    matched = next((option for option in options if option["best_for"] == style), None)
    return matched or options[0]


def _recommended_accommodation(accommodations: list[Accommodation], style: str) -> Accommodation | None:
    if not accommodations:
        return None
    if style == TravelStyle.BUDGET:
        return accommodations[0]
    if style == TravelStyle.LUXURY:
        return accommodations[-1]
    return accommodations[len(accommodations) // 2]


def _permit_cost_for(destination: Destination | None) -> int:
    if destination is None:
        return 0

    permit_cost = 0
    category = destination.category.lower()
    if category == "trekking":
        permit_cost += 2500
    elif category == "adventure":
        permit_cost += 3500
    elif category == "wildlife":
        permit_cost += 1800
    elif category in {"heritage", "spiritual"}:
        permit_cost += 1000

    if destination.elevation_m and destination.elevation_m >= 5000:
        permit_cost += 1500
    return permit_cost


def _calculate_budget_estimate(
    destination: Destination | None,
    duration_days: int,
    style: str,
    accommodation: Accommodation | None,
    transport_option: dict[str, object] | None,
) -> dict[str, int]:
    food_misc_per_day = {
        TravelStyle.BUDGET: 1800,
        TravelStyle.STANDARD: 3200,
        TravelStyle.LUXURY: 6500,
    }.get(style, 3200)

    if accommodation is None and destination is not None:
        accommodation = _recommended_accommodation(list(destination.accommodations.all()), style)

    if transport_option is None and destination is not None:
        transport_option = _recommended_transport(_transport_options_for(destination.name), style)

    nights = max(duration_days - 1, 1)
    accommodation_total = accommodation.nightly_cost_npr * nights if accommodation else 0
    food_misc_total = food_misc_per_day * duration_days
    permit_total = _permit_cost_for(destination)
    transport_total = int((transport_option or {}).get("cost_npr", 0)) * 2
    contingency_total = round((accommodation_total + food_misc_total + transport_total + permit_total) * 0.08)
    estimated_total = accommodation_total + food_misc_total + permit_total + transport_total + contingency_total
    return {
        "accommodation_total": accommodation_total,
        "food_misc_total": food_misc_total,
        "permit_total": permit_total,
        "transport_total": transport_total,
        "contingency_total": contingency_total,
        "estimated_total": estimated_total,
    }


def _build_recent_activity(request: HttpRequest) -> list[dict[str, object]]:
    if not request.user.is_authenticated:
        return []

    activity_items: list[dict[str, object]] = []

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
    return activity_items[:5]


def landing(request: HttpRequest) -> HttpResponse:
    featured_destinations = Destination.objects.only("slug", "name", "image_url", "province")[:3]
    return render(request, "web/landing.html", {"featured_destinations": featured_destinations})


def signup(request: HttpRequest) -> HttpResponse:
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


@login_required
def dashboard(request: HttpRequest) -> HttpResponse:
    profile = getattr(request.user, "profile", None)
    travel_style = getattr(profile, "travel_style", "")
    return render(
        request,
        "web/dashboard.html",
        {
            "display_name": request.user.get_full_name() or request.user.get_username(),
            "travel_style": travel_style,
            "budget_estimate_count": request.user.budget_estimates.count(),
            "route_search_count": request.user.route_searches.count(),
            "weather_lookup_count": request.user.weather_lookups.count(),
            "recent_activity": _build_recent_activity(request),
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

    results = Destination.objects.all()
    if q_raw:
        results = results.filter(
            Q(name__icontains=q_raw)
            | Q(summary__icontains=q_raw)
            | Q(category__icontains=q_raw)
            | Q(province__icontains=q_raw)
            | Q(district__icontains=q_raw)
            | Q(top_highlights_text__icontains=q_raw)
            | Q(accommodations__name__icontains=q_raw)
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
    destination = get_object_or_404(Destination.objects.prefetch_related("accommodations"), slug=slug)

    nearby_destinations = Destination.objects.filter(
        Q(district=destination.district) | Q(province=destination.province)
    ).exclude(pk=destination.pk)[:3]

    return render(
        request,
        "web/destination_detail.html",
        {
            "destination": destination,
            "nearby_destinations": nearby_destinations,
            "accommodations": destination.accommodations.all()[:4],
            "transport_options": _transport_options_for(destination.name)[:3],
        },
    )


def accommodations(request: HttpRequest) -> HttpResponse:
    destination_options = Destination.objects.only("slug", "name")
    selected_slug = (request.GET.get("destination") or "").strip()
    accommodation_type = (request.GET.get("type") or "").strip()

    try:
        max_price = int(request.GET.get("max_price") or 0)
    except ValueError:
        max_price = 0

    listings = Accommodation.objects.select_related("destination")
    if selected_slug:
        listings = listings.filter(destination__slug=selected_slug)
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
            "selected_type": accommodation_type,
            "max_price": max_price or "",
            "accommodation_types": sorted(
                {
                    accommodation_type
                    for accommodation_type in Accommodation.objects.values_list("accommodation_type", flat=True)
                }
            ),
        },
    )


def budget(request: HttpRequest) -> HttpResponse:
    destination_options = list(Destination.objects.prefetch_related("accommodations").only("slug", "name", "category", "elevation_m"))
    selected_slug = (request.GET.get("destination") or "").strip()
    selected_destination = next((item for item in destination_options if item.slug == selected_slug), None)
    if selected_destination is None and destination_options:
        selected_destination = next(
            (item for item in destination_options if item.slug == "everest-base-camp"),
            destination_options[0],
        )

    try:
        duration_days = int(request.GET.get("days") or 7)
    except ValueError:
        duration_days = 7
    duration_days = max(1, min(duration_days, 365))

    style = request.GET.get("style") or _preferred_travel_style(request)
    accommodation_options = list(selected_destination.accommodations.all()) if selected_destination else []
    transport_options = _transport_options_for(selected_destination.name if selected_destination else "")

    try:
        selected_accommodation_id = int(request.GET.get("accommodation") or 0)
    except ValueError:
        selected_accommodation_id = 0
    selected_accommodation = next((item for item in accommodation_options if item.pk == selected_accommodation_id), None)
    if selected_accommodation is None:
        selected_accommodation = _recommended_accommodation(accommodation_options, style)

    selected_transport_value = (request.GET.get("transport") or "").strip()
    selected_transport = next((item for item in transport_options if item["value"] == selected_transport_value), None)
    if selected_transport is None:
        selected_transport = _recommended_transport(transport_options, style)

    estimate = _calculate_budget_estimate(
        selected_destination,
        duration_days,
        style,
        selected_accommodation,
        selected_transport,
    )

    if request.user.is_authenticated and request.GET.get("destination") and selected_destination is not None:
        BudgetEstimate.objects.create(
            user=request.user,
            destination=selected_destination,
            accommodation=selected_accommodation,
            duration_days=duration_days,
            travel_style=style,
            transport_name=str((selected_transport or {}).get("name", "")),
            transport_cost_npr=int((selected_transport or {}).get("cost_npr", 0)),
            accommodation_cost_npr=estimate["accommodation_total"],
            food_misc_cost_npr=estimate["food_misc_total"],
            permit_cost_npr=estimate["permit_total"],
            estimated_total_npr=estimate["estimated_total"],
        )

    return render(
        request,
        "web/budget.html",
        {
            "destinations": destination_options,
            "selected_destination_slug": selected_destination.slug if selected_destination else "",
            "destination": selected_destination,
            "days": duration_days,
            "style": style,
            "estimate": estimate,
            "accommodation_options": accommodation_options,
            "selected_accommodation": selected_accommodation,
            "selected_accommodation_id": selected_accommodation.pk if selected_accommodation else "",
            "selected_transport_value": (selected_transport or {}).get("value", ""),
            "selected_transport": selected_transport,
            "transport_options": transport_options,
        },
    )


def route(request: HttpRequest) -> HttpResponse:
    origin = (request.GET.get("origin") or "Kathmandu").strip() or "Kathmandu"
    destination = (request.GET.get("destination") or "Pokhara").strip() or "Pokhara"
    route_plan = get_route_plan(origin, destination)

    if request.user.is_authenticated and request.GET and origin and destination:
        RouteSearch.objects.create(
            user=request.user,
            origin=origin,
            destination=destination,
            distance_km=route_plan["distance_km"],
            duration_minutes=route_plan["duration_minutes"],
            route_source=route_plan["source"],
        )

    return render(
        request,
        "web/route.html",
        {
            "origin": origin,
            "destination": destination,
            "transport_options": _transport_options_for(destination),
            "route_plan": route_plan,
        },
    )


def weather(request: HttpRequest) -> HttpResponse:
    city = (request.GET.get("city") or "Kathmandu").strip() or "Kathmandu"
    weather_data = get_weather_snapshot(city)

    if request.user.is_authenticated and request.GET.get("city"):
        WeatherLookup.objects.create(
            user=request.user,
            city=weather_data["location_name"],
            temperature_c=weather_data["temperature"],
            condition=weather_data["condition"],
            alert_level=weather_data["alert_level"],
        )

    now = timezone.localtime()
    suggested_locations = [
        "Kathmandu",
        "Pokhara",
        "Lukla (Everest Region)",
        *list(Destination.objects.values_list("name", flat=True)[:6]),
    ]
    deduped_locations = list(dict.fromkeys(suggested_locations))
    return render(
        request,
        "web/weather.html",
        {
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
    return render(
        request,
        "web/history.html",
        {
            "budget_estimates": request.user.budget_estimates.select_related("destination", "accommodation")[:12],
            "route_searches": request.user.route_searches.all()[:12],
            "weather_lookups": request.user.weather_lookups.all()[:12],
        },
    )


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
