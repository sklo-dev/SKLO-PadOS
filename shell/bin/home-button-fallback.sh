#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later

case ${XDG_RUNTIME_DIR:-} in
    /*)
        session=${SWAYSOCK##*/}
        state=$XDG_RUNTIME_DIR/sklo-home-ready.$session
        if [ -n "$session" ] && [ -f "$state" ] && [ ! -L "$state" ]; then
            flock -sn -E 75 "$state" true
            [ "$?" -ne 75 ] || exit 0
        fi
        ;;
esac

swaymsg -q 'workspace --no-auto-back-and-forth дім' &&
    exec swaymsg -q -t send_tick sklo-home
