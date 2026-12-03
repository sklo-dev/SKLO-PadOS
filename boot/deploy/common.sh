#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Shared definitions only; source from the entry points.
set -u
SKLO_REPO=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
KERNELS=(6.12.118+deb13-amd64 6.12.118-sklocp1)
die() { echo "E: $*" >&2; exit 1; }
note() { echo "I: $*"; }
need() { command -v "$1" >/dev/null || die "потрібна команда $1"; }

# Stage beside the destination, compare, then rename over it (same filesystem).
# A failed copy/check/rename never removes the existing destination.
atomic_replace() (
    local source=$1 path=$2 mode=${3:-} tmp
    [[ ! -d $path || -L $path ]] || return 1
    mkdir -p -- "${path%/*}" || return 1
    tmp=$(mktemp -- "$path.sklo-restore.XXXXXXXX") || return 1
    trap 'rm -f -- "$tmp"' EXIT
    if [[ -n $mode ]]; then
        [[ ! -L $source && -f $source ]] || return 1
        install -m "$mode" -- "$source" "$tmp" || return 1
    else
        cp -aT -- "$source" "$tmp" || return 1
    fi
    if [[ -L $source ]]; then
        [[ -L $tmp && $(readlink -- "$source") = "$(readlink -- "$tmp")" ]] || return 1
    else
        [[ ! -L $tmp ]] && cmp -s -- "$source" "$tmp" || return 1
    fi
    mv -fT -- "$tmp" "$path" || return 1
    trap - EXIT
)

target_mode() {
    case "$1" in
        /etc/default/grub.d/*) echo 0644 ;;
        /etc/grub.d/*|/etc/initramfs-tools/hooks/*) echo 0755 ;;
        /boot/grub/sklo-grub-bg.jpg) echo 0644 ;;
        /etc/initramfs-tools/sklo-boot/identity/*) echo 0600 ;;
        *) return 1 ;;
    esac
}

check_identity() {
    local identity=$1 field uuid
    for field in sys_vendor product_name product_uuid; do
        [[ -s $identity/$field && ! -L $identity/$field ]] || die "немає identity/$field"
        [[ -r /sys/class/dmi/id/$field ]] || die "не читається DMI $field; перевірте права адміністратора (product_uuid часто 0400)"
        cat "/sys/class/dmi/id/$field" | cmp -s "$identity/$field" - || die "DMI $field не збігається"
    done
    uuid=$(cat "$identity/product_uuid")
    [[ $uuid =~ ^[[:xdigit:]]{8}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{12}$ ]] || die 'некоректний DMI UUID'
    uuid=${uuid//-/}
    [[ $uuid != 00000000000000000000000000000000 && ${uuid,,} != ffffffffffffffffffffffffffffffff ]] || die 'неунікальний DMI UUID'
}

check_build_host() {
    local identity=$1 pair actual reference kernel
    check_identity "$identity"
    for actual in mkinitramfs lsinitramfs unmkinitramfs; do need "$actual"; done
    # The strip hook relies on deferred module copying in THESE vendor files.
    # An upgrade requires review, not a silent assumption that ordering survived.
    for pair in \
        '/usr/sbin/mkinitramfs:_usr_sbin_mkinitramfs' \
        '/usr/share/initramfs-tools/hook-functions:_usr_share_initramfs-tools_hook-functions'; do
        actual=${pair%%:*}; reference=${pair#*:}
        cmp -s "$actual" "$SKLO_REPO/ref/$reference" || die "$actual відрізняється від ref; потрібен перегляд"
    done
    for kernel in "${KERNELS[@]}"; do
        [[ -d /lib/modules/$kernel && -f /boot/config-$kernel ]] || die "немає модулів/config для $kernel"
        grep -qx 'CONFIG_DRM_I915=m' "/boot/config-$kernel" || die "i915 має бути модулем: $kernel"
    done
}

stage_config() {
    local conf=$1 identity=$2
    local source relative mode field
    while IFS= read -r source; do
        relative=${source#"$SKLO_REPO/files/etc/initramfs-tools/"}
        mode=$(target_mode "/etc/initramfs-tools/$relative") || die "невідомі права: $relative"
        atomic_replace "$source" "$conf/$relative" "$mode" || die "не вдалося stage $relative"
    done < <(find "$SKLO_REPO/files/etc/initramfs-tools" -type f | LC_ALL=C sort)
    for field in sys_vendor product_name product_uuid; do
        atomic_replace "$identity/$field" "$conf/sklo-boot/identity/$field" 0600 || die 'stage identity'
    done
    note "нові файли додано до $conf"
}

all_targets() {
    local path field kernel
    while IFS= read -r path; do printf '/%s\n' "${path#"$SKLO_REPO/files/"}"; done \
        < <(find "$SKLO_REPO/files" -type f | LC_ALL=C sort)
    for field in sys_vendor product_name product_uuid; do
        printf '/etc/initramfs-tools/sklo-boot/identity/%s\n' "$field"
    done
    echo /boot/grub/sklo-grub-bg.jpg
    for kernel in "${KERNELS[@]}"; do echo "/boot/initrd.img-$kernel"; done
    echo /boot/grub/grub.cfg
}

# Ancillary files that the standard Debian boot update tools can touch.
ancillary_targets() {
    local kernel path
    for kernel in "${KERNELS[@]}"; do
        printf '%s\n' "/var/lib/initramfs-tools/$kernel" \
            "/boot/initrd.img-$kernel.bak" "/boot/initrd.img-$kernel.new"
    done
    for path in /initrd.img /initrd.img.old /boot/initrd.img /boot/initrd.img.old \
        /boot/grub/grub.cfg.new /boot/grub/.background_cache.jpeg \
        /boot/grub/.background_cache.png /boot/grub/.background_cache.tga \
        /boot/grub/debian-blueish-wallpaper-640x480.png \
        /boot/grub/debian-blueish-wallpaper-640x480.tga /boot/grub/moreblue-orbit-grub.png; do
        echo "$path"
    done
}
