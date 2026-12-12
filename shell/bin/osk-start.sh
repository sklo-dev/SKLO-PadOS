#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# The mode is a session-start setting, not a live replacement of an IM owner.
# Missing/invalid config preserves the previous Squeekboard default.
config=/opt/sklo-shell/config/shell.json
# User preference is private and contains exactly one whitelisted field.
# The same reader is used in main.py. Never change the system catalog here.
mode=$(/usr/bin/python3 -I -B /opt/sklo-shell/shell/shell_config_mode.py "$config") || mode=squeekboard
[ "$mode" != sklo ] || exit 0
exec env XCURSOR_THEME=default XCURSOR_SIZE=24 squeekboard
