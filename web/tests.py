from django.contrib.auth.models import User
from django.template.loader import get_template
from django.test import TestCase
from django.urls import reverse

from .models import Accommodation, BudgetEstimate, ContactMessage, RouteSearch, TravelStyle, WeatherLookup


class TemplateLoadingTests(TestCase):
    def test_landing_template_is_discoverable(self) -> None:
        template = get_template("web/landing.html")
        self.assertTrue(template.origin is not None)
        self.assertTrue(str(template.origin.name).endswith("landing.html"))

    def test_legacy_template_name_is_still_discoverable(self) -> None:
        template = get_template("landing.html")
        self.assertTrue(template.origin is not None)
        self.assertTrue(str(template.origin.name).endswith("templates\\landing.html"))


class RouteSmokeTests(TestCase):
    def test_public_pages_render(self) -> None:
        public_urls = [
            reverse("landing"),
            reverse("signup"),
            reverse("login"),
            reverse("destinations"),
            reverse("accommodations"),
            reverse("budget"),
            reverse("route"),
            reverse("weather"),
            reverse("contact"),
        ]

        for url in public_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_dashboard_redirects_when_logged_out(self) -> None:
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_dashboard_renders_for_authenticated_user(self) -> None:
        user = User.objects.create_user(username="test@example.com", password="very-strong-pass")
        user.profile.travel_style = TravelStyle.STANDARD
        user.profile.save()
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Travel style")

    def test_signup_creates_profile_and_logs_user_in(self) -> None:
        response = self.client.post(
            reverse("signup"),
            {
                "full_name": "Aayush Jung Mahat",
                "email": "aayush@example.com",
                "travel_style": TravelStyle.BUDGET,
                "password1": "StrongPass123!",
                "password2": "StrongPass123!",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("dashboard"))

        user = User.objects.get(username="aayush@example.com")
        self.assertEqual(user.email, "aayush@example.com")
        self.assertEqual(user.profile.travel_style, TravelStyle.BUDGET)


class DestinationFlowTests(TestCase):
    def test_destination_detail_page_renders_known_destination(self) -> None:
        response = self.client.get(reverse("destination_detail", kwargs={"slug": "everest-base-camp"}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Everest Base Camp")

    def test_destination_detail_page_returns_404_for_unknown_slug(self) -> None:
        response = self.client.get(reverse("destination_detail", kwargs={"slug": "not-a-real-place"}))
        self.assertEqual(response.status_code, 404)

    def test_destinations_can_be_filtered_by_province_and_district(self) -> None:
        response = self.client.get(reverse("destinations"), {"province": "Gandaki", "district": "Mustang"})
        self.assertEqual(response.status_code, 200)

        destination_names = [destination.name for destination in response.context["destinations"]]
        self.assertIn("Upper Mustang (Lo Manthang)", destination_names)
        self.assertNotIn("Everest Base Camp", destination_names)

    def test_accommodation_page_can_be_filtered_by_destination(self) -> None:
        response = self.client.get(reverse("accommodations"), {"destination": "pokhara-lakeside"})
        self.assertEqual(response.status_code, 200)

        accommodation_names = [stay.name for stay in response.context["accommodations"]]
        self.assertIn("Phewa View Hostel", accommodation_names)
        self.assertNotIn("Namche Panorama Lodge", accommodation_names)


class FeaturePersistenceTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="traveler@example.com", password="very-strong-pass")
        self.client.force_login(self.user)

    def test_budget_estimate_is_saved_for_authenticated_user(self) -> None:
        stay = Accommodation.objects.filter(destination__slug="everest-base-camp").first()
        response = self.client.get(
            reverse("budget"),
            {
                "destination": "everest-base-camp",
                "days": 5,
                "style": TravelStyle.BUDGET,
                "accommodation": stay.id if stay else "",
                "transport": "budget-jeep-trek",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(BudgetEstimate.objects.count(), 1)
        self.assertContains(response, "Everest Base Camp")
        estimate = BudgetEstimate.objects.get()
        self.assertGreater(estimate.accommodation_cost_npr, 0)
        self.assertGreater(estimate.food_misc_cost_npr, 0)
        self.assertGreater(estimate.transport_cost_npr, 0)

    def test_route_search_is_saved_for_authenticated_user(self) -> None:
        response = self.client.get(reverse("route"), {"origin": "Kathmandu", "destination": "Pokhara"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(RouteSearch.objects.count(), 1)
        self.assertContains(response, "Kathmandu to Pokhara")
        route_search = RouteSearch.objects.get()
        self.assertIsNotNone(route_search.distance_km)
        self.assertIsNotNone(route_search.duration_minutes)

    def test_weather_lookup_is_saved_for_authenticated_user(self) -> None:
        response = self.client.get(reverse("weather"), {"city": "Pokhara"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WeatherLookup.objects.count(), 1)
        self.assertContains(response, "Pokhara")
        lookup = WeatherLookup.objects.get()
        self.assertEqual(lookup.city, "Pokhara")
        self.assertTrue(bool(lookup.condition))

    def test_history_page_shows_saved_trip_activity(self) -> None:
        self.client.get(reverse("budget"), {"destination": "pokhara-lakeside", "days": 3, "style": TravelStyle.STANDARD})
        self.client.get(reverse("route"), {"origin": "Kathmandu", "destination": "Pokhara"})
        self.client.get(reverse("weather"), {"city": "Pokhara"})

        response = self.client.get(reverse("history"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Trip History")
        self.assertContains(response, "Pokhara")


class ContactFlowTests(TestCase):
    def test_contact_message_is_saved(self) -> None:
        response = self.client.post(
            reverse("contact"),
            {
                "name": "Aayush Jung Mahat",
                "email": "aayush@example.com",
                "subject": "Need help planning Mustang",
                "message": "Please help me compare road access and weather timing.",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("contact"))
        self.assertEqual(ContactMessage.objects.count(), 1)
        self.assertEqual(ContactMessage.objects.get().subject, "Need help planning Mustang")
