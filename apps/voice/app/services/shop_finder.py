"""Find real pharmacies near the user for nearby-live (Google Places API (New), or OpenStreetMap).

One search: resolve the location (browser coordinates, or the area the user typed), list nearby
pharmacies, keep only the ones with a phone number that is safe to dial, clean their names, rank
them and return the list. The raw map results are cached per location for 24 hours in a gitignored
file so repeated searches do not repeat paid lookups.

Logs carry counts only: never a phone number, a shop name or the user's location.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Final

import httpx
from loguru import logger

from app.core.india import (
    PhoneInfo,
    default_language_for_state,
    match_state,
    parse_city_state,
    parse_phone_field,
    std_code_for_city,
)

PLACES_NEARBY_URL: Final = "https://places.googleapis.com/v1/places:searchNearby"
PLACES_TEXT_URL: Final = "https://places.googleapis.com/v1/places:searchText"
OVERPASS_URL: Final = "https://overpass-api.de/api/interpreter"
NOMINATIM_URL: Final = "https://nominatim.openstreetmap.org/search"
# Generic client name only: no user or project details go to outside services.
USER_AGENT: Final = "SauPhone/0.1 (nearby pharmacy finder)"

NEARBY_FIELD_MASK: Final = ",".join(
    (
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.nationalPhoneNumber",
        "places.internationalPhoneNumber",
        "places.currentOpeningHours.openNow",
        "places.location",
    )
)
TEXT_FIELD_MASK: Final = "places.displayName,places.formattedAddress,places.location"

CACHE_TTL_S: Final = 24 * 3600
MAX_CACHE_KEYS: Final = 300
NAME_MAX: Final = 40
ADDRESS_MAX: Final = 60
HTTP_TIMEOUT_S: Final = 15.0
YOUR_LOCATION: Final = "Your location"
NEAR_PREFIX: Final = "near "


def place_name(label: str) -> str:
    """ "Near Tirupati" -> "Tirupati": the place itself, for sentences that add their own "near"."""
    text = label.strip()
    if text.lower().startswith(NEAR_PREFIX):
        text = text[len(NEAR_PREFIX) :].strip()
    return text


def near_phrase(label: str) -> str:
    """ "near Tirupati", or "near you" for the user's own location without a known city."""
    name = place_name(label)
    if not name or name.lower() in ("your location", "my location"):
        return "near you"
    return f"near {name}"


# Big chains are called after independents: their branches often route to a call centre.
CHAIN_KEYWORDS: Final[tuple[str, ...]] = (
    "apollo",
    "medplus",
    "med plus",
    "wellness forever",
    "netmeds",
    "1mg",
    "pharmeasy",
)
# Known chain call-centre lines (E.164). Extend as they are found.
CHAIN_CALL_CENTRES: Final[frozenset[str]] = frozenset({"+914067006700"})

_NAME_CUTS: Final = (" - ", " – ", " — ", "|", '"', "“", "”", "‘", "’")
_HOUSE_NUMBER_RE: Final = re.compile(
    r"^(?:(?:shop|plot|door|flat|h)\s*(?:no\.?|#)?\s*)?[\d\-/#.\s]+$", re.IGNORECASE
)


class LocationNotFound(Exception):
    """The typed area could not be found on the map."""


class ShopSearchFailed(Exception):
    """The map service did not answer."""


@dataclass(frozen=True, slots=True)
class ResolvedLocation:
    """Where to search, and what follows from it."""

    lat: float
    lng: float
    label: str
    city: str | None = None
    state: str | None = None
    std_code: str | None = None
    language: str = "hi-IN"
    source: str = "osm"


@dataclass(frozen=True, slots=True)
class RawPlace:
    """One pharmacy as the map service returned it (cached as-is)."""

    place_id: str
    name: str
    address: str
    lat: float
    lng: float
    phones: tuple[str, ...]
    open_now: bool | None
    source: str


@dataclass(frozen=True, slots=True)
class NearbyShop:
    """A pharmacy that may be called: cleaned name, normalised number, distance and rank facts."""

    id: str
    name: str
    address: str
    area: str
    lat: float
    lng: float
    distance_m: int
    phone: PhoneInfo
    open_now: bool | None
    is_chain: bool
    source: str

    def public_view(self, language: str) -> dict[str, Any]:
        """Shop object for events. The number is the shop's own public business listing."""
        return {
            "id": self.id,
            "name": self.name,
            "area": self.area,
            "address": self.address,
            "languages": [language],
            "is_demo": False,
            "lat": self.lat,
            "lng": self.lng,
            "distance_m": self.distance_m,
            "contact_phone": self.phone.e164,
        }


@dataclass(frozen=True, slots=True)
class NearbySearch:
    """Result of one search: the resolved location and every callable shop, best first."""

    location: ResolvedLocation
    shops: list[NearbyShop] = field(default_factory=list)
    found_places: int = 0


# ---------------------------------------------------------------------------------------------
# Pure helpers


def clean_shop_name(raw: str) -> str:
    """Cut map names at " - ", "|" or a quote; at most 40 characters. This is shown and spoken."""
    name = " ".join(raw.split()).strip(" \"'“”‘’")
    for cut in _NAME_CUTS:
        index = name.find(cut)
        if index > 0:
            name = name[:index]
    name = name.strip(" -,.:;")
    if len(name) > NAME_MAX:
        head = name[:NAME_MAX]
        space = head.rfind(" ")
        name = (head[:space] if space >= NAME_MAX // 2 else head).strip(" -,.:;")
    return name


def is_chain(name: str) -> bool:
    lowered = " ".join(name.lower().split())
    return any(keyword in lowered for keyword in CHAIN_KEYWORDS)


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    radius = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return round(2 * radius * math.asin(math.sqrt(a)))


def short_address(formatted: str, city: str | None) -> tuple[str, str]:
    """(short address, area) from a full address: the last two street-level parts."""
    parts = [part.strip() for part in formatted.split(",") if part.strip()]
    keep: list[str] = []
    for part in parts:
        lowered = part.lower()
        if lowered == "india" or match_state(part) is not None:
            continue
        if city and lowered == city.lower():
            continue
        if _HOUSE_NUMBER_RE.match(part):
            continue
        keep.append(part)
    tail = keep[-2:]
    address = ", ".join(tail)[:ADDRESS_MAX].strip(" ,") or (city or "")
    area = (tail[-1] if tail else city or "Nearby")[:80]
    return address, area


def _shop_id(place: RawPlace) -> str:
    return "nb-" + hashlib.sha256(f"{place.source}:{place.place_id}".encode()).hexdigest()[:12]


def pick_phone(phones: Sequence[str], local_std: str | None) -> PhoneInfo | None:
    """First dialable number: mobiles first, then local landlines. Never toll-free or far away."""
    infos: list[PhoneInfo] = []
    for raw in phones:
        for info in parse_phone_field(raw, local_std=local_std):
            if all(item.e164 != info.e164 for item in infos):
                infos.append(info)
    usable: list[PhoneInfo] = []
    for info in infos:
        if info.kind == "toll_free" or info.e164 in CHAIN_CALL_CENTRES:
            continue
        if info.kind == "landline" and local_std is not None and info.std_code != local_std:
            continue
        usable.append(info)
    usable.sort(key=lambda info: 0 if info.kind == "mobile" else 1)
    return usable[0] if usable else None


def rank_key(shop: NearbyShop) -> tuple[int, int, int]:
    """Open now first, independents before big chains, then distance."""
    return (0 if shop.open_now is True else 1, 1 if shop.is_chain else 0, shop.distance_m)


def select_shops(
    places: Sequence[RawPlace],
    *,
    origin_lat: float,
    origin_lng: float,
    local_std: str | None,
    city: str | None = None,
) -> list[NearbyShop]:
    """Keep shops with a dialable number, dedupe by number, drop shared call-centre lines, rank."""
    candidates: list[NearbyShop] = []
    for place in places:
        name = clean_shop_name(place.name)
        if not name:
            continue
        phone = pick_phone(place.phones, local_std)
        if phone is None:
            continue
        address, area = short_address(place.address, city)
        candidates.append(
            NearbyShop(
                id=_shop_id(place),
                name=name,
                address=address,
                area=area,
                lat=place.lat,
                lng=place.lng,
                distance_m=haversine_m(origin_lat, origin_lng, place.lat, place.lng),
                phone=phone,
                open_now=place.open_now,
                is_chain=is_chain(name),
                source=place.source,
            )
        )

    by_number: dict[str, list[NearbyShop]] = {}
    for shop in candidates:
        by_number.setdefault(shop.phone.e164, []).append(shop)
    kept: list[NearbyShop] = []
    for group in by_number.values():
        names = {shop.name.lower() for shop in group}
        if len(names) > 1 and any(shop.is_chain for shop in group):
            continue  # one number for several branches: a call centre, not a counter
        kept.append(min(group, key=rank_key))
    kept.sort(key=rank_key)
    return kept


def infer_city_state(places: Sequence[RawPlace]) -> tuple[str | None, str | None]:
    """Most common (city, state) among the shops' own addresses."""
    votes: Counter[tuple[str | None, str | None]] = Counter()
    for place in places:
        city, state = parse_city_state(place.address)
        if state is not None:
            votes[(city, state)] += 1
    if not votes:
        return None, None
    return votes.most_common(1)[0][0]


# ---------------------------------------------------------------------------------------------
# Parsers for each map service


def _lat_lng(location: Any) -> tuple[float, float] | None:
    if not isinstance(location, Mapping):
        return None
    lat, lng = location.get("latitude"), location.get("longitude")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return float(lat), float(lng)
    return None


def _display_text(item: Mapping[str, Any]) -> str:
    display = item.get("displayName")
    return str(display.get("text") or "") if isinstance(display, Mapping) else ""


def parse_places_nearby(data: Mapping[str, Any]) -> list[RawPlace]:
    """Places API (New) Nearby Search response -> RawPlace list."""
    out: list[RawPlace] = []
    for item in data.get("places") or []:
        if not isinstance(item, Mapping):
            continue
        coords = _lat_lng(item.get("location"))
        if coords is None:
            continue
        hours = item.get("currentOpeningHours")
        open_now = hours.get("openNow") if isinstance(hours, Mapping) else None
        phones = tuple(
            str(item[key]).strip()
            for key in ("internationalPhoneNumber", "nationalPhoneNumber")
            if isinstance(item.get(key), str) and str(item[key]).strip()
        )
        out.append(
            RawPlace(
                place_id=str(item.get("id") or ""),
                name=_display_text(item),
                address=str(item.get("formattedAddress") or ""),
                lat=coords[0],
                lng=coords[1],
                phones=phones,
                open_now=open_now if isinstance(open_now, bool) else None,
                source="google",
            )
        )
    return out


def parse_places_text(data: Mapping[str, Any], query: str) -> ResolvedLocation | None:
    """Places API (New) Text Search response -> the first match as a location."""
    for item in data.get("places") or []:
        if not isinstance(item, Mapping):
            continue
        coords = _lat_lng(item.get("location"))
        if coords is None:
            continue
        city, state = parse_city_state(str(item.get("formattedAddress") or ""))
        label = _display_text(item) or query
        return ResolvedLocation(
            lat=coords[0], lng=coords[1], label=label, city=city or label, state=state
        )
    return None


def _osm_address(tags: Mapping[str, Any]) -> str:
    state_pin = " ".join(str(p) for p in (tags.get("addr:state"), tags.get("addr:postcode")) if p)
    parts = [
        tags.get("addr:housenumber"),
        tags.get("addr:street"),
        tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
        tags.get("addr:city"),
        state_pin or None,
    ]
    return ", ".join(str(p) for p in parts if p)


def parse_overpass_pharmacies(data: Mapping[str, Any]) -> list[RawPlace]:
    """Overpass `amenity=pharmacy` elements with `phone` or `contact:phone` -> RawPlace list."""
    out: list[RawPlace] = []
    for element in data.get("elements") or []:
        if not isinstance(element, Mapping):
            continue
        tags = element.get("tags") or {}
        phones = tuple(
            str(tags[key]) for key in ("phone", "contact:phone") if str(tags.get(key) or "").strip()
        )
        if not phones:
            continue
        center = element.get("center")
        center = center if isinstance(center, Mapping) else {}
        lat = element.get("lat", center.get("lat"))
        lng = element.get("lon", center.get("lon"))
        if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
            continue
        out.append(
            RawPlace(
                place_id=f"{element.get('type', 'node')}/{element.get('id', '')}",
                name=str(tags.get("name:en") or tags.get("name") or ""),
                address=_osm_address(tags),
                lat=float(lat),
                lng=float(lng),
                phones=phones,
                open_now=None,
                source="osm",
            )
        )
    return out


def parse_overpass_areas(data: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Overpass `is_in` admin areas -> (city, state)."""
    by_level: dict[str, str] = {}
    for element in data.get("elements") or []:
        if not isinstance(element, Mapping):
            continue
        tags = element.get("tags") or {}
        level = str(tags.get("admin_level") or "")
        name = str(tags.get("name:en") or tags.get("name") or "")
        if level and name and level not in by_level:
            by_level[level] = name
    state_name = by_level.get("4")
    state = match_state(state_name) if state_name else None
    city = by_level.get("8") or by_level.get("6") or by_level.get("5")
    return city, state or state_name


def parse_nominatim(data: Any, query: str) -> ResolvedLocation | None:
    """Nominatim search response -> the first match as a location (keyless geocoding)."""
    if not isinstance(data, list) or not data or not isinstance(data[0], Mapping):
        return None
    first = data[0]
    try:
        lat, lng = float(first["lat"]), float(first["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    address = first.get("address") or {}
    city = (
        address.get("city")
        or address.get("town")
        or address.get("village")
        or address.get("county")
        or query
    )
    state_raw = address.get("state")
    state = match_state(state_raw) if isinstance(state_raw, str) else None
    return ResolvedLocation(lat=lat, lng=lng, label=query, city=str(city), state=state)


# ---------------------------------------------------------------------------------------------
# Cache


class JsonCache:
    """A small JSON file of {key: {"at": epoch_seconds, "value": ...}} with a 24 h lifetime."""

    def __init__(
        self,
        path: Path,
        *,
        ttl_s: float = CACHE_TTL_S,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._path = path
        self._ttl = ttl_s
        self._now = now

    def _load(self) -> dict[str, Any]:
        try:
            loaded = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _fresh(self, entry: Any, now: float) -> bool:
        return isinstance(entry, dict) and now - float(entry.get("at", 0)) <= self._ttl

    def get(self, key: str) -> Any:
        entry = self._load().get(key)
        if not isinstance(entry, dict) or not self._fresh(entry, self._now()):
            return None
        return entry.get("value")

    def set(self, key: str, value: Any) -> None:
        now = self._now()
        data = {k: v for k, v in self._load().items() if self._fresh(v, now)}
        data[key] = {"at": now, "value": value}
        if len(data) > MAX_CACHE_KEYS:
            oldest = sorted(data, key=lambda k: float(data[k].get("at", 0)))
            for old in oldest[: len(data) - MAX_CACHE_KEYS]:
                del data[old]
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._path)


# ---------------------------------------------------------------------------------------------
# The finder


class ShopFinder:
    """Resolve a location and list callable pharmacies around it."""

    def __init__(
        self,
        *,
        api_key: str,
        radius_m: int,
        cache_path: Path,
        client: httpx.AsyncClient | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._api_key = api_key.strip()
        self._radius_m = radius_m
        self._cache = JsonCache(cache_path, now=now)
        self._client = client

    @property
    def source(self) -> str:
        return "google" if self._api_key else "osm"

    async def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        try:
            if self._client is not None:
                response = await self._client.request(method, url, headers=headers, **kwargs)
            else:
                async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S) as client:
                    response = await client.request(method, url, headers=headers, **kwargs)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # Never log the query or headers: they can carry the key or the typed area.
            logger.warning("map service request failed ({}, {})", url, type(exc).__name__)
            raise ShopSearchFailed(type(exc).__name__) from exc

    def _google_headers(self, field_mask: str) -> dict[str, str]:
        return {"X-Goog-Api-Key": self._api_key, "X-Goog-FieldMask": field_mask}

    # -- location --------------------------------------------------------------------------

    async def resolve(
        self, *, lat: float | None = None, lng: float | None = None, query: str | None = None
    ) -> ResolvedLocation:
        """Coordinates from the browser win; otherwise geocode the typed area."""
        if lat is not None and lng is not None:
            return ResolvedLocation(lat=lat, lng=lng, label=YOUR_LOCATION, source=self.source)
        text = " ".join((query or "").split())
        if not text:
            raise LocationNotFound("no location")
        key = f"geo:{self.source}:{text.lower()}"
        cached = self._cache.get(key)
        if isinstance(cached, dict):
            return ResolvedLocation(**cached)
        found: ResolvedLocation | None
        if self._api_key:
            data = await self._request(
                "POST",
                PLACES_TEXT_URL,
                headers=self._google_headers(TEXT_FIELD_MASK),
                json={"textQuery": text, "regionCode": "IN", "languageCode": "en"},
            )
            found = parse_places_text(data, text)
        else:
            data = await self._request(
                "GET",
                NOMINATIM_URL,
                params={
                    "q": text,
                    "format": "jsonv2",
                    "countrycodes": "in",
                    "limit": "1",
                    "addressdetails": "1",
                },
            )
            found = parse_nominatim(data, text)
        if found is None:
            raise LocationNotFound("not found")
        found = replace(found, source=self.source)
        self._cache.set(key, asdict(found))
        return found

    async def _osm_city_state(self, lat: float, lng: float) -> tuple[str | None, str | None]:
        key = f"isin:{lat:.3f},{lng:.3f}"
        cached = self._cache.get(key)
        if isinstance(cached, list) and len(cached) == 2:
            return cached[0], cached[1]
        query = (
            f"[out:json][timeout:25];is_in({lat},{lng})->.a;"
            'area.a["boundary"="administrative"]["admin_level"~"^(4|5|6|8)$"];out tags;'
        )
        data = await self._request("POST", OVERPASS_URL, data={"data": query})
        city, state = parse_overpass_areas(data)
        self._cache.set(key, [city, state])
        return city, state

    # -- shops -----------------------------------------------------------------------------

    async def _places(self, location: ResolvedLocation) -> list[RawPlace]:
        key = f"near:{self.source}:{location.lat:.3f},{location.lng:.3f}:{self._radius_m}"
        cached = self._cache.get(key)
        if isinstance(cached, list):
            return [RawPlace(**{**item, "phones": tuple(item["phones"])}) for item in cached]
        if self._api_key:
            data = await self._request(
                "POST",
                PLACES_NEARBY_URL,
                headers=self._google_headers(NEARBY_FIELD_MASK),
                json={
                    "includedTypes": ["pharmacy"],
                    "maxResultCount": 20,
                    "rankPreference": "DISTANCE",
                    "regionCode": "IN",
                    "languageCode": "en",
                    "locationRestriction": {
                        "circle": {
                            "center": {"latitude": location.lat, "longitude": location.lng},
                            "radius": float(self._radius_m),
                        }
                    },
                },
            )
            places = parse_places_nearby(data)
        else:
            around = f"around:{self._radius_m},{location.lat},{location.lng}"
            query = (
                "[out:json][timeout:25];("
                f'node["amenity"="pharmacy"]({around});'
                f'way["amenity"="pharmacy"]({around});'
                ");out center tags;"
            )
            data = await self._request("POST", OVERPASS_URL, data={"data": query})
            places = parse_overpass_pharmacies(data)
        self._cache.set(key, [asdict(place) for place in places])
        return places

    async def search(
        self, *, lat: float | None = None, lng: float | None = None, query: str | None = None
    ) -> NearbySearch:
        """Resolve the location, then list callable pharmacies around it, best first."""
        location = await self.resolve(lat=lat, lng=lng, query=query)
        places = await self._places(location)
        city, state = location.city, location.state
        if state is None:
            if self._api_key:
                city, state = infer_city_state(places)
            else:
                city, state = await self._osm_city_state(location.lat, location.lng)
            city = city or location.city
        std_code = std_code_for_city(city)
        label = location.label
        if label == YOUR_LOCATION and city:
            label = f"Near {city}"
        location = replace(
            location,
            city=city,
            state=state,
            std_code=std_code,
            language=default_language_for_state(state),
            label=label,
        )
        shops = select_shops(
            places,
            origin_lat=location.lat,
            origin_lng=location.lng,
            local_std=std_code,
            city=city,
        )
        logger.info(
            "nearby search: source={} places={} callable={} std_known={}",
            self.source,
            len(places),
            len(shops),
            std_code is not None,
        )
        return NearbySearch(location=location, shops=shops, found_places=len(places))
