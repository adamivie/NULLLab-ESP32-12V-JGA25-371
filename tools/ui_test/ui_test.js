const { chromium, devices } = require("playwright");
const URL = `http://localhost:${process.env.PORT || 8099}/`;
const SHOTS = process.env.SHOTS_DIR || require("path").join(__dirname, "build");
const sleep = ms => new Promise(r => setTimeout(r, ms));
let failures = 0;
function check(cond, what) { console.log(`${cond ? "PASS" : "FAIL"}  ${what}`); if (!cond) failures++; }
const getLog = async () => (await (await fetch(URL + "log")).json());

(async () => {
  require("fs").mkdirSync(SHOTS, { recursive: true });
  const mock = require("./mock_robot.js");
  await new Promise(r => setTimeout(r, 300));
  const browser = await chromium.launch();
  const phone = await browser.newContext({ ...devices["Pixel 7"], deviceScaleFactor: 1 });
  const a = await phone.newPage();
  const errors = [];
  a.on("pageerror", e => errors.push(e.message));
  a.on("console", m => { if (m.type() === "error") errors.push(m.text()); });

  await a.goto(URL);
  await a.waitForFunction(() => document.getElementById("conn").textContent === "connected");
  await sleep(400);
  check(await a.textContent("#state") === "DISARMED", "shows DISARMED after connect");
  check(await a.isEnabled("#arm"), "ARM enabled for the first (owner) client");
  check(await a.isHidden("#spectator"), "no spectator banner for owner");
  const bars = await a.$$eval("#wheels .wheel", els => els.map(e => e.title));
  check(JSON.stringify(bars) === JSON.stringify(["M2 front-left", "M4 front-right", "M1 rear-left", "M3 rear-right"]),
        `wheel bars laid out as seen from above (${bars})`);

  // Heartbeat rate
  await fetch(URL + "reset-log");
  await sleep(1000);
  let { log } = await getLog();
  const drives = log.filter(l => l.type === "Drive");
  check(drives.length >= 15 && drives.length <= 25, `joystick heartbeat ~20/s (got ${drives.length})`);
  check(log.every(l => l.type !== "Invalid"), "every message accepted by the firmware parser");

  // Joystick geometry: drag up-right, while holding try to arm -> refused
  const box = await a.locator("#stick").boundingBox();
  const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
  await a.mouse.move(cx, cy);
  await a.mouse.down();
  await a.mouse.move(cx + box.width * 0.45, cy - box.height * 0.45, { steps: 5 });
  await sleep(200);
  ({ log } = await getLog());
  const last = log.filter(l => l.type === "Drive").pop().text.split(" ").map(Number);
  check(last[1] > 0.5 && last[2] > 0.5, `drag up-right -> turn>0, throttle>0 (${last.slice(1)})`);
  check(Math.hypot(last[1], last[2]) <= 1.0001, "stick magnitude clamped to 1");
  await a.locator("#arm").dispatchEvent("click");  // click via event: mouse is busy holding the stick
  await sleep(300);
  check((await getLog()).robot.state === "disarmed", "arming refused while stick deflected");
  check((await a.textContent("#toast")).includes("Let go"), "user told why arming was refused");
  await a.mouse.up();
  await sleep(150);
  ({ log } = await getLog());
  const rel = log.filter(l => l.type === "Drive").pop().text;
  check(rel === "D 0.000 0.000", `stick recentres on release (${rel})`);

  // Arm
  await a.click("#arm");
  await sleep(300);
  check((await getLog()).robot.state === "armed", "ARM arms the robot");
  check(await a.textContent("#arm") === "DISARM", "button flips to DISARM");
  check(await a.textContent("#state") === "ARMED", "state pill ARMED");

  // Speed limit slider
  await a.locator("#lim").fill("80");
  await sleep(200);
  check(Math.abs((await getLog()).robot.lim - 0.8) < 1e-6, "speed slider sends limit 0.80");

  // Keyboard
  await a.keyboard.down("ArrowUp");
  await sleep(150);
  ({ log } = await getLog());
  check(log.filter(l => l.type === "Drive").pop().text === "D 0.000 1.000", "ArrowUp = full throttle");
  await a.keyboard.up("ArrowUp");
  await sleep(150);

  // Second device: spectator
  const other = await browser.newContext({ ...devices["iPhone 13"], deviceScaleFactor: 1 });
  const b = await other.newPage();
  b.on("pageerror", e => errors.push("B: " + e.message));
  await b.goto(URL);
  await b.waitForFunction(() => document.getElementById("conn").textContent === "connected");
  await sleep(400);
  check(await b.isVisible("#spectator"), "second device sees 'Another device is driving'");
  check(await b.isDisabled("#arm"), "second device cannot arm");
  await fetch(URL + "reset-log");
  await sleep(300);
  ({ log } = await getLog());
  check(log.filter(l => l.client !== 1).length === 0, "spectator does not stream joystick");

  // Spectator STOP works
  await b.click("#stop");
  await sleep(250);
  check((await getLog()).robot.state === "disarmed", "STOP from spectator stops the robot");

  // Take control
  await b.click("#claim");
  await sleep(400);
  check(await b.isHidden("#spectator") && await a.isVisible("#spectator"), "take control swaps driver");
  check(await b.isEnabled("#arm") && await a.isDisabled("#arm"), "only new driver can arm");

  // Fault display + reset
  await b.click("#arm");
  await sleep(200);
  await fetch(URL + "force-fault");
  await sleep(300);
  check(await b.isVisible("#fault") && (await b.textContent("#faultText")).includes("M3 rear-right"), "fault banner names the stalled wheel");
  check(await b.textContent("#arm") === "RESET", "button becomes RESET during fault");
  await fetch(URL + "reset-log");
  await b.click("#arm");
  await sleep(200);
  ({ log } = await getLog());
  check(log.some(l => l.text === "A 0"), "RESET sends disarm (acknowledge fault)");

  // Page hidden -> gentle stop, then silence. (A joystick message already in
  // flight when the page hides may still arrive, so the heartbeat check only
  // looks at a window that starts after the hide has settled.)
  const before = (await getLog()).log.length;
  await b.evaluate(() => { Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
  await sleep(200);
  ({ log } = await getLog());
  check(log.slice(before).some(l => l.text === "A 0" && l.client === 2), "hiding the page sends a stop");
  await fetch(URL + "reset-log");
  await sleep(400);
  ({ log } = await getLog());
  check(!log.some(l => l.type === "Drive" && l.client === 2), "hidden page stops the heartbeat");

  // Screenshots for a visual check
  await a.screenshot({ path: SHOTS + "/shot_spectator.png" });
  const layoutOk = async (page, label) => {
    const r = await page.evaluate(() => {
      const b = document.getElementById("stick").getBoundingClientRect();
      const side = document.getElementById("stop").getBoundingClientRect();
      return { w: b.width, h: b.height, top: b.top, bottom: b.bottom, left: b.left, right: b.right,
               vw: innerWidth, vh: innerHeight, stopBottom: side.bottom, scrollW: document.documentElement.scrollWidth };
    });
    check(Math.abs(r.w - r.h) < 1 && r.w >= 180, `${label}: joystick is square and usable (${r.w.toFixed(0)}x${r.h.toFixed(0)})`);
    check(r.top >= 0 && r.bottom <= r.vh && r.left >= 0 && r.right <= r.vw, `${label}: joystick fully on screen`);
    check(r.stopBottom <= r.vh, `${label}: STOP button on screen without scrolling`);
    check(r.scrollW <= r.vw, `${label}: no horizontal scroll`);
  };
  await layoutOk(a, "portrait phone");
  const land = await browser.newContext({ viewport: { width: 844, height: 390 }, deviceScaleFactor: 1, hasTouch: true, isMobile: true });
  const c = await land.newPage();
  c.on("pageerror", e => errors.push("C: " + e.message));
  await c.goto(URL);
  await sleep(600);
  await layoutOk(c, "landscape phone");
  await c.screenshot({ path: SHOTS + "/shot_landscape.png" });
  // Driver's view while armed and steering
  await b.evaluate(() => { Object.defineProperty(document, "hidden", { value: false, configurable: true }); });
  await b.click("#arm"); await sleep(300);
  const bb = await b.locator("#stick").boundingBox();
  await b.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2); await b.mouse.down();
  await b.mouse.move(bb.x + bb.width * 0.62, bb.y + bb.height * 0.2, { steps: 4 }); await sleep(400);
  await b.screenshot({ path: SHOTS + "/shot_driving.png" });
  await b.mouse.up();

  // ---- Wi-Fi setup page --------------------------------------------------
  await fetch(URL + "mock/disarm");
  check(await a.getAttribute("#wifiLink", "href") === "/wifi", "driving page links to the Wi-Fi setup page");
  const wctx = await browser.newContext({ ...devices["Pixel 7"], deviceScaleFactor: 1 });
  const w = await wctx.newPage();
  w.on("pageerror", e => errors.push("W: " + e.message));
  w.on("console", m => { if (m.type() === "error" && !/status of 40[0-9]/.test(m.text())) errors.push("W: " + m.text()); });
  w.on("dialog", d => d.accept());
  const wstate = async () => (await (await fetch(URL + "mock/state")).json());
  await w.goto(URL + "wifi");
  await w.waitForSelector("#staBox div");
  check((await w.textContent("#staBox")).includes("Not on any network yet"), "wifi: says the robot is on no network yet");
  check((await w.textContent("#apBox")).includes("MakerBot-1A2B") && (await w.textContent("#apBox")).includes("192.168.4.1"),
        "wifi: shows the robot's own network and address");
  check(await w.isHidden("#robotPwWrap"), "wifi: no robot password needed over the robot's own network");

  await w.click("#scan");
  await w.waitForSelector("#nets li.pick", { timeout: 4000 });
  const names = await w.$$eval("#nets li .name", els => els.map(e => e.textContent));
  check(names[0] === "Quelab" && names.length === 4, `wifi: scan lists networks strongest first (${names.join(", ")})`);
  check(await w.evaluate(() => window.__xss === undefined) && names.includes('<img src=x onerror="window.__xss=1">'),
        "wifi: a network name containing HTML is shown as text, not run");
  check((await w.textContent("#nets li.na")).includes("enterprise"), "wifi: enterprise network marked unsupported");
  await w.click("#nets li.na");
  check(await w.inputValue("#ssid") === "", "wifi: tapping an unsupported network does not select it");

  await w.click("#nets li.pick >> text=Quelab");
  check(await w.inputValue("#ssid") === "Quelab", "wifi: tapping a network fills in its name");
  await w.fill("#pass", "short");
  await w.click("#join");
  await w.waitForFunction(() => document.getElementById("msg").textContent !== "");
  check((await w.textContent("#msg")).includes("at least 8 characters"), "wifi: firmware's password rule shown (too short)");
  check(await w.isEnabled("#join"), "wifi: Join button usable again after a rejected request");

  await w.fill("#pass", "wrongpass1");
  await w.click("#join");
  await w.waitForFunction(() => document.getElementById("joinResult").textContent.includes("Could not join"), null, { timeout: 5000 });
  check((await w.textContent("#joinResult")).includes("Wrong password"), "wifi: wrong password reported");
  check((await wstate()).saved.length === 0, "wifi: a network that failed to join is not saved");

  await w.click("#nets li.pick >> text=Quelab");
  await w.fill("#pass", "labpass123");
  await w.click("#show");
  check(await w.getAttribute("#pass", "type") === "text", "wifi: Show reveals the password");
  await w.click("#join");
  await w.waitForSelector("#joinResult .spin", { timeout: 3000 });
  check((await w.textContent("#joinResult")).includes("Joining Quelab"), "wifi: shows progress while joining");
  await w.waitForSelector("#joinedIp", { timeout: 5000 });
  check(await w.textContent("#joinedIp") === "10.0.0.57", "wifi: shows the robot's new address after joining");
  check(await w.getAttribute("#joinedIp a", "href") === "http://10.0.0.57/", "wifi: address is a tappable link");
  check((await w.textContent("#staIp")) === "10.0.0.57" && (await w.textContent("#staBox")).includes("makerbot.local"),
        "wifi: 'where the robot is' shows network, address and name");
  check(await w.inputValue("#pass") === "", "wifi: password field cleared after joining");
  await w.waitForFunction(() => [...document.querySelectorAll("#saved .name")].some(e => e.textContent === "Quelab"));
  check(true, "wifi: joined network appears under saved networks");
  await w.screenshot({ path: SHOTS + "/shot_wifi_joined.png", fullPage: true });

  await w.fill("#ssid", "HomeNet");
  await w.fill("#pass", "homepass99");
  await w.click("#save");
  await w.waitForFunction(() => document.getElementById("msg").textContent.includes("Saved HomeNet"));
  check(JSON.stringify((await wstate()).saved) === JSON.stringify(["HomeNet", "Quelab"]), "wifi: Save for later stores a network without joining");
  await w.waitForFunction(() => [...document.querySelectorAll("#saved .name")].some(e => e.textContent === "HomeNet"));
  await w.click("#saved li:has-text('HomeNet') button");
  await w.waitForFunction(() => document.getElementById("msg").textContent.includes("Forgot HomeNet"));
  check(JSON.stringify((await wstate()).saved) === JSON.stringify(["Quelab"]), "wifi: Forget removes a saved network");

  // Changes are refused while driving.
  await fetch(URL + "mock/arm");
  await w.fill("#ssid", "OpenShop");
  await w.fill("#pass", "");
  await w.click("#save");
  await w.waitForFunction(() => document.getElementById("msg").textContent !== "");
  check((await w.textContent("#msg")).includes("Disarm the robot first"), "wifi: changes refused while the robot is armed");
  await fetch(URL + "mock/disarm");

  // Over the joined network a robot password is required.
  await fetch(URL + "mock/via-sta");
  await w.waitForSelector("#robotPwWrap:not([hidden])", { timeout: 3000 });
  check(true, "wifi: robot password field shown when not on the robot's own network");
  check((await w.textContent("#joinHint")).includes("moves the robot off Quelab"), "wifi: warns that joining moves the robot off its network");
  await w.fill("#robotPw", "nope");
  await w.click("#save");
  await w.waitForFunction(() => document.getElementById("msg").textContent.includes("Wrong robot password"));
  check(true, "wifi: wrong robot password refused");
  await w.fill("#robotPw", "makerbot123");
  await w.click("#save");
  await w.waitForFunction(() => document.getElementById("msg").textContent.includes("Saved OpenShop"));
  check((await wstate()).saved[0] === "OpenShop", "wifi: correct robot password accepted; open network saved");
  check(await w.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "wifi: no horizontal scroll on a phone");
  await w.screenshot({ path: SHOTS + "/shot_wifi_sta.png", fullPage: true });

  check(errors.length === 0, `no JS errors (${errors.join(" | ")})`);
  await browser.close();
  console.log(failures ? `\n${failures} FAILED` : "\nALL PASSED");
  mock.server.close(); mock.parser.kill(); mock.wifiCli.kill();
  process.exit(failures ? 1 : 0);
})();
