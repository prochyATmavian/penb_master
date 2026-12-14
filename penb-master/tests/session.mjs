import assert from "node:assert/strict";
import test from "node:test";

globalThis.location = new URL("https://penb.example/?projekt=123#dotaznik=private");
globalThis.fetch = async (path, init) => init;
const { windowFetch, newWindowSession } = await import("../frontend/session.js");

test("Safari sends the site origin on POST without project or questionnaire identifiers", async () => {
  const request = await windowFetch("/auth/login", {method:"POST"});
  assert.equal(request.mode, "same-origin");
  assert.equal(request.referrer, "https://penb.example/");
  assert.equal(request.referrerPolicy, "same-origin");
  const old = request.headers.get("X-Penb-Window");
  assert.match(old,/^[a-f0-9]{32}$/);
  newWindowSession();
  const next = await windowFetch("/auth/session");
  assert.notEqual(next.headers.get("X-Penb-Window"),old);
  assert.equal(next.referrer,undefined);
});

test("Public questionnaire never sends the account window", async () => {
  const form = await windowFetch("/intake/open", {credentials:"omit", method:"POST", headers:{"X-Penb-Intake":"demo"}});
  assert.equal(form.credentials,"omit");
  assert.equal(form.mode,"same-origin");
  assert.equal(form.headers.has("X-Penb-Window"),false);
  assert.equal(form.headers.get("X-Penb-Intake"),"demo");
  assert.equal(form.referrer,"https://penb.example/");
});
