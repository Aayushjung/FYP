from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen


NTB_USER_AGENT = "guide-for-nepal-official-catalog/1.0"
GENERIC_META_SUMMARY = "Get official travel information about where to go and what to see to help you plan your next trip to Nepal."
GENERIC_OG_IMAGE = "https://admin.ntb.gov.np/image-cache?p=1200&s=6e4c967c27edfa0102ccd8f607b1714a"
NTB_URL_LIST = Path(__file__).resolve().parents[1] / "ntb_en_urls.txt"

EXTRA_DISCOVERY_URLS = {
    "https://ntb.gov.np/en/asan",
    "https://ntb.gov.np/en/bala-tripura-sundari--dolpa",
    "https://ntb.gov.np/en/barah-kshetra--sunsari-",
    "https://ntb.gov.np/en/dashamahavidhya-siddhapeeth",
    "https://ntb.gov.np/en/gandaki",
    "https://ntb.gov.np/en/garden-of-dreams",
    "https://ntb.gov.np/en/karnali",
    "https://ntb.gov.np/en/khaptad",
    "https://ntb.gov.np/en/lumbini",
    "https://ntb.gov.np/en/lumbini-nepal-birthplace-of-buddha",
    "https://ntb.gov.np/en/palpa",
    "https://ntb.gov.np/en/pharping",
    "https://ntb.gov.np/en/province-1",
    "https://ntb.gov.np/en/province-2",
    "https://ntb.gov.np/en/sudurpaschim",
    "https://ntb.gov.np/en/thamel",
    "https://ntb.gov.np/en/things-to-do/astrology",
    "https://ntb.gov.np/en/things-to-do/full-moon-concerts-at-kirateshwar",
    "https://ntb.gov.np/en/things-to-do/mountain-biking",
    "https://ntb.gov.np/en/things-to-do/mountain-flights",
    "https://ntb.gov.np/en/things-to-do/pashupatinath-bagmati-aarati",
    "https://ntb.gov.np/en/things-to-do/pashupatinath-tour",
}

BLOCKED_PATH_PARTS = (
    "/about-us",
    "/contact-us",
    "/event-search",
    "/latest-stories",
    "/latest-travel-updates",
    "/plan-your-trip/about-nepal/",
    "/plan-your-trip/before-you-come/",
    "/plan-your-trip/book/",
    "/plan-your-trip/trip-ideas/",
    "/things-to-do/",
    "/search",
)

BLOCKED_SLUG_WORDS = (
    "community-connect-2025",
    "echoes-of-the-vanishing-ice",
    "exploring-tharu-culture-in-chitwan-nepals-indigenous-heritage",
    "international-leopard-day",
    "janakpur-awaits",
    "jacarandas-in-bloom",
    "janakpur-and-vivah-panchami",
    "kopche-of-dhankuta-is-ready-to-welcome-tourists",
    "maurice-herzog-and-the-climb-of-annapurna",
    "nepal-premier-league-a-growing-catalyst-for-sports-tourism-in-nepal",
    "mundhum-trail-nepals-hidden-cultural-ridge-trek-in-2025",
    "must-see-national-parks-of-nepal",
    "one-more-step",
    "responsible-tourists",
    "sanyukta-shrestha",
    "tamu-lhosar-a-vibrant-journey-into-nepals-indigenous-heart",
    "the-beauty-of-pokhara-in-autumn",
    "the-glaciers-in-the-khumbu-region-of-nepal-himalaya",
    "the-rise-of-cake-mixing-ceremonies-in-nepal",
    "top-things-to-do-around-dhankuta",
    "top-trekking-destination-in-nepal",
    "travel-updates",
    "welcome-to-nepali-new-year",
    "why-visit-nepal-during-dashain",
)

IMAGE_OVERRIDES = {
    "pokhara": "https://admin.ntb.gov.np/image-cache/Pokhara_wvp_lt-1630391627.jpg?p=main&s=e212aa05a8f8f3dbd7b54b9ced827240",
    "kathmandu-valley": "https://admin.ntb.gov.np/image-cache/ktm-1629956090.jpg?p=main&s=349f6a072f2d42c55e52ac4d6756e2bb",
    "chitwan": "https://admin.ntb.gov.np/image-cache/chitwan-1624804397.jpg?p=main&s=b023d8e960fa7019abd155754220758f",
    "bardiya": "https://admin.ntb.gov.np/image-cache/junglesafari_ss_nature-1624432644.jpeg?p=main&s=f0c4e149eb3fc37c2787a8407adef4a4",
    "bharatpur": "https://admin.ntb.gov.np/image-cache/chitwan-1624804397.jpg?p=main&s=b023d8e960fa7019abd155754220758f",
    "dining-in-kathmandu": "https://admin.ntb.gov.np/image-cache/ktm-1629956090.jpg?p=main&s=349f6a072f2d42c55e52ac4d6756e2bb",
    "gandaki-province": "https://admin.ntb.gov.np/image-cache/Pokhara_wvp_lt-1630391627.jpg?p=main&s=e212aa05a8f8f3dbd7b54b9ced827240",
    "gokyo": "https://admin.ntb.gov.np/image-cache/Everest_tk_trekker_(5)-1630474503.jpg?p=main&s=b3b394de56eff78f9cdea1745015467b",
    "hiking": "https://admin.ntb.gov.np/image-cache/gurans_trekking_ar-1624440965.jpeg?p=main&s=066375a93f3fbb824c6e076b94ed33d9",
    "homestays": "https://admin.ntb.gov.np/image-cache/gurans_trekking_ar-1624440965.jpeg?p=main&s=066375a93f3fbb824c6e076b94ed33d9",
    "janakpur-and-vivah-panchami": "https://admin.ntb.gov.np/image-cache/janakpur_ss_lt-1624431003.jpeg?p=main&s=41b531ee1c9b0a39163dbffed27a47fd",
    "karnali-province": "https://admin.ntb.gov.np/image-cache/gurans_trekking_ar-1624440965.jpeg?p=main&s=066375a93f3fbb824c6e076b94ed33d9",
    "koshi-province": "https://admin.ntb.gov.np/image-cache/Everest_tk_trekker_(5)-1630474503.jpg?p=main&s=b3b394de56eff78f9cdea1745015467b",
    "lumbini-province": "https://admin.ntb.gov.np/image-cache/lumbini3-1624439583.jpg?p=main&s=4f3e5309191561bfc21cd7d530111c60",
    "mahendra-gupha": "https://admin.ntb.gov.np/image-cache/Pokhara_wvp_lt-1630391627.jpg?p=main&s=e212aa05a8f8f3dbd7b54b9ced827240",
    "meghauli": "https://admin.ntb.gov.np/image-cache/chitwan-1624804397.jpg?p=main&s=b023d8e960fa7019abd155754220758f",
    "mice": "https://admin.ntb.gov.np/image-cache/ktm-1629956090.jpg?p=main&s=349f6a072f2d42c55e52ac4d6756e2bb",
    "museums-in-nepal": "https://admin.ntb.gov.np/image-cache/ktm-1629956090.jpg?p=main&s=349f6a072f2d42c55e52ac4d6756e2bb",
    "panchakarma-treatment": "https://admin.ntb.gov.np/image-cache/vipassana_ss_meditation-1624440695.jpeg?p=main&s=6dba054d501961880648c0f9d8c079f4",
    "panchase": "https://admin.ntb.gov.np/image-cache/mountainviewing_pg_nature-1624432650.jpeg?p=main&s=f4c1d92459b87dafbf800dc867f0b392",
    "sudurpaschim-province": "https://admin.ntb.gov.np/image-cache/mountainviewing_pg_nature-1624432650.jpeg?p=main&s=f4c1d92459b87dafbf800dc867f0b392",
    "tentative-world-heritage-sites": "https://admin.ntb.gov.np/image-cache/ktm-1629956090.jpg?p=main&s=349f6a072f2d42c55e52ac4d6756e2bb",
    "unesco-world-heritage-sites": "https://admin.ntb.gov.np/image-cache/ktm-1629956090.jpg?p=main&s=349f6a072f2d42c55e52ac4d6756e2bb",
    "bagmati-province": "https://admin.ntb.gov.np/image-cache/ktm-1629956090.jpg?p=main&s=349f6a072f2d42c55e52ac4d6756e2bb",
}

NAME_OVERRIDES = {
    "boudha": "Boudhanath Stupa",
    "chitwan-national-park": "Chitwan National Park",
    "chitwan-national-park-": "Chitwan National Park",
    "davi-s-fall-&-gupteshwar": "Devi's Fall and Gupteshwar Cave",
    "khaptad-national-park-nepal": "Khaptad National Park",
    "gosaikunda-wetland-": "Gosaikunda Wetland",
    "lumbini": "Lumbini Sacred Garden",
    "lumbini--rupandehi": "Lumbini Sacred Garden",
    "lumbini-nepal-birthplace-of-buddha": "Lumbini Sacred Garden",
    "lumbini-the-birthplace-of-buddhism": "Lumbini Sacred Garden",
    "lo-manthang-monastery--mustang": "Lo Manthang",
    "mahendra-gupha": "Mahendra Cave",
    "manakamana-temple--gorkha": "Manakamana Temple",
    "maipokharai": "Maipokhari",
    "muktinath--mustang-": "Muktinath Temple",
    "muktinath--mustang": "Muktinath Temple",
    "nagarkot-sunrise-and-sunset": "Nagarkot",
    "pashupatinath": "Pashupatinath Temple",
    "rara": "Rara Lake",
    "taal-barahi--kaski": "Tal Barahi Temple",
    "tansen--palpa": "Tansen",
    "ugratara--dandeldhura": "Ugratara, Dadeldhura",
}

PROTECTED_AREA_LOCATIONS = {
    "annapurna-conservation-area": ("Annapurna Region", "Gandaki"),
    "api-nampa-conservation-area": ("Darchula", "Sudurpashchim"),
    "banke-national-park-": ("Banke", "Lumbini"),
    "bardiya": ("Bardiya", "Lumbini"),
    "blackbuck-conservation-area": ("Bardiya", "Lumbini"),
    "chitwan-national-park": ("Chitwan", "Bagmati"),
    "chitwan-national-park-": ("Chitwan", "Bagmati"),
    "dhorpatan-hunting-reserve": ("Baglung", "Gandaki"),
    "gaurishankar-conservation-area": ("Dolakha", "Bagmati"),
    "kanchenjunga-conservation-area-": ("Taplejung", "Koshi"),
    "khaptad-national-park-nepal": ("Bajhang", "Sudurpashchim"),
    "khaptad": ("Bajhang", "Sudurpashchim"),
    "koshi-tappu-wildlife-reserve": ("Sunsari", "Koshi"),
    "langtang-national-park": ("Rasuwa", "Bagmati"),
    "makalu-barun-national-park": ("Sankhuwasabha", "Koshi"),
    "manaslu-conservation-area": ("Gorkha", "Gandaki"),
    "parsa-national-park": ("Parsa", "Madhesh"),
    "rara-national-park": ("Mugu", "Karnali"),
    "sagarmatha-national-park": ("Solukhumbu", "Koshi"),
    "shey-phoksundo-national-park": ("Dolpa", "Karnali"),
    "shivapuri-nagarjun-national-park": ("Kathmandu", "Bagmati"),
    "shuklaphanta-national-park": ("Kanchanpur", "Sudurpashchim"),
}

DISTRICT_TO_PROVINCE = {
    "Achham": "Sudurpashchim",
    "Baglung": "Gandaki",
    "Banke": "Lumbini",
    "Bajhang": "Sudurpashchim",
    "Bajura": "Sudurpashchim",
    "Bardiya": "Lumbini",
    "Bhaktapur": "Bagmati",
    "Chitwan": "Bagmati",
    "Dadeldhura": "Sudurpashchim",
    "Dailekh": "Karnali",
    "Dang": "Lumbini",
    "Darchula": "Sudurpashchim",
    "Dhading": "Bagmati",
    "Dhanusha": "Madhesh",
    "Dolakha": "Bagmati",
    "Dolpa": "Karnali",
    "Doti": "Sudurpashchim",
    "Gorkha": "Gandaki",
    "Gulmi": "Lumbini",
    "Ilam": "Koshi",
    "Jumla": "Karnali",
    "Kailali": "Sudurpashchim",
    "Kanchanpur": "Sudurpashchim",
    "Kapilvastu": "Lumbini",
    "Kaski": "Gandaki",
    "Kathmandu": "Bagmati",
    "Kavrepalanchok": "Bagmati",
    "Kavre": "Bagmati",
    "Khotang": "Koshi",
    "Lalitpur": "Bagmati",
    "Lamjung": "Gandaki",
    "Mahottari": "Madhesh",
    "Makwanpur": "Bagmati",
    "Mugu": "Karnali",
    "Mustang": "Gandaki",
    "Myagdi": "Gandaki",
    "Parbat": "Gandaki",
    "Palpa": "Lumbini",
    "Parsa": "Madhesh",
    "Pyuthan": "Lumbini",
    "Rasuwa": "Bagmati",
    "Rupandehi": "Lumbini",
    "Sankhuwasabha": "Koshi",
    "Solukhumbu": "Koshi",
    "Sunsari": "Koshi",
    "Syangja": "Gandaki",
    "Tanahun": "Gandaki",
    "Taplejung": "Koshi",
}

KATHMANDU_CLUSTER = {
    "asan",
    "boudha",
    "budhanilkantha",
    "dakshinkali-",
    "dining-in-kathmandu",
    "garden-of-dreams",
    "kapan-monastery",
    "kathmandu",
    "kathmandu-durbar-square",
    "national-museum-of-nepal",
    "pharping",
    "pashupatinath",
    "swayambhunath",
    "thamel",
    "things-to-do/mountain-biking-in-kathmandu",
    "things-to-do/pashupatinath-bagmati-aarati",
    "things-to-do/pashupatinath-tour",
}

POKHARA_CLUSTER = {
    "accessible-tourism-trail-in-pokhara",
    "bindhyabasini--kaski",
    "boating-pokhara",
    "bungee-jumping-in-pokhara",
    "davi-s-fall-&-gupteshwar",
    "golf-in-pokhara",
    "hiking-in-pokhara",
    "mahendra-gupha",
    "museum-tour-in-pokhara",
    "mountain-views",
    "old-bazaar-&-bindyabasini",
    "paragliding-in-pokhara",
    "phewa-&-cluster-of-9-lakes",
    "pokhara",
    "sarangkot",
    "seti-river",
    "taal-barahi--kaski",
    "world-peace-pagoda",
    "zip-lining-in-pokhara",
}

EVEREST_CLUSTER = {
    "everest",
    "everest-base-camp",
    "gokyo",
    "khunde-&-khumjung",
    "namche-bazaar",
    "sagarmatha-national-park",
    "tengboche",
    "tengboche-monastery--solu",
}

JANAKPUR_CLUSTER = {
    "dhanushadham--janakpur",
    "janakpur",
    "janaki-mandir--janakpur--dhanusha",
    "mithila-art",
    "ponds-of-janakpur",
    "temple-tours",
}

CHITWAN_CLUSTER = {
    "beeshazar-and-associated-lakes",
    "bharatpur",
    "birdwatching-in-chitwan",
    "chepang-hill-trail",
    "chitwan",
    "chitwan-national-park",
    "chitwan-national-park-",
    "devghat--chitwan",
    "experiencing-wildlife",
    "find-tigers-in-chitwan-national-park-nepal",
    "local-cuisine",
    "meghauli",
    "sauraha",
    "tharu-culture",
}

LUMBINI_CLUSTER = {
    "lumbini",
    "lumbini--rupandehi",
    "lumbini-nepal-birthplace-of-buddha",
    "lumbini-province",
    "lumbini-the-birthplace-of-buddhism",
}

COUNTRYWIDE_ACTIVITY_CLUSTER = {
    "destination-wedding",
    "eight-thousanders",
    "festivals",
    "golf",
    "heritage-walk",
    "hiking",
    "homestays",
    "mice",
    "mid-hills",
    "museums-in-nepal",
    "natural-hot-water-springs-in-nepal",
    "pilgrimage-sites",
    "pilgrimage-tours",
    "protected-areas",
    "tentative-world-heritage-sites",
    "things-to-do/astrology",
    "things-to-do/ayurveda",
    "things-to-do/bird-watching",
    "things-to-do/bungee-jumping",
    "things-to-do/bunjee-jumping",
    "things-to-do/butterfly-watching",
    "things-to-do/canyoning",
    "things-to-do/cultural-tours",
    "things-to-do/faith-healing",
    "things-to-do/food-&-culinary",
    "things-to-do/full-moon-concerts-at-kirateshwar",
    "things-to-do/hot-air-balloon",
    "things-to-do/jungle-discovery",
    "things-to-do/mediation",
    "things-to-do/meditation",
    "things-to-do/meet-the-people",
    "things-to-do/motor-biking",
    "things-to-do/mountain-biking",
    "things-to-do/mountain-flights",
    "things-to-do/mountain-viewing",
    "things-to-do/mountaineering",
    "things-to-do/paragliding",
    "things-to-do/rafting-&-kayaking",
    "things-to-do/rafting-kayaking",
    "things-to-do/sky-diving",
    "things-to-do/traditional-crafts",
    "things-to-do/trekking",
    "things-to-do/village-tours",
    "things-to-do/yoga",
    "things-to-do/zip-flying",
    "unesco-world-heritage-sites",
    "wetlands",
}

PROVINCE_PAGE_LABELS = {
    "bagmati-province": ("Bagmati Province", "Bagmati"),
    "gandaki": ("Gandaki Province", "Gandaki"),
    "gandaki-province": ("Gandaki Province", "Gandaki"),
    "karnali": ("Karnali Province", "Karnali"),
    "karnali-province": ("Karnali Province", "Karnali"),
    "koshi-province": ("Koshi Province", "Koshi"),
    "lumbini-province": ("Lumbini Province", "Lumbini"),
    "madhesh-province": ("Madhesh Province", "Madhesh"),
    "province-1": ("Koshi Province", "Koshi"),
    "province-2": ("Madhesh Province", "Madhesh"),
    "provinces": ("Countrywide", "Nepal"),
    "sudurpaschim": ("Sudurpashchim Province", "Sudurpashchim"),
    "sudurpaschim-province": ("Sudurpashchim Province", "Sudurpashchim"),
}

LOCATION_OVERRIDES = {
    "annapurna": ("Annapurna Region", "Gandaki"),
    "bandipur": ("Tanahun", "Gandaki"),
    "beni": ("Myagdi", "Gandaki"),
    "bhaktapur": ("Bhaktapur", "Bagmati"),
    "changu-narayan-temple-": ("Bhaktapur", "Bagmati"),
    "cho-oyu": ("Solukhumbu", "Koshi"),
    "dhaulagiri": ("Myagdi", "Gandaki"),
    "ghalegaun-and-ghanpokhara": ("Lamjung", "Gandaki"),
    "ghandruk": ("Kaski", "Gandaki"),
    "ghodaghodi-lake-area": ("Kailali", "Sudurpashchim"),
    "international-mountain-museum": ("Kaski", "Gandaki"),
    "jagadishpur-reservoir": ("Kapilvastu", "Lumbini"),
    "kanchenjunga": ("Taplejung", "Koshi"),
    "kirtipur": ("Kathmandu", "Bagmati"),
    "kushma": ("Parbat", "Gandaki"),
    "lo-manthang-monastery--mustang": ("Mustang", "Gandaki"),
    "makalu": ("Sankhuwasabha", "Koshi"),
    "maipokharai": ("Ilam", "Koshi"),
    "mangalsen": ("Achham", "Sudurpashchim"),
    "mount-manaslu": ("Gorkha", "Gandaki"),
    "nagarkot-sunrise-and-sunset": ("Bhaktapur", "Bagmati"),
    "panchase": ("Kaski", "Gandaki"),
    "patan": ("Lalitpur", "Bagmati"),
    "patan-museum": ("Lalitpur", "Bagmati"),
    "rara": ("Mugu", "Karnali"),
    "ridi": ("Gulmi", "Lumbini"),
    "sirubari": ("Syangja", "Gandaki"),
    "tansen--palpa": ("Palpa", "Lumbini"),
    "ugratara--dandeldhura": ("Dadeldhura", "Sudurpashchim"),
}

NON_DESTINATION_PAGE_KEYS = {
    "bagmati-province",
    "birdwatching-in-chitwan",
    "boating-pokhara",
    "baglung",
    "camping",
    "cave-exploration",
    "chitwan",
    "destination-wedding",
    "dining-in-kathmandu",
    "eight-thousanders",
    "experiencing-wildlife",
    "festivals",
    "find-tigers-in-chitwan-national-park-nepal",
    "gandaki",
    "gandaki-province",
    "golf",
    "golf-in-pokhara",
    "heritage-walk",
    "hiking",
    "hiking-in-pokhara",
    "homestays",
    "karnali",
    "karnali-province",
    "koshi-province",
    "living-goddess-kumari",
    "local-cuisine",
    "lumbini-province",
    "madhesh-province",
    "mice",
    "mid-hills",
    "mithila-art",
    "mountain-views",
    "museums-in-bhaktapur",
    "museums-in-nepal",
    "natural-hot-water-springs-in-nepal",
    "panchakarma-treatment",
    "paragliding-in-pokhara",
    "pilgrimage-sites",
    "pilgrimage-tours",
    "protected-areas",
    "province-1",
    "province-2",
    "provinces",
    "shopping",
    "sky-diving-in-pokhara",
    "sound-meditation",
    "sound-meditation-and-healing",
    "sudurpaschim",
    "sudurpaschim-province",
    "temple-tours",
    "tentative-world-heritage-sites",
    "tharu-culture",
    "ultra-flight-aircraft",
    "unesco-world-heritage-sites",
    "wetlands",
    "zip-lining-in-pokhara",
    "bungee-jumping-in-pokhara",
}

EVENT_PAGE_TERMS = (
    "aarti",
    "aarati",
    "ashtami",
    "aunsi",
    "dashain",
    "festival",
    "gai jatra",
    "haritalika teej",
    "jatra",
    "jayanti",
    "krishna ashtami",
    "kumari",
    "kushe aunsi",
    "lhosar",
    "maghe sankranti",
    "mha puja",
    "nag panchami",
    "parva",
    "purnima",
    "sankranti",
    "sawane sankranti",
    "teej",
    "tihar",
    "udhauli",
    "vivah panchami",
    "yomari",
)


@dataclass(slots=True)
class OfficialCatalogPage:
    url: str
    slug: str
    name: str
    province: str
    district: str
    category: str
    summary: str
    image_url: str
    typical_duration: str
    best_time_text: str
    difficulty: str
    top_highlights_text: str
    permit_info: str
    estimated_daily_cost_npr: str
    access_info: str
    stay_info: str
    quality_score: int


def load_ntb_candidate_urls() -> list[str]:
    urls = set(EXTRA_DISCOVERY_URLS)
    if NTB_URL_LIST.exists():
        urls.update(
            normalize_ntb_url(line.strip())
            for line in NTB_URL_LIST.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    return sorted(url for url in urls if url and is_catalog_candidate(url))


def fetch_ntb_html(url: str, timeout: int = 25) -> str:
    request = Request(url, headers={"User-Agent": NTB_USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "ignore")


def parse_ntb_catalog_page(url: str, html_text: str) -> OfficialCatalogPage | None:
    canonical_url = normalize_ntb_url(_extract_meta(html_text, "property", "og:url") or url)
    if not is_catalog_candidate(canonical_url):
        return None

    page_key = _page_key(canonical_url)
    title = _clean_page_title(_extract_meta(html_text, "property", "og:title") or _extract_meta(html_text, "name", "title"))
    name = _mapping_lookup(NAME_OVERRIDES, page_key) or _extract_heading(html_text) or title or _title_from_slug(page_key)
    summary = _extract_summary(html_text)
    if not _should_keep_destination_page(page_key, name, summary):
        return None

    image_url, image_score = _extract_image(html_text, page_key, name)
    if not image_url:
        return None

    access_info = _extract_access_info(html_text, page_key, name)
    stay_info = _extract_stay_info(html_text, page_key, name)
    district, province = _infer_location(page_key, canonical_url, name, summary)
    category = _infer_category(page_key, name, summary)
    top_highlights_text = _build_highlights(name, summary, category)
    typical_duration = _typical_duration_for(page_key, category)
    best_time_text = _best_time_for(page_key, category)
    difficulty = _difficulty_for(page_key, category)
    permit_info = _permit_info_for(page_key, category)
    estimated_daily_cost_npr = _daily_cost_for(category)

    return OfficialCatalogPage(
        url=canonical_url,
        slug=_slug_from_name(name),
        name=name,
        province=province,
        district=district,
        category=category,
        summary=summary,
        image_url=image_url,
        typical_duration=typical_duration,
        best_time_text=best_time_text,
        difficulty=difficulty,
        top_highlights_text=top_highlights_text,
        permit_info=permit_info,
        estimated_daily_cost_npr=estimated_daily_cost_npr,
        access_info=access_info,
        stay_info=stay_info,
        quality_score=image_score + (3 if summary and summary != GENERIC_META_SUMMARY else 0),
    )


def is_catalog_candidate(url: str) -> bool:
    normalized = normalize_ntb_url(url)
    if not normalized:
        return False
    path = urlsplit(normalized).path.lower()
    if path in {"", "/", "/en"}:
        return False
    if not path.startswith("/en/"):
        return False
    if any(part in path for part in BLOCKED_PATH_PARTS):
        return False
    if any(word in path for word in BLOCKED_SLUG_WORDS):
        return False
    return True


def normalize_ntb_url(url: str) -> str:
    if not url:
        return ""
    unescaped = html.unescape(url.strip())
    if unescaped.startswith("//"):
        unescaped = f"https:{unescaped}"
    parts = urlsplit(unescaped)
    if not parts.scheme:
        return ""
    if parts.netloc.lower() != "ntb.gov.np":
        return ""
    normalized_path = re.sub(r"/+", "/", parts.path or "/")
    normalized_path = normalized_path.replace("/en/en/", "/en/")
    if normalized_path.endswith("/") and normalized_path != "/":
        normalized_path = normalized_path[:-1]
    return urlunsplit(("https", "ntb.gov.np", normalized_path, "", ""))


def _page_key(url: str) -> str:
    path = urlsplit(url).path.lower().strip("/")
    if path.startswith("en/"):
        return path[3:]
    return path


def _leaf_slug(page_key: str) -> str:
    if not page_key:
        return ""
    return page_key.rsplit("/", 1)[-1]


def _mapping_lookup(mapping, page_key: str):
    leaf_slug = _leaf_slug(page_key)
    return mapping.get(page_key) or mapping.get(leaf_slug)


def _matches_page_key(values: set[str], page_key: str) -> bool:
    leaf_slug = _leaf_slug(page_key)
    return page_key in values or leaf_slug in values


def _should_keep_destination_page(page_key: str, name: str, summary: str) -> bool:
    label_text = f"{page_key} {name}".lower()
    summary_text = summary.lower()

    if _matches_page_key(COUNTRYWIDE_ACTIVITY_CLUSTER, page_key):
        return False
    if _matches_page_key(NON_DESTINATION_PAGE_KEYS, page_key):
        return False
    if any(term in label_text for term in EVENT_PAGE_TERMS):
        return False
    if name.lower().endswith(" tourism") or " province tourism" in label_text:
        return False
    if name in DISTRICT_TO_PROVINCE and " district " in summary_text:
        return False
    return True


def _extract_meta(html_text: str, attr_name: str, attr_value: str) -> str:
    pattern = re.compile(
        rf'<meta\s+{attr_name}="{re.escape(attr_value)}"\s+content="([^"]+)"',
        re.IGNORECASE,
    )
    match = pattern.search(html_text)
    if not match:
        return ""
    return _clean_text(match.group(1))


def _extract_heading(html_text: str) -> str:
    for tag in ("h1", "h2"):
        match = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", html_text, re.IGNORECASE | re.DOTALL)
        if match:
            heading = _clean_text(match.group(1))
            if heading:
                return heading
    return ""


def _clean_page_title(raw_title: str) -> str:
    cleaned = _clean_text(raw_title)
    if not cleaned:
        return ""
    primary = cleaned.split("|")[0].strip()
    return primary or cleaned


def _extract_summary(html_text: str) -> str:
    meta_summary = _clean_text(_extract_meta(html_text, "property", "og:description"))
    if meta_summary and meta_summary != GENERIC_META_SUMMARY:
        return meta_summary

    for paragraph in _extract_paragraphs(html_text):
        if paragraph and paragraph != GENERIC_META_SUMMARY and len(paragraph) >= 60:
            return paragraph
    return meta_summary or "Official Nepal Tourism Board visitor guide."


def _extract_access_info(html_text: str, page_key: str, name: str) -> str:
    direct = _extract_labeled_text(html_text, ("Access:", "How to get there:", "Access"))
    if direct:
        return direct
    if _matches_page_key(COUNTRYWIDE_ACTIVITY_CLUSTER, page_key):
        return "This official NTB page is a countrywide travel idea or experience guide rather than a single-site access listing."
    return f"Consult the official Nepal Tourism Board guide for current access details, route conditions, and local transport context for {name}."


def _extract_stay_info(html_text: str, page_key: str, name: str) -> str:
    direct = _extract_labeled_text(
        html_text,
        ("Accommodation:", "Accommodation in", "Where to stay:", "Stay:"),
    )
    if direct:
        return direct
    if _matches_page_key(COUNTRYWIDE_ACTIVITY_CLUSTER, page_key):
        return "This official NTB entry covers a nationwide experience, so overnight choices depend on the specific destination you pair it with."
    if page_key.startswith("things-to-do/"):
        return f"Most visitors pair {name} with nearby city or destination stays rather than a dedicated overnight base."
    return f"Check nearby verified stays in and around {name}, or use the linked official NTB guide for local lodging context."


def _extract_labeled_text(html_text: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        pattern = re.compile(
            rf"{re.escape(label)}(?:&nbsp;)?(?:</span>)?(?:<span[^>]*>)?(.{{20,420}}?)(?:<br|</p|</div)",
            re.IGNORECASE | re.DOTALL,
        )
        match = pattern.search(html_text)
        if match:
            cleaned = _clean_text(match.group(1))
            if cleaned:
                return cleaned
    return ""


def _extract_paragraphs(html_text: str) -> list[str]:
    marker_index = html_text.find("sharethis-inline-share-buttons")
    body = html_text[marker_index:] if marker_index != -1 else html_text
    paragraphs: list[str] = []
    for match in re.finditer(r"<p[^>]*>(.*?)</p>", body, re.IGNORECASE | re.DOTALL):
        paragraph = _clean_text(match.group(1))
        if paragraph and paragraph not in paragraphs:
            paragraphs.append(paragraph)
    return paragraphs


def _extract_image(html_text: str, page_key: str, name: str) -> tuple[str, int]:
    hero_match = re.search(
        r"background-image:[^\"]*url\('([^']+)'\)[^\"]*\"[^>]*>.*?<h1[^>]*>(.*?)</h1>",
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    if hero_match:
        candidate = _clean_text(hero_match.group(1))
        heading = _clean_text(hero_match.group(2))
        if candidate and candidate != GENERIC_OG_IMAGE and heading:
            return candidate, 10

    heading_match = re.search(r"<h1[^>]*>(.*?)</h1>", html_text, re.IGNORECASE | re.DOTALL)
    if heading_match and _clean_text(heading_match.group(1)):
        heading_start = heading_match.start()
        prior_window = html_text[max(0, heading_start - 5000) : heading_start]
        background_matches = list(
            re.finditer(r"background-image:[^\"]*url\('([^']+)'\)", prior_window, re.IGNORECASE | re.DOTALL)
        )
        if background_matches:
            candidate = _clean_text(background_matches[-1].group(1))
            if candidate and candidate != GENERIC_OG_IMAGE:
                return candidate, 9

    image_override = _mapping_lookup(IMAGE_OVERRIDES, page_key)
    if image_override:
        return image_override, 8

    scored_candidates = _scored_image_candidates(html_text, page_key, name)
    if scored_candidates:
        best_score, best_url = max(scored_candidates)
        if best_score >= 6:
            return best_url, best_score
    return "", 0


def _scored_image_candidates(html_text: str, page_key: str, name: str) -> list[tuple[int, str]]:
    content_start = html_text.find("sharethis-inline-share-buttons")
    page_tokens = {
        token
        for token in re.split(r"[^a-z0-9]+", f"{page_key} {name}".lower())
        if len(token) >= 4 and token not in {"nepal", "tour", "board", "tourism"}
    }
    candidates: list[tuple[int, str]] = []
    for match in re.finditer(r"https://admin\.ntb\.gov\.np/image-cache/[^\"'\s]+p=main[^\"'\s]+", html_text, re.IGNORECASE):
        candidate_url = _clean_text(match.group(0))
        filename = urlsplit(candidate_url).path.rsplit("/", 1)[-1].lower()
        token_hits = sum(1 for token in page_tokens if token in filename)
        score = token_hits * 3
        if content_start != -1 and match.start() >= content_start:
            score += 3
        if candidate_url == GENERIC_OG_IMAGE:
            score = 0
        if score > 0:
            candidates.append((score, candidate_url))
    return candidates


def _infer_location(page_key: str, url: str, name: str, summary: str) -> tuple[str, str]:
    location_override = _mapping_lookup(LOCATION_OVERRIDES, page_key)
    if location_override:
        return location_override

    protected_area = _mapping_lookup(PROTECTED_AREA_LOCATIONS, page_key)
    if protected_area:
        return protected_area

    province_label = _mapping_lookup(PROVINCE_PAGE_LABELS, page_key)
    if province_label:
        district, province = province_label
        return district, province

    slug = _leaf_slug(page_key)
    if "--" in slug:
        parts = [part for part in slug.split("--") if part]
        district_label = _title_from_slug(parts[-1])
        province = DISTRICT_TO_PROVINCE.get(district_label)
        if province:
            return district_label, province

    if slug in KATHMANDU_CLUSTER or slug.startswith("things-to-do/pashupatinath"):
        return ("Kathmandu", "Bagmati")
    if slug in POKHARA_CLUSTER or slug.endswith("in-pokhara"):
        return ("Kaski", "Gandaki")
    if slug in EVEREST_CLUSTER:
        return ("Solukhumbu", "Koshi")
    if slug in CHITWAN_CLUSTER or slug.endswith("in-chitwan"):
        return ("Chitwan", "Bagmati")
    if slug in JANAKPUR_CLUSTER:
        return ("Dhanusha", "Madhesh")
    if slug in LUMBINI_CLUSTER:
        return ("Rupandehi", "Lumbini")

    if "mustang" in slug or slug in {"jomsom-muktinath", "lo-manthang-monastery--mustang", "rara"}:
        return ("Mustang", "Gandaki")
    if "gorkha" in slug or slug in {"gorkha", "manakamana-temple--gorkha"}:
        return ("Gorkha", "Gandaki")
    if "janakpur" in slug:
        return ("Dhanusha", "Madhesh")
    if "kathmandu" in slug:
        return ("Kathmandu", "Bagmati")
    if "pokhara" in slug:
        return ("Kaski", "Gandaki")
    if "lumbini" in slug:
        return ("Rupandehi", "Lumbini")

    summary_text = summary.lower()
    if "tanahun" in summary_text:
        return ("Tanahun", "Gandaki")
    if "kapilvastu" in summary_text:
        return ("Kapilvastu", "Lumbini")
    if "kailali" in summary_text:
        return ("Kailali", "Sudurpashchim")
    if "lalitpur" in summary_text:
        return ("Lalitpur", "Bagmati")
    if "bhaktapur" in summary_text:
        return ("Bhaktapur", "Bagmati")
    if "mugu" in summary_text:
        return ("Mugu", "Karnali")
    if _matches_page_key(COUNTRYWIDE_ACTIVITY_CLUSTER, page_key) or page_key.startswith("things-to-do/"):
        return ("Countrywide", "Nepal")
    return ("Countrywide", "Nepal")


def _infer_category(page_key: str, name: str, summary: str) -> str:
    text = f"{page_key} {name} {summary}".lower()
    if any(term in text for term in ("festival", "jatra", "aarati", "kumari", "puja", "parva", "lhosar", "teej")):
        return "Culture"
    if any(term in text for term in ("temple", "monastery", "stupa", "mandir", "mahadev", "pilgrimage", "spiritual")):
        return "Spiritual"
    if any(term in text for term in ("museum", "durbar", "heritage", "bazaar", "old town", "walk", "unesco")):
        return "Heritage"
    if any(term in text for term in ("national park", "wildlife", "reserve", "bird", "jungle", "safari")):
        return "Wildlife"
    if any(term in text for term in ("trek", "base camp", "mountaineering", "himal", "peak", "expedition")):
        return "Trekking"
    if any(term in text for term in ("zip", "bungee", "bungie", "paragliding", "canyoning", "rafting", "kayaking", "mountain biking", "motor biking", "sky diving", "ultra-flight")):
        return "Adventure"
    if any(term in text for term in ("wellness", "meditation", "yoga", "ayurveda", "panchakarma", "healing")):
        return "Wellness"
    if any(term in text for term in ("lake", "river", "wetland", "valley", "cave", "garden", "hot spring", "view", "nature")):
        return "Nature"
    if any(term in text for term in ("province", "countrywide", "trip ideas", "travel with children")):
        return "Leisure"
    return "Culture"


def _build_highlights(name: str, summary: str, category: str) -> str:
    fragments: list[str] = []
    working_summary = summary.replace(" and ", ", ").replace(" & ", ", ")
    for raw_part in re.split(r"[.;,]", working_summary):
        cleaned = raw_part.strip()
        if len(cleaned) >= 18:
            fragments.append(cleaned[0].upper() + cleaned[1:])
        if len(fragments) == 3:
            break

    if not fragments:
        fragments = [
            f"Official Nepal Tourism Board guide for {name}",
            f"{category} planning reference for visitors in Nepal",
            "Verified public image and summary sourced from NTB",
        ]
    elif len(fragments) == 1:
        fragments.append(f"{category} experience highlighted by Nepal Tourism Board")
        fragments.append("Use the official NTB guide for latest visitor details")
    elif len(fragments) == 2:
        fragments.append("Official NTB destination page for trip-planning context")
    return "|".join(fragment[:120] for fragment in fragments[:3])


def _typical_duration_for(page_key: str, category: str) -> str:
    text = page_key.lower()
    if category == "Trekking":
        if "base-camp" in text:
            return "10-14 days"
        if any(term in text for term in ("gokyo", "muktinath", "manaslu", "annapurna", "kanchenjunga")):
            return "5-12 days"
        return "3-7 days"
    if category == "Adventure":
        return "Half day to 2 days"
    if category == "Wildlife":
        return "2-3 days"
    if category in {"Heritage", "Spiritual"}:
        return "Half day to 1 day"
    if category == "Nature":
        return "1-3 days"
    if category == "Wellness":
        return "Half day to 2 days"
    return "1-3 days"


def _best_time_for(page_key: str, category: str) -> str:
    text = page_key.lower()
    if any(term in text for term in ("festival", "jatra", "dashain", "teej", "tihar")):
        return "Festival-season dates vary"
    if category == "Trekking":
        return "March-May|October-November"
    if category == "Wildlife":
        return "October-March|April-June"
    if category == "Adventure":
        return "September-May"
    if category == "Nature" and any(term in text for term in ("wetland", "reservoir", "lake")):
        return "October-March|April-May"
    if category == "Wellness":
        return "Year-round"
    return "Year-round|October-April"


def _difficulty_for(page_key: str, category: str) -> str:
    text = page_key.lower()
    if category == "Trekking":
        if "base-camp" in text or "kanchenjunga" in text or "manaslu" in text:
            return "Challenging"
        return "Moderate to Challenging"
    if category == "Adventure":
        return "Easy to Moderate"
    if category in {"Nature", "Wildlife"}:
        return "Easy to Moderate"
    return "Easy"


def _permit_info_for(page_key: str, category: str) -> str:
    text = page_key.lower()
    if any(term in text for term in ("national-park", "conservation-area", "wildlife-reserve", "wetland")):
        return "Protected-area entry rules or local visitor fees may apply. Confirm current NTB and local authority guidance before visiting."
    if category == "Trekking":
        return "Permit, park-entry, or local registration requirements can vary by trail. Confirm the current official guidance before departure."
    if category in {"Heritage", "Spiritual"}:
        return "Entry tickets or site-specific visitor rules may apply. Check the current official guidance before your visit."
    return "Confirm current local entry rules, opening times, and site restrictions before visiting."


def _daily_cost_for(category: str) -> str:
    if category == "Trekking":
        return "NPR 4,500-10,500 depending on permits, guides, and route logistics."
    if category == "Adventure":
        return "NPR 3,000-9,000 depending on activity packages and transport."
    if category == "Wildlife":
        return "NPR 3,000-8,000 depending on safari or reserve access."
    if category in {"Heritage", "Spiritual"}:
        return "NPR 1,800-4,500 for a day trip or short heritage visit."
    if category == "Wellness":
        return "NPR 2,500-6,500 depending on treatment, class, or retreat format."
    return "NPR 2,500-6,500 depending on transport, entry fees, and stay choices."


def _title_from_slug(slug: str) -> str:
    normalized = slug.replace("things-to-do/", "").replace("--", " ").replace("&", " and ")
    return " ".join(part.capitalize() for part in re.split(r"[-_/ ]+", normalized) if part)


def _slug_from_name(name: str) -> str:
    lowered = name.lower()
    normalized = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    return normalized[:120]


def _clean_text(raw_text: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", raw_text or "")
    cleaned = html.unescape(without_tags).replace("\xa0", " ")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()
