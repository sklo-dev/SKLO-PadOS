#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# The mode is a session-start setting, not a live replacement of an IM owner.
# Missing/invalid config preserves the previous Squeekboard default.
config=/opt/sklo-shell/config/shell.json
mode=$(/usr/bin/python3 -I -B - "$config" <<'PY'
import json, sys
try:
    with open(sys.argv[1], "rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError
            result[k] = v
        return result
    obj = json.loads(raw, object_pairs_hook=pairs)
    print("sklo" if isinstance(obj, dict) and obj.get("external_keyboard") == "sklo" else "squeekboard")
except (OSError, ValueError, RecursionError):
    print("squeekboard")
PY
) || mode=squeekboard
[ "$mode" != sklo ] || exit 0
exec env XCURSOR_THEME=default XCURSOR_SIZE=24 squeekboard
