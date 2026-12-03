#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
[[ $# = 2 && $1 = --mi-pad-2 ]] || die 'виклик НА ПЛАНШЕТІ: capture-identity.sh --mi-pad-2 <нова-тека>'
[[ $EUID = 0 ]] || die 'потрібні права адміністратора для читання product_uuid (часто 0400)'
umask 077
out=$2
[[ ! -e $out && ! -L $out ]] || die 'тека призначення вже існує'
# The flag is the operator identifying the physical device; no guessed DMI name.
for field in sys_vendor product_name product_uuid; do
    [[ -r /sys/class/dmi/id/$field && -s /sys/class/dmi/id/$field ]] || die "не читається DMI $field; перевірте права адміністратора (product_uuid часто 0400)"
done
mkdir -m 700 -- "$out"
for field in sys_vendor product_name product_uuid; do
    cat "/sys/class/dmi/id/$field" >"$out/$field"
done
check_identity "$out"
note "точну ідентичність збережено в $out; UUID приватний, не додавати в git"
printf 'sys_vendor: '; cat "$out/sys_vendor"
printf 'product_name: '; cat "$out/product_name"
