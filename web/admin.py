from django.contrib import admin

from .models import Accommodation, BudgetEstimate, ContactMessage, Destination, RouteSearch, UserProfile, WeatherLookup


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
    list_display = ("name", "destination", "accommodation_type", "area", "nightly_cost_npr")
    list_filter = ("accommodation_type", "destination__province", "destination__district")
    search_fields = ("name", "destination__name", "area", "summary")


@admin.register(BudgetEstimate)
class BudgetEstimateAdmin(admin.ModelAdmin):
    list_display = ("user", "destination", "accommodation", "duration_days", "travel_style", "estimated_total_npr", "created_at")
    list_filter = ("travel_style", "created_at")
    search_fields = ("user__username", "destination__name")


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
