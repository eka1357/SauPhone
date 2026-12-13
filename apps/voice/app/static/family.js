// Build speech and a share from the same settled call. Do not include the requester,
// contact_phone, raw utterance, transcript, referral, or replay URL.
const MAPS = "https://www.google.com/maps/search/";
const WHATSAPP = "https://wa.me/";

const COPY = {
  "en-IN": {
    demo: "Demo only. Simulated stock.",
    partial: (n, wanted, unit) => `${n} of ${wanted} ${unit}`,
    noQty: "Quantity not confirmed", noPrice: "Price not given",
    each: (p) => `${p} each`, total: (p) => `${p} in total`, rupees: "rupees",
    held: "Held", until: (t) => `Held until ${t}`, noHold: "Not held", unsure: "Hold not confirmed",
    remind: "Call the shop before you go.", say: "Call them before you go.",
  },
  "hi-IN": {
    demo: "यह डेमो है। स्टॉक असली नहीं है।",
    partial: (n, wanted, unit) => `${wanted} में से ${n} ${unit}`,
    noQty: "मात्रा की पुष्टि नहीं हुई", noPrice: "दाम नहीं बताया",
    each: (p) => `${p} प्रति यूनिट`, total: (p) => `कुल ${p}`, rupees: "रुपये",
    held: "रख दी है", until: (t) => `${t.replace(/\s+तक$/, "")} तक रख दी है`,
    noHold: "रखी नहीं है", unsure: "रखने की पुष्टि नहीं हुई",
    remind: "जाने से पहले दुकान पर फ़ोन करें।",
  },
  "te-IN": {
    demo: "ఇది డెమో మాత్రమే. ఇది నిజమైన స్టాక్ కాదు.",
    partial: (n, wanted, unit) => `${wanted}లో ${n} ${unit}`,
    noQty: "పరిమాణం నిర్ధారణ కాలేదు", noPrice: "ధర చెప్పలేదు",
    each: (p) => `ఒక్కొక్కటి ${p}`, total: (p) => `మొత్తం ${p}`, rupees: "రూపాయలు",
    held: "పక్కన ఉంచారు", until: (t) => `${t.replace(/\s+వరకు$/, "")} వరకు పక్కన ఉంచారు`,
    noHold: "పక్కన ఉంచలేదు", unsure: "పక్కన ఉంచినట్లు నిర్ధారణ కాలేదు",
    remind: "వెళ్లే ముందు షాపుకు ఫోన్ చేయండి.",
  },
  // Roman fallback for a browser without the selected speech voice.
  "hi-Latn": {
    demo: "Yeh demo hai. Stock asli nahi hai.",
    partial: (n, wanted, unit) => `${wanted} mein se ${n} ${unit}`,
    noQty: "Quantity confirm nahi hui", noPrice: "Daam nahi bataya",
    each: (p) => `${p} ek`, total: (p) => `Kul ${p}`, rupees: "rupaye",
    held: "Rakh di hai", noHold: "Rakhi nahi hai", unsure: "Hold confirm nahi hua",
    remind: "Jaane se pehle dukaan par phone karein.",
  },
  "te-Latn": {
    demo: "Idi demo maatrame. Idi nijamaina stock kaadu.",
    partial: (n, wanted, unit) => `${wanted} lo ${n} ${unit}`,
    noQty: "Quantity confirm kaaledu", noPrice: "Dhara cheppaledu",
    each: (p) => `Okkokkati ${p}`, total: (p) => `Motham ${p}`, rupees: "roopaayalu",
    held: "Pakkana unchaaru", noHold: "Pakkana unchaledu", unsure: "Hold confirm kaaledu",
    remind: "Velle mundu shop ki phone cheyandi.",
  },
};

const UNITS = {
  "hi-IN": {
    vial: "वायल", strip: "पत्ता|पत्ते", tablet: "गोली|गोलियाँ", bottle: "बोतल", dose: "डोज़",
    box: "डिब्बा|डिब्बे", inhaler: "इनहेलर", tube: "ट्यूब", sachet: "पैकेट", pen: "पेन",
  },
  "te-IN": {
    vial: "వయల్|వయల్స్", strip: "స్ట్రిప్|స్ట్రిప్స్", tablet: "టాబ్లెట్|టాబ్లెట్లు",
    bottle: "బాటిల్|బాటిల్స్", dose: "డోస్|డోసులు", box: "బాక్స్|బాక్సులు",
    inhaler: "ఇన్హేలర్|ఇన్హేలర్లు", tube: "ట్యూబ్|ట్యూబ్‌లు", sachet: "ప్యాకెట్|ప్యాకెట్లు",
    pen: "పెన్|పెన్‌లు",
  },
};

function unitName(raw, count, language) {
  const unit = clean(raw);
  const forms = UNITS[language]?.[unit];
  if (typeof forms === "string") {
    const [one, many] = forms.split("|");
    return count === 1 || !many ? one : many;
  }
  if (!unit || count === 1 || /s$/i.test(unit)) return unit;
  return unit === "box" ? "boxes" : unit + "s";
}

// Public listings and medicine/hold text can themselves contain a pasted phone number.
function clean(value) {
  return String(value ?? "").normalize("NFKC")
    .replace(/[\u200b-\u200f\u202a-\u202e\u2066-\u2069]/gu, "")
    .replace(/(?:tel:\s*)?\(?\+?(?:\p{Nd}[\s().\-/]*){7,}/giu, " ")
    .replace(/\s+/gu, " ").trim();
}

function details({ hunt, call, name, area, demo }, language, voice) {
  const copy = COPY[language];
  const r = call.result;
  const held = call.status === "confirmed" && (r.hold_agreed === true || r.hold_agreed === "yes");
  const count = (held && r.hold_quantity) || r.quantity_available;
  const wanted = hunt.requested_quantity;
  const unit = unitName(r.unit || hunt.request.unit, Math.max(count, wanted || 0), language);
  const qty = !count ? copy.noQty : count < wanted
    ? copy.partial(count, wanted, unit) : `${count} ${unit}`.trim();
  const amount = voice ? `${r.price_inr} ${copy.rupees}` : `₹${r.price_inr}`;
  const price = r.price_inr == null ? copy.noPrice : r.price_basis === "per_unit"
    ? copy.each(amount) : r.price_basis === "total" ? copy.total(amount) : amount;
  const until = clean(r.hold_until_text);
  const hold = held ? (until && copy.until ? copy.until(until) : copy.held)
    : r.hold_agreed === false || r.hold_agreed === "no" ? copy.noHold : copy.unsure;
  const where = [name, area].filter(Boolean).join(", ");
  const label = demo ? copy.demo + " " : "";
  if (voice) return `${label}${where}. ${qty}, ${price}. ${hold}. ${copy.say || copy.remind}`;
  const med = hunt.request.medicine || {};
  const medicine = [med.display || med.query, med.strength, med.form].map(clean).filter(Boolean).join(" ");
  return [label + [medicine, qty].filter(Boolean).join(" · "), where, `${price} · ${hold}`, copy.remind].join("\n");
}

export function familyResult(hunt, call, language = hunt.request.language) {
  if (hunt.status !== "found" || !call?.result || !["confirmed", "available"].includes(call.status)) return null;
  const name = clean(call.shop.name);
  const area = clean(call.shop.area || call.shop.address || hunt.request.area);
  // A hybrid volunteer answers for a fictional shop. Never route a family there.
  const demo = hunt.mode !== "live" || Boolean(hunt.scenario) || call.worker !== "live" || call.shop.is_demo;
  const fields = { hunt, call, name, area, demo };
  const lang = ["hi-IN", "te-IN"].includes(language) ? language : "en-IN";
  const roman = lang.replace("-IN", "-Latn");
  const summary = details(fields, lang, false);
  return {
    directions: demo || !name ? null : MAPS + "?api=1&query=" + encodeURIComponent([name, area].filter(Boolean).join(", ")),
    whatsapp: WHATSAPP + "?text=" + encodeURIComponent(summary),
    spoken: {
      text: details(fields, lang, true),
      language: lang,
      display: COPY[roman] ? details(fields, roman, true) : null,
    },
  };
}
