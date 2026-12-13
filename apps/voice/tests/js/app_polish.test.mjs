// Behavioral tests for apps/voice/app/static/app.js using a lightweight in-memory DOM.
// Runs under `node --test apps/voice/tests/js/*.test.mjs` with zero external dependencies.

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STATIC_DIR = path.resolve(HERE, "../../app/static");
const INDEX_HTML = fs.readFileSync(path.join(STATIC_DIR, "index.html"), "utf8");
const APP_URL = pathToFileURL(path.join(STATIC_DIR, "app.js")).href;

class FakeClassList {
  constructor(initial = "") {
    this._set = new Set(String(initial).split(/\s+/).filter(Boolean));
  }
  add(...names) {
    for (const n of names) if (n) this._set.add(n);
  }
  remove(...names) {
    for (const n of names) this._set.delete(n);
  }
  toggle(name, force) {
    if (force === undefined) {
      if (this._set.has(name)) {
        this._set.delete(name);
        return false;
      }
      this._set.add(name);
      return true;
    }
    if (force) this._set.add(name);
    else this._set.delete(name);
    return Boolean(force);
  }
  contains(name) {
    return this._set.has(name);
  }
  toString() {
    return [...this._set].join(" ");
  }
}

class FakeElement {
  constructor(tag, { id = "", className = "", attrs = {} } = {}) {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.attributes = { ...attrs };
    this.dataset = {};
    for (const [k, v] of Object.entries(attrs)) {
      if (k.startsWith("data-")) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[camel] = v;
      }
    }
    this.classList = new FakeClassList(className);
    this.children = [];
    this._text = "";
    this.hidden = Boolean(attrs.hidden !== undefined);
    this.disabled = false;
    this.checked = false;
    this.value = "";
    this.placeholder = attrs.placeholder || "";
    this.title = attrs.title || "";
    this.tabIndex = 0;
    this.open = false;
    this.scrollTop = 0;
    this.scrollHeight = 100;
    this.clientHeight = 100;
    this.listeners = new Map();
    this.options = [];
    this.style = {};
    this.focused = false;
  }
  get className() {
    return this.classList.toString();
  }
  set className(val) {
    this.classList = new FakeClassList(val);
  }
  get textContent() {
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join("");
  }
  set textContent(val) {
    this.children = [];
    this._text = String(val ?? "");
  }
  setAttribute(name, val) {
    const str = String(val);
    this.attributes[name] = str;
    if (name === "class") this.className = str;
    if (name === "id") this.id = str;
    if (name === "hidden") this.hidden = true;
    if (name.startsWith("data-")) {
      const camel = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[camel] = str;
    }
  }
  getAttribute(name) {
    return this.attributes[name] ?? null;
  }
  removeAttribute(name) {
    delete this.attributes[name];
    if (name === "hidden") this.hidden = false;
    if (name === "open") this.open = false;
  }
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  dispatchEvent(event) {
    for (const fn of this.listeners.get(event.type) || []) fn(event);
  }
  click() {
    if (this.disabled) return;
    if (this.onclick) this.onclick({ type: "click", target: this });
    this.dispatchEvent({ type: "click", target: this, preventDefault() {} });
  }
  append(...nodes) {
    for (const node of nodes) {
      if (node === null || node === undefined) continue;
      this.children.push(node);
      if (this.tagName === "SELECT" && node instanceof FakeElement && node.tagName === "OPTION") {
        this.options.push(node);
      }
    }
  }
  replaceChildren(...nodes) {
    this._text = "";
    this.children = [];
    this.append(...nodes);
  }
  focus() {
    this.focused = true;
  }
  scrollIntoView() {}
  showModal() {
    this.open = true;
  }
  close() {
    this.open = false;
    this.dispatchEvent({ type: "close", target: this });
  }
  querySelectorAll(sel) {
    const out = [];
    const match = (el) => {
      if (!(el instanceof FakeElement)) return false;
      if (sel.startsWith(".")) return el.classList.contains(sel.slice(1));
      if (sel.startsWith("#")) return el.id === sel.slice(1);
      return el.tagName.toLowerCase() === sel.toLowerCase();
    };
    const walk = (node) => {
      for (const child of node.children || []) {
        if (child instanceof FakeElement) {
          if (match(child)) out.push(child);
          walk(child);
        }
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) {
    return this.querySelectorAll(sel)[0] || null;
  }
}

function buildDomFromHtml() {
  const byId = new Map();
  const langBtns = [];
  const tagRe = /<([a-zA-Z0-9-]+)([^>]*)>/g;
  let m;
  while ((m = tagRe.exec(INDEX_HTML)) !== null) {
    const [, tag, rawAttrs] = m;
    const attrs = {};
    const attrRe = /([a-zA-Z0-9_-]+)(?:="([^"]*)")?/g;
    let a;
    while ((a = attrRe.exec(rawAttrs)) !== null) {
      attrs[a[1]] = a[2] ?? "";
    }
    const el = new FakeElement(tag, {
      id: attrs.id || "",
      className: attrs.class || "",
      attrs,
    });
    if (attrs.id) byId.set(attrs.id, el);
    if (el.classList.contains("lang-btn")) langBtns.push(el);
  }
  const speedSel = byId.get("speedSel");
  if (speedSel) {
    for (const v of ["1", "2", "4"]) {
      const opt = new FakeElement("option");
      opt.value = v;
      opt.textContent = `${v}x`;
      speedSel.append(opt);
    }
    speedSel.value = "1";
  }
  const root = new FakeElement("body");
  for (const el of byId.values()) root.children.push(el);
  return { byId, langBtns, root };
}

let bootSeq = 0;
let activeSpoken = [];

async function bootApp({ search = "", config, routes = {}, initialStorage = {} }) {
  bootSeq += 1;
  const { byId, langBtns } = buildDomFromHtml();
  const requests = [];
  const eventSources = [];
  const spoken = [];
  activeSpoken = spoken;
  const storage = new Map(Object.entries(initialStorage));

  class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.readyState = 1;
      this.listeners = new Map();
      this.closed = false;
      eventSources.push(this);
    }
    addEventListener(type, fn) {
      if (!this.listeners.has(type)) this.listeners.set(type, []);
      this.listeners.get(type).push(fn);
    }
    emit(type, payload) {
      const data = typeof payload === "string" ? payload : JSON.stringify(payload);
      for (const fn of this.listeners.get(type) || []) fn({ data });
    }
    close() {
      this.closed = true;
      this.readyState = 2;
    }
  }
  FakeEventSource.CLOSED = 2;

  const doc = {
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: (sel) => (sel === ".lang-btn" ? langBtns : []),
    createElement: (tag) => new FakeElement(tag),
    createTextNode: (text) => String(text),
  };

  const loc = {
    origin: "http://127.0.0.1:8000",
    pathname: "/",
    search,
  };

  const win = {
    location: loc,
    matchMedia: () => ({ matches: true }),
    speechSynthesis: {
      speaking: false,
      pending: false,
      getVoices: () => [{ lang: "hi-IN", name: "Hindi" }, { lang: "en-IN", name: "English" }],
      addEventListener: () => {},
      cancel: () => {},
      speak: (u) => {
        activeSpoken.push(u.text);
        if (u.onend) u.onend();
      },
    },
    SpeechSynthesisUtterance: class {
      constructor(text) {
        this.text = text;
        this.lang = "";
        this.rate = 1;
      }
    },
    setTimeout,
    clearTimeout,
    setInterval: () => 1,
    clearInterval: () => {},
    scrollTo: () => {},
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
    },
    history: {
      replaceState: (_s, _t, url) => {
        loc.search = url.includes("?") ? `?${url.split("?")[1]}` : "";
      },
    },
    crypto: globalThis.crypto,
  };

  globalThis.window = win;
  globalThis.document = doc;
  globalThis.location = loc;
  globalThis.history = win.history;
  globalThis.localStorage = win.localStorage;
  globalThis.speechSynthesis = win.speechSynthesis;
  globalThis.SpeechSynthesisUtterance = win.SpeechSynthesisUtterance;
  globalThis.EventSource = FakeEventSource;
  globalThis.ResizeObserver = undefined;
  globalThis.fetch = async (url, opts = {}) => {
    const parsedBody = opts.body ? JSON.parse(opts.body) : null;
    requests.push({ url, method: opts.method || "GET", headers: opts.headers || {}, body: parsedBody });
    let data = null;
    let status = 200;
    if (url === "/api/config") {
      data = config;
    } else if (routes[url]) {
      const res = typeof routes[url] === "function" ? routes[url](parsedBody, opts.headers || {}) : routes[url];
      status = typeof res.status === "number" ? res.status : 200;
      data = typeof res.status === "number" && "body" in res ? res.body : res;
    } else {
      status = 404;
      data = { status: 404, title: "Not found", detail: url };
    }
    return {
      ok: status >= 200 && status < 300,
      status,
      text: async () => JSON.stringify(data),
    };
  };

  await import(`${APP_URL}?boot=${bootSeq}`);
  // Flush microtasks from async init()
  for (let i = 0; i < 8; i += 1) await new Promise((r) => setTimeout(r, 5));
  return { byId, requests, eventSources, storage, spoken };
}

const FOUND_SAMPLE = {
  id: "found",
  playbook: "medicine_hunt",
  title: "Cisplatin 50 mg",
  medicine_id: "cisplatin",
  sample_utterance: "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, Ameerpet ke paas, kal subah tak. Naam Ravi.",
  request: {
    medicine: { medicine_id: "cisplatin", display: "Cisplatin", strength: "50 mg", form: "injection" },
    quantity: 2,
    unit: "vial",
    area: "Ameerpet",
    requester_first_name: "Ravi",
  },
};

const PARSE_FOUND = {
  request: FOUND_SAMPLE.request,
  missing: [],
  clarify: null,
  readback: { text: "Cisplatin 50 mg, do vial, Ameerpet ke paas.", display: "Cisplatin 50 mg, do vial.", language: "hi-IN" },
  medicine_source: "catalogue",
};

test("P0-1: ?demo=found on a hybrid-configured host posts mode=demo and never dials or sends X-Live-Code", async () => {
  const { byId, requests } = await bootApp({
    search: "?demo=found&speed=4&code=stage-secret",
    config: {
      mode: "live",
      live_available: true,
      live_reasons: [],
      hybrid_live: true,
      nearby_live: false,
      allow_holds: true,
      live_mode: "hybrid",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-demo-1", view_token: "tok", share_id: "sh1", status: "dialing", stream_url: "/api/hunts/h-demo-1/events?token=tok" },
      },
    },
  });

  const huntPost = requests.find((r) => r.url === "/api/hunts" && r.method === "POST");
  assert.ok(huntPost, "expected POST /api/hunts");
  assert.equal(huntPost.body.mode, "demo", "demo shortcut must never create a live hunt");
  assert.equal(huntPost.body.scenario, "found");
  assert.equal(huntPost.body.include_simulated, undefined);
  assert.equal(huntPost.headers["X-Live-Code"], undefined);
  assert.equal(byId.get("modeBadge").textContent, "DEMO MODE");
  assert.match(byId.get("honesty").textContent, /^Demo mode\./);
  assert.equal(byId.get("honesty").classList.contains("honesty-live"), false);
});

test("P0-1: ?demo=found on a nearby-live host creates mode=demo and never calls /api/nearby/locate", async () => {
  const { byId, requests } = await bootApp({
    search: "?demo=found&speed=2&code=stage-secret",
    config: {
      mode: "live",
      live_available: true,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: true,
      allow_holds: false,
      live_mode: "nearby",
      call_backend: "sarvam",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-demo-2", view_token: "tok", share_id: "sh2", status: "dialing", stream_url: "/api/hunts/h-demo-2/events?token=tok" },
      },
    },
  });

  assert.equal(requests.some((r) => r.url === "/api/nearby/locate"), false, "demo fallback must never locate nearby shops");
  const huntPost = requests.find((r) => r.url === "/api/hunts");
  assert.ok(huntPost);
  assert.equal(huntPost.body.mode, "demo");
  assert.equal(byId.get("modeBadge").textContent, "DEMO MODE");
  assert.match(byId.get("honesty").textContent, /^Demo mode\./);
});

test("P0-1: ?replay=<id> shows Replay in #modeBadge and #honesty even on a live/nearby host", async () => {
  const { byId } = await bootApp({
    search: "?replay=abc123",
    config: {
      mode: "live",
      live_available: true,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: true,
      allow_holds: false,
      live_mode: "nearby",
      call_backend: "sarvam",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/share/abc123": {
        recorded_at: "2026-12-09T10:00:00Z",
        snapshot: {
          last_seq: 1,
          hunt: {
            id: "h-r1",
            status: "found",
            mode: "live",
            request: FOUND_SAMPLE.request,
            requested_quantity: 2,
            held_quantity: 2,
            winner_call_id: null,
          },
          calls: [],
        },
        events: [],
      },
    },
  });

  assert.equal(byId.get("modeBadge").textContent, "REPLAY");
  assert.match(byId.get("honesty").textContent, /^Replay\./);
  assert.equal(byId.get("honesty").classList.contains("honesty-live"), false);
});

test("P0-2: proof panel shows only server-verified read-back/reply and flags missing price basis", async () => {
  const { byId, eventSources } = await bootApp({
    search: "?demo=found&speed=4",
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: false,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-p2", view_token: "tok", share_id: "sh-p2", status: "dialing", stream_url: "/api/hunts/h-p2/events?token=tok" },
      },
    },
  });

  const es = eventSources[0];
  assert.ok(es, "expected EventSource");
  es.emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:00Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-p2",
        status: "found",
        mode: "demo",
        request: FOUND_SAMPLE.request,
        requested_quantity: 2,
        held_quantity: 0,
        winner_call_id: "c-sarvam",
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:00:30Z",
        summary: {
          best_call_id: "c-sarvam",
          holds: [],
          available: ["c-sarvam"],
          referrals: [],
          needs_check: ["c-city"],
          spoken: { text: "Available at Sai, 420 rupees, unit price not confirmed.", display: null, language: "en-IN" },
        },
      },
      calls: [
        {
          id: "c-city",
          seq: 1,
          worker: "demo",
          shop: { id: "s1", name: "City Chemist", area: "Ameerpet", address: "Corner", is_demo: true },
          status: "needs_check",
          end_reason: "hung_up",
          language: "hi-IN",
          line_wait: false,
          captions: [
            { caption_id: "k1", speaker: "agent", text: "Is it 420?", language: "en-IN", at: "2026-12-09T10:00:10Z" },
            { caption_id: "k2", speaker: "shop", text: "Haan hai shayad... kitne...", language: "hi-IN", at: "2026-12-09T10:00:12Z" },
          ],
          result: { in_stock: true, price_inr: 420, price_basis: null, quantity_available: 2, unit: "vial", hold_agreed: null },
          verification: {
            decision: "needs_check",
            reasons: ["readback_not_affirmed"],
            evidence: [{ field: "in_stock", speaker: "shop", quote: "Haan hai shayad... kitne..." }],
          },
        },
        {
          id: "c-sarvam",
          seq: 2,
          worker: "live",
          shop: { id: "s2", name: "Sai Medicals", area: "Ameerpet", address: "Bus stop", is_demo: false },
          status: "available",
          end_reason: "completed",
          language: "en-IN",
          line_wait: false,
          captions: [
            { caption_id: "k3", speaker: "agent", text: "So 2 vials, 420 rupees. Right?", language: "en-IN", at: "2026-12-09T10:00:20Z" },
            { caption_id: "k4", speaker: "shop", text: "Yes, correct.", language: "en-IN", at: "2026-12-09T10:00:22Z" },
          ],
          result: { in_stock: true, price_inr: 420, price_basis: null, quantity_available: 2, unit: "vial", hold_agreed: false },
          verification: {
            decision: "available",
            reasons: [],
            evidence: [
              { field: "in_stock", speaker: "shop", quote: "Yes, correct." },
              { field: "readback", speaker: "agent", quote: "So 2 vials, 420 rupees. Right?" },
              { field: "readback_reply", speaker: "shop", quote: "Yes, correct." },
            ],
          },
        },
      ],
    },
  });

  const tiles = byId.get("tiles").querySelectorAll(".tile");
  // P1-7: proof lives in #convoDialog (never inline on tiles) to keep tile heights stable.
  assert.equal(tiles[0].querySelector(".proof"), null);
  assert.equal(tiles[1].querySelector(".proof"), null);

  // Open City Chemist proof dialog via "View evidence".
  const cityBtn = tiles[0].querySelector(".convo-btn");
  assert.equal(cityBtn.textContent, "View evidence");
  cityBtn.click();
  const cityProof = byId.get("convoProof").querySelector(".proof");
  assert.ok(cityProof, "expected proof section in dialog for City Chemist");
  assert.match(cityProof.textContent, /No verified reply/);
  assert.doesNotMatch(cityProof.textContent, /Haan hai shayad/);
  assert.doesNotMatch(cityProof.textContent, /Is it 420/);

  // Open Sai Medicals proof dialog via "View evidence".
  const saiBtn = tiles[1].querySelector(".convo-btn");
  assert.equal(saiBtn.textContent, "View evidence");
  saiBtn.click();
  const saiProof = byId.get("convoProof").querySelector(".proof");
  assert.ok(saiProof);
  assert.match(saiProof.textContent, /So 2 vials, 420 rupees\. Right\?/);
  assert.match(saiProof.textContent, /Yes, correct\./);
  assert.match(saiProof.textContent, /unit price not confirmed/i);
  assert.doesNotMatch(saiProof.textContent, /each/);
  assert.doesNotMatch(byId.get("resultFacts").textContent, /each/);
  assert.match(byId.get("resultFacts").textContent, /unit price not confirmed/i);
});

test("P0-3: available win uses available class (not green check) and shows Found N / M with holds off", async () => {
  const { byId, eventSources } = await bootApp({
    search: "?demo=found&speed=4",
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: false,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-p3", view_token: "tok", share_id: "sh-p3", status: "dialing", stream_url: "/api/hunts/h-p3/events?token=tok" },
      },
    },
  });

  const es = eventSources[0];
  es.emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:00Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-p3",
        status: "found",
        mode: "live",
        request: FOUND_SAMPLE.request,
        requested_quantity: 2,
        held_quantity: 0,
        winner_call_id: "c-avail",
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:00:20Z",
        summary: {
          best_call_id: "c-avail",
          holds: [],
          available: ["c-avail"],
          referrals: [],
          needs_check: [],
          spoken: { text: "Available at Balaji, 420 rupees, unit price not confirmed.", display: null, language: "en-IN" },
        },
      },
      calls: [
        {
          id: "c-avail",
          seq: 1,
          worker: "live",
          shop: { id: "s1", name: "Balaji Chemist", area: "Tirupati", address: "Car Street", is_demo: false },
          status: "available",
          end_reason: "completed",
          language: "en-IN",
          line_wait: false,
          captions: [],
          result: { in_stock: true, price_inr: 420, price_basis: null, quantity_available: 2, unit: "vial", hold_agreed: false },
          verification: { decision: "available", reasons: [], evidence: [] },
        },
      ],
    },
  });

  assert.equal(byId.get("huntHeldLabel").textContent, "Found");
  assert.equal(byId.get("huntHeld").textContent, "2 / 2");
  assert.equal(byId.get("huntStatus").classList.contains("pill-available"), true);
  assert.equal(byId.get("result").classList.contains("available"), true);
  assert.equal(byId.get("resultEyebrow").textContent, "In stock");
});

test("P0-4: Wispr Flow dictation keeps Speak answers aloud on, autofocuses #utterance, and persists toggle", async () => {
  const hybridConfig = {
    mode: "live",
    live_available: true,
    live_reasons: [],
    hybrid_live: true,
    nearby_live: false,
    allow_holds: true,
    live_mode: "hybrid",
    call_backend: "vobiz",
    demo_scenarios: [FOUND_SAMPLE],
  };

  const { byId, storage, spoken } = await bootApp({
    search: "?code=stage-secret",
    config: hybridConfig,
    routes: { "/api/intake/parse": PARSE_FOUND },
  });

  // Autofocus on load + Speak answers aloud defaults on in stage mode.
  assert.equal(byId.get("utterance").focused, true);
  assert.equal(byId.get("speakAloud").checked, true);

  // Simulating Wispr Flow dictation via input event must NOT turn spoken answers off.
  byId.get("utterance").value = FOUND_SAMPLE.sample_utterance;
  byId.get("utterance").dispatchEvent({ type: "input", target: byId.get("utterance") });
  assert.equal(byId.get("speakAloud").checked, true);

  // Submit and verify read-back is spoken aloud.
  byId.get("understandBtn").click();
  for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 5));
  assert.ok(spoken.length >= 1, "expected read-back to be spoken aloud after Wispr Flow input");

  // User turns toggle off -> persisted to localStorage and honored on next load.
  byId.get("speakAloud").checked = false;
  byId.get("speakAloud").dispatchEvent({ type: "change", target: byId.get("speakAloud") });
  assert.equal(storage.get("sau_phone_speak_aloud"), "0");

  const second = await bootApp({
    search: "?code=stage-secret",
    config: hybridConfig,
    initialStorage: { sau_phone_speak_aloud: "0" },
  });
  assert.equal(second.byId.get("speakAloud").checked, false);
});

test("P1-5: zero shops never claims 8, GPS + missing name still asks a question, Playback hidden in live, Declined drops 'No answer:', Call <shop> primary", async () => {
  const nearbyConfig = {
    mode: "live",
    live_available: true,
    live_reasons: [],
    hybrid_live: false,
    nearby_live: true,
    allow_holds: false,
    live_mode: "nearby",
    call_backend: "vobiz",
    demo_scenarios: [FOUND_SAMPLE],
  };

  let geoCallback = null;
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      geolocation: {
        getCurrentPosition: (ok) => {
          geoCallback = ok;
        },
      },
    },
  });

  const { byId, requests, eventSources } = await bootApp({
    search: "?code=stage-secret",
    config: nearbyConfig,
    routes: {
      "/api/nearby/locate": {
        status: "ready",
        plan_id: null,
        label: "Near Tirupati",
        city: "Tirupati",
        callable: 0,
        language: "te-IN",
        shops: [],
      },
      "/api/intake/parse": (body) => {
        // Simulate server returning missing area + name if no previous.area, or missing name if area set
        const hasArea = Boolean(body && body.previous && body.previous.area);
        return {
          request: {
            medicine: { medicine_id: "cisplatin", display: "Cisplatin", strength: "50 mg", form: "injection" },
            quantity: 2,
            unit: "vial",
            area: hasArea ? body.previous.area : null,
            requester_first_name: null,
            language: "en-IN",
          },
          missing: hasArea ? ["requester_first_name"] : ["area", "requester_first_name"],
          clarify: hasArea
            ? { field: "requester_first_name", question: { text: "What first name should I give the shop?", display: null, language: "en-IN" }, options: null }
            : { field: "area", question: { text: "Near which area?", display: null, language: "en-IN" }, options: null },
          readback: null,
          medicine_source: "catalog",
        };
      },
    },
  });

  // Playback control is hidden in nearby-live mode.
  assert.equal(byId.get("speedWrap").hidden, true);
  assert.doesNotMatch(byId.get("utterance").placeholder, /<your area>/);

  // Trigger GPS location returning 0 callable shops -> banner must NOT say "8 real nearby".
  byId.get("locBtn").click();
  assert.ok(geoCallback, "expected geolocation callback");
  await geoCallback({ coords: { latitude: 13.6288, longitude: 79.4192 } });
  for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 5));
  assert.doesNotMatch(byId.get("honesty").textContent, /8 real nearby/);
  assert.match(byId.get("honesty").textContent, /No real nearby pharmacy/);

  // Submit request with GPS active and no name -> "One more thing" MUST show a question.
  byId.get("utterance").value = "Cisplatin 50 mg two vials";
  byId.get("understandBtn").click();
  for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 5));
  const parseReq = requests.find((r) => r.url === "/api/intake/parse");
  assert.equal(parseReq.body.previous.area, "Tirupati");
  assert.equal(byId.get("readbackTitle").textContent, "One more thing");
  assert.equal(byId.get("clarify").hidden, false);
  assert.match(byId.get("clarifyQuestion").textContent, /first name/i);

  // Verify Declined tile drops "No answer:" prefix and Call <shop> primary tel: button renders on needs_check.
  const second = await bootApp({
    search: "?demo=found&speed=4",
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: false,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-p5", view_token: "tok", share_id: "sh-p5", status: "dialing", stream_url: "/api/hunts/h-p5/events?token=tok" },
      },
    },
  });
  second.eventSources[0].emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:00Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-p5",
        status: "exhausted",
        mode: "live",
        request: FOUND_SAMPLE.request,
        requested_quantity: 2,
        held_quantity: 0,
        winner_call_id: null,
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:00:30Z",
        summary: { best_call_id: null, holds: [], available: [], referrals: [], needs_check: ["c-check"], spoken: null },
      },
      calls: [
        {
          id: "c-dec",
          seq: 1,
          worker: "live",
          shop: { id: "s1", name: "Sri Balaji", area: "Tirupati", address: "Main Rd", is_demo: false },
          status: "no_answer",
          end_reason: "declined",
          language: "te-IN",
          line_wait: false,
          captions: [],
          result: null,
          verification: null,
        },
        {
          id: "c-check",
          seq: 2,
          worker: "live",
          shop: { id: "s2", name: "Arogya Pharmacy", area: "Tirupati", address: "Tilak Rd", is_demo: false, contact_phone: "+910000000001" },
          status: "needs_check",
          end_reason: "completed",
          language: "te-IN",
          line_wait: false,
          captions: [],
          result: { in_stock: true, price_inr: null, price_basis: null },
          verification: { decision: "needs_check", reasons: ["price_missing"], evidence: [] },
        },
      ],
    },
  });

  const tiles = second.byId.get("tiles").querySelectorAll(".tile");
  assert.doesNotMatch(tiles[0].textContent, /No answer:/);
  assert.match(tiles[0].textContent, /the shop said no/);
  assert.equal(second.byId.get("resultCallBtn").hidden, false);
  assert.equal(second.byId.get("resultCallBtn").textContent, "Call Arogya Pharmacy");
  assert.equal(second.byId.get("resultCallBtn").getAttribute("href"), "tel:+910000000001");
});

test("P1-6: Sarvam wording, localized copy table (EN/HI/TE) and exhausted real counts", async () => {
  const sarvamConfig = {
    mode: "live",
    live_available: true,
    live_reasons: [],
    hybrid_live: true,
    nearby_live: false,
    allow_holds: true,
    live_mode: "hybrid",
    call_backend: "sarvam",
    demo_scenarios: [FOUND_SAMPLE],
  };

  const { byId, eventSources } = await bootApp({
    search: "?code=stage-secret",
    config: sarvamConfig,
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-p6", view_token: "tok", share_id: "sh-p6", status: "dialing", stream_url: "/api/hunts/h-p6/events?token=tok" },
      },
    },
  });

  // Language switcher updates #understandBtn across HI -> TE -> EN.
  assert.equal(byId.get("understandBtn").textContent, "विवरण जाँचें");
  const teBtn = globalThis.document.querySelectorAll(".lang-btn").find((b) => b.dataset.lang === "te-IN");
  const enBtn = globalThis.document.querySelectorAll(".lang-btn").find((b) => b.dataset.lang === "en-IN");
  teBtn.click();
  assert.equal(byId.get("understandBtn").textContent, "వివరాలు చూసుకోండి");
  enBtn.click();
  assert.equal(byId.get("understandBtn").textContent, "Review details");

  // Start a Sarvam live hunt and verify "Stop new calls" and "Call placed · mm:ss · notes appear when the call ends".
  byId.get("utterance").value = FOUND_SAMPLE.sample_utterance;
  byId.get("understandBtn").click();
  for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 5));
  byId.get("startBtn").click();
  for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 5));
  assert.equal(byId.get("cancelBtn").textContent, "Stop new calls");

  const es = eventSources[0];
  es.emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:10Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-p6",
        status: "dialing",
        mode: "live",
        request: { ...FOUND_SAMPLE.request, language: "en-IN" },
        requested_quantity: 2,
        held_quantity: 0,
        winner_call_id: null,
        started_at: "2026-12-09T10:00:00Z",
      },
      calls: [
        {
          id: "c-live",
          seq: 1,
          worker: "live",
          shop: { id: "s1", name: "Sai Medicals", area: "Ameerpet", address: "Bus stop", is_demo: false },
          status: "talking",
          end_reason: null,
          language: "en-IN",
          line_wait: false,
          dialed_at: new Date(Date.now() - 15000).toISOString(),
          captions: [],
          result: null,
          verification: null,
        },
      ],
    },
  });
  const liveTile = byId.get("tiles").querySelectorAll(".tile")[0];
  assert.match(liveTile.querySelector(".pill").textContent, /^Call placed · \d\d:\d\d · notes appear when the call ends$/);

  // Exhausted hunt: title is "No shop confirmed stock" + real counts (no stock / no answer / needs check / declined).
  es.emit("hunt.snapshot", {
    v: 1,
    seq: 2,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:40Z",
    data: {
      last_seq: 2,
      hunt: {
        id: "h-p6",
        status: "exhausted",
        mode: "live",
        request: { ...FOUND_SAMPLE.request, language: "en-IN" },
        requested_quantity: 2,
        held_quantity: 0,
        winner_call_id: null,
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:00:40Z",
        summary: { best_call_id: null, holds: [], available: [], referrals: [], needs_check: ["c3"], spoken: null },
      },
      calls: [
        { id: "c1", seq: 1, worker: "live", shop: { id: "s1", name: "S1", area: "A", address: "A", is_demo: false }, status: "no_stock", end_reason: "completed", language: "en-IN", line_wait: false, captions: [], result: { in_stock: false }, verification: null },
        { id: "c2", seq: 2, worker: "live", shop: { id: "s2", name: "S2", area: "A", address: "A", is_demo: false }, status: "no_answer", end_reason: "no_answer", language: "en-IN", line_wait: false, captions: [], result: null, verification: null },
        { id: "c3", seq: 3, worker: "live", shop: { id: "s3", name: "S3", area: "A", address: "A", is_demo: false }, status: "needs_check", end_reason: "hung_up", language: "en-IN", line_wait: false, captions: [], result: { in_stock: true }, verification: { decision: "needs_check", reasons: ["readback_not_affirmed"], evidence: [] } },
        { id: "c4", seq: 4, worker: "live", shop: { id: "s4", name: "S4", area: "A", address: "A", is_demo: false }, status: "no_answer", end_reason: "declined", language: "en-IN", line_wait: false, captions: [], result: null, verification: null },
      ],
    },
  });

  assert.equal(byId.get("resultTitle").textContent, "No shop confirmed stock");
  assert.equal(byId.get("resultCounts").textContent, "1 no stock · 1 no answer · 1 needs check · 1 declined");
});

test("P1-7: sample chips omit winner name, result facts lead with medicine/qty/price, and View evidence opens dialog", async () => {
  const { byId, eventSources } = await bootApp({
    search: "?demo=found&speed=4",
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: true,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [{ ...FOUND_SAMPLE, title: "Cisplatin 50 mg, found at Sai Medicals" }],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-p7", view_token: "tok", share_id: "sh-p7", status: "dialing", stream_url: "/api/hunts/h-p7/events?token=tok" },
      },
    },
  });

  // Sample chip labels save Sai's name for the result.
  const firstChip = byId.get("sampleChips").querySelector(".chip");
  assert.match(firstChip.textContent, /Cisplatin 50 mg · 2 vials/);
  assert.doesNotMatch(firstChip.textContent, /Sai Medicals/);

  eventSources[0].emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:25Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-p7",
        status: "found",
        mode: "demo",
        request: FOUND_SAMPLE.request,
        requested_quantity: 2,
        held_quantity: 2,
        winner_call_id: "c-sai",
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:00:25Z",
        summary: {
          best_call_id: "c-sai",
          holds: ["c-sai"],
          available: [],
          referrals: [],
          needs_check: [],
          spoken: { text: "Mil gaya.", display: "Mil gaya.", language: "hi-IN" },
        },
      },
      calls: [
        {
          id: "c-sai",
          seq: 1,
          worker: "demo",
          shop: { id: "s1", name: "Sai Medicals", area: "Ameerpet", address: "Shop 4", is_demo: true },
          status: "confirmed",
          end_reason: "completed",
          language: "hi-IN",
          line_wait: false,
          captions: [
            { caption_id: "k1", speaker: "agent", text: "Cisplatin 50 mg, 2 vials, 420 each?", language: "hi-IN", at: "2026-12-09T10:00:20Z" },
            { caption_id: "k2", speaker: "shop", text: "Haan ji, bilkul sahi.", language: "hi-IN", at: "2026-12-09T10:00:23Z" },
          ],
          result: { in_stock: true, quantity_available: 2, unit: "vial", price_inr: 420, price_basis: "per_unit", hold_agreed: true, hold_quantity: 2, hold_until_text: "kal subah 9 baje tak" },
          verification: { decision: "confirmed", reasons: [], deterministic: { readback_affirmed: true, numbers_match: true, evidence_found: true }, evidence: [] },
        },
      ],
    },
  });

  // First fact leads with "Cisplatin 50 mg · 2 vials · ₹420 each".
  const firstFactDd = byId.get("resultFacts").querySelector("dd");
  assert.equal(firstFactDd.textContent, "Cisplatin 50 mg · 2 vials · ₹420 each");

  // Receipt "View evidence" opens the dialog with verified proof.
  assert.equal(byId.get("resultEvidenceBtn").hidden, false);
  byId.get("resultEvidenceBtn").click();
  assert.equal(byId.get("convoDialog").open, true);
  assert.equal(byId.get("convoProof").hidden, false);
  assert.match(byId.get("convoProof").textContent, /Haan ji, bilkul sahi\./);
});

test("Requested vs heard distinguishes confirmed stock from a promised hold", async () => {
  const { byId, eventSources } = await bootApp({
    search: "?demo=found&speed=4",
    config: { mode: "demo", live_mode: "demo", allow_holds: true, demo_scenarios: [FOUND_SAMPLE] },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": { status: 201, body: { hunt_id: "binding", stream_url: "/api/hunts/binding/events" } },
    },
  });
  const checks = { Medicine: "not said", Strength: "not said", Quantity: "matched", Price: "matched", Hold: "not said" };
  const at = "2026-12-09T10:00:25Z";
  const call = {
    id: "stock", seq: 1, worker: "demo", status: "confirmed", language: "hi-IN",
    shop: { id: "s", name: "Sample", area: "Ameerpet", is_demo: true }, captions: [],
    result: { in_stock: true, quantity_available: 2, unit: "vial", price_inr: 420, hold_agreed: null, binding: { checks, reasons: [] } },
    verification: { decision: "confirmed", reasons: [], evidence: [] },
  };
  const hunt = {
    id: "binding", status: "found", mode: "demo", request: FOUND_SAMPLE.request,
    requested_quantity: 2, held_quantity: 0, winner_call_id: call.id, started_at: at, ended_at: at,
    summary: { best_call_id: call.id, holds: [], available: [], referrals: [], needs_check: [], spoken: null },
  };
  eventSources[0].emit("hunt.snapshot", {
    v: 1, seq: 1, type: "hunt.snapshot", at, data: { last_seq: 1, hunt, calls: [call] },
  });
  assert.equal(byId.get("resultEyebrow").textContent, "In stock, hold not confirmed");
  assert.doesNotMatch(byId.get("resultTitle").textContent, /Held/);
  assert.equal(byId.get("huntHeldLabel").textContent, "Found");
  byId.get("resultEvidenceBtn").click();
  const proof = byId.get("convoProof").textContent;
  assert.match(proof, /Requested vs heard/);
  assert.match(proof, /Medicine Not said.*Strength Not said.*Quantity Matched.*Price Matched.*Hold Not said/);
  assert.deepEqual(
    byId.get("convoProof").querySelectorAll(".matched").map((row) => row.textContent),
    ["Quantity Matched", "Price Matched"],
  );
  assert.doesNotMatch(proof, /each|in total|Held until/);
});

test("P1-8: stopped tiles show 'Stopped: <shop> already has it' with elapsed time after confirmed or available win", async () => {
  const { byId, eventSources } = await bootApp({
    search: "?demo=found&speed=4",
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: false,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-p8", view_token: "tok", share_id: "sh-p8", status: "dialing", stream_url: "/api/hunts/h-p8/events?token=tok" },
      },
    },
  });

  eventSources[0].emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:26.500Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-p8",
        status: "found",
        mode: "demo",
        request: FOUND_SAMPLE.request,
        requested_quantity: 2,
        held_quantity: 0,
        winner_call_id: "c-win",
        started_at: "2026-12-09T10:00:00.000Z",
        ended_at: "2026-12-09T10:00:26.500Z",
        summary: { best_call_id: "c-win", holds: [], available: ["c-win"], referrals: [], needs_check: [], spoken: null },
      },
      calls: [
        {
          id: "c-win",
          seq: 1,
          worker: "demo",
          shop: { id: "s1", name: "Sai Medicals", area: "Ameerpet", address: "Shop 4", is_demo: true },
          status: "available",
          end_reason: "completed",
          language: "hi-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:25.000Z",
          captions: [],
          result: { in_stock: true, quantity_available: 2, unit: "vial", price_inr: 420, price_basis: "per_unit", hold_agreed: false },
          verification: { decision: "available", reasons: [], evidence: [] },
        },
        {
          id: "c-stop",
          seq: 2,
          worker: "demo",
          shop: { id: "s2", name: "Gupta Medical Store", area: "Ameerpet", address: "ATM", is_demo: true },
          status: "stopped",
          end_reason: "early_stop",
          language: "en-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:26.500Z",
          captions: [],
          result: null,
          verification: null,
        },
      ],
    },
  });

  const tiles = byId.get("tiles").querySelectorAll(".tile");
  assert.match(tiles[0].textContent, /25\.0 s/);
  assert.equal(tiles[1].querySelector(".stop-note").textContent, "Stopped: Sai Medicals already has it · 26.5 s");
});

test("A6: home subtitle omits 'who will hold it for you' when holds are off", async () => {
  assert.doesNotMatch(INDEX_HTML, /who will hold it for you/);
  const off = await bootApp({
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: false,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
  });
  assert.doesNotMatch(off.byId.get("lead").textContent, /hold it for you/);
  assert.match(off.byId.get("lead").textContent, /who has it and the price\./);

  const on = await bootApp({
    config: {
      mode: "live",
      live_available: true,
      live_reasons: [],
      hybrid_live: true,
      nearby_live: false,
      allow_holds: true,
      live_mode: "hybrid",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
  });
  assert.match(on.byId.get("lead").textContent, /who will hold it for you\./);
});

test("A4: evidence panel shows English gloss under Hindi and Telugu read-back and reply quotes", async () => {
  const { byId, eventSources } = await bootApp({
    search: "?demo=found&speed=4",
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: true,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-a4", view_token: "tok", share_id: "sh-a4", status: "dialing", stream_url: "/api/hunts/h-a4/events?token=tok" },
      },
    },
  });

  eventSources[0].emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:25.000Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-a4",
        status: "found",
        mode: "demo",
        request: FOUND_SAMPLE.request,
        requested_quantity: 2,
        held_quantity: 2,
        winner_call_id: "c-hi",
        started_at: "2026-12-09T10:00:00.000Z",
        ended_at: "2026-12-09T10:00:25.000Z",
        summary: { best_call_id: "c-hi", holds: ["c-hi"], available: [], referrals: [], needs_check: [], spoken: null },
      },
      calls: [
        {
          id: "c-hi",
          seq: 1,
          worker: "demo",
          shop: { id: "s1", name: "Sai Medicals", area: "Ameerpet", address: "Shop 4", is_demo: true },
          status: "confirmed",
          end_reason: "completed",
          language: "hi-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:25.000Z",
          captions: [
            {
              caption_id: "cap1",
              speaker: "agent",
              language: "hi-IN",
              text: "Cisplatin 50 mg, दो वायल, 420 रुपये एक। सही है?",
              text_en: "Cisplatin 50 mg, two vials, 420 rupees each. Is that right?",
              at: "2026-12-09T10:00:20.000Z",
            },
            {
              caption_id: "cap2",
              speaker: "shop",
              language: "hi-IN",
              text: "हाँ जी, बिल्कुल सही।",
              text_en: "Yes, exactly right.",
              at: "2026-12-09T10:00:23.000Z",
            },
          ],
          result: { in_stock: true, quantity_available: 2, unit: "vial", price_inr: 420, price_basis: "per_unit", hold_agreed: true, hold_quantity: 2 },
          verification: {
            decision: "confirmed",
            reasons: [],
            deterministic: { readback_affirmed: true },
            evidence: [
              { field: "readback", speaker: "agent", quote: "Cisplatin 50 mg, दो वायल, 420 रुपये एक। सही है?" },
              { field: "readback_reply", speaker: "shop", quote: "हाँ जी, बिल्कुल सही।" },
            ],
          },
        },
        {
          id: "c-te",
          seq: 2,
          worker: "demo",
          shop: { id: "s2", name: "Sri Balaji Pharmacy", area: "Ameerpet", address: "Main Rd", is_demo: true },
          status: "available",
          end_reason: "completed",
          language: "te-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:24.000Z",
          captions: [
            {
              caption_id: "t1",
              speaker: "agent",
              language: "te-IN",
              text: "రెండు వయల్స్, 420 రూపాయలు. సరైనదేనా?",
              text_en: "Two vials, 420 rupees. Is that right?",
              at: "2026-12-09T10:00:21.000Z",
            },
            {
              caption_id: "t2",
              speaker: "shop",
              language: "te-IN",
              text: "అవునండి, సరే.",
              text_en: "Yes, correct.",
              at: "2026-12-09T10:00:23.000Z",
            },
          ],
          result: { in_stock: true, quantity_available: 2, unit: "vial", price_inr: 420, price_basis: "per_unit", hold_agreed: false },
          verification: { decision: "available", reasons: [], deterministic: { readback_affirmed: true }, evidence: [] },
        },
        {
          id: "c-en",
          seq: 3,
          worker: "demo",
          shop: { id: "s3", name: "Gupta Medical Store", area: "Ameerpet", address: "Near ATM", is_demo: true },
          status: "available",
          end_reason: "completed",
          language: "en-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:24.000Z",
          captions: [
            { caption_id: "e1", speaker: "agent", language: "en-IN", text: "Two vials at 430 each. Correct?", text_en: "Two vials at 430 each. Correct?", at: "2026-12-09T10:00:21.000Z" },
            { caption_id: "e2", speaker: "shop", language: "en-IN", text: "Yes, correct.", text_en: "Yes, correct.", at: "2026-12-09T10:00:23.000Z" },
          ],
          result: { in_stock: true, quantity_available: 2, unit: "vial", price_inr: 430, price_basis: "per_unit", hold_agreed: false },
          verification: {
            decision: "available",
            reasons: [],
            deterministic: { readback_affirmed: true },
            evidence: [
              { field: "readback", speaker: "agent", quote: "Two vials at 430 each. Correct?" },
              { field: "readback_reply", speaker: "shop", quote: "Yes, correct." },
            ],
          },
        },
      ],
    },
  });

  const tiles = byId.get("tiles").querySelectorAll(".tile");

  // Hindi evidence shows both English glosses
  tiles[0].querySelector(".convo-btn").click();
  const hiGlosses = byId.get("convoProof").querySelectorAll(".gloss").map((el) => el.textContent);
  assert.deepEqual(hiGlosses, [
    "Cisplatin 50 mg, two vials, 420 rupees each. Is that right?",
    "Yes, exactly right.",
  ]);

  // Telugu evidence (pinned fallback path) shows both English glosses
  tiles[1].querySelector(".convo-btn").click();
  const teGlosses = byId.get("convoProof").querySelectorAll(".gloss").map((el) => el.textContent);
  assert.deepEqual(teGlosses, [
    "Two vials, 420 rupees. Is that right?",
    "Yes, correct.",
  ]);

  // English-only call does not duplicate gloss
  tiles[2].querySelector(".convo-btn").click();
  const enGlosses = byId.get("convoProof").querySelectorAll(".gloss");
  assert.equal(enGlosses.length, 0);
});

test("A5: no-answer tiles show 'No conversation: <reason>' in the empty transcript area and wrap shop name cleanly", async () => {
  const { byId, eventSources } = await bootApp({
    search: "?demo=found&speed=4",
    config: {
      mode: "demo",
      live_available: false,
      live_reasons: [],
      hybrid_live: false,
      nearby_live: false,
      allow_holds: false,
      live_mode: "demo",
      call_backend: "vobiz",
      demo_scenarios: [FOUND_SAMPLE],
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": {
        status: 201,
        body: { hunt_id: "h-a5", view_token: "tok", share_id: "sh-a5", status: "dialing", stream_url: "/api/hunts/h-a5/events?token=tok" },
      },
    },
  });

  eventSources[0].emit("hunt.snapshot", {
    v: 1,
    seq: 1,
    type: "hunt.snapshot",
    at: "2026-12-09T10:00:22.000Z",
    data: {
      last_seq: 1,
      hunt: {
        id: "h-a5",
        status: "exhausted",
        mode: "demo",
        request: FOUND_SAMPLE.request,
        requested_quantity: 2,
        held_quantity: 0,
        winner_call_id: null,
        started_at: "2026-12-09T10:00:00.000Z",
        ended_at: "2026-12-09T10:00:22.000Z",
        summary: { best_call_id: null, holds: [], available: [], referrals: [], needs_check: [], spoken: null },
      },
      calls: [
        {
          id: "c-busy",
          seq: 1,
          worker: "demo",
          shop: { id: "s1", name: "Gupta Medical Store", area: "Ameerpet", address: "Near ATM", is_demo: true },
          status: "no_answer",
          end_reason: "busy",
          language: "en-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:10.000Z",
          captions: [],
          result: null,
          verification: null,
        },
        {
          id: "c-noans",
          seq: 2,
          worker: "demo",
          shop: { id: "s2", name: "Sri Balaji Pharmacy", area: "Ameerpet", address: "Main Rd", is_demo: true },
          status: "no_answer",
          end_reason: "no_answer",
          language: "te-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:22.000Z",
          captions: [],
          result: null,
          verification: null,
        },
        {
          id: "c-spoke",
          seq: 3,
          worker: "demo",
          shop: { id: "s3", name: "Sai Medicals", area: "Ameerpet", address: "Shop 4", is_demo: true },
          status: "no_stock",
          end_reason: "completed",
          language: "hi-IN",
          line_wait: false,
          ended_at: "2026-12-09T10:00:15.000Z",
          captions: [{ caption_id: "k1", speaker: "shop", language: "hi-IN", text: "नहीं है जी।", text_en: "Don't have it." }],
          result: { in_stock: false },
          verification: null,
        },
      ],
    },
  });

  const tiles = byId.get("tiles").querySelectorAll(".tile");
  const busyEmpty = tiles[0].querySelector(".cap-empty");
  assert.equal(busyEmpty.hidden, false);
  assert.equal(busyEmpty.textContent, "No conversation: line busy");
  assert.equal(tiles[0].querySelector(".shop-name").textContent, "Gupta Medical Store");
  assert.equal(tiles[0].querySelector(".langchip").textContent, "EN");

  const noAnsEmpty = tiles[1].querySelector(".cap-empty");
  assert.equal(noAnsEmpty.hidden, false);
  assert.equal(noAnsEmpty.textContent, "No conversation: nobody picked up");

  // Tile with captions hides the empty placeholder
  const spokeEmpty = tiles[2].querySelector(".cap-empty");
  assert.equal(spokeEmpty.hidden, true);
});

// Exercise the actual page renderer against synthetic SSE. No external connections.
async function demoStream({ scenario = "found", config = {}, voice = false } = {}) {
  const page = await bootApp({
    search: `?demo=${scenario}&voice=${voice ? 1 : 0}`,
    config: {
      mode: "demo", live_mode: "demo", demo_scenarios: [FOUND_SAMPLE], ...config,
    },
    routes: {
      "/api/intake/parse": PARSE_FOUND,
      "/api/hunts": { status: 201, body: { hunt_id: "test", stream_url: "/events" } },
    },
  });
  const source = page.eventSources[0];
  assert.ok(source);
  const send = (type, seq, data) => source.emit(type, { type, seq, data, at: new Date().toISOString() });
  function snapshot(calls, { seq = 1, status = "exhausted", language = "en-IN", summary = {} } = {}) {
    const hunt = {
      id: "test", mode: config.mode || "demo", status,
      request: { ...FOUND_SAMPLE.request, language }, requested_quantity: 2, held_quantity: 0,
      started_at: new Date().toISOString(), winner_call_id: summary.best_call_id ?? null,
      summary: status === "dialing" ? null : { best_call_id: null, ...summary },
    };
    send("hunt.snapshot", seq, {
      hunt, last_seq: seq,
      calls: calls.map((call, i) => ({
        id: "c" + i, worker: "live", language, captions: [], result: null,
        shop: { name: "City Medicals", area: "Ameerpet", is_demo: false }, ...call,
      })),
    });
  }
  return { ...page, source, snapshot, send };
}

test("missing Sarvam notes are terminal, counted once and never labelled received", async () => {
  const { byId, snapshot } = await demoStream({ config: { call_backend: "sarvam" } });
  snapshot([{ status: "no_result", end_reason: "timeout" }]);
  const tile = byId.get("tiles").querySelector(".tile");
  assert.equal(tile.querySelector(".pill").textContent, "No result");
  assert.equal(tile.querySelector(".received").hidden, true);
  assert.equal(tile.querySelector(".cap-empty").textContent, "No result received. The call notes did not arrive.");
  assert.equal(byId.get("resultCounts").textContent, "1 no answer");
  assert.equal(byId.get("result").hidden, false);
  assert.equal(byId.get("resultEvidenceBtn").hidden, true);
});

const fakeListing = { name: "City Medicals", area: "Ameerpet", is_demo: false, contact_phone: "+91" + "8".repeat(10) };

test("a placement failure offers only public listings for manual calls", async () => {
  const { byId, snapshot } = await demoStream();
  snapshot([
    { shop: fakeListing, status: "failed" },
    { worker: "demo", shop: { ...fakeListing, name: "Demo", is_demo: true }, status: "failed" },
    { shop: { name: "Volunteer", area: "Test" }, status: "failed" },
  ], { status: "failed" });
  assert.equal(byId.get("resultTitle").textContent, "We couldn't place the calls right now.");
  assert.equal(byId.get("manualTitle").textContent, "Call these shops yourself");
  const list = byId.get("manualList");
  assert.equal(list.querySelectorAll("li").length, 3);
  assert.equal(list.querySelectorAll("a").length, 1);
  assert.equal(list.querySelector("a").getAttribute("href"), "tel:" + fakeListing.contact_phone);
  assert.equal(list.querySelector("a").textContent, "Call");
  assert.equal(list.querySelector("a").getAttribute("aria-label"), "Call City Medicals");
  assert.match(list.textContent, /City MedicalsAmeerpet/);
  assert.doesNotMatch(list.textContent, /\d/);
  assert.equal(byId.get("resultFacts").hidden, true);
  assert.equal(byId.get("resultCallBtn").hidden, true);
  byId.get("againBtn").click();
  assert.equal(list.children.length, 0);
  assert.equal(byId.get("manualShops").hidden, true);
});

test("only unanswered or busy shops get the 30-minute suggestion", async () => {
  const { byId, snapshot } = await demoStream();
  const missed = { shop: fakeListing, status: "no_answer", end_reason: "busy" };
  snapshot([missed]);
  assert.match(byId.get("resultTitle").textContent, /Nobody picked up. Try again in 30 minutes/);
  assert.equal(byId.get("manualList").querySelectorAll("a").length, 1);
  snapshot([missed, { ...missed, end_reason: "declined" }], { seq: 2 });
  assert.equal(byId.get("manualShops").hidden, true);
  assert.equal(byId.get("manualList").querySelectorAll("a").length, 0);
  assert.doesNotMatch(byId.get("resultTitle").textContent, /Nobody picked up/);
});

test("provider_down on a nearby host never asks for live calls, intake or location", async () => {
  const scenario = { ...FOUND_SAMPLE, id: "provider_down", sample_utterance: null };
  const { requests, byId, snapshot } = await demoStream({
    scenario: scenario.id,
    config: {
      mode: "live", live_mode: "nearby", nearby_live: true, live_available: true,
      demo_scenarios: [FOUND_SAMPLE, scenario],
    },
  });
  assert.deepEqual(requests.map((r) => r.url), ["/api/config", "/api/hunts"]);
  assert.equal(requests[1].body.mode, "demo");
  assert.equal(requests[1].body.scenario, "provider_down");
  assert.ok(!requests[1].headers["X-Live-Code"]);
  assert.equal(byId.get("modeBadge").textContent, "DEMO MODE");
  snapshot([{ status: "failed", worker: "demo", shop: { ...fakeListing, is_demo: true } }], { status: "failed" });
  assert.equal(byId.get("manualList").querySelectorAll("a").length, 0);
  assert.match(byId.get("manualList").textContent, /Simulated/);
});

test("temporary disconnect uses native resume, hides the banner and ignores duplicate events", async () => {
  const { byId, source, snapshot, send, eventSources } = await demoStream();
  snapshot([{ status: "talking" }], { status: "dialing" });
  const caption = { call_id: "c0", caption_id: "cap-1", speaker: "shop", text: "One moment" };
  send("call.caption", 2, caption);
  source.readyState = 0;
  source.emit("error");
  assert.equal(byId.get("reconnecting").hidden, false);
  assert.equal(eventSources.length, 1);
  source.readyState = 1;
  source.emit("open");
  assert.equal(byId.get("reconnecting").hidden, true);
  send("call.caption", 2, caption);
  send("call.caption", 3, { ...caption, caption_id: "cap-2", text: "Checking" });
  assert.equal(byId.get("tiles").querySelectorAll(".cap").length, 2);
});

test("a closed stream retries from the last applied id without creating another hunt", async () => {
  const { byId, source, snapshot, send, eventSources, requests } = await demoStream();
  snapshot([{ status: "talking" }], { seq: 10, status: "dialing" });
  send("call.updated", 11, { call_id: "c0", status: "no_answer", end_reason: "busy" });
  let reconnect;
  window.setTimeout = (fn) => { reconnect = fn; return 1; };
  source.readyState = 2;
  source.emit("error");
  assert.equal(byId.get("reconnecting").hidden, false);
  reconnect();
  const resumed = eventSources[1];
  assert.equal(resumed.url, "/events?after=11");
  assert.equal(requests.filter((r) => r.url === "/api/hunts").length, 1);
  resumed.emit("open");
  send("call.updated", 12, { call_id: "c0", status: "talking" }); // abandoned stream
  resumed.emit("hunt.updated", { type: "hunt.updated", seq: 12, data: {
    status: "exhausted", held_quantity: 0, winner_call_id: null, summary: {},
  } });
  assert.equal(byId.get("result").hidden, false);
  resumed.emit("error");
  assert.equal(byId.get("reconnecting").hidden, true);
  assert.equal(resumed.closed, true);
});

const confirmedCall = {
  shop: fakeListing, status: "confirmed",
  result: {
    in_stock: true, quantity_available: 2, unit: "vial", price_inr: 420, price_basis: "per_unit",
    hold_agreed: true, hold_quantity: 2, hold_until_text: "9 am",
  },
};

test("confirmed real stock keeps Call first, with private directions and sharing links", async () => {
  const { byId, snapshot, spoken } = await demoStream({ config: { mode: "live" }, voice: true });
  spoken.length = 0;
  snapshot([confirmedCall], { status: "found", summary: { best_call_id: "c0" } });
  const primary = byId.get("resultCallBtn");
  assert.equal(primary.hidden, false);
  assert.equal(primary.textContent, "Call City Medicals");
  assert.equal(primary.getAttribute("href"), "tel:" + fakeListing.contact_phone);
  for (const id of ["directionsBtn", "whatsappBtn"]) {
    const button = byId.get(id);
    assert.equal(button.hidden, false);
    assert.equal(button.getAttribute("rel"), "noopener noreferrer");
    assert.equal(button.getAttribute("target"), "_blank");
    assert.ok(!decodeURIComponent(button.getAttribute("href")).includes(fakeListing.contact_phone));
  }
  assert.equal(spoken.length, 1);
  assert.match(spoken[0], /City Medicals.*2 vials.*420 rupees each.*Call them before you go/);
  byId.get("speakBtn").click();
  assert.deepEqual(spoken, [spoken[0], spoken[0]]);
  byId.get("againBtn").click();
  assert.equal(byId.get("whatsappBtn").getAttribute("href"), null);
  assert.equal(primary.getAttribute("href"), null);
});

test("simulated result offers a labelled share, no directions, callback or unsolicited speech", async () => {
  const { byId, snapshot, spoken } = await demoStream();
  snapshot([{ ...confirmedCall, worker: "demo", shop: { ...fakeListing, is_demo: true } }], {
    status: "found", summary: { best_call_id: "c0" },
  });
  assert.equal(byId.get("directionsBtn").hidden, true);
  assert.equal(byId.get("resultCallBtn").hidden, true);
  const share = new URL(byId.get("whatsappBtn").getAttribute("href"));
  assert.match(share.searchParams.get("text"), /^Demo only/);
  assert.equal(spoken.length, 0);
});

// Mock only the browser responses. A plan must always be confirmed separately.
async function nearbyIntake({ parse, locate } = {}) {
  const page = await bootApp({
    config: { mode: "live", live_mode: "nearby", nearby_live: true, demo_scenarios: [FOUND_SAMPLE] },
    routes: {
      "/api/intake/parse": parse || { ...PARSE_FOUND, request: { ...FOUND_SAMPLE.request, language: "en-IN" } },
      "/api/nearby/locate": locate || { status: "ready", label: "Ameerpet", callable: 0, shops: [] },
    },
  });
  const click = async (id) => {
    page.byId.get(id).click();
    await new Promise((resolve) => setImmediate(resolve));
  };
  page.byId.get("utterance").value = FOUND_SAMPLE.sample_utterance;
  await click("understandBtn");
  return { ...page, click };
}

test("an unfamiliar name still needs the spelling checkbox before a shop lookup", async () => {
  const { byId, requests } = await nearbyIntake({
    parse: {
      ...PARSE_FOUND, medicine_source: "as_said",
      request: { ...FOUND_SAMPLE.request, medicine: { display: "Example medicine" } },
    },
  });
  assert.match(byId.get("fields").querySelector(".spell-chip").textContent, /check spelling/);
  const check = byId.get("fields").querySelector(".spell-ok").querySelector("input");
  assert.equal(byId.get("startBtn").disabled, true);
  for (const checked of [true, false]) {
    check.checked = checked;
    check.dispatchEvent({ type: "change", target: check });
    assert.equal(byId.get("startBtn").disabled, !checked);
  }
  assert.equal(requests.some((r) => r.url === "/api/nearby/locate"), false);
});

test("a restricted correction clears the previous approval and reads one clear next step", async () => {
  const text = "We can't search for this one. Please ask your doctor or the hospital pharmacy.";
  const { byId, requests, spoken, click } = await nearbyIntake({
    parse: (body) => body.text !== "restricted" ? PARSE_FOUND : {
      status: 422, body: {
        title: "Restricted", code: "restricted_medicine", detail: text, spoken: { text, language: "en-IN" },
      },
    },
    locate: { status: "ready", label: "Ameerpet", callable: 1, plan_id: "test", shops: [{ name: "Shop" }] },
  });
  await click("startBtn");
  assert.ok(byId.get("nearbyPlan").querySelector("button"));
  byId.get("speakAloud").checked = true;
  byId.get("speakAloud").dispatchEvent({ type: "change" });
  byId.get("utterance").value = "restricted";
  await click("understandBtn");
  assert.equal(byId.get("notice").textContent, text);
  assert.equal(byId.get("readback").hidden, true);
  assert.equal(byId.get("startBtn").disabled, true);
  assert.equal(byId.get("nearbyPlan").querySelector("button"), null);
  assert.equal(spoken.at(-1), text);
  assert.equal(requests.some((r) => r.url === "/api/hunts"), false);
});

test("an empty area can be changed without re-entering the request or placing calls", async () => {
  const { byId, requests, click } = await nearbyIntake();
  await click("startBtn");
  const plan = byId.get("nearbyPlan");
  assert.match(plan.textContent, /wider area/);
  const retry = plan.querySelector("button");
  assert.equal(retry.textContent, "Try another area");
  retry.click();
  assert.equal(byId.get("readback").hidden, true);
  assert.equal(byId.get("utterance").focused, true);
  assert.match(byId.get("utterance").placeholder, /new area/);
  byId.get("utterance").value = "Kukatpally";
  await click("understandBtn");
  const { previous } = requests.at(-1).body;
  assert.equal(previous.area, null);
  assert.equal(previous.medicine.medicine_id, "cisplatin");
  assert.equal(previous.quantity, 2);
  assert.equal(requests.some((r) => r.url === "/api/hunts"), false);
});

test("a daily or time limit is never misreported as an empty area", async () => {
  for (const code of ["daily_hunt_cap_reached", "outside_call_window"]) {
    const { byId, click } = await nearbyIntake({
      locate: { status: "ready", callable: 0, shops: [], unavailable: { code, message: "Try again tomorrow." } },
    });
    await click("startBtn");
    assert.equal(byId.get("nearbyPlan").textContent, "Try again tomorrow.");
    assert.equal(byId.get("nearbyPlan").querySelector("button"), null);
  }
});

test("a broken browser voice keeps the verified result and actions available for a retry", async () => {
  const { byId, snapshot, spoken } = await demoStream({ config: { mode: "live" }, voice: true });
  const native = globalThis.SpeechSynthesisUtterance;
  try {
    globalThis.SpeechSynthesisUtterance = class {
      constructor() { throw new Error("No audio engine"); }
    };
    snapshot([confirmedCall], { status: "found", summary: { best_call_id: "c0" } });
    assert.equal(byId.get("resultAudioHint").hidden, false);
    assert.match(byId.get("resultAudioHint").textContent, /Audio unavailable/);
    assert.equal(byId.get("resultCallBtn").hidden, false);
    assert.match(byId.get("resultFacts").textContent, /City Medicals/);
    assert.equal(byId.get("result").hidden, false);
  } finally {
    globalThis.SpeechSynthesisUtterance = native;
  }
  byId.get("speakBtn").click();
  assert.equal(byId.get("resultAudioHint").hidden, true);
  assert.match(spoken.at(-1), /Call them before you go/);
});
