// One tab-owned operation, saved before sending. Never store authentication here.
const KEY = "bizdar.pending.v1";
const LIMIT = 65536;
const paths = new Set(["/api/workflow/review", "/api/workflow/attempt", "/api/workflow/offer",
  "/api/workflow/campaign", "/api/workflow/route", "/api/workflow/policy",
  "/api/sales-events", "/api/cost-events", "/api/suppressions"]);
const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
function validate(value) {
  if (!value || value.version !== 1 || !paths.has(value.path) ||
      !/^[a-f0-9]{64}$/.test(value.workspace) || typeof value.message !== "string" ||
      value.message.length > 500 || !value.body || typeof value.body !== "object" || Array.isArray(value.body) ||
      value.body.schema_version !== "1.0" ||
      !uuid.test(value.body.event_id || value.body.suppression_id || value.body.id || "")) {
    throw new Error("The saved pending operation is invalid. Keep this tab open and reconcile it with the operator history before clearing browser storage.");
  }
  return value;
}
export class PendingSave {
  constructor(storage) { this.storage = storage; this.value = null; this.blocked = null; }
  load() {
    try {
      const raw = this.storage.getItem(KEY);
      if (raw !== null) {
        if (raw.length > LIMIT) throw new Error("Pending save exceeds its storage limit.");
        this.value = validate(JSON.parse(raw));
      }
    } catch (_) {
      this.blocked = "Pending-save storage is unavailable or invalid. Saves are held; restore access or reconcile the saved request before clearing storage.";
    }
    return this.value;
  }
  begin(path, body, message, workspace) {
    if (this.blocked) throw new Error(this.blocked);
    if (this.value) throw new Error("Resolve the pending save with Retry pending save before recording another action.");
    const value = validate({version: 1, path, body, message, workspace});
    const encoded = JSON.stringify(value);
    if (new TextEncoder().encode(encoded).length > LIMIT) throw new Error("The operation exceeds the pending-save limit.");
    // A quota/privacy failure must happen before the first network write.
    try { this.storage.setItem(KEY, encoded); }
    catch (_) { throw new Error("This tab cannot preserve the request. Enable session storage before saving."); }
    this.value = JSON.parse(encoded); // freeze a copy, independent of later form edits
    return this.value;
  }
  request(workspace) {
    if (this.blocked) throw new Error(this.blocked);
    if (!this.value) throw new Error("There is no pending save.");
    if (workspace !== this.value.workspace) throw new Error("This request belongs to another workspace or operator. Sign in to the original workspace to retry it.");
    return this.value;
  }
  confirmed() {
    try { this.storage.removeItem(KEY); }
    catch (_) { throw new Error("The save was confirmed, but its pending record could not be cleared. Restore storage access and retry the original request safely."); }
    this.value = null;
  }
  rejected(error, firstAttempt) {
    // Only a rejection of the first attempt can release the lock. A rejection
    // after lost acknowledgement says nothing about the earlier commit.
    if (firstAttempt && [400, 401, 403, 404, 405, 409, 413, 415, 422, 429].includes(error.status)) this.confirmed();
  }
}
