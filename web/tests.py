import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.template.loader import get_template
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .ai_planner import _extract_gemini_response_text
from .catalog_seed import CATALOG_DESTINATIONS, SOURCE_SEED
from .models import (
    Accommodation,
    BudgetSource,
    BudgetEstimate,
    ContactMessage,
    DataSourceType,
    Destination,
    DestinationBudgetProfile,
    RouteSearch,
    TransportOption,
    TravelStyle,
    TripPlan,
    TripPlanStatus,
    VerificationStatus,
    WeatherLookup,
)


def _approve_destination_for_public_catalog(destination: Destination) -> None:
    profile, _ = DestinationBudgetProfile.objects.update_or_create(
        destination=destination,
        defaults={
            "summary": f"Approved planning profile for {destination.name}.",
            "budget_daily_cost_npr": 2500,
            "standard_daily_cost_npr": 4500,
            "luxury_daily_cost_npr": 8500,
            "public_notes": "Reviewed for public destination browsing.",
            "verification_status": VerificationStatus.APPROVED,
            "approved_at": timezone.now(),
            "last_verified_at": timezone.localdate(),
        },
    )
    source, _ = BudgetSource.objects.update_or_create(
        title=f"Official guide for {destination.name}",
        defaults={
            "provider_name": "Nepal Tourism Board",
            "source_type": DataSourceType.OFFICIAL,
            "source_url": f"https://example.com/official/{destination.slug}",
            "captured_on": timezone.localdate(),
            "currency_code": "NPR",
            "citation": "Test-only official source record for public catalog coverage.",
            "notes": "Ensures public catalog tests reflect the official-source filter.",
            "is_active": True,
        },
    )
    profile.sources.add(source)


class CatalogSeedTests(TestCase):
    def test_official_catalog_additions_are_registered(self) -> None:
        seeded_slugs = {row["slug"] for row in CATALOG_DESTINATIONS}

        self.assertIn("pashupatinath-temple", seeded_slugs)
        self.assertIn("changu-narayan-temple", seeded_slugs)
        self.assertIn("sagarmatha-national-park", seeded_slugs)
        self.assertIn("ntb_pashupatinath_destination", SOURCE_SEED)
        self.assertIn("ntb_sagarmatha_destination", SOURCE_SEED)


class TemplateLoadingTests(TestCase):
    def test_landing_template_is_discoverable(self) -> None:
        template = get_template("web/landing.html")
        self.assertTrue(template.origin is not None)
        self.assertTrue(str(template.origin.name).endswith("landing.html"))

    def test_legacy_template_name_is_still_discoverable(self) -> None:
        template = get_template("landing.html")
        self.assertTrue(template.origin is not None)
        self.assertTrue(str(template.origin.name).endswith("templates\\landing.html"))


class ServiceCachingTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def tearDown(self) -> None:
        cache.clear()

    @patch("web.services._fetch_json")
    def test_route_plan_uses_cached_result_on_repeat_lookup(self, mock_fetch_json) -> None:
        mock_fetch_json.return_value = {
            "routes": [
                {
                    "duration": 15240,
                    "distance": 205300,
                    "geometry": {
                        "coordinates": [
                            [85.3240, 27.7172],
                            [83.9856, 28.2096],
                        ]
                    },
                }
            ]
        }

        first_result = services.get_route_plan("Kathmandu", "Pokhara")
        first_result["duration_label"] = "changed"
        second_result = services.get_route_plan("Kathmandu", "Pokhara")

        self.assertEqual(mock_fetch_json.call_count, 1)
        self.assertEqual(second_result["distance_km"], 205.3)
        self.assertNotEqual(second_result["duration_label"], "changed")

    @patch("web.services._fetch_json")
    def test_weather_snapshot_uses_cached_result_on_repeat_lookup(self, mock_fetch_json) -> None:
        mock_fetch_json.return_value = {
            "current": {
                "temperature_2m": 24.2,
                "relative_humidity_2m": 57,
                "weather_code": 2,
                "wind_speed_10m": 7.3,
            },
            "daily": {
                "time": ["2026-04-06", "2026-04-07", "2026-04-08", "2026-04-09", "2026-04-10"],
                "weather_code": [2, 3, 61, 0, 2],
                "temperature_2m_max": [24, 23, 21, 25, 24],
            },
        }

        first_result = services.get_weather_snapshot("Pokhara")
        first_result["forecast"][0]["temp"] = 99
        second_result = services.get_weather_snapshot("Pokhara")

        self.assertEqual(mock_fetch_json.call_count, 1)
        self.assertEqual(second_result["source"], "Open-Meteo")
        self.assertEqual(second_result["forecast"][0]["temp"], 24)

    @patch("web.services._fetch_json")
    def test_weather_snapshot_fast_mode_uses_fallback_without_live_fetch(self, mock_fetch_json) -> None:
        result = services.get_weather_snapshot("Pokhara Lakeside", allow_live=False)

        self.assertEqual(mock_fetch_json.call_count, 0)
        self.assertEqual(result["location_name"], "Pokhara Lakeside")
        self.assertEqual(result["source"], "Local fallback")

    @patch("web.services._fetch_json")
    def test_live_route_plan_uses_cached_result_on_repeat_lookup(self, mock_fetch_json) -> None:
        mock_fetch_json.return_value = {
            "routes": [
                {
                    "duration": 9600,
                    "distance": 112400,
                    "geometry": {
                        "coordinates": [
                            [85.3240, 27.7172],
                            [83.9856, 28.2096],
                        ]
                    },
                }
            ]
        }

        first_result = services.get_route_plan_from_coordinates(27.7172, 85.3240, "Pokhara")
        first_result["source"] = "changed"
        second_result = services.get_route_plan_from_coordinates(27.7172, 85.3240, "Pokhara")

        self.assertEqual(mock_fetch_json.call_count, 1)
        self.assertEqual(second_result["distance_km"], 112.4)
        self.assertNotEqual(second_result["source"], "changed")


class RouteSmokeTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        destination, _ = Destination.objects.update_or_create(
            slug="everest-base-camp",
            defaults={
                "name": "Everest Base Camp",
                "province": "Koshi",
                "district": "Solukhumbu",
                "latitude": 28.0026,
                "longitude": 86.8528,
                "category": "Trekking",
                "summary": "Classic high-altitude trek to the foot of Everest.",
                "image_url": "https://example.com/everest.jpg",
                "elevation_m": 5364,
                "typical_duration": "12-14 days",
                "best_time_text": "Mar-May | Oct-Nov",
                "difficulty": "Challenging",
                "top_highlights_text": "Namche | Kala Patthar | Sherpa culture",
                "permit_info": "National park and local permits required.",
                "estimated_daily_cost_npr": "4500-9000",
                "access_info": "Flight to Lukla followed by multi-day trek.",
                "stay_info": "Tea houses available along the trekking trail.",
            },
        )
        _approve_destination_for_public_catalog(destination)

    def test_public_pages_render(self) -> None:
        public_urls = [
            reverse("landing"),
            reverse("signup"),
            reverse("login"),
        ]

        for url in public_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_dashboard_redirects_when_logged_out(self) -> None:
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_destination_pages_are_public(self) -> None:
        public_destination_urls = [
            reverse("destinations"),
            reverse("destination_detail", kwargs={"slug": "everest-base-camp"}),
            reverse("accommodations"),
        ]

        for url in public_destination_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_destinations_hide_unapproved_import_style_rows(self) -> None:
        Destination.objects.create(
            slug="dang-way-899088121",
            name=".",
            province="Lumbini",
            district="Dang",
            latitude=28.0,
            longitude=82.0,
            category="Nature",
            summary=". is an imported nature point of interest in Dang, Lumbini, sourced from OpenStreetMap district coverage.",
            image_url="https://example.com/imported.jpg",
            elevation_m=200,
            typical_duration="1-2 days",
            best_time_text="October-April|March-May",
            difficulty="Easy to Moderate",
            top_highlights_text="Imported OpenStreetMap listing for Dang|Primary type: wood",
            permit_info="Confirm locally.",
            estimated_daily_cost_npr="NPR 2,500-6,500.",
            access_info="Confirm locally.",
            stay_info="Confirm locally.",
        )

        response = self.client.get(reverse("destinations"))

        self.assertEqual(response.status_code, 200)
        destination_names = [destination.name for destination in response.context["destinations"]]
        self.assertIn("Everest Base Camp", destination_names)
        self.assertNotIn(".", destination_names)

    def test_destinations_hide_approved_rows_with_unsplash_images(self) -> None:
        destination = Destination.objects.create(
            slug="legacy-unsplash-destination",
            name="Legacy Unsplash Destination",
            province="Bagmati",
            district="Kathmandu",
            latitude=27.7,
            longitude=85.3,
            category="Heritage",
            summary="Legacy destination that still has a stock image instead of an official destination image.",
            image_url="https://images.unsplash.com/photo-1544735716-392fe2489ffa?q=80&w=1200",
            elevation_m=1400,
            typical_duration="1 day",
            best_time_text="Year-round",
            difficulty="Easy",
            top_highlights_text="Legacy highlight|Stock image issue|Needs refresh",
            permit_info="Confirm locally.",
            estimated_daily_cost_npr="NPR 2,000-4,000.",
            access_info="Reachable from Kathmandu.",
            stay_info="Use nearby city stays.",
        )
        _approve_destination_for_public_catalog(destination)

        response = self.client.get(reverse("destinations"))

        self.assertEqual(response.status_code, 200)
        destination_names = [item.name for item in response.context["destinations"]]
        self.assertNotIn("Legacy Unsplash Destination", destination_names)

    def test_unapproved_destination_detail_is_not_public(self) -> None:
        Destination.objects.create(
            slug="raw-imported-place",
            name="Raw imported place",
            province="Lumbini",
            district="Dang",
            latitude=28.0,
            longitude=82.0,
            category="Nature",
            summary="Imported OpenStreetMap listing for raw coverage.",
            image_url="https://example.com/imported.jpg",
            elevation_m=200,
            typical_duration="1-2 days",
            best_time_text="October-April|March-May",
            difficulty="Easy to Moderate",
            top_highlights_text="Imported OpenStreetMap listing for Dang|Primary type: wood",
            permit_info="Confirm locally.",
            estimated_daily_cost_npr="NPR 2,500-6,500.",
            access_info="Confirm locally.",
            stay_info="Confirm locally.",
        )

        response = self.client.get(reverse("destination_detail", kwargs={"slug": "raw-imported-place"}))

        self.assertEqual(response.status_code, 404)

    def test_guest_user_pages_redirect_to_login(self) -> None:
        protected_urls = [
            reverse("budget"),
            reverse("route"),
            reverse("weather"),
            reverse("contact"),
            reverse("history"),
        ]

        for url in protected_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("login"), response.url)

    def test_dashboard_renders_for_authenticated_user(self) -> None:
        user = User.objects.create_user(username="test@example.com", password="very-strong-pass")
        user.profile.travel_style = TravelStyle.STANDARD
        user.profile.save()
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Saved Trip Plans")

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

    def test_authenticated_user_can_still_open_login_page(self) -> None:
        user = User.objects.create_user(username="returning@example.com", password="very-strong-pass")
        self.client.force_login(user)

        response = self.client.get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Welcome back")


class AIPlannerTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.pokhara, _ = Destination.objects.update_or_create(
            slug="pokhara-lakeside",
            defaults={
                "name": "Pokhara Lakeside",
                "province": "Gandaki",
                "district": "Kaski",
                "latitude": 28.2096,
                "longitude": 83.9856,
                "category": "Leisure",
                "summary": "Relaxed lakeside stay with easy mountain access.",
                "image_url": "https://example.com/pokhara.jpg",
                "elevation_m": 822,
                "typical_duration": "2-5 days",
                "best_time_text": "September-May",
                "difficulty": "Easy",
                "top_highlights_text": "Phewa Lake | Cafes | Sarangkot",
                "permit_info": "No special permit required.",
                "estimated_daily_cost_npr": "2500-8000",
                "access_info": "Accessible by tourist bus and domestic flight.",
                "stay_info": "Hostels, hotels, and resorts are available around Lakeside.",
            },
        )
        cls.chitwan, _ = Destination.objects.update_or_create(
            slug="chitwan-sauraha",
            defaults={
                "name": "Sauraha, Chitwan",
                "province": "Bagmati",
                "district": "Chitwan",
                "latitude": 27.5773,
                "longitude": 84.4968,
                "category": "Wildlife",
                "summary": "Safari-focused destination with jungle and river activities.",
                "image_url": "https://example.com/chitwan.jpg",
                "elevation_m": 150,
                "typical_duration": "2-4 days",
                "best_time_text": "October-March|April",
                "difficulty": "Easy",
                "top_highlights_text": "Safari | Canoe ride | Tharu culture",
                "permit_info": "Park fees may apply.",
                "estimated_daily_cost_npr": "3000-9000",
                "access_info": "Reachable by road from Kathmandu and Pokhara.",
                "stay_info": "Jungle lodges and guesthouses are available.",
            },
        )
        cls.everest, _ = Destination.objects.update_or_create(
            slug="everest-base-camp",
            defaults={
                "name": "Everest Base Camp",
                "province": "Koshi",
                "district": "Solukhumbu",
                "latitude": 28.0026,
                "longitude": 86.8528,
                "category": "Trekking",
                "summary": "Classic high-altitude trek to the foot of Everest.",
                "image_url": "https://example.com/everest.jpg",
                "elevation_m": 5364,
                "typical_duration": "12-14 days",
                "best_time_text": "March-May|October-November",
                "difficulty": "Challenging",
                "top_highlights_text": "Namche | Kala Patthar | Sherpa culture",
                "permit_info": "National park and local permits required.",
                "estimated_daily_cost_npr": "4500-9000",
                "access_info": "Flight to Lukla followed by multi-day trekking.",
                "stay_info": "Tea houses are available throughout the route.",
            },
        )
        for destination in (cls.pokhara, cls.chitwan, cls.everest):
            _approve_destination_for_public_catalog(destination)

        Accommodation.objects.update_or_create(
            destination=cls.pokhara,
            name="Phewa View Hostel",
            defaults={
                "accommodation_type": "Hostel",
                "area": "Lakeside",
                "nightly_cost_npr": 1800,
                "summary": "Budget stay near the lake.",
                "amenities_text": "WiFi | Hot shower | Breakfast",
                "booking_notes": "Walk-in and online booking available.",
                "verification_status": VerificationStatus.APPROVED,
            },
        )
        Accommodation.objects.update_or_create(
            destination=cls.chitwan,
            name="Jungle Edge Lodge",
            defaults={
                "accommodation_type": "Lodge",
                "area": "Sauraha",
                "nightly_cost_npr": 2600,
                "summary": "Wildlife lodge near the safari area.",
                "amenities_text": "Breakfast | Guide desk | Garden",
                "booking_notes": "Book safari packages ahead of time.",
                "verification_status": VerificationStatus.APPROVED,
            },
        )
        Accommodation.objects.update_or_create(
            destination=cls.everest,
            name="Namche Panorama Lodge",
            defaults={
                "accommodation_type": "Lodge",
                "area": "Namche",
                "nightly_cost_npr": 3200,
                "summary": "Comfortable mountain lodge on the route.",
                "amenities_text": "Meals | Hot water | Mountain view",
                "booking_notes": "Best booked in peak trekking months.",
                "verification_status": VerificationStatus.APPROVED,
            },
        )

        TransportOption.objects.update_or_create(
            destination=cls.pokhara,
            name="Tourist bus",
            defaults={
                "mode": "bus",
                "origin_label": "Kathmandu",
                "details": "Comfort tourist bus from Kathmandu to Pokhara.",
                "estimated_duration": "7-8 hours",
                "one_way_cost_npr": 1500,
                "best_for": TravelStyle.STANDARD,
                "booking_notes": "Morning departure recommended.",
                "verification_status": VerificationStatus.APPROVED,
                "is_active": True,
            },
        )
        TransportOption.objects.update_or_create(
            destination=cls.chitwan,
            name="Tourist bus",
            defaults={
                "mode": "bus",
                "origin_label": "Kathmandu",
                "details": "Direct tourist bus to Sauraha.",
                "estimated_duration": "6-7 hours",
                "one_way_cost_npr": 1200,
                "best_for": TravelStyle.STANDARD,
                "booking_notes": "Morning departure recommended.",
                "verification_status": VerificationStatus.APPROVED,
                "is_active": True,
            },
        )
        TransportOption.objects.update_or_create(
            destination=cls.everest,
            name="Lukla flight",
            defaults={
                "mode": "flight",
                "origin_label": "Kathmandu",
                "details": "Direct mountain flight from Kathmandu to Lukla.",
                "estimated_duration": "35 minutes",
                "one_way_cost_npr": 18000,
                "best_for": TravelStyle.BUDGET,
                "booking_notes": "Weather delays are common.",
                "verification_status": VerificationStatus.APPROVED,
                "is_active": True,
            },
        )

    def test_ai_planner_page_is_public(self) -> None:
        response = self.client.get(reverse("ai_planner"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Trip Planner Chat")

    def test_extract_gemini_response_text_strips_basic_markdown(self) -> None:
        text = _extract_gemini_response_text(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "**Pokhara Lakeside** is a strong fit."},
                                {"text": "\n\n`April` is a good travel window."},
                            ]
                        }
                    }
                ]
            }
        )

        self.assertEqual(text, "Pokhara Lakeside is a strong fit.\nApril is a good travel window.")

    @override_settings(GEMINI_API_KEY="", GEMINI_MODEL="gemini-2.5-flash")
    def test_ai_planner_chat_asks_for_missing_info_in_chat(self) -> None:
        response = self.client.post(
            reverse("ai_planner_chat"),
            data=json.dumps(
                {
                    "message": "I have 5 days and a budget of 30k rs.",
                    "conversation": [],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        payload = response.json()
        self.assertEqual(payload["assistant_mode"], "collection")
        self.assertTrue(payload["needs_more_info"])
        self.assertEqual(payload["summary"]["days"], 5)
        self.assertEqual(payload["summary"]["budget_npr"], 30000)
        self.assertEqual(len(payload["recommendations"]), 0)
        self.assertIn("which month or season", payload["answer"].lower())
        self.assertIn("preferred weather", payload["answer"].lower())

    @override_settings(GEMINI_API_KEY="", GEMINI_MODEL="gemini-2.5-flash")
    def test_ai_planner_chat_returns_ranked_destinations_after_follow_up(self) -> None:
        response = self.client.post(
            reverse("ai_planner_chat"),
            data=json.dumps(
                {
                    "message": "I want to travel in October and prefer mild weather for a calm trip.",
                    "conversation": [
                        {"role": "user", "content": "I have 5 days and a budget of 30000 rs."},
                        {
                            "role": "assistant",
                            "content": "Tell me which month or season you want to travel and your preferred weather.",
                        },
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        payload = response.json()
        self.assertEqual(payload["assistant_mode"], "built-in")
        self.assertFalse(payload["needs_more_info"])
        self.assertGreaterEqual(len(payload["recommendations"]), 1)
        recommendation_names = [item["name"] for item in payload["recommendations"]]
        self.assertIn("Pokhara Lakeside", recommendation_names)
        self.assertNotEqual(payload["recommendations"][0]["name"], "Everest Base Camp")
        self.assertIn("Pokhara Lakeside", payload["answer"])

    @override_settings(GEMINI_API_KEY="demo-key", GEMINI_MODEL="gemini-2.5-flash", TESTING=False)
    @patch("web.ai_planner._call_gemini_trip_planner")
    def test_ai_planner_chat_uses_gemini_for_collection_when_safe(self, mock_gemini_call) -> None:
        mock_gemini_call.return_value = (
            "I can help with that. Tell me how many days you have, your budget in NPR, "
            "which month or season you want to travel, and what weather you prefer."
        )

        response = self.client.post(
            reverse("ai_planner_chat"),
            data=json.dumps(
                {
                    "message": "What is your name?",
                    "conversation": [],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        payload = response.json()
        self.assertEqual(payload["assistant_mode"], "gemini")
        self.assertTrue(payload["needs_more_info"])
        self.assertEqual(payload["answer"], mock_gemini_call.return_value)
        self.assertEqual(payload["recommendations"], [])
        mock_gemini_call.assert_called_once()

    @override_settings(GEMINI_API_KEY="demo-key", GEMINI_MODEL="gemini-2.5-flash", TESTING=False)
    @patch("web.ai_planner._call_gemini_trip_planner")
    def test_ai_planner_chat_falls_back_when_collection_gemini_recommends_places(self, mock_gemini_call) -> None:
        mock_gemini_call.return_value = (
            "You should visit Pokhara for this trip. It is the best fit, and I recommend it."
        )

        response = self.client.post(
            reverse("ai_planner_chat"),
            data=json.dumps(
                {
                    "message": "mountain",
                    "conversation": [],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        payload = response.json()
        self.assertEqual(payload["assistant_mode"], "collection")
        self.assertTrue(payload["needs_more_info"])
        self.assertNotEqual(payload["answer"], mock_gemini_call.return_value)
        self.assertIn("how many days", payload["answer"].lower())
        mock_gemini_call.assert_called_once()

    @override_settings(GEMINI_API_KEY="", GEMINI_MODEL="gemini-2.5-flash")
    def test_ai_planner_chat_understands_short_follow_ups_and_nepali_months(self) -> None:
        response = self.client.post(
            reverse("ai_planner_chat"),
            data=json.dumps(
                {
                    "message": "baishakh",
                    "conversation": [
                        {"role": "user", "content": "mountain"},
                        {
                            "role": "assistant",
                            "content": "Tell me how many days, your budget in NPR, your travel month or season, and your preferred weather.",
                        },
                        {"role": "user", "content": "7"},
                        {
                            "role": "assistant",
                            "content": "Thanks. Now tell me your total budget in NPR, your preferred month or season, and what weather you like.",
                        },
                        {"role": "user", "content": "sunny"},
                        {
                            "role": "assistant",
                            "content": "Thanks. I still need your total budget in NPR and your preferred month or season.",
                        },
                        {"role": "user", "content": "200000"},
                        {
                            "role": "assistant",
                            "content": "Thanks. I just need your preferred month or season to travel.",
                        },
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        payload = response.json()
        self.assertFalse(payload["needs_more_info"])
        self.assertEqual(payload["assistant_mode"], "built-in")
        self.assertEqual(payload["summary"]["days"], 7)
        self.assertEqual(payload["summary"]["budget_npr"], 200000)
        self.assertEqual(payload["summary"]["travel_month"], 4)
        self.assertEqual(payload["summary"]["weather_preference"], "warm")
        self.assertGreaterEqual(len(payload["recommendations"]), 1)

    @override_settings(GEMINI_API_KEY="", GEMINI_MODEL="gemini-2.5-flash")
    def test_ai_planner_chat_parses_compact_irregular_format(self) -> None:
        response = self.client.post(
            reverse("ai_planner_chat"),
            data=json.dumps(
                {
                    "message": "mountain 7d 2pax budget40k baisakh sunny",
                    "conversation": [],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        payload = response.json()
        self.assertFalse(payload["needs_more_info"])
        self.assertEqual(payload["summary"]["days"], 7)
        self.assertEqual(payload["summary"]["budget_npr"], 40000)
        self.assertEqual(payload["summary"]["travelers_count"], 2)
        self.assertEqual(payload["summary"]["travel_month"], 4)
        self.assertEqual(payload["summary"]["weather_preference"], "warm")
        self.assertGreaterEqual(len(payload["recommendations"]), 1)

    @override_settings(GEMINI_API_KEY="demo-key", GEMINI_MODEL="gemini-2.5-flash", TESTING=False)
    @patch("web.ai_planner._call_gemini_trip_planner")
    def test_ai_planner_chat_keeps_recommendations_builtin_even_when_gemini_is_configured(self, mock_gemini_call) -> None:
        response = self.client.post(
            reverse("ai_planner_chat"),
            data=json.dumps(
                {
                    "message": "Suggest a relaxing trip for 4 days for 2 travelers in April with a budget of 40000 rs and mild weather.",
                    "conversation": [],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        payload = response.json()
        self.assertEqual(payload["assistant_mode"], "built-in")
        self.assertIn("Built-in trip planner", payload["assistant_label"])
        self.assertGreaterEqual(len(payload["recommendations"]), 1)
        self.assertTrue(payload["answer"])
        mock_gemini_call.assert_not_called()


class DestinationFlowTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="traveler@example.com", password="very-strong-pass")
        self.client.force_login(self.user)
        self.mustang, _ = Destination.objects.update_or_create(
            slug="upper-mustang-lo-manthang",
            defaults={
                "name": "Upper Mustang (Lo Manthang)",
                "province": "Gandaki",
                "district": "Mustang",
                "latitude": 28.9986,
                "longitude": 83.8473,
                "category": "Heritage",
                "summary": "Walled city and trans-Himalayan landscapes.",
                "image_url": "https://example.com/mustang.jpg",
                "elevation_m": 3840,
                "typical_duration": "7-10 days",
                "best_time_text": "May-Jun | Sep-Nov",
                "difficulty": "Moderate",
                "top_highlights_text": "Lo Manthang | Desert landscape | Monasteries",
                "permit_info": "Restricted area permit required.",
                "estimated_daily_cost_npr": "6500-9500",
                "access_info": "Road and jeep access from Pokhara via Jomsom.",
                "stay_info": "Tea houses and lodges available in the main settlements.",
            },
        )
        self.everest, _ = Destination.objects.update_or_create(
            slug="everest-base-camp",
            defaults={
                "name": "Everest Base Camp",
                "province": "Koshi",
                "district": "Solukhumbu",
                "latitude": 28.0026,
                "longitude": 86.8528,
                "category": "Trekking",
                "summary": "Classic high-altitude trek to the foot of Everest.",
                "image_url": "https://example.com/everest.jpg",
                "elevation_m": 5364,
                "typical_duration": "12-14 days",
                "best_time_text": "Mar-May | Oct-Nov",
                "difficulty": "Challenging",
                "top_highlights_text": "Namche | Kala Patthar | Sherpa culture",
                "permit_info": "National park and local permits required.",
                "estimated_daily_cost_npr": "4500-9000",
                "access_info": "Flight to Lukla followed by multi-day trek.",
                "stay_info": "Tea houses available along the trekking trail.",
            },
        )
        self.pokhara, _ = Destination.objects.update_or_create(
            slug="pokhara-lakeside",
            defaults={
                "name": "Pokhara Lakeside",
                "province": "Gandaki",
                "district": "Kaski",
                "latitude": 28.2096,
                "longitude": 83.9856,
                "category": "Leisure",
                "summary": "Relaxed lakeside stay with easy mountain access.",
                "image_url": "https://example.com/pokhara.jpg",
                "elevation_m": 822,
                "typical_duration": "2-4 days",
                "best_time_text": "Sep-Nov | Feb-Apr",
                "difficulty": "Easy",
                "top_highlights_text": "Phewa Lake | Sarangkot | Cafes",
                "permit_info": "No special permit required.",
                "estimated_daily_cost_npr": "3000-6000",
                "access_info": "Accessible by road and domestic flight.",
                "stay_info": "Wide range of hostels, hotels, and resorts.",
            },
        )
        for destination in (self.mustang, self.everest, self.pokhara):
            _approve_destination_for_public_catalog(destination)
        Accommodation.objects.create(
            destination=self.pokhara,
            name="Phewa View Hostel",
            accommodation_type="Hostel",
            area="Lakeside",
            nightly_cost_npr=1800,
            summary="Budget stay near the lake.",
            amenities_text="WiFi | Hot shower | Breakfast",
            booking_notes="Walk-in and online booking available.",
            verification_status=VerificationStatus.APPROVED,
        )
        Accommodation.objects.create(
            destination=self.everest,
            name="Namche Panorama Lodge",
            accommodation_type="Lodge",
            area="Namche",
            nightly_cost_npr=3200,
            summary="Comfortable mountain lodge on the EBC route.",
            amenities_text="Meals | Hot water | Mountain view",
            booking_notes="Best booked in peak trekking season.",
            verification_status=VerificationStatus.APPROVED,
        )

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
        self.everest, _ = Destination.objects.update_or_create(
            slug="everest-base-camp",
            defaults={
                "name": "Everest Base Camp",
                "province": "Koshi",
                "district": "Solukhumbu",
                "latitude": 28.0026,
                "longitude": 86.8528,
                "category": "Trekking",
                "summary": "Classic high-altitude trek to the foot of Everest.",
                "image_url": "https://example.com/everest.jpg",
                "elevation_m": 5364,
                "typical_duration": "12-14 days",
                "best_time_text": "Mar-May | Oct-Nov",
                "difficulty": "Challenging",
                "top_highlights_text": "Namche | Kala Patthar | Sherpa culture",
                "permit_info": "National park and local permits required.",
                "estimated_daily_cost_npr": "4500-9000",
                "access_info": "Flight to Lukla followed by multi-day trek.",
                "stay_info": "Tea houses available along the trekking trail.",
            },
        )
        self.pokhara, _ = Destination.objects.update_or_create(
            slug="pokhara-lakeside",
            defaults={
                "name": "Pokhara Lakeside",
                "province": "Gandaki",
                "district": "Kaski",
                "latitude": 28.2096,
                "longitude": 83.9856,
                "category": "Leisure",
                "summary": "Relaxed lakeside stay with easy mountain access.",
                "image_url": "https://example.com/pokhara.jpg",
                "elevation_m": 822,
                "typical_duration": "2-4 days",
                "best_time_text": "Sep-Nov | Feb-Apr",
                "difficulty": "Easy",
                "top_highlights_text": "Phewa Lake | Sarangkot | Cafes",
                "permit_info": "No special permit required.",
                "estimated_daily_cost_npr": "3000-6000",
                "access_info": "Accessible by road and domestic flight.",
                "stay_info": "Wide range of hostels, hotels, and resorts.",
            },
        )
        for destination in (self.everest, self.pokhara):
            _approve_destination_for_public_catalog(destination)
        Accommodation.objects.update_or_create(
            destination=self.everest,
            name="Namche Panorama Lodge",
            defaults={
                "accommodation_type": "Lodge",
                "area": "Namche",
                "nightly_cost_npr": 3200,
                "summary": "Comfortable mountain lodge on the EBC route.",
                "amenities_text": "Meals | Hot water | Mountain view",
                "booking_notes": "Best booked in peak trekking season.",
                "verification_status": VerificationStatus.APPROVED,
            },
        )
        Accommodation.objects.update_or_create(
            destination=self.pokhara,
            name="Phewa View Hostel",
            defaults={
                "accommodation_type": "Hostel",
                "area": "Lakeside",
                "nightly_cost_npr": 1800,
                "summary": "Budget stay near the lake.",
                "amenities_text": "WiFi | Hot shower | Breakfast",
                "booking_notes": "Walk-in and online booking available.",
                "verification_status": VerificationStatus.APPROVED,
            },
        )
        TransportOption.objects.update_or_create(
            destination=self.everest,
            name="Lukla flight",
            defaults={
                "mode": "flight",
                "origin_label": "Kathmandu",
                "details": "Direct mountain flight from Kathmandu to Lukla.",
                "estimated_duration": "35 minutes",
                "one_way_cost_npr": 18000,
                "best_for": TravelStyle.BUDGET,
                "booking_notes": "Weather delays are common.",
                "verification_status": VerificationStatus.APPROVED,
                "is_active": True,
            },
        )
        TransportOption.objects.update_or_create(
            destination=self.pokhara,
            name="Tourist bus",
            defaults={
                "mode": "bus",
                "origin_label": "Kathmandu",
                "details": "Comfort tourist bus from Kathmandu to Pokhara.",
                "estimated_duration": "7-8 hours",
                "one_way_cost_npr": 1500,
                "best_for": TravelStyle.STANDARD,
                "booking_notes": "Morning departure recommended.",
                "verification_status": VerificationStatus.APPROVED,
                "is_active": True,
            },
        )

    def test_budget_preview_does_not_save_for_authenticated_user(self) -> None:
        stay = Accommodation.objects.filter(destination__slug="everest-base-camp").first()
        transport = TransportOption.objects.filter(destination__slug="everest-base-camp").first()
        response = self.client.get(
            reverse("budget"),
            {
                "destination": "everest-base-camp",
                "days": 5,
                "style": TravelStyle.BUDGET,
                "travelers_count": 1,
                "accommodation": stay.id if stay else "",
                "transport": transport.id if transport else "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(BudgetEstimate.objects.count(), 0)
        self.assertContains(response, "Everest Base Camp")

    def test_budget_page_surfaces_evidence_sections(self) -> None:
        response = self.client.get(reverse("budget"), {"destination": "everest-base-camp"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Evidence behind this estimate")
        self.assertContains(response, "Verified budget breakdown")

    def test_budget_estimate_is_saved_for_authenticated_user(self) -> None:
        stay = Accommodation.objects.filter(destination__slug="everest-base-camp").first()
        transport = TransportOption.objects.filter(destination__slug="everest-base-camp").first()
        response = self.client.post(
            reverse("budget"),
            {
                "destination": "everest-base-camp",
                "days": 5,
                "style": TravelStyle.BUDGET,
                "travelers_count": 1,
                "accommodation": stay.id if stay else "",
                "transport": transport.id if transport else "",
                "intent": "save_estimate",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("history"))
        self.assertEqual(BudgetEstimate.objects.count(), 1)
        estimate = BudgetEstimate.objects.get()
        self.assertGreater(estimate.accommodation_cost_npr, 0)
        self.assertGreater(estimate.food_misc_cost_npr, 0)
        self.assertGreater(estimate.transport_cost_npr, 0)

    def test_trip_plan_is_saved_from_budget_page(self) -> None:
        stay = Accommodation.objects.filter(destination__slug="pokhara-lakeside").first()
        transport = TransportOption.objects.filter(destination__slug="pokhara-lakeside", best_for=TravelStyle.STANDARD).first()
        response = self.client.post(
            reverse("budget"),
            {
                "destination": "pokhara-lakeside",
                "days": 3,
                "style": TravelStyle.STANDARD,
                "travelers_count": 2,
                "accommodation": stay.id if stay else "",
                "transport": transport.id if transport else "",
                "title": "Pokhara family break",
                "planned_start_date": "2026-04-10",
                "notes": "Need a quiet lakeside stay.",
                "intent": "save_trip",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("history"))
        self.assertEqual(TripPlan.objects.count(), 1)
        trip_plan = TripPlan.objects.get()
        self.assertEqual(trip_plan.title, "Pokhara family break")
        self.assertEqual(trip_plan.travelers_count, 2)
        self.assertGreater(trip_plan.estimated_total_npr, 0)

    def test_route_preview_does_not_save(self) -> None:
        response = self.client.get(reverse("route"), {"origin": "Kathmandu", "destination": "Pokhara"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(RouteSearch.objects.count(), 0)

    def test_route_search_is_saved_for_authenticated_user(self) -> None:
        response = self.client.post(reverse("route"), {"origin": "Kathmandu", "destination": "Pokhara"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("history"))
        self.assertEqual(RouteSearch.objects.count(), 1)
        route_search = RouteSearch.objects.get()
        self.assertIsNotNone(route_search.distance_km)
        self.assertIsNotNone(route_search.duration_minutes)

    def test_route_live_data_endpoint_returns_json(self) -> None:
        response = self.client.get(
            reverse("route_live_data"),
            {
                "destination": "Pokhara",
                "origin_lat": "27.7172",
                "origin_lng": "85.3240",
                "origin_label": "Current location",
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("route_plan", payload)
        self.assertEqual(payload["route_plan"]["destination"]["name"], "Pokhara")

    def test_weather_preview_does_not_save(self) -> None:
        response = self.client.get(reverse("weather"), {"city": "Pokhara"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WeatherLookup.objects.count(), 0)

    def test_weather_lookup_is_saved_for_authenticated_user(self) -> None:
        response = self.client.post(reverse("weather"), {"city": "Pokhara"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("history"))
        self.assertEqual(WeatherLookup.objects.count(), 1)
        lookup = WeatherLookup.objects.get()
        self.assertEqual(lookup.city, "Pokhara")
        self.assertTrue(bool(lookup.condition))

    def test_history_page_shows_saved_trip_activity(self) -> None:
        stay = Accommodation.objects.filter(destination__slug="pokhara-lakeside").first()
        transport = TransportOption.objects.filter(destination__slug="pokhara-lakeside").first()
        self.client.post(
            reverse("budget"),
            {
                "destination": "pokhara-lakeside",
                "days": 3,
                "style": TravelStyle.STANDARD,
                "travelers_count": 1,
                "accommodation": stay.id if stay else "",
                "transport": transport.id if transport else "",
                "title": "Pokhara test trip",
                "intent": "save_trip",
            },
        )
        self.client.post(reverse("route"), {"origin": "Kathmandu", "destination": "Pokhara"})
        self.client.post(reverse("weather"), {"city": "Pokhara"})

        response = self.client.get(reverse("history"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Trip Plans")
        self.assertContains(response, "Pokhara")


class ContactFlowTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(username="traveler@example.com", password="very-strong-pass")
        self.client.force_login(self.user)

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


class AdminPortalTests(TestCase):
    def setUp(self) -> None:
        self.staff_user = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="very-strong-pass",
            is_staff=True,
        )
        self.traveler = User.objects.create_user(
            username="traveler@example.com",
            email="traveler@example.com",
            password="very-strong-pass",
        )

    def test_logged_out_user_is_redirected_to_admin_login(self) -> None:
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_non_staff_user_cannot_open_admin_dashboard(self) -> None:
        self.client.force_login(self.traveler)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("dashboard"))

    def test_normal_user_does_not_see_admin_link(self) -> None:
        self.client.force_login(self.traveler)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, reverse("admin_dashboard"))

    def test_legacy_admin_login_redirects_to_normal_login(self) -> None:
        response = self.client.get(reverse("admin_login"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_staff_user_can_open_admin_dashboard(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Website control room")
        self.assertContains(response, "Saved trips by tourists")

    def test_staff_user_can_open_budget_data_admin_page(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse("admin_budget_data"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Budget evidence and approval")

    def test_admin_user_login_redirects_to_admin_dashboard(self) -> None:
        response = self.client.post(
            reverse("login"),
            {
                "username": "admin@example.com",
                "password": "very-strong-pass",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("admin_dashboard"))

    def test_admin_user_is_redirected_away_from_public_pages(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("admin_dashboard"))

    def test_admin_logout_redirects_to_normal_login(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.post(reverse("admin_logout"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("login"))

    def test_admin_can_create_destination_from_portal(self) -> None:
        self.client.force_login(self.staff_user)
        starting_count = Destination.objects.count()
        response = self.client.post(
            reverse("admin_destinations"),
            {
                "slug": "janakpur-heritage-walk",
                "name": "Janakpur Heritage Walk",
                "province": "Madhesh",
                "district": "Dhanusha",
                "latitude": "26.7288",
                "longitude": "85.9250",
                "category": "Heritage",
                "summary": "A cultural city break around Janaki Temple and nearby heritage sites.",
                "image_url": "https://example.com/janakpur.jpg",
                "elevation_m": "74",
                "typical_duration": "2-3 days",
                "best_time_text": "Oct-Nov | Feb-Mar",
                "difficulty": "Easy",
                "top_highlights_text": "Janaki Temple | Mithila culture | Local markets",
                "permit_info": "No special permit required.",
                "estimated_daily_cost_npr": "3500-5500",
                "access_info": "Accessible by road, domestic flight, and rail connection from India border.",
                "stay_info": "Budget hotels and mid-range stays are available around the city center.",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("admin_destinations"))
        self.assertEqual(Destination.objects.count(), starting_count + 1)
        self.assertTrue(Destination.objects.filter(slug="janakpur-heritage-walk").exists())

    def test_admin_activity_filters_saved_trips_by_status(self) -> None:
        destination, _ = Destination.objects.update_or_create(
            slug="pokhara-lakeside",
            defaults={
                "name": "Pokhara Lakeside",
                "province": "Gandaki",
                "district": "Kaski",
                "latitude": 28.2096,
                "longitude": 83.9856,
                "category": "Leisure",
                "summary": "Relaxed lakeside stay with easy mountain access.",
                "image_url": "https://example.com/pokhara.jpg",
                "elevation_m": 822,
                "typical_duration": "2-4 days",
                "best_time_text": "Sep-Nov | Feb-Apr",
                "difficulty": "Easy",
                "top_highlights_text": "Phewa Lake | Sarangkot | Cafes",
                "permit_info": "No special permit required.",
                "estimated_daily_cost_npr": "3000-6000",
                "access_info": "Accessible by road and domestic flight.",
                "stay_info": "Wide range of hostels, hotels, and resorts.",
            },
        )
        TripPlan.objects.create(
            user=self.traveler,
            destination=destination,
            duration_days=4,
            travelers_count=2,
            travel_style=TravelStyle.STANDARD,
            status=TripPlanStatus.COMPLETED,
            estimated_total_npr=20000,
        )
        TripPlan.objects.create(
            user=self.traveler,
            destination=destination,
            duration_days=3,
            travelers_count=1,
            travel_style=TravelStyle.BUDGET,
            status=TripPlanStatus.PLANNED,
            estimated_total_npr=12000,
        )
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse("admin_activity"), {"status": TripPlanStatus.COMPLETED})
        self.assertEqual(response.status_code, 200)
        trip_titles = [trip.title for trip in response.context["trip_plans"]]
        self.assertEqual(len(trip_titles), 1)
        self.assertIn("Pokhara Lakeside trip", trip_titles[0])
