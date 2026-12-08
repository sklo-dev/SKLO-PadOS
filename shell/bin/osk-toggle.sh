#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later

osk_allowed() {
    [ -z "${XDG_RUNTIME_DIR:-}" ] && return 0
    state=$XDG_RUNTIME_DIR/sklo-osk-block.${SWAYSOCK##*/}
    [ ! -e "$state" ] || flock -sn "$state" true
}

osk_call() {
    dbus-send --session --print-reply --reply-timeout=2000 \
        --dest=sm.puri.OSK0 /sm/puri/OSK0 "$@"
}

osk_allowed || exit 0
reply=$(osk_call org.freedesktop.DBus.Properties.Get string:sm.puri.OSK0 string:Visible) || exit 1
case $(printf '%s\n' "$reply" | awk '$1 == "variant" && $2 == "boolean" {print $3}') in
    true) visible=false ;;
    false) visible=true ;;
    *) exit 1 ;;
esac
osk_allowed || exit 0
osk_call sm.puri.OSK0.SetVisible "boolean:$visible" >/dev/null
