from __future__ import annotations

from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from django.utils.text import slugify


class TravelStyle(models.TextChoices):
    BUDGET = "budget", "Budget Traveler"
    STANDARD = "standard", "Standard / Comfort"
    LUXURY = "luxury", "Luxury / Premium"


class TransportMode(models.TextChoices):
    BUS = "bus", "Bus"
    JEEP = "jeep", "Jeep / Road"
    FLIGHT = "flight", "Flight"
    PRIVATE = "private", "Private Vehicle"
    TREK = "trek", "Trek / Trail"
    BOAT = "boat", "Boat"
    MIXED = "mixed", "Mixed"


class TripPlanStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PLANNED = "planned", "Planned"
    COMPLETED = "completed", "Completed"


class DataSourceType(models.TextChoices):
    OFFICIAL = "official", "Official / government"
    PROVIDER = "provider", "Provider / operator"
    COMMUNITY = "community", "Community-maintained map"
    ADMIN_REVIEWED = "admin_reviewed", "Admin-reviewed baseline"


class VerificationStatus(models.TextChoices):
    PENDING = "pending", "Pending review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    travel_style = models.CharField(max_length=20, choices=TravelStyle.choices, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Profile for {self.user.username}"


class Destination(models.Model):
    slug = models.SlugField(max_length=120, unique=True)
    name = models.CharField(max_length=255)
    province = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    category = models.CharField(max_length=100)
    summary = models.TextField()
    image_url = models.URLField(max_length=500)
    elevation_m = models.PositiveIntegerField(null=True, blank=True)
    typical_duration = models.CharField(max_length=100)
    best_time_text = models.CharField(max_length=255, help_text="Separate entries with |")
    difficulty = models.CharField(max_length=100)
    top_highlights_text = models.TextField(help_text="Separate entries with |")
    permit_info = models.TextField()
    estimated_daily_cost_npr = models.CharField(max_length=255)
    access_info = models.TextField()
    stay_info = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def best_time(self) -> list[str]:
        return [item.strip() for item in self.best_time_text.split("|") if item.strip()]

    @property
    def top_highlights(self) -> list[str]:
        return [item.strip() for item in self.top_highlights_text.split("|") if item.strip()]

    def save(self, *args, **kwargs) -> None:
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)


class BudgetSource(models.Model):
    title = models.CharField(max_length=180)
    provider_name = models.CharField(max_length=160, blank=True)
    source_type = models.CharField(
        max_length=20,
        choices=DataSourceType.choices,
        default=DataSourceType.ADMIN_REVIEWED,
    )
    source_url = models.URLField(max_length=500, blank=True)
    captured_on = models.DateField(default=timezone.localdate)
    currency_code = models.CharField(max_length=12, default="NPR")
    citation = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["source_type", "-captured_on", "title"]

    def __str__(self) -> str:
        return self.title


class DestinationBudgetProfile(models.Model):
    destination = models.OneToOneField(
        Destination,
        on_delete=models.CASCADE,
        related_name="budget_profile",
    )
    summary = models.CharField(max_length=255, blank=True)
    budget_daily_cost_npr = models.PositiveIntegerField()
    standard_daily_cost_npr = models.PositiveIntegerField()
    luxury_daily_cost_npr = models.PositiveIntegerField()
    budget_local_mobility_npr = models.PositiveIntegerField(default=300)
    standard_local_mobility_npr = models.PositiveIntegerField(default=500)
    luxury_local_mobility_npr = models.PositiveIntegerField(default=900)
    budget_guide_daily_npr = models.PositiveIntegerField(default=2800)
    standard_guide_daily_npr = models.PositiveIntegerField(default=3400)
    luxury_guide_daily_npr = models.PositiveIntegerField(default=4700)
    budget_porter_daily_npr = models.PositiveIntegerField(default=1800)
    standard_porter_daily_npr = models.PositiveIntegerField(default=2300)
    luxury_porter_daily_npr = models.PositiveIntegerField(default=3000)
    permit_flat_cost_npr = models.PositiveIntegerField(default=0)
    permit_base_days = models.PositiveSmallIntegerField(default=0)
    permit_base_cost_npr = models.PositiveIntegerField(default=0)
    permit_extra_day_cost_npr = models.PositiveIntegerField(default=0)
    peak_season_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=1.14)
    shoulder_season_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=1.05)
    monsoon_season_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=0.90)
    winter_season_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=0.93)
    contingency_rate_percent = models.PositiveSmallIntegerField(default=8)
    public_notes = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True)
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_budget_profiles",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    last_verified_at = models.DateField(null=True, blank=True)
    sources = models.ManyToManyField(
        BudgetSource,
        through="DestinationBudgetProfileSource",
        related_name="budget_profiles",
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["destination__name"]

    def __str__(self) -> str:
        return f"Budget profile for {self.destination.name}"

    def daily_cost_for(self, style: str) -> int:
        if style == TravelStyle.BUDGET:
            return self.budget_daily_cost_npr
        if style == TravelStyle.LUXURY:
            return self.luxury_daily_cost_npr
        return self.standard_daily_cost_npr

    def local_mobility_for(self, style: str) -> int:
        if style == TravelStyle.BUDGET:
            return self.budget_local_mobility_npr
        if style == TravelStyle.LUXURY:
            return self.luxury_local_mobility_npr
        return self.standard_local_mobility_npr

    def guide_daily_for(self, style: str) -> int:
        if style == TravelStyle.BUDGET:
            return self.budget_guide_daily_npr
        if style == TravelStyle.LUXURY:
            return self.luxury_guide_daily_npr
        return self.standard_guide_daily_npr

    def porter_daily_for(self, style: str) -> int:
        if style == TravelStyle.BUDGET:
            return self.budget_porter_daily_npr
        if style == TravelStyle.LUXURY:
            return self.luxury_porter_daily_npr
        return self.standard_porter_daily_npr

    def season_multiplier_for_month(self, month: int) -> float:
        if month in {3, 4, 10, 11}:
            return float(self.peak_season_multiplier)
        if month in {2, 5, 9, 12}:
            return float(self.shoulder_season_multiplier)
        if month in {6, 7, 8}:
            return float(self.monsoon_season_multiplier)
        return float(self.winter_season_multiplier)

    def permit_total_for_days(self, duration_days: int) -> int:
        flat_cost = self.permit_flat_cost_npr
        if self.permit_base_cost_npr <= 0:
            return flat_cost
        extra_days = max(duration_days - self.permit_base_days, 0)
        return flat_cost + self.permit_base_cost_npr + (extra_days * self.permit_extra_day_cost_npr)

    @property
    def source_count(self) -> int:
        return self.sources.count()


class DestinationBudgetProfileSource(models.Model):
    budget_profile = models.ForeignKey(DestinationBudgetProfile, on_delete=models.CASCADE)
    source = models.ForeignKey(BudgetSource, on_delete=models.CASCADE)
    components_text = models.CharField(max_length=255, blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "source__title"]
        unique_together = ("budget_profile", "source")

    def __str__(self) -> str:
        return f"{self.budget_profile.destination.name} -> {self.source.title}"


class Accommodation(models.Model):
    destination = models.ForeignKey(
        Destination,
        on_delete=models.CASCADE,
        related_name="accommodations",
    )
    name = models.CharField(max_length=255)
    accommodation_type = models.CharField(max_length=100)
    area = models.CharField(max_length=120)
    nightly_cost_npr = models.PositiveIntegerField()
    summary = models.TextField()
    amenities_text = models.TextField(help_text="Separate entries with |")
    booking_notes = models.TextField(blank=True)
    price_source = models.ForeignKey(
        BudgetSource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accommodations",
    )
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_accommodations",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    last_verified_at = models.DateField(null=True, blank=True)
    evidence_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nightly_cost_npr", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.destination.name})"

    @property
    def amenities(self) -> list[str]:
        return [item.strip() for item in self.amenities_text.split("|") if item.strip()]


class TransportOption(models.Model):
    destination = models.ForeignKey(
        Destination,
        on_delete=models.CASCADE,
        related_name="transport_options",
    )
    name = models.CharField(max_length=180)
    mode = models.CharField(max_length=20, choices=TransportMode.choices, default=TransportMode.MIXED)
    origin_label = models.CharField(max_length=120, default="Kathmandu")
    details = models.TextField()
    estimated_duration = models.CharField(max_length=120)
    one_way_cost_npr = models.PositiveIntegerField()
    best_for = models.CharField(max_length=20, choices=TravelStyle.choices, blank=True)
    booking_notes = models.TextField(blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    price_source = models.ForeignKey(
        BudgetSource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transport_options",
    )
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_transport_options",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    last_verified_at = models.DateField(null=True, blank=True)
    evidence_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["destination__name", "display_order", "one_way_cost_npr", "name"]

    def __str__(self) -> str:
        return f"{self.name} to {self.destination.name}"

    @property
    def round_trip_cost_npr(self) -> int:
        return self.one_way_cost_npr * 2


class BudgetEstimate(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="budget_estimates")
    destination = models.ForeignKey(
        Destination,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="budget_estimates",
    )
    accommodation = models.ForeignKey(
        Accommodation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="budget_estimates",
    )
    duration_days = models.PositiveIntegerField()
    travel_style = models.CharField(max_length=20, choices=TravelStyle.choices)
    transport_name = models.CharField(max_length=120, blank=True)
    transport_cost_npr = models.PositiveIntegerField(default=0)
    accommodation_cost_npr = models.PositiveIntegerField(default=0)
    food_misc_cost_npr = models.PositiveIntegerField(default=0)
    permit_cost_npr = models.PositiveIntegerField(default=0)
    estimated_total_npr = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        destination_name = self.destination.name if self.destination else "Custom trip"
        return f"{self.user.username} budget for {destination_name}"


class TripPlan(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="trip_plans")
    title = models.CharField(max_length=180, blank=True)
    status = models.CharField(max_length=20, choices=TripPlanStatus.choices, default=TripPlanStatus.PLANNED)
    origin = models.CharField(max_length=120, default="Kathmandu")
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE, related_name="trip_plans")
    accommodation = models.ForeignKey(
        Accommodation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trip_plans",
    )
    transport_option = models.ForeignKey(
        TransportOption,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trip_plans",
    )
    duration_days = models.PositiveIntegerField()
    travelers_count = models.PositiveIntegerField(default=1)
    travel_style = models.CharField(max_length=20, choices=TravelStyle.choices)
    planned_start_date = models.DateField(null=True, blank=True)
    estimated_total_npr = models.PositiveIntegerField(default=0)
    weather_summary = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-created_at"]

    def __str__(self) -> str:
        return self.title or f"{self.destination.name} trip"

    def save(self, *args, **kwargs) -> None:
        if not self.title:
            self.title = f"{self.destination.name} trip"
        super().save(*args, **kwargs)


class RouteSearch(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="route_searches")
    origin = models.CharField(max_length=120)
    destination = models.CharField(max_length=120)
    distance_km = models.FloatField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    route_source = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.origin} to {self.destination}"


class WeatherLookup(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="weather_lookups")
    city = models.CharField(max_length=120)
    temperature_c = models.IntegerField(null=True, blank=True)
    condition = models.CharField(max_length=120, blank=True)
    alert_level = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.city


class ContactMessage(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contact_messages",
    )
    name = models.CharField(max_length=120)
    email = models.EmailField()
    subject = models.CharField(max_length=180)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.subject} from {self.name}"


@receiver(post_save, sender=User)
def ensure_user_profile(sender, instance: User, created: bool, **kwargs) -> None:
    if created:
        UserProfile.objects.get_or_create(user=instance)
