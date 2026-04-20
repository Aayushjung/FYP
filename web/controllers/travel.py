from __future__ import annotations


from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from ..budget_options import (
    budget_accommodation_options,
    budget_option_value,
    budget_transport_options,
    is_persisted_accommodation,
    is_persisted_transport,
)
from ..forms import (
    BudgetPlannerForm,
    ContactForm,
    RoutePlannerForm,
    WeatherLookupForm,
)
from ..models import (
    BudgetEstimate,
    ContactMessage,
    Destination,
    RouteSearch,
    TripPlan,
    WeatherLookup,
)
from ..public_catalog import public_destination_queryset
from ..services import (
    get_route_plan,
    get_route_plan_from_coordinates,
    get_weather_snapshot,
)

from .access import _redirect_admin_user, user_portal_required
from .budgeting import _budget_planner_state
from .context import _build_recent_activity
from .query_helpers import (
    _active_transport_options,
    _default_destination,
    _preferred_travel_style,
    _supported_destination_for,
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


def _sanitize_budget_query_data(
    request: HttpRequest,
    selected_destination: Destination | None,
):
    if request.method == "POST":
        return request.POST
    if not request.GET:
        return None

    data = request.GET.copy()

    def clear_if_stale(field_name: str, valid_values: set[str]) -> None:
        raw_value = (data.get(field_name) or "").strip()
        if not raw_value:
            return
        if selected_destination is None or raw_value not in valid_values:
            data.pop(field_name, None)

    if selected_destination is None:
        data.pop("accommodation", None)
        data.pop("transport", None)
        return data

    clear_if_stale(
        "accommodation",
        {
            budget_option_value(option)
            for option in budget_accommodation_options(selected_destination)
        },
    )
    clear_if_stale(
        "transport",
        {
            budget_option_value(option)
            for option in budget_transport_options(selected_destination)
        },
    )
    return data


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
    selected_slug = (
        request.POST.get("destination") or request.GET.get("destination") or ""
    ).strip()
    selected_destination = (
        next((item for item in destination_options if item.slug == selected_slug), None)
        or default_destination
    )
    form_data = _sanitize_budget_query_data(request, selected_destination)

    form = BudgetPlannerForm(
        form_data,
        destinations=destination_queryset,
        selected_destination=selected_destination,
        initial={
            "style": _preferred_travel_style(request),
            "days": 7,
            "travelers_count": 1,
            "travel_month": timezone.localdate().month,
        },
    )

    state = _budget_planner_state(
        form, selected_destination, _preferred_travel_style(request)
    )

    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Log in to save budget estimates and trip plans.")
            return redirect(f"{reverse('login')}?next={reverse('budget')}")

        if not form.is_valid():
            messages.error(
                request,
                "We could not save this trip yet. Please review the planner details.",
            )
        else:
            intent = request.POST.get("intent")
            selected_transport = state["selected_transport"]
            selected_accommodation = state["selected_accommodation"]
            persisted_transport = is_persisted_transport(selected_transport)
            persisted_accommodation = is_persisted_accommodation(selected_accommodation)
            estimate = state["estimate"]
            destination = state["destination"]

            if intent == "save_trip":
                weather_summary = (
                    get_weather_snapshot(destination.name)["condition"]
                    if destination
                    else ""
                )
                TripPlan.objects.create(
                    user=request.user,
                    title=form.cleaned_data.get("title") or "",
                    origin="Kathmandu",
                    destination=destination,
                    accommodation=persisted_accommodation,
                    transport_option=persisted_transport,
                    duration_days=state["days"],
                    travelers_count=state["travelers_count"],
                    travel_style=state["style"],
                    planned_start_date=form.cleaned_data.get("planned_start_date"),
                    estimated_total_npr=estimate["estimated_total"],
                    weather_summary=weather_summary,
                    notes=form.cleaned_data.get("notes") or "",
                )
                messages.success(
                    request, "Trip plan saved to your dashboard and history."
                )
                return redirect("history")

            BudgetEstimate.objects.create(
                user=request.user,
                destination=destination,
                accommodation=persisted_accommodation,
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
    form = RoutePlannerForm(
        request.POST if request.method == "POST" else request.GET or None
    )

    if form.is_valid():
        origin = form.cleaned_data["origin"]
        destination_name = form.cleaned_data["destination"]
    else:
        origin = (
            request.POST.get("origin") or request.GET.get("origin") or "Kathmandu"
        ).strip() or "Kathmandu"
        destination_name = (
            request.POST.get("destination")
            or request.GET.get("destination")
            or "Pokhara"
        ).strip() or "Pokhara"

    is_initial_preview = request.method == "GET" and not (
        (request.GET.get("origin") or "").strip()
        or (request.GET.get("destination") or "").strip()
    )
    route_plan = get_route_plan(
        origin,
        destination_name,
        allow_live=not is_initial_preview,
    )
    destination_record = _supported_destination_for(destination_name)
    transport_options = _active_transport_options(destination_record)[:4]
    public_route_locations = list(
        public_destination_queryset().values_list("name", "district")
    )
    route_suggestions = list(
        dict.fromkeys(
            [
                "Kathmandu",
                "Pokhara",
                "Lukla (Everest Region)",
                "Sauraha",
                "Lumbini",
                *(name for name, _ in public_route_locations if name),
                *(district for _, district in public_route_locations if district),
            ]
        )
    )

    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Log in to save route searches to your history.")
            return redirect(f"{reverse('login')}?next={reverse('route')}")

        if not form.is_valid():
            messages.error(
                request, "We could not save this route. Please check the route details."
            )
        else:
            raw_origin_latitude = request.POST.get("origin_lat")
            raw_origin_longitude = request.POST.get("origin_lng")
            origin_label = (
                request.POST.get("origin_label") or origin
            ).strip() or origin
            route_plan_to_save = route_plan

            if raw_origin_latitude not in (None, "") and raw_origin_longitude not in (
                None,
                "",
            ):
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
    origin_label = (
        request.GET.get("origin_label") or "Current location"
    ).strip() or "Current location"

    if raw_latitude not in (None, "") and raw_longitude not in (None, ""):
        try:
            route_plan = get_route_plan_from_coordinates(
                float(raw_latitude),
                float(raw_longitude),
                destination_name,
                origin_name=origin_label,
            )
        except (TypeError, ValueError):
            return JsonResponse(
                {"error": "Latitude and longitude must be valid numbers."}, status=400
            )
    else:
        origin_name = (request.GET.get("origin") or "").strip()
        if not origin_name:
            return JsonResponse(
                {"error": "Origin or live coordinates are required."}, status=400
            )
        route_plan = get_route_plan(origin_name, destination_name)

    return JsonResponse({"route_plan": route_plan})


@user_portal_required
def weather(request: HttpRequest) -> HttpResponse:
    form = WeatherLookupForm(
        request.POST if request.method == "POST" else request.GET or None
    )
    has_explicit_city_lookup = bool(
        (request.POST.get("city") or request.GET.get("city") or "").strip()
    )
    city = (
        form.cleaned_data["city"]
        if form.is_valid()
        else (
            request.POST.get("city") or request.GET.get("city") or "Kathmandu"
        ).strip()
        or "Kathmandu"
    )
    weather_data = get_weather_snapshot(
        city, allow_live=has_explicit_city_lookup or request.method == "POST"
    )

    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Log in to save weather lookups to your history.")
            return redirect(f"{reverse('login')}?next={reverse('weather')}")

        if not form.is_valid():
            messages.error(
                request,
                "We could not save this weather lookup. Please review the location.",
            )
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
            "trip_plans": request.user.trip_plans.select_related(
                "destination", "accommodation", "transport_option"
            )[:12],
            "budget_estimates": request.user.budget_estimates.select_related(
                "destination", "accommodation"
            )[:12],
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
            messages.success(
                request,
                "Your message has been saved. We can now track it inside the project.",
            )
            return redirect("contact")
    else:
        form = ContactForm(initial=initial)

    return render(
        request,
        "web/contact.html",
        {
            "form": form,
            "recent_messages": request.user.contact_messages.all()[:3]
            if request.user.is_authenticated
            else [],
        },
    )
