// Reads "<hex ssid> <hex password>" per line, prints the firmware's verdict on
// that network name/password (validateWifiCredential), so the mock robot
// rejects exactly what the robot would.
#include <stdio.h>
#include <string.h>
#include "WifiConfig.h"
static bool unhex(const char* in, char* out, size_t outSize) {
  size_t n = strlen(in);
  if (n % 2 || n / 2 >= outSize) return false;
  for (size_t i = 0; i < n / 2; ++i) {
    unsigned v;
    if (sscanf(in + 2 * i, "%2x", &v) != 1) return false;
    out[i] = static_cast<char>(v);
  }
  out[n / 2] = 0;
  return true;
}
int main() {
  char line[512], a[256], b[256], ssid[130], pass[130];
  setvbuf(stdout, nullptr, _IOLBF, 0);
  while (fgets(line, sizeof line, stdin)) {
    a[0] = b[0] = 0;
    sscanf(line, "%255s %255s", a, b);
    if (strcmp(a, "-") == 0) a[0] = 0;
    if (strcmp(b, "-") == 0) b[0] = 0;
    if (!unhex(a, ssid, sizeof ssid) || !unhex(b, pass, sizeof pass)) { printf("bad input\n"); continue; }
    const WifiCredError e = validateWifiCredential(ssid, pass);
    printf("%s\n", e == WifiCredError::Ok ? "ok" : wifiCredErrorText(e));
  }
}
