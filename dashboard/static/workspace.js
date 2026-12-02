const byId = (id) => document.getElementById(id);
const upload = byId("upload");
const destination = byId("destination");
const executable = byId("executable");
const preset = byId("permission-mode");
const preview = byId("preview");
const form = byId("file-form");
const maxBytes = 1024 * 1024;
const modeKey = "edge-qkd.view";
// The two modes in each pair grant read access to the same people.
const modePairs = [["0600", "0700"], ["0640", "0750"], ["0644", "0755"]];
let storedModes = new Map();
let permissionsEdited = false;
let editingExisting = false;
let lastFilename = "";
let revision = 0;
let listingRequest = 0;
let change = null;
let applying = false;
let advanced = false;

function showPermissions() {
  byId("permission-settings").hidden = !advanced;
  const override = byId("permission-override");
  override.hidden = advanced || !preset.value;
  override.textContent = preset.value ? "Using " + preset.selectedOptions[0].textContent + "." : "";
}

function view(showAdvanced) {
  advanced = showAdvanced;
  byId("guided").setAttribute("aria-pressed", String(!advanced));
  byId("advanced").setAttribute("aria-pressed", String(advanced));
  byId("advanced-details").hidden = !advanced;
  showPermissions();
}
function savedView() {
  const shared = localStorage.getItem(modeKey);
  if (shared !== null) return shared;
  let legacy = localStorage.getItem("edge-qkd.workspace.view");
  if (legacy === null) {
    const previous = JSON.parse(localStorage.getItem("edge-qkd.workbench.v1"))?.advanced;
    if (typeof previous === "boolean") legacy = previous ? "advanced" : "guided";
  }
  if (legacy) localStorage.setItem(modeKey, legacy);
  return legacy;
}
try { view(savedView() === "advanced"); } catch { view(false); }
window.addEventListener("storage", event => {
  if (event.key === modeKey) view(event.newValue === "advanced");
});
for (const mode of ["guided", "advanced"]) {
  byId(mode).addEventListener("click", () => {
    view(mode === "advanced");
    try { localStorage.setItem(modeKey, mode); } catch { /* Storage is optional. */ }
  });
}

function message(text, error = false) {
  const status = byId("change-status");
  status.dataset.error = String(error);
  status.textContent = text;
}

function invalidate() {
  revision++;
  change = null;
  preview.hidden = true;
  byId("request-preview").disabled = false;
  message("");
}

function inheritPermissions(mode) {
  const oldMode = preset.value;
  const oldExecution = executable.checked;
  const group = modePairs.find(pair => pair.includes(mode));
  preset.value = group && mode !== "0640" && mode !== "0750" ? mode : "";
  executable.checked = Boolean(mode && (parseInt(mode, 8) & 0o111));
  showPermissions();
  return preset.value !== oldMode || executable.checked !== oldExecution;
}

function useDestinationPermissions() {
  if (!permissionsEdited && !editingExisting) return inheritPermissions(storedModes.get(destination.value));
  return false;
}

function editStored(file) {
  invalidate();
  editingExisting = Boolean(file);
  form.reset();
  lastFilename = "";
  permissionsEdited = false;
  upload.setCustomValidity("");
  upload.required = !file;
  upload.disabled = Boolean(file);
  destination.readOnly = Boolean(file);
  destination.value = file?.path || "";
  inheritPermissions(file?.mode);
  byId("change-heading").textContent = file ? "Change file permissions" : "Stage a file";
  byId("path-hint").textContent = file ? "The stored contents will be preserved." : "Include the file name. Use a slash for each folder.";
  byId("upload-field").hidden = Boolean(file);
  byId("reset-draft").hidden = !file;
  (file ? executable : upload).focus();
}

upload.addEventListener("change", () => {
  invalidate();
  const file = upload.files[0];
  if (!destination.value || destination.value === lastFilename) destination.value = file?.name || "";
  lastFilename = file?.name || "";
  useDestinationPermissions();
  const warning = file?.size > maxBytes ? "Choose a file of 1 MiB or less." : "";
  upload.setCustomValidity(warning);
  if (warning) message(warning, true);
});
destination.addEventListener("input", () => {
  invalidate();
  useDestinationPermissions();
});
executable.addEventListener("change", () => {
  invalidate();
  permissionsEdited = true;
  const group = modePairs.find(pair => pair.includes(preset.value));
  if (group) preset.value = group[executable.checked ? 1 : 0];
  showPermissions();
});
preset.addEventListener("change", () => {
  invalidate();
  permissionsEdited = true;
  if (preset.value) executable.checked = modePairs.some(pair => pair[1] === preset.value);
  showPermissions();
});
byId("reset-draft").addEventListener("click", () => editStored(null));
byId("dismiss").addEventListener("click", () => {
  invalidate();
  byId("request-preview").focus();
});

function endpoint(action, params = {}) {
  const query = new URLSearchParams(params).toString();
  return "/api/workspace/" + action + (query ? "?" + query : "");
}

async function request(action, params, method = "GET", body) {
  const response = await fetch(endpoint(action, params), {method, body, cache: "no-store", signal: AbortSignal.timeout(45000)});
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const detail = typeof data.detail === "string" ? data.detail : "Workspace request failed (HTTP " + response.status + ").";
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function pair(list, name, value) {
  const term = document.createElement("dt");
  const description = document.createElement("dd");
  term.textContent = name;
  description.textContent = value;
  list.append(term, description);
}
function bytes(size) {
  return size.toLocaleString() + (size === 1 ? " byte" : " bytes");
}

function metadata(file) {
  const permissions = file.mode ? "mode " + file.mode : "Linux permissions unavailable on this host";
  return bytes(file.size) + " · " + permissions;
}

function showPreview(plan, remove) {
  const titles = {create: "Create file", replace: "Replace file", permissions: "Change permissions", unchanged: "File already matches"};
  const title = byId("preview-title");
  title.textContent = remove ? "Remove file permanently?" : (titles[plan.operation] || "Review file change");
  byId("preview-path").textContent = plan.path;
  const values = byId("preview-values");
  values.replaceChildren();
  if (remove) {
    pair(values, "Stored file", metadata(plan));
  } else {
    if (plan.previous) pair(values, "Current", metadata(plan.previous));
    pair(values, "After change", metadata(plan));
  }
  const versions = byId("preview-versions");
  versions.replaceChildren();
  if (plan.digest) pair(versions, "SHA-256", plan.digest);
  pair(versions, "Expected revision", plan.expected);
  preview.dataset.removal = String(remove);
  byId("apply").textContent = remove ? "Confirm removal" : "Apply change";
  byId("apply").hidden = !remove && plan.operation === "unchanged";
  preview.hidden = false;
  title.tabIndex = -1;
  title.focus();
}

async function requestPreview(params, file, remove = false, canRecheck = true) {
  if (applying) return;
  invalidate();
  const current = revision;
  byId("request-preview").disabled = true;
  message("Checking the stored file…");
  try {
    const plan = await request(remove ? "preview-removal" : "preview", params, "POST", file);
    if (current !== revision) return;
    // The stored file may have appeared after the last listing. Preserve its current permissions.
    if (!remove && !editingExisting && !permissionsEdited && plan.previous?.mode && inheritPermissions(plan.previous.mode)) {
      if (canRecheck) return previewDraft(false);
      message("The stored permissions changed again. Review the current preset and preview again.", true);
      return;
    }
    change = {params, file, plan, remove};
    showPreview(plan, remove);
    message("");
  } catch (error) {
    if (current === revision) message(error.message, true);
  } finally {
    if (current === revision) byId("request-preview").disabled = false;
  }
}

function previewDraft(canRecheck = true) {
  const params = {path: destination.value, executable: executable.checked, existing: editingExisting};
  if (preset.value) params.mode = preset.value;
  return requestPreview(params, editingExisting ? undefined : upload.files[0], false, canRecheck);
}
form.addEventListener("submit", (event) => {
  event.preventDefault();
  previewDraft();
});

function lockApply(locked) {
  applying = locked;
  byId("draft").disabled = locked;
  byId("apply").disabled = locked;
  byId("dismiss").disabled = locked;
  for (const button of byId("files").querySelectorAll("button")) button.disabled = locked;
}
byId("apply").addEventListener("click", async () => {
  if (!change || applying) return;
  const {params, file, plan, remove} = change;
  lockApply(true);
  message(remove ? "Removing file…" : "Applying change…");
  try {
    if (remove) await request("file", {path: plan.path, expected: plan.expected}, "DELETE");
    else await request("apply", {...params, expected: plan.expected, digest: plan.digest}, "PUT", file);
    if (remove && editingExisting && destination.value === plan.path) editStored(null);
    else invalidate();
    message((remove ? "Removed " : "Saved ") + plan.path + ".");
  } catch (error) {
    invalidate();
    const hint = error.status === 409 ? " Review the current file and preview again." : " Check the file list before retrying.";
    message(error.message + hint, true);
  } finally {
    lockApply(false);
    byId("request-preview").focus();
    refresh();
  }
});

function action(label, filename, href, onClick) {
  const element = document.createElement(href ? "a" : "button");
  element.textContent = label;
  element.setAttribute("aria-label", label + " · " + filename);
  if (href) element.href = href;
  else {
    element.type = "button";
    element.disabled = applying;
    element.addEventListener("click", onClick);
  }
  return element;
}

function fileRow(file) {
  const row = document.createElement("li");
  const path = document.createElement("strong");
  path.className = "stored-path";
  path.textContent = file.path;
  const meta = document.createElement("p");
  meta.className = "hint";
  meta.textContent = metadata(file);
  const actions = document.createElement("div");
  actions.className = "actions";
  const download = action("Download", file.path, endpoint("download", {path: file.path}));
  download.download = file.path.split("/").pop();
  actions.append(download);
  if (file.mode) actions.append(action("Change permissions", file.path, null, () => editStored(file)));
  if (/\.json$/i.test(file.path)) {
    actions.append(action("Open in workbench", file.path, "/workbench?" + new URLSearchParams({recipe: file.path})));
  }
  const remove = action("Remove", file.path, null, () => requestPreview({path: file.path}, undefined, true));
  remove.className = "remove";
  actions.append(remove);
  row.append(path, meta, actions);
  return row;
}

async function refresh() {
  const current = ++listingRequest;
  const list = byId("files");
  const status = byId("files-status");
  byId("refresh").disabled = true;
  try {
    const {files} = await request("files");
    if (current !== listingRequest) return;
    storedModes = new Map(files.map(file => [file.path, file.mode]));
    if (!applying && useDestinationPermissions() && (change || byId("request-preview").disabled)) invalidate();
    const rows = files.map(fileRow);
    list.replaceChildren(...rows);
    status.textContent = files.length ? files.length + " of 128 file slots used." : "No files stored yet. Preview a local file to get started.";
  } catch (error) {
    if (current !== listingRequest) return;
    status.textContent = "File list unavailable. " + error.message + (list.childElementCount ? " Showing the last loaded list." : "");
  } finally {
    if (current === listingRequest) byId("refresh").disabled = false;
  }
}
byId("refresh").addEventListener("click", refresh);
refresh();
