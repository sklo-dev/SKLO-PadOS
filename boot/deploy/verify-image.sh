#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
[[ $# = 2 ]] || die 'verify-image.sh <image> <kernel>'
image=$1 kernel=$2
need lsinitramfs; need unmkinitramfs
work=$(mktemp -d "${TMPDIR:-/tmp}/sklo-verify.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
lsinitramfs "$image" >"$work/list"
if grep -Eq '(^|/)(usr/)?lib/firmware/([^/]+/)*i915/[^/]+\.bin(\.(xz|zst))?($|[[:space:]])' "$work/list"; then
    die "i915 firmware залишилося в $image"
fi
awk -v prefix="lib/modules/$kernel/" \
    'index($0, prefix) && /\/i915\.ko(\.(xz|zst|gz))?$/ {found=1} END {exit !found}' \
    "$work/list" || die 'немає i915.ko'
# Reject residues of the withdrawn P3.2 early-start experiment.
if grep -Eq '^scripts/(init-top/00-)?sklo-(plymouth|stock-udev)$' "$work/list"; then
    die 'в образі залишилися скрипти П3.2'
fi
theme=usr/share/plymouth/themes/sklo-pad/sklo-pad.plymouth
grep -Fxq "$theme" "$work/list" || die "немає $theme"
unmkinitramfs "$image" "$work/unpacked"
# unmkinitramfs may extract the main archive into main/ or directly.
mapfile -t configs < <(find "$work/unpacked" -path '*/etc/plymouth/plymouthd.conf' -type f)
[[ ${#configs[@]} = 1 ]] || die 'має бути один штатний etc/plymouth/plymouthd.conf'
root=${configs[0]%/etc/plymouth/plymouthd.conf}
grep -qx 'Theme=sklo-pad' "$root/etc/plymouth/plymouthd.conf" || die 'інша тема'
[[ -f $root/$theme ]] || die "немає $theme після розпакування"
for entry in scripts/init-top/udev scripts/init-premount/plymouth; do
    if grep -Fxq "$entry" "$work/list" || [[ -e $root/$entry || -L $root/$entry ]]; then
        reference="_usr_share_initramfs-tools_${entry//\//_}"
        [[ -f $root/$entry && ! -L $root/$entry ]] &&
            cmp -s "$root/$entry" "$SKLO_REPO/ref/$reference" || die "нештатний $entry"
    fi
done
note "$image: firmware i915 немає; модуль і тема є; П3.2 відсутній; наявні штатні скрипти збігаються з ref"
stat -c 'I: image bytes=%s file=%n' "$image"
