// Run with node --test tests/workspace-browser.cjs. BROWSER_CHANNEL can select an installed Chromium browser.
const { before, after, test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");

const ui = path.join(__dirname, "..", "dashboard", "static");
const origin = "https://workspace.test";
let browser;
before(async () => { browser = await chromium.launch({channel: process.env.BROWSER_CHANNEL, headless: true}); });
after(async () => { await browser?.close(); });

async function openWorkspace(t, handle, width = 1150, preferences = {}) {
  const page = await browser.newPage({viewport: {width, height: 900}});
  await page.addInitScript(values => {
    for (const [key, value] of Object.entries(values)) localStorage.setItem(key, value);
  }, preferences);
  t.after(() => page.close());
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  t.after(() => assert.deepEqual(errors, []));
  await page.route(origin + "/**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith("/api/workspace/")) return handle(route, url);
    const file = url.pathname === "/workspace" ? "workspace.html" : path.basename(url.pathname);
    const type = {".html": "text/html", ".js": "application/javascript", ".css": "text/css"}[path.extname(file)];
    if (!type) return route.abort();
    return route.fulfill({contentType: type, body: await fs.readFile(path.join(ui, file))});
  });
  await page.goto(origin + "/workspace");
  return page;
}

function preview(pathname, overrides = {}) {
  return {path: pathname, operation: "create", expected: "missing", digest: "a".repeat(64),
    size: 3, mode: "0640", previous: null, ...overrides};
}

async function waitText(page, selector, text) {
  await page.waitForFunction(([selector, text]) => document.querySelector(selector)?.textContent.includes(text),
    [selector, text], {timeout: 3000});
}

test("upload previews exactly the bytes, destination and permissions applied; JSON hands off to the workbench", async t => {
  const filename = "recipes/run-1.json";
  const data = Buffer.from([0x7b, 0x7d, 0x0a]);
  const plan = preview(filename, {mode: "0750"});
  const calls = [];
  let saved = false;
  const page = await openWorkspace(t, (route, url) => {
    if (url.pathname.endsWith("/files")) return route.fulfill({json: {files: saved ? [plan] : []}});
    calls.push([route.request().method(), Object.fromEntries(url.searchParams), route.request().postDataBuffer()]);
    if (url.pathname.endsWith("/apply")) saved = true;
    return route.fulfill({json: plan});
  });
  await waitText(page, "#files-status", "No files");
  await page.locator("#upload").setInputFiles({name: "run-1.json", mimeType: "application/json", buffer: data});
  assert.equal(await page.locator("#destination").inputValue(), "run-1.json");
  await page.locator("#destination").fill(filename);
  await page.getByLabel("Allow execution").check();
  await page.getByRole("button", {name: "Preview change"}).click();
  await page.locator("#apply").waitFor();
  assert.equal(await page.getByText("SHA-256", {exact: true}).isVisible(), false);
  await page.getByRole("button", {name: "Advanced", exact: true}).click();
  assert.equal(await page.getByText(plan.digest).isVisible(), true);
  await page.locator("#apply").dblclick();
  const recipe = page.getByRole("link", {name: /Open in workbench/});
  await recipe.waitFor();
  const recipeURL = new URL(await recipe.getAttribute("href"), origin);
  assert.equal(recipeURL.pathname, "/workbench");
  assert.equal(recipeURL.searchParams.get("recipe"), filename);
  assert.deepEqual(calls, [
    ["POST", {path: filename, executable: "true", existing: "false"}, data],
    ["PUT", {path: filename, executable: "true", existing: "false", expected: plan.expected, digest: plan.digest}, data]
  ]);
});

test("permission changes use the stored contents, expose stale-preview errors, and fit at 320 pixels", async t => {
  const filename = "sensors/" + "a".repeat(64) + ".py";
  let current = {path: filename, size: 10, mode: "0750"};
  const plan = preview(filename, {operation: "permissions", size: current.size, previous: current, expected: "old-version"});
  const requests = [];
  const page = await openWorkspace(t, (route, url) => {
    if (url.pathname.endsWith("/files")) return route.fulfill({json: {files: [current]}});
    requests.push([Object.fromEntries(url.searchParams), route.request().postDataBuffer()?.length || 0]);
    if (url.pathname.endsWith("/apply")) {
      current = {...current, size: 12};
      return route.fulfill({status: 409, json: {detail: "File changed on disk."}});
    }
    return route.fulfill({json: plan});
  }, 320);
  await page.getByRole("button", {name: /Change permissions/}).click();
  assert.equal(await page.getByLabel("Allow execution").isChecked(), true);
  await page.getByLabel("Allow execution").uncheck();
  await page.getByRole("button", {name: "Preview change"}).click();
  await page.locator("#apply").waitFor();
  assert.match(await page.locator("#preview").innerText(), /0750/);
  assert.match(await page.locator("#preview").innerText(), /0640/);
  await page.getByRole("button", {name: "Advanced", exact: true}).click();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await page.locator("#apply").click();
  await waitText(page, "#change-status", "File changed on disk.");
  assert.equal(await page.locator("#apply").isVisible(), false);
  assert.deepEqual(requests[0], [{path: filename, executable: "false", existing: "true"}, 0]);
  assert.equal(requests[1][0].expected, "old-version");
  assert.equal(requests[1][1], 0);
  const download = await page.getByRole("link", {name: /Download/}).getAttribute("href");
  assert.equal(new URL(download, origin).searchParams.get("path"), filename);
});

test("editing a draft during a slow preview discards the old response", async t => {
  let release;
  const stalled = new Promise(resolve => { release = resolve; });
  let start;
  const started = new Promise(resolve => { start = resolve; });
  t.after(release);
  const page = await openWorkspace(t, async (route, url) => {
    if (url.pathname.endsWith("/files")) return route.fulfill({json: {files: []}});
    if (url.searchParams.get("path") === "first.json") {
      start();
      await stalled;
    }
    return route.fulfill({json: preview(url.searchParams.get("path"))});
  });
  await page.locator("#upload").setInputFiles({name: "first.json", mimeType: "application/json", buffer: Buffer.from("{}\n")});
  await page.getByRole("button", {name: "Preview change"}).click();
  await started;
  await page.locator("#destination").fill("second.json");
  const oldResponse = page.waitForResponse(response => response.url().includes("first.json"));
  release();
  await oldResponse;
  await page.getByRole("button", {name: "Preview change"}).click();
  await waitText(page, "#preview", "second.json");
  assert.doesNotMatch(await page.locator("#preview").innerText(), /first\.json/);
  await page.getByLabel("Allow execution").check();
  assert.equal(await page.locator("#apply").isVisible(), false);
});

test("removal requires a separate confirmation bound to the displayed file revision", async t => {
  const file = {path: "sensors/old.py", size: 12, mode: "0640"};
  const seen = [];
  let version = "first";
  let removed = false;
  const page = await openWorkspace(t, (route, url) => {
    if (url.pathname.endsWith("/files")) return route.fulfill({json: {files: removed ? [] : [file]}});
    seen.push([route.request().method(), url.pathname, Object.fromEntries(url.searchParams)]);
    if (url.pathname.endsWith("/preview-removal")) return route.fulfill({json: {...file, expected: version}});
    if (url.searchParams.get("expected") !== version) return route.fulfill({status: 409, json: {detail: "File changed on disk."}});
    removed = true;
    return route.fulfill({json: {removed: true}});
  });
  const chooseRemoval = page.getByRole("button", {name: /Remove ·/});
  const confirmRemoval = page.getByRole("button", {name: "Confirm removal"});
  await chooseRemoval.click();
  await confirmRemoval.waitFor();
  await page.getByRole("button", {name: "Cancel preview"}).click();
  assert.equal(removed, false);
  assert.equal(seen.length, 1);
  await chooseRemoval.click();
  await confirmRemoval.waitFor();
  version = "second";
  await confirmRemoval.click();
  await waitText(page, "#change-status", "File changed on disk.");
  assert.equal(removed, false);
  await chooseRemoval.click();
  await confirmRemoval.click();
  await waitText(page, "#files-status", "No files");
  assert.equal(seen[2][2].expected, "first");
  assert.deepEqual(seen.at(-1), ["DELETE", "/api/workspace/file", {path: file.path, expected: "second"}]);
  assert.equal(removed, true);
});

test("oversized uploads stay local and a list refresh can recover without losing the draft", async t => {
  let online = false;
  const page = await openWorkspace(t, (route, url) => {
    assert.equal(url.pathname, "/api/workspace/files");
    if (!online) return route.fulfill({status: 503, json: {detail: "Storage offline."}});
    return route.fulfill({json: {files: [{path: "notes.txt", size: 9, mode: null}]}});
  });
  await waitText(page, "#files-status", "Storage offline.");
  await page.locator("#upload").setInputFiles({name: "large.bin", mimeType: "application/octet-stream", buffer: Buffer.alloc(1048577)});
  assert.equal(await page.locator("#upload").evaluate(input => input.checkValidity()), false);
  await page.getByRole("button", {name: "Preview change"}).click();
  await waitText(page, "#change-status", "1 MiB");
  online = true;
  await page.getByRole("button", {name: "Refresh"}).click();
  await waitText(page, "#files", "Linux permissions unavailable");
  assert.equal(await page.locator("#destination").inputValue(), "large.bin");
  assert.equal(await page.getByRole("button", {name: /Change permissions/}).count(), 0);
});

test("guided execution preserves an advanced permission choice after a destination edit", async t => {
  const requests = [];
  const page = await openWorkspace(t, (route, url) => {
    if (url.pathname.endsWith("/files")) return route.fulfill({json: {files: []}});
    const params = Object.fromEntries(url.searchParams);
    requests.push(params);
    return route.fulfill({json: preview(params.path, {mode: params.mode})});
  }, 320, {"edge-qkd.view": "advanced", "edge-qkd.workspace.view": "guided"});
  const preset = page.getByLabel("Linux permission preset");
  await preset.waitFor({timeout: 2000});
  assert.deepEqual(await preset.locator("option").evaluateAll(options => options.map(o => o.value)),
    ["", "0600", "0640", "0644", "0700", "0750", "0755"]);
  await page.locator("#upload").setInputFiles({name: "check.py", mimeType: "text/plain", buffer: Buffer.from("# check")});
  await preset.selectOption("0644");
  await page.click("#request-preview");
  await page.locator("#apply").waitFor();
  await page.click("#guided");
  assert.equal(await preset.isVisible(), false);
  assert.equal(await page.evaluate(() => localStorage.getItem("edge-qkd.view")), "guided");
  await page.locator("#destination").fill("edge/check.py");
  assert.equal(await page.locator("#apply").isVisible(), false);
  await page.getByLabel("Allow execution").check();
  assert.match(await page.locator("#permission-override").innerText(), /0755/);
  await page.click("#request-preview");
  await page.click("#apply");
  await waitText(page, "#change-status", "Saved edge/check.py.");
  assert.equal(requests[0].mode, "0644");
  assert.equal(requests[0].executable, "false");
  assert.equal(requests[1].mode, "0755");
  assert.equal(requests[1].path, "edge/check.py");
  assert.equal(requests[2].mode, "0755");
  assert.equal(requests[2].executable, "true");
  await page.click("#advanced");
  assert.equal(await preset.inputValue(), "0755");
  await preset.selectOption("");
  await page.click("#request-preview");
  await page.locator("#apply").waitFor();
  assert.equal(requests.at(-1).mode, undefined);
  assert.equal(requests.at(-1).executable, "true");
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});

test("existing custom permissions survive both editing and replacing; a legacy view migrates", async t => {
  const saved = {path: "analysis.py", mode: "0700", size: 12};
  const requests = [];
  const page = await openWorkspace(t, (route, url) => {
    if (url.pathname.endsWith("/files")) return route.fulfill({json: {files: [saved]}});
    const params = Object.fromEntries(url.searchParams);
    requests.push(params);
    return route.fulfill({json: preview(params.path, {mode: params.mode, previous: saved})});
  }, 1150, {"edge-qkd.workspace.view": "advanced"});
  const preset = page.getByLabel("Linux permission preset");
  await preset.waitFor({timeout: 2000});
  assert.equal(await page.evaluate(() => localStorage.getItem("edge-qkd.view")), "advanced");
  await page.getByRole("button", {name: /Change permissions/}).click();
  assert.equal(await preset.inputValue(), "0700");
  await page.click("#guided");
  await page.getByLabel("Allow execution").uncheck();
  await page.click("#request-preview");
  await page.locator("#apply").waitFor();
  assert.equal(requests.at(-1).mode, "0600");
  assert.equal(requests.at(-1).existing, "true");
  await page.click("#reset-draft");
  await page.locator("#upload").setInputFiles({name: "analysis.py", mimeType: "text/plain", buffer: Buffer.from("updated")});
  await page.click("#request-preview");
  await page.locator("#apply").waitFor();
  assert.equal(requests.at(-1).mode, "0700");
  assert.equal(requests.at(-1).executable, "true");
  assert.equal(requests.at(-1).existing, "false");
});

test("a replacement stops for review if stored permissions keep changing during preview", async t => {
  const modes = [];
  const page = await openWorkspace(t, (route, url) => {
    if (url.pathname.endsWith("/files")) return route.fulfill({json: {files: []}});
    modes.push(url.searchParams.get("mode"));
    const previous = {size: 5, mode: modes.length === 1 ? "0600" : "0644"};
    return route.fulfill({json: preview("check.py", {operation: "replace", previous})});
  });
  await page.locator("#upload").setInputFiles({name: "check.py", mimeType: "text/plain", buffer: Buffer.from("# test")});
  await page.click("#request-preview");
  await waitText(page, "#change-status", "permissions changed again");
  assert.deepEqual(modes, [null, "0600"]);
  assert.equal(await page.locator("#apply").isVisible(), false);
  assert.match(await page.locator("#permission-override").innerText(), /0644/);
  await page.click("#request-preview");
  await page.locator("#apply").waitFor();
  assert.deepEqual(modes, [null, "0600", "0644"]);
});
