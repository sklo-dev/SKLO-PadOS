#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later

osk_allowed() {
    case ${XDG_RUNTIME_DIR:-} in
        /*) ;;
        *) return 0 ;;
    esac
    session=${SWAYSOCK##*/}
    [ -n "$session" ] || return 0
    state=$XDG_RUNTIME_DIR/sklo-osk-block.$session
    if [ -f "$state" ] && [ ! -L "$state" ]; then
        flock -sn -E 75 "$state" true
        [ "$?" -ne 75 ]
    fi
}

osk_call() {
    dbus-send --session --print-reply --reply-timeout=2000 \
        --dest=sm.puri.OSK0 /sm/puri/OSK0 "$@"
}

osk_allowed || exit 0
# A private socket is created only for the SKLO session backend.
case ${XDG_RUNTIME_DIR:-} in
    /*)
        if [ -S "$XDG_RUNTIME_DIR/sklo-keyboard.sock" ] && [ ! -L "$XDG_RUNTIME_DIR/sklo-keyboard.sock" ]; then
            exec swaymsg -q -t send_tick sklo-osk-toggle
        fi
        ;;
esac
reply=$(osk_call org.freedesktop.DBus.Properties.Get string:sm.puri.OSK0 string:Visible) || exit 1
case $(printf '%s\n' "$reply" | awk '$1 == "variant" && $2 == "boolean" {print $3}') in
    true) visible=false ;;
    false) visible=true ;;
    *) exit 1 ;;
esac
osk_allowed || exit 0
osk_call sm.puri.OSK0.SetVisible "boolean:$visible" >/dev/null
