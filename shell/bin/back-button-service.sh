#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# No bindings without the optional package. Reconnect after IPC failure.
command -v wtype >/dev/null 2>&1 || exit 0
case ${XDG_RUNTIME_DIR:-} in /*) ;; *) exit 0 ;; esac
while [ -S "${SWAYSOCK:-}" ] && swaymsg -q -t get_version >/dev/null 2>&1; do
    python3 -B "${0%/*}/back-button.py"
    sleep 1
done
