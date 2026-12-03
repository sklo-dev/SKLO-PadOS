#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Поетапне встановлення лише П3.3 (strip i915 firmware), без GRUB (рішення проєкту 02.12).
# Виклик на планшеті: sudo bash deploy/inst-initramfs.sh <identity> <ядро>
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
[[ $# = 2 ]] || die 'inst-initramfs.sh <identity> <ядро>'
[[ $EUID = 0 ]] || die 'потрібен root'
identity=$(realpath -- "$1"); kernel=$2
case " ${KERNELS[*]} " in *" $kernel "*) ;; *) die "невідоме ядро $kernel" ;; esac
check_build_host "$identity"
T=$(date +%Y%m%d%H%M%S); B=/root/sklo-pre-initramfs-$T
[[ ! -e $B ]] || die "$B існує"
mkdir -m 700 "$B"
trap 'echo "E: встановлення перервано; відкат: sudo bash deploy/uninst-initramfs.sh $B" >&2' ERR
[[ -f /boot/initrd.img-$kernel && ! -L /boot/initrd.img-$kernel ]] || die 'initrd має бути звичайним файлом'
# 1. Копія образу ядра (і запис, яких наших файлів ще не було)
cp -a "/boot/initrd.img-$kernel" "$B/initrd.img-$kernel"
cmp -s "/boot/initrd.img-$kernel" "$B/initrd.img-$kernel" || die 'копія initrd'
: >"$B/installed.list"
install_one() { # src dst mode
    local src=$1 dst=$2 mode=$3
    if [[ -e $dst || -L $dst ]]; then
        [[ ! -e $B/orig$dst ]] || die "дубль $dst"
        mkdir -p "$B/orig${dst%/*}"; cp -a "$dst" "$B/orig$dst"
    fi
    echo "$dst" >>"$B/installed.list"
    mkdir -p "${dst%/*}"
    atomic_replace "$src" "$dst" "$mode" || die "не вдалося встановити $dst"
}
while IFS= read -r src; do
    rel=${src#"$SKLO_REPO/files/"}
    case "$rel" in etc/initramfs-tools/*) ;; *) continue ;; esac   # GRUB-файли не чіпаємо
    m=$(target_mode "/$rel") || die "невідомі права: $rel"
    install_one "$src" "/$rel" "$m"
done < <(find "$SKLO_REPO/files" -type f | LC_ALL=C sort)
for f in sys_vendor product_name product_uuid; do install_one "$identity/$f" "/etc/initramfs-tools/sklo-boot/identity/$f" 0600; done
note "встановлено файлів: $(wc -l <"$B/installed.list"); копії: $B"
# 2. Новий initramfs лише для цього ядра
update-initramfs -u -k "$kernel" 2>&1 | tee "$B/update-initramfs.log"
"$SKLO_REPO/deploy/verify-image.sh" "/boot/initrd.img-$kernel" "$kernel" 2>&1 | tee "$B/verify.log"
ls -la "/boot/initrd.img-$kernel" "$B/initrd.img-$kernel"
note "ГОТОВО. Відкат: sudo bash deploy/uninst-initramfs.sh $B"
