const byId = (id) => document.getElementById(id);
const storageKey = "edge-qkd.workbench.v1";
const modeKey = "edge-qkd.view";
const pageSize = 100;
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" });
function remembered() {
  try {
    return JSON.parse(localStorage.getItem(storageKey)) || {};
  } catch {
    return {};
  }
}
const prefs = remembered();
const phases = {
  link: "Link interruption",
  service: "Service interruption",
  reserve: "Low reserve",
  normal: "Steady operation",
};
const hints = {
  link: "The recorder keeps probing locally while the dashboard loses access to its run evidence.",
  service: "The simulated QKD endpoint returns an error while the monitoring connection stays available.",
  reserve: "The simulated endpoint continues responding with a smaller key reserve.",
  normal: "Observe the sensor stream and QKD service with no scheduled interruption.",
};
const choices = [
  "name",
  "scenario",
  "pair",
  "duration",
  "interval",
  "threshold",
  "temperatures",
  "recorder_resources",
  "minimum_messages",
];
let advanced = prefs.advanced === true,
  selected = prefs.selected || "",
  report = null;
try {
  const mode = localStorage.getItem(modeKey);
  if (mode === "guided" || mode === "advanced") advanced = mode === "advanced";
} catch {
  /* The workbench uses its own preference when shared storage is unavailable. */
}
let requestVersion = 0,
  busy = false,
  liveId = "",
  retry = prefs.retry || null;
let readUnavailable = false,
  lastHistory = 0,
  historyLoading = false;
let lastEvidenceUpdate = "",
  pageEnd = null,
  draftRevision = 0;
function recipe() {
  return {
    name: byId("name").value.trim(),
    scenario: byId("scenario").value,
    pair: byId("pair").value,
    duration: Number(byId("duration").value),
    interval: Number(byId("interval").value),
    threshold: Number(byId("threshold").value),
    temperatures: byId("temperatures").checked,
    recorder_resources: byId("recorder_resources").checked,
    minimum_messages: Number(byId("minimum_messages").value),
  };
}
function save(mode) {
  try {
    localStorage.setItem(storageKey, JSON.stringify({ advanced, selected, draft: recipe(), retry }));
    if (mode) localStorage.setItem(modeKey, mode);
  } catch {
    /* Browser storage may be unavailable. Runs persist on the recorder. */
  }
}
function applyDraft(draft) {
  for (const key of choices) {
    const el = byId(key),
      val = draft?.[key];
    if (val == null) continue;
    if (el.type === "checkbox") el.checked = val === true;
    else if (el.tagName !== "SELECT" || [...el.options].some((o) => o.value === String(val))) el.value = val;
  }
}
applyDraft(prefs.draft);
function setup() {
  const draft = recipe();
  byId("expert").hidden = !advanced;
  byId("advanced-assertion").hidden = !advanced;
  byId("guided").setAttribute("aria-pressed", String(!advanced));
  byId("advanced").setAttribute("aria-pressed", String(advanced));
  byId("scenario-hint").textContent = hints[draft.scenario];
  byId("draft-info").textContent = "Pair " + draft.pair + " · " + draft.duration + " s";
  const changes = [];
  if (draft.interval !== 1) changes.push("probe every " + draft.interval + " s");
  if (draft.threshold !== 8) changes.push("low below " + draft.threshold + " keys");
  if (draft.minimum_messages !== 1) changes.push("require " + draft.minimum_messages + " MQTT receipts");
  byId("overrides").hidden = advanced || !changes.length;
  byId("overrides").textContent = "Advanced settings · " + changes.join(" · ");
  byId("launch").disabled = busy || Boolean(liveId);
  byId("launch").textContent = liveId ? "Recorder in use" : "Start run";
  if (!selected) byId("mid-phase").textContent = phases[draft.scenario];
}
for (const key of choices)
  byId(key).addEventListener("input", () => {
    draftRevision++;
    setup();
    save();
  });
for (const mode of ["guided", "advanced"])
  byId(mode).addEventListener("click", () => {
    if (mode === "guided" && advanced) {
      for (const key of ["interval", "threshold", "minimum_messages"]) {
        if (!byId(key).reportValidity()) return;
      }
    }
    advanced = mode === "advanced";
    paint();
    save(mode);
  });
byId("recipe").addEventListener(
  "invalid",
  (event) => {
    const disclosure = event.target.closest("details");
    if (disclosure) disclosure.open = true;
  },
  true,
);
function message(text) {
  byId("message").textContent = text;
}
async function loadProjectRecipe() {
  const url = new URL(location.href);
  const file = url.searchParams.get("recipe");
  if (!file) return;
  const revision = draftRevision;
  try {
    const validated = await api("/api/workspace/recipe?" + new URLSearchParams({ path: file }));
    if (revision !== draftRevision) {
      message("The draft changed while loading the project file. Your edits have been kept.");
    } else {
      applyDraft(validated);
      setup();
      save();
      message("Loaded " + file + ". Review the settings before starting the run.");
    }
    url.searchParams.delete("recipe");
    window.history.replaceState(window.history.state, "", url);
  } catch (error) {
    message("Could not load the project recipe. " + error.message);
  }
}
byId("recipe-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  const revision = ++draftRevision;
  try {
    if (file.size > 4 * 1024 * 1024) throw new Error("Choose a JSON file smaller than 4 MiB.");
    const input = JSON.parse(await file.text());
    const candidate = input?.recipe ?? input;
    if (!candidate || typeof candidate !== "object" || !Object.keys(candidate).length) {
      throw new Error("Choose a JSON object with experiment settings.");
    }
    const validated = await api("/api/recipes/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(candidate),
    });
    if (revision !== draftRevision) return;
    applyDraft(validated);
    setup();
    save();
    message("Loaded " + file.name + ". Review the settings and start the run when ready.");
  } catch (error) {
    message(error instanceof SyntaxError ? "The selected file contains invalid JSON." : error.message);
  } finally {
    event.target.value = "";
  }
});
byId("save-recipe").addEventListener("click", async () => {
  try {
    const draft = await api("/api/recipes/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(recipe()),
    });
    const url = URL.createObjectURL(new Blob([JSON.stringify(draft, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "edge-test-recipe.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    message(error.message);
  }
});
async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout(6000), ...options });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    let detail = typeof body.detail === "string" ? body.detail : "Request failed (" + response.status + ").";
    if (Array.isArray(body.detail))
      detail = body.detail.map((item) => item.loc.slice(1).join(".") + " · " + item.msg).join(" ");
    const err = new Error(detail);
    err.status = response.status;
    throw err;
  }
  return response.json();
}
function setStatus(text, warn = false) {
  if (byId("status").textContent !== text) byId("status").textContent = text;
  byId("status").dataset.warn = String(warn);
}
function describe(row) {
  if (row.kind === "probe") {
    const status = row.http_status === null ? "No HTTP response" : "HTTP " + row.http_status;
    return [
      status,
      row.stored_keys === null ? "" : row.stored_keys + " keys",
      row.response_ms + " ms",
      row.observation_path === "local_buffer" ? "Buffered locally" : "",
      advanced && Number.isFinite(row.recorder_memory_bytes)
        ? (row.recorder_memory_bytes / 1048576).toFixed(1) + " MiB recorder memory"
        : "",
      advanced && Number.isFinite(row.recorder_cpu_usec)
        ? (row.recorder_cpu_usec / 1000000).toFixed(3) + " s cumulative recorder CPU"
        : "",
    ]
      .filter(Boolean)
      .join(" · ");
  }
  if (row.kind === "mqtt")
    return [
      row.sequence === null ? "Unnumbered" : "Message " + row.sequence,
      row.temperature_c === null ? "" : row.temperature_c + " °C",
    ]
      .filter(Boolean)
      .join(" · ");
  return row.reason;
}
function finding(r) {
  const s = r.summary,
    statements = [];
  if (s.buffered_probes)
    statements.push(s.buffered_probes + " QKD probe(s) were recorded during the monitoring interruption.");
  if (s.service_errors) statements.push(s.service_errors + " QKD probe(s) returned an HTTP error.");
  if (s.low_reserve)
    statements.push(s.low_reserve + " observation(s) fell below the selected key threshold.");
  if (s.unknown_probes) statements.push(s.unknown_probes + " probe(s) had no usable status response.");
  if (!statements.length && s.observed_probes)
    statements.push("All recorded QKD checks returned an available reserve.");
  if (r.state !== "running" && s.observed_probes < s.expected_probes)
    statements.push("The planned probe series is incomplete.");
  if (s.local_mqtt_overflow)
    statements.push(s.local_mqtt_overflow + " MQTT readings exceeded the local buffer.");
  if (s.mqtt_missing_within_observed_sequences)
    statements.push(
      s.mqtt_missing_within_observed_sequences +
        " publisher sequence number(s) were missing between received messages.",
    );
  if (r.state !== "running" && !s.mqtt_received)
    statements.push("No sensor messages were observed during this run.");
  return statements.join(" ") || "Waiting for the first observation.";
}
function showEvidencePage() {
  if (!report || !byId("records").open) return;
  const entries = report.evidence;
  const end = Math.min(pageEnd ?? entries.length, entries.length);
  const first = Math.max(0, end - pageSize);
  byId("page-range").textContent = end
    ? "Records " + (first + 1) + "–" + end + " of " + entries.length
    : "No recorded observations yet.";
  byId("page-controls").hidden = entries.length <= pageSize;
  byId("earlier").disabled = first === 0;
  byId("later").disabled = end === entries.length;
  const rows = entries
    .slice(first, end)
    .reverse()
    .map((entry) => {
      const row = document.createElement("tr");
      const elapsed = entry.kind === "mqtt" ? (entry.received_elapsed_s ?? entry.elapsed_s) : entry.elapsed_s;
      for (const value of [elapsed.toFixed(2) + " s", entry.kind, describe(entry)])
        row.insertCell().textContent = value;
      return row;
    });
  byId("observations").replaceChildren(...rows);
}
byId("earlier").addEventListener("click", () => {
  pageEnd = Math.max(0, (pageEnd ?? report.evidence.length) - pageSize);
  showEvidencePage();
});
byId("later").addEventListener("click", () => {
  const next = pageEnd + pageSize;
  pageEnd = next >= report.evidence.length ? null : next;
  showEvidencePage();
});
function paint() {
  const r = report;
  byId("actions").hidden = !r || readUnavailable;
  byId("records").hidden = !r;
  byId("test-result").hidden = !r;
  if (r) {
    byId("test-result").textContent =
      "Capture test " +
      r.capture_test.result +
      " · requires a full probe series and at least " +
      r.capture_test.minimum_mqtt_receipts +
      " MQTT receipt(s). Optical fibre health is unmeasured.";
    const options = r.recipe,
      s = r.summary;
    byId("active-title").textContent =
      options.name +
      " · Pair " +
      options.pair +
      " · " +
      options.duration +
      " s · every " +
      options.interval +
      " s · low below " +
      options.threshold +
      " keys";
    byId("probes").textContent = s.observed_probes + " / " + s.expected_probes;
    byId("mqtt").textContent = s.mqtt_received;
    byId("buffered").textContent = s.buffered_probes;
    byId("mid-phase").textContent = phases[options.scenario];
    const probes = r.evidence.filter((e) => e.kind === "probe");
    [...document.querySelectorAll(".trace div")].forEach((el, i) => {
      const seen = probes.filter(
        (p) => Math.min(2, Math.floor((3 * p.scheduled_s) / options.duration)) === i,
      );
      el.className = seen.some((p) => p.observation_path === "local_buffer")
        ? "buffer"
        : seen.length
          ? "seen"
          : "";
      el.dataset.detail = seen.length + (seen.length === 1 ? " probe" : " probes");
    });
    byId("trace-note").textContent =
      "Each phase spans " + options.duration / 3 + " s · coloured segments contain recorded probes";
    byId("finding").textContent = finding(r);
    for (const fmt of ["json", "csv"]) byId(fmt).href = "/api/runs/" + r.id + "/export/" + fmt;
    for (const id of ["mark", "cancel"]) {
      byId(id).hidden = r.state !== "running";
      byId(id).disabled = busy;
    }
    showEvidencePage();
    setStatus(
      r.state.charAt(0).toUpperCase() + r.state.slice(1),
      ["cancelled", "interrupted"].includes(r.state),
    );
  } else {
    byId("active-title").textContent = selected
      ? "Retrieving recorded evidence…"
      : "Start a run or open a saved experiment.";
    for (const id of ["probes", "mqtt", "buffered"]) byId(id).textContent = "—";
    document.querySelectorAll(".trace div").forEach((el) => {
      el.className = "";
      delete el.dataset.detail;
    });
    byId("mid-phase").textContent = phases[recipe().scenario];
    byId("trace-note").textContent = "Planned phases · equal observation windows";
    byId("finding").textContent = "The recorder captures status responses and numbered sensor readings.";
    setStatus(selected ? "Loading" : "Ready");
  }
  if (readUnavailable) {
    setStatus("Link unavailable", true);
    byId("finding").textContent = lastEvidenceUpdate
      ? "Run evidence is unreachable. Last retrieved " + lastEvidenceUpdate + ". Reconnecting automatically."
      : "Waiting for the first evidence update. Reconnecting automatically.";
  }
  setup();
}
byId("records").addEventListener("toggle", showEvidencePage);
function select(id) {
  selected = id;
  byId("history").value = id;
  report = null;
  lastEvidenceUpdate = "";
  pageEnd = null;
  readUnavailable = false;
  requestVersion++;
  save();
  paint();
}
async function read() {
  if (!selected) return;
  const id = selected,
    version = ++requestVersion;
  try {
    const data = await api("/api/runs/" + id);
    if (version !== requestVersion) return;
    report = data;
    lastEvidenceUpdate = dateTime.format(new Date());
    readUnavailable = false;
    if (data.state === "running") liveId = id;
    else if (liveId === id) {
      liveId = "";
      lastHistory = 0;
    }
  } catch (err) {
    if (version !== requestVersion) return;
    if (err.status === 404) {
      select("");
      message("The selected run is no longer available.");
      return;
    }
    readUnavailable = true;
  }
  paint();
}
async function history() {
  const runs = await api("/api/runs"),
    box = byId("history");
  liveId = runs.find((r) => r.state === "running")?.id || "";
  if (!busy && retry && runs.some((run) => run.id === retry.id)) {
    const acceptedId = retry.id;
    retry = null;
    if (!selected) select(acceptedId);
    save();
    message("The recorder confirmed the earlier start request. Its run is available in Saved experiments.");
  }
  box.replaceChildren(new Option("Choose a run", ""));
  runs.forEach((r) =>
    box.add(new Option(dateTime.format(new Date(r.started)) + " · " + r.recipe.name + " · " + r.state, r.id)),
  );
  if (selected && !runs.some((r) => r.id === selected)) box.add(new Option("Selected run", selected));
  box.value = selected;
  setup();
}
byId("history").addEventListener("change", (e) => {
  select(e.target.value);
  read();
});
byId("recipe").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (busy || liveId) return;
  const config = recipe();
  if (!config.name) {
    byId("custom").open = true;
    byId("name").focus();
    message("Give the run a name.");
    return;
  }
  if (!retry || JSON.stringify(retry.recipe) !== JSON.stringify(config))
    retry = { id: crypto.randomUUID(), recipe: config };
  save();
  busy = true;
  setup();
  message("Starting recorder…");
  try {
    const r = await api("/api/runs/" + retry.id, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    });
    retry = null;
    liveId = r.state === "running" ? r.id : "";
    select(r.id);
    message("Run saved. You can close this page while recording.");
    lastHistory = 0;
    await read();
  } catch (err) {
    message(err.message);
    if (err.status && err.status < 500) retry = null;
  } finally {
    busy = false;
    save();
    setup();
  }
});
for (const action of ["mark", "cancel"])
  byId(action).addEventListener("click", async () => {
    if (busy || !selected) return;
    busy = true;
    paint();
    try {
      await api("/api/runs/" + selected + "/" + action, { method: "POST" });
      message(
        action === "mark"
          ? "Snapshot saved with the latest sensor observation and probe reference."
          : "Run cancelled. Collected evidence is available.",
      );
      await read();
    } catch (err) {
      message(err.message);
    } finally {
      busy = false;
      paint();
    }
  });
async function refreshHistory() {
  historyLoading = true;
  try {
    await history();
    lastHistory = Date.now();
    byId("archive-status").textContent = "";
    if (!selected && liveId) select(liveId);
  } catch {
    const warning = "Run list unavailable. Retrying…";
    if (byId("archive-status").textContent !== warning) byId("archive-status").textContent = warning;
  } finally {
    historyLoading = false;
  }
}
async function poll() {
  try {
    if (!historyLoading && Date.now() - lastHistory > 5000) void refreshHistory();
    if (selected && (!report || report.state === "running" || readUnavailable)) await read();
  } finally {
    window.setTimeout(poll, 1000);
  }
}
setup();
paint();
loadProjectRecipe();
poll();
