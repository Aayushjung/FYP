from __future__ import annotations

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from web.models import (
    BudgetSource,
    DataSourceType,
    Destination,
    DestinationBudgetProfile,
    DestinationBudgetProfileSource,
    VerificationStatus,
)
from web.official_ntb_catalog import OfficialCatalogPage, fetch_ntb_html, load_ntb_candidate_urls, parse_ntb_catalog_page


class Command(BaseCommand):
    help = (
        "Fetch official Nepal Tourism Board destination and experience pages, "
        "extract destination-safe images and summaries, and upsert the public catalog."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--minimum-count",
            type=int,
            default=200,
            help="Fail if fewer than this many official pages are imported.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Optional cap for development runs.",
        )

    def handle(self, *args, **options) -> None:
        candidate_urls = load_ntb_candidate_urls()
        limit = int(options["limit"] or 0)
        if limit > 0:
            candidate_urls = candidate_urls[:limit]

        reviewer = User.objects.filter(is_staff=True).order_by("id").first()
        review_time = timezone.now()
        captured_on = timezone.localdate()
        admin_baseline = self._admin_baseline_source(captured_on)

        parsed_by_slug: dict[str, OfficialCatalogPage] = {}
        skipped = 0
        errors = 0

        for index, url in enumerate(candidate_urls, start=1):
            self.stdout.write(f"[{index}/{len(candidate_urls)}] Reviewing {url}")
            try:
                html_text = fetch_ntb_html(url)
                page = parse_ntb_catalog_page(url, html_text)
            except Exception as exc:
                errors += 1
                self.stdout.write(self.style.WARNING(f"  Skipped after fetch error: {exc}"))
                continue

            if page is None:
                skipped += 1
                self.stdout.write("  Skipped because the page did not produce a verified destination image.")
                continue

            existing = parsed_by_slug.get(page.slug)
            if existing is None or page.quality_score > existing.quality_score:
                parsed_by_slug[page.slug] = page

        imported = 0
        with transaction.atomic():
            for page in parsed_by_slug.values():
                source = self._source_for_page(page, captured_on)
                destination, _ = Destination.objects.update_or_create(
                    slug=page.slug,
                    defaults={
                        "name": page.name,
                        "province": page.province,
                        "district": page.district,
                        "latitude": None,
                        "longitude": None,
                        "category": page.category,
                        "summary": page.summary,
                        "image_url": page.image_url,
                        "elevation_m": None,
                        "typical_duration": page.typical_duration,
                        "best_time_text": page.best_time_text,
                        "difficulty": page.difficulty,
                        "top_highlights_text": page.top_highlights_text,
                        "permit_info": page.permit_info,
                        "estimated_daily_cost_npr": page.estimated_daily_cost_npr,
                        "access_info": page.access_info,
                        "stay_info": page.stay_info,
                    },
                )
                self._upsert_budget_profile(destination, source, admin_baseline, review_time, captured_on, reviewer)
                imported += 1
            rejected = self._reject_stale_ntb_profiles(
                {page.url: page.slug for page in parsed_by_slug.values()},
                review_time,
                captured_on,
                reviewer,
            )

        minimum_count = int(options["minimum_count"] or 0)
        if imported < minimum_count:
            raise CommandError(
                f"Imported only {imported} official NTB pages, below the requested minimum of {minimum_count}."
            )

        self.stdout.write(self.style.SUCCESS("Official NTB catalog sync completed."))
        self.stdout.write(
            f"Official destinations upserted: {imported} | "
            f"Rejected stale/non-destination NTB rows: {rejected} | "
            f"Skipped without verified image: {skipped} | "
            f"Fetch errors: {errors}"
        )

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
                    "to support the official-source public destination catalog."
                ),
                "notes": "Used only for broad planning ranges alongside official NTB destination pages.",
                "is_active": True,
            },
        )
        return source

    def _source_for_page(self, page: OfficialCatalogPage, captured_on):
        source, _ = BudgetSource.objects.update_or_create(
            source_url=page.url,
            defaults={
                "title": f"Nepal Tourism Board {page.name} guide",
                "provider_name": "Nepal Tourism Board",
                "source_type": DataSourceType.OFFICIAL,
                "captured_on": captured_on,
                "currency_code": "NPR",
                "citation": (
                    f"Reviewed on {captured_on.strftime('%B %d, %Y')} for official NTB "
                    f"summary, hero image, and visitor-planning context for {page.name}."
                ),
                "notes": "Official NTB page used as the primary public-source record for this destination.",
                "is_active": True,
            },
        )
        return source

    def _upsert_budget_profile(
        self,
        destination: Destination,
        official_source: BudgetSource,
        admin_baseline: BudgetSource,
        review_time,
        captured_on,
        reviewer: User | None,
    ) -> None:
        category = (destination.category or "").strip().lower()
        budget_daily, standard_daily, luxury_daily = self._cost_band_for(category)
        permit_flat = 0
        if "national park" in destination.slug or category == "wildlife":
            permit_flat = 2000
        elif category == "trekking":
            permit_flat = 5000
        elif category == "heritage":
            permit_flat = 1000
        elif category == "spiritual":
            permit_flat = 700

        profile, _ = DestinationBudgetProfile.objects.update_or_create(
            destination=destination,
            defaults={
                "summary": f"Official NTB-backed planning baseline for {destination.name}.",
                "budget_daily_cost_npr": budget_daily,
                "standard_daily_cost_npr": standard_daily,
                "luxury_daily_cost_npr": luxury_daily,
                "budget_local_mobility_npr": 300,
                "standard_local_mobility_npr": 500,
                "luxury_local_mobility_npr": 900,
                "budget_guide_daily_npr": 2800,
                "standard_guide_daily_npr": 3400,
                "luxury_guide_daily_npr": 4700,
                "budget_porter_daily_npr": 1800,
                "standard_porter_daily_npr": 2300,
                "luxury_porter_daily_npr": 3000,
                "permit_flat_cost_npr": permit_flat,
                "permit_base_days": 0,
                "permit_base_cost_npr": 0,
                "permit_extra_day_cost_npr": 0,
                "peak_season_multiplier": 1.14,
                "shoulder_season_multiplier": 1.05,
                "monsoon_season_multiplier": 0.90,
                "winter_season_multiplier": 0.93,
                "contingency_rate_percent": 8 if category in {"heritage", "spiritual", "culture"} else 10,
                "public_notes": (
                    "Public destination record refreshed from the official Nepal Tourism Board page. "
                    "Budget numbers remain planning baselines rather than live booking tariffs."
                ),
                "internal_notes": "",
                "verification_status": VerificationStatus.APPROVED,
                "approved_by": reviewer,
                "approved_at": review_time,
                "last_verified_at": captured_on,
            },
        )

        link_specs = [
            (official_source, "Official destination guide", 1),
            (admin_baseline, "Admin-reviewed budget baseline", 2),
        ]
        keep_source_ids: list[int] = []
        for source, label, order in link_specs:
            keep_source_ids.append(source.id)
            DestinationBudgetProfileSource.objects.update_or_create(
                budget_profile=profile,
                source=source,
                defaults={
                    "components_text": label,
                    "display_order": order,
                },
            )
        DestinationBudgetProfileSource.objects.filter(budget_profile=profile).exclude(
            source_id__in=keep_source_ids
        ).delete()

    def _reject_stale_ntb_profiles(
        self,
        canonical_slug_by_url: dict[str, str],
        review_time,
        captured_on,
        reviewer: User | None,
    ) -> int:
        ntb_profiles = (
            DestinationBudgetProfile.objects.filter(
                sources__source_type=DataSourceType.OFFICIAL,
                sources__source_url__startswith="https://ntb.gov.np/",
                sources__notes__icontains="primary public-source record for this destination",
            )
            .select_related("destination")
            .distinct()
        )
        rejected = 0
        for profile in ntb_profiles:
            source_urls = list(
                profile.sources.filter(
                    source_type=DataSourceType.OFFICIAL,
                    source_url__startswith="https://ntb.gov.np/",
                    notes__icontains="primary public-source record for this destination",
                )
                .values_list("source_url", flat=True)
                .distinct()
            )
            if any(canonical_slug_by_url.get(source_url) == profile.destination.slug for source_url in source_urls):
                continue

            profile.verification_status = VerificationStatus.REJECTED
            profile.approved_by = reviewer
            profile.approved_at = review_time
            profile.last_verified_at = captured_on
            profile.public_notes = (
                "Hidden from the public catalog because the linked Nepal Tourism Board page is not a single visitable "
                "destination or has been superseded by a normalized destination record."
            )
            if not profile.internal_notes:
                profile.internal_notes = (
                    "Rejected during official NTB sync after destination-only filtering and canonical URL normalization."
                )
            profile.save(
                update_fields=[
                    "verification_status",
                    "approved_by",
                    "approved_at",
                    "last_verified_at",
                    "public_notes",
                    "internal_notes",
                    "updated_at",
                ]
            )
            rejected += 1
        return rejected

    def _cost_band_for(self, category: str) -> tuple[int, int, int]:
        bands = {
            "adventure": (3000, 5500, 9000),
            "culture": (2200, 4200, 7200),
            "heritage": (1800, 3500, 6200),
            "leisure": (2500, 4500, 7500),
            "nature": (2500, 4500, 7600),
            "spiritual": (1800, 3300, 5800),
            "trekking": (4500, 7200, 10500),
            "wellness": (2500, 4500, 7500),
            "wildlife": (3000, 5200, 8200),
        }
        return bands.get(category, (2500, 4500, 7600))
