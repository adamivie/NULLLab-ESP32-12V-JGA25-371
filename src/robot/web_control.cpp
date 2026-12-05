#include "web_control.h"

#include <ArduinoOTA.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WiFi.h>

#include "ControlProtocol.h"
#include "net_log.h"
#include "robot_config.h"
#include "web_page.h"
#include "wifi_page.h"

namespace {
constexpr uint32_t kTelemetryPeriodMs = 50;  // 20 updates per second

const char* stateName(DriveState s) {
  switch (s) {
    case DriveState::Armed:
      return "armed";
    case DriveState::Stopping:
      return "stopping";
    case DriveState::Fault:
      return "fault";
    case DriveState::Disarmed:
    default:
      return "disarmed";
  }
}
}  // namespace

WebControl::WebControl(DriveSystem& drive, StatusLeds& leds)
    : drive_(drive), leds_(leds), server_(80), ws_("/ws") {}

// Firmware updates over Wi-Fi:  pio run -e robot_ota -t upload
void WebControl::startOta() {
  ArduinoOTA.setHostname(config::kHostname);
  ArduinoOTA.setPassword(config::kOtaPassword);
  ArduinoOTA.setMdnsEnabled(false);  // mDNS is already running (WifiManager)
  ArduinoOTA.onStart([this]() {
    updating_ = true;  // refuse to drive while the flash is being rewritten
    drive_.emergencyStop();
    Log.println("[ota] update starting - motors stopped");
  });
  ArduinoOTA.onEnd([]() { Log.println("[ota] done, restarting"); });
  ArduinoOTA.onError([this](ota_error_t error) {
    updating_ = false;
    Log.printf("[ota] failed (error %d)\n", static_cast<int>(error));
  });
  ArduinoOTA.begin();
  MDNS.enableArduino(3232, true);  // lets PlatformIO find the robot by name
}

void WebControl::begin() {
  loadSettings();
  wifi_.begin();
  Log.begin();
  startOta();

  ws_.onEvent([this](AsyncWebSocket*, AsyncWebSocketClient* client, AwsEventType type, void* arg, uint8_t* data,
                     size_t len) { onEvent(client, type, arg, data, len); });
  server_.addHandler(&ws_);

  server_.on("/", HTTP_GET, [](AsyncWebServerRequest* request) {
    Log.printf("[http] GET / from %s\n", request->client()->remoteIP().toString().c_str());
    AsyncWebServerResponse* response = request->beginResponse(
        200, "text/html", reinterpret_cast<const uint8_t*>(kIndexHtml), sizeof(kIndexHtml) - 1);
    response->addHeader("Cache-Control", "no-store");
    request->send(response);
  });
  addWifiRoutes();
  // Browsers ask for icons on every visit. Answer with a tiny 404: redirecting
  // to "/" made each of those requests download the whole page again.
  server_.onNotFound([](AsyncWebServerRequest* request) {
    Log.printf("[http] %s %s from %s -> 404\n", request->methodToString(), request->url().c_str(),
               request->client()->remoteIP().toString().c_str());
    request->send(404, "text/plain", "Not found");
  });
  server_.begin();
}

void WebControl::onEvent(AsyncWebSocketClient* client, AwsEventType type, void* arg, uint8_t* data, size_t len) {
  switch (type) {
    case WS_EVT_CONNECT: {
      // A slow phone must never get the connection closed on it just because
      // telemetry queued up; dropping a telemetry frame is harmless.
      client->setCloseClientOnQueueFull(false);
      client->client()->setNoDelay(true);  // send small frames at once, do not batch them
      uint32_t expected = 0;
      ownerId_.compare_exchange_strong(expected, client->id());  // first client drives
      Log.printf("[ws] client %u connected from %s\n", static_cast<unsigned>(client->id()), client->remoteIP().toString().c_str());
      sendHello(client);
      break;
    }
    case WS_EVT_DISCONNECT: {
      uint32_t expected = client->id();
      if (ownerId_.compare_exchange_strong(expected, 0)) {
        drive_.softStop();  // the driver left: bring the robot to a stop now
      }
      Log.printf("[ws] client %u disconnected\n", static_cast<unsigned>(client->id()));
      break;
    }
    case WS_EVT_DATA: {
      const AwsFrameInfo* info = static_cast<const AwsFrameInfo*>(arg);
      // Only whole, unfragmented text frames - our messages are tiny.
      if (info->final && info->index == 0 && info->len == len && info->opcode == WS_TEXT) {
        handleText(client, reinterpret_cast<const char*>(data), len);
      }
      break;
    }
    default:
      break;
  }
}

void WebControl::handleText(AsyncWebSocketClient* client, const char* text, size_t len) {
  const Message msg = parseMessage(text, len);
  if (msg.type == MessageType::Invalid) return;
  if (updating_ && msg.type != MessageType::Stop) return;  // firmware update in progress

  // STOP works from any connected device.
  if (msg.type == MessageType::Stop) {
    drive_.emergencyStop();
    return;
  }
  if (msg.type == MessageType::Ping) {  // answered for every client, driver or not
    char buf[32];
    const int n = snprintf(buf, sizeof(buf), "{\"pong\":%u}", static_cast<unsigned>(msg.a));
    if (n > 0) client->text(buf, n);
    return;
  }
  if (msg.type == MessageType::Claim) {
    const uint32_t previous = ownerId_.exchange(client->id());
    if (previous != client->id()) drive_.softStop();  // new driver must arm deliberately
    return;
  }
  if (ownerId_.load() != client->id()) return;  // spectators cannot drive

  switch (msg.type) {
    case MessageType::Drive:
      drive_.setJoystick(msg.a, msg.b);
      break;
    case MessageType::SpeedLimit:
      drive_.setSpeedLimit(msg.a);
      settingsChangedMs_ = millis();
      settingsDirty_ = true;
      break;
    case MessageType::Feel:
      drive_.setFeel(msg.a, msg.b);
      settingsChangedMs_ = millis();
      settingsDirty_ = true;
      break;
    case MessageType::Leds: {
      leds_.setConfig(msg.leds);
      char buf[96];
      const int n = ledJson(buf, sizeof(buf));
      if (n > 0) ws_.textAll(buf, n);  // keep every open page in step
      break;
    }
    case MessageType::Arm:
      if (msg.a == 0.0f) {
        drive_.softStop();
      } else {
        const char* reason = nullptr;
        switch (drive_.arm()) {
          case ArmResult::Ok:
            break;
          case ArmResult::NotCentred:
            reason = "Let go of the joystick to arm";
            break;
          case ArmResult::NoLink:
            reason = "Waiting for a steady connection - try again";
            break;
          case ArmResult::Faulted:
            reason = "Press RESET first";
            break;
          case ArmResult::HardwareError:
            reason = "Motor/encoder hardware failed to start - see serial log";
            break;
        }
        if (reason != nullptr) {
          char buf[96];
          snprintf(buf, sizeof(buf), "{\"msg\":\"%s\"}", reason);
          client->text(buf);
        }
      }
      break;
    default:
      break;
  }
}

int WebControl::ledJson(char* buf, size_t size) const {
  uint32_t f[kLedConfigFields];
  ledConfigToFields(leds_.config(), f);
  const int n = snprintf(buf, size, "{\"led\":[%u,%u,%u,%u,%u,%u,%u]}", static_cast<unsigned>(f[0]),
                         static_cast<unsigned>(f[1]), static_cast<unsigned>(f[2]), static_cast<unsigned>(f[3]),
                         static_cast<unsigned>(f[4]), static_cast<unsigned>(f[5]), static_cast<unsigned>(f[6]));
  return n > 0 && n < static_cast<int>(size) ? n : 0;
}

void WebControl::sendHello(AsyncWebSocketClient* client) {
  char led[96];
  if (ledJson(led, sizeof(led)) > 0) client->text(led);
  char buf[256];
  int n = snprintf(buf, sizeof(buf), "{\"hello\":%u,\"maxMps\":%.2f,\"names\":[", static_cast<unsigned>(client->id()),
                   config::kMaxWheelSpeedMps);
  for (int i = 0; i < config::kWheelCount && n > 0 && n < static_cast<int>(sizeof(buf)); ++i) {
    n += snprintf(buf + n, sizeof(buf) - n, "%s\"%s\"", i ? "," : "", config::kWheels[i].name);
  }
  if (n > 0 && n < static_cast<int>(sizeof(buf)) - 2) {
    buf[n++] = ']';
    buf[n++] = '}';
    buf[n] = '\0';
    client->text(buf);
  }
}

void WebControl::sendTelemetry() {
  const DriveStatus s = drive_.status();
  char buf[448];
  int n = snprintf(buf, sizeof(buf),
                   "{\"st\":\"%s\",\"fw\":%d,\"link\":%d,\"lim\":%.2f,\"own\":%u,\"hw\":%d,\"rssi\":%d,"
                   "\"ex\":%.2f,\"tg\":%.2f,\"ovr\":%u,\"loopUs\":%u,\"w\":[",
                   stateName(s.state), s.faultWheel, s.linkOk ? 1 : 0, s.speedLimit, static_cast<unsigned>(ownerId_.load()),
                   s.hardwareOk ? 1 : 0, WiFi.isConnected() ? static_cast<int>(WiFi.RSSI()) : 0, s.expo, s.turnGain,
                   static_cast<unsigned>(s.loopOverruns), static_cast<unsigned>(s.maxLoopUs));
  for (int i = 0; i < config::kWheelCount && n > 0 && n < static_cast<int>(sizeof(buf)); ++i) {
    n += snprintf(buf + n, sizeof(buf) - n, "%s[%.2f,%.2f,%.2f]", i ? "," : "", s.wheels[i].targetMps,
                  s.wheels[i].speedMps, s.wheels[i].duty);
  }
  if (n > 0 && n < static_cast<int>(sizeof(buf)) - 2) {
    buf[n++] = ']';
    buf[n++] = '}';
    buf[n] = '\0';
    ws_.textAll(buf, n);
  }
}

void WebControl::loop(uint32_t nowMs) {
  wifi_.loop(nowMs);
  ArduinoOTA.handle();
  Log.loop();
  if (nowMs - lastTelemetryMs_ >= kTelemetryPeriodMs) {
    // Step by whole periods so the rate does not sag when loop() runs late.
    lastTelemetryMs_ += kTelemetryPeriodMs;
    if (nowMs - lastTelemetryMs_ >= kTelemetryPeriodMs) lastTelemetryMs_ = nowMs;
    if (ws_.count() > 0) sendTelemetry();
  }
  if (nowMs - lastCleanupMs_ >= 1000) {
    lastCleanupMs_ = nowMs;
    ws_.cleanupClients();
  }
  // Sliders send many changes; write flash once they have settled.
  if (settingsDirty_ && nowMs - settingsChangedMs_ >= 2000) {
    settingsDirty_ = false;
    saveSettings();
  }
}

// Speed limit and driving feel survive a restart.
void WebControl::loadSettings() {
  Preferences prefs;
  if (!prefs.begin("drive", false)) return;
  if (prefs.isKey("lim")) {  // nothing saved yet on a new robot
    drive_.setSpeedLimit(prefs.getFloat("lim", config::kDefaultSpeedLimit));
    drive_.setFeel(prefs.getFloat("expo", config::kStickExpo), prefs.getFloat("turn", config::kTurnGain));
  }
  prefs.end();
}

void WebControl::saveSettings() {
  const DriveStatus s = drive_.status();
  Preferences prefs;
  if (!prefs.begin("drive", false)) return;
  prefs.putFloat("lim", s.speedLimit);
  prefs.putFloat("expo", s.expo);
  prefs.putFloat("turn", s.turnGain);
  prefs.end();
}

// --- Wi-Fi setup page --------------------------------------------------------

namespace {
void sendJson(AsyncWebServerRequest* request, int code, const String& body) {
  AsyncWebServerResponse* response = request->beginResponse(code, "application/json", body);
  response->addHeader("Cache-Control", "no-store");
  request->send(response);
}

void sendError(AsyncWebServerRequest* request, int code, const char* message) {
  char buf[160];
  char escaped[128];
  if (!jsonEscape(message, escaped, sizeof(escaped))) escaped[0] = '\0';
  snprintf(buf, sizeof(buf), "{\"error\":\"%s\"}", escaped);
  sendJson(request, code, buf);
}

String formValue(AsyncWebServerRequest* request, const char* name) {
  const AsyncWebParameter* p = request->getParam(name, true);  // form body only
  return p != nullptr ? p->value() : String();
}

bool sameText(const String& a, const char* b) {
  // Compare every byte, so the time taken does not reveal how much matched.
  const size_t n = strlen(b);
  uint8_t diff = a.length() != n;
  for (size_t i = 0; i < n; ++i) diff |= static_cast<uint8_t>(i < a.length() ? a[i] ^ b[i] : 1);
  return diff == 0;
}
}  // namespace

bool WebControl::wifiChangeAllowed(AsyncWebServerRequest* request) {
  const DriveState st = drive_.status().state;
  if (st == DriveState::Armed || st == DriveState::Stopping) {
    sendError(request, 409, "Disarm the robot first");
    return false;
  }
  if (!wifi_.isApAddress(request->client()->localIP()) && !sameText(formValue(request, "pw"), config::kApPassword)) {
    Log.printf("[http] Wi-Fi change from %s refused: wrong robot password\n",
               request->client()->remoteIP().toString().c_str());
    sendError(request, 403, "Wrong robot password");
    return false;
  }
  return true;
}

void WebControl::addWifiRoutes() {
  server_.on("/wifi", HTTP_GET, [](AsyncWebServerRequest* request) {
    AsyncWebServerResponse* response = request->beginResponse(
        200, "text/html", reinterpret_cast<const uint8_t*>(kWifiHtml), sizeof(kWifiHtml) - 1);
    response->addHeader("Cache-Control", "no-store");
    request->send(response);
  });
  // POST routes first: "/api/wifi" would otherwise also match "/api/wifi/...".
  server_.on("/api/wifi/scan", HTTP_POST, [this](AsyncWebServerRequest* request) {
    wifi_.requestScan();
    sendJson(request, 200, "{\"ok\":true}");
  });
  server_.on("/api/wifi/join", HTTP_POST, [this](AsyncWebServerRequest* request) {
    if (!wifiChangeAllowed(request)) return;
    const WifiCredError e = wifi_.requestJoin(formValue(request, "ssid").c_str(), formValue(request, "pass").c_str());
    if (e != WifiCredError::Ok) return sendError(request, 400, wifiCredErrorText(e));
    sendJson(request, 200, "{\"ok\":true}");
  });
  server_.on("/api/wifi/save", HTTP_POST, [this](AsyncWebServerRequest* request) {
    if (!wifiChangeAllowed(request)) return;
    const WifiCredError e = wifi_.save(formValue(request, "ssid").c_str(), formValue(request, "pass").c_str());
    if (e != WifiCredError::Ok) return sendError(request, 400, wifiCredErrorText(e));
    sendJson(request, 200, "{\"ok\":true}");
  });
  server_.on("/api/wifi/forget", HTTP_POST, [this](AsyncWebServerRequest* request) {
    if (!wifiChangeAllowed(request)) return;
    if (!wifi_.forget(formValue(request, "ssid").c_str()))
      return sendError(request, 404, "That network is not saved (one built into the firmware cannot be forgotten here)");
    sendJson(request, 200, "{\"ok\":true}");
  });
  server_.on("/api/wifi", HTTP_GET, [this](AsyncWebServerRequest* request) {
    sendJson(request, 200, wifi_.statusJson(wifi_.isApAddress(request->client()->localIP())));
  });
}
