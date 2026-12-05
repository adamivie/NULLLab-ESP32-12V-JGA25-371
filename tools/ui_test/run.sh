#!/usr/bin/env bash
# Web UI test: builds the firmware's protocol parser and Wi-Fi credential
# checks for the host, starts a mock robot serving the real pages, and drives
# them with Playwright.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
${CXX:-g++} -std=c++17 -O1 -Wall -Wextra -Werror -I ../../lib/RobotCore/src \
  ../../lib/RobotCore/src/ControlProtocol.cpp ../../lib/RobotCore/src/LedEffects.cpp parse_cli.cpp -o build/parse_cli
${CXX:-g++} -std=c++17 -O1 -Wall -Wextra -Werror -I ../../lib/RobotCore/src \
  ../../lib/RobotCore/src/WifiConfig.cpp wifi_cli.cpp -o build/wifi_cli
node ui_test.js
