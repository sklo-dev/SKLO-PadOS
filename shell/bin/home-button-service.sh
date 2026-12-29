#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later

case ${XDG_RUNTIME_DIR:-} in
    /*) ;;
    *) exit 0 ;;
esac

# The socket check and IPC probe also stop the loop if sway left a stale socket.
while [ -S "${SWAYSOCK:-}" ] && swaymsg -q -t get_version >/dev/null 2>&1; do
    python3 -B "${0%/*}/home-button.py"
    sleep 1
done
