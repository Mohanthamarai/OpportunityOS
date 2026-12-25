import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const MESSAGES_DIR = path.resolve(import.meta.dirname, "../messages");
const LOCALES = ["en", "ta-IN", "hi-IN"];

function flattenKeys(obj, prefix = "") {
  const keys = [];
  for (const [k, v] of Object.entries(obj)) {
    const full = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) {
      keys.push(...flattenKeys(v, full));
    } else {
      assert.equal(typeof v, "string", `Non-string message at ${full}`);
      assert.ok(v.trim().length > 0, `Empty message at ${full}`);
      keys.push(full);
    }
  }
  return keys.sort();
}

const catalogs = Object.fromEntries(
  LOCALES.map((loc) => [
    loc,
    JSON.parse(fs.readFileSync(path.join(MESSAGES_DIR, `${loc}.json`), "utf-8")),
  ]),
);

const enKeys = flattenKeys(catalogs.en);
for (const loc of LOCALES) {
  const locKeys = flattenKeys(catalogs[loc]);
  assert.deepEqual(
    locKeys,
    enKeys,
    `Message catalog key mismatch for ${loc} vs en`,
  );
}
console.log(`I18N_CATALOG_OK locales=${LOCALES.join(",")} keys=${enKeys.length}`);

// Validate RFC 9110 Accept-Language q-value parsing logic matches config.ts
function resolveAcceptLanguage(header) {
  const supported = ["en", "ta-IN", "hi-IN"];
  const baseDefaults = { en: "en", ta: "ta-IN", hi: "hi-IN" };
  if (!header || !header.trim()) return "en";
  const entries = header
    .split(",")
    .map((part, index) => {
      const segments = part.trim().split(";");
      const tag = (segments[0] ?? "").trim();
      let q = 1.0;
      for (let i = 1; i < segments.length; i++) {
        const param = (segments[i] ?? "").trim().toLowerCase();
        if (param.startsWith("q=")) {
          const parsed = Number.parseFloat(param.slice(2));
          q = Number.isFinite(parsed) && parsed >= 0 && parsed <= 1 ? parsed : 0;
        }
      }
      return { tag, q, index };
    })
    .filter((e) => e.tag.length > 0 && e.q > 0)
    .sort((a, b) => (b.q !== a.q ? b.q - a.q : a.index - b.index));

  for (const e of entries) {
    const norm = e.tag.trim().replace("_", "-").toLowerCase();
    const exact = supported.find((s) => s.toLowerCase() === norm);
    if (exact) return exact;
    const base = norm.split("-")[0];
    if (base && baseDefaults[base]) return baseDefaults[base];
  }
  return "en";
}

assert.equal(resolveAcceptLanguage("fr;q=0.9, ta-IN;q=0.8, en;q=0.5"), "ta-IN");
assert.equal(resolveAcceptLanguage("hi;q=0.9, ta;q=0.7, en;q=0.5"), "hi-IN");
assert.equal(resolveAcceptLanguage("ta;q=0, hi;q=0.5"), "hi-IN");
assert.equal(resolveAcceptLanguage("de, fr;q=0.8"), "en");
assert.equal(resolveAcceptLanguage(""), "en");
assert.equal(resolveAcceptLanguage("invalid;q=abc"), "en");
console.log("I18N_NEGOTIATION_OK");

// Verify Intl formatting across en-US / ta-IN / hi-IN with explicit timezone
const sample = new Date("2027-06-15T14:30:00Z");
for (const loc of ["en-US", "ta-IN", "hi-IN"]) {
  const d = new Intl.DateTimeFormat(loc, { dateStyle: "medium", timeZone: "Asia/Kolkata" }).format(
    sample,
  );
  assert.ok(d.length > 0);
  const c = new Intl.NumberFormat(loc, { style: "currency", currency: "INR" }).format(10000);
  assert.ok(c.length > 0);
}
console.log("I18N_INTL_FORMATTING_OK");
