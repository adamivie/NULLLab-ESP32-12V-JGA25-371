// Mock robot: serves the real page from web_page.h and emulates the firmware's
// WebSocket behaviour. Every incoming message is validated by the REAL C++
// parser (parse_cli) so page <-> firmware protocol drift is caught.
const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { WebSocketServer } = require("ws");

const header = fs.readFileSync(path.join(__dirname, "../../src/robot/web_page.h"), "utf8");
const html = header.split('R"HTML(')[1].split(')HTML"')[0];
const wifiHtml = fs.readFileSync(path.join(__dirname, "../../src/robot/wifi_page.h"), "utf8").split('R"HTML(')[1].split(')HTML"')[0];

const parser = spawn(path.join(__dirname, "build", "parse_cli"));
const pending = [];
let buf = "";
parser.stdout.on("data", d => {
  buf += d;
  let i;
  while ((i = buf.indexOf("\n")) >= 0) {
    const line = buf.slice(0, i); buf = buf.slice(i + 1);
    const cb = pending.shift(); if (cb) cb(line.split(" "));
  }
});
const parse = text => new Promise(res => { pending.push(res); parser.stdin.write(text.replace(/\n/g, " ") + "\n"); });

// The firmware's own network-name/password check (WifiConfig.cpp via wifi_cli).
const wifiCli = spawn(path.join(__dirname, "build", "wifi_cli"));
const wifiPending = [];
let wifiBuf = "";
wifiCli.stdout.on("data", d => {
  wifiBuf += d;
  let i;
  while ((i = wifiBuf.indexOf("\n")) >= 0) {
    const line = wifiBuf.slice(0, i); wifiBuf = wifiBuf.slice(i + 1);
    const cb = wifiPending.shift(); if (cb) cb(line);
  }
});
const hex = t => Buffer.from(t, "utf8").toString("hex") || "-";
const validateCred = (ssid, pass) => new Promise(res => { wifiPending.push(res); wifiCli.stdin.write(`${hex(ssid)} ${hex(pass)}\n`); });

// Emulates WifiManager + WebControl::addWifiRoutes (same JSON, same rules).
const ROBOT_PW = "makerbot123";
const air = {  // networks "in range": name -> {pass, rssi, auth 0 open / 1 password / 2 enterprise}
  "Quelab": { pass: "labpass123", rssi: -58, a: 1 },
  "OpenShop": { pass: "", rssi: -71, a: 0 },
  "Campus-Secure": { pass: "", rssi: -64, a: 2 },
  '<img src=x onerror="window.__xss=1">': { pass: "whatever1", rssi: -85, a: 1 },
};
const wifi = {
  host: "makerbot", viaAp: true,
  ap: { on: true, ssid: "MakerBot-1A2B", ip: "192.168.4.1", clients: 1 },
  sta: { state: "idle", ssid: "", ip: "", rssi: 0 },
  saved: [], builtin: null,
  test: { state: "none", ssid: "", error: "" },
  scan: { running: false, done: false, nets: [] },
};
const readForm = req => new Promise(res => { let b = ""; req.on("data", d => b += d); req.on("end", () => res(new URLSearchParams(b))); });
const json = (res, code, obj) => { res.statusCode = code; res.setHeader("content-type", "application/json"); res.end(JSON.stringify(obj)); };
function wifiAllowed(form, res) {
  if (robot.state === "armed" || robot.state === "stopping") { json(res, 409, { error: "Disarm the robot first" }); return false; }
  if (!wifi.viaAp && form.get("pw") !== ROBOT_PW) { json(res, 403, { error: "Wrong robot password" }); return false; }
  return true;
}
function saveNet(ssid) { wifi.saved = [ssid, ...wifi.saved.filter(s => s !== ssid)].slice(0, 5); }
async function wifiApi(req, res) {
  const url = req.url.split("?")[0];
  if (url === "/api/wifi" && req.method === "GET") return json(res, 200, wifi);
  if (req.method !== "POST") return false;
  const form = await readForm(req);
  if (url === "/api/wifi/scan") {
    wifi.scan.running = true;
    setTimeout(() => {
      wifi.scan = { running: false, done: true,
        nets: Object.entries(air).sort((x, y) => y[1].rssi - x[1].rssi).map(([s, n]) => ({ s, r: n.rssi, a: n.a, ...(wifi.saved.includes(s) ? { k: 1 } : {}) })) };
    }, 700);
    return json(res, 200, { ok: true });
  }
  if (!wifiAllowed(form, res)) return;
  const ssid = form.get("ssid") || "", pass = form.get("pass") || "";
  if (url === "/api/wifi/join" || url === "/api/wifi/save") {
    const verdict = await validateCred(ssid, pass);
    if (verdict !== "ok") return json(res, 400, { error: verdict });
    if (url === "/api/wifi/save") { saveNet(ssid); return json(res, 200, { ok: true }); }
    wifi.test = { state: "joining", ssid, error: "" };
    wifi.sta = { state: "connecting", ssid, ip: "", rssi: 0 };
    setTimeout(() => {
      const n = air[ssid];
      if (n && n.a !== 2 && n.pass === pass) {
        wifi.sta = { state: "connected", ssid, ip: "10.0.0.57", rssi: n.rssi };
        wifi.test.state = "ok";
        saveNet(ssid);
      } else {
        wifi.sta = { state: "idle", ssid: "", ip: "", rssi: 0 };
        wifi.test = { state: "failed", ssid, error: n ? "Wrong password" : "Network not found (out of range, 5 GHz only, or name misspelled)" };
      }
    }, 900);
    return json(res, 200, { ok: true });
  }
  if (url === "/api/wifi/forget") {
    if (!wifi.saved.includes(ssid)) return json(res, 404, { error: "That network is not saved (one built into the firmware cannot be forgotten here)" });
    wifi.saved = wifi.saved.filter(s => s !== ssid);
    return json(res, 200, { ok: true });
  }
  return false;
}

const robot = { state: "disarmed", lim: 0.5, owner: 0, stick: [0, 0], lastCmd: 0, nextId: 1 };
const log = [];  // {client, text, type}
const clients = new Map();

const server = http.createServer(async (req, res) => {
  if (req.url.startsWith("/api/wifi")) { if ((await wifiApi(req, res)) === false) { res.statusCode = 404; res.end("Not found"); } return; }
  if (req.url === "/wifi") { res.setHeader("content-type", "text/html"); return res.end(wifiHtml); }
  if (req.url === "/mock/via-sta") { wifi.viaAp = false; return res.end("ok"); }       // test hook: page opened over the joined network
  if (req.url === "/mock/state") { res.setHeader("content-type", "application/json"); return res.end(JSON.stringify(wifi)); }
  if (req.url === "/mock/arm") { robot.state = "armed"; return res.end("ok"); }
  if (req.url === "/mock/disarm") { robot.state = "disarmed"; return res.end("ok"); }
  if (req.url === "/log") { res.setHeader("content-type", "application/json"); return res.end(JSON.stringify({ log, robot })); }
  if (req.url === "/reset-log") { log.length = 0; return res.end("ok"); }
  if (req.url === "/force-fault") { robot.state = "fault"; return res.end("ok"); }  // test hook
  res.setHeader("content-type", "text/html"); res.end(html);
});
const wss = new WebSocketServer({ server, path: "/ws" });
wss.on("connection", ws => {
  const id = robot.nextId++;
  clients.set(id, ws);
  if (!robot.owner) robot.owner = id;
  ws.send(JSON.stringify({ hello: id, maxMps: 1.6, names: ["M1 rear-left", "M2 front-left", "M3 rear-right", "M4 front-right"] }));
  ws.on("close", () => { clients.delete(id); if (robot.owner === id) { robot.owner = 0; if (robot.state === "armed") robot.state = "disarmed"; } });
  ws.on("message", async raw => {
    const text = raw.toString();
    const [type, a, b] = await parse(text);
    log.push({ client: id, text, type });
    if (type === "Invalid") return;
    if (type === "Stop") { robot.state = robot.state === "fault" ? "fault" : "disarmed"; return; }
    if (type === "Claim") { if (robot.owner !== id) { robot.owner = id; if (robot.state === "armed") robot.state = "disarmed"; } return; }
    if (robot.owner !== id) return;
    if (type === "Drive") { robot.stick = [+a, +b]; robot.lastCmd = Date.now(); }
    if (type === "SpeedLimit") robot.lim = +a;
    if (type === "Arm") {
      if (+a === 0) { robot.state = "disarmed"; return; }
      if (robot.state === "fault") return ws.send(JSON.stringify({ msg: "Press RESET first" }));
      if (Math.abs(robot.stick[0]) > 0.06 || Math.abs(robot.stick[1]) > 0.06) return ws.send(JSON.stringify({ msg: "Let go of the joystick to arm" }));
      robot.state = "armed";
    }
  });
});
setInterval(() => {
  const link = Date.now() - robot.lastCmd < 500;
  const v = robot.state === "armed" ? robot.stick[1] * robot.lim * 1.6 : 0;
  const t = JSON.stringify({ st: robot.state, fw: robot.state === "fault" ? 2 : -1, link: link ? 1 : 0, lim: robot.lim, own: robot.owner, hw: 1, rssi: -55, ovr: 0, loopUs: 140,
    w: [0, 1, 2, 3].map(() => [v, v * 0.97, v / 1.6]) });
  for (const ws of clients.values()) ws.send(t);
}, 100);
const port = Number(process.env.PORT || 8099);
server.listen(port, () => console.log(`mock robot on http://localhost:${port}`));
module.exports = { server, parser, wifiCli };
