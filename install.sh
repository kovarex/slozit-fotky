#!/bin/bash
# Installs for the current user only, into ~/.local; no root needed.
# On Arch / Omarchy the package in arch/ is the better way (see README).
set -euo pipefail
cd "$(dirname "$0")"
[ -x engine/focus-stack ] || ./build-engine.sh
app=~/.local/share/slozit-fotky
install -Dm755 slozit-fotky.py "$app/slozit-fotky.py"
install -Dm755 engine/focus-stack "$app/engine/focus-stack"
install -Dm644 share/com.kovarex.SlozitFotky.svg ~/.local/share/icons/hicolor/scalable/apps/com.kovarex.SlozitFotky.svg
sed "s|^Exec=slozit-fotky|Exec=/usr/bin/python3 $app/slozit-fotky.py|" share/com.kovarex.SlozitFotky.desktop \
  | install -Dm644 /dev/stdin ~/.local/share/applications/com.kovarex.SlozitFotky.desktop
update-desktop-database ~/.local/share/applications 2>/dev/null || true
