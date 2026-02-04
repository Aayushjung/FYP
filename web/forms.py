from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from .models import ContactMessage, TravelStyle, UserProfile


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
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Your name"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "placeholder": "your@email.com"}),
            "subject": forms.TextInput(attrs={"class": "form-control", "placeholder": "Trip planning support"}),
            "message": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "placeholder": "Tell us what you need help with.",
                    "rows": 5,
                }
            ),
        }
