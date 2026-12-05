#pragma once

#include <stddef.h>
#include <stdint.h>

// Hardware-independent pieces of the robot's Wi-Fi setup (unit-tested on the
// PC): the list of saved networks, which one to try first, what a failed
// connection means, when the robot's own setup network should be on, and
// JSON escaping for network names (which may contain any character).

constexpr size_t kWifiSsidMax = 32;      // bytes, IEEE 802.11 limit
constexpr size_t kWifiPassMax = 64;      // 63 characters, or 64 hex digits
constexpr int kWifiMaxSaved = 5;         // oldest is dropped beyond this

struct WifiCredential {
  char ssid[kWifiSsidMax + 1] = {};
  char pass[kWifiPassMax + 1] = {};      // empty = open network
};

enum class WifiCredError : uint8_t {
  Ok,
  SsidEmpty,
  SsidTooLong,
  PassTooShort,   // WPA needs 8..63 characters
  PassTooLong,
  PassBadHex,     // 64 characters must be a raw hex key
};
WifiCredError validateWifiCredential(const char* ssid, const char* pass);
const char* wifiCredErrorText(WifiCredError e);

// Saved networks, most recently joined first.
class WifiNetworkList {
 public:
  int count() const { return count_; }
  const WifiCredential& at(int i) const { return items_[i]; }
  int find(const char* ssid) const;  // index or -1
  // Adds or updates a network and moves it to the front. Drops the oldest
  // when full. Returns Ok or the validation error (list unchanged).
  WifiCredError add(const char* ssid, const char* pass);
  bool remove(const char* ssid);
  void clear() { count_ = 0; }

  // Fixed-size image for flash (versioned). fromBlob() rejects anything that
  // is not a complete, valid image, leaving the list empty.
  struct Blob {
    uint8_t version;
    uint8_t count;
    WifiCredential items[kWifiMaxSaved];
  };
  static constexpr uint8_t kBlobVersion = 1;
  void toBlob(Blob& out) const;
  bool fromBlob(const void* data, size_t len);

 private:
  WifiCredential items_[kWifiMaxSaved];
  int count_ = 0;
};

// One network seen in a scan.
struct WifiSeen {
  const char* ssid;
  int rssi;
};

// Order in which to try the known networks: those seen in the scan, strongest
// first, then those not seen (they may be hidden networks), in list order.
// `known` holds `knownCount` candidates. Writes indexes into `order`;
// returns how many (at most knownCount, each index once).
int planWifiAttempts(const WifiCredential* known, int knownCount, const WifiSeen* seen, int seenCount,
                     int* order);

// What an ESP-IDF station disconnect reason code means to a person.
enum class WifiFailure : uint8_t { None, NotFound, BadPassword, Other };
WifiFailure classifyWifiDisconnect(uint8_t reason);
const char* wifiFailureText(WifiFailure f);

// Whether the robot's own network (the setup network) should be running.
struct ApPolicyInput {
  bool stationConnected;      // joined a network and has an address
  bool testing;               // a join started from the setup page is running
  uint32_t uptimeMs;
  int apStations;             // devices connected to the robot's network now
  uint32_t msSinceApStation;  // since a device was last connected to it
};
constexpr uint32_t kApBootWindowMs = 3UL * 60UL * 1000UL;  // always on for 3 min after power-on
constexpr uint32_t kApIdleOffMs = 2UL * 60UL * 1000UL;     // then off 2 min after the last device leaves
bool apShouldRun(const ApPolicyInput& in);

// Writes `src` as the inside of a JSON string (no quotes) into dst, always
// NUL-terminated. Returns false if it did not fit (dst then holds "").
bool jsonEscape(const char* src, char* dst, size_t dstSize);
