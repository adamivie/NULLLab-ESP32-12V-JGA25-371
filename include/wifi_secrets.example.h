#pragma once
// Optional. Networks are normally added from the robot's setup page
// (http://192.168.4.1/wifi). To build one into the firmware as well, copy this
// file to include/wifi_secrets.h (which git ignores); it is tried along with
// the saved networks.
// Only 2.4 GHz networks work (ESP32 limitation).

#define WIFI_STA_SSID "your-network-name"
#define WIFI_STA_PASSWORD "your-network-password"
