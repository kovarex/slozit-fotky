#!/bin/bash
# Usage: tests/run.sh PHOTO_FOLDER. Works on a copy, in an invisible sway session.
# D-Bus starts inside sway: the other way round portal helpers crash.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
t=${TMPDIR:-/tmp}/slozit-fotky-test; rm -rf "$t"; mkdir -p "$t/state/slozit-fotky" "$t/shots"
cp -r "$1" "$t/photos"; echo "$t/photos" > "$t/state/slozit-fotky/folder"
cat > "$t/inner.sh" <<I
XDG_STATE_HOME=$t/state /usr/bin/python3 -W ignore $here/drive.py $t/photos $t/shots > $t/log 2>&1; echo \$? > $t/rc; swaymsg exit
I
printf 'output HEADLESS-1 resolution 1400x900\ndefault_border none\nexec dbus-run-session bash %s\n' "$t/inner.sh" > "$t/cfg"
env -u DISPLAY -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE WLR_BACKENDS=headless \
  WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman timeout 400 sway -c "$t/cfg" > "$t/sway.log" 2>&1 || true
cat "$t/log"; echo "Screenshots: $t/shots"; exit "$(cat "$t/rc")"
