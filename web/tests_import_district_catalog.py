from django.test import TestCase

from web.management.commands.import_district_catalog import Command
from web.models import Destination


class ImportDistrictCatalogCommandTests(TestCase):
    def setUp(self) -> None:
        self.command = Command()

    def test_destination_filter_rejects_generic_water_source(self) -> None:
        self.assertFalse(
            self.command._is_valid_destination_candidate(
                "Kaule Muhan",
                {"natural": "spring"},
            )
        )

    def test_destination_filter_accepts_real_viewpoint(self) -> None:
        self.assertTrue(
            self.command._is_valid_destination_candidate(
                "Sarangkot Viewpoint",
                {"tourism": "viewpoint"},
            )
        )

    def test_stay_filter_rejects_non_tourist_hostel(self) -> None:
        self.assertFalse(
            self.command._is_valid_stay_candidate(
                "Aadhya Girls Hostel",
                {"tourism": "hostel"},
            )
        )

    def test_stay_filter_rejects_misspelled_girls_hostel(self) -> None:
        self.assertFalse(
            self.command._is_valid_stay_candidate(
                "Peaceful girlls hostel",
                {"tourism": "hostel"},
            )
        )

    def test_stay_filter_accepts_relevant_guest_house(self) -> None:
        self.assertTrue(
            self.command._is_valid_stay_candidate(
                "Danfe Guest House",
                {"tourism": "guest_house"},
            )
        )

    def test_destination_images_are_not_all_the_same(self) -> None:
        images = {
            self.command._image_for_destination(name, "Spiritual", "Kathmandu")
            for name in ["Boudhanath", "Swayambhunath", "Pashupatinath", "Guhyeshwari", "Bishnudwar"]
        }
        self.assertGreater(len(images), 1)

    def test_stay_matches_nearest_relevant_destination(self) -> None:
        sarangkot, _ = Destination.objects.update_or_create(
            slug="sarangkot",
            defaults={
                "name": "Sarangkot Viewpoint",
                "province": "Gandaki",
                "district": "Kaski",
                "latitude": 28.245,
                "longitude": 83.946,
                "category": "Leisure",
                "summary": "Hilltop viewpoint near Pokhara.",
                "image_url": "https://example.com/sarangkot.jpg",
                "elevation_m": 1600,
                "typical_duration": "Half day to 1 day",
                "best_time_text": "Year-round",
                "difficulty": "Easy",
                "top_highlights_text": "Sunrise|Paragliding|Mountain views",
                "permit_info": "No special permit required.",
                "estimated_daily_cost_npr": "NPR 2,000-5,500.",
                "access_info": "Road access from Pokhara.",
                "stay_info": "Nearby stays available.",
            },
        )
        Destination.objects.update_or_create(
            slug="pokhara-lakeside",
            defaults={
                "name": "Pokhara Lakeside",
                "province": "Gandaki",
                "district": "Kaski",
                "latitude": 28.209,
                "longitude": 83.959,
                "category": "Leisure",
                "summary": "Lakeside leisure district.",
                "image_url": "https://example.com/pokhara.jpg",
                "elevation_m": 822,
                "typical_duration": "1-3 days",
                "best_time_text": "Year-round",
                "difficulty": "Easy",
                "top_highlights_text": "Lake|Cafes|Boating",
                "permit_info": "No special permit required.",
                "estimated_daily_cost_npr": "NPR 2,000-5,500.",
                "access_info": "Road access from Pokhara.",
                "stay_info": "Nearby stays available.",
            },
        )

        match = self.command._match_destination_for_stay(
            name="Sarangkot Base Camp",
            lat=28.2445,
            lon=83.9458,
            tags={"tourism": "camp_site"},
            destinations=list(Destination.objects.filter(district="Kaski")),
        )

        self.assertEqual(match, sarangkot)
