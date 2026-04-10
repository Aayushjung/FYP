from __future__ import annotations

import datetime
import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from web.models import Accommodation, BudgetSource, DataSourceType, Destination, VerificationStatus


DISTRICT_GEOJSON_URL = (
    "https://raw.githubusercontent.com/Acesmndr/nepal-geojson/master/"
    "generated-geojson/nepal-with-districts-acesmndr.geojson"
)
OSM_ENDPOINTS = [
    "https://overpass.kumi.systems/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]
USER_AGENT = "guide-for-nepal-district-import/2.0"
CAPTURED_ON = datetime.date(2026, 4, 15)
REVIEW_TIME = datetime.datetime(2026, 4, 15, 18, 30, 0)
NEPAL_BOUNDS = (26.34, 80.05, 30.45, 88.20)
PROVINCE_NAMES = {
    1: "Koshi",
    2: "Madhesh",
    3: "Bagmati",
    4: "Gandaki",
    5: "Lumbini",
    6: "Karnali",
    7: "Sudurpashchim",
}
DESTINATION_TOURISM_VALUES = "attraction|gallery|monastery|museum|viewpoint|zoo"
DESTINATION_HISTORIC_VALUES = "archaeological_site|castle|fort|memorial|monument|palace|ruins"
DESTINATION_NATURAL_VALUES = "cave|cliff|glacier|hot_spring|peak|ridge|spring"
DESTINATION_WATER_VALUES = "lake|reservoir"
DESTINATION_LEISURE_VALUES = "garden|nature_reserve|park"
STAY_TOURISM_VALUES = "alpine_hut|camp_site|chalet|guest_house|homestay|hostel|hotel|resort"
IMPORTED_DESTINATION_MARKER = "Screened OpenStreetMap district import"
LEGACY_IMPORTED_DESTINATION_MARKER = "Imported OpenStreetMap listing"
LEGACY_IMPORTED_STAY_MARKER = "District Guide entry for broad stay coverage"
IMPORTED_STAY_MARKER = "Screened OpenStreetMap stay import"
GENERIC_DESTINATION_NAMES = {
    "attraction",
    "cave",
    "gallery",
    "garden",
    "lake",
    "memorial",
    "monastery",
    "monument",
    "museum",
    "park",
    "temple",
    "view point",
    "viewpoint",
    "waterfall",
    "zoo",
}
GENERIC_STAY_NAMES = {
    "accommodation",
    "camp",
    "camp site",
    "guest house",
    "home stay",
    "homestay",
    "hostel",
    "hotel",
    "lodge",
    "mountain hut",
    "resort",
    "tea house",
}
DESTINATION_BLACKLIST_KEYWORDS = (
    "airport",
    "atm",
    "bank",
    "bridge",
    "bus park",
    "bus station",
    "bus stop",
    "cafe",
    "campus",
    "canteen",
    "car park",
    "checkpoint",
    "clinic",
    "college",
    "community building",
    "construction",
    "dhaba",
    "dhawa",
    "drinking water",
    "farm",
    "factory",
    "fuel",
    "garage",
    "gate",
    "guest house",
    "health post",
    "hospital",
    "hostel",
    "hotel",
    "house",
    "lodge",
    "market",
    "municipality",
    "office",
    "parking",
    "party palace",
    "petrol",
    "police",
    "pocket park",
    "playground",
    "pump",
    "restaurant",
    "residence",
    "resident",
    "resort",
    "school",
    "shop",
    "staff quarter",
    "store",
    "sitting area",
    "toilet",
    "warehouse",
    "ward office",
    "ward ",
)
STAY_BLACKLIST_KEYWORDS = (
    "apartment block",
    "army",
    "barrack",
    "boys hostel",
    "canteen",
    "campus",
    "college",
    "dormitory",
    "dhaba",
    "dhawa",
    "girls hostel",
    "government",
    "kitchen",
    "mess",
    "office",
    "police",
    "quarters",
    "rental",
    "residence",
    "resident",
    "school",
    "staff hostel",
    "staff quarter",
    "student hostel",
    "training center",
    "warehouse",
)
GENERIC_WATER_SOURCE_WORDS = (
    "drinking water",
    "dhara",
    "khane pani",
    "kulo",
    "kuwa",
    "mul",
    "muhan",
    "tap",
)
DESTINATION_NAME_KEYWORDS = (
    "archaeological",
    "base camp",
    "cave",
    "church",
    "conservation area",
    "durbar",
    "falls",
    "fort",
    "gallery",
    "garden",
    "gompa",
    "gumba",
    "gufa",
    "hill",
    "himal",
    "hot spring",
    "jharana",
    "kund",
    "lake",
    "mandir",
    "monastery",
    "monument",
    "mosque",
    "museum",
    "palace",
    "park",
    "peak",
    "reserve",
    "shrine",
    "stupa",
    "tal",
    "taal",
    "temple",
    "view point",
    "viewpoint",
    "vihara",
    "waterfall",
)
RELIGIOUS_NAME_KEYWORDS = (
    "church",
    "gompa",
    "gumba",
    "monastery",
    "mosque",
    "stupa",
    "vihara",
)
STAY_NAME_KEYWORDS = (
    "base camp",
    "camp",
    "camping",
    "chalet",
    "guest house",
    "homestay",
    "hostel",
    "hotel",
    "hut",
    "inn",
    "lodge",
    "mountain hut",
    "resort",
    "tea house",
)
STAY_NAME_STOPWORDS = {
    "and",
    "camp",
    "chalet",
    "guest",
    "house",
    "homestay",
    "hostel",
    "hotel",
    "hut",
    "inn",
    "lodge",
    "mountain",
    "resort",
    "site",
    "tea",
    "the",
}
IMAGE_POOLS = {
    "Adventure": [
        "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b?q=80&w=1200",
        "https://images.unsplash.com/photo-1464820453369-31d2c0b651af?q=80&w=1200",
        "https://images.unsplash.com/photo-1518002054494-3a6f94352e9d?q=80&w=1200",
        "https://images.unsplash.com/photo-1500534314209-a25ddb2bd429?q=80&w=1200",
        "https://images.unsplash.com/photo-1522163182402-834f871fd851?q=80&w=1200",
    ],
    "Heritage": [
        "https://images.unsplash.com/photo-1505764706515-aa95265c5abc?q=80&w=1200",
        "https://images.unsplash.com/photo-1524492412937-b28074a5d7da?q=80&w=1200",
        "https://images.unsplash.com/photo-1548013146-72479768bada?q=80&w=1200",
        "https://images.unsplash.com/photo-1539650116574-75c0c6d73f6e?q=80&w=1200",
        "https://images.unsplash.com/photo-1511818966892-d7d671e672a2?q=80&w=1200",
    ],
    "Leisure": [
        "https://images.unsplash.com/photo-1500530855697-b586d89ba3ee?q=80&w=1200",
        "https://images.unsplash.com/photo-1506744038136-46273834b3fb?q=80&w=1200",
        "https://images.unsplash.com/photo-1501785888041-af3ef285b470?q=80&w=1200",
        "https://images.unsplash.com/photo-1441974231531-c6227db76b6e?q=80&w=1200",
        "https://images.unsplash.com/photo-1470770903676-69b98201ea1c?q=80&w=1200",
    ],
    "Nature": [
        "https://images.unsplash.com/photo-1501785888041-af3ef285b470?q=80&w=1200",
        "https://images.unsplash.com/photo-1441974231531-c6227db76b6e?q=80&w=1200",
        "https://images.unsplash.com/photo-1472396961693-142e6e269027?q=80&w=1200",
        "https://images.unsplash.com/photo-1473448912268-2022ce9509d8?q=80&w=1200",
        "https://images.unsplash.com/photo-1500534314209-a26db0f5b73c?q=80&w=1200",
    ],
    "Spiritual": [
        "https://images.unsplash.com/photo-1534447677768-be436bb09401?q=80&w=1200",
        "https://images.unsplash.com/photo-1512632578888-169bbbc64f33?q=80&w=1200",
        "https://images.unsplash.com/photo-1548013146-72479768bada?q=80&w=1200",
        "https://images.unsplash.com/photo-1504384308090-c894fdcc538d?q=80&w=1200",
        "https://images.unsplash.com/photo-1508672019048-805c876b67e2?q=80&w=1200",
    ],
    "Wildlife": [
        "https://images.unsplash.com/photo-1474511320723-9a56873867b5?q=80&w=1200",
        "https://images.unsplash.com/photo-1474511016488-0067308e12e0?q=80&w=1200",
        "https://images.unsplash.com/photo-1456926631375-92c8ce872def?q=80&w=1200",
        "https://images.unsplash.com/photo-1501706362039-c6e13d5f4f3b?q=80&w=1200",
        "https://images.unsplash.com/photo-1456926631375-92c8ce872def?q=80&w=1200",
    ],
    "default": [
        "https://images.unsplash.com/photo-1605640840605-14ac1855827b?q=80&w=1200",
        "https://images.unsplash.com/photo-1500530855697-b586d89ba3ee?q=80&w=1200",
        "https://images.unsplash.com/photo-1506744038136-46273834b3fb?q=80&w=1200",
        "https://images.unsplash.com/photo-1441974231531-c6227db76b6e?q=80&w=1200",
        "https://images.unsplash.com/photo-1501785888041-af3ef285b470?q=80&w=1200",
    ],
}


@dataclass
class DistrictFeature:
    district: str
    province: str
    headquarter: str
    polygons: list[list[list[tuple[float, float]]]]
    bbox: tuple[float, float, float, float]


class Command(BaseCommand):
    help = (
        "Import screened district-by-district destinations and stays from OpenStreetMap into the "
        "Guide for Nepal catalog."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--district",
            action="append",
            dest="districts",
            help="Import only the named district. Can be provided more than once.",
        )
        parser.add_argument(
            "--max-districts",
            type=int,
            default=0,
            help="Limit the number of districts processed after filtering.",
        )
        parser.add_argument(
            "--skip-destinations",
            action="store_true",
            help="Skip destination POI import and only import stays.",
        )
        parser.add_argument(
            "--skip-stays",
            action="store_true",
            help="Skip accommodation import and only import destinations.",
        )
        parser.add_argument(
            "--skip-existing-districts",
            action="store_true",
            help="Skip districts that already have screened imported rows.",
        )
        parser.add_argument(
            "--reset-imported",
            action="store_true",
            help="Delete previously imported screened OpenStreetMap rows before importing.",
        )

    def handle(self, *args, **options) -> None:
        reviewer = User.objects.filter(is_staff=True).order_by("id").first()
        review_time = timezone.make_aware(REVIEW_TIME, timezone.get_current_timezone())
        source = self._upsert_osm_source()
        districts = self._load_district_features()

        requested = {self._normalize_name(item) for item in options.get("districts") or []}
        if requested:
            districts = [item for item in districts if self._normalize_name(item.district) in requested]

        max_districts = int(options.get("max_districts") or 0)
        if max_districts > 0:
            districts = districts[:max_districts]

        if not districts:
            self.stdout.write(self.style.WARNING("No districts matched the import request."))
            return

        if options.get("reset_imported"):
            self._reset_imported_catalog(source=source, districts=districts)

        if options.get("skip_existing_districts"):
            existing = self._existing_imported_districts(source=source)
            districts = [item for item in districts if item.district not in existing]

        if not districts:
            self.stdout.write(self.style.WARNING("All requested districts are already imported."))
            return

        total_destinations = 0
        total_stays = 0

        for index, district in enumerate(districts, start=1):
            self.stdout.write(f"[{index}/{len(districts)}] Importing {district.district}, {district.province}...")
            with transaction.atomic():
                imported_destinations = 0
                if not options.get("skip_destinations"):
                    imported_destinations = self._import_destinations_for_district(district)

                imported_stays = 0
                if not options.get("skip_stays"):
                    imported_stays = self._import_stays_for_district(
                        district=district,
                        source=source,
                        reviewer=reviewer,
                        review_time=review_time,
                    )

            total_destinations += imported_destinations
            total_stays += imported_stays
            self.stdout.write(
                f"  Imported destinations: {imported_destinations} | "
                f"stays: {imported_stays}"
            )

        self.stdout.write(self.style.SUCCESS("District catalog import completed."))
        self.stdout.write(
            f"Districts processed: {len(districts)} | "
            f"Destination rows touched: {total_destinations} | "
            f"Stay rows touched: {total_stays}"
        )

    def _upsert_osm_source(self) -> BudgetSource:
        source, _ = BudgetSource.objects.update_or_create(
            title="OpenStreetMap district coverage import",
            defaults={
                "provider_name": "OpenStreetMap contributors",
                "source_type": DataSourceType.COMMUNITY,
                "source_url": "https://www.openstreetmap.org/",
                "captured_on": CAPTURED_ON,
                "currency_code": "NPR",
                "citation": (
                    "Reviewed on April 15, 2026 from OpenStreetMap POI data and Nepal district "
                    "boundaries, with additional screening to keep tourist-relevant destinations "
                    "and nearby stays."
                ),
                "notes": (
                    "Community-maintained map import filtered for traveler relevance. "
                    "Use local operators, destination offices, and direct booking channels to "
                    "confirm current availability, rates, and operating status."
                ),
                "is_active": True,
            },
        )
        return source

    def _reset_imported_catalog(self, *, source: BudgetSource, districts: list[DistrictFeature]) -> None:
        district_names = [item.district for item in districts]
        stays = Accommodation.objects.filter(price_source=source, destination__district__in=district_names)
        destinations = self._imported_destination_queryset().filter(district__in=district_names)
        stay_count = stays.count()
        destination_count = destinations.count()
        stays.delete()
        destinations.delete()
        self.stdout.write(
            self.style.WARNING(
                f"Reset screened import rows in {len(district_names)} district(s): "
                f"{destination_count} destinations and {stay_count} stays removed."
            )
        )

    def _existing_imported_districts(self, *, source: BudgetSource) -> set[str]:
        destination_districts = self._imported_destination_queryset().values_list("district", flat=True)
        stay_districts = Accommodation.objects.filter(price_source=source).values_list("destination__district", flat=True)
        return {item for item in destination_districts if item} | {item for item in stay_districts if item}

    def _imported_destination_queryset(self):
        return Destination.objects.filter(
            Q(category="District Guide")
            | Q(summary__icontains="OpenStreetMap")
            | Q(top_highlights_text__icontains=IMPORTED_DESTINATION_MARKER)
            | Q(top_highlights_text__icontains=LEGACY_IMPORTED_DESTINATION_MARKER)
            | Q(stay_info__icontains=LEGACY_IMPORTED_STAY_MARKER)
        )

    def _load_district_features(self) -> list[DistrictFeature]:
        payload = self._fetch_json(DISTRICT_GEOJSON_URL)
        features: list[DistrictFeature] = []
        for raw_feature in payload.get("features", []):
            props = raw_feature.get("properties", {})
            district_name = self._pretty_name(str(props.get("DISTRICT") or "").strip())
            province = PROVINCE_NAMES.get(int(props.get("PROVINCE") or 0), "Unknown")
            headquarter = self._pretty_name(str(props.get("HQ") or district_name).strip())
            polygons = self._extract_polygons(raw_feature.get("geometry") or {})
            if not district_name or not polygons:
                continue
            bbox = self._feature_bbox(polygons)
            features.append(
                DistrictFeature(
                    district=district_name,
                    province=province,
                    headquarter=headquarter,
                    polygons=polygons,
                    bbox=bbox,
                )
            )
        features.sort(key=lambda item: (item.province, item.district))
        return features

    def _extract_polygons(self, geometry: dict[str, Any]) -> list[list[list[tuple[float, float]]]]:
        geometry_type = geometry.get("type")
        coordinates = geometry.get("coordinates") or []
        if geometry_type == "Polygon":
            return [self._extract_polygon_rings(coordinates)]
        if geometry_type == "MultiPolygon":
            return [self._extract_polygon_rings(polygon) for polygon in coordinates]
        return []

    def _extract_polygon_rings(self, polygon: list[Any]) -> list[list[tuple[float, float]]]:
        rings: list[list[tuple[float, float]]] = []
        for ring in polygon:
            converted = [(float(coord[0]), float(coord[1])) for coord in ring]
            if converted:
                rings.append(converted)
        return rings

    def _feature_bbox(self, polygons: list[list[list[tuple[float, float]]]]) -> tuple[float, float, float, float]:
        min_lon = min(point[0] for polygon in polygons for ring in polygon for point in ring)
        min_lat = min(point[1] for polygon in polygons for ring in polygon for point in ring)
        max_lon = max(point[0] for polygon in polygons for ring in polygon for point in ring)
        max_lat = max(point[1] for polygon in polygons for ring in polygon for point in ring)
        return (min_lat, min_lon, max_lat, max_lon)

    def _fetch_json(self, url: str) -> dict[str, Any]:
        request = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=180) as response:
            raw = response.read().decode("utf-8")
        return json.loads(raw)

    def _build_bbox(self, district: DistrictFeature) -> str:
        min_lat, min_lon, max_lat, max_lon = district.bbox
        min_lat = max(NEPAL_BOUNDS[0], min_lat - 0.002)
        min_lon = max(NEPAL_BOUNDS[1], min_lon - 0.002)
        max_lat = min(NEPAL_BOUNDS[2], max_lat + 0.002)
        max_lon = min(NEPAL_BOUNDS[3], max_lon + 0.002)
        return f"{min_lat:.6f},{min_lon:.6f},{max_lat:.6f},{max_lon:.6f}"

    def _destination_queries(self) -> list[str]:
        return [
            f"""
[out:json][timeout:60];
(
  node["tourism"~"^({DESTINATION_TOURISM_VALUES})$"]["name"]({{bbox}});
  way["tourism"~"^({DESTINATION_TOURISM_VALUES})$"]["name"]({{bbox}});
  relation["tourism"~"^({DESTINATION_TOURISM_VALUES})$"]["name"]({{bbox}});
);
out center tags;
""",
            f"""
[out:json][timeout:60];
(
  node["historic"~"^({DESTINATION_HISTORIC_VALUES})$"]["name"]({{bbox}});
  way["historic"~"^({DESTINATION_HISTORIC_VALUES})$"]["name"]({{bbox}});
  relation["historic"~"^({DESTINATION_HISTORIC_VALUES})$"]["name"]({{bbox}});
);
out center tags;
""",
            f"""
[out:json][timeout:60];
(
  node["natural"~"^({DESTINATION_NATURAL_VALUES}|water)$"]["name"]({{bbox}});
  way["natural"~"^({DESTINATION_NATURAL_VALUES}|water)$"]["name"]({{bbox}});
  relation["natural"~"^({DESTINATION_NATURAL_VALUES}|water)$"]["name"]({{bbox}});
  node["water"~"^({DESTINATION_WATER_VALUES})$"]["name"]({{bbox}});
  way["water"~"^({DESTINATION_WATER_VALUES})$"]["name"]({{bbox}});
  relation["water"~"^({DESTINATION_WATER_VALUES})$"]["name"]({{bbox}});
  node["waterway"="waterfall"]["name"]({{bbox}});
  way["waterway"="waterfall"]["name"]({{bbox}});
  relation["waterway"="waterfall"]["name"]({{bbox}});
);
out center tags;
""",
            f"""
[out:json][timeout:60];
(
  node["leisure"~"^({DESTINATION_LEISURE_VALUES})$"]["name"]({{bbox}});
  way["leisure"~"^({DESTINATION_LEISURE_VALUES})$"]["name"]({{bbox}});
  relation["leisure"~"^({DESTINATION_LEISURE_VALUES})$"]["name"]({{bbox}});
);
out center tags;
""",
            f"""
[out:json][timeout:60];
(
  node["amenity"="place_of_worship"]["name"]({{bbox}});
  way["amenity"="place_of_worship"]["name"]({{bbox}});
  relation["amenity"="place_of_worship"]["name"]({{bbox}});
);
out center tags;
""",
        ]

    def _stay_query(self) -> str:
        return f"""
[out:json][timeout:60];
(
  node["tourism"~"^({STAY_TOURISM_VALUES})$"]["name"]({{bbox}});
  way["tourism"~"^({STAY_TOURISM_VALUES})$"]["name"]({{bbox}});
  relation["tourism"~"^({STAY_TOURISM_VALUES})$"]["name"]({{bbox}});
);
out center tags;
"""

    def _fetch_overpass_elements(self, query: str) -> list[dict[str, Any]]:
        errors: list[str] = []
        for endpoint in OSM_ENDPOINTS:
            try:
                request = Request(
                    endpoint,
                    data=urlencode({"data": query}).encode("utf-8"),
                    headers={"User-Agent": USER_AGENT},
                )
                with urlopen(request, timeout=180) as response:
                    raw = response.read().decode("utf-8")
                payload = json.loads(raw)
                return payload.get("elements", [])
            except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
                errors.append(f"{endpoint}: {exc}")
                time.sleep(1.2)
        raise RuntimeError("Overpass request failed across all endpoints: " + " | ".join(errors))

    def _fetch_overpass_elements_tiled(
        self,
        query_template: str,
        bbox: str,
        *,
        depth: int = 0,
    ) -> list[dict[str, Any]]:
        query = query_template.format(bbox=bbox)
        try:
            return self._fetch_overpass_elements(query)
        except RuntimeError:
            if depth >= 2:
                raise
            pieces = self._split_bbox(bbox)
            elements: list[dict[str, Any]] = []
            for piece in pieces:
                elements.extend(self._fetch_overpass_elements_tiled(query_template, piece, depth=depth + 1))
            return elements

    def _split_bbox(self, bbox: str) -> list[str]:
        min_lat, min_lon, max_lat, max_lon = [float(item) for item in bbox.split(",")]
        mid_lat = round((min_lat + max_lat) / 2, 6)
        mid_lon = round((min_lon + max_lon) / 2, 6)
        return [
            f"{min_lat:.6f},{min_lon:.6f},{mid_lat:.6f},{mid_lon:.6f}",
            f"{min_lat:.6f},{mid_lon:.6f},{mid_lat:.6f},{max_lon:.6f}",
            f"{mid_lat:.6f},{min_lon:.6f},{max_lat:.6f},{mid_lon:.6f}",
            f"{mid_lat:.6f},{mid_lon:.6f},{max_lat:.6f},{max_lon:.6f}",
        ]

    def _import_destinations_for_district(self, district: DistrictFeature) -> int:
        bbox = self._build_bbox(district)
        elements: list[dict[str, Any]] = []
        for query in self._destination_queries():
            elements.extend(self._fetch_overpass_elements_tiled(query, bbox))
        touched = 0
        seen_ids: set[tuple[str, int]] = set()
        seen_keys: set[tuple[str, int, int]] = set()

        for element in elements:
            element_identity = (str(element.get("type") or ""), int(element.get("id") or 0))
            if element_identity in seen_ids:
                continue
            seen_ids.add(element_identity)
            coords = self._element_coordinates(element)
            if coords is None:
                continue
            lon, lat = coords
            if not self._point_in_district(lon, lat, district):
                continue
            tags = element.get("tags") or {}
            name = (tags.get("name") or "").strip()
            if not self._is_valid_destination_candidate(name, tags):
                continue
            key = (self._normalize_name(name), round(lat, 4), round(lon, 4))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            self._upsert_destination_record(district, element, tags, lat, lon)
            touched += 1
        return touched

    def _import_stays_for_district(
        self,
        *,
        district: DistrictFeature,
        source: BudgetSource,
        reviewer: User | None,
        review_time,
    ) -> int:
        elements = self._fetch_overpass_elements_tiled(self._stay_query(), self._build_bbox(district))
        district_destinations = list(
            Destination.objects.filter(district__iexact=district.district)
            .exclude(category="District Guide")
            .only("id", "name", "district", "latitude", "longitude", "category")
        )
        if not district_destinations:
            return 0

        touched = 0
        seen_ids: set[tuple[str, int]] = set()
        seen_keys: set[tuple[str, int, int]] = set()

        for element in elements:
            element_identity = (str(element.get("type") or ""), int(element.get("id") or 0))
            if element_identity in seen_ids:
                continue
            seen_ids.add(element_identity)
            coords = self._element_coordinates(element)
            if coords is None:
                continue
            lon, lat = coords
            if not self._point_in_district(lon, lat, district):
                continue
            tags = element.get("tags") or {}
            name = (tags.get("name") or "").strip()
            if not self._is_valid_stay_candidate(name, tags):
                continue
            key = (self._normalize_name(name), round(lat, 4), round(lon, 4))
            if key in seen_keys:
                continue
            seen_keys.add(key)

            matched_destination = self._match_destination_for_stay(
                name=name,
                lat=lat,
                lon=lon,
                tags=tags,
                destinations=district_destinations,
            )
            if matched_destination is None:
                continue

            self._upsert_accommodation_record(
                destination=matched_destination,
                district=district,
                element=element,
                tags=tags,
                lat=lat,
                lon=lon,
                source=source,
                reviewer=reviewer,
                review_time=review_time,
            )
            touched += 1

        return touched

    def _upsert_destination_record(
        self,
        district: DistrictFeature,
        element: dict[str, Any],
        tags: dict[str, Any],
        lat: float,
        lon: float,
    ) -> Destination:
        name = (tags.get("name") or "").strip()
        candidates = Destination.objects.filter(name__iexact=name, district__iexact=district.district).exclude(
            category="District Guide"
        )
        existing = self._closest_existing_destination(candidates, lat, lon)
        category = self._category_for_tags(tags, name)
        defaults = {
            "province": district.province,
            "district": district.district,
            "latitude": lat,
            "longitude": lon,
            "category": category,
            "summary": self._destination_summary(name, category, district, tags),
            "image_url": self._image_for_destination(name, category, district.district),
            "elevation_m": self._elevation_from_tags(tags),
            "typical_duration": self._duration_for_category(category),
            "best_time_text": self._best_time_for_category(category),
            "difficulty": self._difficulty_for_category(category),
            "top_highlights_text": self._highlights_for_tags(category, district, tags),
            "permit_info": self._permit_info_for_category(category),
            "estimated_daily_cost_npr": self._daily_cost_for_category(category),
            "access_info": self._access_info_for_destination(district, name),
            "stay_info": (
                "Nearby stays are linked only when they fall close to this destination in the "
                "screened OpenStreetMap district import."
            ),
        }
        if existing is not None:
            if self._destination_is_imported_record(existing):
                for field, value in defaults.items():
                    setattr(existing, field, value)
            else:
                for field, value in defaults.items():
                    current_value = getattr(existing, field)
                    if field in {"latitude", "longitude"} and current_value in (None, ""):
                        setattr(existing, field, value)
                    elif field == "elevation_m" and current_value is None and value is not None:
                        setattr(existing, field, value)
                    elif field in {"summary", "top_highlights_text", "access_info", "stay_info"} and (
                        not current_value or self._text_looks_imported(str(current_value))
                    ):
                        setattr(existing, field, value)
                    elif field == "image_url" and not current_value:
                        setattr(existing, field, value)
            existing.save()
            return existing

        slug = self._unique_slug(name, district.district, element)
        return Destination.objects.create(
            slug=slug,
            name=name,
            **defaults,
        )

    def _upsert_accommodation_record(
        self,
        *,
        destination: Destination,
        district: DistrictFeature,
        element: dict[str, Any],
        tags: dict[str, Any],
        lat: float,
        lon: float,
        source: BudgetSource,
        reviewer: User | None,
        review_time,
    ) -> Accommodation:
        name = (tags.get("name") or "").strip()
        stay_type = self._accommodation_type(tags)
        defaults = {
            "destination": destination,
            "accommodation_type": stay_type,
            "area": self._area_for_stay(tags, district, destination),
            "nightly_cost_npr": self._nightly_cost_for_stay_type(stay_type),
            "summary": self._stay_summary(name, stay_type, district, destination),
            "amenities_text": self._amenities_text(tags, stay_type),
            "booking_notes": self._stay_booking_notes(tags),
            "price_source": source,
            "verification_status": VerificationStatus.APPROVED,
            "approved_by": reviewer,
            "approved_at": review_time,
            "last_verified_at": CAPTURED_ON,
            "evidence_note": self._stay_evidence_note(element, tags, destination),
        }
        existing_candidates = Accommodation.objects.filter(
            price_source=source,
            name__iexact=name,
            destination__district__iexact=district.district,
        ).select_related("destination")
        existing = self._closest_existing_accommodation(existing_candidates, lat, lon)
        if existing is not None:
            for field, value in defaults.items():
                setattr(existing, field, value)
            existing.save()
            return existing
        return Accommodation.objects.create(name=name, **defaults)

    def _closest_existing_destination(self, candidates, lat: float, lon: float) -> Destination | None:
        closest: tuple[float, Destination] | None = None
        for candidate in candidates:
            if candidate.latitude is None or candidate.longitude is None:
                return candidate
            distance = self._distance_km(lat, lon, float(candidate.latitude), float(candidate.longitude))
            if distance <= 1.5 and (closest is None or distance < closest[0]):
                closest = (distance, candidate)
        return closest[1] if closest else candidates.order_by("id").first()

    def _closest_existing_accommodation(self, candidates, lat: float, lon: float) -> Accommodation | None:
        closest: tuple[float, Accommodation] | None = None
        for candidate in candidates:
            if candidate.destination.latitude is None or candidate.destination.longitude is None:
                continue
            distance = self._distance_km(
                lat,
                lon,
                float(candidate.destination.latitude),
                float(candidate.destination.longitude),
            )
            if distance <= 2.0 and (closest is None or distance < closest[0]):
                closest = (distance, candidate)
        return closest[1] if closest else candidates.order_by("id").first()

    def _element_coordinates(self, element: dict[str, Any]) -> tuple[float, float] | None:
        if "lon" in element and "lat" in element:
            return float(element["lon"]), float(element["lat"])
        center = element.get("center") or {}
        if "lon" in center and "lat" in center:
            return float(center["lon"]), float(center["lat"])
        return None

    def _point_in_district(self, lon: float, lat: float, district: DistrictFeature) -> bool:
        min_lat, min_lon, max_lat, max_lon = district.bbox
        if lat < min_lat or lat > max_lat or lon < min_lon or lon > max_lon:
            return False
        for polygon in district.polygons:
            outer_ring = polygon[0]
            if not self._point_in_ring(lon, lat, outer_ring):
                continue
            inside_hole = any(self._point_in_ring(lon, lat, hole) for hole in polygon[1:])
            if not inside_hole:
                return True
        return False

    def _point_in_ring(self, x: float, y: float, ring: list[tuple[float, float]]) -> bool:
        inside = False
        j = len(ring) - 1
        for i in range(len(ring)):
            xi, yi = ring[i]
            xj, yj = ring[j]
            intersects = ((yi > y) != (yj > y)) and (
                x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi
            )
            if intersects:
                inside = not inside
            j = i
        return inside

    def _category_for_tags(self, tags: dict[str, Any], name: str) -> str:
        tourism = str(tags.get("tourism") or "").strip().lower()
        historic = str(tags.get("historic") or "").strip().lower()
        natural = str(tags.get("natural") or "").strip().lower()
        leisure = str(tags.get("leisure") or "").strip().lower()
        amenity = str(tags.get("amenity") or "").strip().lower()
        building = str(tags.get("building") or "").strip().lower()
        water = str(tags.get("water") or "").strip().lower()
        waterway = str(tags.get("waterway") or "").strip().lower()
        lower_name = self._normalize_name(name)

        if amenity == "place_of_worship" or tourism == "monastery" or building in {
            "church",
            "monastery",
            "mosque",
            "shrine",
            "temple",
        }:
            return "Spiritual"
        if historic or tourism in {"museum", "gallery"}:
            return "Heritage"
        if natural in {"peak", "glacier", "cliff", "ridge"} or "base camp" in lower_name:
            return "Adventure"
        if tourism == "zoo":
            return "Wildlife"
        if waterway == "waterfall" or natural in {"cave", "hot_spring", "spring", "water"} or water in {
            "lake",
            "reservoir",
        }:
            return "Nature"
        if leisure in {"park", "garden", "nature_reserve"}:
            return "Nature"
        return "Leisure"

    def _is_valid_destination_candidate(self, name: str, tags: dict[str, Any]) -> bool:
        if not self._looks_like_real_name(name):
            return False

        lower_name = self._normalize_name(name)
        if lower_name in GENERIC_DESTINATION_NAMES:
            return False
        if self._looks_enumerated_name(lower_name):
            return False
        if self._contains_any(lower_name, DESTINATION_BLACKLIST_KEYWORDS):
            return False

        tourism = str(tags.get("tourism") or "").strip().lower()
        historic = str(tags.get("historic") or "").strip().lower()
        leisure = str(tags.get("leisure") or "").strip().lower()
        natural = str(tags.get("natural") or "").strip().lower()
        amenity = str(tags.get("amenity") or "").strip().lower()
        water = str(tags.get("water") or "").strip().lower()
        waterway = str(tags.get("waterway") or "").strip().lower()
        detail_count = self._destination_detail_count(tags)
        category = self._category_for_tags(tags, name)

        if tourism == "attraction" and not self._has_destination_support(tags, lower_name):
            return False
        if natural in {"spring", "water"} and self._contains_any(lower_name, GENERIC_WATER_SOURCE_WORDS):
            return False
        if water in {"lake", "reservoir"} and not self._contains_any(lower_name, ("daha", "kund", "lake", "tal", "taal")):
            return False
        if amenity == "place_of_worship" and not self._has_spiritual_support(tags, lower_name):
            return False
        if waterway == "waterfall" and not self._contains_any(lower_name, ("falls", "jharana", "waterfall")):
            return False
        if amenity == "place_of_worship" and tourism != "monastery" and detail_count < 2:
            return False
        if leisure in {"garden", "park"} and detail_count < 2:
            return False
        if historic in {"memorial", "monument"} and detail_count < 2 and not self._contains_any(
            lower_name,
            ("archaeological", "durbar", "gate", "museum", "palace", "tower"),
        ):
            return False

        score = 0
        if tourism in {"museum", "zoo"}:
            score += 4
        elif tourism in {"gallery", "monastery", "viewpoint"}:
            score += 3
        elif tourism == "attraction":
            score += 2

        if historic:
            if historic in {"archaeological_site", "castle", "fort", "memorial", "monument", "palace", "ruins"}:
                score += 4
            else:
                score += 3

        if natural in {"cliff", "glacier", "peak", "ridge"}:
            score += 4
        elif natural in {"cave", "hot_spring", "spring"}:
            score += 3
        elif natural == "water":
            score += 2

        if water in {"lake", "reservoir"}:
            score += 4
        if waterway == "waterfall":
            score += 4

        if leisure in {"garden", "nature_reserve", "park"}:
            score += 3

        if amenity == "place_of_worship":
            score += 1
        if self._contains_any(lower_name, DESTINATION_NAME_KEYWORDS):
            score += 2
        if self._contains_any(lower_name, RELIGIOUS_NAME_KEYWORDS):
            score += 1

        score += min(detail_count, 3)
        threshold_by_category = {
            "Adventure": 4,
            "Heritage": 4,
            "Leisure": 4,
            "Nature": 4,
            "Spiritual": 5,
            "Wildlife": 3,
        }
        return score >= threshold_by_category.get(category, 4)

    def _destination_summary(
        self,
        name: str,
        category: str,
        district: DistrictFeature,
        tags: dict[str, Any],
    ) -> str:
        description = str(tags.get("description") or "").strip()
        if description:
            return description[:380]
        return (
            f"{name} is a screened {category.lower()} destination in {district.district}, "
            f"{district.province}, retained from community map data because it looks relevant for travelers."
        )

    def _image_for_destination(self, name: str, category: str, district_name: str) -> str:
        pool = IMAGE_POOLS.get(category, IMAGE_POOLS["default"])
        key = f"{district_name}|{category}|{name}".encode("utf-8")
        index = int(hashlib.sha256(key).hexdigest(), 16) % len(pool)
        return pool[index]

    def _duration_for_category(self, category: str) -> str:
        return {
            "Heritage": "Half day to 1 day",
            "Spiritual": "Half day to 1 day",
            "Nature": "1-2 days",
            "Wildlife": "1-2 days",
            "Adventure": "2-5 days",
            "Leisure": "Half day to 1 day",
        }.get(category, "1 day")

    def _best_time_for_category(self, category: str) -> str:
        return {
            "Heritage": "Year-round",
            "Spiritual": "Year-round",
            "Nature": "October-April|March-May",
            "Wildlife": "October-March|April",
            "Adventure": "March-May|October-November",
            "Leisure": "Year-round",
        }.get(category, "Year-round")

    def _difficulty_for_category(self, category: str) -> str:
        return {
            "Heritage": "Easy",
            "Spiritual": "Easy",
            "Nature": "Easy to Moderate",
            "Wildlife": "Easy",
            "Adventure": "Moderate",
            "Leisure": "Easy",
        }.get(category, "Easy")

    def _highlights_for_tags(
        self,
        category: str,
        district: DistrictFeature,
        tags: dict[str, Any],
    ) -> str:
        primary_type = (
            tags.get("tourism")
            or tags.get("historic")
            or tags.get("natural")
            or tags.get("water")
            or tags.get("waterway")
            or tags.get("leisure")
            or tags.get("amenity")
            or category
        )
        return (
            f"{IMPORTED_DESTINATION_MARKER}|"
            f"Primary type: {str(primary_type).replace('_', ' ')}|"
            f"District: {district.district}"
        )

    def _permit_info_for_category(self, category: str) -> str:
        if category == "Wildlife":
            return "Protected-area or park entry charges may apply. Confirm current local rules before travel."
        if category == "Adventure":
            return "Permit needs vary by route and protected area. Check current local and national requirements."
        if category in {"Heritage", "Spiritual"}:
            return "Entry fees or site-specific rules may apply. Confirm current visitor rules locally."
        return "Permit requirements vary by site. Confirm local access and entry rules before traveling."

    def _daily_cost_for_category(self, category: str) -> str:
        return {
            "Heritage": "NPR 1,500-4,500.",
            "Spiritual": "NPR 1,500-4,500.",
            "Nature": "NPR 2,500-6,500.",
            "Wildlife": "NPR 3,500-9,000.",
            "Adventure": "NPR 4,000-8,500.",
            "Leisure": "NPR 2,000-5,500.",
        }.get(category, "NPR 2,000-5,500.")

    def _access_info_for_destination(self, district: DistrictFeature, name: str) -> str:
        return (
            f"{name} is mapped inside {district.district}. Travel routes usually connect through "
            f"{district.headquarter} or the nearest road head, so confirm the final approach locally."
        )

    def _elevation_from_tags(self, tags: dict[str, Any]) -> int | None:
        raw = str(tags.get("ele") or "").strip().lower().replace("m", "").replace(",", "")
        if not raw:
            return None
        try:
            value = Decimal(raw)
        except Exception:
            return None
        if value < 0:
            return None
        return int(value)

    def _accommodation_type(self, tags: dict[str, Any]) -> str:
        tourism = str(tags.get("tourism") or "hotel").strip().replace("_", " ")
        label = tourism.title()
        if label == "Alpine Hut":
            return "Mountain Hut"
        if label == "Guest House":
            return "Guest House"
        if label == "Home Stay":
            return "Homestay"
        return label or "Hotel"

    def _nightly_cost_for_stay_type(self, stay_type: str) -> int:
        return {
            "Camp Site": 1000,
            "Chalet": 4200,
            "Guest House": 2000,
            "Homestay": 2200,
            "Hostel": 1200,
            "Hotel": 3200,
            "Mountain Hut": 1800,
            "Resort": 6500,
        }.get(stay_type, 2800)

    def _is_valid_stay_candidate(self, name: str, tags: dict[str, Any]) -> bool:
        if not self._looks_like_real_name(name):
            return False

        lower_name = self._normalize_name(name)
        if lower_name in GENERIC_STAY_NAMES:
            return False
        if self._looks_enumerated_name(lower_name):
            return False
        if self._contains_any(lower_name, STAY_BLACKLIST_KEYWORDS):
            return False

        stay_type = self._accommodation_type(tags)
        detail_count = self._stay_detail_count(tags)
        has_detail = detail_count > 0
        has_stay_label = self._contains_any(lower_name, STAY_NAME_KEYWORDS)

        if ("hostel" in lower_name or "hotel" in lower_name) and (
            self._contains_any(lower_name, ("boys", "girls", "staff", "student"))
            or re.search(r"\bgir\w*\b", lower_name)
            or re.search(r"\bboy\w*\b", lower_name)
        ):
            return False
        if stay_type in {"Camp Site", "Mountain Hut"} and not has_stay_label:
            return False
        if not has_stay_label and not has_detail and stay_type not in {"Camp Site", "Mountain Hut"}:
            return False
        if len(self._meaningful_tokens(lower_name)) <= 1 and not has_stay_label and detail_count < 2:
            return False

        score = {
            "Camp Site": 3,
            "Chalet": 3,
            "Guest House": 3,
            "Homestay": 3,
            "Hostel": 2,
            "Hotel": 3,
            "Mountain Hut": 3,
            "Resort": 4,
        }.get(stay_type, 2)
        if has_stay_label:
            score += 1
        if has_detail:
            score += min(detail_count, 2)
        if "base camp" in lower_name or stay_type in {"Camp Site", "Mountain Hut"}:
            score += 1

        threshold = 4 if stay_type == "Hostel" else 3
        return score >= threshold

    def _match_destination_for_stay(
        self,
        *,
        name: str,
        lat: float,
        lon: float,
        tags: dict[str, Any],
        destinations: list[Destination],
    ) -> Destination | None:
        if not destinations:
            return None

        stay_type = self._accommodation_type(tags)
        normalized_name = self._normalize_name(name)
        stay_tokens = self._meaningful_tokens(normalized_name)
        named_matches: list[tuple[float, int, Destination]] = []
        nearby_matches: list[tuple[float, Destination]] = []

        for destination in destinations:
            if destination.latitude is None or destination.longitude is None:
                continue
            distance = self._distance_km(lat, lon, float(destination.latitude), float(destination.longitude))
            nearby_matches.append((distance, destination))

            destination_name = self._normalize_name(destination.name)
            destination_tokens = self._meaningful_tokens(destination_name)
            overlap = len(stay_tokens & destination_tokens)
            if normalized_name == destination_name:
                named_matches.append((distance, 99, destination))
            elif overlap >= 2:
                named_matches.append((distance, overlap, destination))
            elif overlap >= 1 and ("base camp" in normalized_name or stay_type in {"Camp Site", "Mountain Hut"}):
                named_matches.append((distance, overlap, destination))

        if named_matches:
            named_matches.sort(key=lambda item: (item[0], -item[1], item[2].name))
            best_distance, _, best_destination = named_matches[0]
            if best_distance <= self._distance_threshold_km(stay_type, named_match=True):
                return best_destination

        if not nearby_matches:
            return None
        nearby_matches.sort(key=lambda item: (item[0], item[1].name))
        best_distance, best_destination = nearby_matches[0]
        if best_distance <= self._distance_threshold_km(stay_type, named_match=False):
            return best_destination
        return None

    def _distance_threshold_km(self, stay_type: str, *, named_match: bool) -> float:
        if stay_type in {"Camp Site", "Mountain Hut"}:
            return 35.0 if named_match else 28.0
        if stay_type in {"Chalet", "Resort"}:
            return 24.0 if named_match else 18.0
        return 18.0 if named_match else 14.0

    def _distance_km(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        radius_km = 6371.0
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        delta_phi = math.radians(lat2 - lat1)
        delta_lambda = math.radians(lon2 - lon1)
        a = (
            math.sin(delta_phi / 2) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
        )
        return radius_km * (2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)))

    def _area_for_stay(self, tags: dict[str, Any], district: DistrictFeature, destination: Destination) -> str:
        for key in ("addr:suburb", "addr:city", "addr:town", "addr:village", "addr:place", "addr:street"):
            value = str(tags.get(key) or "").strip()
            if value:
                return value[:120]
        return destination.name if destination.name else district.headquarter

    def _stay_summary(
        self,
        name: str,
        stay_type: str,
        district: DistrictFeature,
        destination: Destination,
    ) -> str:
        return (
            f"{name} is a screened {stay_type.lower()} linked to {destination.name} in "
            f"{district.district}, {district.province}."
        )

    def _amenities_text(self, tags: dict[str, Any], stay_type: str) -> str:
        amenities: list[str] = []
        if str(tags.get("internet_access") or "").lower() in {"yes", "wlan", "wifi"}:
            amenities.append("Wi-Fi")
        if str(tags.get("phone") or "").strip():
            amenities.append("Phone contact")
        if str(tags.get("website") or "").strip():
            amenities.append("Website listed")
        if str(tags.get("wheelchair") or "").lower() == "yes":
            amenities.append("Wheelchair access")
        if "Hostel" in stay_type:
            amenities.extend(["Budget beds", "Shared space"])
        elif "Resort" in stay_type:
            amenities.extend(["Private room", "On-site services"])
        elif stay_type in {"Camp Site", "Mountain Hut"}:
            amenities.extend(["Trail access", "Basic overnight support"])
        else:
            amenities.extend(["Private room", "Local stay support"])
        deduped = list(dict.fromkeys(item for item in amenities if item))
        return "|".join(deduped[:5]) or "Private room|Local stay support"

    def _stay_booking_notes(self, tags: dict[str, Any]) -> str:
        notes = [f"{IMPORTED_STAY_MARKER}; confirm current rate and availability locally."]
        if str(tags.get("website") or "").strip():
            notes.append(f"Website: {str(tags.get('website')).strip()}")
        if str(tags.get("phone") or "").strip():
            notes.append(f"Phone: {str(tags.get('phone')).strip()}")
        return " ".join(notes)

    def _stay_evidence_note(self, element: dict[str, Any], tags: dict[str, Any], destination: Destination) -> str:
        osm_url = f"https://www.openstreetmap.org/{element.get('type')}/{element.get('id')}"
        return (
            "Community-maintained listing imported from OpenStreetMap and attached to the nearest "
            f"relevant destination ({destination.name}). OSM record: {osm_url}. "
            "Use current local contact or booking channels to confirm availability."
        )

    def _destination_detail_count(self, tags: dict[str, Any]) -> int:
        detail_keys = (
            "description",
            "ele",
            "heritage",
            "image",
            "operator",
            "website",
            "wikidata",
            "wikipedia",
        )
        return sum(1 for key in detail_keys if str(tags.get(key) or "").strip())

    def _stay_detail_count(self, tags: dict[str, Any]) -> int:
        detail_keys = (
            "addr:city",
            "addr:street",
            "beds",
            "description",
            "email",
            "internet_access",
            "opening_hours",
            "phone",
            "rooms",
            "stars",
            "website",
        )
        return sum(1 for key in detail_keys if str(tags.get(key) or "").strip())

    def _has_destination_support(self, tags: dict[str, Any], lower_name: str) -> bool:
        return self._destination_detail_count(tags) > 0 or self._contains_any(lower_name, DESTINATION_NAME_KEYWORDS)

    def _has_spiritual_support(self, tags: dict[str, Any], lower_name: str) -> bool:
        building = str(tags.get("building") or "").strip().lower()
        return (
            self._destination_detail_count(tags) > 0
            or self._contains_any(lower_name, RELIGIOUS_NAME_KEYWORDS)
            or building in {"church", "monastery", "mosque"}
        )

    def _destination_is_imported_record(self, destination: Destination) -> bool:
        combined = " ".join(
            [
                destination.summary or "",
                destination.top_highlights_text or "",
                destination.access_info or "",
                destination.stay_info or "",
            ]
        )
        return self._text_looks_imported(combined) or destination.category == "District Guide"

    def _text_looks_imported(self, text: str) -> bool:
        return any(
            marker in text
            for marker in (
                "OpenStreetMap",
                IMPORTED_DESTINATION_MARKER,
                LEGACY_IMPORTED_DESTINATION_MARKER,
                LEGACY_IMPORTED_STAY_MARKER,
            )
        )

    def _looks_like_real_name(self, raw: str) -> bool:
        cleaned = " ".join(str(raw).strip().split())
        if len(cleaned) < 3:
            return False
        if not any(char.isalpha() for char in cleaned):
            return False
        if re.fullmatch(r"[\W_]+", cleaned):
            return False
        digit_count = sum(char.isdigit() for char in cleaned)
        alpha_count = sum(char.isalpha() for char in cleaned)
        if alpha_count == 0 or digit_count > alpha_count:
            return False
        return True

    def _looks_enumerated_name(self, lower_name: str) -> bool:
        return bool(
            re.fullmatch(r"[a-z]", lower_name)
            or re.fullmatch(r"[a-z]?\d+[a-z]?", lower_name)
            or re.search(r"\b(?:no|number)\.?\s*\d+\b", lower_name)
        )

    def _contains_any(self, text: str, keywords: tuple[str, ...] | set[str]) -> bool:
        return any(keyword in text for keyword in keywords)

    def _meaningful_tokens(self, raw: str) -> set[str]:
        return {
            token
            for token in re.findall(r"[a-z0-9]+", raw)
            if len(token) > 2 and token not in STAY_NAME_STOPWORDS
        }

    def _unique_slug(self, name: str, district_name: str, element: dict[str, Any]) -> str:
        slug_candidates = [
            slugify(name),
            slugify(f"{name}-{district_name}"),
            slugify(f"{name}-{district_name}-{element.get('type')}-{element.get('id')}"),
        ]
        for slug in slug_candidates:
            if slug and not Destination.objects.filter(slug=slug).exists():
                return slug
        return slugify(f"{name}-{district_name}-{element.get('id')}-{int(time.time())}")

    def _pretty_name(self, raw: str) -> str:
        parts = raw.replace("_", " ").split()
        return " ".join(part.capitalize() for part in parts)

    def _normalize_name(self, raw: str) -> str:
        return " ".join(str(raw).strip().lower().split())
