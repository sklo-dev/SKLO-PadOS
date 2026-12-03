#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
[[ $# = 1 ]] || die 'install.sh <тека-identity-з-планшета>'
[[ $EUID = 0 ]] || die 'цей скрипт запускає адміністратор на планшеті'
identity=$(realpath -- "$1")
check_build_host "$identity"
need update-grub; need update-initramfs; need grub-script-check
for pair in '00_header:_etc_grub.d_00_header' '05_debian_theme:_etc_grub.d_05_debian_theme'; do
    cmp -s "/etc/grub.d/${pair%%:*}" "$SKLO_REPO/ref/${pair#*:}" || die 'GRUB scripts відрізняються від ref'
done
# Аудит 02.12 (audit/): /etc/initramfs/post-update.d відсутній; update-grub = grub-mkconfig,
# читає /etc/default/grub.d/*.cfg; update-initramfs з backup_initramfs=no пише .new і mv;
# /boot на кореневому розділі (9,4 ГБ вільно). Пробне збирання обох ядер — OK.
"$SKLO_REPO/deploy/trial-build.sh" "$identity"
stamp=$(date -u +%Y%m%dT%H%M%SZ)-$$
state="/boot/sklo-boot-backups-$stamp"
[[ ! -e $state ]] || die 'тека backup вже існує'
mapfile -t targets < <({ all_targets; ancillary_targets; } | LC_ALL=C sort -u)
for path in "${targets[@]}"; do
    [[ ! -e $path || -f $path || -L $path ]] || die "неочікуваний тип: $path"
    [[ ! -e $state/original$path.sklo-pre-boot-$stamp ]] || die "backup існує: $path"
done
for kernel in "${KERNELS[@]}"; do
    [[ -f /boot/initrd.img-$kernel && ! -L /boot/initrd.img-$kernel ]] || die 'initrd має бути звичайним файлом'
done
[[ -f /boot/grub/grub.cfg && ! -L /boot/grub/grub.cfg ]] || die 'grub.cfg має бути звичайним файлом'
mkdir -m 700 -- "$state"
echo "$stamp" >"$state/stamp"
echo backing-up >"$state/status"
: >"$state/before.sha256"
: >"$state/before.links"
for path in "${targets[@]}"; do
    if [[ -e $path || -L $path ]]; then
        backup="$state/original$path.sklo-pre-boot-$stamp"
        mkdir -p -- "${backup%/*}"
        cp -a -- "$path" "$backup"
        if [[ -L $path ]]; then
            [[ $(readlink -- "$path") = "$(readlink -- "$backup")" ]] || die "backup symlink: $path"
            printf '%s\t%s\n' "$backup" "$(readlink -- "$backup")" >>"$state/before.links"
        else
            cmp -s -- "$path" "$backup" || die "backup: $path"
            sha256sum -- "$backup" >>"$state/before.sha256"
        fi
        printf 'present\t%s\n' "$path" >>"$state/manifest"
    else
        printf 'absent\t%s\n' "$path" >>"$state/manifest"
    fi
done
echo ready >"$state/status"
note "усі копії перевірено: $state; відкат: deploy/rollback.sh $state"
result=failed
finish() {
    local rc=$? path
    trap - EXIT
    # Record the observed final state, also on an ordinary command failure.
    : >"$state/after.sha256"
    : >"$state/after.links"
    : >"$state/after.absent"
    for path in "${targets[@]}"; do
        if [[ -L $path ]]; then
            printf '%s\t%s\n' "$path" "$(readlink -- "$path")" >>"$state/after.links"
        elif [[ -f $path ]]; then
            sha256sum -- "$path" >>"$state/after.sha256"
        elif [[ ! -e $path ]]; then
            echo "$path" >>"$state/after.absent"
        else
            result=unknown
        fi
    done
    echo "$result" >"$state/status"
    note "стан=$result; backup=$state"
    exit "$rc"
}
trap finish EXIT
echo installing >"$state/status"
while IFS= read -r source; do
    path=/${source#"$SKLO_REPO/files/"}
    [[ ! -L $path ]] || die "не замінюємо symlink: $path"
    mode=$(target_mode "$path") || die "невідомі права: $path"
    atomic_replace "$source" "$path" "$mode" || die "атомарна копія: $path"
done < <(find "$SKLO_REPO/files" -type f | LC_ALL=C sort)
for field in sys_vendor product_name product_uuid; do
    path=/etc/initramfs-tools/sklo-boot/identity/$field
    [[ ! -L $path ]] || die "symlink: $path"
    atomic_replace "$identity/$field" "$path" 0600 || die "атомарна DMI-копія: $field"
done
[[ ! -L /boot/grub/sklo-grub-bg.jpg ]] || die 'JPEG призначення є symlink'
atomic_replace "$SKLO_REPO/sklo-grub-bg.jpg" /boot/grub/sklo-grub-bg.jpg 0644 || die 'атомарна копія JPEG'
for kernel in "${KERNELS[@]}"; do
    note "update-initramfs -u -k $kernel"
    update-initramfs -u -k "$kernel" 2>&1 | tee "$state/update-initramfs-$kernel.log"
    "$SKLO_REPO/deploy/verify-image.sh" "/boot/initrd.img-$kernel" "$kernel" \
        2>&1 | tee "$state/verify-$kernel.log"
done
note update-grub
update-grub 2>&1 | tee "$state/update-grub.log"
grub-script-check /boot/grub/grub.cfg
grep -q 'background_image.*sklo-grub-bg.jpg' /boot/grub/grub.cfg || die 'фон не згенеровано'
grep -Eq '^[[:space:]]*set color_normal=black/black$' /boot/grub/grub.cfg || die 'немає кольорів звичайного запуску'
grep -Eq '^[[:space:]]*set color_normal=white/black$' /boot/grub/grub.cfg || die 'немає кольорів меню'
result=complete
note 'образи й grub.cfg перевірено; потрібна перевірка завантаження на відео'
