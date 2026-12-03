#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
[[ $# = 1 || ( $# = 2 && $2 = --incomplete ) ]] || die 'rollback.sh </boot/sklo-boot-backups-T> [--incomplete]'
[[ $EUID = 0 ]] || die 'цей скрипт запускає адміністратор на планшеті'
state=$(realpath -- "$1")
case "$state" in /boot/sklo-boot-backups-*) ;; *) die 'неправильна тека backup' ;; esac
[[ -f $state/manifest && -f $state/stamp && -f $state/status ]] || die 'немає повного manifest'
stamp=$(cat "$state/stamp")
[[ ${state##*/} = sklo-boot-backups-"$stamp" ]] || die 'stamp не збігається'
case "$(cat "$state/status")" in
    complete|failed)
        sha256sum --check --quiet "$state/after.sha256" || die 'файли змінилися після встановлення; зупинка'
        while IFS=$'\t' read -r path target; do
            [[ -L $path && $(readlink -- "$path") = "$target" ]] || die "symlink змінився: $path"
        done <"$state/after.links"
        while IFS= read -r path; do
            [[ ! -e $path && ! -L $path ]] || die "з'явився файл: $path"
        done <"$state/after.absent"
        ;;
    ready|installing|restoring)
        [[ ${2:-} = --incomplete ]] || die 'незавершена транзакція: огляньте стан, потім --incomplete'
        ;;
    *) die 'backup не готовий до відкату' ;;
esac
# Validate EVERY backup before restoring the first file. Never infer absence
# from a missing backup, and accept only the fixed list from this repository.
mapfile -t allowed < <({ all_targets; ancillary_targets; } | LC_ALL=C sort -u)
cmp -s <(printf '%s\n' "${allowed[@]}") <(cut -f2 "$state/manifest") || die 'manifest неповний або має зайві/повторні шляхи'
sha256sum --check --quiet "$state/before.sha256" || die 'backup пошкоджений'
while IFS=$'\t' read -r backup target; do
    [[ -L $backup && $(readlink -- "$backup") = "$target" ]] || die "backup symlink змінився: $backup"
done <"$state/before.links"
while IFS=$'\t' read -r presence path; do
    found=no
    for candidate in "${allowed[@]}"; do [[ $path != "$candidate" ]] || found=yes; done
    [[ $found = yes ]] || die "невідомий шлях у manifest: $path"
    case "$presence" in
        present) [[ -f $state/original$path.sklo-pre-boot-$stamp || -L $state/original$path.sklo-pre-boot-$stamp ]] || die "немає backup: $path" ;;
        absent) ;;
        *) die 'пошкоджений manifest' ;;
    esac
done <"$state/manifest"
echo restoring >"$state/status"
while IFS=$'\t' read -r presence path; do
    [[ ! -d $path || -L $path ]] || die "шлях став текою: $path"
    if [[ $presence = present ]]; then
        backup="$state/original$path.sklo-pre-boot-$stamp"
        atomic_replace "$backup" "$path" || die "атомарне повернення: $path"
    else
        rm -f -- "$path"
        [[ ! -e $path && ! -L $path ]] || die "не прибрано: $path"
    fi
    note "повернуто $presence: $path"
done <"$state/manifest"
echo restored >"$state/status"
note 'повернуто точні initrd і grub.cfg; update-grub/update-initramfs НЕ запускаються; копії збережено'
