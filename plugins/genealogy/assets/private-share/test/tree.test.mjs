// Run by share_privately.py on the temporary copy, before every deploy.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { afterEach, test } from "node:test";
import { handler } from "../functions/tree/tree.mjs";

const realFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = realFetch; });

const settings = (body, ok = true) => { globalThis.fetch = async () => ({ ok, json: async () => body }); };
const signedIn = { clientContext: { user: { email: "someone@example.com" }, identity: { url: "https://site.example/.netlify/identity" } } };
const get = (part) => ({ httpMethod: "GET", queryStringParameters: part === undefined ? {} : { part: String(part) } });
const expected = JSON.parse(readFileSync(new URL("expected.json", import.meta.url), "utf8"));

test("nobody signed in gets nothing", async () => {
  settings({ disable_signup: true });
  for (const context of [{}, { clientContext: {} }, { clientContext: { user: {} } }]) {
    const response = await handler(get(0), context);
    assert.equal(response.statusCode, 401);
    assert.ok(response.body.length < 200);
  }
});

test("the page stays shut unless sign-up is known to be closed", async () => {
  const cases = [
    () => settings({ disable_signup: false }),
    () => settings({}),
    () => settings({ disable_signup: "true" }),
    () => settings({ disable_signup: true }, false),
    () => { globalThis.fetch = async () => { throw new Error("down"); }; },
  ];
  for (const prepare of cases) {
    prepare();
    assert.equal((await handler(get(0), signedIn)).statusCode, 503);
  }
  settings({ disable_signup: true });
  assert.equal((await handler(get(0), { clientContext: { user: { email: "someone@example.com" } } })).statusCode, 503);
});

test("an invited person gets every part, and they add up to the page", async () => {
  settings({ disable_signup: true });
  const first = await handler(get(), signedIn);
  const total = Number(first.headers["x-parts"]);
  const page = createHash("sha256");
  for (let part = 0; part < total; part += 1) {
    const response = await handler(get(part), signedIn);
    assert.equal(response.statusCode, 200);
    assert.equal(response.headers["cache-control"], "private, no-store");
    assert.ok(Buffer.byteLength(JSON.stringify(response)) < 6_000_000);
    page.update(response.body, "utf8");
  }
  assert.equal(total, expected.parts);
  assert.equal(page.digest("hex"), expected.sha256);
  for (const wrong of [total, -1, 0.5, "length", "__proto__"]) {
    assert.equal((await handler(get(wrong), signedIn)).statusCode, 404);
  }
  assert.equal((await handler({ ...get(0), httpMethod: "POST" }, signedIn)).statusCode, 405);
});

test("the public folder holds only the sign-in card", () => {
  const files = readdirSync(new URL("../public", import.meta.url)).sort();
  assert.deepEqual(files, ["index.html", "netlify-identity-widget.js", "robots.txt"]);
});
