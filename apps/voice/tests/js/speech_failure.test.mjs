import assert from "node:assert/strict";
import test from "node:test";

const line = { language: "en-IN", text: "Call the shop before you go." };

async function browser(id, overrides = {}) {
  globalThis.SpeechSynthesisUtterance = class {
    constructor(text) { this.text = text; }
  };
  globalThis.window = {
    speechSynthesis: { getVoices: () => [], cancel() {}, ...overrides },
    SpeechRecognition: class {
      constructor() { throw new Error("Mic unavailable"); }
    },
  };
  return import("../../app/static/speech.js?case=" + id);
}

test("a browser that advertises speech but cannot play audio reports failure once", async () => {
  const speech = await browser("throws", {
    getVoices() { throw new Error("Voices unavailable"); },
    speak() { throw new Error("Offline"); },
    cancel() { throw new Error("No audio device"); },
  });
  const results = [];
  assert.equal(speech.speak(line, (ok) => results.push(ok)), "none");
  assert.deepEqual(results, [false]);
  assert.doesNotThrow(() => speech.stopSpeaking());
});

test("failed playback and a deliberate stop are distinct, even with late events", async () => {
  const pending = [];
  const speech = await browser("async", { speak(u) { pending.push(u); } });
  const results = [];
  const start = () => speech.speak(line, (ok) => results.push(ok));
  start();
  speech.stopSpeaking();
  start();
  pending[0].onerror();
  assert.deepEqual(results, []);
  pending[1].onerror();
  pending[1].onend();
  assert.deepEqual(results, [false]);
  start();
  pending[2].onend();
  assert.deepEqual(results, [false, true]);
});

test("a microphone constructor failure returns control to the text entry path", async () => {
  const speech = await browser("mic");
  const events = [];
  assert.equal(speech.createRecognizer({ lang: "en-IN", onEnd: (e) => events.push(e) }), null);
  assert.deepEqual(events, [{ text: "", error: "unavailable" }]);
});
