"""The keyless demo page: served by the app, self-contained, honest about being a demo."""

from __future__ import annotations

import mimetypes
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import STATIC_DIR, create_app
from app.settings import Settings

ASSETS = ("app.js", "family.js", "motion.js", "reducer.js", "speech.js", "styles.css")
ALLOWED_URLS = {"http://www.w3.org/2000/svg"}  # the SVG namespace inside the inline favicon


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "app_mode": "demo",
        "live_dial_enabled": False,
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        "allowlist_path": str(tmp_path / "missing_allowlist.csv"),
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    app = create_app(make_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
    await app.state.hunts.shutdown()


def read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


async def test_page_and_assets_are_served(client: AsyncClient) -> None:
    page = await client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "Sau Phone" in page.text
    assert '<script type="module" src="app.js">' in page.text

    for name in ASSETS:
        response = await client.get(f"/{name}")
        assert response.status_code == 200, name
        expected = "text/css" if name.endswith(".css") else "javascript"
        assert expected in response.headers["content-type"], name


async def test_file_types_survive_a_bad_windows_registry(tmp_path: Path) -> None:
    """A Windows registry can map .js and .css to text/plain; the page must still load."""
    mimetypes.add_type("text/plain", ".js")
    mimetypes.add_type("text/plain", ".css")
    app = create_app(make_settings(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        assert "javascript" in (await http.get("/app.js")).headers["content-type"]
        assert (await http.get("/styles.css")).headers["content-type"].startswith("text/css")
        font = await http.get("/fonts/inter-latin-wght-normal.woff2")
        assert font.status_code == 200
        assert font.headers["content-type"] == "font/woff2"
    await app.state.hunts.shutdown()


async def test_api_routes_still_win_over_the_static_mount(client: AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    config = (await client.get("/api/config")).json()
    assert config["mode"] == "demo"
    assert {s["id"] for s in config["demo_scenarios"]} == {"found", "not_found", "provider_down"}
    missing = await client.get("/api/does-not-exist")
    assert missing.status_code == 404


def test_every_element_id_used_by_the_script_exists_in_the_page() -> None:
    html = read("index.html")
    used = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', read("app.js")))
    declared = set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', html))
    assert used, "no element ids found; the pattern in this test is out of date"
    assert used <= declared, f"ids missing from index.html: {sorted(used - declared)}"


def test_page_is_self_contained() -> None:
    """No CDN, font or script from another host: it must work offline inside one container."""
    for name in ("index.html", *ASSETS):
        urls = set(re.findall(r"https?://[^\s\"'<>)]+", read(name)))
        if name == "family.js":
            # Destinations of user-initiated links only. Neither service is loaded by the app.
            assert urls == {"https://www.google.com/maps/search/", "https://wa.me/"}
            assert "fetch(" not in read(name) and "window.open(" not in read(name)
        else:
            assert urls <= ALLOWED_URLS, f"{name} reaches out to {sorted(urls - ALLOWED_URLS)}"


def test_page_says_it_is_a_demo() -> None:
    """INV-8: demo mode and simulated shops are always labelled."""
    html = read("index.html")
    assert "Demo mode" in html and "simulated" in html
    assert "Simulated" in read("app.js")


def test_no_em_dashes_in_user_facing_copy() -> None:
    for name in ("index.html", "app.js"):
        assert "—" not in read(name), f"em dash in {name}"


def test_page_never_builds_html_from_strings() -> None:
    """Captions and names are shown as text nodes; innerHTML would turn them into markup."""
    script = read("app.js") + read("motion.js") + read("speech.js") + read("reducer.js")
    assert "innerHTML" not in script
    assert "insertAdjacentHTML" not in script
    assert "document.write" not in script


def test_nearby_live_page_is_honest_and_asks_before_using_location() -> None:
    """ADR-020: the banner, REAL CALL label and consent outcomes; location only on a click."""
    script = read("app.js")
    html = read("index.html")
    assert "${shops} ${verb}. Each one is asked for permission first." in script
    assert '"will be called"' in script and '"are being called"' in script
    assert "LIVE: NEARBY SHOPS" in script
    assert '"REAL CALL"' in script
    for label in ('"Declined"', '"No consent"', '"Automated line"'):
        assert label in script
    assert "Call the shop to reserve" in script
    assert 'id="locBtn"' in html and "Use my location" in html
    # Geolocation is requested only inside the click handler, never on load.
    assert script.count("navigator.geolocation.getCurrentPosition") == 1
    handler = script.split("async function useMyLocation()", 1)[1].split("\nfunction ", 1)[0]
    assert "getCurrentPosition" in handler
    assert 'ui.locBtn.addEventListener("click"' in script
    assert '"X-Live-Code"' in script


async def test_config_reports_the_active_mode(client: AsyncClient) -> None:
    cfg = (await client.get("/api/config")).json()
    assert cfg["live_mode"] == "demo"
    assert cfg["nearby_live"] is False


def test_sarvam_backend_tiles_say_call_placed_then_result_received() -> None:
    """ADR-021 + P1-6: Sarvam calls report only at the end, and the page says so: the tile shows
    'Call placed · mm:ss · notes appear when the call ends', and cancel says 'Stop new calls'."""
    script = read("app.js")
    assert 'app.config.call_backend === "sarvam"' in script
    assert r"`Call placed \u00b7 ${clock} \u00b7 notes appear when the call ends`" in script
    assert "Date.parse(call.dialed_at" in script  # counted from submission, not a fake answer
    assert '"Dialing"' not in script and "`Talking ${formatClock(" not in script
    assert 'const RESULT_RECEIVED = "Result received";' in script
    assert '"Stop new calls"' in script
    assert "Notes appear when each call ends." in script
    assert '"REAL CALL"' in script


def test_each_result_shows_what_the_shop_confirmed() -> None:
    """Read-back, shop reply, time, quantity, price and hold, using server-verified quotes only."""
    script = read("app.js")
    panel = script.split("function proofPanel(call) {", 1)[1].split("\n}\n", 1)[0]
    quotes = script.split("function proofQuotes(call) {", 1)[1].split("\n}\n", 1)[0]
    assert '"What the shop confirmed"' in panel
    for label in ('"Read back"', '"Shop replied"', '"Time"', '"Quantity"', '"Price per unit"',
                  '"Hold"'):  # fmt: skip
        assert label in panel, label
    assert 'h("q", { lang }, readback)' in panel and 'h("q", { lang }, reply)' in panel
    assert '"No verified reply"' in panel
    assert 'e.field === "readback"' in quotes and 'e.field === "readback_reply"' in quotes
    assert "String(result.price_inr)" not in quotes  # never match a price substring client-side
    assert '"English translation"' in panel  # Sarvam transcripts are the provider's English
    assert (
        'view.fullBtn.textContent = hasProof ? "View evidence" : "View full conversation";'
        in script
    )
    assert "fill(ui.convoProof, proof);" in script
    assert 'PROOF_STATUSES = new Set(["confirmed", "available", "needs_check"])' in script
    # A needs-check tile still shows its reason on the tile and first inside the proof dialog.
    assert "Needs a check before you rely on it" in script
    assert "proof-reason" in panel
    assert "English translation of the call" in read("index.html")
    assert "${money(result.price_inr)} each" in script
    assert "(unit price not confirmed)" in script


def test_nearby_page_confirms_the_shop_list_before_any_call() -> None:
    """Nothing is dialled until "Call these N shops"; the hunt sends the confirmed plan."""
    script = read("app.js")
    assert "/api/nearby/locate" in script and "nearby_plan_id: planId" in script
    assert "`Call these ${n} shops`" in script
    assert "Nothing is called until you press the button." in script
    assert "phone ending ${shop.phone_last4}" in script
    # My location against a different named place: both shown, the user picks.
    assert 'found.status === "choose_location"' in script
    assert 'prefer: "gps"' in script and 'prefer: "area"' in script
    # More shops only when the server still has uncalled ones today.
    assert "Call more shops nearby?" in read("index.html")
    assert "found.callable" in script and "offerMoreShops" in script


def test_nearby_copy_is_honest_and_names_no_real_place() -> None:
    script = read("app.js")
    page = read("index.html")
    assert "Live search: ${calls.length} real nearby" in script
    assert '"will be called"' in script  # before the hunt
    assert "and tells you who has it and the price." in script  # ALLOW_HOLDS=false headline
    assert "Ameerpet" not in page and "Tirupati" not in page
    nearby_samples = script.split("const NEARBY_SAMPLES")[1].split("];")[0]
    assert " near " not in nearby_samples and "ke paas" not in nearby_samples
    assert "<your area>" not in script and "<your area>" not in page
    assert "apne ilake ke paas" in page and "near your area" in page


def test_tile_transcript_scrolls_follows_live_turns_and_opens_in_full() -> None:
    script = read("app.js")
    page = read("index.html")
    styles = read("styles.css")
    caps_rule = styles.split(".caps {")[1].split("}")[0]
    assert "overflow-y: auto" in caps_rule
    assert "MAX_CAPTIONS_PER_TILE" not in script  # every turn is kept, none dropped
    # Follow the newest turn only while the reader is at the bottom.
    assert "view.pinned = isAtBottom(caps)" in script
    assert "if (pinned) container.scrollTop = container.scrollHeight" in script
    # Full conversation: a native modal dialog (focus kept inside, Esc closes it).
    assert '<dialog id="convoDialog"' in page and 'aria-labelledby="convoTitle"' in page
    assert '"View full conversation"' in script and "showModal()" in script
    assert 'role="log"' in page and 'id="convoClose"' in page
    assert "width: min(720px, calc(100vw - 24px))" in styles


def test_referrals_show_on_the_tile_and_under_shops_suggested_trying() -> None:
    script = read("app.js")
    assert "`Suggests trying: ${result.alternative_shop}`" in script
    assert '"Shops suggested trying"' in script
    assert "`: try ${referral.name}`" in script


def test_no_sentence_says_near_twice() -> None:
    """Location labels already start with "Near": every sentence goes through nearText/placeName."""
    app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert r'replace(/^near\s+/i, "")' in app_js
    raw_near = re.findall(r"[Nn]ear \$\{(?!placeName\()([^}]*)\}", app_js)
    assert raw_near == ["name"], raw_near  # only inside nearText, after the prefix is stripped
    for label in ("found.label", "request.area", "recorded.area", "where"):
        assert f"nearText({label})" in app_js


def test_each_blocked_state_shows_the_server_message_and_never_null() -> None:
    app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert "No more pharmacies near" not in app_js
    assert "found.unavailable.message" in app_js
    assert "the voice service is out of date" in app_js
    # replaceChildren prints null as the text "null"; every caller uses fill(), which drops it.
    assert app_js.count(".replaceChildren(") == 1
    assert "kid !== null && kid !== undefined && kid !== false" in app_js


def test_result_motion_is_subtle_fast_and_never_hides_anything() -> None:
    """Proof panel, result pulse, shop list and conversation dialog use the vendored GSAP only:
    150-300 ms, no bounce or loop on result tiles, nothing below 40% opacity, reduced motion off."""
    motion = read("motion.js")
    assert "const prefersReduced" in motion
    assert "if (prefersReduced || !gsap) return;" in motion  # reduced motion: instant states
    assert "back.out" not in motion and "elastic" not in motion and "bounce" not in motion
    assert "repeat:" not in motion and "yoyo" not in motion
    assert "const FLOOR = 0.4;" in motion and "const FAST = 0.2;" in motion
    new_code = motion.split("const FLOOR = 0.4;", 1)[1].split("function initHeroEntrance", 1)[0]
    durations = [float(d) for d in re.findall(r"duration: (0\.\d+)", new_code)]
    assert all(0.15 <= d <= 0.3 for d in durations), durations
    assert "opacity: 0," not in new_code  # every new tween starts at FLOOR, never invisible
    for piece in ("revealProof", "pulseResult", "observePlan", "observeConversation"):
        assert f"function {piece}(" in motion and f"{piece}(" in motion
    # The pulse draws nothing at rest; the vendored files are the only GSAP on the page.
    assert "outline: calc(var(--pulse, 0) * 3px)" in read("styles.css")
    page = read("index.html")
    assert '<script src="vendor/gsap.min.js" defer></script>' in page
    assert sorted(p.name for p in (STATIC_DIR / "vendor").iterdir()) == [
        "SplitText.min.js",
        "gsap.min.js",
    ]


def test_a_name_as_said_shows_the_spelling_chip_and_needs_confirming() -> None:
    """Free-text medicines (rules or LLM assist) are shown with a chip; Call stays off until the
    user ticks that the spelling is right. Catalogue medicines need no confirmation."""
    js = read("app.js")
    assert 'const SPELL_CHIP = "Name as you said it, please check spelling";' in js
    assert '["as_said", "llm"].includes(result.medicine_source)' in js
    assert "The spelling is right" in js
    assert (
        "const known = Boolean(medicine.medicine_id) || (isFreeText(result) && app.spelling.ok);"
        in js
    )
    assert "ui.startBtn.disabled = waiting || !known;" in js
    assert ".spell-chip {" in read("styles.css")


def test_demo_shortcut_and_replay_never_dial_or_claim_live() -> None:
    """P0-1: ?demo=<scenario> forces mode='demo' even on live hosts; demo/replay show own banner."""
    js = read("app.js")
    assert "await startHunt({ forceDemo: true })" in js
    assert "function setDemoBanner()" in js
    assert "function setReplayBanner()" in js
    assert 'ui.modeBadge.textContent = "REPLAY"' in js
    assert "!app.forceDemo && !app.replay" in js


def test_no_false_success_cues_on_received_or_available() -> None:
    """P0-3: 'Result received' uses neutral ink, green check is confirmed-only,
    available uses indigo, and holds-off header reads 'Found N / M'."""
    css = read("styles.css")
    received_rule = css.split(".tile .received {", 1)[1].split("}", 1)[0]
    assert "var(--green" not in received_rule
    assert "var(--muted)" in received_rule
    assert ".result.available .check-draw" in css
    assert ".result.available .available-mark" in css
    assert "--indigo-text: #3730A3" in css
    motion = read("motion.js")
    assert '!result.classList.contains("available")' in motion
    js = read("app.js")
    assert 'ui.huntHeldLabel.textContent = "Found"' in js


def test_wispr_flow_label_autofocus_and_persistent_speak_toggle() -> None:
    """P0-4: Wispr Flow dictation never silences spoken replies; composer has proper label
    and autofocus; Speak answers aloud toggle persists."""
    html = read("index.html")
    assert (
        '<label class="composer-note" for="utterance">Dictate here with Wispr Flow, or type</label>'
        in html
    )
    assert 'id="utterance"' in html and "autofocus" in html
    assert 'id="speakAloud"' in html and "Speak answers aloud" in html
    js = read("app.js")
    assert 'addEventListener("input"' not in js
    assert "sau_phone_speak_aloud" in js
    assert "shouldSpeak()" in js


def test_p1_visible_bugs_fixed() -> None:
    """P1-5: nearbyBox above main button, speed control hidden in live modes, consent outcomes
    drop 'No answer:' prefix, zero shops never says 8, primary Call <shop> tel button."""
    html = read("index.html")
    assert html.index('id="nearbyBox"') < html.index('id="understandBtn"')
    assert 'id="speedWrap"' in html
    assert 'id="resultCallBtn"' in html
    js = read("app.js")
    assert 'typeof count === "number" ? count : 8' in js
    assert "No real nearby pharmacy can be called right now." in js
    assert "CONSENT_LABEL[call.end_reason]" in js
    assert "function telButton(shop" in js


def test_p1_honest_wording_copy_table_and_footer() -> None:
    """P1-6: localized copy table (EN/HI/TE), honest exhausted counts, Sarvam wording,
    and footer does not claim server voice."""
    html = read("index.html")
    js = read("app.js")
    assert "With a Sarvam key the server can do it instead" not in html
    assert "Voice in and out uses your browser" in html
    for phrase in (
        "Review details",
        "विवरण जाँचें",
        "వివరాలు చూసుకోండి",
        "What still needs checking",
        "किस बात की पुष्टि बाकी है",
        "ఇంకా ఏం నిర్ధారించాలి?",
        "No shop confirmed stock",
        "किसी दुकान से स्टॉक की पुष्टि नहीं मिली",
        "మందు ఉందని ఏ షాపూ నిర్ధారించలేదు",
    ):
        assert phrase in js, phrase
    assert "No shop has it right now" not in js


def test_p1_projector_layout_stable_tiles_and_state_palette() -> None:
    """P1-7: >1440px widens to 1760px with projector type scale, stable tile heights,
    state colour table with 4px left edge, full terminal opacity, and medicine-first facts."""
    css = read("styles.css")
    assert "@media (min-width: 1441px)" in css
    assert "max-width: 1760px;" in css
    assert "font-size: 52px;" in css and "font-size: 22px;" in css
    assert "font-size: 36px;" in css and "font-size: 24px;" in css
    assert "border-left: 4px solid" in css
    assert "opacity: 0.56" not in css
    assert ".tile:has(.proof)" not in css
    for hex_val in ("#475569", "#F1F5F9", "#1557B0", "#EBF3FE", "#14532D", "#DCFCE7",
                    "#3730A3", "#EEF2FF", "#78350F", "#FEF3C7", "#334155", "#E2E8F0",
                    "#991B1B", "#FEE2E2"):  # fmt: skip
        assert hex_val in css, hex_val
    js = read("app.js")
    assert 'fact("Medicine", leadValue, true)' in js
    assert "function sampleChipLabel(scenario)" in js


def test_p1_early_stop_cue_shows_winner_and_time() -> None:
    """P1-8: stopped tiles show 'Stopped: <shop> already has it' with the elapsed time."""
    js = read("app.js")
    assert "Stopped: ${winner.shop.name} already has it" in js
    assert "function elapsedLabel(iso)" in js


def test_a5_tile_polish_no_wrap_langchip_and_readable_received_label() -> None:
    """A5: language badge stays on title row, no-answer empty state shown, .received > 12.5px."""
    css = read("styles.css")
    h3_rule = css.split(".tile-head h3 {", 1)[1].split("}", 1)[0]
    assert "flex-wrap: nowrap" in h3_rule
    lang_rule = css.split(".langchip {", 1)[1].split("}", 1)[0]
    assert "flex: none" in lang_rule and "white-space: nowrap" in lang_rule
    received_rule = css.split(".tile .received {", 1)[1].split("}", 1)[0]
    match = re.search(r"font-size:\s*([0-9.]+)px", received_rule)
    assert match is not None and float(match.group(1)) > 12.5
    assert ".cap-empty {" in css
    assert "No conversation:" in read("app.js")
