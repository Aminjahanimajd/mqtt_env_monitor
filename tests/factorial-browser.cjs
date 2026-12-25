// Validate a deployed, already verified report. This test never starts a trial.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const base = process.env.PHOQUS_MONITOR;
test("deployed six-policy experiment and evidence downloads", {skip: !base}, async () => {
  const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(base);
    const link = page.locator("#factorial-link");
    await link.waitFor({state:"visible", timeout:12000});
    await link.click();
    await page.locator("#alarms output").first().waitFor();
    assert.equal(await page.locator("#alarms output").count(), 6);
    const response = await page.request.get(new URL("summary.csv",page.url()).href);
    assert.equal(response.status(),200);
    const [names,...lines] = (await response.text()).trim().split(/\r?\n/);
    const field = names.split(",");
    assert.equal(lines.length,6);
    const compare = async (id,key,max) => {
      const col = field.indexOf(key);
      assert.ok(col>=0);
      assert.deepEqual(await page.locator("#"+id+" output").allTextContents(),
        lines.map(line => line.split(",")[col]+" / "+max));
    };
    await compare("ordinary","ordinary_acked",780);
    for(const width of [375,1280]){
      await page.setViewportSize({width,height:900});
      for(const deadline of ["100","8000","2000"]){
        await page.selectOption("#deadline",deadline);
        await compare("alarms","alarm_"+deadline+"ms",180);
      }
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    }
    for (const href of await page.locator("footer a").evaluateAll(links=>links.map(x=>x.href))) {
      const csv = await page.request.get(href);
      assert.equal(csv.status(),200);
      assert.ok((await csv.text()).includes(","));
    }
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
});
