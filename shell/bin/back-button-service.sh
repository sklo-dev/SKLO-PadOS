#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# No bindings without the optional package. Reconnect after IPC failure.
command -v wtype >/dev/null 2>&1 || exit 0
case ${XDG_RUNTIME_DIR:-} in /*) ;; *) exit 0 ;; esac
while [ -S "${SWAYSOCK:-}" ] && swaymsg -q -t get_version >/dev/null 2>&1; do
    # A clean exit includes missing wtype, a held lock, and requested shutdown.
    python3 -B "${0%/*}/back-button.py" && exit 0
    sleep 1
done
