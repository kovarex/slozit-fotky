#!/bin/bash
# Usage: tests/run.sh PHOTO_FOLDER [series|clicks|job|batch]; all parts without the second one. Works on a copy, in an invisible sway session.
# D-Bus starts inside sway and can't start any services: portal helpers would crash
# when the session ends, and the desktop would report it.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
t=${TMPDIR:-/tmp}/slozit-fotky-test; rm -rf "$t"; mkdir -p "$t/state/slozit-fotky" "$t/shots"
cp -r "$1" "$t/photos"; echo "$t/photos" > "$t/state/slozit-fotky/folder"
cat > "$t/inner.sh" <<I
GDK_DEBUG=no-portals GTK_A11Y=none XDG_STATE_HOME=$t/state /usr/bin/python3 -W ignore $here/drive.py $t/photos $t/shots ${2:-} > $t/log 2>&1; echo \$? > $t/rc; swaymsg exit
I
cat > "$t/bus.conf" <<I
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>
I
printf "output HEADLESS-1 resolution ${SIZE:-1400x900}\ndefault_border none\nexec dbus-run-session --config-file=%s bash %s\n" "$t/bus.conf" "$t/inner.sh" > "$t/cfg"
env -u DISPLAY -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE WLR_BACKENDS=headless \
  WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman timeout 400 sway -c "$t/cfg" > "$t/sway.log" 2>&1 || true
cat "$t/log"; echo "Screenshots: $t/shots"; exit "$(cat "$t/rc")"
