// Run with node --test tests/workbench-browser.cjs. Use a Chromium installation
// from Playwright, or set BROWSER_CHANNEL to an installed chrome/msedge channel.
const { after, before, test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");

const ui = path.join(__dirname, "..", "dashboard", "static");
const origin = "https://workbench.test";
const id = "452388e5-37e5-4eca-90c1-0240cb34481d";
const recipe = {
  name: "Recovery test",
  scenario: "normal",
  pair: "A",
  duration: 12,
  interval: 1,
  threshold: 8,
  temperatures: true,
  recorder_resources: false,
  minimum_messages: 1,
};
let browser;
before(async () => {
  browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL, headless: true });
});
after(async () => {
  await browser?.close();
});

function completedRun(evidence = []) {
  return {
    id,
    state: "completed",
    started: "2026-06-01T00:00:00Z",
    recipe,
    evidence,
    capture_test: { result: "passed", minimum_mqtt_receipts: 1 },
    summary: { observed_probes: 12, expected_probes: 12, mqtt_received: evidence.length, buffered_probes: 0 },
  };
}

async function openWorkbench(t, respond, selected = "", query = "") {
  const page = await browser.newPage();
  t.after(() => page.close());
  if (selected)
    await page.addInitScript((selectedId) => {
      localStorage.setItem("edge-qkd.workbench.v1", JSON.stringify({ selected: selectedId }));
    }, selected);
  await page.route(origin + "/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith("/api/")) return respond(route, url.pathname);
    const filename = url.pathname === "/workbench" ? "workbench.html" : path.basename(url.pathname);
    const type = { ".html": "text/html", ".js": "application/javascript", ".css": "text/css" }[
      path.extname(filename)
    ];
    if (!type) return route.abort();
    return route.fulfill({ contentType: type, body: await fs.readFile(path.join(ui, filename)) });
  });
  await page.goto(origin + "/workbench" + query);
  return page;
}

test("loss of the run list leaves a reachable selected report available", async (t) => {
  const run = completedRun();
  let listOnline = false;
  const page = await openWorkbench(
    t,
    (route, pathname) => {
      if (pathname === "/api/runs") {
        return listOnline
          ? route.fulfill({ json: [run] })
          : route.fulfill({ status: 503, json: { detail: "archive offline" } });
      }
      return route.fulfill({ json: run });
    },
    id,
  );
  await page.waitForFunction(() => document.querySelector("#status").textContent === "Completed", null, {
    timeout: 2200,
  });
  assert.equal(await page.locator("#json").isVisible(), true);
  listOnline = true;
  await page.waitForFunction(() => document.querySelector("#history").options.length > 1);
  assert.doesNotMatch(await page.locator("body").innerText(), /unreachable|reconnecting|list unavailable/i);
});

test("the shared view overrides the legacy choice and keeps the selected run and recipe draft", async (t) => {
  const run = completedRun();
  const page = await openWorkbench(t, (route, pathname) =>
    route.fulfill({ json: pathname === "/api/runs" ? [run] : run }),
  );
  await page.evaluate(
    ({ id, recipe }) => {
      localStorage.setItem(
        "edge-qkd.workbench.v1",
        JSON.stringify({ advanced: true, selected: id, draft: recipe }),
      );
      localStorage.setItem("edge-qkd.view", "unknown");
    },
    { id, recipe },
  );
  await page.reload();
  assert.equal(await page.locator("#advanced").getAttribute("aria-pressed"), "true");
  await page.evaluate(() => localStorage.setItem("edge-qkd.view", "guided"));
  await page.reload();
  assert.equal(await page.locator("#guided").getAttribute("aria-pressed"), "true");
  await page.click("#advanced");
  assert.equal(await page.evaluate(() => localStorage.getItem("edge-qkd.view")), "advanced");
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("edge-qkd.workbench.v1")));
  assert.equal(saved.selected, id);
  assert.deepEqual(saved.draft, recipe);
  await page.click("#guided");
  assert.equal(await page.evaluate(() => localStorage.getItem("edge-qkd.view")), "guided");
});

test("a slow run list does not delay a reachable selected report", async (t) => {
  const run = completedRun();
  let releaseList;
  const delayedList = new Promise((resolve) => {
    releaseList = resolve;
  });
  const page = await openWorkbench(
    t,
    async (route, pathname) => {
      if (pathname !== "/api/runs") return route.fulfill({ json: run });
      await delayedList;
      return route.fulfill({ json: [run] });
    },
    id,
  );
  try {
    await page.waitForFunction(() => document.querySelector("#status").textContent === "Completed", null, {
      timeout: 1800,
    });
  } finally {
    releaseList();
    await page.waitForFunction(() => document.querySelector("#history").options.length > 1);
  }
});

test("a lost successful start response does not consume the next requested run", async (t) => {
  const saved = new Map();
  const attempts = [];
  const page = await openWorkbench(t, (route, pathname) => {
    if (pathname === "/api/runs") return route.fulfill({ json: Array.from(saved.values()) });
    const key = pathname.split("/").pop();
    if (route.request().method() === "PUT") {
      attempts.push(key);
      const run = { ...completedRun(), id: key, recipe: route.request().postDataJSON() };
      saved.set(key, run);
      return attempts.length === 1 ? route.abort("failed") : route.fulfill({ json: run });
    }
    return route.fulfill({ json: saved.get(key) });
  });
  await page.click("#launch");
  await page.waitForFunction(() => document.querySelector("#message").textContent.includes("fetch"));
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#history").options.length > 1);
  await page.click("#launch");
  await page.waitForFunction(() => document.querySelector("#message").textContent.includes("Run saved"));
  assert.equal(attempts.length, 2);
  assert.notEqual(attempts[0], attempts[1]);
});

test("large evidence sets render a bounded page and allow inspection back to the first sample", async (t) => {
  const evidence = Array.from({ length: 1234 }, (_, i) => ({
    kind: "mqtt",
    elapsed_s: i / 1000,
    sequence: i + 1,
    temperature_c: 21,
  }));
  evidence.at(-1).received_elapsed_s = 0.502;
  const run = completedRun(evidence);
  const page = await openWorkbench(
    t,
    (route, pathname) => route.fulfill({ json: pathname === "/api/runs" ? [run] : run }),
    id,
  );
  await page.click("#records summary");
  const rows = page.locator("#observations tr");
  await rows.first().waitFor({ state: "attached" });
  assert.equal(await rows.count(), 100);
  assert.match(await rows.first().innerText(), /Message 1234/);
  assert.equal(await rows.first().locator("td").first().innerText(), "0.50 s");
  for (let i = 0; i < 12; i++) await page.getByRole("button", { name: "Earlier observations" }).click();
  assert.equal(await rows.count(), 34);
  assert.match(await rows.last().innerText(), /Message 1 ·/);
  assert.equal(await page.getByRole("button", { name: "Earlier observations" }).isDisabled(), true);
});

test("a workspace recipe opens a reviewable draft, supports narrow screens and stays edited on refresh", async (t) => {
  const methods = [];
  const file = "lab A/temperature & pressure.json";
  const page = await openWorkbench(
    t,
    (route, pathname) => {
      methods.push(route.request().method());
      if (pathname === "/api/workspace/recipe") {
        assert.equal(new URL(route.request().url()).searchParams.get("path"), file);
        return route.fulfill({ json: { ...recipe, pair: "B", duration: 24 } });
      }
      return route.fulfill({ json: [] });
    },
    "",
    "?" + new URLSearchParams({ recipe: file }),
  );
  await page.waitForFunction(() => document.querySelector("#message").textContent.startsWith("Loaded "));
  assert.equal(await page.locator("#pair").inputValue(), "B");
  assert.equal(new URL(page.url()).searchParams.has("recipe"), false);
  await page.setViewportSize({ width: 320, height: 768 });
  assert.equal(await page.getByRole("link", { name: "Project files" }).getAttribute("href"), "/workspace");
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await page.locator("#custom summary").click();
  await page.selectOption("#duration", "48");
  await page.reload();
  assert.equal(await page.locator("#duration").inputValue(), "48");
  assert.deepEqual([...new Set(methods)], ["GET"]);
});
