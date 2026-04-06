from django.contrib import admin

from .models import (
    Accommodation,
    BudgetEstimate,
    BudgetSource,
    ContactMessage,
    Destination,
    DestinationBudgetProfile,
    DestinationBudgetProfileSource,
    RouteSearch,
    TransportOption,
    TripPlan,
    UserProfile,
    WeatherLookup,
)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "travel_style", "updated_at")
    search_fields = ("user__username", "user__email")


@admin.register(Destination)
class DestinationAdmin(admin.ModelAdmin):
    list_display = ("name", "province", "district", "category", "difficulty")
    list_filter = ("province", "district", "category", "difficulty")
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name", "summary", "province", "district", "category")


@admin.register(Accommodation)
class AccommodationAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "destination",
        "accommodation_type",
        "area",
        "nightly_cost_npr",
        "verification_status",
        "last_verified_at",
    )
    list_filter = (
        "accommodation_type",
        "verification_status",
        "destination__province",
        "destination__district",
    )
    search_fields = ("name", "destination__name", "area", "summary")


@admin.register(TransportOption)
class TransportOptionAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "destination",
        "mode",
        "origin_label",
        "one_way_cost_npr",
        "best_for",
        "verification_status",
        "is_active",
    )
    list_filter = ("mode", "best_for", "verification_status", "is_active", "destination__province")
    search_fields = ("name", "destination__name", "origin_label", "details")


class DestinationBudgetProfileSourceInline(admin.TabularInline):
    model = DestinationBudgetProfileSource
    extra = 1


@admin.register(BudgetSource)
class BudgetSourceAdmin(admin.ModelAdmin):
    list_display = ("title", "source_type", "provider_name", "captured_on", "is_active")
    list_filter = ("source_type", "is_active", "captured_on")
    search_fields = ("title", "provider_name", "citation", "notes", "source_url")


@admin.register(DestinationBudgetProfile)
class DestinationBudgetProfileAdmin(admin.ModelAdmin):
    list_display = (
        "destination",
        "verification_status",
        "last_verified_at",
        "approved_at",
        "source_count",
    )
    list_filter = ("verification_status", "destination__province", "destination__category")
    search_fields = ("destination__name", "summary", "public_notes", "internal_notes")
    inlines = [DestinationBudgetProfileSourceInline]


@admin.register(BudgetEstimate)
class BudgetEstimateAdmin(admin.ModelAdmin):
    list_display = ("user", "destination", "accommodation", "duration_days", "travel_style", "estimated_total_npr", "created_at")
    list_filter = ("travel_style", "created_at")
    search_fields = ("user__username", "destination__name")


@admin.register(TripPlan)
class TripPlanAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "destination", "status", "duration_days", "travelers_count", "estimated_total_npr", "planned_start_date")
    list_filter = ("status", "travel_style", "planned_start_date")
    search_fields = ("title", "user__username", "destination__name", "origin", "notes")


@admin.register(RouteSearch)
class RouteSearchAdmin(admin.ModelAdmin):
    list_display = ("user", "origin", "destination", "distance_km", "duration_minutes", "created_at")
    search_fields = ("user__username", "origin", "destination")


@admin.register(WeatherLookup)
class WeatherLookupAdmin(admin.ModelAdmin):
    list_display = ("user", "city", "temperature_c", "condition", "created_at")
    search_fields = ("user__username", "city")


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "subject", "created_at")
    search_fields = ("name", "email", "subject", "message")
