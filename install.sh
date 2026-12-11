#!/bin/bash
# Installs for the current user only; no root needed.
set -euo pipefail
cd "$(dirname "$0")"
[ -x engine/focus-stack ] || ./build-engine.sh
app=~/.local/share/slozit-fotky
install -Dm755 slozit-fotky.py "$app/slozit-fotky.py"
install -Dm755 engine/focus-stack "$app/engine/focus-stack"
install -Dm644 com.kovarex.SlozitFotky.svg ~/.local/share/icons/hicolor/scalable/apps/com.kovarex.SlozitFotky.svg
mkdir -p ~/.local/share/applications
cat > ~/.local/share/applications/com.kovarex.SlozitFotky.desktop <<D
[Desktop Entry]
Type=Application
Name=Složit fotky
Comment=Složí sérii fotek s různým zaostřením do jedné ostré
Exec=/usr/bin/python3 $app/slozit-fotky.py %F
Icon=com.kovarex.SlozitFotky
Categories=Graphics;Photography;
Keywords=slozit;skládání;skladani;fotky;helicon;focus;stack;ostření;
StartupNotify=true
D
update-desktop-database ~/.local/share/applications 2>/dev/null || true
