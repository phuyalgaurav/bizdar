import {test} from "node:test";
import assert from "node:assert/strict";
import {PendingSave} from "../../src/bizdar/api/assets/pending.mjs";

const workspace = "a".repeat(64);
const path = "/api/sales-events";
function body() { return {schema_version: "1.0", event_id: "01234567-89ab-4def-8123-0123456789ab", event_type: "payment", amount: "10.123456", currency: "USD"}; }
function storage() {
  const values = new Map();
  return {values, getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key)};
}
test("commit followed by lost response, reload, expired session and exact replay", () => {
  const disk = storage(), ledger = new Map();
  const first = new PendingSave(disk); first.load();
  const form = body(); first.begin(path, form, "Payment recorded", workspace);
  const original = JSON.stringify(first.request(workspace).body);
  ledger.set(form.event_id, original); // server committed, response was lost
  first.rejected(new TypeError("network disconnected"), true);
  form.amount = "999";
  const reloaded = new PendingSave(disk); reloaded.load();
  assert.equal(JSON.stringify(reloaded.request(workspace).body), original);
  reloaded.rejected({status: 401}, false);
  reloaded.rejected({status: 403}, false);
  reloaded.rejected({status: 409}, false);
  reloaded.rejected({status: 422}, false);
  assert.throws(() => reloaded.begin(path, body(), "New payment", workspace), /pending save/);
  assert.throws(() => reloaded.request("b".repeat(64)), /another workspace/);
  const replay = reloaded.request(workspace).body;
  assert.equal(ledger.get(replay.event_id), JSON.stringify(replay));
  ledger.set(replay.event_id, JSON.stringify(replay));
  reloaded.confirmed();
  assert.equal(ledger.size, 1);
  assert.equal(new PendingSave(disk).load(), null);
});
test("definitive first rejection clears but ambiguous status keeps the operation", () => {
  for (const status of [400, 401, 403, 404, 405, 409, 413, 415, 422, 429, 500, 502, 503, 504, undefined]) {
    const journal = new PendingSave(storage());
    journal.begin(path, body(), "Saved", workspace);
    journal.rejected({status}, true);
    assert.equal(Boolean(journal.value), !status || status >= 500);
  }
});
test("storage denial before write, corrupt/oversize data and arbitrary endpoints fail closed", () => {
  const denied = new PendingSave({getItem() { return null; }, setItem() { throw new Error("quota"); }});
  assert.throws(() => denied.begin(path, body(), "Saved", workspace), /cannot preserve/);
  assert.equal(denied.value, null);
  for (const raw of ["{", "x".repeat(65537), "null", JSON.stringify({version: 1, path: "/api/logout"})]) {
    const journal = new PendingSave({getItem: () => raw});
    journal.load();
    assert.throws(() => journal.begin(path, body(), "Saved", workspace), /storage/);
  }
  const journal = new PendingSave(storage());
  assert.throws(() => journal.begin("https://external.invalid", body(), "Saved", workspace), /invalid/);
  assert.throws(() => journal.begin(path, {...body(), evidence_ref: "é".repeat(65536)}, "Saved", workspace), /limit/);
});
test("failure clearing a confirmed request retains its original ID for safe replay", () => {
  const disk = storage(), journal = new PendingSave(disk);
  journal.begin(path, body(), "Saved", workspace);
  disk.removeItem = () => { throw new Error("storage revoked"); };
  assert.throws(() => journal.confirmed(), /confirmed/);
  assert.equal(journal.request(workspace).body.event_id, body().event_id);
  assert.equal(new PendingSave(disk).load().body.event_id, body().event_id);
});
