// Run with Playwright installed. Reads private local pairing data, never logs it.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const base = process.argv[2] || "https://dispatch-watch.vercel.app";
const cfg = JSON.parse(fs.readFileSync(".dispatch/client.json"));
if (fs.existsSync(".dispatch/phone-key")) cfg.device = fs.readFileSync(".dispatch/phone-key","utf8").trim();
(async () => {
 const browser = await chromium.launch({executablePath:process.env.CHROMIUM});
 try {
 const page = await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
 const errors=[];
 page.on("pageerror", e=>errors.push(e.name));
 page.on("console",m=>{if(m.type()==="error") console.log("Browser error",m.text().split("?")[0].slice(0,100))});
 await page.goto(base);
 await page.locator("#connect").waitFor();
 await page.screenshot({path:".dispatch/intro.png"});
 await page.goto(base+"/?pair=1#"+new URLSearchParams(cfg));
 await page.locator("#pair .primary").click();
 await page.locator("#workspace").waitFor();
 assert(!page.url().includes("#"));
 await page.locator("#state[data-mode=live]").waitFor({timeout:30000});
 console.log("Realtime subscribed");
 const prompt="Muse, check the prod logs and tell me the top error. "+Date.now();
 await page.fill("#prompt",prompt);
 await page.click("#send");
 const card=page.locator(".task").filter({hasText:prompt});
 await card.click();
 await page.locator("#badges .completed").waitFor({timeout:45000});
 assert.match(await page.innerText("#result"),/412x/);
 assert.match(await page.innerText("#events"),/Routed to Muse/);
 assert.match(await page.innerText("#report"),/DB pool exhausted/);
 await page.screenshot({path:".dispatch/detail.png"});
 await page.click("#detail .close");
 for(const width of [320,390,1280]){
  await page.setViewportSize({width,height:844});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:".dispatch/feed-"+width+".png"});
 }
 await page.click('[data-filter="failed"]');
 assert.equal(await page.locator(".task:not(:has(.failed))").count(),0);
 await page.routeWebSocket(/realtime/,ws=>ws.close());
 await page.reload();
 await page.locator("#state[data-mode=poll]").waitFor();
 const second="Check prod logs "+Date.now();
 await page.selectOption("#agent","mock");
 await page.fill("#prompt",second);
 await page.click("#send");
 await page.locator(".task").filter({hasText:second}).locator(".completed").waitFor({timeout:45000});
 assert.deepEqual(errors,[]);
 console.log("Phone dispatch, report, events, filters, responsive widths and polling fallback passed");
 } finally { await browser.close(); }
})().catch(e=>{console.error(e.message.split("\n")[0].split("#url=")[0]);process.exitCode=1});
