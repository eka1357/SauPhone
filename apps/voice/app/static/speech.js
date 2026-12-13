// Browser speech helpers. No server keys needed: Chrome and Edge ship speech recognition and
// speech synthesis, and the page falls back to typing when they are missing.

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition || null;
const synth = "speechSynthesis" in window ? window.speechSynthesis : null;

export const support = { recognition: Boolean(Recognition), synthesis: Boolean(synth) };

let voices = [];
let current = null; // keep a reference, or Chrome may drop the "end" event

function loadVoices() {
  try {
    if (synth) voices = synth.getVoices();
  } catch {
    voices = [];
  }
}
if (synth) {
  loadVoices();
  if (synth.addEventListener) synth.addEventListener("voiceschanged", loadVoices);
}

const primary = (tag) => String(tag || "").toLowerCase().replace("_", "-").split("-")[0];

export function pickVoice(lang) {
  if (!voices.length) loadVoices();
  const want = String(lang).toLowerCase().replace("_", "-");
  const exact = voices.find((v) => v.lang.toLowerCase().replace("_", "-") === want);
  return exact || voices.find((v) => primary(v.lang) === primary(lang)) || null;
}

/**
 * Say a `{text, language, display}` line. When the browser has no voice for the language (Telugu
 * is often missing), the roman-script `display` is read with an Indian English voice instead.
 * Returns what was used so the page can tell the person: "native", "roman" or "none".
 */
export function speak(line, onEnd) {
  if (!synth || !line || !line.text) {
    if (onEnd) onEnd(false);
    return "none";
  }
  const language = line.language || "en-IN";
  let voice = pickVoice(language);
  let content = line.text;
  let lang = language;
  let mode = "native";
  if (!voice && primary(language) !== "en") {
    voice = pickVoice("en-IN") || pickVoice("en");
    content = line.display || line.text;
    lang = voice ? voice.lang : "en-IN";
    mode = "roman";
  }
  stopSpeaking();
  let utterance;
  try {
    utterance = new SpeechSynthesisUtterance(content);
    utterance.lang = lang;
    if (voice) utterance.voice = voice;
    utterance.rate = 0.95;
  } catch {
    if (onEnd) onEnd(false);
    return "none";
  }
  const finish = (ok) => {
    // A deliberate stop or a superseded line is not an audio failure.
    if (current !== utterance) return;
    current = null;
    if (onEnd) onEnd(ok);
  };
  utterance.onend = () => finish(true);
  utterance.onerror = () => finish(false);
  current = utterance;
  try {
    synth.speak(utterance);
  } catch {
    finish(false);
    return "none";
  }
  return mode;
}

export function stopSpeaking() {
  current = null;
  try {
    if (synth) synth.cancel();
  } catch {
    // A failed browser voice must not prevent review or manual confirmation.
  }
}

export function isSpeaking() {
  return Boolean(synth && (synth.speaking || synth.pending));
}

/**
 * One listening session. `onInterim(text)` while the person speaks, `onEnd({text, error})` once
 * when recognition stops. Returns `{start, stop, abort}`, or null when unsupported.
 */
export function createRecognizer({ lang, onInterim, onEnd }) {
  if (!Recognition) return null;
  let recognition;
  try {
    recognition = new Recognition();
  } catch {
    if (onEnd) onEnd({ text: "", error: "unavailable" });
    return null;
  }
  recognition.lang = lang;
  recognition.interimResults = true;
  recognition.continuous = false;
  recognition.maxAlternatives = 1;
  let finalText = "";
  let error = null;
  let done = false;

  recognition.onresult = (event) => {
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      const result = event.results[i];
      if (result.isFinal) finalText += result[0].transcript;
      else interim += result[0].transcript;
    }
    if (onInterim) onInterim((finalText + interim).trim());
  };
  recognition.onerror = (event) => {
    error = event.error || "error";
  };
  recognition.onend = () => {
    if (done) return;
    done = true;
    if (onEnd) onEnd({ text: finalText.trim(), error });
  };

  return {
    start() {
      try {
        recognition.start();
      } catch {
        error = "busy";
        done = true;
        if (onEnd) onEnd({ text: "", error });
      }
    },
    stop() {
      try {
        recognition.stop();
      } catch {
        /* already stopped */
      }
    },
    abort() {
      done = true;
      try {
        recognition.abort();
      } catch {
        /* already stopped */
      }
    },
  };
}

const YES = new Set([
  "yes", "yeah", "yep", "yup", "correct", "right", "ok", "okay", "sure", "confirm", "haan", "han", "ha",
  "haa", "ji", "theek", "thik", "sahi", "bilkul", "avunu", "avnu", "sare", "सही", "हाँ", "हां", "हा",
  "जी", "ठीक", "बिल्कुल", "అవును", "సరే", "అవునండి",
]);
const NO = new Set([
  "no", "nope", "nahi", "nahin", "nai", "na", "galat", "wrong", "cancel", "vaddu", "ledu", "नहीं",
  "नही", "ना", "गलत", "లేదు", "వద్దు", "కాదు",
]);

/** "yes" / "no" / null for a short spoken answer to "Is this right?". */
export function yesNo(text) {
  const words = String(text || "")
    .toLowerCase()
    .replace(/[.,!?।]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  const first = words.find((word) => YES.has(word) || NO.has(word));
  if (!first) return null;
  return YES.has(first) ? "yes" : "no";
}
