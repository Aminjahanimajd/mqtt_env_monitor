// End-to-end test against the Linux Compose demo. Leaves one completed run in its archive.
const assert = require("node:assert/strict");
const {createHash, randomUUID} = require("node:crypto");
const {test} = require("node:test");
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");

test("stage a Linux file, change its permissions and run its recipe from the browser", async t => {
  const baseURL = process.env.DEMO_URL || "http://127.0.0.1:8000";
  const browser = await chromium.launch({channel: process.env.BROWSER_CHANNEL});
  t.after(() => browser.close());
  const page = await browser.newPage({baseURL});
  const source = Buffer.from(JSON.stringify({name:"Project file continuity check", pair:"B", scenario:"normal",
    duration:12, interval:2, recorder_resources:true}));
  const digest = createHash("sha256").update(source).digest("hex");
  const path = "checks/recipe-" + randomUUID() + ".json";
  const params = {path};
  const saved = page.locator("#files li").filter({hasText:path});
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.goto("/workspace");
  await page.getByRole("button", {name:"Advanced", exact:true}).click();
  await page.locator("#upload").setInputFiles({name:"recipe.json", mimeType:"application/json", buffer:source});
  await page.locator("#destination").fill(path);
  await page.getByLabel("Linux permission preset").selectOption("0600");
  await page.locator("#request-preview").click();
  await page.getByText(digest, {exact:true}).waitFor();
  await page.locator("#apply").click();
  await saved.waitFor();
  try {
    await saved.getByRole("button", {name:/Change permissions/}).click();
    await page.getByRole("button", {name:"Guided", exact:true}).click();
    await page.getByLabel("Allow execution").check();
    await page.locator("#request-preview").click();
    await page.locator("#apply").click();
    await page.waitForFunction(path => [...document.querySelectorAll("#files li")]
      .some(row => row.textContent.includes(path) && row.textContent.includes("0700")), path);
    const bytes = await page.request.get("/api/workspace/download", {params});
    assert.equal(bytes.status(), 200);
    assert.deepEqual(await bytes.body(), source);
    await saved.getByRole("link", {name:/Open in workbench/}).click();
    await page.waitForFunction(() => document.getElementById("name").value === "Project file continuity check");
    assert.equal(await page.locator("#guided").getAttribute("aria-pressed"), "true");
    assert.equal(await page.locator("#interval").inputValue(), "2");
    const start = page.waitForResponse(r => r.request().method() === "PUT" && r.url().includes("/api/runs/"));
    await page.locator("#launch").click();
    const launch = await start;
    assert.equal(launch.status(), 200);
    const {id} = await launch.json();
    await page.waitForFunction(() => document.querySelector("#status").textContent === "Completed", null,
      {timeout:30000});
    const response = await page.request.get("/api/runs/" + id + "/export/json");
    const report = await response.json();
    assert.equal(report.recipe.pair, "B");
    assert.equal(report.summary.observed_probes, 6);
    assert.equal(report.capture_test.result, "passed");
    assert.ok(report.summary.mqtt_received > 0);
    assert.deepEqual(errors, []);
  } finally {
    // Remove only the uniquely named fixture and only while it still contains the bytes this test uploaded.
    const current = await page.request.get("/api/workspace/download", {params});
    if (current.ok() && (await current.body()).equals(source)) {
      await page.goto("/workspace");
      await saved.getByRole("button", {name:/Remove/}).click();
      await page.getByRole("button", {name:"Confirm removal"}).click();
      await saved.waitFor({state:"detached"});
    }
  }
});
