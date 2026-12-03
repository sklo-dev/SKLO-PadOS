#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Відкат inst-initramfs.sh: прибрати встановлені файли (у теку копій), повернути оригінали й образ(и).
set -euo pipefail
source "$(dirname -- "$0")/common.sh"
[[ $# = 1 && $EUID = 0 ]] || die 'sudo bash uninst-initramfs.sh /root/sklo-pre-initramfs-T'
B=$(realpath -- "$1"); case "$B" in /root/sklo-pre-initramfs-*) ;; *) die 'не та тека' ;; esac
[[ -f $B/installed.list ]] || die 'немає installed.list'
mkdir -p "$B/removed"
while IFS= read -r dst; do
    if [[ -e $B/orig$dst || -L $B/orig$dst ]]; then atomic_replace "$B/orig$dst" "$dst" || die "відновлення $dst"
    elif [[ -e $dst || -L $dst ]]; then mkdir -p "$B/removed${dst%/*}"; mv -f -- "$dst" "$B/removed$dst"; fi
done < <(tac "$B/installed.list")
for img in "$B"/initrd.img-*; do
    [[ -f $img ]] || continue
    k=${img##*/initrd.img-}; atomic_replace "$img" "/boot/initrd.img-$k" || die "відновлення initrd $k"
    cmp -s "$img" "/boot/initrd.img-$k" && note "відновлено /boot/initrd.img-$k"
done
rmdir --ignore-fail-on-non-empty /etc/initramfs-tools/sklo-boot/identity /etc/initramfs-tools/sklo-boot/theme /etc/initramfs-tools/sklo-boot 2>/dev/null || :
note 'відкат завершено; встановлені файли перенесено в '"$B/removed"
