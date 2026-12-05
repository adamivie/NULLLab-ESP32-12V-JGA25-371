#include "wifi_manager.h"

#include <ESPmDNS.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_mac.h>
#include <esp_wifi.h>
#include <string.h>

#include "net_log.h"
#include "robot_config.h"

#if __has_include("wifi_secrets.h")
#include "wifi_secrets.h"
#endif

namespace {
constexpr uint32_t kAttemptTimeoutMs = 15000;  // per try at joining a network
constexpr uint32_t kRescanPeriodMs = 30000;    // while not joined to any network
constexpr uint32_t kScanTimeoutMs = 15000;     // a scan normally takes 2-4 s
constexpr uint32_t kApCheckPeriodMs = 500;
constexpr const char* kPrefsNamespace = "wifi";
constexpr const char* kPrefsKey = "list";

// The robot's own network normally uses 192.168.4.x; if the network it
// joined uses that range too, its own network moves to 192.168.71.x.
const IPAddress kApIpDefault(192, 168, 4, 1);
const IPAddress kApIpAlternate(192, 168, 71, 1);
const IPAddress kApMask(255, 255, 255, 0);

bool sameSubnet(const IPAddress& a, const IPAddress& b, const IPAddress& mask) {
  for (int i = 0; i < 4; ++i)
    if ((a[i] & mask[i]) != (b[i] & mask[i])) return false;
  return true;
}

uint8_t authKind(wifi_auth_mode_t mode) {
  switch (mode) {
    case WIFI_AUTH_OPEN:
    case WIFI_AUTH_OWE:
      return 0;
    case WIFI_AUTH_ENTERPRISE:
    case WIFI_AUTH_WPA3_ENT_192:
    case WIFI_AUTH_WPA3_ENTERPRISE:
    case WIFI_AUTH_WPA2_WPA3_ENTERPRISE:
    case WIFI_AUTH_WPA_ENTERPRISE:
      return 2;
    default:
      return 1;
  }
}

#if defined(WIFI_STA_SSID) && defined(WIFI_STA_PASSWORD)
constexpr bool kHasBuiltinNetwork = true;
#else
constexpr bool kHasBuiltinNetwork = false;
#endif

const char* staName(int s) {
  static const char* const names[] = {"idle", "connecting", "connected"};
  return s >= 0 && s < 3 ? names[s] : "idle";
}

void appendEscaped(String& out, const char* s) {
  char buf[kWifiSsidMax * 6 + 1];
  if (jsonEscape(s, buf, sizeof(buf))) out += buf;
}
}  // namespace

void WifiManager::begin() {
  mutex_ = xSemaphoreCreateMutex();
  loadSaved();

  WiFi.persistent(false);       // credentials live in our own list, not the driver's
  WiFi.setAutoReconnect(false);  // loop() decides when and where to reconnect
  WiFi.setHostname(config::kHostname);
  WiFi.onEvent(
      [this](arduino_event_id_t, arduino_event_info_t info) {
        const uint8_t reason = info.wifi_sta_disconnected.reason;
        if (reason != WIFI_REASON_ASSOC_LEAVE) disconnectReason_ = reason ? reason : 1;  // ignore our own disconnects
      },
      ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  // Radio power save makes the robot answer only around Wi-Fi beacons, which
  // adds up to ~100 ms to every command. Switch it off, and again after every
  // connection, because the setting does not always survive one.
  WiFi.onEvent([](arduino_event_id_t) { esp_wifi_set_ps(WIFI_PS_NONE); }, ARDUINO_EVENT_WIFI_STA_GOT_IP);
  WiFi.mode(WIFI_AP_STA);
  WiFi.setSleep(false);
  esp_wifi_set_ps(WIFI_PS_NONE);
  startAp();

  lock();
  const int saved = saved_.count();
  unlock();
#if defined(WIFI_STA_SSID) && defined(WIFI_STA_PASSWORD)
  Log.printf("[wifi] %d saved network(s), plus \"%s\" from wifi_secrets.h\n", saved, WIFI_STA_SSID);
#else
  Log.printf("[wifi] %d saved network(s)%s\n", saved, saved ? "" : " - add one at http://192.168.4.1/wifi");
#endif
  if (MDNS.begin(config::kHostname)) MDNS.addService("http", "tcp", 80);
  nextScanMs_ = 0;  // look for a known network straight away
}

// --- Saved networks ----------------------------------------------------------

void WifiManager::loadSaved() {
  Preferences prefs;
  if (!prefs.begin(kPrefsNamespace, true)) return;  // nothing saved yet
  WifiNetworkList::Blob blob;
  const size_t n = prefs.getBytesLength(kPrefsKey);
  if (n == sizeof(blob) && prefs.getBytes(kPrefsKey, &blob, sizeof(blob)) == sizeof(blob)) {
    if (!saved_.fromBlob(&blob, sizeof(blob))) Log.println("[wifi] !! saved network list is damaged - ignoring it");
  } else if (n != 0) {
    Log.println("[wifi] !! saved network list has an unknown format - ignoring it");
  }
  prefs.end();
}

void WifiManager::persistSaved() {
  lock();
  if (!savedDirty_) {
    unlock();
    return;
  }
  WifiNetworkList::Blob blob;
  saved_.toBlob(blob);
  savedDirty_ = false;
  unlock();
  Preferences prefs;
  if (prefs.begin(kPrefsNamespace, false)) {
    if (prefs.putBytes(kPrefsKey, &blob, sizeof(blob)) != sizeof(blob)) Log.println("[wifi] !! could not save the network list");
    prefs.end();
  }
}

int WifiManager::knownNetworks(WifiCredential* out) const {
  int n = 0;
  for (int i = 0; i < saved_.count() && n < kMaxKnown; ++i) out[n++] = saved_.at(i);
#if defined(WIFI_STA_SSID) && defined(WIFI_STA_PASSWORD)
  if (n < kMaxKnown && validateWifiCredential(WIFI_STA_SSID, WIFI_STA_PASSWORD) == WifiCredError::Ok) {
    out[n] = WifiCredential();
    strncpy(out[n].ssid, WIFI_STA_SSID, kWifiSsidMax);
    strncpy(out[n].pass, WIFI_STA_PASSWORD, kWifiPassMax);
    ++n;
  }
#endif
  return n;
}

// --- Requests from the web page ----------------------------------------------

void WifiManager::requestScan() {
  lock();
  scanRequested_ = true;
  unlock();
}

WifiCredError WifiManager::requestJoin(const char* ssid, const char* pass) {
  const WifiCredError e = validateWifiCredential(ssid, pass);
  if (e != WifiCredError::Ok) return e;
  lock();
  joinCred_ = WifiCredential();
  strncpy(joinCred_.ssid, ssid, kWifiSsidMax);
  if (pass != nullptr) strncpy(joinCred_.pass, pass, kWifiPassMax);
  joinRequested_ = true;
  test_ = Test::Joining;
  strncpy(testSsid_, ssid, kWifiSsidMax);
  testError_[0] = '\0';
  unlock();
  return WifiCredError::Ok;
}

WifiCredError WifiManager::save(const char* ssid, const char* pass) {
  lock();
  const WifiCredError e = saved_.add(ssid, pass);
  if (e == WifiCredError::Ok) savedDirty_ = true;
  unlock();
  return e;
}

bool WifiManager::forget(const char* ssid) {
  lock();
  const bool removed = saved_.remove(ssid);
  if (removed) savedDirty_ = true;
  unlock();
  return removed;
}

bool WifiManager::isApAddress(const IPAddress& localIp) const {
  lock();
  const bool on = apOn_;
  const IPAddress ip = apIp_;
  unlock();
  return on && localIp == ip;
}

String WifiManager::statusJson(bool viaAp) {
  String out;
  out.reserve(1800);
  lock();
  out += "{\"host\":\"";
  out += config::kHostname;
  out += "\",\"viaAp\":";
  out += viaAp ? "true" : "false";
  out += ",\"ap\":{\"on\":";
  out += apOn_ ? "true" : "false";
  out += ",\"ssid\":\"";
  appendEscaped(out, apSsid_);
  out += "\",\"ip\":\"";
  out += apIp_.toString();
  out += "\",\"clients\":";
  out += apStations_;
  out += "},\"sta\":{\"state\":\"";
  out += staName(static_cast<int>(sta_));
  out += "\",\"ssid\":\"";
  appendEscaped(out, sta_ == Sta::Idle ? "" : staSsid_);
  out += "\",\"ip\":\"";
  if (sta_ == Sta::Connected) out += staIp_.toString();
  out += "\",\"rssi\":";
  out += sta_ == Sta::Connected ? staRssi_ : 0;
  out += "},\"saved\":[";
  for (int i = 0; i < saved_.count(); ++i) {
    out += i ? ",\"" : "\"";
    appendEscaped(out, saved_.at(i).ssid);
    out += "\"";
  }
  out += "],\"builtin\":";
#if defined(WIFI_STA_SSID) && defined(WIFI_STA_PASSWORD)
  out += "\"";
  appendEscaped(out, WIFI_STA_SSID);
  out += "\"";
#else
  out += "null";
#endif
  static const char* const testNames[] = {"none", "joining", "ok", "failed"};
  out += ",\"test\":{\"state\":\"";
  out += testNames[static_cast<int>(test_)];
  out += "\",\"ssid\":\"";
  appendEscaped(out, testSsid_);
  out += "\",\"error\":\"";
  appendEscaped(out, testError_);
  out += "\"},\"scan\":{\"running\":";
  out += scanRunning_ || scanRequested_ ? "true" : "false";
  out += ",\"done\":";
  out += scanDoneOnce_ ? "true" : "false";
  out += ",\"nets\":[";
  for (int i = 0; i < seenCount_; ++i) {
    out += i ? ",{\"s\":\"" : "{\"s\":\"";
    appendEscaped(out, seen_[i].ssid);
    out += "\",\"r\":";
    out += seen_[i].rssi;
    out += ",\"a\":";
    out += seen_[i].auth;
    out += saved_.find(seen_[i].ssid) >= 0 ? ",\"k\":1}" : "}";
  }
  out += "]}}";
  unlock();
  return out;
}

// --- The state machine (loop task only) --------------------------------------

void WifiManager::loop(uint32_t nowMs) {
  persistSaved();

  lock();
  const bool join = joinRequested_;
  WifiCredential joinCred = joinCred_;
  joinRequested_ = false;
  userScan_ = scanRequested_;  // cleared when the scan starts
  const bool haveKnown = saved_.count() > 0 || kHasBuiltinNetwork;
  const bool firstScan = !scanDoneOnce_;
  unlock();

  if (join) {
    if (scanRunning_) {  // drop any scan in progress; the join takes priority
      esp_wifi_scan_stop();
      WiFi.scanDelete();
      lock();
      scanRunning_ = false;
      unlock();
    }
    candidateCount_ = candidateIndex_ = 0;
    current_ = joinCred;
    currentIsTest_ = true;
    retriedCurrent_ = false;
    Log.printf("[wifi] setup page: joining \"%s\"\n", current_.ssid);
    connectTo(current_, nowMs);
  }

  if (scanRunning_) {
    const int16_t n = WiFi.scanComplete();
    if (n >= 0 || n == WIFI_SCAN_FAILED || nowMs - attemptStartMs_ > kScanTimeoutMs) finishScan(nowMs);
  } else if (sta_ != Sta::Connecting) {
    // Automatic scans hop channels, which briefly interrupts the robot's own
    // network: only do them while nobody is using it (or right after boot).
    const bool autoScan = sta_ == Sta::Idle && haveKnown && static_cast<int32_t>(nowMs - nextScanMs_) >= 0 &&
                          (apStations_ == 0 || firstScan);
    if (userScan_ || autoScan) startScan(nowMs);
  }

  if (sta_ == Sta::Connecting) {
    if (WiFi.status() == WL_CONNECTED) {
      onJoined(nowMs);
    } else {
      const uint8_t reason = disconnectReason_.exchange(0);
      if (reason != 0) {
        Log.printf("[wifi] \"%s\": %s (reason %u)\n", current_.ssid, wifiFailureText(classifyWifiDisconnect(reason)),
                   static_cast<unsigned>(reason));
        onAttemptFailed(classifyWifiDisconnect(reason), nowMs);
      } else if (nowMs - attemptStartMs_ > kAttemptTimeoutMs) {
        Log.printf("[wifi] \"%s\": no answer\n", current_.ssid);
        onAttemptFailed(WifiFailure::Other, nowMs);
      }
    }
  } else if (sta_ == Sta::Connected && !WiFi.isConnected()) {
    Log.printf("[wifi] lost \"%s\" - reconnecting\n", current_.ssid);
    lostAtMs_ = nowMs;
    candidateCount_ = candidateIndex_ = 0;  // if this fails, scan for any known network
    currentIsTest_ = false;
    retriedCurrent_ = false;
    connectTo(current_, nowMs);
  }

  if (nowMs - lastApCheckMs_ >= kApCheckPeriodMs) {
    lastApCheckMs_ = nowMs;
    updateAp(nowMs);
  }
}

void WifiManager::startScan(uint32_t nowMs) {
  userScan_ = false;
  // async, skip hidden networks; ~120 ms per channel
  const int16_t r = WiFi.scanNetworks(true, false, false, 120);
  const bool started = r != WIFI_SCAN_FAILED;
  if (!started) {
    Log.println("[wifi] scan failed to start");
    nextScanMs_ = nowMs + kRescanPeriodMs;
  }
  attemptStartMs_ = nowMs;
  lock();
  scanRequested_ = false;
  scanRunning_ = started;
  unlock();
}

void WifiManager::finishScan(uint32_t nowMs) {
  const int16_t n = WiFi.scanComplete();
  Seen found[kMaxSeen];
  int count = 0;
  for (int16_t i = 0; i < n; ++i) {
    const String ssid = WiFi.SSID(i);
    if (ssid.length() == 0 || ssid.length() > kWifiSsidMax) continue;
    const int rssi = WiFi.RSSI(i);
    int at = -1;
    for (int j = 0; j < count; ++j)
      if (strcmp(found[j].ssid, ssid.c_str()) == 0) at = j;
    if (at >= 0) {  // same name from several access points: keep the strongest
      if (rssi > found[at].rssi) found[at].rssi = static_cast<int8_t>(rssi);
      continue;
    }
    if (count == kMaxSeen) {  // full: replace the weakest if this one is stronger
      int weakest = 0;
      for (int j = 1; j < count; ++j)
        if (found[j].rssi < found[weakest].rssi) weakest = j;
      if (rssi <= found[weakest].rssi) continue;
      at = weakest;
    } else {
      at = count++;
    }
    memset(found[at].ssid, 0, sizeof(found[at].ssid));
    memcpy(found[at].ssid, ssid.c_str(), ssid.length());
    found[at].rssi = static_cast<int8_t>(rssi);
    found[at].auth = authKind(WiFi.encryptionType(i));
  }
  WiFi.scanDelete();
  // Strongest first.
  for (int i = 1; i < count; ++i)
    for (int j = i; j > 0 && found[j].rssi > found[j - 1].rssi; --j) {
      const Seen t = found[j];
      found[j] = found[j - 1];
      found[j - 1] = t;
    }

  lock();
  memcpy(seen_, found, sizeof(Seen) * count);
  seenCount_ = count;
  scanRunning_ = false;
  scanDoneOnce_ = true;
  unlock();
  Log.printf("[wifi] scan: %d network(s)\n", count);

  if (sta_ != Sta::Idle) return;  // joined already (a scan the page asked for)
  lock();
  candidateCount_ = knownNetworks(candidates_);
  unlock();
  WifiSeen seenList[kMaxSeen];
  for (int i = 0; i < count; ++i) seenList[i] = WifiSeen{found[i].ssid, found[i].rssi};
  candidateCount_ = planWifiAttempts(candidates_, candidateCount_, seenList, count, candidateOrder_);
  candidateIndex_ = 0;
  tryNextCandidate(nowMs);
}

void WifiManager::connectTo(const WifiCredential& c, uint32_t nowMs) {
  WiFi.disconnect(false, false);  // leave the current network or attempt first
  disconnectReason_ = 0;
  WiFi.begin(c.ssid, c.pass[0] ? c.pass : nullptr);
  attemptStartMs_ = nowMs;
  lock();
  sta_ = Sta::Connecting;
  strncpy(staSsid_, c.ssid, kWifiSsidMax);
  unlock();
  Log.printf("[wifi] joining \"%s\"\n", c.ssid);
}

void WifiManager::tryNextCandidate(uint32_t nowMs) {
  if (candidateIndex_ < candidateCount_) {
    current_ = candidates_[candidateOrder_[candidateIndex_++]];
    currentIsTest_ = false;
    retriedCurrent_ = false;
    connectTo(current_, nowMs);
    return;
  }
  WiFi.disconnect(false, false);
  lock();
  sta_ = Sta::Idle;
  unlock();
  nextScanMs_ = nowMs + kRescanPeriodMs;
  if (candidateCount_ > 0) Log.printf("[wifi] no known network reachable - trying again in %u s\n", static_cast<unsigned>(kRescanPeriodMs / 1000));
}

void WifiManager::onAttemptFailed(WifiFailure why, uint32_t nowMs) {
  // One more try, unless the network is simply not there: a weak signal can
  // make a correct password time out once.
  if (!retriedCurrent_ && why != WifiFailure::NotFound) {
    retriedCurrent_ = true;
    connectTo(current_, nowMs);
    return;
  }
  if (currentIsTest_) {
    currentIsTest_ = false;
    lock();
    test_ = Test::Failed;
    strncpy(testError_, wifiFailureText(why), sizeof(testError_) - 1);
    unlock();
    // Go back to the known networks (immediately if nobody is on the setup network).
    candidateCount_ = candidateIndex_ = 0;
    WiFi.disconnect(false, false);
    lock();
    sta_ = Sta::Idle;
    unlock();
    nextScanMs_ = nowMs;
    return;
  }
  tryNextCandidate(nowMs);
}

void WifiManager::onJoined(uint32_t nowMs) {
  const IPAddress ip = WiFi.localIP();
  const int rssi = WiFi.RSSI();
  esp_wifi_set_ps(WIFI_PS_NONE);
  lock();
  sta_ = Sta::Connected;
  staIp_ = ip;
  staRssi_ = rssi;
  strncpy(staSsid_, current_.ssid, kWifiSsidMax);
  if (currentIsTest_) {
    test_ = Test::Ok;
    if (saved_.add(current_.ssid, current_.pass) == WifiCredError::Ok) savedDirty_ = true;
  }
  const bool apClash = apOn_ && sameSubnet(ip, apIp_, kApMask);
  unlock();
  currentIsTest_ = false;
  candidateCount_ = candidateIndex_ = 0;
  Log.printf("[wifi] joined \"%s\" (%d dBm) in %u ms -> open http://%s or http://%s.local\n", current_.ssid, rssi,
             static_cast<unsigned>(nowMs - attemptStartMs_), ip.toString().c_str(), config::kHostname);
  Log.printf("[log] telnet %s for this log; update with: pio run -e robot_ota -t upload\n", ip.toString().c_str());
  if (apClash) {
    Log.println("[wifi] this network uses 192.168.4.x - moving the robot's own network to 192.168.71.1");
    stopAp();
    startAp();
  }
}

// --- The robot's own network ---------------------------------------------------

void WifiManager::updateAp(uint32_t nowMs) {
  const int stations = apOn_ ? WiFi.softAPgetStationNum() : 0;
  if (stations > 0) lastApStationMs_ = nowMs;
  const bool connected = sta_ == Sta::Connected;
  const ApPolicyInput in{connected, currentIsTest_, nowMs, stations, nowMs - lastApStationMs_};
  const bool want = apShouldRun(in);
  lock();
  apStations_ = stations;
  if (connected) staRssi_ = WiFi.RSSI();
  unlock();
  if (want && !apOn_) startAp();
  if (!want && apOn_) {
    Log.println("[wifi] nobody on the robot's own network - switching it off (it returns after a restart or if the connection is lost)");
    stopAp();
  }
}

void WifiManager::startAp() {
  uint8_t mac[6] = {};
  esp_read_mac(mac, ESP_MAC_WIFI_SOFTAP);
  char ssid[33];
  snprintf(ssid, sizeof(ssid), "%s%02X%02X", config::kApSsidPrefix, mac[4], mac[5]);
  const IPAddress ip =
      sta_ == Sta::Connected && sameSubnet(WiFi.localIP(), kApIpDefault, kApMask) ? kApIpAlternate : kApIpDefault;
  // While joined to a network the radio stays on that network's channel, so
  // the robot's own network moves there too.
  if (!WiFi.softAP(ssid, config::kApPassword, config::kApChannel)) {
    Log.println("[wifi] !! failed to start the robot's own network (password must be 8-63 characters)");
    return;
  }
  WiFi.softAPConfig(ip, ip, kApMask);
  WiFi.softAPsetHostname(config::kHostname);
  lock();
  apOn_ = true;
  strncpy(apSsid_, ssid, sizeof(apSsid_) - 1);
  apIp_ = ip;
  unlock();
  Log.printf("[wifi] robot network \"%s\", password \"%s\" -> open http://%s (Wi-Fi setup: http://%s/wifi)\n", ssid,
             config::kApPassword, ip.toString().c_str(), ip.toString().c_str());
}

void WifiManager::stopAp() {
  WiFi.softAPdisconnect(true);  // AP off, station side keeps running
  lock();
  apOn_ = false;
  apStations_ = 0;
  unlock();
}
