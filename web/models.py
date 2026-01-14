from __future__ import annotations

from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils.text import slugify


class TravelStyle(models.TextChoices):
    BUDGET = "budget", "Budget Traveler"
    STANDARD = "standard", "Standard / Comfort"
    LUXURY = "luxury", "Luxury / Premium"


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
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nightly_cost_npr", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.destination.name})"

    @property
    def amenities(self) -> list[str]:
        return [item.strip() for item in self.amenities_text.split("|") if item.strip()]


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
