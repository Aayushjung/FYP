from __future__ import annotations


from django.contrib import messages
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from ..forms import (
    AccommodationAdminForm,
    BudgetSourceAdminForm,
    DestinationAdminForm,
    DestinationBudgetProfileAdminForm,
    TransportOptionAdminForm,
)
from ..models import (
    Accommodation,
    BudgetSource,
    ContactMessage,
    Destination,
    DestinationBudgetProfile,
    TransportOption,
    TripPlan,
    TripPlanStatus,
)

from .access import admin_required
from .context import _admin_dashboard_metrics, _apply_approval_metadata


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
    active_users = (
        User.objects.filter(is_active=True)
        .annotate(
            saved_trip_count=Count("trip_plans", distinct=True),
            budget_count=Count("budget_estimates", distinct=True),
            route_count=Count("route_searches", distinct=True),
            weather_count=Count("weather_lookups", distinct=True),
        )
        .order_by("-saved_trip_count", "-last_login", "-date_joined")[:8]
    )
    recent_trips = TripPlan.objects.select_related("user", "destination").order_by(
        "-updated_at"
    )[:8]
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

    trip_plans = TripPlan.objects.select_related(
        "user", "destination", "transport_option", "accommodation"
    )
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
            "users": users.order_by(
                "-is_staff", "-is_active", "-last_login", "-date_joined"
            )[:30],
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
            messages.success(
                request,
                f"Destination '{saved_destination.name}' saved in the admin portal.",
            )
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
    source = (
        get_object_or_404(BudgetSource, pk=source_pk) if source_pk is not None else None
    )
    profile = (
        get_object_or_404(
            DestinationBudgetProfile.objects.select_related("destination"),
            pk=profile_pk,
        )
        if profile_pk is not None
        else None
    )

    source_form = BudgetSourceAdminForm(prefix="source", instance=source)
    profile_form = DestinationBudgetProfileAdminForm(prefix="profile", instance=profile)

    if request.method == "POST":
        intent = request.POST.get("intent")
        if intent == "save_source":
            source_form = BudgetSourceAdminForm(
                request.POST, prefix="source", instance=source
            )
            if source_form.is_valid():
                saved_source = source_form.save()
                messages.success(
                    request, f"Source '{saved_source.title}' saved in the admin portal."
                )
                return redirect("admin_budget_data")
            messages.error(request, "Please review the source details and try again.")
        elif intent == "save_profile":
            profile_form = DestinationBudgetProfileAdminForm(
                request.POST, prefix="profile", instance=profile
            )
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
            messages.error(
                request, "Please review the budget profile details and try again."
            )

    return render(
        request,
        "web/admin/budget_data.html",
        {
            "source_form": source_form,
            "profile_form": profile_form,
            "editing_source": source,
            "editing_profile": profile,
            "sources": BudgetSource.objects.all(),
            "profiles": DestinationBudgetProfile.objects.select_related(
                "destination", "approved_by"
            ).prefetch_related("sources"),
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
            messages.success(
                request, f"Stay '{saved_accommodation.name}' saved in the admin portal."
            )
            return redirect("admin_accommodations")
        messages.error(request, "Please review the stay details and try again.")

    return render(
        request,
        "web/admin/accommodations.html",
        {
            "form": form,
            "editing_object": accommodation,
            "accommodations": Accommodation.objects.select_related(
                "destination", "price_source"
            ),
        },
    )


@admin_required
def admin_transport_options(
    request: HttpRequest, pk: int | None = None
) -> HttpResponse:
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
            messages.success(
                request,
                f"Transport option '{saved_transport.name}' saved in the admin portal.",
            )
            return redirect("admin_transport_options")
        messages.error(request, "Please review the transport details and try again.")

    return render(
        request,
        "web/admin/transport.html",
        {
            "form": form,
            "editing_object": transport_option,
            "transport_options": TransportOption.objects.select_related(
                "destination", "price_source"
            ),
        },
    )
