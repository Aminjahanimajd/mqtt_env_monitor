// Run with node --test tests/monitor-browser.cjs. BROWSER_CHANNEL may name an
// installed Chrome or Edge, and PLAYWRIGHT_MODULE may point to playwright-core.
const { before, after, test } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");

const origin = "http://monitor.test";
const assets = path.resolve(__dirname, "../dashboard/static");
let browser;
before(async () => { browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL }); });
after(async () => { await browser?.close(); });

function reading(second, sequence, stream) {
  return {
    received_at: new Date(Date.UTC(2026, 0, 1, 0, 0, second)).toISOString(),
    temperature_c: 20 + second / 10, sequence, stream_id: stream,
  };
}

function overview(history) {
  const latest = history.at(-1);
  return {
    sensor: { state: "fresh", broker_state: "connected", latest, history, stale_after_seconds: 10 },
    qkd: {
      state: "healthy", keys: { stored_key_count: 42, max_key_count: 64 }, key_data_stale: false,
      last_success_at: latest.received_at, last_checked_at: latest.received_at, response_ms: 2,
      last_recovery_seconds: null, low_keys_threshold: 8,
    },
    events: [{ recorded_at: latest.received_at, state: "healthy", recovery_seconds: null, stored_key_count: 42 }],
  };
}

async function monitorPage(t, respond) {
  const page = await browser.newPage({ viewport: { width: 320, height: 750 } });
  t.after(() => page.close());
  await page.route(origin + "/**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/overview") return route.fulfill(respond());
    const filename = url.pathname === "/" ? "index.html" : path.basename(url.pathname);
    const contentType = { ".html": "text/html", ".js": "application/javascript", ".css": "text/css" }[path.extname(filename)];
    if (!contentType) return route.abort();
    return route.fulfill({ path: path.join(assets, filename), contentType });
  });
  return page;
}

test("losing the overview marks cached data and an empty new session clears the old event", async t => {
  const data = overview([reading(1, 1, "first")]);
  let online = true;
  const page = await monitorPage(t, () => online ? { json: data } : { status: 503, body: "Offline" });
  await page.goto(origin);
  await page.waitForFunction(() => document.getElementById("connection").dataset.state === "online");
  assert.match(await page.locator("#event-rows").textContent(), /42 keys available/);
  online = false;
  await page.waitForFunction(() => document.getElementById("connection").dataset.state === "offline");
  assert.equal(await page.locator("#sensor-badge").textContent(), "Unknown");
  assert.equal(await page.locator("#qkd-badge").textContent(), "Unknown");
  assert.equal(await page.locator("#broker-state").textContent(), "MQTT state unknown");
  assert.equal(await page.locator("#key-capacity").getAttribute("data-stale"), "true");
  assert.equal(await page.locator("#key-count").textContent(), "42");
  assert.equal(await page.getByRole("button", { name: "Simulate outage" }).isDisabled(), true);
  online = true;
  data.events = [];
  await page.waitForFunction(() => document.getElementById("connection").dataset.state === "online");
  assert.equal(await page.locator("#sensor-badge").textContent(), "Live");
  assert.equal(await page.locator("#qkd-badge").textContent(), "Healthy");
  assert.equal(await page.locator("#key-capacity").getAttribute("data-stale"), "false");
  assert.equal(await page.locator("#event-rows").textContent(), "Waiting for the first probe.");
});

test("the chart breaks its line on stale intervals, missing sequence numbers and publisher changes", async t => {
  const data = overview([
    reading(1, 1, "a"), reading(4, 2, "a"), reading(14, 3, "a"),
    reading(17, 7, "a"), reading(20, 1, "b"), reading(23, 2, "b"),
  ]);
  const page = await monitorPage(t, () => ({ json: data }));
  await page.addInitScript(() => {
    const ctx = CanvasRenderingContext2D.prototype;
    const { beginPath, moveTo, lineTo, stroke } = ctx;
    let segments = [];
    ctx.beginPath = function () { segments = []; return beginPath.call(this); };
    ctx.moveTo = function (...args) { segments.push("move"); return moveTo.apply(this, args); };
    ctx.lineTo = function (...args) { segments.push("line"); return lineTo.apply(this, args); };
    ctx.stroke = function () {
      if (segments.length > 2) window.temperaturePath = [...segments];
      return stroke.call(this);
    };
  });
  await page.goto(origin);
  await page.waitForFunction(() => document.getElementById("connection").dataset.state === "online");
  assert.deepEqual(await page.evaluate(() => window.temperaturePath), ["move", "line", "move", "move", "move", "line"]);
  assert.match(await page.locator("canvas").getAttribute("aria-label"), /6 readings and 3 gaps/);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});
test("QNE import is local, bounded and exports only aggregates", async t => {
  const page = await monitorPage(t, () => ({json:overview([reading(1,1,"board")])}));
  await page.goto(origin);
  await page.locator("details summary").click();
  const upload = value => page.locator("#qne-file").setInputFiles({
    name:"processed.json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify(value))
  });
  const result = {round_number:1, round_set:"local", round_result:[
    {app_receiver:{fidelity:0.75},app_sender:{private_field:"DO_NOT_EXPORT"}},
    {app_receiver:{fidelity:1}}
  ]};
  await upload(result);
  await page.getByText(/Mean receiver fidelity 0.8750/).waitFor();
  assert.equal(await page.locator("#key-count").textContent(),"42");
  const download = page.waitForEvent("download");
  await page.locator("#qne-save").click();
  const body = require("node:fs").readFileSync(await (await download).path(),"utf8");
  assert.doesNotMatch(body,/DO_NOT_EXPORT|private_field/);
  assert.equal(JSON.parse(body).role_outputs,3);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await upload({...result,round_result:[{app_receiver:{fidelity:1.2}}]});
  await page.getByText(/Choose a QNE/).waitFor();
  assert.equal(await page.locator("#qne-save").isHidden(),true);
});
test("stability window shows fresh samples over all due slots and marks stale checkpoints", async t => {
  const data = overview([reading(1,1,"first")]);
  data.sensor.has_study = true;
  const page = await monitorPage(t, () => ({ json:data }));
  const time = Date.now()/1000;
  await page.route(origin+"/static/observations/receiver.json",route => route.fulfill({ json:{
    planned:8640, due:24, recorded:22, api_ok:21, fresh_connected:19, missed_slots:2,
    updated_epoch:time-200, start_epoch:time-440, end_epoch:time+85960, window_ended:false
  }}));
  await page.goto(origin);
  await page.getByText("Stale checkpoint").waitFor();
  assert.equal(await page.locator("#soak-fresh").textContent(),"19 / 24");
  assert.equal(await page.locator("#soak-missed").textContent(),"2");
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});
