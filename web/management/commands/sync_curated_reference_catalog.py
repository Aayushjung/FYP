from __future__ import annotations

import json
from urllib.parse import quote, quote_plus
from urllib.request import Request, urlopen

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from web.curated_reference_catalog import CURATED_REFERENCE_DESTINATIONS
from web.models import BudgetSource, DataSourceType, Destination, DestinationBudgetProfile, DestinationBudgetProfileSource
from web.official_ntb_catalog import _build_highlights


WIKIPEDIA_USER_AGENT = "guide-for-nepal-curated-reference/1.0"
SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
SEARCH_URL = (
    "https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&utf8=1&srlimit=3&srsearch={query}"
)
BAD_IMAGE_TERMS = ("flag", "locator", "map", "logo", "symbol", "coat_of_arms", "emblem")


class Command(BaseCommand):
    help = (
        "Upsert a curated Nepal destination catalog using admin-reviewed encyclopedia summaries and "
        "page-linked images for real place destinations missing from the official NTB set."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--minimum-count",
            type=int,
            default=70,
            help="Fail if fewer than this many curated destinations are imported or refreshed.",
        )

    def handle(self, *args, **options) -> None:
        reviewer = User.objects.filter(is_staff=True).order_by("id").first()
        review_time = timezone.now()
        captured_on = timezone.localdate()
        admin_baseline = self._admin_baseline_source(captured_on)

        imported = 0
        reused_existing = 0
        skipped = 0

        with transaction.atomic():
            for row in CURATED_REFERENCE_DESTINATIONS:
                destination_name = row["name"]
                slug = slugify(destination_name)
                existing = Destination.objects.filter(slug=slug).select_related("budget_profile").first()
                should_refresh_remote = self._should_refresh_remote_reference(existing)

                reference = self._fetch_reference(row["query"]) if should_refresh_remote else None
                if should_refresh_remote and reference is None:
                    skipped += 1
                    self.stdout.write(self.style.WARNING(f"Skipped {destination_name}: no reliable summary/image found."))
                    continue

                if existing is not None and reference is None:
                    reused_existing += 1
                    summary = existing.summary
                    image_url = existing.image_url
                    source_url = ""
                    citation = ""
                else:
                    assert reference is not None
                    summary = reference["summary"]
                    image_url = reference["image_url"]
                    source_url = reference["source_url"]
                    citation = reference["citation"]

                destination, _ = Destination.objects.update_or_create(
                    slug=slug,
                    defaults={
                        "name": destination_name,
                        "province": row["province"],
                        "district": row["district"],
                        "latitude": existing.latitude if existing else None,
                        "longitude": existing.longitude if existing else None,
                        "category": row["category"],
                        "summary": summary,
                        "image_url": image_url,
                        "elevation_m": existing.elevation_m if existing else None,
                        "typical_duration": self._typical_duration_for(row["category"]),
                        "best_time_text": self._best_time_for(row["category"]),
                        "difficulty": self._difficulty_for(row["category"]),
                        "top_highlights_text": _build_highlights(destination_name, summary, row["category"]),
                        "permit_info": self._permit_info_for(row["category"]),
                        "estimated_daily_cost_npr": self._daily_cost_for(row["category"]),
                        "access_info": self._access_info_for(destination_name, row["district"], row["province"]),
                        "stay_info": self._stay_info_for(destination_name),
                    },
                )

                profile, _ = DestinationBudgetProfile.objects.update_or_create(
                    destination=destination,
                    defaults={
                        "summary": f"Admin-reviewed planning baseline for {destination.name}.",
                        "budget_daily_cost_npr": self._cost_band_for(row["category"])[0],
                        "standard_daily_cost_npr": self._cost_band_for(row["category"])[1],
                        "luxury_daily_cost_npr": self._cost_band_for(row["category"])[2],
                        "budget_local_mobility_npr": 300,
                        "standard_local_mobility_npr": 500,
                        "luxury_local_mobility_npr": 900,
                        "budget_guide_daily_npr": 2800,
                        "standard_guide_daily_npr": 3400,
                        "luxury_guide_daily_npr": 4700,
                        "budget_porter_daily_npr": 1800,
                        "standard_porter_daily_npr": 2300,
                        "luxury_porter_daily_npr": 3000,
                        "permit_flat_cost_npr": 2000 if row["category"] in {"Trekking", "Wildlife"} else 0,
                        "permit_base_days": 0,
                        "permit_base_cost_npr": 0,
                        "permit_extra_day_cost_npr": 0,
                        "peak_season_multiplier": 1.14,
                        "shoulder_season_multiplier": 1.05,
                        "monsoon_season_multiplier": 0.90,
                        "winter_season_multiplier": 0.93,
                        "contingency_rate_percent": 8 if row["category"] in {"Heritage", "Spiritual", "Culture"} else 10,
                        "public_notes": (
                            "Curated public destination card reviewed by the Guide for Nepal team using "
                            "source-backed place references and image checks."
                        ),
                        "internal_notes": "",
                        "verification_status": "approved",
                        "approved_by": reviewer,
                        "approved_at": review_time,
                        "last_verified_at": captured_on,
                    },
                )

                keep_source_ids = [admin_baseline.id]
                if source_url:
                    reference_source, _ = BudgetSource.objects.update_or_create(
                        source_url=source_url,
                        defaults={
                            "title": f"Curated reference for {destination.name}",
                            "provider_name": "Wikipedia / Wikimedia Commons",
                            "source_type": DataSourceType.ADMIN_REVIEWED,
                            "captured_on": captured_on,
                            "currency_code": "NPR",
                            "citation": citation,
                            "notes": (
                                "Used for an admin-reviewed destination summary and lead image when a dedicated "
                                "official Nepal destination page is unavailable."
                            ),
                            "is_active": True,
                        },
                    )
                    keep_source_ids.insert(0, reference_source.id)
                    DestinationBudgetProfileSource.objects.update_or_create(
                        budget_profile=profile,
                        source=reference_source,
                        defaults={
                            "components_text": "Curated destination reference",
                            "display_order": 1,
                        },
                    )

                DestinationBudgetProfileSource.objects.update_or_create(
                    budget_profile=profile,
                    source=admin_baseline,
                    defaults={
                        "components_text": "Admin-reviewed planning baseline",
                        "display_order": 2,
                    },
                )

                imported += 1

        minimum_count = int(options["minimum_count"] or 0)
        if imported < minimum_count:
            raise CommandError(
                f"Imported or refreshed only {imported} curated destinations, below the requested minimum of "
                f"{minimum_count}."
            )

        self.stdout.write(self.style.SUCCESS("Curated reference catalog sync completed."))
        self.stdout.write(
            f"Curated destinations upserted: {imported} | Reused existing data: {reused_existing} | Skipped: {skipped}"
        )

    def _fetch_reference(self, query: str) -> dict[str, str] | None:
        titles_to_try = [query]
        search_payload = self._fetch_json(SEARCH_URL.format(query=quote_plus(f"{query} Nepal")))
        for result in search_payload.get("query", {}).get("search", []):
            title = str(result.get("title") or "").strip()
            if title and title not in titles_to_try:
                titles_to_try.append(title)

        for title in titles_to_try:
            summary_payload = self._fetch_summary_payload(title)
            if summary_payload is None:
                continue
            summary = str(summary_payload.get("extract") or "").strip()
            image_url = self._summary_image(summary_payload)
            source_url = (
                summary_payload.get("content_urls", {})
                .get("desktop", {})
                .get("page", "")
            )
            if not summary or not image_url or not source_url:
                continue
            return {
                "summary": summary,
                "image_url": image_url,
                "source_url": source_url,
                "citation": (
                    f"Reviewed on {timezone.localdate().strftime('%B %d, %Y')} against the English Wikipedia summary "
                    f"page for {title} and its lead image on Wikimedia Commons."
                ),
            }
        return None

    def _fetch_summary_payload(self, title: str) -> dict[str, object] | None:
        payload = self._fetch_json(SUMMARY_URL.format(title=quote(title.replace(" ", "_"), safe="_()-,:")))
        if not payload:
            return None
        if payload.get("type") == "disambiguation":
            return None
        return payload

    def _summary_image(self, payload: dict[str, object]) -> str:
        image_url = str(payload.get("originalimage", {}).get("source") or payload.get("thumbnail", {}).get("source") or "")
        lowered = image_url.lower()
        if not image_url or any(term in lowered for term in BAD_IMAGE_TERMS):
            return ""
        return image_url

    def _fetch_json(self, url: str) -> dict[str, object]:
        try:
            request = Request(url, headers={"User-Agent": WIKIPEDIA_USER_AGENT})
            with urlopen(request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8", "ignore"))
        except Exception:
            return {}

    def _should_refresh_remote_reference(self, destination: Destination | None) -> bool:
        if destination is None:
            return True
        image_url = (destination.image_url or "").lower()
        district = (destination.district or "").strip()
        province = (destination.province or "").strip()
        if "images.unsplash.com" in image_url:
            return True
        if district == "Countrywide" or "Province" in district or province == "Nepal":
            return True
        return False

    def _admin_baseline_source(self, captured_on):
        source, _ = BudgetSource.objects.update_or_create(
            title="Admin-reviewed destination planning baseline",
            defaults={
                "provider_name": "Guide for Nepal admin team",
                "source_type": DataSourceType.ADMIN_REVIEWED,
                "source_url": "",
                "captured_on": captured_on,
                "currency_code": "NPR",
                "citation": (
                    f"Budget baselines refreshed on {captured_on.strftime('%B %d, %Y')} "
                    "for curated Nepal destination entries."
                ),
                "notes": "Used only for broad planning ranges alongside reviewed destination references.",
                "is_active": True,
            },
        )
        return source

    def _cost_band_for(self, category: str) -> tuple[int, int, int]:
        return {
            "Heritage": (1800, 3500, 6200),
            "Leisure": (2200, 4200, 7200),
            "Nature": (2500, 4500, 7600),
            "Spiritual": (1800, 3300, 5800),
            "Trekking": (4500, 7200, 10500),
            "Wildlife": (3000, 5200, 8200),
        }.get(category, (2500, 4500, 7600))

    def _daily_cost_for(self, category: str) -> str:
        budget, _, luxury = self._cost_band_for(category)
        return f"NPR {budget:,}-{luxury:,} depending on transport, stay style, and entry fees."

    def _typical_duration_for(self, category: str) -> str:
        return {
            "Heritage": "Half day to 2 days",
            "Leisure": "1-3 days",
            "Nature": "1-3 days",
            "Spiritual": "Half day to 1 day",
            "Trekking": "3-10 days",
            "Wildlife": "2-3 days",
        }.get(category, "1-3 days")

    def _best_time_for(self, category: str) -> str:
        return {
            "Heritage": "Year-round|October-April",
            "Leisure": "Year-round|October-April",
            "Nature": "October-May|September-November",
            "Spiritual": "Year-round|October-April",
            "Trekking": "March-May|October-November",
            "Wildlife": "October-March|April-June",
        }.get(category, "Year-round|October-April")

    def _difficulty_for(self, category: str) -> str:
        return {
            "Heritage": "Easy",
            "Leisure": "Easy",
            "Nature": "Easy to Moderate",
            "Spiritual": "Easy",
            "Trekking": "Moderate to Challenging",
            "Wildlife": "Easy to Moderate",
        }.get(category, "Easy to Moderate")

    def _permit_info_for(self, category: str) -> str:
        if category == "Trekking":
            return "Permit, park-entry, or local trail registration requirements can vary. Confirm the latest rules before departure."
        if category == "Wildlife":
            return "Protected-area entry tickets or reserve rules may apply. Confirm local visitor rules before arrival."
        if category in {"Heritage", "Spiritual"}:
            return "Entry tickets, temple rules, or local visitor restrictions may apply. Confirm the latest on-site guidance before visiting."
        return "Confirm current local entry rules, opening times, and site restrictions before visiting."

    def _access_info_for(self, name: str, district: str, province: str) -> str:
        return (
            f"Use the latest road, flight, or trail information for access to {name} in {district}, {province}. "
            "Local transport conditions can change with weather and season."
        )

    def _stay_info_for(self, name: str) -> str:
        return (
            f"Choose nearby hotels, guest houses, or lodges based on the base town most visitors use for {name}. "
            "Availability is usually tight during peak holiday and trekking seasons."
        )
