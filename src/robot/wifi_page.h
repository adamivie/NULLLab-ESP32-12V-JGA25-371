#pragma once
// The Wi-Fi setup page served at http://<robot>/wifi . Self-contained (the
// robot's own network has no internet). API: see WebControl::addWifiRoutes().

static const char kWifiHtml[] = R"HTML(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#101418">
<title>MakerBot Wi-Fi</title>
<style>
:root{--bg:#101418;--panel:#1a2027;--line:#2a323c;--text:#e8edf2;--dim:#8a96a3;--blue:#3d7bff;
--green:#2fbf71;--amber:#f2a516;--red:#e5484d}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--bg);color:var(--text);font:15px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
body{padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)}
header{display:flex;gap:8px;align-items:center;padding:10px 16px;border-bottom:1px solid var(--line)}
header h1{font-size:16px;margin:0 auto 0 0;font-weight:650}
a{color:#9dbcff}
main{max-width:560px;margin:0 auto;padding:16px;display:flex;flex-direction:column;gap:14px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px}
h2{font-size:14px;margin:0 0 10px;color:var(--dim);font-weight:600;text-transform:uppercase;letter-spacing:.05em}
.addr{font-size:26px;font-weight:700;word-break:break-all;margin:4px 0}
.addr a{color:var(--text);text-decoration:none;border-bottom:2px solid var(--green)}
.ok{color:var(--green)}.warn{color:var(--amber)}.bad{color:var(--red)}.dim{color:var(--dim)}
.small{font-size:13px;color:var(--dim)}
button{font:inherit;color:var(--text);background:#232b34;border:1px solid var(--line);border-radius:10px;
padding:10px 14px;cursor:pointer;touch-action:manipulation}
button:active{filter:brightness(1.3)}button:disabled{opacity:.45;cursor:default}
button.primary{background:var(--blue);border-color:#6e9bff;color:#fff;font-weight:650}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.row>button{flex:1;min-width:130px}
ul{list-style:none;margin:0;padding:0}
li{display:flex;align-items:center;gap:10px;padding:10px 4px;border-top:1px solid var(--line);min-width:0}
li:first-child{border-top:0}
li .name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
li.pick{cursor:pointer}li.pick:active{background:#222a33}li.na{opacity:.5;cursor:default}
.tag{font-size:11px;padding:1px 7px;border-radius:99px;border:1px solid var(--line);color:var(--dim);white-space:nowrap}
.tag.k{border-color:var(--green);color:var(--green)}
.bars{display:inline-flex;gap:2px;align-items:flex-end;height:14px}
.bars i{width:4px;background:#3a4450;border-radius:1px}.bars i.on{background:var(--text)}
label{display:block;font-size:13px;color:var(--dim);margin:10px 0 4px}
input[type=text],input[type=password]{width:100%;height:42px;font:inherit;color:var(--text);background:#0c0f12;
border:1px solid var(--line);border-radius:8px;padding:0 10px}
input:focus{outline:2px solid var(--blue);border-color:transparent}
.pw{position:relative}.pw input{padding-right:64px}
.pw button{position:absolute;right:4px;top:4px;height:34px;padding:0 10px;font-size:13px}
#msg{min-height:1.4em}
#msg.ok{color:var(--green)}#msg.bad{color:var(--red)}
.spin{display:inline-block;width:14px;height:14px;border:2px solid var(--dim);border-top-color:transparent;border-radius:50%;
animation:s 0.8s linear infinite;vertical-align:-2px;margin-right:6px}
@keyframes s{to{transform:rotate(360deg)}}
[hidden]{display:none!important}
#lost{background:#3a2c0c;border:1px solid var(--amber);border-radius:10px;padding:10px 12px}
</style>
</head>
<body>
<header><h1>MakerBot Wi-Fi</h1><a href="/">← Drive</a></header>
<main>
  <div id="lost" hidden>Lost contact with the robot. Retrying… If your phone switched networks, reconnect it to the robot's
    network or to the network the robot joined.</div>

  <section class="card" id="now">
    <h2>Where the robot is</h2>
    <div id="staBox"></div>
    <div id="apBox" class="small" style="margin-top:10px"></div>
  </section>

  <section class="card" id="joinResult" hidden></section>

  <section class="card">
    <h2>Add a network</h2>
    <div class="row"><button id="scan">Scan for networks</button></div>
    <ul id="nets" style="margin-top:8px"></ul>
    <form id="form" autocomplete="off">
      <label for="ssid">Network name</label>
      <input type="text" id="ssid" maxlength="32" autocapitalize="off" autocorrect="off" spellcheck="false" required>
      <label for="pass">Password <span class="dim">(leave empty for an open network)</span></label>
      <div class="pw"><input type="password" id="pass" maxlength="64" autocapitalize="off" autocorrect="off" spellcheck="false">
        <button type="button" id="show">Show</button></div>
      <div id="robotPwWrap" hidden>
        <label for="robotPw">Robot password <span class="dim">(you are not on the robot's own network)</span></label>
        <input type="password" id="robotPw" maxlength="64">
      </div>
      <div class="row" style="margin-top:14px">
        <button type="submit" class="primary" id="join">Join now</button>
        <button type="button" id="save">Save for later</button>
      </div>
      <div class="small" id="joinHint" style="margin-top:8px"></div>
      <div id="msg" style="margin-top:8px"></div>
    </form>
    <div class="small" style="margin-top:10px">2.4 GHz networks only. Networks that need a sign-in web page, or a
      username as well as a password (WPA-Enterprise), do not work with the robot.</div>
  </section>

  <section class="card">
    <h2>Saved networks</h2>
    <ul id="saved"></ul>
    <div class="small" style="margin-top:8px">The robot joins the strongest saved network it can see.</div>
  </section>
</main>
<script>
"use strict";
const $ = id => document.getElementById(id);
let st = null, failures = 0, lastTestShown = "";

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (k === "class") e.className = v; else e.setAttribute(k, v); }
  for (const k of kids) e.append(k);
  return e;
}
function bars(rssi) {
  const n = rssi >= -55 ? 4 : rssi >= -67 ? 3 : rssi >= -78 ? 2 : 1;
  const b = el("span", { class: "bars", title: rssi + " dBm" });
  for (let i = 0; i < 4; i++) { const x = el("i"); x.style.height = (4 + i * 3) + "px"; if (i < n) x.className = "on"; b.append(x); }
  return b;
}
function link(ip) { const a = el("a", { href: "http://" + ip + "/" }, ip); return a; }

async function post(path, fields) {
  const body = new URLSearchParams(fields);
  if (st && !st.viaAp) body.set("pw", $("robotPw").value);
  const r = await fetch(path, { method: "POST", body });
  let j = {};
  try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
  return j;
}
function say(text, cls) { const m = $("msg"); m.textContent = text; m.className = cls || ""; }

function render() {
  const s = st;
  // Where the robot is
  const box = $("staBox"); box.replaceChildren();
  if (s.sta.state === "connected") {
    box.append(el("div", {}, "Joined ", el("b", {}, s.sta.ssid), " ", bars(s.sta.rssi)));
    box.append(el("div", { class: "addr", id: "staIp" }, link(s.sta.ip)));
    box.append(el("div", { class: "small" }, "Also try http://" + s.host + ".local — on that network, open either address to drive."));
  } else if (s.sta.state === "connecting") {
    box.append(el("div", {}, el("span", { class: "spin" }), "Joining ", el("b", {}, s.sta.ssid), "…"));
  } else {
    box.append(el("div", { class: "warn" }, s.saved.length || s.builtin ? "Not on any network right now (none of the saved ones is in range)." : "Not on any network yet. Add one below."));
  }
  $("apBox").replaceChildren(s.ap.on
    ? el("span", {}, "Robot's own network ", el("b", {}, s.ap.ssid), " is on at ", link(s.ap.ip),
         s.sta.state === "connected" ? " — it switches off 2 minutes after the last device leaves (and comes back for 3 minutes after every power-on)." : ".")
    : el("span", {}, "Robot's own network is off (it comes back for 3 minutes after every power-on, and whenever the robot is not on a network)."));

  // Result of "Join now"
  const t = s.test, jr = $("joinResult");
  if (t.state === "joining") {
    jr.hidden = false;
    jr.replaceChildren(el("div", {}, el("span", { class: "spin" }), "Joining ", el("b", {}, t.ssid), "… your phone may drop off the robot's network for a few seconds while it changes channel."));
  } else if (t.state === "ok" && s.sta.state === "connected" && s.sta.ssid === t.ssid) {
    jr.hidden = false;
    jr.replaceChildren(
      el("div", { class: "ok" }, "✓ Joined ", el("b", {}, t.ssid), " and saved it."),
      el("div", { class: "small", style: "margin-top:8px" }, "Robot's address on that network:"),
      el("div", { class: "addr", id: "joinedIp" }, link(s.sta.ip)),
      el("div", { class: "small" }, "Switch your phone to " + t.ssid + ", then open that address (bookmark it). The robot remembers this network and joins it by itself from now on."));
  } else if (t.state === "failed") {
    jr.hidden = false;
    jr.replaceChildren(el("div", { class: "bad" }, "✗ Could not join ", el("b", {}, t.ssid), ": " + t.error));
  } else jr.hidden = true;
  const key = t.state + t.ssid;
  if (key !== lastTestShown) { if (t.state === "failed" || t.state === "ok") $("join").disabled = false; lastTestShown = key; }

  // Scan results
  $("scan").disabled = s.scan.running;
  $("scan").replaceChildren(...(s.scan.running ? [el("span", { class: "spin" }), "Scanning…"] : ["Scan for networks"]));
  const nets = $("nets"); nets.replaceChildren();
  if (s.scan.done && !s.scan.running && !s.scan.nets.length) nets.append(el("li", { class: "dim" }, "No networks found."));
  for (const n of s.scan.nets) {
    const ent = n.a === 2;
    const li = el("li", { class: ent ? "na" : "pick" }, bars(n.r), el("span", { class: "name" }, n.s));
    if (n.k) li.append(el("span", { class: "tag k" }, "saved"));
    li.append(el("span", { class: "tag" }, ent ? "enterprise – not supported" : n.a === 0 ? "open" : "🔒"));
    if (!ent) li.addEventListener("click", () => { $("ssid").value = n.s; $("pass").value = ""; say(""); if (n.a === 0) $("join").focus(); else $("pass").focus(); });
    nets.append(li);
  }

  // Saved networks
  const sv = $("saved"); sv.replaceChildren();
  if (!s.saved.length && !s.builtin) sv.append(el("li", { class: "dim" }, "None yet."));
  for (const name of s.saved) {
    const b = el("button", {}, "Forget");
    b.addEventListener("click", async () => {
      if (!confirm("Forget " + name + "?")) return;
      try { await post("/api/wifi/forget", { ssid: name }); say("Forgot " + name + ".", "ok"); poll(); } catch (e) { say(e.message, "bad"); }
    });
    sv.append(el("li", {}, el("span", { class: "name" }, name), b));
  }
  if (s.builtin) sv.append(el("li", {}, el("span", { class: "name" }, s.builtin), el("span", { class: "tag" }, "built into the firmware")));

  // Form
  $("robotPwWrap").hidden = s.viaAp;
  $("joinHint").textContent = s.viaAp ? ""
    : s.sta.state === "connected" ? "Join now moves the robot off " + s.sta.ssid + ". If it cannot join, it comes back to a saved network." : "";
}

async function poll() {
  try {
    const r = await fetch("/api/wifi", { cache: "no-store" });
    if (!r.ok) throw new Error();
    st = await r.json();
    failures = 0; $("lost").hidden = true;
    render();
  } catch (e) {
    if (++failures >= 3) $("lost").hidden = false;
  }
}

$("scan").addEventListener("click", async () => {
  try { await post("/api/wifi/scan", {}); if (st) { st.scan.running = true; render(); } } catch (e) { say(e.message, "bad"); }
});
$("show").addEventListener("click", () => {
  const p = $("pass"); p.type = p.type === "password" ? "text" : "password"; $("show").textContent = p.type === "password" ? "Show" : "Hide";
});
$("form").addEventListener("submit", async ev => {
  ev.preventDefault();
  say("");
  $("join").disabled = true;
  try {
    await post("/api/wifi/join", { ssid: $("ssid").value, pass: $("pass").value });
    $("pass").value = "";
    poll();
  } catch (e) { say(e.message, "bad"); $("join").disabled = false; }
});
$("save").addEventListener("click", async () => {
  say("");
  if (!$("form").reportValidity()) return;
  try {
    await post("/api/wifi/save", { ssid: $("ssid").value, pass: $("pass").value });
    say("Saved " + $("ssid").value + ". The robot will join it when it is in range.", "ok");
    $("pass").value = "";
    poll();
  } catch (e) { say(e.message, "bad"); }
});

poll();
setInterval(() => { if (!document.hidden) poll(); }, 1000);
</script>
</body>
</html>
)HTML";
