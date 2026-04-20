from __future__ import annotations

import datetime
import re

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from web.catalog_seed import CAPTURED_ON, CATALOG_DESTINATIONS, SOURCE_SEED
from web.models import (
    Accommodation,
    BudgetSource,
    Destination,
    DestinationBudgetProfile,
    DestinationBudgetProfileSource,
    TransportOption,
)


class Command(BaseCommand):
    help = (
        "Upsert the expanded Nepal destination catalog, including representative stays, "
        "transport options, approved budget profiles, and linked source records."
    )

    def handle(self, *args, **options) -> None:
        review_time = timezone.make_aware(
            datetime.datetime(2026, 4, 15, 12, 0, 0),
            timezone.get_current_timezone(),
        )
        reviewer = User.objects.filter(is_staff=True).order_by("id").first()

        with transaction.atomic():
            source_by_key = self._upsert_sources()

            destination_count = 0
            stay_count = 0
            transport_count = 0
            profile_count = 0

            for row in CATALOG_DESTINATIONS:
                destination, _ = Destination.objects.update_or_create(
                    slug=row["slug"],
                    defaults={
                        "name": row["name"],
                        "province": row["province"],
                        "district": row["district"],
                        "latitude": row["latitude"],
                        "longitude": row["longitude"],
                        "category": row["category"],
                        "summary": row["summary"],
                        "image_url": row["image_url"],
                        "elevation_m": row["elevation_m"],
                        "typical_duration": row["typical_duration"],
                        "best_time_text": row["best_time_text"],
                        "difficulty": row["difficulty"],
                        "top_highlights_text": row["top_highlights_text"],
                        "permit_info": row["permit_info"],
                        "estimated_daily_cost_npr": row["estimated_daily_cost_npr"],
                        "access_info": row["access_info"],
                        "stay_info": row["stay_info"],
                    },
                )
                destination_count += 1

                self._upsert_budget_profile(
                    destination,
                    row,
                    source_by_key,
                    review_time,
                    reviewer,
                )
                profile_count += 1

                for stay_row in row["stays"]:
                    Accommodation.objects.update_or_create(
                        destination=destination,
                        name=stay_row["name"],
                        defaults={
                            "accommodation_type": stay_row["accommodation_type"],
                            "area": stay_row["area"],
                            "nightly_cost_npr": stay_row["nightly_cost_npr"],
                            "summary": stay_row["summary"],
                            "amenities_text": stay_row["amenities_text"],
                            "booking_notes": stay_row["booking_notes"],
                            "price_source": source_by_key["admin_baseline"],
                            "verification_status": "approved",
                            "approved_by": reviewer,
                            "approved_at": review_time,
                            "last_verified_at": CAPTURED_ON,
                            "evidence_note": (
                                "Representative stay baseline reviewed for the expanded "
                                "destination catalog on "
                                f"{CAPTURED_ON.strftime('%B %d, %Y')}."
                            ),
                        },
                    )
                    stay_count += 1

                for transport_row in row["transport"]:
                    source = source_by_key[transport_row["source_key"]]
                    TransportOption.objects.update_or_create(
                        destination=destination,
                        name=transport_row["name"],
                        defaults={
                            "mode": transport_row["mode"],
                            "origin_label": transport_row["origin_label"],
                            "details": transport_row["details"],
                            "estimated_duration": transport_row["estimated_duration"],
                            "one_way_cost_npr": transport_row["one_way_cost_npr"],
                            "best_for": transport_row["best_for"],
                            "booking_notes": transport_row["booking_notes"],
                            "display_order": transport_row["display_order"],
                            "is_active": True,
                            "price_source": source,
                            "verification_status": "approved",
                            "approved_by": reviewer,
                            "approved_at": review_time,
                            "last_verified_at": CAPTURED_ON,
                            "evidence_note": self._transport_evidence_note(source),
                        },
                    )
                    transport_count += 1

        self.stdout.write(self.style.SUCCESS("Expanded catalog seed completed."))
        self.stdout.write(
            f"Destinations upserted: {destination_count} | "
            f"Stays upserted: {stay_count} | "
            f"Transport options upserted: {transport_count} | "
            f"Budget profiles upserted: {profile_count} | "
            f"Sources tracked: {len(source_by_key)}"
        )

    def _upsert_sources(self) -> dict[str, BudgetSource]:
        sources: dict[str, BudgetSource] = {}
        for key, payload in SOURCE_SEED.items():
            defaults = {
                "title": payload["title"],
                "provider_name": payload["provider_name"],
                "source_type": payload["source_type"],
                "source_url": payload["source_url"],
                "captured_on": CAPTURED_ON,
                "currency_code": "NPR",
                "citation": payload["citation"],
                "notes": payload["notes"],
                "is_active": True,
            }
            source_url = str(payload["source_url"]).strip()
            if source_url:
                source = BudgetSource.objects.filter(source_url=source_url).order_by("id").first()
            else:
                source = (
                    BudgetSource.objects.filter(
                        title=payload["title"],
                        source_type=payload["source_type"],
                    )
                    .order_by("id")
                    .first()
                )
            if source is None:
                source = BudgetSource.objects.create(**defaults)
            else:
                for field, value in defaults.items():
                    setattr(source, field, value)
                source.save()
            sources[key] = source
        return sources

    def _upsert_budget_profile(
        self,
        destination: Destination,
        row: dict[str, object],
        source_by_key: dict[str, BudgetSource],
        review_time,
        reviewer: User | None,
    ) -> None:
        budget_daily, standard_daily, luxury_daily = self._daily_cost_range(
            str(row["estimated_daily_cost_npr"])
        )
        category = str(row["category"]).strip().lower()
        mobility = {
            "trekking": (320, 500, 820),
            "adventure": (420, 700, 1100),
            "wildlife": (260, 460, 860),
            "heritage": (170, 320, 650),
            "spiritual": (160, 300, 620),
            "nature": (260, 420, 760),
            "leisure": (220, 430, 900),
        }.get(category, (220, 420, 760))

        permit_flat, permit_base_days, permit_base_cost, permit_extra_day_cost = self._permit_defaults(
            destination.slug,
            str(row["permit_info"]),
            category,
        )

        profile, _ = DestinationBudgetProfile.objects.update_or_create(
            destination=destination,
            defaults={
                "summary": f"Approved planning baseline for {destination.name}.",
                "budget_daily_cost_npr": budget_daily,
                "standard_daily_cost_npr": standard_daily,
                "luxury_daily_cost_npr": luxury_daily,
                "budget_local_mobility_npr": mobility[0],
                "standard_local_mobility_npr": mobility[1],
                "luxury_local_mobility_npr": mobility[2],
                "budget_guide_daily_npr": 2800,
                "standard_guide_daily_npr": 3400,
                "luxury_guide_daily_npr": 4700,
                "budget_porter_daily_npr": 1800,
                "standard_porter_daily_npr": 2300,
                "luxury_porter_daily_npr": 3000,
                "permit_flat_cost_npr": permit_flat,
                "permit_base_days": permit_base_days,
                "permit_base_cost_npr": permit_base_cost,
                "permit_extra_day_cost_npr": permit_extra_day_cost,
                "peak_season_multiplier": 1.14,
                "shoulder_season_multiplier": 1.05,
                "monsoon_season_multiplier": 0.90,
                "winter_season_multiplier": 0.93,
                "contingency_rate_percent": 8 if category in {"heritage", "spiritual", "leisure"} else 10,
                "public_notes": (
                    "Representative stay and transport planning data reviewed for the expanded "
                    "catalog. Transport options link to official or provider references where available."
                ),
                "internal_notes": "",
                "verification_status": "approved",
                "approved_by": reviewer,
                "approved_at": review_time,
                "last_verified_at": CAPTURED_ON,
            },
        )

        keep_source_ids = []
        for index, source_key in enumerate(row.get("profile_source_keys", ["admin_baseline"]), start=1):
            source = source_by_key[str(source_key)]
            keep_source_ids.append(source.id)
            DestinationBudgetProfileSource.objects.update_or_create(
                budget_profile=profile,
                source=source,
                defaults={
                    "components_text": self._profile_component_label(source_key),
                    "display_order": index,
                },
            )

        DestinationBudgetProfileSource.objects.filter(budget_profile=profile).exclude(
            source_id__in=keep_source_ids
        ).delete()

    def _daily_cost_range(self, raw_text: str) -> tuple[int, int, int]:
        values = []
        for match in re.findall(r"\d[\d,]*", raw_text or ""):
            values.append(int(match.replace(",", "")))
        if not values:
            return (2500, 4500, 9000)
        low = min(values)
        high = max(values)
        return (low, round((low + high) / 2), high)

    def _permit_defaults(
        self,
        slug: str,
        permit_info: str,
        category: str,
    ) -> tuple[int, int, int, int]:
        slug_lower = slug.lower()
        permit_text = permit_info.lower()
        if "upper-mustang" in slug_lower or "restricted-area" in permit_text or "restricted area" in permit_text:
            return (3000, 1, 7500, 7500)
        if category == "trekking":
            return (5000, 0, 0, 0)
        if category == "wildlife" or "national park" in permit_text:
            return (2000, 0, 0, 0)
        if category == "heritage":
            return (1000, 0, 0, 0)
        if category == "spiritual" and "entry" in permit_text:
            return (700, 0, 0, 0)
        return (0, 0, 0, 0)

    def _profile_component_label(self, source_key: object) -> str:
        normalized_key = str(source_key)
        labels = {
            "ntb_tims": "Trek registration guidance",
            "ntb_trekking_permit": "Restricted-area permit reference",
            "ntb_park_fees": "Protected-area fees",
            "ntb_heritage_fees": "Heritage entry fees",
            "dotm_vehicle_fares": "Road fare reference",
            "buddha_kathmandu_pokhara": "Pokhara flight context",
            "buddha_kathmandu_bharatpur": "Bharatpur flight context",
            "buddha_kathmandu_bhairahawa": "Bhairahawa flight context",
            "admin_baseline": "Admin-reviewed stay and spend baseline",
        }
        if normalized_key in labels:
            return labels[normalized_key]
        if normalized_key.startswith("ntb_"):
            return "Official destination guide"
        if normalized_key.startswith("buddha_") or normalized_key.startswith("summit_") or normalized_key.startswith(
            "tara_"
        ):
            return "Provider route or access reference"
        return "Planning reference"

    def _transport_evidence_note(self, source: BudgetSource) -> str:
        if source.source_url:
            return (
                f"Reviewed against {source.title} on {CAPTURED_ON.strftime('%B %d, %Y')}. "
                "Published transport prices can still move seasonally or at booking time."
            )
        return (
            "Admin-reviewed transport planning baseline refreshed on "
            f"{CAPTURED_ON.strftime('%B %d, %Y')}."
        )
