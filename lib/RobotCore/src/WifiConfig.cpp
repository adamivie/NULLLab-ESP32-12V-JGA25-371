#include "WifiConfig.h"

#include <stdio.h>
#include <string.h>

namespace {
size_t boundedLen(const char* s, size_t max) {
  size_t n = 0;
  while (n <= max && s[n] != '\0') ++n;
  return n;  // max + 1 means "longer than max"
}

bool isHex(char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'); }

bool validEntry(const WifiCredential& c) {
  // Must be NUL-terminated within the arrays and pass validation.
  if (memchr(c.ssid, '\0', sizeof(c.ssid)) == nullptr) return false;
  if (memchr(c.pass, '\0', sizeof(c.pass)) == nullptr) return false;
  return validateWifiCredential(c.ssid, c.pass) == WifiCredError::Ok;
}
}  // namespace

WifiCredError validateWifiCredential(const char* ssid, const char* pass) {
  if (ssid == nullptr || ssid[0] == '\0') return WifiCredError::SsidEmpty;
  if (boundedLen(ssid, kWifiSsidMax) > kWifiSsidMax) return WifiCredError::SsidTooLong;
  if (pass == nullptr || pass[0] == '\0') return WifiCredError::Ok;  // open network
  const size_t n = boundedLen(pass, kWifiPassMax);
  if (n < 8) return WifiCredError::PassTooShort;
  if (n > kWifiPassMax) return WifiCredError::PassTooLong;
  if (n == kWifiPassMax) {
    for (size_t i = 0; i < n; ++i)
      if (!isHex(pass[i])) return WifiCredError::PassBadHex;
  }
  return WifiCredError::Ok;
}

const char* wifiCredErrorText(WifiCredError e) {
  switch (e) {
    case WifiCredError::Ok:
      return "ok";
    case WifiCredError::SsidEmpty:
      return "Enter the network name";
    case WifiCredError::SsidTooLong:
      return "Network name is longer than 32 bytes";
    case WifiCredError::PassTooShort:
      return "Password must be at least 8 characters (or empty for an open network)";
    case WifiCredError::PassTooLong:
      return "Password must be at most 63 characters";
    case WifiCredError::PassBadHex:
      return "A 64-character password must be a hex key (0-9, a-f)";
  }
  return "invalid";
}

int WifiNetworkList::find(const char* ssid) const {
  for (int i = 0; i < count_; ++i)
    if (strcmp(items_[i].ssid, ssid) == 0) return i;
  return -1;
}

WifiCredError WifiNetworkList::add(const char* ssid, const char* pass) {
  const WifiCredError e = validateWifiCredential(ssid, pass);
  if (e != WifiCredError::Ok) return e;
  WifiCredential entry;
  strncpy(entry.ssid, ssid, kWifiSsidMax);
  if (pass != nullptr) strncpy(entry.pass, pass, kWifiPassMax);
  int from = find(ssid);
  if (from < 0) from = count_ < kWifiMaxSaved ? count_++ : kWifiMaxSaved - 1;  // new: append, or replace the oldest
  for (int i = from; i > 0; --i) items_[i] = items_[i - 1];
  items_[0] = entry;
  return WifiCredError::Ok;
}

bool WifiNetworkList::remove(const char* ssid) {
  const int i = find(ssid);
  if (i < 0) return false;
  for (int j = i; j + 1 < count_; ++j) items_[j] = items_[j + 1];
  --count_;
  items_[count_] = WifiCredential();
  return true;
}

void WifiNetworkList::toBlob(Blob& out) const {
  out = Blob{};
  out.version = kBlobVersion;
  out.count = static_cast<uint8_t>(count_);
  for (int i = 0; i < count_; ++i) out.items[i] = items_[i];
}

bool WifiNetworkList::fromBlob(const void* data, size_t len) {
  count_ = 0;
  if (data == nullptr || len != sizeof(Blob)) return false;
  Blob b;
  memcpy(&b, data, sizeof(b));
  if (b.version != kBlobVersion || b.count > kWifiMaxSaved) return false;
  for (int i = 0; i < b.count; ++i) {
    if (!validEntry(b.items[i])) return false;
    for (int j = 0; j < i; ++j)
      if (strcmp(b.items[i].ssid, b.items[j].ssid) == 0) return false;  // duplicates
  }
  for (int i = 0; i < b.count; ++i) items_[i] = b.items[i];
  count_ = b.count;
  return true;
}

int planWifiAttempts(const WifiCredential* known, int knownCount, const WifiSeen* seen, int seenCount,
                     int* order) {
  if (known == nullptr || order == nullptr || knownCount <= 0) return 0;
  int n = 0;
  // Best (strongest) RSSI each known network was seen at; INT32 min = not seen.
  constexpr int kNotSeen = -100000;
  int best[16];
  const int count = knownCount < 16 ? knownCount : 16;
  for (int k = 0; k < count; ++k) {
    best[k] = kNotSeen;
    for (int s = 0; s < seenCount && seen != nullptr; ++s) {
      if (seen[s].ssid != nullptr && strcmp(seen[s].ssid, known[k].ssid) == 0 && seen[s].rssi > best[k])
        best[k] = seen[s].rssi;
    }
  }
  bool used[16] = {};
  // A name listed twice (saved and built in) is tried once, with the first entry.
  for (int k = 0; k < count; ++k)
    for (int j = 0; j < k; ++j)
      if (strcmp(known[j].ssid, known[k].ssid) == 0) used[k] = true;
  // Seen networks, strongest first (stable for equal strength).
  for (;;) {
    int pick = -1;
    for (int k = 0; k < count; ++k)
      if (!used[k] && best[k] != kNotSeen && (pick < 0 || best[k] > best[pick])) pick = k;
    if (pick < 0) break;
    used[pick] = true;
    order[n++] = pick;
  }
  // Then the rest (perhaps hidden networks), in list order.
  for (int k = 0; k < count; ++k)
    if (!used[k]) order[n++] = k;
  return n;
}

WifiFailure classifyWifiDisconnect(uint8_t reason) {
  switch (reason) {
    case 0:
      return WifiFailure::None;
    case 201:  // NO_AP_FOUND
    case 210:  // NO_AP_FOUND_W_COMPATIBLE_SECURITY
    case 211:  // NO_AP_FOUND_IN_AUTHMODE_THRESHOLD
    case 212:  // NO_AP_FOUND_IN_RSSI_THRESHOLD
      return WifiFailure::NotFound;
    case 15:   // 4WAY_HANDSHAKE_TIMEOUT: the usual result of a wrong WPA2 password
    case 23:   // 802_1X_AUTH_FAILED
    case 202:  // AUTH_FAIL
    case 204:  // HANDSHAKE_TIMEOUT
      return WifiFailure::BadPassword;
    default:
      return WifiFailure::Other;
  }
}

const char* wifiFailureText(WifiFailure f) {
  switch (f) {
    case WifiFailure::None:
      return "";
    case WifiFailure::NotFound:
      return "Network not found (out of range, 5 GHz only, or name misspelled)";
    case WifiFailure::BadPassword:
      return "Wrong password";
    case WifiFailure::Other:
      return "Could not connect";
  }
  return "Could not connect";
}

bool apShouldRun(const ApPolicyInput& in) {
  if (!in.stationConnected || in.testing) return true;
  if (in.uptimeMs < kApBootWindowMs) return true;
  if (in.apStations > 0) return true;
  return in.msSinceApStation < kApIdleOffMs;
}

bool jsonEscape(const char* src, char* dst, size_t dstSize) {
  if (dst == nullptr || dstSize == 0) return false;
  size_t o = 0;
  for (const unsigned char* p = reinterpret_cast<const unsigned char*>(src); p != nullptr && *p; ++p) {
    char tmp[7];
    const char* piece = tmp;
    size_t len;
    if (*p == '"' || *p == '\\') {
      tmp[0] = '\\';
      tmp[1] = static_cast<char>(*p);
      len = 2;
    } else if (*p < 0x20 || *p == 0x7f) {
      snprintf(tmp, sizeof(tmp), "\\u%04x", *p);
      len = 6;
    } else if (*p == '<') {  // keeps a name like "</script>" harmless if ever inlined in HTML
      piece = "\\u003c";
      len = 6;
    } else {
      tmp[0] = static_cast<char>(*p);
      len = 1;
    }
    if (o + len >= dstSize) {
      dst[0] = '\0';
      return false;
    }
    memcpy(dst + o, piece, len);
    o += len;
  }
  dst[o] = '\0';
  return true;
}
