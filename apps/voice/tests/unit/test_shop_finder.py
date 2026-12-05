"""Shop finder: Places parsing, E.164, dedupe, STD filter, ranking, name cleaning, Overpass, cache.

Every network call is mocked with respx; nothing leaves the machine.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.core.india import (
    default_language_for_state,
    mask_phone,
    parse_city_state,
    parse_indian_phone,
    std_code_for_city,
)
from app.services.shop_finder import (
    NOMINATIM_URL,
    OVERPASS_URL,
    PLACES_NEARBY_URL,
    PLACES_TEXT_URL,
    JsonCache,
    LocationNotFound,
    RawPlace,
    ShopFinder,
    ShopSearchFailed,
    clean_shop_name,
    parse_places_nearby,
    select_shops,
)

TIRUPATI = (13.6288, 79.4192)


def _place(
    pid: str,
    name: str,
    *,
    intl: str | None = None,
    national: str | None = None,
    open_now: bool | None = True,
    dlat: float = 0.001,
    address: str = "Gandhi Road, Tirupati, Andhra Pradesh 517501, India",
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": pid,
        "displayName": {"text": name, "languageCode": "en"},
        "formattedAddress": address,
        "location": {"latitude": TIRUPATI[0] + dlat, "longitude": TIRUPATI[1]},
    }
    if intl:
        item["internationalPhoneNumber"] = intl
    if national:
        item["nationalPhoneNumber"] = national
    if open_now is not None:
        item["currentOpeningHours"] = {"openNow": open_now}
    return item


PLACES_FIXTURE: dict[str, Any] = {
    "places": [
        _place("p-chain", "Apollo Pharmacy", intl="+91 98490 11111", dlat=0.0005),
        _place("p-local", "Sri Venkateswara Medicals", intl="+91 877 222 3344", dlat=0.004),
        _place("p-mobile", "Lakshmi Medical Stores", national="098480 12345", dlat=0.002),
        _place("p-far", "Gujarat Line Pharmacy", intl="+91 79 2658 1234", dlat=0.001),
        _place("p-tollfree", "Helpline Pharma", intl="+91 1800 102 1234", dlat=0.001),
        _place("p-nophone", "No Phone Medicals", dlat=0.001),
        _place("p-dupe", "Lakshmi Medical Stores", intl="+91 98480 12345", dlat=0.003),
        _place(
            "p-closed", "Night Owl Chemist", intl="+91 99000 22222", open_now=False, dlat=0.0001
        ),
        _place(
            "p-long",
            "Medsers Pharmacy - Now in Ameerpet. All medicines available upto 20% discount",
            intl="+91 97000 33333",
            dlat=0.006,
        ),
    ]
}


def _places_ok() -> httpx.Response:
    return httpx.Response(200, json=PLACES_FIXTURE)


def _shops(local_std: str | None = "0877") -> list[Any]:
    places = parse_places_nearby(PLACES_FIXTURE)
    return select_shops(
        places, origin_lat=TIRUPATI[0], origin_lng=TIRUPATI[1], local_std=local_std, city="Tirupati"
    )


# ---------------------------------------------------------------------------------------------
# Pure parts


def test_places_response_parsing() -> None:
    places = parse_places_nearby(PLACES_FIXTURE)
    assert len(places) == 9
    chain = places[0]
    assert chain.place_id == "p-chain"
    assert chain.name == "Apollo Pharmacy"
    assert chain.phones == ("+91 98490 11111",)
    assert chain.open_now is True
    assert chain.source == "google"
    assert places[2].phones == ("098480 12345",)
    assert parse_places_nearby({}) == []
    assert (
        parse_places_nearby({"places": [{"id": "x", "displayName": {"text": "No location"}}]}) == []
    )


@pytest.mark.parametrize(
    ("raw", "e164", "kind"),
    [
        ("+91 98480 12345", "+919848012345", "mobile"),
        ("098480 12345", "+919848012345", "mobile"),
        ("9848012345", "+919848012345", "mobile"),
        ("+91-9848012345", "+919848012345", "mobile"),
        ("+91 877 222 3344", "+918772223344", "landline"),
        ("0877 222 3344", "+918772223344", "landline"),
        ("040-23456789", "+914023456789", "landline"),
        ("+91 79 2658 1234", "+917926581234", "landline"),
        ("1800 123 4567", "+9118001234567", "toll_free"),
        ("1860 500 0101", "+9118605000101", "toll_free"),
    ],
)
def test_e164_normalisation(raw: str, e164: str, kind: str) -> None:
    info = parse_indian_phone(raw)
    assert info is not None
    assert (info.e164, info.kind) == (e164, kind)


@pytest.mark.parametrize("raw", ["+1 415 555 0100", "12345", "", "abc", "0000000000"])
def test_invalid_numbers_are_rejected(raw: str) -> None:
    assert parse_indian_phone(raw) is None


def test_tirupati_std_filter_keeps_0877_and_mobiles_drops_079_and_1800() -> None:
    numbers = {shop.phone.e164 for shop in _shops("0877")}
    assert "+918772223344" in numbers  # local 0877 landline
    assert "+919848012345" in numbers  # mobile
    assert "+917926581234" not in numbers  # Ahmedabad 079 landline
    assert not any(n.startswith("+911800") or n.startswith("+911860") for n in numbers)


def test_unknown_city_accepts_any_landline_but_never_toll_free() -> None:
    numbers = {shop.phone.e164 for shop in _shops(None)}
    assert "+917926581234" in numbers
    assert not any(n.startswith("+911800") for n in numbers)


def test_only_shops_with_a_number_and_dedupe_by_number() -> None:
    shops = _shops()
    names = [shop.name for shop in shops]
    assert "No Phone Medicals" not in names
    assert names.count("Lakshmi Medical Stores") == 1
    assert len({shop.phone.e164 for shop in shops}) == len(shops)


def test_ranking_open_first_independents_before_chains_then_distance() -> None:
    shops = _shops()
    names = [shop.name for shop in shops]
    # Open independents by distance, then the open chain, then the closed shop last.
    assert names == [
        "Lakshmi Medical Stores",
        "Sri Venkateswara Medicals",
        "Medsers Pharmacy",
        "Apollo Pharmacy",
        "Night Owl Chemist",
    ]
    assert shops[3].is_chain is True
    assert shops[0].distance_m < shops[1].distance_m


def test_shared_number_between_a_chain_and_another_name_is_a_call_centre() -> None:
    places = [
        RawPlace(
            "a", "Apollo Pharmacy Branch 1", "", 13.6, 79.4, ("+91 98490 55555",), True, "google"
        ),
        RawPlace(
            "b", "Apollo Pharmacy Branch 2", "", 13.61, 79.4, ("+91 98490 55555",), True, "google"
        ),
        RawPlace("c", "Raju Medicals", "", 13.62, 79.4, ("+91 98490 66666",), True, "google"),
    ]
    shops = select_shops(places, origin_lat=13.6, origin_lng=79.4, local_std=None)
    assert [shop.name for shop in shops] == ["Raju Medicals"]


def test_known_chain_call_centre_line_is_skipped() -> None:
    places = [RawPlace("a", "MedPlus", "", 17.4, 78.4, ("040 6700 6700",), True, "google")]
    assert select_shops(places, origin_lat=17.4, origin_lng=78.4, local_std="040") == []


def test_name_cleaning() -> None:
    assert (
        clean_shop_name(
            "Medsers Pharmacy - Now in Ameerpet. All medicines available upto 20% discount"
        )
        == "Medsers Pharmacy"
    )
    assert clean_shop_name("Sai Medicals | 24x7") == "Sai Medicals"
    assert clean_shop_name('Balaji "Best" Chemists') == "Balaji"
    assert clean_shop_name("Raju's Medicals") == "Raju's Medicals"
    long_name = "Sree Lakshmi Venkateswara Medical and General Stores Pvt Ltd"
    cleaned = clean_shop_name(long_name)
    assert len(cleaned) <= 40
    assert long_name.startswith(cleaned)
    assert not cleaned.endswith(" ")


def test_shop_public_view_has_cleaned_name_short_address_and_distance() -> None:
    shop = next(s for s in _shops() if s.name == "Medsers Pharmacy")
    view = shop.public_view("te-IN")
    assert view["name"] == "Medsers Pharmacy"
    assert view["address"] == "Gandhi Road"
    assert view["area"] == "Gandhi Road"
    assert view["languages"] == ["te-IN"]
    assert view["is_demo"] is False
    assert view["distance_m"] > 600
    assert view["id"].startswith("nb-")
    assert view["contact_phone"] == "+919700033333"


def test_city_state_language_and_std_tables() -> None:
    assert parse_city_state("12-3-45, Gandhi Rd, Tirupati, Andhra Pradesh 517501, India") == (
        "Tirupati",
        "Andhra Pradesh",
    )
    assert default_language_for_state("Andhra Pradesh") == "te-IN"
    assert default_language_for_state("Telangana") == "te-IN"
    assert default_language_for_state("Karnataka") == "kn-IN"
    assert default_language_for_state("Maharashtra") == "hi-IN"
    assert default_language_for_state(None) == "hi-IN"
    assert std_code_for_city("Tirupati") == "0877"
    assert std_code_for_city("Hyderabad") == "040"
    assert std_code_for_city("Bangalore") == "080"
    assert std_code_for_city("Nowhere Town") is None
    assert mask_phone("+918772223344") == "***3344"


# ---------------------------------------------------------------------------------------------
# HTTP: Google Places and the Overpass fallback (respx)


@respx.mock
async def test_google_nearby_search_request_and_location_inference(tmp_path: Path) -> None:
    route = respx.post(PLACES_NEARBY_URL).mock(
        return_value=httpx.Response(200, json=PLACES_FIXTURE)
    )
    finder = ShopFinder(api_key="test-key", radius_m=2000, cache_path=tmp_path / "cache.json")
    result = await finder.search(lat=TIRUPATI[0], lng=TIRUPATI[1])

    sent = route.calls.last.request
    assert sent.headers["X-Goog-Api-Key"] == "test-key"
    assert sent.headers["X-Goog-FieldMask"] == (
        "places.id,places.displayName,places.formattedAddress,places.nationalPhoneNumber,"
        "places.internationalPhoneNumber,places.currentOpeningHours.openNow,places.location"
    )
    body = json.loads(sent.content)
    assert body["includedTypes"] == ["pharmacy"]
    assert body["locationRestriction"]["circle"]["radius"] == 2000.0
    assert result.location.city == "Tirupati"
    assert result.location.state == "Andhra Pradesh"
    assert result.location.std_code == "0877"
    assert result.location.language == "te-IN"
    assert result.location.label == "Near Tirupati"
    assert len(result.shops) == 5


@respx.mock
async def test_results_are_cached_per_location_for_24_hours(tmp_path: Path) -> None:
    route = respx.post(PLACES_NEARBY_URL).mock(
        return_value=httpx.Response(200, json=PLACES_FIXTURE)
    )
    clock = {"now": 1_000_000.0}
    finder = ShopFinder(
        api_key="k", radius_m=2000, cache_path=tmp_path / "c.json", now=lambda: clock["now"]
    )
    await finder.search(lat=TIRUPATI[0], lng=TIRUPATI[1])
    await finder.search(lat=TIRUPATI[0], lng=TIRUPATI[1])
    assert route.call_count == 1
    clock["now"] += 24 * 3600 + 1
    await finder.search(lat=TIRUPATI[0], lng=TIRUPATI[1])
    assert route.call_count == 2


@respx.mock
async def test_typed_area_is_geocoded_with_places_text_search(tmp_path: Path) -> None:
    text_route = respx.post(PLACES_TEXT_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "places": [
                    {
                        "displayName": {"text": "Tirupati"},
                        "formattedAddress": "Tirupati, Andhra Pradesh, India",
                        "location": {"latitude": TIRUPATI[0], "longitude": TIRUPATI[1]},
                    }
                ]
            },
        )
    )
    respx.post(PLACES_NEARBY_URL).mock(return_value=httpx.Response(200, json=PLACES_FIXTURE))
    finder = ShopFinder(api_key="k", radius_m=2000, cache_path=tmp_path / "c.json")
    result = await finder.search(query="Tirupati")
    assert json.loads(text_route.calls.last.request.content)["textQuery"] == "Tirupati"
    assert result.location.label == "Tirupati"
    assert result.location.state == "Andhra Pradesh"
    assert result.location.language == "te-IN"


@respx.mock
async def test_unknown_area_raises_location_not_found(tmp_path: Path) -> None:
    respx.post(PLACES_TEXT_URL).mock(return_value=httpx.Response(200, json={}))
    finder = ShopFinder(api_key="k", radius_m=2000, cache_path=tmp_path / "c.json")
    with pytest.raises(LocationNotFound):
        await finder.search(query="Zzqx Nowhere")


@respx.mock
async def test_map_service_error_raises_shop_search_failed(tmp_path: Path) -> None:
    respx.post(PLACES_NEARBY_URL).mock(return_value=httpx.Response(403, json={"error": {}}))
    finder = ShopFinder(api_key="k", radius_m=2000, cache_path=tmp_path / "c.json")
    with pytest.raises(ShopSearchFailed):
        await finder.search(lat=TIRUPATI[0], lng=TIRUPATI[1])


OVERPASS_PHARMACIES = {
    "elements": [
        {
            "type": "node",
            "id": 1,
            "lat": TIRUPATI[0] + 0.001,
            "lon": TIRUPATI[1],
            "tags": {
                "amenity": "pharmacy",
                "name": "Balaji Medicals - Since 1990",
                "phone": "+91 877 225 1234",
                "addr:street": "Tilak Road",
                "addr:city": "Tirupati",
            },
        },
        {
            "type": "way",
            "id": 2,
            "center": {"lat": TIRUPATI[0] + 0.002, "lon": TIRUPATI[1]},
            "tags": {"amenity": "pharmacy", "name": "Ravi Chemist", "contact:phone": "98490 77777"},
        },
        {
            "type": "node",
            "id": 3,
            "lat": TIRUPATI[0],
            "lon": TIRUPATI[1],
            "tags": {"amenity": "pharmacy", "name": "No Number Pharmacy"},
        },
    ]
}
OVERPASS_AREAS = {
    "elements": [
        {"type": "area", "tags": {"admin_level": "4", "name": "Andhra Pradesh"}},
        {"type": "area", "tags": {"admin_level": "8", "name": "Tirupati"}},
    ]
}


@respx.mock
async def test_overpass_fallback_without_a_google_key(tmp_path: Path) -> None:
    def _answer(request: httpx.Request) -> httpx.Response:
        query = request.content.decode()
        if "is_in" in query:
            return httpx.Response(200, json=OVERPASS_AREAS)
        assert "amenity" in query and "pharmacy" in query and "around%3A2000" in query
        return httpx.Response(200, json=OVERPASS_PHARMACIES)

    route = respx.post(OVERPASS_URL).mock(side_effect=_answer)
    google = respx.post(PLACES_NEARBY_URL)
    finder = ShopFinder(api_key="", radius_m=2000, cache_path=tmp_path / "c.json")
    result = await finder.search(lat=TIRUPATI[0], lng=TIRUPATI[1])

    assert google.call_count == 0
    assert route.call_count == 2
    assert finder.source == "osm"
    assert result.location.state == "Andhra Pradesh"
    assert result.location.std_code == "0877"
    assert [shop.name for shop in result.shops] == ["Balaji Medicals", "Ravi Chemist"]
    assert {shop.phone.e164 for shop in result.shops} == {"+918772251234", "+919849077777"}
    assert all(shop.source == "osm" for shop in result.shops)


@respx.mock
async def test_keyless_typed_area_uses_nominatim(tmp_path: Path) -> None:
    nominatim = respx.get(NOMINATIM_URL).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "lat": str(TIRUPATI[0]),
                    "lon": str(TIRUPATI[1]),
                    "address": {"city": "Tirupati", "state": "Andhra Pradesh"},
                }
            ],
        )
    )
    respx.post(OVERPASS_URL).mock(return_value=httpx.Response(200, json=OVERPASS_PHARMACIES))
    finder = ShopFinder(api_key="", radius_m=2000, cache_path=tmp_path / "c.json")
    result = await finder.search(query="Tirupati")
    request = nominatim.calls.last.request
    assert request.url.params["countrycodes"] == "in"
    assert "SauPhone" in request.headers["User-Agent"]
    assert result.location.language == "te-IN"
    assert len(result.shops) == 2


def test_json_cache_expiry_and_atomic_file(tmp_path: Path) -> None:
    clock = {"now": 100.0}
    cache = JsonCache(tmp_path / "x" / "cache.json", ttl_s=10, now=lambda: clock["now"])
    cache.set("a", [1, 2])
    assert cache.get("a") == [1, 2]
    clock["now"] = 111.0
    assert cache.get("a") is None
    assert not (tmp_path / "x" / "cache.tmp").exists()
