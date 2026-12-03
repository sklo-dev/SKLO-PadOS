#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
[[ $# = 1 ]] || die 'trial-build.sh <тека-identity-з-планшета>'
[[ $EUID = 0 ]] || die 'потрібні права адміністратора для читання product_uuid і збирання initramfs'
identity=$(realpath -- "$1")
check_build_host "$identity"
work=$(mktemp -d /tmp/sklo-trial.XXXXXXXX)
# Retain images and logs, including on failure. No installed system files change.
note "робоча копія, зображення й журнали: $work"
mkdir "$work/config" "$work/tmp"
cp -a /etc/initramfs-tools/. "$work/config/"
stage_config "$work/config" "$identity"
for kernel in "${KERNELS[@]}"; do
    image="$work/initrd.img-$kernel"
    note "mkinitramfs -d $work/config -o $image $kernel"
    TMPDIR="$work/tmp" mkinitramfs -d "$work/config" -o "$image" "$kernel" \
        2>&1 | tee "$work/build-$kernel.log"
    "$SKLO_REPO/deploy/verify-image.sh" "$image" "$kernel" \
        2>&1 | tee "$work/verify-$kernel.log"
done
note "обидва пробні образи перевірено; файли збережені в $work"
