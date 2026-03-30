import calendar

from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import (
    Accommodation,
    BudgetSource,
    ContactMessage,
    Destination,
    DestinationBudgetProfile,
    TransportOption,
    TravelStyle,
    UserProfile,
    VerificationStatus,
)

FORM_CONTROL_CLASS = "form-control"
MONTH_CHOICES = [(str(month), calendar.month_name[month]) for month in range(1, 13)]


class AdminLoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Admin email",
        widget=forms.TextInput(
            attrs={
                "class": "input-field",
                "placeholder": "admin@email.com",
                "autofocus": True,
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "input-field",
                "placeholder": "Enter your admin password",
            }
        ),
    )

    def clean(self) -> dict[str, str]:
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")

        if username and password:
            matched_user = User.objects.filter(email__iexact=username).only("username").first()
            login_identifier = matched_user.username if matched_user else username
            self.user_cache = authenticate(self.request, username=login_identifier, password=password)
            if self.user_cache is None:
                raise self.get_invalid_login_error()
            self.confirm_login_allowed(self.user_cache)

        return self.cleaned_data

    def confirm_login_allowed(self, user: User) -> None:
        super().confirm_login_allowed(user)
        if not (user.is_staff or user.is_superuser):
            raise ValidationError("Only admin accounts can access the admin portal.")


class SignupForm(UserCreationForm):
    full_name = forms.CharField(required=True)
    email = forms.EmailField(required=True)
    travel_style = forms.ChoiceField(
        required=False,
        choices=TravelStyle.choices,
    )
    username = forms.CharField(required=False, widget=forms.HiddenInput())

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("full_name", "email", "travel_style", "password1", "password2")

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["full_name"].widget.attrs.update({"class": FORM_CONTROL_CLASS, "placeholder": "Your full name"})
        self.fields["email"].widget.attrs.update({"class": FORM_CONTROL_CLASS, "placeholder": "your@email.com"})
        self.fields["travel_style"].widget.attrs.update({"class": FORM_CONTROL_CLASS})
        self.fields["password1"].widget.attrs.update({"class": FORM_CONTROL_CLASS, "placeholder": "Create a password"})
        self.fields["password2"].widget.attrs.update({"class": FORM_CONTROL_CLASS, "placeholder": "Repeat your password"})

    def clean_username(self) -> str:
        email = (self.cleaned_data.get("email") or "").strip().lower()
        return email

    def clean_email(self) -> str:
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if not email:
            raise ValidationError("Email is required.")
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get("email")
        if email:
            cleaned["username"] = email
            if User.objects.filter(username__iexact=email).exists():
                self.add_error("email", "An account with this email already exists.")
        return cleaned

    def save(self, commit: bool = True) -> User:
        user = super().save(commit=False)
        email = self.cleaned_data["email"]
        user.username = email
        user.email = email

        full_name = (self.cleaned_data.get("full_name") or "").strip()
        if full_name:
            parts = full_name.split()
            user.first_name = parts[0]
            user.last_name = " ".join(parts[1:]) if len(parts) > 1 else ""

        if commit:
            user.save()
            UserProfile.objects.update_or_create(
                user=user,
                defaults={"travel_style": self.cleaned_data.get("travel_style") or ""},
            )
        return user


class ContactForm(forms.ModelForm):
    class Meta:
        model = ContactMessage
        fields = ("name", "email", "subject", "message")
        widgets = {
            "name": forms.TextInput(attrs={"class": FORM_CONTROL_CLASS, "placeholder": "Your name"}),
            "email": forms.EmailInput(attrs={"class": FORM_CONTROL_CLASS, "placeholder": "your@email.com"}),
            "subject": forms.TextInput(attrs={"class": FORM_CONTROL_CLASS, "placeholder": "Trip planning support"}),
            "message": forms.Textarea(
                attrs={
                    "class": FORM_CONTROL_CLASS,
                    "placeholder": "Tell us what you need help with.",
                    "rows": 5,
                }
            ),
        }


class AdminModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.update({"class": "form-checkbox"})
            else:
                existing_class = field.widget.attrs.get("class", "")
                field.widget.attrs["class"] = f"{existing_class} {FORM_CONTROL_CLASS}".strip()


class DestinationAdminForm(AdminModelForm):
    class Meta:
        model = Destination
        fields = (
            "slug",
            "name",
            "province",
            "district",
            "latitude",
            "longitude",
            "category",
            "summary",
            "image_url",
            "elevation_m",
            "typical_duration",
            "best_time_text",
            "difficulty",
            "top_highlights_text",
            "permit_info",
            "estimated_daily_cost_npr",
            "access_info",
            "stay_info",
        )
        widgets = {
            "summary": forms.Textarea(attrs={"rows": 4}),
            "best_time_text": forms.Textarea(attrs={"rows": 3}),
            "top_highlights_text": forms.Textarea(attrs={"rows": 3}),
            "permit_info": forms.Textarea(attrs={"rows": 3}),
            "access_info": forms.Textarea(attrs={"rows": 3}),
            "stay_info": forms.Textarea(attrs={"rows": 3}),
        }


class AccommodationAdminForm(AdminModelForm):
    class Meta:
        model = Accommodation
        fields = (
            "destination",
            "name",
            "accommodation_type",
            "area",
            "nightly_cost_npr",
            "summary",
            "amenities_text",
            "booking_notes",
            "price_source",
            "verification_status",
            "last_verified_at",
            "evidence_note",
        )
        widgets = {
            "summary": forms.Textarea(attrs={"rows": 4}),
            "amenities_text": forms.Textarea(attrs={"rows": 3}),
            "booking_notes": forms.Textarea(attrs={"rows": 3}),
            "evidence_note": forms.Textarea(attrs={"rows": 3}),
        }


class TransportOptionAdminForm(AdminModelForm):
    class Meta:
        model = TransportOption
        fields = (
            "destination",
            "name",
            "mode",
            "origin_label",
            "details",
            "estimated_duration",
            "one_way_cost_npr",
            "best_for",
            "booking_notes",
            "display_order",
            "is_active",
            "price_source",
            "verification_status",
            "last_verified_at",
            "evidence_note",
        )
        widgets = {
            "details": forms.Textarea(attrs={"rows": 4}),
            "booking_notes": forms.Textarea(attrs={"rows": 3}),
            "evidence_note": forms.Textarea(attrs={"rows": 3}),
        }


class BudgetSourceAdminForm(AdminModelForm):
    class Meta:
        model = BudgetSource
        fields = (
            "title",
            "provider_name",
            "source_type",
            "source_url",
            "captured_on",
            "currency_code",
            "citation",
            "notes",
            "is_active",
        )
        widgets = {
            "citation": forms.Textarea(attrs={"rows": 3}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }


class DestinationBudgetProfileAdminForm(AdminModelForm):
    sources = forms.ModelMultipleChoiceField(
        queryset=BudgetSource.objects.filter(is_active=True).order_by("source_type", "title"),
        required=False,
        widget=forms.SelectMultiple(attrs={"class": FORM_CONTROL_CLASS}),
    )

    class Meta:
        model = DestinationBudgetProfile
        fields = (
            "destination",
            "summary",
            "budget_daily_cost_npr",
            "standard_daily_cost_npr",
            "luxury_daily_cost_npr",
            "budget_local_mobility_npr",
            "standard_local_mobility_npr",
            "luxury_local_mobility_npr",
            "budget_guide_daily_npr",
            "standard_guide_daily_npr",
            "luxury_guide_daily_npr",
            "budget_porter_daily_npr",
            "standard_porter_daily_npr",
            "luxury_porter_daily_npr",
            "permit_flat_cost_npr",
            "permit_base_days",
            "permit_base_cost_npr",
            "permit_extra_day_cost_npr",
            "peak_season_multiplier",
            "shoulder_season_multiplier",
            "monsoon_season_multiplier",
            "winter_season_multiplier",
            "contingency_rate_percent",
            "verification_status",
            "last_verified_at",
            "public_notes",
            "internal_notes",
        )
        widgets = {
            "public_notes": forms.Textarea(attrs={"rows": 3}),
            "internal_notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["sources"].initial = self.instance.sources.all()

    def save(self, commit: bool = True) -> DestinationBudgetProfile:
        profile = super().save(commit=commit)
        if commit:
            profile.sources.set(self.cleaned_data["sources"])
        else:
            self._pending_sources = self.cleaned_data["sources"]
        return profile

    def save_m2m(self) -> None:
        super().save_m2m()
        pending_sources = getattr(self, "_pending_sources", None)
        if pending_sources is not None:
            self.instance.sources.set(pending_sources)


class BudgetPlannerForm(forms.Form):
    destination = forms.ModelChoiceField(
        queryset=Destination.objects.none(),
        to_field_name="slug",
        empty_label=None,
        widget=forms.Select(attrs={"class": FORM_CONTROL_CLASS}),
    )
    days = forms.IntegerField(
        min_value=1,
        max_value=365,
        initial=7,
        widget=forms.NumberInput(attrs={"class": FORM_CONTROL_CLASS}),
    )
    style = forms.ChoiceField(
        choices=TravelStyle.choices,
        initial=TravelStyle.STANDARD,
        widget=forms.Select(attrs={"class": FORM_CONTROL_CLASS}),
    )
    accommodation = forms.ModelChoiceField(
        queryset=Accommodation.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": FORM_CONTROL_CLASS}),
    )
    transport = forms.ModelChoiceField(
        queryset=TransportOption.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": FORM_CONTROL_CLASS}),
    )
    travelers_count = forms.IntegerField(
        min_value=1,
        max_value=20,
        initial=1,
        widget=forms.NumberInput(attrs={"class": FORM_CONTROL_CLASS}),
    )
    travel_month = forms.TypedChoiceField(
        choices=MONTH_CHOICES,
        coerce=int,
        required=False,
        widget=forms.Select(attrs={"class": FORM_CONTROL_CLASS}),
    )
    include_guide_porter = forms.BooleanField(
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )
    planned_start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": FORM_CONTROL_CLASS, "type": "date"}),
    )
    title = forms.CharField(
        required=False,
        max_length=180,
        widget=forms.TextInput(
            attrs={"class": FORM_CONTROL_CLASS, "placeholder": "Optional trip title"}
        ),
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": FORM_CONTROL_CLASS,
                "rows": 3,
                "placeholder": "Optional notes for this trip plan",
            }
        ),
    )

    def __init__(self, *args, destinations=None, selected_destination=None, **kwargs) -> None:
        super().__init__(*args, **kwargs)

        destination_queryset = destinations if destinations is not None else Destination.objects.order_by("name")
        self.fields["destination"].queryset = destination_queryset

        if selected_destination is None:
            selected_destination = destination_queryset.first()

        if selected_destination is not None:
            self.fields["accommodation"].queryset = selected_destination.accommodations.filter(
                verification_status=VerificationStatus.APPROVED
            )
            self.fields["transport"].queryset = selected_destination.transport_options.filter(
                is_active=True,
                verification_status=VerificationStatus.APPROVED,
            )
            if not self.is_bound:
                self.initial.setdefault("destination", selected_destination.slug)
                self.initial.setdefault("travelers_count", 1)
                self.initial.setdefault("travel_month", timezone.localdate().month)
                category = (selected_destination.category or "").strip().lower()
                if category in {"trekking", "adventure"}:
                    self.initial.setdefault("include_guide_porter", True)
        else:
            self.fields["accommodation"].queryset = Accommodation.objects.none()
            self.fields["transport"].queryset = TransportOption.objects.none()
            if not self.is_bound:
                self.initial.setdefault("travel_month", timezone.localdate().month)

    def clean(self):
        cleaned = super().clean()
        destination = cleaned.get("destination")
        accommodation = cleaned.get("accommodation")
        transport = cleaned.get("transport")

        if destination and accommodation and accommodation.destination_id != destination.id:
            self.add_error("accommodation", "Choose an accommodation for the selected destination.")

        if destination and transport and transport.destination_id != destination.id:
            self.add_error("transport", "Choose a transport option for the selected destination.")

        return cleaned


class RoutePlannerForm(forms.Form):
    origin = forms.CharField(
        max_length=120,
        initial="Kathmandu",
        widget=forms.TextInput(
            attrs={
                "class": FORM_CONTROL_CLASS,
                "placeholder": "e.g. Kathmandu",
                "list": "route-location-suggestions",
                "autocomplete": "off",
            }
        ),
    )
    destination = forms.CharField(
        max_length=120,
        initial="Pokhara",
        widget=forms.TextInput(
            attrs={
                "class": FORM_CONTROL_CLASS,
                "placeholder": "e.g. Pokhara",
                "list": "route-location-suggestions",
                "autocomplete": "off",
            }
        ),
    )

    def clean(self):
        cleaned = super().clean()
        origin = (cleaned.get("origin") or "").strip()
        destination = (cleaned.get("destination") or "").strip()
        if origin and destination and origin.lower() == destination.lower():
            self.add_error("destination", "Choose a destination different from the origin.")
        return cleaned


class WeatherLookupForm(forms.Form):
    city = forms.CharField(
        max_length=120,
        initial="Kathmandu",
        widget=forms.TextInput(
            attrs={
                "class": f"{FORM_CONTROL_CLASS} weather-search-input",
                "placeholder": "Search a location in Nepal",
                "list": "weather-locations",
            }
        ),
    )
