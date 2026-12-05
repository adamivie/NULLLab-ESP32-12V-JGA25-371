#pragma once

#include <Arduino.h>
#include <IPAddress.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

#include <atomic>

#include "WifiConfig.h"

// Owns the robot's Wi-Fi:
//
//  * Networks saved from the setup page (http://<robot>/wifi) are kept in
//    flash. A network in include/wifi_secrets.h, if present, is tried too.
//  * The robot joins the strongest saved network it can see, retries when
//    the connection drops, and rescans every 30 s while it has none.
//  * Its own network ("MakerBot-XXXX", http://192.168.4.1) runs whenever it
//    has not joined one, for the first 3 minutes after power-on (so you can
//    always get in and read its address), and while a device is connected
//    to it. It switches off 2 minutes after the last device leaves.
//
// Only loop() touches the Wi-Fi driver. The web handlers (another task) call
// the request/status methods, which only exchange data under a mutex.
class WifiManager {
 public:
  void begin();             // from setup()
  void loop(uint32_t nowMs);

  // --- Thread-safe, for the web handlers -----------------------------------
  void requestScan();
  // Joins this network now (leaving the current one) and saves it if that
  // works. The result shows in statusJson() under "test".
  WifiCredError requestJoin(const char* ssid, const char* pass);
  // Saves a network without joining it now (e.g. one that is out of range).
  WifiCredError save(const char* ssid, const char* pass);
  // Returns false if it was not saved (or is the built-in one).
  bool forget(const char* ssid);
  // Status for the setup page. `viaAp`: the request came in over the robot's
  // own network (changes need no extra password).
  String statusJson(bool viaAp);
  // True if the address is on the robot's own network.
  bool isApAddress(const IPAddress& localIp) const;

 private:
  enum class Sta : uint8_t { Idle, Connecting, Connected };
  enum class Test : uint8_t { None, Joining, Ok, Failed };
  static constexpr int kMaxSeen = 20;
  static constexpr int kMaxKnown = kWifiMaxSaved + 1;  // saved + built-in
  struct Seen {
    char ssid[kWifiSsidMax + 1];
    int8_t rssi;
    uint8_t auth;  // 0 open, 1 password, 2 enterprise (not supported)
  };

  void lock() const { xSemaphoreTake(mutex_, portMAX_DELAY); }
  void unlock() const { xSemaphoreGive(mutex_); }

  void loadSaved();
  void persistSaved();
  int knownNetworks(WifiCredential* out) const;  // saved + built-in; call locked
  void startScan(uint32_t nowMs);
  void finishScan(uint32_t nowMs);
  void connectTo(const WifiCredential& c, uint32_t nowMs);
  void tryNextCandidate(uint32_t nowMs);
  void onJoined(uint32_t nowMs);
  void onAttemptFailed(WifiFailure why, uint32_t nowMs);
  void updateAp(uint32_t nowMs);
  void startAp();
  void stopAp();

  SemaphoreHandle_t mutex_ = nullptr;

  // Shared with the web handlers (guarded by mutex_).
  WifiNetworkList saved_;
  bool savedDirty_ = false;
  bool scanRequested_ = false;
  bool joinRequested_ = false;
  WifiCredential joinCred_;
  Test test_ = Test::None;
  char testSsid_[kWifiSsidMax + 1] = {};
  char testError_[96] = {};
  Seen seen_[kMaxSeen];
  int seenCount_ = 0;
  bool scanRunning_ = false;
  bool scanDoneOnce_ = false;
  // Snapshot of the connection, for statusJson().
  Sta sta_ = Sta::Idle;
  char staSsid_[kWifiSsidMax + 1] = {};
  IPAddress staIp_;
  int staRssi_ = 0;
  bool apOn_ = false;
  char apSsid_[33] = {};
  IPAddress apIp_;
  int apStations_ = 0;

  // Only used by loop().
  WifiCredential candidates_[kMaxKnown];
  int candidateOrder_[kMaxKnown] = {};
  int candidateCount_ = 0;
  int candidateIndex_ = 0;
  WifiCredential current_;      // the network being joined or joined
  bool currentIsTest_ = false;
  bool retriedCurrent_ = false;
  uint32_t attemptStartMs_ = 0;
  uint32_t nextScanMs_ = 0;
  uint32_t lastApCheckMs_ = 0;
  uint32_t lastApStationMs_ = 0;
  uint32_t lostAtMs_ = 0;
  bool userScan_ = false;
  std::atomic<uint8_t> disconnectReason_{0};
};
