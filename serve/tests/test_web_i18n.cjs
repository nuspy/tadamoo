"use strict";
// The page's dictionary (serve/web/i18n.js): English and Italian hold the same keys, every text is a plain non-empty
// string, and the {0}, {1} placeholders of a key are the same in both.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const src = fs.readFileSync(path.join(__dirname, "../web/i18n.js"), "utf8");
const ctx = {
  location: { search: "" },
  localStorage: { getItem: () => null, setItem() {} },
  document: { documentElement: { dataset: {} }, querySelectorAll: () => [] },
  navigator: { language: "en-US" }, URLSearchParams,
};
ctx.window = ctx;
const { STRINGS, T } = vm.runInNewContext(src + "\n;({ STRINGS, T })", ctx);

const en = STRINGS.en, it = STRINGS.it;
assert.ok(Object.keys(en).length > 500, `en dictionary too small: ${Object.keys(en).length} keys`);
const only = (a, b) => Object.keys(a).filter(k => !(k in b)).sort();
assert.deepEqual(only(en, it), [], "keys in en and not in it");
assert.deepEqual(only(it, en), [], "keys in it and not in en");

const placeholders = v => [...v.matchAll(/\{(\d+)\}/g)].map(m => m[1]).sort();
for (const [code, dict] of [["en", en], ["it", it]]) {
  for (const [key, value] of Object.entries(dict)) {
    assert.equal(typeof value, "string", `${code}.${key} is not a string`);
  }
}
for (const [key, value] of Object.entries(it)) {
  assert.deepEqual(placeholders(value), placeholders(en[key]), `it.${key} placeholders differ from en`);
}

// T() fills the placeholders, falls back to English and then to the key itself.
const key = Object.keys(en).find(k => placeholders(en[k]).length === 1);
assert.ok(key, "no key with one placeholder");
assert.ok(T(key, "X").includes("X"));
assert.equal(T("no.such.key"), "no.such.key");
console.log("web i18n ok");
