"use strict";
import {PendingSave} from "./pending.mjs";
const $ = (id) => document.getElementById(id);
const pendingSave = new PendingSave({getItem: key => sessionStorage.getItem(key),
  setItem: (key, value) => sessionStorage.setItem(key, value), removeItem: key => sessionStorage.removeItem(key)});
pendingSave.load();
const state = {csrf: null, campaigns: [], run: null, cursor: 0, next: null,
  selected: null, detail: null, assessment: null, draft: null, review: null,
  generation: 0, listGeneration: 0, discoveryGeneration: 0, exportReviews: new Set(), preview: null, saving: false, workspace: null};
const labels = {website_repair: "Website repair", website_creation: "Website creation",
  local_search: "Local search", digital_marketing: "Digital marketing"};
const capacityLabels = {capacity_unplanned: "No review capacity has been declared.",
  invalid_capacity_plan: "The declared capacity needs correction.", capacity_window_inactive: "The seven-day planning window is not active.",
  capacity_effort_unallocated: "Recorded effort needs sales/delivery allocation before more reviews.",
  sales_hours_exhausted: "Recorded sales time has reached the declared limit.", review_backlog_full: "The reviewed backlog has reached its declared limit.",
  capacity_available: "Declared review limits have headroom."};
const reasonLabels = {business_not_active: "Business status needs verification.",
  opportunity_unresolved: "The opportunity is no longer active or resolved.",
  campaign_or_offer_unavailable: "The campaign or offer is unavailable.",
  contact_unresolved_stale_or_incompatible: "The contact route needs verification or renewal.",
  source_not_currently_admitted: "The source is not currently admitted.",
  policy_unknown_expired_or_incompatible: "A current, applicable contact policy is required.",
  prediction_identity_language_or_evidence_unresolved: "Identity, language or evidence needs a fresh assessment.",
  suppressed: "An opt-out excludes this action.", review_no_longer_current: "This review is no longer current.",
  review_not_in_saved_cohort: "This review does not belong to the saved list."};
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}
function notice(text, error = false) { $("notice").textContent = text; $("notice").classList.toggle("error", error); }
function date(value) { return value ? new Date(value).toLocaleString() : "Unknown"; }
function jsonBody(value) { return JSON.stringify(value); }
async function api(path, {method = "GET", body, blob = false} = {}, retry = true) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && state.csrf) headers["X-CSRF-Token"] = state.csrf;
  const response = await fetch(path, {method, headers, credentials: "same-origin", body: body === undefined ? undefined : jsonBody(body)});
  if (!response.ok) {
    let message = "The request could not be confirmed. Retry with the same request ID.";
    try { const data = await response.json(); if (typeof data.detail === "string") message = data.detail; } catch (_) { /* bounded fallback */ }
    if (response.status === 401 && retry && path !== "/api/session") {
      const workspace = state.workspace;
      await localSession();
      if (workspace && workspace !== state.workspace) throw new Error("Workspace changed. Reload before saving.");
      return api(path, {method, body, blob}, false);
    }
    const error = new Error(message); error.status = response.status; throw error;
  }
  return blob ? response.blob() : response.json();
}
function guarded(handler) { return async (...args) => { try { await handler(...args); } catch (error) { notice(error.message, true); } }; }
function option(value, text) { const node = el("option", text); node.value = value; return node; }
function labeled(label, input, full = false) { const node = el("label", label, full ? "full" : ""); node.append(input); return node; }
function input(name, placeholder = "", required = false) { const node = el("input"); node.name = name; node.placeholder = placeholder; node.required = required; return node; }
function select(name, choices) { const node = el("select"); node.name = name; for (const [value, label] of choices) node.append(option(value, label)); return node; }
function field(form, name) { return form.elements.namedItem(name).value.trim(); }
function actionButton(label, handler, className = "quiet") {
  const node = el("button", label, className); node.type = "button"; node.addEventListener("click", guarded(handler)); return node;
}
async function showCapturedSource(artifactId) {
  const source = await api(`/api/artifacts/${encodeURIComponent(artifactId)}`);
  $("source-meta").textContent = `${source.artifact.source_url} · ${date(source.artifact.captured_at)}${source.truncated ? " · text truncated" : ""}`;
  $("source-text").textContent = source.text; $("source-dialog").showModal();
}
function endpointLink(url, text) {
  try { const parsed = new URL(url); if (!["https:", "http:"].includes(parsed.protocol) || parsed.username || parsed.password) return el("span", text); }
  catch (_) { return el("span", text); }
  const a = el("a", text); a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; return a;
}
async function save(path, body, message) {
  if (state.saving) throw new Error("A save is already being confirmed.");
  pendingSave.begin(path, body, message, state.workspace);
  return sendPending(true);
}
function renderPending() {
  const pending = pendingSave.value, panel = $("pending-save");
  panel.hidden = !pending && !pendingSave.blocked;
  $("retry-pending").disabled = state.saving || !pending || pending.workspace !== state.workspace || Boolean(pendingSave.blocked);
  if (pendingSave.blocked) $("pending-description").textContent = pendingSave.blocked;
  else if (pending) {
    const body = pending.body, id = body.event_id || body.suppression_id || body.id;
    const summary = [body.event_type || body.cost_type || pending.path.split("/").pop(), body.amount, body.currency].filter(Boolean).join(" · ");
    $("pending-description").textContent = `${summary} · request ${id}. Retry sends the original values, even after reloading. Other saves are held until it is confirmed.${pending.workspace !== state.workspace ? " Return to the original workspace and operator to retry." : ""}`;
  }
}
async function sendPending(firstAttempt = false) {
  if (state.saving) throw new Error("A save is already being confirmed.");
  const pending = pendingSave.request(state.workspace);
  state.saving = true;
  renderPending();
  try {
    const result = await api(pending.path, {method: "POST", body: pending.body});
    if (!result || typeof result.id !== "string") throw new Error("The save acknowledgement was incomplete.");
    pendingSave.confirmed(); notice(pending.message); return result;
  } catch (error) {
    pendingSave.rejected(error, firstAttempt);
    if (pendingSave.value) error.message += " The original save remains pending. Use Retry pending save after refreshing if needed.";
    throw error;
  } finally { state.saving = false; renderPending(); }
}
let sessionRequest = null;
async function localSession() {
  if (!sessionRequest) sessionRequest = (async () => {
    const session = await api("/api/session");
    state.csrf = session.csrf; state.workspace = session.workspace;
  })().finally(() => { sessionRequest = null; });
  return sessionRequest;
}
async function openWorkspace() {
  state.generation++; state.selected = state.draft = state.review = null;
  state.exportReviews.clear(); updateExportCount();
  $("detail").replaceChildren(el("p", "Select a business."));
  $("app-nav").hidden = false; $("workspace").hidden = false; setView("opportunities");
  renderPending();
  state.campaigns = await api("/api/campaigns");
  $("campaign").replaceChildren(option("", "Choose a saved list"));
  for (const campaign of state.campaigns) if (campaign.run_id) {
    $("campaign").append(option(campaign.run_id, `${campaign.name} · ${campaign.mode === "sales" ? "Sales" : "Need"}`));
  }
  const params = new URLSearchParams(location.search);
  let initial = state.campaigns.find(c => c.run_id === params.get("run"));
  if (!initial && params.get("run")) {
    const saved = await api(`/api/ranks/${params.get("run")}?limit=1`);
    const campaign = state.campaigns.find(c => c.id === saved.run.campaign_id);
    if (campaign) {
      initial = {...campaign, run_id: saved.run.id, mode: saved.run.mode};
      state.campaigns.push(initial);
      $("campaign").append(option(initial.run_id, `${initial.name} · historical ${initial.mode} list`));
    }
  }
  initial = initial || state.campaigns.find(c => c.run_id);
  await loadDiscovery();
  if (!initial) { $("leads").replaceChildren(el("p", "No saved lists.", "muted")); return; }
  $("campaign").value = initial.run_id; state.run = initial;
  await loadLeads(true);
  if (params.get("run") || location.pathname.startsWith("/leads/")) setView("saved");
  const direct = location.pathname.match(/^\/leads\/([a-f0-9-]{36})$/);
  if (direct) {
    const candidate = {business_id: direct[1], prediction_id: params.get("prediction"), opportunity_id: params.get("opportunity")};
    await openLead(candidate, false);
  }
}
function setView(view) {
  state.view = view;
  const views = {opportunities: "opportunities-view", saved: "saved-view", campaigns: "campaigns-panel", system: "operations"};
  for (const [name, id] of Object.entries(views)) $(id).hidden = name !== view;
  $("page-title").textContent = {opportunities: "Opportunities", saved: "Saved lists", campaigns: "Campaigns", system: "System"}[view];
  $("preview-export").hidden = view !== "saved" || !state.run;
  $("filters").hidden = !state.campaigns.some(c => c.run_id);
  $("detail").hidden = !state.run;
  document.querySelector(".pagination").hidden = !state.run;
  for (const [name, id] of Object.entries({opportunities:"opportunities-button", saved:"saved-button", campaigns:"campaigns-button", system:"monitor-button"})) {
    if (name === view) $(id).setAttribute("aria-current", "page"); else $(id).removeAttribute("aria-current");
  }
}
function renderResearchStatus(progress) {
  const controller = progress.controller || {state: "not_configured"}, root = $("engine-summary");
  const labels = {stopped:"Research paused", starting:"Research starting", restart_pending:"Research restarting", held:"Research retrying", budget_held:"Transfer limit reached", waiting_for_research_inputs:"Waiting for sources", unavailable:"Research unavailable", not_configured:"Research not configured", heartbeat_unverified:"Checking research", code_changed_restart_required:"Research restarting"};
  const active = controller.running && !["held", "budget_held"].includes(controller.state);
  root.replaceChildren(el("span", labels[controller.state] || (active ? "Research running" : "Checking research"), `engine-state ${active ? "running" : "waiting"}`));
  root.append(el("span", `${progress.counts.business_records.toLocaleString()} businesses`), el("span", `${progress.audited_sites.toLocaleString()} sites checked`));
  if (controller.state === "budget_held" && controller.budget?.window_end) root.append(el("span", `Resumes ${new Date(controller.budget.window_end).toLocaleString(undefined, {month:"short",day:"numeric",hour:"numeric",minute:"2-digit"})}`));
  const controls = $("engine-controls"); controls.replaceChildren();
  if (controller.available) {
    const button = actionButton(controller.managed ? "Pause research" : "Resume research", async () => {
      button.disabled = true;
      try { await api("/api/discovery/controller", {method:"POST",body:{action:controller.managed ? "stop" : "start"}}); await loadDiscovery(); }
      finally { button.disabled = false; }
    }); controls.append(button);
  }
}
function renderProspects() {
  const root = $("discovery-content"), query = $("prospect-search").value.trim().toLowerCase();
  const all = state.discovery?.prospects || [], leads = all.filter(lead => `${lead.canonical_name} ${lead.domain || ""} ${lead.country}`.toLowerCase().includes(query));
  $("result-count").textContent = `${leads.length} ${leads.length === 1 ? "opportunity" : "opportunities"}`;
  root.replaceChildren();
  if (!leads.length) {
    const empty = el("div", null, "results-empty");
    empty.append(el("h2", query ? "No matches" : "No opportunities yet"), el("p", query ? "Try another business name." : state.discovery?.controller?.managed ? "New results appear here automatically." : "Resume research in System.", "muted")); root.append(empty); return;
  }
  for (const lead of leads.slice(0, state.prospectLimit || 25)) {
    const buildReview = lead.kind === "website_build_review";
    const noWebsite = lead.kind === "no_website_review";
    const article = el("article", null, "prospect-row");
    const displayName = lead.display_name || lead.canonical_name.split(/\s+(?:o\s*\/\s*a|t\s*\/\s*a|operating as|trading as)\s+/i).at(-1);
    const position = lead.review_priority?.position;
    const name = el("div", null, "prospect-name"); name.append(el("strong", `${position ? `${position}. ` : ""}${displayName}`));
    if (lead.domain) name.append(endpointLink(`https://${lead.domain}`, lead.domain));
    const issue = el("span", noWebsite ? lead.label || "No website found" : buildReview ? "Placeholder homepage" : `${lead.summary.distinct_failed_endpoints} broken ${lead.summary.distinct_failed_endpoints === 1 ? "link" : "links"}`, "issue-tag");
    const button = actionButton(state.prospect === lead.business_id ? "Close" : "View details", () => { state.prospect = state.prospect === lead.business_id ? null : lead.business_id; renderProspects(); });
    button.setAttribute("aria-expanded", state.prospect === lead.business_id ? "true" : "false");
    const row = el("div", null, "prospect-heading"); row.append(name, el("span", lead.country, "muted"), issue, button); article.append(row);
    if (state.prospect === lead.business_id) {
      const detail = el("div", null, "prospect-evidence");
      if (lead.review_priority?.same_problem_indicators) detail.append(el("small", "Equal problem indicators; freshest evidence first."));
      if (noWebsite) {
        detail.append(el("h3", "Website creation"), el("p", lead.problem === "no_website_listed" ? `Business listing: “${lead.quote}”` : "No website in the source record. Name and phone searches returned only listings or social profiles."));
        if (/^[a-f0-9-]{36}$/i.test(lead.source_artifact_id || "")) detail.append(actionButton("View evidence", () => showCapturedSource(lead.source_artifact_id)));
        if (lead.phone) detail.append(el("p", lead.phone));
        for (const listing of lead.listings || []) detail.append(endpointLink(listing.url, listing.title));
        for (const query of lead.queries || []) detail.append(el("small", `Searched: ${query}`));
        detail.append(el("small", `Checked ${date(lead.checked_at)}`)); article.append(detail); root.append(article); continue;
      }
      if (buildReview) {
        detail.append(el("h3", "Website not launched"), el("p", `The homepage says “${lead.quote}” and offers no product or service pages.`));
        if (/^[a-f0-9-]{36}$/i.test(lead.source_artifact_id || "")) detail.append(actionButton("View evidence", () => showCapturedSource(lead.source_artifact_id)));
        detail.append(el("small", `Captured ${date(lead.checked_at)}`)); article.append(detail); root.append(article); continue;
      }
      detail.append(el("h3", "Website checks"));
      for (const path of lead.paths) {
        const line = el("div", null, "path-row");
        line.append(el("span", [...new Set(path.observations.map(o => o.http_status).filter(Boolean))].join(" / ") || "Unknown", path.state === "confirmed_not_found" ? "http-status fault" : "http-status"), endpointLink(path.target_url, path.label));
        detail.append(line);
      }
      const sourceId = lead.paths.find(path => path.state === "confirmed_not_found" && path.source_artifact_id)?.source_artifact_id;
      if (/^[a-f0-9-]{36}$/i.test(sourceId || "")) detail.append(actionButton("View evidence", () => showCapturedSource(sourceId)));
      detail.append(el("small", `Last checked ${date(lead.summary.last_fault_observed_at)}`)); article.append(detail);
    }
    root.append(article);
  }
  if (leads.length > (state.prospectLimit || 25)) root.append(actionButton("Load more", () => {state.prospectLimit = (state.prospectLimit || 25) + 25; renderProspects();}));
}
async function loadDiscovery() {
  const generation = ++state.discoveryGeneration, progress = await api("/api/discovery");
  if (generation !== state.discoveryGeneration) return;
  state.discovery = progress; renderResearchStatus(progress); renderProspects();
  if (state.view !== "system") return;
  const root = $("research-diagnostics"), expanded = Array.from(root.querySelectorAll("details[open][id]"), node => node.id);
  root.replaceChildren();
  const latest = progress.latest_acquisition;
  if (latest) {
    const names = {acquiring: "Acquiring sources", identity_research_pending: "Identity and evidence research pending", failed: "Acquisition needs attention", held: "Acquisition held by resource limits"};
    root.append(el("p", `${names[latest.payload.state] || "Acquisition recorded"} · ${date(latest.recorded_at)}`, "muted"));
  }
  if (progress.research_sample.length) {
    const sample = details(root, `Recent imports`, "recent-imported-records");
    for (const row of progress.research_sample) sample.append(el("p", `${row.canonical_name} · ${row.country} · ${row.operating_state}`));
  }
  if (progress.identity_checks.length) {
    const reviewed = details(root, "Identity checks", "recent-identity-checks");
    const outcomes = {verified: "Site corroborated", unresolved: "Site identity unresolved", needs_refresh: "Check needs renewal"};
    const reasons = {no_first_party_registry_phone_and_owned_name_match: "The site did not corroborate both the registered business name and phone number.", registry_name_not_searchable: "The source record needs a clearer business name before website research."};
    for (const check of progress.identity_checks) {
      const card = el("section", null, "identity-check"); reviewed.append(card);
      card.append(el("strong", check.canonical_name), el("p", `${outcomes[check.outcome] || "Research recorded"} · ${date(check.checked_at)}`));
      const url = check.identity?.website_url;
      if (url && /^https?:\/\//i.test(url)) { const link = el("a", url); link.href = url; link.target = "_blank"; link.rel = "noopener noreferrer"; card.append(link); }
      if (check.identity?.phone_quote) card.append(el("p", `Registry/site phone match: ${check.identity.phone_quote}`));
      if (/^[a-f0-9-]{36}$/i.test(check.identity?.site_artifact_id || "")) {
        const sourceButton = el("button", "Read captured site evidence", "quiet"); sourceButton.type = "button";
        sourceButton.addEventListener("click", guarded(() => showCapturedSource(check.identity.site_artifact_id))); card.append(sourceButton);
      }
      if (check.reasons?.length) card.append(el("p", check.reasons.map(r => reasons[r] || "Further source and identity verification is required.").join(" "), "muted"));
    }
  }
  if (progress.site_audits?.length) {
    const audited = details(root, `${progress.audited_sites} sites checked · ${progress.confirmed_site_faults} confirmed customer-path ${progress.confirmed_site_faults === 1 ? "fault" : "faults"}`, "recent-site-audits");
    const states = {confirmed_not_found: "Repeated 404/410", http_reachable: "HTTP 200 observed", inconclusive: "Inconclusive"};
    const outcomes = {confirmed_fault: "Customer-path fault confirmed", no_confirmed_fault: "No fault confirmed in checked paths", inconclusive: "Some checks were inconclusive"};
    for (const audit of progress.site_audits) {
      const card = el("section", null, "identity-check"); audited.append(card);
      card.append(el("strong", audit.canonical_name), el("p", `${outcomes[audit.outcome] || "Check recorded"} · ${date(audit.checked_at)}`));
      const exclusions = {working_alternative:"Working customer route", contact_alternative_offered:"Phone or email offered", incomplete_checks:"Alternatives need checking", no_supported_blockage:"No supported customer blockage"};
      const exclusion = exclusions[audit.target_assessment?.state];
      if (exclusion) card.append(el("p", `Not a target · ${exclusion}`, "muted"));
      for (const path of audit.paths) {
        const row = el("p"); row.append(endpointLink(path.target_url, path.label), document.createTextNode(` · ${states[path.state] || "Inconclusive"}`)); card.append(row);
        for (const observed of path.observations) {
          card.append(el("p", `${observed.http_status ? `HTTP ${observed.http_status}` : "Response unavailable"} · ${date(observed.captured_at)}${observed.final_url ? ` · ${observed.final_url}` : ""}`, "muted"));
        }
      }
    }
  }
  for (const id of expanded) { const section = $(id); if (section && root.contains(section)) section.open = true; }
}
async function loadLeads(reset = false) {
  const generation = ++state.listGeneration;
  if (reset) state.cursor = 0;
  state.run = state.campaigns.find(c => c.run_id === $("campaign").value);
  state.next = null; $("next-page").disabled = true;
  $("leads").replaceChildren(el("p", state.run ? "Loading saved leads…" : "Choose a saved list.", "panel"));
  if (!state.run) { $("list-note").textContent = ""; return; }
  const params = new URLSearchParams({after: state.cursor, limit: 25});
  if ($("country").value.trim()) params.set("country", $("country").value.trim().toUpperCase());
  if ($("service").value) params.set("service", $("service").value);
  const result = await api(`/api/ranks/${state.run.run_id}?${params}`);
  if (generation !== state.listGeneration) return;
  state.next = result.next_after; $("next-page").disabled = state.next === null;
  $("list-note").textContent = `Saved ${result.run.maturity} ${result.run.mode} priority · ${date(result.run.cutoff_at)}. Rank is a research order; purchase likelihood has not been validated.`;
  $("leads").replaceChildren();
  for (const entry of result.entries) {
    const button = el("button", null, "lead-card"); button.type = "button";
    button.setAttribute("aria-pressed", String(state.selected?.business_id === entry.business_id));
    button.append(el("span", `#${entry.rank_position}`, "lead-rank"), el("strong", entry.canonical_name),
      el("div", `${labels[entry.service] || entry.service} · ${entry.severity === null ? "Gap unknown" : `Model-assessed gap ${entry.severity}/4`}`, "lead-sub"),
      el("div", `${entry.country} · ${entry.operating_state}`, "lead-sub"));
    button.addEventListener("click", guarded(() => openLead(entry))); $("leads").append(button);
  }
  if (!result.entries.length) $("leads").append(el("p", "No leads match this saved-list filter.", "panel"));
}
async function openLead(entry, updateUrl = true) {
  const generation = ++state.generation;
  state.selected = entry; state.draft = null; state.review = null;
  $("detail").replaceChildren(el("p", "Loading stored evidence…", "muted"));
  const data = await api(`/api/leads/${entry.business_id}?campaign_id=${state.run.id}&run_id=${state.run.run_id}`);
  entry = {...entry, ...data.saved_rank};
  const selectedPrediction = entry.prediction_id || data.opportunities.find(o => o.prediction_id)?.prediction_id;
  if (!selectedPrediction) { if (generation === state.generation) $("detail").replaceChildren(el("p", "No stored assessment is available.")); return; }
  const assessment = await api(`/api/predictions/${selectedPrediction}`);
  if (generation !== state.generation) return;
  if (assessment.prediction.business_id !== data.business.id) throw new Error("The stored assessment does not match this business.");
  state.detail = data; state.assessment = assessment;
  state.selected = {...entry, prediction_id: selectedPrediction, opportunity_id: assessment.prediction.opportunity_id};
  if (updateUrl) {
    const params = new URLSearchParams({run: state.run.run_id, prediction: selectedPrediction, opportunity: state.selected.opportunity_id});
    history.pushState(null, "", `/leads/${entry.business_id}?${params}`);
  }
  await renderDetail(generation);
}
async function refreshLead() { if (state.selected) await openLead({...state.selected}, false); }
async function renderDetail(generation) {
  const data = state.detail, assessment = state.assessment, business = data.business;
  const root = $("detail"); root.replaceChildren();
  root.append(el("span", assessment.prediction.maturity, "badge"), el("h2", business.canonical_name),
    el("p", `${business.country} · ${business.operating_state} · ${labels[assessment.prediction.service] || assessment.prediction.service}`, "muted"));
  root.append(el("h3", "Compare stored service needs"));
  const services = el("div", null, "service-list");
  for (const opportunity of data.opportunities) { const chip = el("div", null, "service-chip");
    chip.append(el("small", labels[opportunity.service] || opportunity.service), el("b", opportunity.severity === null ? "Unknown" : `${opportunity.severity}/4`)); services.append(chip); }
  root.append(services, el("h3", "Evidence for this recommendation"));
  root.append(el("p", `Assessment: ${assessment.outcome} · purchase likelihood has not been validated.`, "muted"));
  for (const observation of assessment.packet.observations) {
    const quote = el("blockquote"); quote.append(el("p", observation.quote), el("small", `Captured ${date(observation.captured_at)}`));
    const capture = assessment.packet.captures?.find(c => c.artifact_id === observation.artifact_id);
    if (capture) { quote.append(endpointLink(capture.source_url, "Source page"));
      quote.append(actionButton("Open normalized source", async () => {
        const source = await api(`/api/artifacts/${capture.artifact_id}`);
        $("source-meta").textContent = `${source.artifact.source_url} · ${date(source.artifact.captured_at)}${source.truncated ? " · text truncated" : ""}`;
        $("source-text").textContent = source.text; $("source-dialog").showModal();
      }, "quiet evidence-link")); }
    root.append(quote);
  }
  const missing = [...new Set([...(assessment.packet.missing_fields || []), ...(assessment.prediction.missing_fields || [])])];
  root.append(el("p", missing.length ? `Missing or unresolved: ${missing.join(", ")}` : "No missing fields were reported in this packet.", "muted"));
  if (state.selected.sort_reasons) root.append(el("p", `Saved sort reasons: ${state.selected.sort_reasons.join(" · ")}`, "muted"));
  const routeSelect = select("route", data.routes.map(r => [r.id, `${r.channel}: ${r.target} · ${r.status}`]));
  routeSelect.id = "lead-route"; root.append(labeled("Contact route for review", routeSelect));
  const gate = el("div", null, "gate"); gate.id = "eligibility"; root.append(gate);
  const actions = el("div", null, "flow-actions");
  const reviewButton = actionButton("Mark reviewed", async () => {
    await save("/api/workflow/review", {...state.draft}, "Review recorded."); await refreshLead();
  }, ""); reviewButton.id = "review-lead"; reviewButton.disabled = true;
  const addButton = actionButton("Add to export", async () => {
    if (!state.review) return; state.exportReviews.add(state.review.id); updateExportCount(); notice("Reviewed lead added to the export selection.");
  }); addButton.id = "add-export"; addButton.disabled = true;
  const suppressButton = actionButton("Record opt-out", async () => {
    $("optout-details").open = true; $("optout-reason").focus();
  }, "danger"); actions.append(reviewButton, addButton, suppressButton); root.append(actions);
  routeSelect.addEventListener("change", guarded(() => refreshGate(generation)));
  renderAttempt(root); renderOutcome(root); renderCost(root); renderSuppression(root); renderHistory(root);
  await refreshGate(generation);
}
async function refreshGate(generation) {
  const routeId = $("lead-route")?.value;
  state.review = null;
  $("review-lead").disabled = $("add-export").disabled = true;
  if (!routeId) { $("eligibility").textContent = "No verified contact route is stored. Review and outreach actions remain held."; return; }
  const draft = {schema_version: "1.0", id: crypto.randomUUID(), business_id: state.selected.business_id,
    opportunity_id: state.selected.opportunity_id, campaign_id: state.run.id, route_id: routeId,
    prediction_id: state.selected.prediction_id, evidence_ref: state.assessment.assessment_ref};
  const result = await api("/api/eligibility", {method: "POST", body: draft});
  if (generation !== state.generation || $("lead-route").value !== routeId) return;
  state.draft = draft;
  const current = state.detail.reviews.find(r => r.prediction_id === draft.prediction_id && r.contact_route_id === routeId &&
    r.policy_id === result.policy_id && r.business_identity_revision === result.identity_revision && r.offer_id === state.run.offer_id);
  state.review = current || null;
  const gate = $("eligibility"); gate.replaceChildren(el("strong", result.eligible ? "Current checks pass" : "Action held"));
  const reasons = el("ul"); for (const reason of result.reasons) reasons.append(el("li", reasonLabels[reason] || reason)); gate.append(reasons);
  if (result.eligible) gate.append(el("small", current ? "A current operator review is recorded." : "Inspect the evidence, then mark this lead reviewed."));
  const capacity = result.review_capacity;
  if (capacity?.declared) gate.append(el("small", `${capacity.new_review_allowed ? "New reviews: " : "New reviews held: "}${capacityLabels[capacity.reason] || capacity.reason}`));
  $("review-lead").disabled = !result.eligible || Boolean(current) || capacity?.new_review_allowed === false; $("add-export").disabled = !result.eligible || !current;
  $("record-attempt").disabled = !result.eligible || !current;
}
function details(root, label, id) { const node = el("details"); if (id) node.id = id; node.append(el("summary", label)); root.append(node); return node; }
function renderAttempt(root) {
  const section = details(root, "Record a manual attempt");
  section.append(el("p", "Record an action you already performed through an appropriate channel. Nothing is sent here.", "muted"));
  const form = el("form"); const evidence = input("evidence", "Evidence or operator note reference", true);
  form.append(labeled("Attempt evidence", evidence)); const button = el("button", "Record manual attempt"); button.id = "record-attempt"; button.disabled = true; form.append(button);
  form.addEventListener("submit", guarded(async (event) => { event.preventDefault(); if (!state.review) return;
    await save("/api/workflow/attempt", {schema_version: "1.0", id: crypto.randomUUID(), review_id: state.review.id,
      attempted_at: new Date().toISOString(), evidence_ref: field(form, "evidence")}, "Manual attempt recorded. No message was sent."); await refreshLead(); })); section.append(form);
}
function renderOutcome(root) {
  const section = details(root, "Record an outcome or payment"); const form = el("form", null, "form-grid");
  form.append(labeled("Outcome", select("type", [["reply", "Reply"], ["meeting", "Meeting"], ["proposal", "Proposal"], ["payment", "Payment"], ["refund", "Refund"], ["rejection", "Rejection"]])),
    labeled("Recorded attempt", select("attempt", [["", "Choose an attempt"], ...state.detail.attempts.map(a => [a.id, `${date(a.attempted_at)} · ${a.channel}`])])),
    labeled("Amount (if monetary)", input("amount", "Exact decimal amount")), labeled("Currency", input("currency", "USD / NPR / …")),
    labeled("Payment classification", select("payment_kind", [["deposit", "Deposit"], ["final", "Final payment"]])),
    labeled("Refund of", select("refund_of", [["", "Choose original payment"], ...state.detail.events.filter(e => e.event_type === "payment").map(e => [e.root_id, `${e.amount} ${e.currency} · ${date(e.event_at)}`])])),
    labeled("Evidence or receipt reference", input("evidence", "Evidence reference", true), true));
  const button = el("button", "Save outcome"); form.append(button);
  form.addEventListener("submit", guarded(async (event) => { event.preventDefault();
    const type = field(form, "type"), now = new Date().toISOString();
    const metadata = {}; if (type === "payment") metadata.payment_kind = field(form, "payment_kind");
    if (type === "refund") metadata.refund_of = field(form, "refund_of");
    await save("/api/sales-events", {schema_version: "1.0", event_id: crypto.randomUUID(), business_id: state.selected.business_id,
      opportunity_id: state.selected.opportunity_id, attempt_id: field(form, "attempt") || null, event_type: type,
      event_at: now, recorded_at: now, amount: ["payment", "refund"].includes(type) ? field(form, "amount") : null,
      currency: ["payment", "refund"].includes(type) ? field(form, "currency").toUpperCase() : null,
      evidence_ref: field(form, "evidence"), extensions: {"bizdar.sales": metadata}}, "Outcome saved."); await refreshLead(); })); section.append(form);
}
function renderCost(root) {
  const section = details(root, "Record cost or operator time"); const form = el("form", null, "form-grid");
  form.append(labeled("Cost type", select("type", [["operator_time", "Operator time"], ["sales", "Sales"], ["delivery", "Delivery"], ["acquisition", "Acquisition"], ["other", "Other"]])),
    labeled("Basis", select("basis", [["actual", "Actual"], ["estimated", "Estimated"]])),
    labeled("Amount (blank if unpriced time)", input("amount", "Exact decimal amount")), labeled("Currency", input("currency", "Required with amount")),
    labeled("Operator minutes", input("minutes", "e.g. 12.500")), labeled("Reason", input("reason", "What this records", true)),
    labeled("Operator-time activity", select("activity", [["", "Unallocated"], ["sales", "Sales"], ["delivery", "Delivery"]])),
    labeled("Evidence reference", input("evidence", "Evidence reference", true), true));
  form.append(el("button", "Save cost or time"));
  form.addEventListener("submit", guarded(async (event) => { event.preventDefault(); const now = new Date().toISOString();
    await save("/api/cost-events", {schema_version: "1.0", event_id: crypto.randomUUID(), business_id: state.selected.business_id,
      opportunity_id: state.selected.opportunity_id, campaign_id: state.run.id, cost_type: field(form, "type"), basis: field(form, "basis"),
      event_at: now, recorded_at: now, amount: field(form, "amount") || null, currency: field(form, "amount") ? field(form, "currency").toUpperCase() : null,
      operator_minutes: field(form, "minutes") || null, reason: field(form, "reason"), evidence_ref: field(form, "evidence"),
      extensions: field(form, "type") === "operator_time" && field(form, "activity") ? {"bizdar.effort": {activity: field(form, "activity")}} : {}}, "Cost saved."); await refreshLead(); })); section.append(form);
}
function renderSuppression(root) {
  const section = details(root, "Opt-out scope and reason", "optout-details"); const form = el("form", null, "form-grid");
  form.append(labeled("Scope", select("scope", [["business", "This business"], ["account", "This business and its branches"], ["campaign", "This campaign"], ["domain", "Verified official domain"], ["contact", "Selected contact route"]])),
    labeled("Reason", input("reason", "Record the objection or exclusion", true)));
  form.elements.namedItem("reason").id = "optout-reason";
  const button = el("button", "Apply opt-out", "danger"); form.append(button);
  form.addEventListener("submit", guarded(async (event) => { event.preventDefault(); const scope = field(form, "scope");
    const route = state.detail.routes.find(r => r.id === $("lead-route").value);
    const target = {business: state.selected.business_id, account: state.selected.business_id, campaign: state.run.id,
      domain: state.assessment.packet.official_url ? new URL(state.assessment.packet.official_url).hostname : null, contact: route?.target_hash}[scope];
    if (!target) throw new Error("The selected scope has no resolved target.");
    await save("/api/suppressions", {schema_version: "1.0", suppression_id: crypto.randomUUID(), scope, target_key: target,
      reason: field(form, "reason"), effective_at: new Date().toISOString()}, "Opt-out applied. Current actions and exports will exclude this target."); await refreshLead(); })); section.append(form);
}
function renderHistory(root) {
  const section = details(root, "Recorded history"); const list = el("ul", null, "history");
  for (const event of state.detail.events) {
    const row = el("li", `${date(event.event_at)} · ${event.event_type}${event.payment_kind ? ` (${event.payment_kind})` : ""}${event.amount !== null ? ` · ${event.amount} ${event.currency}` : ""}`);
    row.append(actionButton(`Inspect or correct ${event.event_type}`, () => inspectLedger("sales", event.id))); list.append(row);
  }
  for (const cost of state.detail.costs) {
    const row = el("li", `${date(cost.event_at)} · ${cost.basis} ${cost.cost_type} · ${cost.amount === null ? "amount unpriced" : `${cost.amount} ${cost.currency}`}${cost.operator_minutes ? ` · ${cost.operator_minutes} minutes` : ""}`);
    row.append(actionButton(`Inspect or correct ${cost.cost_type}`, () => inspectLedger("cost", cost.id))); list.append(row);
  }
  if (!list.children.length) list.append(el("li", "No outcome or cost events recorded yet."));
  section.append(list, el("small", "Latest 100 records per history section. Quotes, collected payments, refunds and costs remain distinct."));
}
async function inspectLedger(kind, id) {
  const record = await api(`/api/ledger/${kind}/${id}`), original = record.payload;
  const root = $("ledger-content"); root.replaceChildren(el("p", `Record ${record.id} · recorded ${date(record.recorded_at)} · ${record.actor}`));
  $("ledger-error").textContent = "";
  const navigation = el("div", null, "actions");
  if (record.correction_of) navigation.append(actionButton("Previous retained version", () => inspectLedger(kind, record.correction_of)));
  if (record.successor_id) navigation.append(actionButton("Next correction", () => inspectLedger(kind, record.successor_id)));
  root.append(navigation);
  if (original) {
    root.append(el("p", `${original.basis ? `${original.basis} ` : ""}${original.event_type || original.cost_type} · ${original.amount === null ? "amount unpriced" : `${original.amount} ${original.currency || ""}`}`),
      el("p", `Effective ${date(original.event_at)} · evidence: ${original.evidence_ref || "unrecorded"}`));
    if (original.operator_minutes !== undefined) root.append(el("p", `Operator minutes: ${original.operator_minutes ?? "unrecorded"}`));
    const metadata = original.extensions?.["bizdar.sales"];
    if (metadata?.payment_kind) root.append(el("p", `Payment classification: ${metadata.payment_kind}`));
    if (metadata?.refund_of) root.append(el("p", `Refund of original payment ${metadata.refund_of}`));
    if (original.reason || metadata?.reason) root.append(el("p", `Reason: ${original.reason || metadata.reason}`));
  }
  if (original && !record.successor_id) {
    root.append(el("p", "A correction appends a new version. Context, currency and estimate/actual basis stay attached to the original record. Prior values remain in history; a refund records returned money separately."));
    const form = el("form", null, "form-grid"), monetary = kind === "cost" || ["payment", "refund"].includes(original.event_type);
    const effective = input("effective", "ISO 8601 timestamp with timezone", true); effective.value = original.event_at;
    form.append(labeled("Effective time", effective));
    if (monetary) {
      const amount = input("amount", "Blank only for unpriced time"); amount.value = original.amount ?? "";
      const currency = input("currency", "Currency when priced"); currency.value = original.currency ?? ""; currency.readOnly = original.currency !== null;
      form.append(labeled("Corrected amount", amount), labeled("Retained currency", currency));
    }
    if (kind === "cost") {
      const minutes = input("minutes", "Operator minutes if applicable"); minutes.value = original.operator_minutes ?? "";
      form.append(labeled("Corrected operator minutes", minutes));
      if (original.cost_type === "operator_time") {
        const activity = select("activity", [["", "Unallocated"], ["sales", "Sales"], ["delivery", "Delivery"]]);
        activity.value = original.extensions?.["bizdar.effort"]?.activity || "";
        form.append(labeled("Operator-time activity", activity));
      }
    }
    const evidence = input("evidence", "Evidence reference", true); evidence.value = original.evidence_ref ?? "";
    form.append(labeled("Correction evidence", evidence), labeled("Correction reason", input("reason", "Why the prior value needs correction", true), true), el("button", "Append correction"));
    form.addEventListener("submit", guarded(async event => {
      event.preventDefault(); const body = structuredClone(original);
      body.event_id = crypto.randomUUID(); body.correction_of = record.id; body.recorded_at = new Date().toISOString();
      body.event_at = field(form, "effective"); body.evidence_ref = field(form, "evidence");
      if (monetary) { body.amount = field(form, "amount") || null; body.currency = field(form, "amount") ? field(form, "currency").toUpperCase() : null; }
      if (kind === "cost") {
        body.operator_minutes = field(form, "minutes") || null; body.reason = field(form, "reason");
        if (original.cost_type === "operator_time") {
          body.extensions = body.extensions || {};
          if (field(form, "activity")) body.extensions = {...body.extensions, "bizdar.effort": {activity: field(form, "activity")}};
          else delete body.extensions["bizdar.effort"];
        }
      }
      else { body.extensions = {...body.extensions, "bizdar.sales": {...body.extensions?.["bizdar.sales"], reason: field(form, "reason")}}; }
      try {
        await save(kind === "cost" ? "/api/cost-events" : "/api/sales-events", body, "Correction appended; the prior record remains in history.");
        $("ledger-dialog").close(); if (state.selected) await refreshLead();
      } catch (error) { $("ledger-error").textContent = error.message; if (pendingSave.value) $("ledger-dialog").close(); throw error; }
    })); root.append(form);
  } else root.append(el("p", record.successor_id ? "This historical version has a correction. Open the next correction to inspect the current values." : "This legacy record has no retained command payload and cannot be edited here."));
  if (!$("ledger-dialog").open) $("ledger-dialog").showModal();
}
function updateExportCount() { $("export-count").textContent = state.exportReviews.size; $("preview-export").disabled = state.exportReviews.size === 0; }
async function previewExport() {
  const run_id = state.run.run_id, review_ids = [...state.exportReviews];
  const preview = await api("/api/exports/preview", {method: "POST", body: {run_id, review_ids}});
  if (run_id !== state.run?.run_id) return;
  state.preview = {body: preview, run_id, review_ids, export_id: crypto.randomUUID()};
  $("export-ack").checked = false; $("download-export").disabled = true; $("export-error").textContent = "";
  const root = $("export-preview"); root.replaceChildren(el("p", `${preview.rows.length} included · ${preview.excluded.length} excluded`));
  const table = el("table"), head = el("tr"); for (const label of ["Rank", "Business", "Contact", "Offer", "Source"]) head.append(el("th", label)); table.append(head);
  for (const row of preview.rows) { const tr = el("tr"); for (const value of [row.rank_position, row.business, row.target, row.offer, row.source]) tr.append(el("td", value)); table.append(tr); } root.append(table);
  for (const excluded of preview.excluded) root.append(el("p", `Excluded: ${excluded.reasons.map(r => reasonLabels[r] || r).join(" ")}`, "muted"));
  $("export-dialog").showModal();
}
async function downloadExport() {
  const preview = state.preview; if (!preview || !$("export-ack").checked) return;
  try {
    const blob = await api("/api/exports/download", {method: "POST", blob: true, body: {run_id: preview.run_id, review_ids: preview.review_ids,
      export_id: preview.export_id, expected_fingerprint: preview.body.fingerprint}});
    const url = URL.createObjectURL(blob), link = el("a"); link.href = url; link.download = "bizdar-reviewed-leads.csv"; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    $("export-dialog").close(); notice("Reviewed CSV downloaded. Recheck eligibility before reusing an exported copy.");
  } catch (error) { $("export-error").textContent = error.message; $("export-ack").checked = false; $("download-export").disabled = true; }
}
async function monitor() {
  const data = await api("/api/monitor"), root = $("monitor-content"); root.replaceChildren();
  $("operations-capabilities").textContent = "System health";
  const health = el("div", null, "health-grid"); root.append(health);
  if (data.readiness.services_probed) for (const [name, service] of Object.entries(data.readiness.services)) {
    const item = el("div", null, "health-item"); item.append(el("span", {postgres:"Database",search:"Search",model:"Model"}[name] || name), el("strong", service.ready ? "Ready" : "Unavailable", service.ready ? "healthy" : "issue-tag")); health.append(item);
  }
  const gib = value => !Number.isFinite(value) ? "Unknown" : value < 1024 ** 3 ? `${(value / 1024 ** 2).toFixed(1)} MiB` : `${(value / 1024 ** 3).toFixed(1)} GiB`;
  if (data.resources.available) {
    const disk = data.resources.artifact_filesystem, memory = data.resources.host_memory;
    for (const [name, value] of [["Storage free", gib(disk.available_bytes)], ["Memory free", memory.available === false ? "Unknown" : gib(memory.available_bytes)]]) {
      const item = el("div", null, "health-item"); item.append(el("span", name), el("strong", value)); health.append(item);
    }
    if (disk.new_artifact_writes_held) root.append(el("p", "Storage limit reached.", "issue-tag"));
  }
  for (const budget of data.budgets) root.append(el("p", `${budget.requests_remaining.toLocaleString()} requests · ${gib(budget.bytes_remaining)} transfer remaining · resets ${date(budget.window_end)}`, "muted"));
  root.append(el("h3", "Jobs"));
  const groups = new Map();
  for (const job of data.jobs) { if (!groups.has(job.job_type)) groups.set(job.job_type, {}); groups.get(job.job_type)[job.status] = job.count; }
  const table = el("table"), head = el("tr"); for (const label of ["Type", "Pending", "Running", "Finished", "Closed"]) head.append(el("th", label)); table.append(head);
  for (const [type, jobs] of groups) { const row = el("tr"); for (const value of [type.replaceAll("_", " "), jobs.pending || 0, jobs.running || 0, jobs.succeeded || 0, jobs.dead || 0]) row.append(el("td", value)); table.append(row); } root.append(table);
  const history = details(root, "Retry history");
  for (const failure of data.failures) history.append(el("p", `${failure.job_type.replaceAll("_", " ")} · ${failure.kind || "Unknown"} · ${failure.count}`, "muted"));
  if (!data.failures.length) history.append(el("p", "No retries recorded.", "muted"));
}
async function manageCampaigns() {
  const [campaigns, offers] = await Promise.all([api("/api/campaigns"), api("/api/offers")]);
  state.campaigns = campaigns;
  const root = $("campaigns-content"); root.replaceChildren(); $("campaigns-panel").hidden = false;
  const choices = [...new Map(campaigns.map(c => [c.id, c])).values()];
  const campaign = select("report_campaign", [["", "Choose a campaign"], ...choices.map(c => [c.id, c.name])]);
  campaign.id = "report-campaign"; campaign.value = state.run?.id || "";
  const report = el("div"); report.id = "campaign-report";
  const load = async () => {
    const selected = campaign.value; report.replaceChildren(); if (!selected) return;
    const data = await api(`/api/campaigns/${selected}/report`); if (campaign.value !== selected) return;
    report.append(el("h3", data.campaign.name), el("p", `${data.campaign.offer || "No offer"} · quote ${data.campaign.quoted_amount ?? "unknown"} ${data.campaign.currency || ""} · ${data.campaign.delivery_commitment || "No delivery commitment recorded"}`),
      el("small", `As of ${date(data.as_of)} · all recorded history, latest correction versions. Cohorts and payment windows have not been maturity-adjusted.`),
      el("p", `${data.counts.reviews} review records · ${data.counts.attempts} manual attempts · ${data.counts.attempted_businesses} attempted businesses`));
    for (const balance of data.balances) report.append(el("p", `${balance.currency}: paid ${balance.paid} · refunds ${balance.refunded} · net collected ${balance.net_collected} · recorded priced actual costs ${balance.recorded_priced_actual_costs} · cash after those costs ${balance.cash_after_recorded_priced_costs}`));
    for (const cash of data.cash) report.append(el("p", `${cash.currency}: deposits ${cash.deposits ?? "0"} · final payments ${cash.final_payments ?? "0"} · ${cash.paying_businesses} businesses with a positive recorded payment before refunds.`));
    for (const cost of data.costs) report.append(el("p", `${cost.basis} ${cost.cost_type}: ${cost.amount ?? "unpriced"} ${cost.currency || ""} · ${cost.operator_minutes ?? "unrecorded"} minutes · ${cost.unpriced_records} unpriced records`));
    for (const outcome of data.outcomes) report.append(el("span", `${outcome.event_type}: ${outcome.records}`, "metric"));
    const planning = data.offer_planning, capacity = data.review_capacity;
    if (planning) {
      report.append(el("h3", "Declared offer assumptions"), el("p", `Payment schedule: ${planning.assumptions.payment_schedule} · maximum concurrent projects: ${planning.assumptions.maximum_concurrent_projects} · minimum contribution before sales: ${planning.assumptions.minimum_contribution} ${data.campaign.currency}`));
      for (const scenario of planning.scenarios) report.append(el("p", `${scenario.delivery_hours_scenario} delivery-hours scenario: ${scenario.hours} hours · modeled cost/allowance ${scenario.modeled_cost} · modeled contribution before sales ${scenario.modeled_contribution_before_sales} ${data.campaign.currency} · ${scenario.meets_declared_minimum_before_sales ? "meets" : "below"} declared minimum`));
      report.append(el("small", "Operator assumptions only. These scenarios do not predict a purchase or collected cash; sales effort and unrecorded costs remain outside them."));
    }
    if (capacity.declared && capacity.plan) report.append(el("h3", "Declared review capacity"),
      el("p", `${date(capacity.plan?.period_start)} – ${date(capacity.plan?.period_end)} · ${capacity.plan?.sales_hours} sales hours · ${capacity.plan?.delivery_hours} delivery hours · backlog limit ${capacity.plan?.reviewed_backlog_limit}`),
      el("p", `${capacity.pending_reviewed_businesses ?? "unknown"} pending reviewed businesses · ${capacity.recorded_sales_minutes ?? "unknown"} recorded sales minutes · ${capacity.unallocated_effort_records ?? "unknown"} unallocated effort records. ${capacityLabels[capacity.reason] || capacity.reason}`));
    else report.append(el("p", capacityLabels[capacity.reason] || "Review capacity is unavailable.", "muted"));
    report.append(el("p", "Full contribution and delivery capacity remain unknown. Unpriced or unrecorded labor, delivery commitments, taxes and other costs can change the result. Estimates are separate from actual costs; currencies are never converted or combined.", "muted"));
  };
  campaign.addEventListener("change", guarded(load)); root.append(labeled("Campaign report", campaign), report);
  const offerSection = details(root, "Create offer"), offerForm = el("form", null, "form-grid");
  offerForm.append(labeled("Offer label", input("label", "Versioned offer label", true)), labeled("Offer service", select("service", Object.entries(labels))),
    labeled("Quote currency", input("currency", "USD / NPR / …", true)), labeled("Quoted amount", input("amount", "Exact decimal amount", true)),
    labeled("Delivery commitment", input("commitment", "Scope, acceptance and exclusions", true), true));
  const offerFields = planningFields(offerForm, "economics", "Include delivery and cost assumptions", [
    ["hours_low", "Low delivery hours"], ["hours_base", "Base delivery hours"], ["hours_high", "High delivery hours"],
    ["hourly", "Internal hourly cost"], ["third_party", "Third-party costs"], ["allowance", "Refund/rework allowance"],
    ["schedule", "Payment schedule"], ["projects", "Maximum concurrent projects"], ["minimum", "Minimum contribution before sales"]]);
  offerForm.append(el("button", "Save offer version"));
  offerForm.addEventListener("submit", guarded(async event => { event.preventDefault();
    await save("/api/workflow/offer", {schema_version: "1.0", id: crypto.randomUUID(), service: field(offerForm, "service"), label: field(offerForm, "label"),
      currency: field(offerForm, "currency").toUpperCase(), quoted_amount: field(offerForm, "amount"), delivery_commitment: field(offerForm, "commitment"),
      extensions: offerFields.checked ? {"bizdar.offer_economics": {delivery_hours_low: field(offerForm, "hours_low"), delivery_hours_base: field(offerForm, "hours_base"), delivery_hours_high: field(offerForm, "hours_high"),
        internal_hourly_cost: field(offerForm, "hourly"), third_party_cost: field(offerForm, "third_party"), refund_rework_allowance: field(offerForm, "allowance"), payment_schedule: field(offerForm, "schedule"),
        maximum_concurrent_projects: Number(field(offerForm, "projects")), minimum_contribution: field(offerForm, "minimum")}} : {}}, "Offer saved."); await manageCampaigns();
  })); offerSection.append(offerForm);
  const campaignSection = details(root, "Create a campaign"), campaignForm = el("form", null, "form-grid");
  campaignForm.append(labeled("Campaign name", input("name", "Campaign name", true)),
    labeled("Frozen offer version", select("offer", [["", "Choose an offer"], ...offers.map(o => [o.id, `${o.label} · ${o.quoted_amount} ${o.currency}`])])),
    labeled("Campaign channel", select("channel", [["email", "Email"], ["phone", "Phone"], ["website_form", "Website form"], ["social", "Social"], ["in_person", "In person"]])));
  const capacityFields = planningFields(campaignForm, "capacity", "Declare seven-day review capacity", [
    ["start", "Planning start (ISO timestamp with timezone)"], ["end", "Planning end (exactly seven days later)"],
    ["sales_hours", "Available sales hours"], ["delivery_hours", "Available delivery hours"], ["backlog", "Maximum pending reviewed businesses"]]);
  campaignForm.append(el("button", "Save campaign"));
  campaignForm.addEventListener("submit", guarded(async event => { event.preventDefault();
    await save("/api/workflow/campaign", {schema_version: "1.0", id: crypto.randomUUID(), name: field(campaignForm, "name"), offer_id: field(campaignForm, "offer"), channel: field(campaignForm, "channel"),
      extensions: capacityFields.checked ? {"bizdar.campaign_capacity": {period_start: field(campaignForm, "start"), period_end: field(campaignForm, "end"), sales_hours: field(campaignForm, "sales_hours"),
        delivery_hours: field(campaignForm, "delivery_hours"), reviewed_backlog_limit: Number(field(campaignForm, "backlog"))}} : {}}, "Campaign saved."); await manageCampaigns();
  })); campaignSection.append(campaignForm);
  await load(); $("campaigns-panel").scrollIntoView({behavior: "smooth", block: "start"});
}
function planningFields(form, name, label, fields) {
  const include = input(name); include.type = "checkbox";
  const checkbox = el("label", label, "check full"); checkbox.prepend(include);
  const controls = el("div", null, "form-grid full"); controls.hidden = true;
  const inputs = fields.map(([key, title]) => { const node = input(key, title); controls.append(labeled(title, node)); return node; });
  include.addEventListener("change", () => { controls.hidden = !include.checked; for (const node of inputs) node.required = include.checked; });
  form.append(checkbox, controls); return include;
}
$("retry-pending").addEventListener("click", guarded(async () => { await sendPending(); if (state.selected) await refreshLead(); }));
$("refresh-discovery").addEventListener("click", guarded(loadDiscovery));
$("filters").addEventListener("submit", guarded(async event => { event.preventDefault(); await loadLeads(true); }));
$("campaign").addEventListener("change", guarded(async () => { state.exportReviews.clear(); updateExportCount(); state.generation++; state.selected = state.draft = state.review = null; $("detail").replaceChildren(el("p", "Select a business.")); await loadLeads(true); }));
$("next-page").addEventListener("click", guarded(async () => { if (state.next !== null) { state.cursor = state.next; await loadLeads(); } }));
$("first-page").addEventListener("click", guarded(() => loadLeads(true)));
$("preview-export").addEventListener("click", guarded(previewExport)); $("download-export").addEventListener("click", guarded(downloadExport));
$("export-ack").addEventListener("change", () => { $("download-export").disabled = !$("export-ack").checked; });
$("close-export").addEventListener("click", () => $("export-dialog").close()); $("close-source").addEventListener("click", () => $("source-dialog").close());
$("close-ledger").addEventListener("click", () => $("ledger-dialog").close());
$("monitor-button").addEventListener("click", guarded(async () => {setView("system"); await Promise.all([loadDiscovery(), monitor()]);})); $("close-monitor").addEventListener("click", () => { setView("opportunities"); });
$("campaigns-button").addEventListener("click", guarded(async () => {setView("campaigns"); await manageCampaigns();})); $("close-campaigns").addEventListener("click", () => { setView("opportunities"); });
$("opportunities-button").addEventListener("click", () => setView("opportunities"));
$("saved-button").addEventListener("click", () => setView("saved"));
$("prospect-search").addEventListener("input", () => {state.prospectLimit = 25; renderProspects();});
window.addEventListener("popstate", guarded(openWorkspace));
window.setInterval(() => {
  if (!state.csrf || $("workspace").hidden || document.visibilityState !== "visible" || document.querySelector("dialog[open]") || $("discovery-content").contains(document.activeElement)) return;
  guarded(loadDiscovery)();
}, 30000);
(async () => { try { await localSession(); await openWorkspace(); } catch (error) { notice(error.message, true); } })();
