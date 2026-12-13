import assert from "node:assert/strict";
import test from "node:test";
import { familyResult } from "../../app/static/family.js";

const hunt = {
  mode: "live", status: "found", requested_quantity: 2,
  request: {
    medicine: { display: "Cisplatin", strength: "50 mg", form: "injection" },
    unit: "vial", area: "Ameerpet", language: "en-IN", requester_first_name: "Ravi",
  },
};
const listing = { name: "City & Co", area: "Ameerpet", is_demo: false, distance_m: 250 };
const result = {
  quantity_available: 3, unit: "vial", price_inr: 420, price_basis: "per_unit",
  hold_agreed: true, hold_quantity: 2, hold_until_text: "9 am tomorrow",
};
const winner = { status: "confirmed", result, shop: listing, worker: "live" };

function message(data) {
  const url = new URL(data.whatsapp);
  assert.equal(url.origin, "https://wa.me");
  assert.equal(url.pathname, "/");
  assert.deepEqual([...url.searchParams.keys()], ["text"]);
  return url.searchParams.get("text");
}

test("directions contain only the listing and area, share uses the held amount and quoted price", () => {
  const data = familyResult(hunt, winner);
  const maps = new URL(data.directions);
  assert.equal(maps.origin + maps.pathname, "https://www.google.com/maps/search/");
  assert.equal(maps.searchParams.get("api"), "1");
  assert.equal(maps.searchParams.get("query"), "City & Co, Ameerpet");
  const text = message(data);
  assert.match(text, /Cisplatin 50 mg injection.*2 vials/);
  assert.match(text, /City & Co, Ameerpet/);
  assert.match(text, /₹420 each/);
  assert.match(text, /Held until 9 am tomorrow/);
  assert.match(text, /Call the shop before you go/);
  assert.doesNotMatch(text, /Ravi|840|3 vials/);
  assert.match(data.spoken.text, /City & Co.*2 vials.*420 rupees each.*Call them before you go/);
});

test("partial, unknown price basis and unconfirmed hold never become a full reservation", () => {
  const data = familyResult(hunt, { ...winner, result: {
    ...result, quantity_available: 1, hold_quantity: 0, hold_agreed: null, price_basis: null,
  } });
  for (const text of [message(data), data.spoken.text]) {
    assert.match(text, /1 of 2 vials/);
    assert.match(text, /420/);
    assert.match(text, /Hold not confirmed/);
    assert.doesNotMatch(text, /each|total|Held until|9 am/);
  }
});

test("explicit totals and missing quantities stay as given, without inferring a unit price", () => {
  const data = familyResult(hunt, { ...winner, status: "available", result: {
    hold_agreed: false, price_basis: "total", price_inr: 600,
  } });
  assert.match(message(data), /Quantity not confirmed/);
  assert.match(message(data), /₹600 in total/);
  assert.match(message(data), /Not held/);
  assert.doesNotMatch(data.spoken.text, /each|2 vials/);
  assert.match(data.spoken.text, /600 rupees in total/);
});

test("share and directions exclude numbers hidden in free-text fields", () => {
  const digits = "9".repeat(10);
  const dirty = { ...winner,
    shop: { ...listing, contact_phone: "+91" + digits, name: "City & Co " + digits,
      area: "Ameerpet (+" + "91) " + digits.slice(0, 5) + "-" + digits.slice(5) },
    result: { ...result, hold_until_text: "tomorrow " + digits, notes: digits },
  };
  const data = familyResult(hunt, dirty);
  for (const text of [message(data), new URL(data.directions).searchParams.get("query"), data.spoken.text]) {
    assert.doesNotMatch(text, /999|\+91/);
    assert.match(text, /City & Co/);
  }
});

for (const [lang, unit, price, caution] of [
  ["hi-IN", "वायल", "रुपये", "जाने से पहले"],
  ["te-IN", "వయల్స్", "రూపాయలు", "వెళ్లే ముందు"],
]) {
  test("family text and speech use " + lang, () => {
    const data = familyResult(hunt, winner, lang);
    assert.equal(data.spoken.language, lang);
    for (const text of [message(data), data.spoken.text]) {
      for (const part of ["City & Co", "2 " + unit, "420", caution]) assert.ok(text.includes(part));
    }
    assert.ok(data.spoken.text.includes(price));
    assert.ok(data.spoken.display.includes("420"));
  });
}

test("simulation and hybrid results cannot suggest a real destination", () => {
  for (const data of [
    familyResult({ ...hunt, mode: "demo" }, winner),
    familyResult({ ...hunt, scenario: "found" }, winner),
    familyResult(hunt, { ...winner, worker: "demo" }),
    familyResult(hunt, { ...winner, shop: { ...listing, is_demo: true } }),
  ]) {
    assert.equal(data.directions, null);
    assert.match(message(data), /^Demo/);
  }
  assert.equal(familyResult({ ...hunt, status: "exhausted" }, winner), null);
  assert.equal(familyResult(hunt, { ...winner, status: "needs_check" }), null);
});
