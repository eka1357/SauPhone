// Sau Phone demo page: say it once, watch the shops get phoned, hear the result.
//
// No build step and no keys. The page talks to the same /api the Next.js app would use
// (docs/API_CONTRACT.md) and keeps all hunt state in the pure reducer (reducer.js).

import {
  CALL_TERMINAL,
  HUNT_TERMINAL,
  allCallsTerminal,
  applyEvent,
  emptyState,
  formatClock,
  isFinished,
} from "./reducer.js";
import { createRecognizer, isSpeaking, speak, stopSpeaking, support, yesNo } from "./speech.js";
import { familyResult } from "./family.js";

const $ = (id) => document.getElementById(id);

const ui = {
  notice: $("notice"),
  announcer: $("announcer"),
  modeBadge: $("modeBadge"),
  honesty: $("honesty"),
  nearbyBox: $("nearbyBox"),
  locBtn: $("locBtn"),
  locStatus: $("locStatus"),
  ask: $("ask"),
  micBtn: $("micBtn"),
  micHint: $("micHint"),
  utterance: $("utterance"),
  understandBtn: $("understandBtn"),
  speakAloud: $("speakAloud"),
  chips: $("sampleChips"),
  langBtns: [...document.querySelectorAll(".lang-btn")],
  readback: $("readback"),
  readbackTitle: $("readbackTitle"),
  readbackAudioHint: $("readbackAudioHint"),
  readbackText: $("readbackText"),
  readbackSub: $("readbackSub"),
  listenBtn: $("listenBtn"),
  fields: $("fields"),
  clarify: $("clarify"),
  clarifyQuestion: $("clarifyQuestion"),
  clarifyOptions: $("clarifyOptions"),
  clarifyForm: $("clarifyForm"),
  clarifyInput: $("clarifyInput"),
  demoLimit: $("demoLimit"),
  nearbyPlan: $("nearbyPlan"),
  morePlan: $("morePlan"),
  moreBtn: $("moreBtn"),
  lead: $("lead"),
  startBtn: $("startBtn"),
  changeBtn: $("changeBtn"),
  speedWrap: $("speedWrap"),
  speedSel: $("speedSel"),
  hunt: $("hunt"),
  reconnecting: $("reconnecting"),
  radar: $("radar"),
  huntTitle: $("huntTitle"),
  huntSub: $("huntSub"),
  huntStatus: $("huntStatus"),
  huntClock: $("huntClock"),
  huntHeldLabel: $("huntHeldLabel"),
  huntHeld: $("huntHeld"),
  cancelBtn: $("cancelBtn"),
  tiles: $("tiles"),
  result: $("result"),
  convo: $("convoDialog"),
  convoTitle: $("convoTitle"),
  convoNote: $("convoNote"),
  convoProof: $("convoProof"),
  convoList: $("convoList"),
  convoClose: $("convoClose"),
  resultEyebrow: $("resultEyebrow"),
  resultTitle: $("resultTitle"),
  resultAudioHint: $("resultAudioHint"),
  resultCounts: $("resultCounts"),
  resultText: $("resultText"),
  resultSub: $("resultSub"),
  resultFacts: $("resultFacts"),
  manualShops: $("manualShops"),
  manualTitle: $("manualTitle"),
  manualList: $("manualList"),
  resultExtra: $("resultExtra"),
  resultCallBtn: $("resultCallBtn"),
  directionsBtn: $("directionsBtn"),
  whatsappBtn: $("whatsappBtn"),
  resultEvidenceBtn: $("resultEvidenceBtn"),
  speakBtn: $("speakBtn"),
  againBtn: $("againBtn"),
  shareBtn: $("shareBtn"),
};

// ---------------------------------------------------------------------------------------------
// Copy and small helpers

const CALL_LABEL = {
  queued: "Queued",
  ringing: "Ringing",
  talking: "Talking",
  confirmed: "Confirmed",
  available: "In stock",
  no_stock: "No stock",
  no_answer: "No answer",
  no_result: "No result",
  needs_check: "Needs a check",
  stopped: "Stopped early",
  failed: "Failed",
};
const HUNT_LABEL = {
  dialing: "Calling",
  found: "Found",
  exhausted: "No confirmed stock",
  cancelled: "Stopped",
  failed: "Failed",
};
const HUNT_PILL = {
  dialing: "talking",
  found: "found",
  exhausted: "exhausted",
  cancelled: "cancelled",
  failed: "failed",
};
// nearby-live consent outcomes: shown on the tile pill instead of "No answer".
const CONSENT_LABEL = {
  declined: "Declined",
  no_consent: "No consent",
  automated_line: "Automated line",
};
const END_REASON = {
  declined: "the shop said no, and will not be called again",
  no_consent: "no clear yes to the permission question",
  automated_line: "an automated line answered",
  no_answer: "nobody picked up",
  busy: "line busy",
  rejected: "the call was declined",
  voicemail: "voicemail",
  silent: "the line was silent",
  timeout: "the call timed out",
  hung_up: "the shop hung up",
  wrong_number: "wrong number",
  error: "a technical error",
  cancelled: "cancelled",
};
const REASON = {
  stopped_early: "the call was stopped before the shop confirmed",
  no_record: "no answer was recorded",
  readback_not_affirmed: "the shop did not clearly say yes to the read-back",
  numbers_mismatch: "the numbers did not match",
  price_missing: "the shop did not give a price",
  evidence_missing: "there was no clear quote from the shop",
  verifier_disagrees: "the second check disagreed",
  hold_unclear: "the hold was not clear",
  answer_unclear: "the answer was not clear",
};
const LANG_NAME = { "hi-IN": "Hindi", "te-IN": "Telugu", "en-IN": "English", "kn-IN": "Kannada" };
const LANG_SHORT = { "hi-IN": "HI", "te-IN": "TE", "en-IN": "EN", "kn-IN": "KN" };

const EXTRA_SAMPLES = [
  {
    label: "In English",
    lang: "en-IN",
    text: "I need rabies immunoglobulin, two vials, near Ameerpet, by tonight. My name is Anjali Reddy.",
  },
  {
    label: "తెలుగులో",
    lang: "te-IN",
    text: "మా అమ్మ కోసం Cisplatin 50 mg ఇంజెక్షన్ కావాలి, రెండు వయల్స్, అమీర్‌పేట్ దగ్గర, రేపు ఉదయం లోపు. పేరు లక్ష్మి.",
  },
];

// nearby-live samples name no place: the user's location (or the area they say) decides.
const NEARBY_SAMPLES = [
  {
    label: "Hinglish",
    lang: "hi-IN",
    text: "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, kal subah tak. Naam Ravi.",
  },
  {
    label: "In English",
    lang: "en-IN",
    text: "I need rabies immunoglobulin, two vials, by tonight. My name is Anjali Reddy.",
  },
];

// A tile follows the newest turn unless the user scrolled up more than this.
const PIN_SLACK_PX = 24;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Tiny element builder. Text always goes in as text nodes, never as HTML. */
function h(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2), value);
    } else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(typeof kid === "object" ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

/** Replace an element's children. Unlike replaceChildren, null and false are skipped, never "null". */
function fill(node, ...kids) {
  node.replaceChildren(...kids.flat().filter((kid) => kid !== null && kid !== undefined && kid !== false));
}

function uid() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") return crypto.randomUUID();
  return `k${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
}

const money = (n) => `₹${Number(n).toLocaleString("en-IN")}`;

function plural(count, unit) {
  if (!unit) return "";
  return count === 1 || /s$/i.test(unit) ? unit : `${unit}s`;
}

function medicineLabel(medicine) {
  if (!medicine) return "";
  return [medicine.display || medicine.query, medicine.strength, medicine.form]
    .filter(Boolean)
    .join(" ");
}

function quantityLabel(quantity, unit) {
  if (quantity === null || quantity === undefined) return "";
  return `${quantity} ${plural(quantity, unit || "")}`.trim();
}

function announce(text) {
  ui.announcer.textContent = "";
  window.setTimeout(() => {
    ui.announcer.textContent = text;
  }, 30);
}

function showNotice(text) {
  ui.notice.textContent = text;
  ui.notice.hidden = false;
}

function clearNotice() {
  ui.notice.hidden = true;
  ui.notice.textContent = "";
}

class ApiProblem extends Error {
  constructor(problem) {
    super(problem.title || "Request failed");
    this.problem = problem;
  }
}

async function api(path, { method = "GET", body, headers } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: {
        Accept: "application/json",
        ...(body ? { "Content-Type": "application/json" } : {}),
        ...(headers || {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiProblem({
      status: 0,
      title: "Cannot reach the server",
      detail: "Check that Sau Phone is running, then try again.",
    });
  }
  const raw = await response.text();
  let data = null;
  try {
    data = raw ? JSON.parse(raw) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    throw new ApiProblem(
      data && data.title
        ? data
        : { status: response.status, title: "Request failed", detail: `HTTP ${response.status}` },
    );
  }
  return data;
}

function problemText(error) {
  if (!(error instanceof ApiProblem)) return "Something went wrong. Please try again.";
  const { title, detail } = error.problem;
  if (error.problem.code === "restricted_medicine" && detail) return detail;
  if (!detail || detail === title) return title;
  return `${title}. ${detail}`;
}

// ---------------------------------------------------------------------------------------------
// Page state

const app = {
  spelling: { name: null, ok: false },
  config: null,
  lang: "hi-IN",
  parsed: null, // last /api/intake/parse response
  request: null, // the request being confirmed
  editing: false, // the next sentence edits `request` instead of starting over
  usedVoice: false, // the person used the browser microphone: also listen for yes/no
  speakAloud: false, // persistent user preference: speak read-back and results aloud (never cleared by typing/Wispr Flow)
  hunt: null, // { id, token, shareId }
  stream: null,
  state: emptyState(),
  speed: 1,
  clock: { at: 0, real: 0 },
  clockFloor: 0,
  ticker: null,
  closeTimer: null,
  retryTimer: null,
  spokeResult: false,
  resultSpeech: null,
  announced: new Set(),
  replay: false,
  forceDemo: false,
  liveCode: "",
  location: null, // nearby-live: { lat, lng, label, callable } after "Use my location"
};

let recognizer = null;
const tileViews = new Map(); // call id -> element handles

const SPEAK_PREF_KEY = "sau_phone_speak_aloud";

function shouldSpeak() {
  return Boolean(app.speakAloud || app.usedVoice);
}

function readSpeakPref() {
  try {
    const saved = window.localStorage && window.localStorage.getItem(SPEAK_PREF_KEY);
    if (saved === "1") return true;
    if (saved === "0") return false;
  } catch {
    // Private browsing or blocked storage: fall back to session default.
  }
  return null;
}

function setSpeakAloud(value, { persist = false } = {}) {
  app.speakAloud = Boolean(value);
  if (ui.speakAloud) ui.speakAloud.checked = app.speakAloud;
  if (persist) {
    try {
      if (window.localStorage) window.localStorage.setItem(SPEAK_PREF_KEY, app.speakAloud ? "1" : "0");
    } catch {
      // Ignore storage quota / privacy errors.
    }
  }
}

const UI_COPY = {
  "en-IN": {
    review: "Review details",
    needsCheckHeading: "What still needs checking",
    noConfirmedStock: "No shop confirmed stock",
    manual: "Call these shops yourself",
    call: "Call",
    otherArea: "Try another area",
    areaHint: "Say or type a new area or landmark",
    audioHint: "Audio unavailable. Read the details below.",
    placementFailed: "We couldn't place the calls right now.",
    unanswered: "Nobody picked up. Try again in 30 minutes, or call these shops yourself.",
  },
  "hi-IN": {
    review: "विवरण जाँचें",
    needsCheckHeading: "किस बात की पुष्टि बाकी है",
    noConfirmedStock: "किसी दुकान से स्टॉक की पुष्टि नहीं मिली",
    manual: "इन दुकानों को खुद फ़ोन करें",
    call: "फ़ोन करें",
    otherArea: "दूसरे इलाके में ढूँढें",
    areaHint: "नया इलाका या पास की कोई जगह बोलें या लिखें",
    audioHint: "आवाज़ नहीं चली। नीचे जानकारी पढ़ें।",
    placementFailed: "हम अभी कॉल नहीं कर पाए।",
    unanswered: "किसी ने फ़ोन नहीं उठाया। 30 मिनट बाद फिर कोशिश करें या इन दुकानों को खुद फ़ोन करें।",
  },
  "te-IN": {
    review: "వివరాలు చూసుకోండి",
    needsCheckHeading: "ఇంకా ఏం నిర్ధారించాలి?",
    noConfirmedStock: "మందు ఉందని ఏ షాపూ నిర్ధారించలేదు",
    manual: "ఈ షాపులకు మీరే ఫోన్ చేయండి",
    call: "ఫోన్ చేయండి",
    otherArea: "మరో ప్రాంతంలో వెతకండి",
    areaHint: "కొత్త ప్రాంతం లేదా దగ్గరలోని ప్రదేశం చెప్పండి లేదా టైప్ చేయండి",
    audioHint: "ఆడియో రాలేదు. కింద వివరాలు చదవండి.",
    placementFailed: "మేము ప్రస్తుతం కాల్స్ చేయలేకపోయాం.",
    unanswered: "ఎవరూ ఫోన్ ఎత్తలేదు. 30 నిమిషాల తర్వాత మళ్లీ ప్రయత్నించండి లేదా ఈ షాపులకు మీరే ఫోన్ చేయండి.",
  },
};

function copyFor(lang = app.lang) {
  return UI_COPY[lang] || UI_COPY["en-IN"];
}

function speakWithFallback(line, hint, onSpoken) {
  hint.hidden = true;
  speak(line, (ok) => {
    if (ok) {
      if (onSpoken) onSpoken();
      return;
    }
    hint.lang = line.language || app.lang;
    hint.textContent = copyFor(hint.lang).audioHint;
    hint.hidden = false;
  });
}

function setLang(lang) {
  app.lang = lang;
  for (const button of ui.langBtns) {
    const on = button.dataset.lang === lang;
    button.setAttribute("aria-checked", String(on));
    button.tabIndex = on ? 0 : -1;
  }
  if (ui.understandBtn && !ui.understandBtn.disabled) {
    ui.understandBtn.textContent = copyFor(lang).review;
  }
}

function setBusy(button, busy, busyText) {
  if (busy) {
    button.dataset.label = button.textContent;
    button.textContent = busyText;
  } else if (button.dataset.label) {
    button.textContent = button.dataset.label;
  }
  button.disabled = busy;
}

function scrollTo(node) {
  node.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
}

// ---------------------------------------------------------------------------------------------
// Step 1: ask (type, speak or dictate with Wispr Flow)

function isHybridLive() {
  return Boolean(!app.forceDemo && !app.replay && app.config && app.config.hybrid_live);
}

/** CALL_BACKEND=sarvam: a hosted Sarvam agent talks to the shop; the transcript lands at the end. */
function isSarvamBackend() {
  return Boolean(!app.forceDemo && app.config && app.config.call_backend === "sarvam" && app.config.live_mode !== "demo");
}

const SARVAM_NOTE = "Notes appear when each call ends.";
const SARVAM_WAITING = new Set(["ringing", "talking"]);
const RESULT_RECEIVED = "Result received";

/** Pill text: "Call placed · mm:ss · notes appear when the call ends" for Sarvam calls. */
function pillLabel(call) {
  if (call.status === "no_answer" && CONSENT_LABEL[call.end_reason]) return CONSENT_LABEL[call.end_reason];
  if (isSarvamBackend() && call.worker === "live" && SARVAM_WAITING.has(call.status)) {
    const since = Date.parse(call.dialed_at || "");
    const clock = Number.isFinite(since) ? formatClock(Math.max(0, (Date.now() - since) / 1000)) : "00:00";
    return `Call placed \u00b7 ${clock} \u00b7 notes appear when the call ends`;
  }
  return CALL_LABEL[call.status] || call.status;
}

function stopButtonLabel() {
  return isSarvamBackend() && !app.replay && !app.forceDemo ? "Stop new calls" : "Stop all calls";
}

function isNearbyLive() {
  return Boolean(!app.forceDemo && !app.replay && app.config && app.config.live_mode === "nearby");
}

function setDemoBanner() {
  ui.modeBadge.textContent = "DEMO MODE";
  ui.modeBadge.className = "badge badge-demo";
  ui.modeBadge.title = "Demo mode: simulated shops, no real phone is called";
  ui.honesty.classList.remove("honesty-live");
  fill(
    ui.honesty,
    h("strong", {}, "Demo mode. "),
    "The shops, voices and calls below are simulated and replayed through the real search engine. No real phone is called. Nothing here is a real medicine stock.",
  );
}

function setReplayBanner() {
  ui.modeBadge.textContent = "REPLAY";
  ui.modeBadge.className = "badge badge-demo";
  ui.modeBadge.title = "Replay of a recorded search. No real phone is called.";
  ui.honesty.classList.remove("honesty-live");
  fill(
    ui.honesty,
    h("strong", {}, "Replay. "),
    "Playback of a recorded search. No real phone is called.",
  );
}

/** Before a hunt: "will be called"; while it runs: "are being called". Zero stays zero. */
function nearbyBanner(count, started = false) {
  const n = typeof count === "number" ? count : 8;
  if (n <= 0) {
    return "No real nearby pharmacy can be called right now. Each one is asked for permission first.";
  }
  const shops = `${n} real nearby ${n === 1 ? "pharmacy" : "pharmacies"}`;
  const verb = started ? (n === 1 ? "is being called" : "are being called") : "will be called";
  return `${shops} ${verb}. Each one is asked for permission first.`;
}

function setNearbyBanner(count, started = false) {
  fill(ui.honesty,
    h("strong", {}, "Real calls. "),
    nearbyBanner(count, started),
    isSarvamBackend() ? ` ${SARVAM_NOTE}` : null,
  );
}

/** Example text names no real place: the detected area once known, else plain words. */
function utterancePlaceholder() {
  const where = app.location && app.location.city ? `${app.location.city} ke paas` : "apne ilake ke paas";
  return `For example: Papa ke liye Cisplatin 50 mg injection chahiye, do vial, ${where}, kal subah tak. Naam Ravi.`;
}

function distanceText(metres) {
  if (typeof metres !== "number") return "";
  return metres < 1000 ? `${Math.round(metres / 10) * 10} m` : `${(metres / 1000).toFixed(1)} km`;
}

async function useMyLocation() {
  if (!navigator.geolocation) {
    ui.locStatus.textContent = "This browser cannot share a location. Say or type the area instead.";
    return;
  }
  setBusy(ui.locBtn, true, "Finding you");
  ui.locStatus.textContent = "Waiting for your permission to use your location.";
  navigator.geolocation.getCurrentPosition(
    async (position) => {
      const coords = { lat: position.coords.latitude, lng: position.coords.longitude };
      try {
        const found = await api("/api/nearby/locate", {
          method: "POST",
          headers: app.liveCode ? { "X-Live-Code": app.liveCode } : {},
          body: { location: coords },
        });
        app.location = { ...coords, label: found.label, city: found.city, callable: found.callable };
        ui.locStatus.textContent = found.callable
          ? `${found.label}: ${found.callable} ${found.callable === 1 ? "pharmacy" : "pharmacies"} can be called, ` +
            `in ${LANG_NAME[found.language] || "the local language"}.`
          : unavailableText(found);
        setNearbyBanner(found.callable);
        ui.utterance.placeholder = utterancePlaceholder();
        if (app.parsed) {
          if (app.request && !app.request.area) {
            await refreshParseWithLocation(placeName(found.label));
          } else {
            renderReadback(app.parsed);
          }
        }
      } catch (error) {
        ui.locStatus.textContent = problemText(error);
      } finally {
        setBusy(ui.locBtn, false);
      }
    },
    () => {
      setBusy(ui.locBtn, false);
      ui.locStatus.textContent = "Location not shared. Say or type the area instead.";
    },
    { enableHighAccuracy: false, timeout: 15000, maximumAge: 300000 },
  );
}

/** nearby-live: a shared location stands in for a missing area. */
/** "Near Tirupati" -> "Tirupati": location labels may already start with "Near". */
function placeName(label) {
  return String(label || "").trim().replace(/^near\s+/i, "").trim();
}

/** "near Tirupati" (never "near Near Tirupati"), or "near you" for the user's own location. */
function nearText(label) {
  const name = placeName(label);
  if (!name || /^(your|my) location$/i.test(name)) return "near you";
  return `near ${name}`;
}

const ASK_NAME_FALLBACK = {
  "hi-IN": {
    text: "दुकान वाले को आपका कौन सा नाम बताऊँ? पहला नाम काफ़ी है।",
    display: "Dukaan wale ko aapka kaun sa naam bataaun? Pehla naam kaafi hai.",
    language: "hi-IN",
  },
  "te-IN": {
    text: "షాపు వాళ్లకు మీ పేరు ఏమని చెప్పాలి? ఇంటిపేరు అవసరం లేదు.",
    display: null,
    language: "te-IN",
  },
  "en-IN": {
    text: "What first name should I give the shop?",
    display: null,
    language: "en-IN",
  },
};

async function refreshParseWithLocation(area) {
  const text = (ui.utterance.value || "").trim();
  if (!text) {
    renderReadback(app.parsed);
    return;
  }
  try {
    const result = await api("/api/intake/parse", {
      method: "POST",
      body: {
        text,
        language: app.lang,
        playbook: "medicine_hunt",
        previous: { ...(app.request || {}), area },
      },
    });
    app.parsed = result;
    app.request = result.request;
    renderReadback(result);
  } catch {
    renderReadback(app.parsed);
  }
}

function withLocation(result) {
  if (!isNearbyLive() || !app.location || !result || !result.request) return result;
  const missing = (result.missing || []).filter((item) => item !== "area");
  let clarify = result.clarify && result.clarify.field === "area" ? null : result.clarify;
  const area = result.request.area || placeName(app.location.label);
  const request = { ...result.request, area };
  if (!clarify && missing.includes("requester_first_name")) {
    const lang = request.language || app.lang || "en-IN";
    clarify = {
      field: "requester_first_name",
      question: ASK_NAME_FALLBACK[lang] || ASK_NAME_FALLBACK["en-IN"],
      options: null,
    };
  }
  let readback = result.readback;
  if (!clarify && missing.length === 0 && !readback) {
    const summary = requestLine(request);
    readback = { text: `${summary}. Is that right?`, display: null, language: request.language || app.lang || "en-IN" };
  }
  return { ...result, missing, clarify, request, readback };
}

function isHybridScenario(scenario) {
  return Boolean(isHybridLive() && scenario && scenario.id === "found");
}

function renderLead() {
  if (!ui.lead) return;
  ui.lead.textContent = app.config.allow_holds
    ? "Sau Phone can call up to eight nearby chemists in parallel in Hindi, Telugu or English, " +
      "and tells you who has it, the price, and who will hold it for you."
    : "Sau Phone can call up to eight nearby chemists in parallel in Hindi, Telugu or English, " +
      "and tells you who has it and the price.";
}

function renderConfig() {
  const { mode } = app.config;
  renderLead();
  if (app.replay) {
    setReplayBanner();
    ui.nearbyBox.hidden = true;
    renderSamples();
    if (!support.recognition) {
      ui.micBtn.disabled = true;
      ui.micHint.textContent = "This browser has no speech input. Type, or dictate with Wispr Flow.";
    }
    return;
  }
  if (app.forceDemo) {
    setDemoBanner();
    ui.nearbyBox.hidden = true;
    renderSamples();
    if (!support.recognition) {
      ui.micBtn.disabled = true;
      ui.micHint.textContent = "This browser has no speech input. Type, or dictate with Wispr Flow.";
    }
    return;
  }
  const hybrid = isHybridLive();
  if (isNearbyLive()) {
    ui.modeBadge.textContent = "LIVE: NEARBY SHOPS";
    ui.modeBadge.className = "badge badge-live";
    ui.modeBadge.title = "Real calls to pharmacies near you, each asked for permission first";
    ui.honesty.classList.add("honesty-live");
    setNearbyBanner(8);
    ui.utterance.placeholder = utterancePlaceholder();
    ui.clarifyInput.placeholder = "For example: the area or a landmark near you";
    ui.startBtn.textContent = "Yes, find the shops to call";
    ui.nearbyBox.hidden = false;
    if (ui.speedWrap) ui.speedWrap.hidden = true;
    renderSamples();
    if (!support.recognition) {
      ui.micBtn.disabled = true;
      ui.micHint.textContent = "This browser has no speech input. Type, or dictate with Wispr Flow.";
    }
    return;
  }
  ui.nearbyBox.hidden = true;
  if (ui.speedWrap) ui.speedWrap.hidden = hybrid;
  if (hybrid) {
    ui.modeBadge.textContent = "LIVE CALL (1 OF 8)";
    ui.modeBadge.className = "badge badge-live";
    ui.modeBadge.title = "7 simulated shops and 1 real call to a volunteer";
    ui.honesty.classList.add("honesty-live");
    fill(ui.honesty,
      h("strong", {}, "Hybrid live mode. "),
      "7 shops are simulated and 1 is a real call to a volunteer who agreed to test calls. Nothing here is a real medicine stock.",
      isSarvamBackend() ? ` ${SARVAM_NOTE}` : null,
    );
  } else if (mode === "live") {
    ui.modeBadge.textContent = "LIVE READY";
    ui.modeBadge.className = "badge badge-live";
  } else {
    setDemoBanner();
  }
  renderSamples();
  if (!support.recognition) {
    ui.micBtn.disabled = true;
    ui.micHint.textContent = "This browser has no speech input. Type, or dictate with Wispr Flow.";
  }
}

function sampleChipLabel(scenario) {
  const req = scenario && scenario.request;
  const med = req && req.medicine;
  if (med && med.display) {
    const name = [med.display, med.strength].filter(Boolean).join(" ");
    const qty = req.quantity ? quantityLabel(req.quantity, req.unit) : "";
    return [name, qty].filter(Boolean).join(" \u00b7 ");
  }
  return scenario.title;
}

function renderSamples() {
  fill(ui.chips);
  const items = [];
  if (isNearbyLive()) {
    items.push(...NEARBY_SAMPLES);
  } else {
    for (const scenario of app.config.demo_scenarios) {
      if (scenario.sample_utterance) {
        items.push({ label: sampleChipLabel(scenario), lang: "hi-IN", text: scenario.sample_utterance });
      }
    }
    items.push(...EXTRA_SAMPLES);
  }
  for (const item of items) {
    ui.chips.append(
      h(
        "button",
        { class: "chip", type: "button", onclick: () => useSample(item) },
        item.label,
        h("small", { lang: item.lang.slice(0, 2) }, shorten(item.text, 64)),
      ),
    );
  }
}

function shorten(text, max) {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

function useSample(item) {
  stopListening();
  stopSpeaking();
  app.usedVoice = false;
  app.request = null;
  app.parsed = null;
  app.editing = false;
  ui.utterance.value = item.text;
  setLang(item.lang);
  submitUtterance(item.text);
}

function pendingClarify() {
  const parsed = app.parsed;
  return Boolean(parsed && (parsed.clarify || (parsed.missing && parsed.missing.length)));
}

async function submitUtterance(text, { answer = false } = {}) {
  const trimmed = (text || "").trim();
  if (!trimmed) {
    showNotice("Say or type what you need first.");
    ui.utterance.focus();
    return;
  }
  const words = trimmed.split(/\s+/).length;
  const merge = app.request && (app.editing || answer || (pendingClarify() && words <= 4));
  let previous = merge ? app.request : null;
  if (isNearbyLive() && app.location) {
    const gpsArea = placeName(app.location.label);
    if (gpsArea && (!previous || !previous.area)) {
      previous = { ...(previous || {}), area: gpsArea };
    }
  }
  clearNotice();
  setBusy(ui.understandBtn, true, "Understanding");
  try {
    const result = await api("/api/intake/parse", {
      method: "POST",
      body: {
        text: trimmed,
        language: app.lang,
        playbook: "medicine_hunt",
        ...(previous ? { previous } : {}),
      },
    });
    app.parsed = result;
    app.request = result.request;
    app.editing = false;
    if (result.request && LANG_NAME[result.request.language]) setLang(result.request.language);
    renderReadback(result);
  } catch (error) {
    handleParseError(error);
  } finally {
    setBusy(ui.understandBtn, false);
  }
}

function handleParseError(error) {
  if (error instanceof ApiProblem && error.problem.code === "restricted_medicine") {
    const spoken = error.problem.spoken;
    stopListening();
    stopSpeaking();
    ui.readback.hidden = true;
    ui.startBtn.disabled = true;
    ui.nearbyPlan.hidden = true;
    fill(ui.nearbyPlan);
    app.parsed = null;
    app.request = null;
    app.editing = false;
    showNotice(spoken?.text || problemText(error));
    if (spoken?.display && spoken.display !== spoken.text) {
      ui.notice.append(h("span", { class: "sub block" }, spoken.display));
    }
    scrollTo(ui.notice);
    if (spoken && shouldSpeak()) speak(spoken);
    return;
  }
  showNotice(problemText(error));
}

// ---------------------------------------------------------------------------------------------
// Step 2: read-back, clarify, confirm

function scenarioFor(request) {
  const id = request && request.medicine && request.medicine.medicine_id;
  if (!id) return null;
  return app.config.demo_scenarios.find((scenario) =>
    scenario.id !== "provider_down" && scenario.medicine_id === id) || null;
}

function sameArea(a, b) {
  const left = String(a || "").toLowerCase();
  const right = String(b || "").toLowerCase();
  return Boolean(left && right && (left.includes(right) || right.includes(left)));
}

function differences(request, recorded) {
  const diffs = [];
  const asked = request.medicine || {};
  const made = recorded.medicine || {};
  if (asked.strength && made.strength && asked.strength !== made.strength) diffs.push("strength");
  if ((request.quantity || 1) !== (recorded.quantity || 1)) diffs.push("quantity");
  if (!sameArea(request.area, recorded.area)) diffs.push("area");
  const name = String(request.requester_first_name || "").toLowerCase();
  if (name && name !== String(recorded.requester_first_name || "").toLowerCase()) {
    diffs.push("name");
  }
  return diffs;
}

// A medicine the catalogue does not know is kept as the user said it; they confirm the spelling.
const SPELL_CHIP = "Name as you said it, please check spelling";

function isFreeText(result) {
  const medicine = (result.request && result.request.medicine) || {};
  return !medicine.medicine_id && Boolean(medicine.display) && ["as_said", "llm"].includes(result.medicine_source);
}

function field(label, value, { missing = false, note = "" } = {}) {
  return h(
    "div",
    { class: missing ? "missing" : "" },
    h("dt", {}, label),
    h("dd", {}, value, note ? h("span", { class: "assumed" }, note) : null),
  );
}

function renderReadback(raw) {
  const result = withLocation(raw);
  const request = result.request || {};
  const missing = new Set(result.missing || []);
  const waiting = Boolean(result.clarify) || missing.size > 0;
  ui.readback.hidden = false;
  ui.readbackAudioHint.hidden = true;
  ui.readbackTitle.textContent = waiting ? "One more thing" : "Is this right?";

  // Read-back sentence (only when nothing is missing)
  const readback = !waiting && result.readback ? result.readback : null;
  ui.readbackText.hidden = !readback;
  ui.readbackSub.hidden = !readback;
  ui.listenBtn.hidden = !readback || !support.synthesis;
  if (readback) {
    ui.readbackText.textContent = readback.text;
    ui.readbackText.lang = (readback.language || "hi-IN").slice(0, 2);
    const roman = readback.display && readback.display !== readback.text ? readback.display : "";
    ui.readbackSub.textContent = roman;
    ui.readbackSub.hidden = !roman;
  }

  // Fields
  const medicine = request.medicine || {};
  const free = isFreeText(result);
  if (!free || app.spelling.name !== medicine.display) app.spelling = { name: free ? medicine.display : null, ok: false };
  const medicineText = medicine.medicine_id
    ? medicineLabel(medicine)
    : free
      ? [
          medicineLabel(medicine),
          h("span", { class: "spell-chip" }, SPELL_CHIP),
          h(
            "label",
            { class: "spell-ok" },
            h("input", {
              type: "checkbox",
              checked: app.spelling.ok,
              onchange: (event) => {
                app.spelling.ok = event.target.checked;
                renderDemoLimit(result);
              },
            }),
            " The spelling is right",
          ),
        ]
      : "Not understood yet";
  fill(ui.fields,
    field("Medicine", medicineText, {
      missing: !(medicine.medicine_id || free) || missing.has("medicine") || missing.has("strength"),
    }),
    field(
      "Quantity",
      request.quantity ? quantityLabel(request.quantity, request.unit) : "Not said",
      { note: request.quantity ? "" : "1 will be searched" },
    ),
    field("Near", placeName(request.area) || "Not said", { missing: missing.has("area") || !request.area }),
    field("Needed by", (request.needed_by && request.needed_by.text) || "Not said"),
    field("Name for the shop", request.requester_first_name || "Not said", {
      missing: missing.has("requester_first_name") || !request.requester_first_name,
      note: request.requester_first_name ? "first name only" : "",
    }),
  );

  renderClarify(result);
  renderDemoLimit(result);
  scrollTo(ui.readback);

  if (waiting) {
    announce(result.clarify ? result.clarify.question.display || result.clarify.question.text : "");
  } else {
    announce(`Is this right? ${readback ? readback.display || readback.text : ""}`);
  }

  // Voice loop: speak what we understood when spoken replies are on; auto-listen only for browser mic.
  if (shouldSpeak()) {
    const line = waiting && result.clarify ? result.clarify.question : readback;
    if (line) {
      speakWithFallback(line, ui.readbackAudioHint, () => {
        if (app.usedVoice && support.recognition && !app.hunt && !recognizer) {
          startListening({ purpose: waiting ? "answer" : "confirm" });
        }
      });
    }
  }
}

function renderClarify(result) {
  const clarify = result.clarify;
  ui.clarify.hidden = !clarify;
  fill(ui.clarifyOptions);
  ui.clarifyForm.hidden = true;
  if (!clarify) return;
  const question = clarify.question || {};
  fill(ui.clarifyQuestion,
    h("span", { lang: (question.language || "hi-IN").slice(0, 2) }, question.text || ""),
    question.display && question.display !== question.text
      ? h("span", { class: "sub block" }, question.display)
      : null,
  );
  const options = clarify.options || [];
  if (options.length) {
    for (const option of options) {
      ui.clarifyOptions.append(
        h(
          "button",
          { class: "chip", type: "button", onclick: () => answerClarify(option.value) },
          option.label,
        ),
      );
    }
  } else {
    ui.clarifyInput.value = "";
    ui.clarifyInput.placeholder =
      clarify.field === "area"
        ? "For example: the area or a landmark near you"
        : clarify.field === "requester_first_name"
          ? "First name only"
          : "Type your answer";
    ui.clarifyForm.hidden = false;
  }
}

function answerClarify(value) {
  const text = String(value || "").trim();
  if (!text) return;
  submitUtterance(text, { answer: true });
}

function renderDemoLimit(result) {
  const request = result.request || {};
  const waiting = Boolean(result.clarify) || (result.missing && result.missing.length > 0);
  if (isNearbyLive()) {
    const medicine = request.medicine || {};
    // A catalogue medicine, or a name as said whose spelling the user has confirmed.
    const known = Boolean(medicine.medicine_id) || (isFreeText(result) && app.spelling.ok);
    ui.startBtn.disabled = waiting || !known;
    ui.speedSel.value = "1";
    ui.speedSel.disabled = true;
    if (ui.speedWrap) ui.speedWrap.hidden = true;
    ui.demoLimit.hidden = waiting;
    ui.nearbyPlan.hidden = true; // the request changed: look the shops up again before calling
    fill(ui.nearbyPlan);
    const where = app.location ? app.location.label : request.area || "the area you named";
    ui.demoLimit.textContent =
      `Real calls: up to 8 pharmacies ${nearText(where)} will be called after you confirm the list. ` +
      "Each is asked for permission first. " +
      (app.config.allow_holds
        ? "The AI asks the shop to keep it aside under your first name."
        : "The AI does not ask for a hold: you get the shop's number to call and reserve.");
    return;
  }
  const scenario = scenarioFor(request);
  ui.startBtn.disabled = waiting || !scenario;
  ui.demoLimit.hidden = false;
  if (waiting) {
    ui.demoLimit.hidden = true;
    return;
  }
  if (!scenario) {
    ui.speedSel.disabled = false;
    if (ui.speedWrap) ui.speedWrap.hidden = false;
    const names = app.config.demo_scenarios
      .filter((s) => s.id !== "provider_down")
      .map((s) => s.request && s.request.medicine && s.request.medicine.display)
      .filter(Boolean);
    ui.demoLimit.textContent =
      `This demo has scripted shops only for ${names.join(" and ")}. ` +
      "Pick one of the examples above. To search any medicine, run Sau Phone live with your own " +
      "Sarvam and Vobiz keys (see the README).";
    return;
  }
  if (isHybridScenario(scenario)) {
    ui.speedSel.value = "1";
    ui.speedSel.disabled = true;
    if (ui.speedWrap) ui.speedWrap.hidden = true;
    ui.demoLimit.textContent =
      "Hybrid live mode: 7 shops are simulated and 1 (Sai Medicals) places a real call to a volunteer who agreed to test calls using your request above.";
    return;
  }
  ui.speedSel.disabled = false;
  if (ui.speedWrap) ui.speedWrap.hidden = false;
  const recorded = scenario.request;
  if (!recorded) {
    ui.demoLimit.textContent =
      "Demo mode replays a recorded search with scripted shops. No real phone is called.";
    return;
  }
  const diffs = differences(request, recorded);
  const summary =
    `${medicineLabel(recorded.medicine)}, ${quantityLabel(recorded.quantity, recorded.unit)}, ` +
    `${nearText(recorded.area)}, for ${recorded.requester_first_name}`;
  const list =
    diffs.length > 1 ? `${diffs.slice(0, -1).join(", ")} and ${diffs[diffs.length - 1]}` : diffs[0];
  ui.demoLimit.textContent = diffs.length
    ? `Demo mode replays one recorded search: ${summary}. Your ${list} ` +
      `${diffs.length === 1 ? "is" : "are"} different, so the board shows the recording, ` +
      "not your exact words."
    : `Demo mode replays a recorded search with scripted shops: ${summary}. No real phone is called.`;
}

function changeRequest() {
  stopListening();
  stopSpeaking();
  app.editing = true;
  ui.utterance.placeholder = "Say or type what to change, for example: nahi, teen vial";
  ui.utterance.value = "";
  ui.utterance.focus();
  scrollTo(ui.ask);
  if (app.usedVoice && support.recognition) startListening({ purpose: "request" });
}

// ---------------------------------------------------------------------------------------------
// Microphone

function setMic(listening) {
  ui.micBtn.setAttribute("aria-pressed", String(listening));
  ui.micHint.textContent = listening ? "Listening. Tap to stop." : "Tap and speak";
}

function micError(code) {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return "The microphone is blocked. Allow it in the address bar, or type your request.";
    case "network":
      return "Speech input needs an internet connection in this browser. Type, or dictate with Wispr Flow.";
    case "audio-capture":
      return "No microphone found. Type your request instead.";
    case "language-not-supported":
      return "This browser cannot listen in that language. Pick another language, or type.";
    default:
      return "Speech input stopped. Type your request, or try the microphone again.";
  }
}

function startListening({ purpose }) {
  if (!support.recognition || recognizer) return;
  stopSpeaking();
  setMic(true);
  if (purpose === "confirm") ui.micHint.textContent = "Listening for yes or no";
  recognizer = createRecognizer({
    lang: app.lang,
    onInterim: (text) => {
      if (purpose === "request") ui.utterance.value = text;
    },
    onEnd: ({ text, error }) => {
      recognizer = null;
      setMic(false);
      if (error && error !== "no-speech" && error !== "aborted") {
        showNotice(micError(error));
        return;
      }
      if (!text) {
        ui.micHint.textContent = "I did not hear anything. Tap the mic and try again.";
        return;
      }
      onSpeech(text, purpose);
    },
  });
  if (recognizer) recognizer.start();
}

function stopListening() {
  if (recognizer) {
    recognizer.abort();
    recognizer = null;
    setMic(false);
  }
}

function onSpeech(text, purpose) {
  if (purpose === "confirm") {
    const answer = yesNo(text);
    if (answer === "yes") startHunt();
    else if (answer === "no") changeRequest();
    else ui.micHint.textContent = "Say yes or no, or use the buttons.";
    return;
  }
  app.usedVoice = true;
  ui.utterance.value = text;
  submitUtterance(text, { answer: purpose === "answer" });
}

function toggleMic() {
  if (recognizer) {
    recognizer.stop();
    return;
  }
  startListening({ purpose: pendingClarify() && !app.editing ? "answer" : "request" });
}

// ---------------------------------------------------------------------------------------------
// Step 3: the hunt

function resetBoard() {
  closeStream();
  stopTicker();
  tileViews.clear();
  fill(ui.tiles);
  ui.result.hidden = true;
  ui.resultAudioHint.hidden = true;
  ui.manualShops.hidden = true;
  fill(ui.manualList);
  fill(ui.resultExtra);
  app.state = emptyState();
  app.clockFloor = 0;
  app.spokeResult = false;
  app.resultSpeech = null;
  for (const button of [ui.resultCallBtn, ui.directionsBtn, ui.whatsappBtn]) setAction(button, null);
  app.announced = new Set();
  ui.huntClock.textContent = "00:00";
  if (ui.huntHeldLabel) {
    ui.huntHeldLabel.textContent = isNearbyLive() && app.config && !app.config.allow_holds ? "Found" : "Held";
  }
  ui.huntHeld.textContent = "0 / 0";
}

function showHunt({ replay = false, demo = false } = {}) {
  app.replay = replay;
  if (replay) setReplayBanner();
  else if (demo) setDemoBanner();
  ui.ask.hidden = true;
  ui.readback.hidden = true;
  ui.hunt.hidden = false;
  ui.cancelBtn.hidden = replay;
  ui.cancelBtn.disabled = false;
  ui.cancelBtn.textContent = stopButtonLabel();
  ui.againBtn.textContent = replay ? "Try your own search" : "Search again";
  ui.shareBtn.hidden = replay;
  // The ask and read-back steps just closed, so the board starts at the top of the page. Jump there
  // at once: a smooth scroll gets cut short when the tiles arrive a moment later, which left the
  // board's title hidden above the screen.
  window.scrollTo(0, 0);
}

/** What to search near: my location wins; a typed or spoken area only when it is the user's own. */
function nearbyQuery(prefer = null) {
  const area = app.request && app.request.area ? String(app.request.area).trim() : "";
  const query = {};
  if (app.location) query.location = { lat: app.location.lat, lng: app.location.lng };
  if (area && !(app.location && area === app.location.label)) query.area = area;
  if (prefer) query.prefer = prefer;
  return query;
}

/** Step 1 of a nearby hunt: find the shops and show them. Nothing is dialled here. */
async function findNearbyShops(container, query) {
  clearNotice();
  container.hidden = false;
  fill(container, h("p", { class: "hint" }, "Looking up pharmacies nearby..."));
  try {
    const found = await api("/api/nearby/locate", {
      method: "POST",
      headers: app.liveCode ? { "X-Live-Code": app.liveCode } : {},
      body: query,
    });
    if (found.status === "choose_location") {
      renderPlaceChoice(container, query, found);
      return null;
    }
    app.lastQuery = { ...query, prefer: found.basis };
    renderPlan(container, found);
    return found;
  } catch (error) {
    fill(container, h("p", { class: "notice" }, problemText(error)));
    return null;
  }
}

/** My location and the named area are different places: show both and let the user pick. */
function renderPlaceChoice(container, query, found) {
  const named = found.named.text || found.named.label;
  fill(container,
    h(
      "p",
      { class: "notice soft" },
      `Your location is ${found.gps.label}, but the request says "${named}" (${found.named.label}), ` +
        `${found.distance_km} km away. Where should we look?`,
    ),
    h(
      "div",
      { class: "row actions" },
      h(
        "button",
        { class: "btn primary", type: "button", onclick: () => findNearbyShops(container, { ...query, prefer: "gps" }) },
        nearText(found.gps.label) === "near you"
          ? "Near my location"
          : `Near my location (${placeName(found.gps.label)})`,
      ),
      h(
        "button",
        { class: "btn ghost", type: "button", onclick: () => findNearbyShops(container, { ...query, prefer: "area" }) },
        `Near ${placeName(found.named.label)}`,
      ),
    ),
  );
  announce("Your location and the area you named are different places. Choose where to look.");
}

/** Step 2: the list and the one button that places the calls. */
function renderPlan(container, found) {
  if (!found.callable || !found.plan_id) {
    const reason = found.unavailable?.code;
    const canChangeArea = !found.callable && (!reason ||
      ["no_phone_numbers", "no_callable_numbers", "all_called_today"].includes(reason));
    fill(container,
      h("p", { class: "notice soft" }, unavailableText(found)),
      canChangeArea ? h("button", { type: "button", class: "btn ghost", onclick: tryAnotherArea }, copyFor().otherArea) : null,
    );
    scrollTo(container);
    return;
  }
  const n = found.callable;
  const items = found.shops.map((shop) =>
    h(
      "li",
      {},
      h("b", {}, shop.name),
      h(
        "span",
        { class: "plan-meta" },
        [shop.area, distanceText(shop.distance_m), shop.phone_last4 ? `phone ending ${shop.phone_last4}` : ""]
          .filter(Boolean)
          .join(" · "),
      ),
    ),
  );
  const callBtn = h(
    "button",
    { class: "btn primary shimmer big", type: "button" },
    n === 1 ? "Call this 1 shop" : `Call these ${n} shops`,
  );
  callBtn.addEventListener("click", () => startNearbyHunt(found.plan_id, n, callBtn));
  fill(container,
    h(
      "p",
      { class: "hint" },
      `${n} ${n === 1 ? "pharmacy" : "pharmacies"} ${nearText(found.label)}. Nothing is called until you press the button.`,
    ),
    h("ol", { class: "plan-list" }, ...items),
    callBtn,
  );
  announce(`${n} pharmacies found ${nearText(found.label)}. Press Call these ${n} shops to start.`);
}

/** Why a search has no list to call: each blocked state has its own message from the server. */
function unavailableText(found) {
  if (found.unavailable && found.unavailable.message) return found.unavailable.message;
  if (found.callable && !found.plan_id) {
    // Shops but no confirmable list: the voice service is older than this page.
    return "This list cannot be confirmed: the voice service is out of date. Restart it and try again.";
  }
  return `No pharmacy ${nearText(found.label)} can be called right now. Try a wider area or another place.`;
}

function tryAnotherArea() {
  // Keep the medicine and quantity. Neither GPS nor a previous list may override the new area.
  app.location = null;
  app.lastQuery = null;
  app.parsed = null;
  if (app.request) app.request = { ...app.request, area: null };
  ui.readback.hidden = true;
  ui.startBtn.disabled = true;
  ui.nearbyPlan.hidden = true;
  fill(ui.nearbyPlan);
  ui.locStatus.textContent = copyFor().areaHint;
  changeRequest();
  ui.utterance.placeholder = copyFor().areaHint;
}

/** Step 3: dial exactly the confirmed list. */
async function startNearbyHunt(planId, count, button) {
  if (!app.request || button.disabled) return;
  stopListening();
  stopSpeaking();
  clearNotice();
  button.disabled = true;
  app.speed = 1;
  const headers = { "Idempotency-Key": uid() };
  if (app.liveCode) headers["X-Live-Code"] = app.liveCode;
  try {
    const created = await api("/api/hunts", {
      method: "POST",
      headers,
      body: { playbook: "medicine_hunt", mode: "live", request: { ...app.request }, nearby_plan_id: planId },
    });
    app.hunt = { id: created.hunt_id, token: created.view_token, shareId: created.share_id };
    resetBoard();
    showHunt();
    ui.moreBtn.hidden = true;
    ui.morePlan.hidden = true;
    fill(ui.morePlan);
    setNearbyBanner(count, true);
    app.clock = { at: Date.now(), real: performance.now() };
    startTicker();
    openStream(created.stream_url);
    announce("Calling nearby pharmacies now. Each one is asked for permission first.");
  } catch (error) {
    showNotice(problemText(error));
    button.disabled = false;
  }
}

/** After a nearby hunt: offer more shops only if some nearby were not called today. */
async function offerMoreShops() {
  if (!isNearbyLive() || app.replay || !app.lastQuery) return;
  try {
    const found = await api("/api/nearby/locate", {
      method: "POST",
      headers: app.liveCode ? { "X-Live-Code": app.liveCode } : {},
      body: app.lastQuery,
    });
    if (found.status !== "ready" || !found.callable || !found.plan_id) return;
    ui.moreBtn.hidden = false;
    ui.moreBtn.onclick = () => {
      ui.moreBtn.hidden = true;
      renderPlan(ui.morePlan, found);
      ui.morePlan.hidden = false;
    };
  } catch {
    // Outside calling hours or the map is down: no offer, the result stands.
  }
}

async function startHunt({ forceDemo = false, demoScenario = null } = {}) {
  const demoOnly = Boolean(forceDemo || app.forceDemo);
  if (!demoOnly && isNearbyLive()) {
    if (ui.startBtn.disabled || !app.request) return;
    stopListening();
    stopSpeaking();
    await findNearbyShops(ui.nearbyPlan, nearbyQuery());
    return;
  }
  const scenario = (demoOnly && demoScenario) || scenarioFor(app.request);
  if (!scenario || ui.startBtn.disabled) return;
  stopListening();
  stopSpeaking();
  clearNotice();
  ui.startBtn.disabled = true;
  const hybrid = !demoOnly && isHybridScenario(scenario);
  app.speed = hybrid ? 1 : Number(ui.speedSel.value) || 1;
  const headers = { "Idempotency-Key": uid() };
  if (hybrid && app.liveCode) headers["X-Live-Code"] = app.liveCode;
  try {
    const created = await api("/api/hunts", {
      method: "POST",
      headers,
      body: {
        playbook: "medicine_hunt",
        mode: hybrid ? "live" : "demo",
        scenario: scenario.id,
        request: app.request,
        ...(hybrid ? { include_simulated: true } : { speed: app.speed }),
      },
    });
    app.hunt = { id: created.hunt_id, token: created.view_token, shareId: created.share_id };
    resetBoard();
    showHunt({ demo: !hybrid });
    app.clock = { at: Date.now(), real: performance.now() };
    startTicker();
    openStream(created.stream_url);
    announce("Calling the shops now.");
  } catch (error) {
    showNotice(problemText(error));
    ui.startBtn.disabled = false;
  }
}

async function cancelHunt() {
  if (!app.hunt) return;
  ui.cancelBtn.disabled = true;
  ui.cancelBtn.textContent =
    isSarvamBackend() && !app.replay && !app.forceDemo ? "Stopping new calls" : "Stopping the calls";
  try {
    await api(`/api/hunts/${app.hunt.id}/cancel?token=${encodeURIComponent(app.hunt.token)}`, {
      method: "POST",
    });
  } catch (error) {
    showNotice(problemText(error));
    ui.cancelBtn.disabled = false;
    ui.cancelBtn.textContent = stopButtonLabel();
  }
}

const STREAM_EVENTS = [
  "hunt.snapshot",
  "hunt.updated",
  "call.updated",
  "call.caption",
  "call.result",
  "notify.updated",
];

function openStream(url, retryMs = 0) {
  if (!retryMs) closeStream();
  const after = retryMs && app.state.lastSeq >= 0
    ? `${url.includes("?") ? "&" : "?"}after=${app.state.lastSeq}` : "";
  const source = new EventSource(url + after);
  app.stream = source;
  source.addEventListener("open", () => {
    if (app.stream !== source) return;
    ui.reconnecting.hidden = true;
    retryMs = 0;
  });
  for (const type of STREAM_EVENTS) {
    source.addEventListener(type, (message) => {
      if (app.stream !== source) return;
      let event;
      try {
        event = JSON.parse(message.data);
      } catch {
        return;
      }
      ui.reconnecting.hidden = true;
      onEvent(event);
    });
  }
  source.addEventListener("error", () => {
    if (app.stream !== source) return;
    if (isFinished(app.state)) {
      closeStream();
      return;
    }
    ui.reconnecting.hidden = false;
    // A connecting EventSource resumes with Last-Event-ID itself. Only recreate a closed one.
    if (source.readyState === EventSource.CLOSED && !app.retryTimer) {
      const delay = Math.min(15000, retryMs ? retryMs * 2 : 1000);
      app.retryTimer = window.setTimeout(() => {
        app.retryTimer = null;
        if (app.stream === source && !isFinished(app.state)) openStream(url, delay);
      }, delay);
    }
  });
}

function closeStream() {
  if (app.retryTimer) window.clearTimeout(app.retryTimer);
  app.retryTimer = null;
  ui.reconnecting.hidden = true;
  if (app.closeTimer) window.clearTimeout(app.closeTimer);
  app.closeTimer = null;
  if (app.stream) app.stream.close();
  app.stream = null;
}

function isDone(state) {
  return Boolean(state.hunt && HUNT_TERMINAL.has(state.hunt.status) && allCallsTerminal(state));
}

function onEvent(event) {
  const before = app.state;
  app.state = applyEvent(app.state, event);
  if (app.state === before) return;
  if (event.type !== "hunt.snapshot") {
    const at = Date.parse(event.at);
    if (Number.isFinite(at)) app.clock = { at, real: performance.now() };
  }
  render();
  if (!app.stream) return;
  if (event.type === "notify.updated" || isFinished(app.state)) {
    // The server closes the stream after notify.updated. Close first or EventSource reconnects.
    if (!app.closeTimer) app.closeTimer = window.setTimeout(closeStream, 1200);
  }
}

// ---------------------------------------------------------------------------------------------
// Rendering the board

function render() {
  const { hunt } = app.state;
  if (!hunt) return;
  renderHead(app.state);
  renderTiles(app.state);
  renderResult(app.state);
}

function huntStartMs(hunt) {
  return Date.parse(hunt.started_at || hunt.created_at) || app.clock.at;
}

function requestLine(request) {
  const parts = [
    medicineLabel(request.medicine),
    quantityLabel(request.quantity, request.unit),
    request.area ? nearText(request.area) : "",
    request.requester_first_name ? `for ${request.requester_first_name}` : "",
  ];
  return parts.filter(Boolean).join(", ");
}

function renderHead(state) {
  const { hunt, calls } = state;
  const done = isDone(state);
  const winner =
    calls.find((call) => call.id === hunt.winner_call_id) ||
    (hunt.summary && calls.find((call) => call.id === hunt.summary.best_call_id)) ||
    null;
  const availableWin = Boolean(hunt.status === "found" && winner && winner.status === "available");
  ui.huntStatus.className = `pill pill-${availableWin ? "available" : HUNT_PILL[hunt.status] || "talking"}`;
  ui.huntStatus.textContent = availableWin ? "In stock" : HUNT_LABEL[hunt.status] || hunt.status;
  ui.radar.classList.toggle("idle", done);
  const holdsOff = Boolean(
    (isNearbyLive() && app.config && !app.config.allow_holds) ||
      (hunt.held_quantity === 0 && calls.some((c) => c.status === "available" || stockOnly(c))),
  );
  if (holdsOff) {
    const foundQty = calls
      .filter((c) => c.status === "available" || stockOnly(c))
      .reduce((max, c) => Math.max(max, reportedQuantity(c.result)), 0);
    if (ui.huntHeldLabel) ui.huntHeldLabel.textContent = "Found";
    ui.huntHeld.textContent = `${foundQty} / ${hunt.requested_quantity}`;
  } else {
    if (ui.huntHeldLabel) ui.huntHeldLabel.textContent = "Held";
    ui.huntHeld.textContent = `${hunt.held_quantity} / ${hunt.requested_quantity}`;
  }

  let title;
  if (!HUNT_TERMINAL.has(hunt.status)) title = `Calling up to ${calls.length} ${calls.length === 1 ? 'shop' : 'shops in parallel'}`;
  else if (!done) title = "Wrapping up the other calls";
  else if (hunt.status === "found" && partialResult(hunt, winner)) title = "Partial stock";
  else if (hunt.status === "found") title = "Done: found it";
  else if (hunt.status === "exhausted") title = copyFor().noConfirmedStock;
  else if (hunt.status === "cancelled") title = "Search stopped";
  else if (hunt.status === "failed") title = copyFor(hunt.request.language).placementFailed;
  else title = "The search could not finish";
  ui.huntTitle.textContent = title;

  const note = app.replay
    ? "Replay of a recorded demo search."
    : hunt.mode === "live"
      ? isNearbyLive()
        ? `Live search: ${calls.length} real nearby ${calls.length === 1 ? "pharmacy" : "pharmacies"}, each asked for permission first.`
        : "Hybrid live search: 7 simulated shops and 1 real call."
      : `Recorded demo, played at ${app.speed}x.`;
  ui.huntSub.textContent = `${requestLine(hunt.request)}. ${note}`;
  if (done) ui.cancelBtn.hidden = true;

  if (done && !app.announced.has("done")) {
    app.announced.add("done");
    stopTicker();
    tick();
  }
  if (hunt.status === "found" && !app.announced.has("found")) {
    app.announced.add("found");
    const winner = calls.find((call) => call.id === hunt.winner_call_id);
    if (winner) announce(`${winner.shop.name} confirmed. Stopping the other calls.`);
  }
}

function renderTiles(state) {
  const winner =
    state.calls.find((call) => call.id === state.hunt.winner_call_id) ||
    (state.hunt.summary && state.calls.find((call) => call.id === state.hunt.summary.best_call_id)) ||
    state.calls.find((call) => call.status === "confirmed" || call.status === "available") ||
    null;
  for (const call of state.calls) {
    let view = tileViews.get(call.id);
    if (!view) {
      view = createTile(call);
      tileViews.set(call.id, view);
      ui.tiles.append(view.root);
    }
    updateTile(view, call, winner);
  }
}

function createTile(call) {
  const shop = call.shop;
  const pill = h("span", { class: "pill pill-queued" }, "Queued");
  const emptyCaps = h("p", { class: "cap-empty", hidden: true });
  const caps = h(
    "div",
    {
      class: "caps",
      role: "region",
      tabindex: "0",
      "aria-label": `Conversation with ${shop.name}`,
    },
    emptyCaps,
  );
  const fullBtn = h(
    "button",
    { class: "btn ghost small convo-btn", type: "button", hidden: true, "aria-haspopup": "dialog" },
    "View full conversation",
  );
  fullBtn.addEventListener("click", () => openConversation(call.id));
  const holdText = h("span", {}, "The shop asked to wait");
  const hold = h(
    "div",
    { class: "hold", hidden: true },
    h("span", { class: "dots", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
    holdText,
  );
  const foot = h("div", { class: "tile-foot" });
  const pending = h("p", { class: "hint pending", hidden: true }, SARVAM_NOTE);
  const received = h("p", { class: "received", hidden: true }, RESULT_RECEIVED);
  const langChip = h("span", { class: "langchip", title: LANG_NAME[call.language] || "" });
  const root = h(
    "article",
    { class: "tile", "data-status": call.status, "aria-label": shop.name },
    h(
      "div",
      { class: "tile-head" },
      h(
        "div",
        {},
        h("h3", {}, h("span", { class: "shop-name", title: shop.name }, shop.name), langChip),
        h(
          "p",
          { class: "where" },
          [shop.address || shop.area || "", distanceText(shop.distance_m)].filter(Boolean).join(" · "),
        ),
        call.worker === "live"
          ? h(
              "span",
              {
                class: "real",
                title:
                  typeof shop.distance_m === "number"
                    ? "Real phone call to a nearby pharmacy. It is asked for permission first."
                    : "Real phone call to a volunteer who agreed to test calls",
              },
              "REAL CALL",
            )
          : shop.is_demo
            ? h("span", { class: "sim", title: "This shop and its voice are a simulation" }, "Simulated")
            : null,
      ),
      pill,
    ),
    caps,
    fullBtn,
    pending,
    received,
    hold,
    foot,
  );
  const view = { root, pill, caps, emptyCaps, fullBtn, pending, received, hold, holdText, foot, langChip, seen: new Set(), footKey: "", pinned: true };
  // Scrolled up to read: stay there. Back at the bottom: follow new turns again.
  caps.addEventListener("scroll", () => {
    view.pinned = isAtBottom(caps);
  });
  // The result lines below the transcript arrive later and shrink it: stay on the newest turn.
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(() => {
      if (view.pinned) caps.scrollTop = caps.scrollHeight;
    }).observe(caps);
  }
  return view;
}

function isAtBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight <= PIN_SLACK_PX;
}

/** Append turns; follow the newest one only if the reader has not scrolled up. */
function appendCaptions(container, nodes, pinned) {
  if (!nodes.length) return;
  container.append(...nodes);
  if (pinned) container.scrollTop = container.scrollHeight;
}

function updateTile(view, call, winner) {
  view.root.dataset.status = call.status;
  view.pill.className = `pill pill-${call.status}`;
  view.pill.textContent = pillLabel(call);
  const sarvamLive = isSarvamBackend() && call.worker === "live";
  view.pending.hidden = !(sarvamLive && !CALL_TERMINAL.has(call.status) && !call.captions.length);
  view.received.hidden = !(sarvamLive && CALL_TERMINAL.has(call.status) &&
    !["stopped", "no_result", "failed"].includes(call.status));
  view.langChip.textContent = LANG_SHORT[call.language] || "";

  const fresh = [];
  for (const caption of call.captions) {
    if (view.seen.has(caption.caption_id)) continue;
    view.seen.add(caption.caption_id);
    fresh.push(caption);
  }
  appendCaptions(view.caps, fresh.map((caption) => captionNode(caption, call)), view.pinned);
  if (fresh.length && app.convoCallId === call.id) {
    appendCaptions(ui.convoList, fresh.map((caption) => captionNode(caption, call)), app.convoPinned);
  }
  const noConvo = call.status === "no_answer" && call.captions.length === 0;
  if (noConvo) {
    view.emptyCaps.textContent = `No conversation: ${END_REASON[call.end_reason] || "no one spoke"}`;
  }
  if (call.status === "no_result") {
    view.emptyCaps.textContent = "No result received. The call notes did not arrive.";
  }
  view.emptyCaps.hidden = !noConvo && call.status !== "no_result";
  const hasProof = Boolean(PROOF_STATUSES.has(call.status) && call.result);
  view.fullBtn.textContent = hasProof ? "View evidence" : "View full conversation";
  view.fullBtn.hidden = !hasProof && call.captions.length === 0;

  view.hold.hidden = !call.line_wait || CALL_TERMINAL.has(call.status);

  const key = JSON.stringify([
    call.status,
    call.end_reason,
    call.ended_at,
    call.result,
    call.verification,
    winner && winner.id,
    winner && winner.ended_at,
  ]);
  if (key !== view.footKey) {
    view.footKey = key;
    fill(view.foot, ...footLines(call, winner));
  }
}

/** Full proof and transcript of one call in a larger dialog (Esc or Close returns to the tile). */
function openConversation(callId) {
  const call = app.state.calls.find((c) => c.id === callId);
  if (!call || !ui.convo) return;
  app.convoCallId = callId;
  app.convoPinned = true;
  const proof = proofPanel(call);
  ui.convoTitle.textContent = proof ? `Evidence: ${call.shop.name}` : `Conversation with ${call.shop.name}`;
  ui.convoNote.hidden = !(isSarvamBackend() && call.worker === "live");
  if (ui.convoProof) {
    fill(ui.convoProof, proof);
    ui.convoProof.hidden = !proof;
  }
  fill(ui.convoList);
  appendCaptions(ui.convoList, call.captions.map((caption) => captionNode(caption, call)), true);
  if (typeof ui.convo.showModal === "function") ui.convo.showModal();
  else ui.convo.setAttribute("open", "");
  ui.convo.scrollTop = 0;
  if (ui.convoProof) ui.convoProof.scrollTop = 0;
  ui.convoList.scrollTop = proof ? 0 : ui.convoList.scrollHeight;
  ui.convoClose.focus();
}

function closeConversation() {
  app.convoCallId = null;
  if (typeof ui.convo.close === "function" && ui.convo.open) ui.convo.close();
  else ui.convo.removeAttribute("open");
}

function captionNode(caption, call) {
  const agent = caption.speaker !== "shop";
  const lang = (caption.language || call.language || "en-IN").slice(0, 2);
  const gloss =
    caption.text_en && caption.language !== "en-IN" && caption.text_en !== caption.text
      ? h("span", { class: "gloss" }, caption.text_en)
      : null;
  return h(
    "p",
    { class: `cap ${agent ? "agent" : "shop"}` },
    h("span", { class: "who" }, agent ? "Sau Phone (AI)" : "Shop"),
    h("span", { lang }, caption.text),
    gloss,
  );
}

const PROOF_STATUSES = new Set(["confirmed", "available", "needs_check"]);
// Shared replays carry statuses and numbers only, never the words said on a call.
const NOT_SHARED = "Not shared in replays";

/** Only the server-verified read-back and shop reply pair: from verification.evidence
 * (`readback` / `readback_reply`), or the server-affirmed final agent/shop turn pair when
 * `verification.deterministic.readback_affirmed` is true (pinned demo fixtures). Never a
 * client-side price substring match or unrelated in_stock quote. */
function proofQuotes(call) {
  const verification = call.verification || {};
  const evidence = verification.evidence || [];
  const caps = call.captions || [];
  const readbackItem = evidence.find((e) => e.field === "readback" && e.speaker === "agent");
  const replyItem = evidence.find((e) => e.field === "readback_reply" && e.speaker === "shop");
  let readback = readbackItem ? readbackItem.quote : null;
  let reply = replyItem ? replyItem.quote : null;
  let readbackCaption = null;
  let replyCaption = null;

  if (readback && reply) {
    let replyIndex = -1;
    for (let i = caps.length - 1; i >= 0; i -= 1) {
      if (caps[i].speaker === "shop" && caps[i].text.includes(reply)) {
        replyCaption = caps[i];
        replyIndex = i;
        break;
      }
    }
    const start = replyIndex > 0 ? replyIndex - 1 : caps.length - 1;
    for (let i = start; i >= 0; i -= 1) {
      if (caps[i].speaker === "agent" && caps[i].text.includes(readback)) {
        readbackCaption = caps[i];
        break;
      }
    }
    if (!readbackCaption) {
      for (let i = caps.length - 1; i >= 0; i -= 1) {
        if (caps[i].speaker === "agent" && caps[i].text.includes(readback)) {
          readbackCaption = caps[i];
          break;
        }
      }
    }
  } else if (!readback && !reply && verification.deterministic && verification.deterministic.readback_affirmed) {
    // Pinned demo fixtures prove readback_affirmed=true server-side without duplicating the pair in evidence.
    for (let i = caps.length - 1; i >= 1; i -= 1) {
      if (caps[i].speaker === "shop" && caps[i - 1].speaker === "agent") {
        readback = caps[i - 1].text;
        reply = caps[i].text;
        readbackCaption = caps[i - 1];
        replyCaption = caps[i];
        break;
      }
    }
  }
  return { readback, reply, readbackCaption, replyCaption };
}

function proofGloss(caption, quote, call, translated) {
  if (translated || !caption || !caption.text_en) return null;
  const lang = caption.language || call.language || "";
  if (lang === "en-IN") return null;
  if (caption.text_en === quote || caption.text_en === caption.text) return null;
  return h("span", { class: "gloss", lang: "en" }, caption.text_en);
}

const STOCK_ONLY = "In stock, hold not confirmed";

function stockOnly(call) {
  return call?.status === "confirmed" && call.result && !call.result.hold_agreed;
}

function holdStatus(result) {
  if (result.binding && result.hold_agreed == null) return "Hold not confirmed";
  if (result.hold_agreed === "yes" || result.hold_agreed === true) {
    return result.hold_until_text ? `Held until ${result.hold_until_text}` : "Held";
  }
  if (result.hold_agreed === "no" || result.hold_agreed === false) return "Not held";
  return "No hold asked: call the shop to reserve";
}

function unitPrice(result) {
  if (!result.price_inr) return "No price given";
  if (result.price_basis === "per_unit") return `${money(result.price_inr)} each`;
  if (result.price_basis === "total") {
    return `${money(result.price_inr)} in total`;
  }
  return `${money(result.price_inr)} (unit price not confirmed)`;
}

function clockTime(iso) {
  const at = Date.parse(iso || "");
  if (!Number.isFinite(at)) return null;
  return new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** "What the shop confirmed": the proof behind a result, in words a family can check. */
function proofPanel(call) {
  if (!PROOF_STATUSES.has(call.status) || !call.result) return null;
  const result = call.result;
  const { readback, reply, readbackCaption, replyCaption } = proofQuotes(call);
  const translated = isSarvamBackend() && call.worker === "live";
  const tag = translated ? h("span", { class: "translated" }, "English translation") : null;
  const lang = translated ? "en" : (call.language || "en-IN").slice(0, 2);
  const checks = result.binding?.checks || call.verification?.binding?.checks;
  const readbackGloss = readback ? proofGloss(readbackCaption, readback, call, translated) : null;
  const replyGloss = reply ? proofGloss(replyCaption, reply, call, translated) : null;
  const row = (label, ...value) => [h("dt", {}, label), h("dd", {}, ...value)];
  const qty = result.hold_quantity || result.quantity_available;
  const heading = call.status === "needs_check" ? copyFor().needsCheckHeading : "What the shop confirmed";
  const reasons =
    call.status === "needs_check"
      ? ((call.verification && call.verification.reasons) || []).map((r) => REASON[r] || r)
      : [];
  return h(
    "section",
    { class: "proof", "aria-label": `${heading}: ${call.shop.name}` },
    h("h4", {}, heading, tag),
    checks ? h("div", { class: "proof-binding" },
      h("h4", {}, "Requested vs heard"),
      h("ul", {}, ...["Medicine", "Strength", "Quantity", "Price", "Hold"].map((field) => {
        const mark = checks[field];
        const label = mark === "matched" ? "Matched" : mark === "different" ? "Different" : "Not said";
        const status = mark === "matched" ? "matched" : mark === "different" ? "mismatch" : "";
        return h("li", { class: status }, field, " ", h("strong", {}, label));
      })),
    ) : null,
    reasons.length ? h("p", { class: "proof-reason" }, `Why: ${reasons.join("; ")}`) : null,
    h(
      "dl",
      {},
      row(
        "Read back",
        readback ? h("q", { lang }, readback) : app.replay ? NOT_SHARED : "No read-back was heard",
        readbackGloss,
      ),
      row(
        "Shop replied",
        reply ? h("q", { lang }, reply) : app.replay ? NOT_SHARED : "No verified reply",
        replyGloss,
      ),
      row("Time", clockTime(replyCaption && replyCaption.at) || clockTime(call.ended_at) || "Not known"),
      row("Quantity", qty ? quantityLabel(qty, result.unit) : "Not said"),
      row(result.price_basis === "per_unit" ? "Price per unit" : "Price", unitPrice(result)),
      row("Hold", holdStatus(result)),
    ),
  );
}

// Units a shop said it has; in stock with no number counts as one (as the server's rule).
function reportedQuantity(result) {
  const value = result && result.quantity_available;
  return Number.isInteger(value) && value >= 1 ? value : 1;
}

function elapsedLabel(iso) {
  const hunt = app.state && app.state.hunt;
  const endMs = Date.parse(iso || "");
  if (!hunt || !Number.isFinite(endMs)) return "";
  const secs = Math.max(0, (endMs - huntStartMs(hunt)) / 1000);
  return secs < 60 ? `${secs.toFixed(1)} s` : formatClock(secs);
}

function footLines(call, winner) {
  const result = call.result || {};
  const lines = [];
  const unit = result.unit || "";
  switch (call.status) {
    case "confirmed": {
      const qty = result.hold_quantity || result.quantity_available;
      const winTime = elapsedLabel(call.ended_at);
      lines.push(h("span", { class: "fact" }, `${quantityLabel(qty, unit)}${priceText(result)}`.trim()));
      if (stockOnly(call)) lines.push(h("span", {}, STOCK_ONLY));
      if (partialResult(app.state?.hunt, call)) lines.push(h("span", { class: "badge-partial" }, `${qty} of ${app.state.hunt.requested_quantity} reported`));
      if (result.hold_until_text) lines.push(h("span", {}, `Held until ${result.hold_until_text}`));
      lines.push(
        h(
          "span",
          { class: "badge-ok" },
          winTime ? `Read back and confirmed by the shop \u00b7 ${winTime}` : "Read back and confirmed by the shop",
        ),
      );
      break;
    }
    case "available": {
      const winTime = elapsedLabel(call.ended_at);
      lines.push(
        h(
          "span",
          { class: "fact" },
          `${quantityLabel(result.quantity_available, unit)} in stock${priceText(result)}${winTime ? ` \u00b7 ${winTime}` : ""}`.trim(),
        ),
      );
      const wanted = (app.state && app.state.hunt && app.state.hunt.requested_quantity) || 1;
      const have = reportedQuantity(result);
      if (have < wanted) lines.push(h("span", { class: "badge-partial" }, `${have} of ${wanted} reported available`));
      if (canCallShop(call)) {
        lines.push(h("span", {}, "Call the shop to reserve"));
        lines.push(telButton(call.shop, { small: true }));
      } else {
        lines.push(h("span", {}, "No hold agreed"));
      }
      break;
    }
    case "no_stock":
      lines.push(h("span", {}, "No stock here"));
      if (result.restock_eta_text) lines.push(h("span", {}, `Restock: ${result.restock_eta_text}`));
      break;
    case "no_answer":
      lines.push(
        h(
          "span",
          {},
          CONSENT_LABEL[call.end_reason]
            ? END_REASON[call.end_reason]
            : `No answer: ${END_REASON[call.end_reason] || "no one spoke"}`,
        ),
      );
      break;
    case "needs_check": {
      lines.push(h("span", { class: "badge-check" }, "Needs a check before you rely on it"));
      for (const reason of (call.verification && call.verification.reasons) || []) {
        lines.push(h("span", {}, `Why: ${REASON[reason] || reason}`));
      }
      if (canCallShop(call)) {
        lines.push(telButton(call.shop, { small: true }));
      }
      break;
    }
    case "stopped": {
      const stopTime = elapsedLabel(call.ended_at);
      const sarvamLive = isSarvamBackend() && call.worker === "live";
      let stopText;
      if (winner) {
        const suffix = stopTime ? (sarvamLive ? ` \u00b7 new dials stopped at ${stopTime}` : ` \u00b7 ${stopTime}`) : "";
        stopText = `Stopped: ${winner.shop.name} already has it${suffix}`;
      } else {
        stopText = stopTime ? `Stopped early \u00b7 ${stopTime}` : "Stopped early";
      }
      lines.push(h("span", { class: "stop-note" }, stopText));
      if (result.in_stock && result.price_inr) {
        lines.push(h("span", {}, `It had ${quantityLabel(result.quantity_available, unit)}${priceText(result)}, not confirmed`));
      }
      break;
    }
    case "failed":
      lines.push(h("span", {}, `The call failed: ${END_REASON[call.end_reason] || "technical error"}`));
      break;
    default:
      break;
  }
  if (result.alternative_shop) {
    lines.push(h("span", { class: "referral" }, `Suggests trying: ${result.alternative_shop}`));
  }
  if (result.substitute_offered) {
    lines.push(h("span", {}, `Offered ${result.substitute_offered}. Ask your doctor before any substitute.`));
  }
  return lines;
}

/** Only the public business number of a real shop can be a callback target. */
function canCallShop(call) {
  return !app.replay && call?.worker === "live" && !call.shop.is_demo &&
    /^\+91\d{10}$/.test(call.shop.contact_phone || "");
}

function telButton(shop, { small = false, shortLabel = null } = {}) {
  return h(
    "a",
    {
      class: small ? "btn primary small tel-btn" : "btn primary shimmer tel-btn",
      href: `tel:${shop.contact_phone}`,
      ...(shortLabel ? { "aria-label": `${shortLabel} ${shop.name}` } : {}),
    },
    shortLabel || `Call ${shop.name}`,
  );
}

function basis(result) {
  if (result.price_basis === "per_unit") return "each";
  if (result.price_basis === "total") return "in total";
  return "(unit price not confirmed)";
}

/** "at \u20B9420 each", or nothing when the shop gave no price. */
function priceText(result) {
  if (!result.price_inr) return "";
  return ` at ${money(result.price_inr)} ${basis(result)}`.trimEnd();
}

// ---------------------------------------------------------------------------------------------
// The result card

function setAction(button, href) {
  button.hidden = !href;
  if (href) button.setAttribute("href", href);
  else button.removeAttribute("href");
}

function manualReason({ hunt, calls }) {
  if (hunt.status === "failed") return "placementFailed";
  if (hunt.status !== "exhausted" || !calls.length) return null;
  if (calls.every((call) => call.status === "no_answer" && ["no_answer", "busy"].includes(call.end_reason))) {
    return "unanswered";
  }
  // Missing notes do not prove that nobody answered.
  if (calls.every((call) => call.status === "no_result")) return "noConfirmedStock";
  return null;
}

function renderManualShops(state, reason) {
  ui.manualShops.hidden = !reason;
  if (!reason) {
    fill(ui.manualList);
    return;
  }
  const copy = copyFor(state.hunt.request.language);
  ui.manualTitle.textContent = copy.manual;
  ui.manualTitle.lang = state.hunt.request.language;
  const rows = state.calls.map((call) => {
    const { shop } = call;
    const simulated = call.worker === "demo" || shop.is_demo;
    return h("li", {},
      h("div", {}, h("b", {}, shop.name), h("span", { class: "plan-meta" }, shop.area || shop.address)),
      simulated ? h("span", { class: "sim" }, "Simulated") :
        canCallShop(call) ? telButton(shop, { small: true, shortLabel: copy.call }) : h("span", { class: "hint" }, "Number unavailable"),
    );
  });
  fill(ui.manualList, ...rows);
}

function renderResult(state) {
  const { hunt, calls } = state;
  if (!isFinished(state) || !hunt.summary) {
    ui.result.hidden = true;
    return;
  }
  const summary = hunt.summary;
  const best = calls.find((call) => call.id === summary.best_call_id) || null;
  const spoken = summary.spoken || null;
  const found = hunt.status === "found";
  const family = app.replay ? null : familyResult(hunt, best, app.request?.language || hunt.request.language);
  app.resultSpeech = family?.spoken || spoken;
  setAction(ui.directionsBtn, family?.directions);
  setAction(ui.whatsappBtn, family?.whatsapp);

  const confirmedWin = Boolean(found && best && best.status === "confirmed");
  const availableWin = Boolean(found && best && best.status === "available");

  ui.result.hidden = false;
  ui.result.classList.toggle("available", availableWin);
  ui.result.classList.toggle("not-found", hunt.status === "exhausted" || hunt.status === "failed");
  ui.result.classList.toggle("cancelled", hunt.status === "cancelled");
  ui.resultEyebrow.textContent = confirmedWin ? "Confirmed hold" : availableWin ? "In stock" : found ? "Found" : "Result";
  if (stockOnly(best)) ui.resultEyebrow.textContent = STOCK_ONLY;
  if (partialResult(hunt, best)) ui.resultEyebrow.textContent = "Partial stock";
  const manual = manualReason(state);
  const fallback = manual === "placementFailed" || manual === "unanswered";
  ui.resultTitle.textContent = fallback
    ? spoken?.text || copyFor(hunt.request.language)[manual]
    : resultTitle(hunt, best);
  ui.resultTitle.lang = fallback ? hunt.request.language : "en";
  renderManualShops(state, manual);
  if (ui.resultCounts) {
    const countsText = hunt.status === "exhausted" ? outcomeSummaryText(calls) : "";
    ui.resultCounts.textContent = countsText;
    ui.resultCounts.hidden = !countsText;
  }

  ui.resultText.hidden = !spoken || fallback;
  ui.resultSub.hidden = !spoken;
  if (spoken) {
    ui.resultText.textContent = spoken.text;
    ui.resultText.lang = (spoken.language || "hi-IN").slice(0, 2);
    const roman = spoken.display && spoken.display !== spoken.text ? spoken.display : "";
    ui.resultSub.textContent = roman;
    ui.resultSub.hidden = !roman;
  }

  ui.resultFacts.hidden = Boolean(manual);
  ui.resultExtra.hidden = Boolean(manual);
  fill(ui.resultFacts, ...(manual ? [] : resultFacts(state, best)));
  fill(ui.resultExtra, ...(manual ? [] : resultExtra(state)));
  const target = best || calls.find((call) => call.status === "needs_check" && canCallShop(call));
  const callShop = canCallShop(target) ? target.shop : null;
  setAction(ui.resultCallBtn, callShop ? `tel:${callShop.contact_phone}` : null);
  if (callShop) ui.resultCallBtn.textContent = `Call ${callShop.name}`;
  ui.speakBtn.className = callShop || manual ? "btn ghost" : "btn primary shimmer";
  ui.moreBtn.className = callShop ? "btn ghost" : "btn primary shimmer";
  ui.againBtn.className = manual ? "btn primary shimmer" : "btn ghost";
  if (ui.resultEvidenceBtn) {
    const evidenceCall =
      best && PROOF_STATUSES.has(best.status) && best.result
        ? best
        : calls.find((c) => c.status === "needs_check" && c.result) || null;
    if (evidenceCall) {
      ui.resultEvidenceBtn.hidden = false;
      ui.resultEvidenceBtn.onclick = () => openConversation(evidenceCall.id);
    } else {
      ui.resultEvidenceBtn.hidden = true;
      ui.resultEvidenceBtn.onclick = null;
    }
  }
  ui.speakBtn.hidden = !app.resultSpeech || !support.synthesis;

  if (!app.announced.has("result")) {
    app.announced.add("result");
    if (hunt.status !== "failed") offerMoreShops();
    announce(spoken ? spoken.display || spoken.text : ui.resultTitle.textContent);
    if (shouldSpeak() && app.resultSpeech && !app.spokeResult) {
      app.spokeResult = true;
      speakWithFallback(app.resultSpeech, ui.resultAudioHint);
    }
    if (!app.replay) scrollTo(ui.result);
  }
}

function outcomeCounts(calls) {
  let noStock = 0;
  let noAnswer = 0;
  let needsCheck = 0;
  let declined = 0;
  let noConsent = 0;
  let automated = 0;
  let stopped = 0;
  let failed = 0;
  for (const call of calls) {
    if (call.status === "no_stock") noStock += 1;
    else if (call.status === "needs_check") needsCheck += 1;
    else if (call.status === "stopped") stopped += 1;
    else if (call.status === "failed") failed += 1;
    else if (call.status === "no_answer" || call.status === "no_result") {
      if (call.end_reason === "declined") declined += 1;
      else if (call.end_reason === "no_consent") noConsent += 1;
      else if (call.end_reason === "automated_line") automated += 1;
      else noAnswer += 1;
    }
  }
  return { noStock, noAnswer, needsCheck, declined, noConsent, automated, stopped, failed };
}

function outcomeSummaryText(calls) {
  const c = outcomeCounts(calls);
  const parts = [];
  if (c.noStock) parts.push(`${c.noStock} no stock`);
  if (c.noAnswer) parts.push(`${c.noAnswer} no answer`);
  if (c.needsCheck) parts.push(`${c.needsCheck} needs check`);
  if (c.declined) parts.push(`${c.declined} declined`);
  if (c.noConsent) parts.push(`${c.noConsent} no consent`);
  if (c.automated) parts.push(`${c.automated} automated line`);
  if (c.failed) parts.push(`${c.failed} failed`);
  return parts.join(" \u00b7 ");
}

function partialResult(hunt, best) {
  if (!hunt || !best?.result || hunt.status !== "found") return false;
  const qty = best.result.hold_quantity || reportedQuantity(best.result);
  return qty < hunt.requested_quantity;
}

function resultTitle(hunt, best) {
  if (hunt.status === "found" && best) {
    if (partialResult(hunt, best)) {
      const qty = best.result.hold_quantity || reportedQuantity(best.result);
      return `${qty} of ${hunt.requested_quantity} at ${best.shop.name}`;
    }
    if (stockOnly(best)) return `In stock at ${best.shop.name}`;
    return best.status === "confirmed" ? `Held for you at ${best.shop.name}` : `In stock at ${best.shop.name}`;
  }
  if (hunt.status === "found") return "Found";
  if (hunt.status === "exhausted") return copyFor().noConfirmedStock;
  if (hunt.status === "cancelled") return "You stopped the search";
  return "The search could not finish";
}

function fact(label, value, wide = false) {
  return h("div", wide ? { class: "wide" } : {}, h("dt", {}, label), h("dd", {}, value));
}

function resultFacts(state, best) {
  const { hunt, calls } = state;
  const facts = [];
  if (best && best.result) {
    const result = best.result;
    const qty = result.hold_quantity || result.quantity_available;
    const med = (hunt.request && hunt.request.medicine) || {};
    const medLead = [med.display || med.query, med.strength].filter(Boolean).join(" ");
    const qtyPart = qty ? quantityLabel(qty, result.unit) : "";
    const pricePart = result.price_inr ? `${money(result.price_inr)} ${basis(result)}`.trim() : "";
    const leadValue = [medLead, qtyPart, pricePart].filter(Boolean).join(" \u00b7 ");
    if (leadValue) facts.push(fact("Medicine", leadValue, true));
    if (result.price_inr && result.price_basis === "per_unit" && qty > 1) {
      facts.push(fact("Total", money(result.price_inr * qty)));
    }
    facts.push(fact("Shop", best.shop.name));
    facts.push(fact("Where", best.shop.address || best.shop.area || "", true));
    if (stockOnly(best)) facts.push(fact("Hold", "Hold not confirmed"));
    if (result.hold_until_text) facts.push(fact("Held until", result.hold_until_text));
    if (result.hold_agreed && hunt.request.requester_first_name) {
      facts.push(fact("Under the name", hunt.request.requester_first_name));
    }
    return facts;
  }
  facts.push(fact("Shops called", String(calls.length)));
  const c = outcomeCounts(calls);
  const rows = [
    [c.noStock, "No stock"],
    [c.noAnswer, "No answer"],
    [c.needsCheck, "Needs a check"],
    [c.declined, "Declined"],
    [c.noConsent, "No consent"],
    [c.automated, "Automated line"],
    [c.stopped, "Stopped early"],
    [c.failed, "Failed"],
  ];
  for (const [count, label] of rows) {
    if (count) facts.push(fact(label, String(count)));
  }
  return facts;
}

function resultExtra(state) {
  const { hunt, calls, notify } = state;
  const summary = hunt.summary;
  const lines = [];
  const shopOf = (id) => {
    const call = calls.find((c) => c.id === id);
    return call ? call.shop.name : "a shop";
  };
  const best = calls.find((c) => c.id === summary.best_call_id);
  if (best && best.status === "available" && best.result) {
    const wanted = hunt.requested_quantity || 1;
    const have = reportedQuantity(best.result);
    if (have < wanted) {
      lines.push(
        h(
          "p",
          { class: "badge-partial" },
          `${have} of ${wanted} ${plural(wanted, best.result.unit || "")} reported`.trim(),
        ),
      );
    }
  }
  for (const id of summary.available || []) {
    if (best && id === best.id) continue;
    const call = calls.find((c) => c.id === id);
    const result = (call && call.result) || {};
    lines.push(h("p", {}, h("b", {}, `${shopOf(id)}: `), `in stock, ${quantityLabel(result.quantity_available, result.unit)}${priceText(result)}, no hold agreed.`));
  }
  for (const id of summary.needs_check || []) {
    const call = calls.find((c) => c.id === id);
    const reasons = ((call && call.verification && call.verification.reasons) || []).map((r) => REASON[r] || r);
    lines.push(
      h(
        "p",
        {},
        h("b", {}, `${shopOf(id)}: `),
        `needs a check${reasons.length ? ` (${reasons.join("; ")})` : ""}.`,
        canCallShop(call) ? telButton(call.shop, { small: true }) : null,
      ),
    );
  }
  const referrals = summary.referrals || [];
  if (referrals.length) {
    lines.push(h("h3", { class: "extra-title" }, "Shops suggested trying"));
    lines.push(
      h(
        "ul",
        { class: "referrals" },
        ...referrals.map((referral) => h("li", {}, h("b", {}, shopOf(referral.from_call_id)), `: try ${referral.name}`)),
      ),
    );
    lines.push(h("p", { class: "hint" }, "Sau Phone has not called these. Check with the shop before you go."));
  }
  for (const call of calls) {
    const substitute = call.result && call.result.substitute_offered;
    if (substitute) {
      lines.push(h("p", {}, h("b", {}, `${call.shop.name} offered ${substitute}. `), "Ask your doctor before using any substitute."));
    }
  }
  if (notify && notify.status === "sent") {
    lines.push(h("p", {}, "Report sent to this browser."));
  }
  lines.push(
    h(
      "p",
      { class: "hint" },
      hunt.mode === "live" && calls.some((call) => typeof call.shop.distance_m === "number")
        ? "Prices and stock are what each shop said on the call. Nearby listings are called with a request for permission before stock questions."
        : hunt.mode === "live"
        ? "Prices and stock are what each shop said on the call. 7 shops are simulated and 1 is a real call to a volunteer."
        : "Prices and stock are what each shop said on the call. The demo shops are simulated.",
    ),
  );
  return lines;
}

// ---------------------------------------------------------------------------------------------
// Clock

function startTicker() {
  stopTicker();
  app.ticker = window.setInterval(tick, 250);
}

function stopTicker() {
  if (app.ticker) window.clearInterval(app.ticker);
  app.ticker = null;
}

function tick() {
  const { hunt } = app.state;
  if (!hunt) return;
  const start = huntStartMs(hunt);
  let elapsed;
  if (hunt.ended_at) {
    elapsed = Date.parse(hunt.ended_at) - start;
  } else {
    const extra = Math.max(0, performance.now() - app.clock.real) * app.speed;
    elapsed = Math.max(app.clockFloor, app.clock.at - start + extra);
  }
  elapsed = Math.max(0, elapsed);
  app.clockFloor = elapsed;
  ui.huntClock.textContent = formatClock(elapsed / 1000);

  for (const call of app.state.calls) {
    const view = tileViews.get(call.id);
    if (view && SARVAM_WAITING.has(call.status) && isSarvamBackend()) view.pill.textContent = pillLabel(call);
    if (!view || !call.line_wait || !call.line_wait_since) continue;
    const seconds = Math.max(0, Math.round((start + elapsed - Date.parse(call.line_wait_since)) / 1000));
    view.holdText.textContent = `The shop asked to wait, ${seconds} s`;
  }
}

// ---------------------------------------------------------------------------------------------
// Replay of a shared, recorded hunt (/?replay=<share_id>)

async function startReplay(shareId, speed) {
  app.replay = true;
  setReplayBanner();
  app.speed = speed;
  try {
    const data = await api(`/api/share/${encodeURIComponent(shareId)}`);
    const snapshot = data.snapshot;
    resetBoard();
    showHunt({ replay: true });
    app.clock = { at: Date.parse(data.recorded_at) || Date.now(), real: performance.now() };
    app.state = applyEvent(emptyState(), {
      v: 1,
      seq: snapshot.last_seq || 0,
      type: "hunt.snapshot",
      at: data.recorded_at,
      data: snapshot,
    });
    render();
    startTicker();
    let previous = Date.parse(data.recorded_at) || 0;
    for (const event of data.events) {
      if (event.seq <= (snapshot.last_seq || 0)) continue;
      const at = Date.parse(event.at) || previous;
      const wait = Math.min(3000, Math.max(0, (at - previous) / speed));
      previous = Math.max(previous, at);
      await new Promise((resolve) => window.setTimeout(resolve, wait));
      onEvent(event);
    }
    tick();
  } catch (error) {
    const missing = error instanceof ApiProblem && error.problem.status === 404;
    showNotice(
      missing
        ? "That replay is not available. Replays are kept only while the server keeps running."
        : problemText(error),
    );
    ui.hunt.hidden = true;
    ui.ask.hidden = false;
  }
}

// ---------------------------------------------------------------------------------------------
// Actions and wiring

function searchAgain() {
  resetBoard();
  stopSpeaking();
  stopListening();
  clearNotice();
  app.hunt = null;
  app.parsed = null;
  app.request = null;
  app.editing = false;
  app.usedVoice = false;
  if (app.replay || app.forceDemo) {
    app.replay = false;
    app.forceDemo = false;
    history.replaceState(null, "", location.pathname);
    if (app.config) renderConfig();
  }
  ui.hunt.hidden = true;
  ui.readback.hidden = true;
  ui.ask.hidden = false;
  ui.moreBtn.hidden = true;
  ui.morePlan.hidden = true;
  fill(ui.morePlan);
  if (isNearbyLive()) setNearbyBanner(app.location ? app.location.callable : 8);
  ui.utterance.placeholder = utterancePlaceholder();
  ui.utterance.focus();
  scrollTo(ui.ask);
}

async function copyReplayLink() {
  if (!app.hunt) return;
  const link = `${location.origin}${location.pathname}?replay=${encodeURIComponent(app.hunt.shareId)}`;
  try {
    await navigator.clipboard.writeText(link);
    announce("Replay link copied.");
    ui.shareBtn.textContent = "Link copied";
  } catch {
    window.prompt("Copy this replay link", link);
  }
  window.setTimeout(() => {
    ui.shareBtn.textContent = "Copy replay link";
  }, 2500);
}

function bindEvents() {
  ui.locBtn.addEventListener("click", () => useMyLocation());
  ui.understandBtn.addEventListener("click", () => {
    stopListening();
    submitUtterance(ui.utterance.value);
  });
  ui.utterance.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      stopListening();
      submitUtterance(ui.utterance.value);
    }
  });
  if (ui.speakAloud) {
    ui.speakAloud.addEventListener("change", () => {
      setSpeakAloud(ui.speakAloud.checked, { persist: true });
    });
  }
  ui.micBtn.addEventListener("click", toggleMic);
  for (const button of ui.langBtns) {
    button.addEventListener("click", () => setLang(button.dataset.lang));
    button.addEventListener("keydown", (event) => {
      const index = ui.langBtns.indexOf(button);
      const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
      if (!step) return;
      event.preventDefault();
      const next = ui.langBtns[(index + step + ui.langBtns.length) % ui.langBtns.length];
      setLang(next.dataset.lang);
      next.focus();
    });
  }
  ui.listenBtn.addEventListener("click", () => {
    const line = app.parsed && app.parsed.readback;
    if (line) speakWithFallback(line, ui.readbackAudioHint);
  });
  ui.clarifyForm.addEventListener("submit", (event) => {
    event.preventDefault();
    answerClarify(ui.clarifyInput.value);
  });
  ui.startBtn.addEventListener("click", () => startHunt());
  ui.changeBtn.addEventListener("click", changeRequest);
  ui.speedSel.addEventListener("change", () => {
    app.speed = Number(ui.speedSel.value) || 1;
  });
  ui.cancelBtn.addEventListener("click", cancelHunt);
  ui.againBtn.addEventListener("click", searchAgain);
  ui.convoClose.addEventListener("click", closeConversation);
  ui.convo.addEventListener("close", () => {
    app.convoCallId = null;
  });
  ui.convo.addEventListener("click", (event) => {
    if (event.target === ui.convo) closeConversation(); // a tap on the backdrop
  });
  ui.convoList.addEventListener("scroll", () => {
    app.convoPinned = isAtBottom(ui.convoList);
  });
  ui.shareBtn.addEventListener("click", copyReplayLink);
  ui.speakBtn.addEventListener("click", () => {
    if (isSpeaking()) stopSpeaking();
    else if (app.resultSpeech) speakWithFallback(app.resultSpeech, ui.resultAudioHint);
  });
}

async function autoDemo(scenarioId, speed) {
  app.forceDemo = true;
  setDemoBanner();
  const scenario = app.config.demo_scenarios.find((s) => s.id === scenarioId);
  if (!scenario) return;
  if (![...ui.speedSel.options].some((option) => option.value === String(speed))) {
    ui.speedSel.append(h("option", { value: String(speed) }, `${speed}x`));
  }
  ui.speedSel.value = String(speed);
  if (scenario.id === "provider_down") {
    // This shortcut should work even when intake services are down.
    app.request = scenario.request;
    await startHunt({ forceDemo: true, demoScenario: scenario });
    return;
  }
  if (!scenario.sample_utterance) return;
  ui.utterance.value = scenario.sample_utterance;
  await submitUtterance(scenario.sample_utterance);
  if (!ui.startBtn.disabled) await startHunt({ forceDemo: true });
}

async function init() {
  bindEvents();
  setLang("hi-IN");
  const params = new URLSearchParams(window.location.search);
  app.liveCode = (params.get("code") || "").trim();
  app.replay = Boolean(params.get("replay"));
  app.forceDemo = Boolean(!app.replay && params.get("demo"));
  const speed = Math.min(8, Math.max(0.25, Number(params.get("speed")) || 1));
  try {
    app.config = await api("/api/config");
  } catch (error) {
    showNotice(problemText(error));
    return;
  }
  renderConfig();
  const stageMode = Boolean(app.liveCode || (app.config && app.config.live_mode !== "demo"));
  const savedSpeak = readSpeakPref();
  const voiceParam = params.get("voice");
  const initialSpeak = voiceParam === "1" ? true : voiceParam === "0" ? false : savedSpeak !== null ? savedSpeak : stageMode;
  setSpeakAloud(initialSpeak);
  if (params.get("replay")) {
    await startReplay(params.get("replay"), speed > 1 ? speed : 4);
  } else if (params.get("demo")) {
    if (voiceParam === "1") app.usedVoice = true;
    await autoDemo(params.get("demo"), speed);
  } else {
    ui.utterance.focus();
  }
}

init();
