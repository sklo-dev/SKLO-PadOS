#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Behavioral fixtures only. No installed system paths are modified or executed.
set -euo pipefail
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/sklo-offline-test.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }

# Simulate deferred dracut module copying with the supplied queue implementation.
# Only absolute source/data paths are redirected to fixtures.
mkdir -p "$work/conf/hooks" "$work/conf/sklo-boot/identity" "$work/dmi" "$work/root/usr/lib/firmware/i915"
printf 'fixture-vendor\n' >"$work/dmi/sys_vendor"
printf 'fixture-product\n' >"$work/dmi/product_name"
printf '12345678-1234-1234-1234-123456789abc\n' >"$work/dmi/product_uuid"
cp "$work/dmi/"* "$work/conf/sklo-boot/identity/"
cp "$repo/ref/_usr_share_initramfs-tools_hook-functions" "$work/hook-functions"
cat >>"$work/hook-functions" <<'EOF'
_call_dracut_install() {
    for module in "$@"; do
        [ "$module" = i915 ] || continue
        mkdir -p "$DESTDIR/usr/lib/firmware/i915" "$DESTDIR/lib/modules/fixture/kernel"
        touch "$DESTDIR/usr/lib/firmware/i915/deferred.bin" "$DESTDIR/lib/modules/fixture/kernel/i915.ko"
    done
}
hidden_dep_add_modules() { :; }
EOF
sed -e "s|/usr/share/initramfs-tools/hook-functions|$work/hook-functions|g" \
    -e "s|/sys/class/dmi/id/|$work/dmi/|g" \
    "$repo/files/etc/initramfs-tools/hooks/zz-sklo-strip-i915-fw" >"$work/strip"
chmod +x "$work/strip"
touch "$work/root/usr/lib/firmware/i915/a.bin.xz" "$work/root/usr/lib/firmware/i915/b.bin.zst"
touch "$work/root/usr/lib/firmware/keep.bin"
ln -s usr/lib "$work/root/lib"
echo i915 >"$work/queue"
DESTDIR="$work/root" CONFDIR="$work/conf" __MODULES_TO_ADD="$work/queue" \
    version=fixture verbose=n "$work/strip" >"$work/strip.log"
[[ -f $work/root/lib/modules/fixture/kernel/i915.ko ]] || fail 'модуль не скопійовано'
[[ ! -s $work/queue ]] || fail 'чергу не спорожнено'
[[ -z $(find "$work/root/usr/lib/firmware/i915" -type f -print) ]] || fail 'firmware залишилася'
[[ -f $work/root/usr/lib/firmware/keep.bin ]] || fail 'сторонню firmware видалено'
pass 'черга модулів оброблена перед strip; usrmerge й стиснена firmware'
# Empty queue and the only local hook: use both real vendor functions.
# Redirect dracut to a tripwire; neither function should invoke it for i915 alone.
cp "$work/strip" "$work/conf/hooks/zz-sklo-strip-i915-fw"
[[ -z $(CONFDIR="$work/conf" "$work/strip" prereqs) ]] || fail 'prereqs не порожній'
cat >"$work/dracut-tripwire" <<'EOF'
#!/bin/sh
echo unexpected >&2
exit 99
EOF
chmod +x "$work/dracut-tripwire"
sed "s|/usr/lib/dracut/dracut-install|$work/dracut-tripwire|g" \
    "$repo/ref/_usr_share_initramfs-tools_hook-functions" >"$work/hook-functions-real"
sed "s|$work/hook-functions|$work/hook-functions-real|g" "$work/strip" >"$work/strip-empty"
chmod +x "$work/strip-empty"
touch "$work/root/lib/modules/fixture/modules.builtin"
touch "$work/root/usr/lib/firmware/i915/stock.bin"
: >"$work/queue"
DESTDIR="$work/root" CONFDIR="$work/conf" __MODULES_TO_ADD="$work/queue" \
    version=fixture verbose=n "$work/strip-empty" >"$work/empty.log" 2>&1
[[ ! -s $work/queue && ! -e $work/root/usr/lib/firmware/i915/stock.bin &&
   -f $work/root/lib/modules/fixture/kernel/i915.ko &&
   -f $work/root/usr/lib/firmware/keep.bin ]] || fail 'empty queue / only local hook'
pass 'strip: єдиний local hook, порожні prereqs і черга; реальні apply/hidden_dep'
touch "$work/root/usr/lib/firmware/i915/keep-on-mismatch.bin"
echo mismatch >"$work/dmi/product_name"
DESTDIR="$work/root" CONFDIR="$work/conf" "$work/strip" >"$work/mismatch.log" 2>&1
[[ -f $work/root/usr/lib/firmware/i915/keep-on-mismatch.bin ]] || fail 'DMI guard'
pass 'інший DMI: firmware збережено'
# Verify dependencies include even a hook whose name sorts AFTER zz-sklo.
touch "$work/conf/hooks/zzz-later"
chmod +x "$work/conf/hooks/zzz-later"
CONFDIR="$work/conf" "$work/strip" prereqs | grep -qx zzz-later || fail 'порядок local hooks'
pass 'strip залежить від усіх інших local hooks'

# GRUB generator: shell-compatible subset evaluated with GRUB's set emulated.
sh "$repo/files/etc/grub.d/06_sklo_colors" >"$work/grub-colors"
check_colors() (
    local expected=$1 style=$2 seconds=$3 record=$4 once=$5
    timeout_style=$style timeout=$seconds recordfail=$record sklo_menu=$once
    set() { export "$1"; }
    . "$work/grub-colors"
    [[ $color_normal = "$expected" && $menu_color_normal = white/black &&
       $menu_color_highlight = black/light-gray ]]
)
check_colors black/black hidden 0 0 0 || fail 'звичайні кольори'
check_colors white/black menu 30 0 1 || fail 'аварійне меню'
check_colors white/black hidden 30 1 0 || fail recordfail
check_colors white/black hidden 0 0 1 || fail 'одноразове меню'
check_colors white/black '' 0 0 0 || fail 'невідомий стиль'
pass 'GRUB: чорний лише звичайний hidden/0, меню й recordfail читабельні'
# Canonical root and syntax-invalid hooks.
cp "$work/conf/sklo-boot/identity/product_name" "$work/dmi/product_name"
ln -s "$work/root" "$work/root-alias"
touch "$work/root/usr/lib/firmware/i915/canonical.bin"
DESTDIR="$work/root-alias" CONFDIR="$work/conf" __MODULES_TO_ADD="$work/queue" \
    version=fixture verbose=n "$work/strip" >"$work/canonical.log"
[[ ! -e $work/root/usr/lib/firmware/i915/canonical.bin ]] || fail 'канонічний DESTDIR'
printf 'if then\n' >"$work/conf/hooks/broken"
chmod +x "$work/conf/hooks/broken"
CONFDIR="$work/conf" "$work/strip" prereqs >"$work/prereqs"
grep -qx zzz-later "$work/prereqs" || fail 'valid prereq'
if grep -qx broken "$work/prereqs"; then fail 'зламаний prereq'; fi
pass 'strip: канонічний DESTDIR і відсів синтаксично зламаних хуків'
# An escaped firmware directory must never remove data outside the image.
mkdir -p "$work/outside" "$work/escaped/lib/firmware"
touch "$work/outside/protected.bin"
ln -s "$work/outside" "$work/escaped/lib/firmware/i915"
if DESTDIR="$work/escaped" CONFDIR="$work/conf" __MODULES_TO_ADD="$work/queue" \
    version=fixture verbose=n "$work/strip" >"$work/escape.log" 2>&1; then
    fail 'escaped firmware directory accepted'
fi
[[ -f $work/outside/protected.bin ]] || fail 'outside firmware removed'
pass 'strip: відхиляє вихід за DESTDIR, зовнішній файл збережено'
# Atomic replacement: retain old file if source copy, compare or rename fails.
(
    source "$repo/deploy/common.sh"
    mkdir -p "$work/atomic"
    a="$work/atomic"
    printf 'old\n' >"$a/target"
    printf 'new\n' >"$a/source"
    if atomic_replace "$a/missing" "$a/target" 0644; then fail 'missing source'; fi
    grep -qx old "$a/target" || fail 'copy failure removed old file'
    if (cmp() { return 1; }; atomic_replace "$a/source" "$a/target" 0644); then fail 'cmp failure'; fi
    grep -qx old "$a/target" || fail 'cmp failure removed old file'
    if (mv() { return 1; }; atomic_replace "$a/source" "$a/target" 0644); then fail 'mv failure'; fi
    grep -qx old "$a/target" || fail 'mv failure removed old file'
    atomic_replace "$a/source" "$a/target" 0644 || fail 'atomic replace'
    cmp -s "$a/source" "$a/target" || fail 'atomic bytes'
    [[ $(stat -c %a "$a/target") = 644 ]] || fail mode
    ln -s nonexistent "$a/link"
    atomic_replace "$a/link" "$a/target" || fail 'atomic symlink'
    [[ -L $a/target && $(readlink "$a/target") = nonexistent ]] || fail 'atomic link'
    atomic_replace "$a/source" "$a/target" || fail 'replace symlink with file'
    [[ ! -L $a/target ]] && cmp -s "$a/source" "$a/target" || fail 'symlink replacement'
    [[ -z $(find "$a" -name '*.sklo-restore.*' -print) ]] || fail 'temporary leak'
    [[ $(target_mode /etc/default/grub.d/99-sklo-boot.cfg) = 0644 &&
       $(target_mode /etc/grub.d/06_sklo_colors) = 0755 &&
       $(target_mode /etc/initramfs-tools/sklo-boot/identity/product_uuid) = 0600 ]] || fail 'target modes'
    mkdir "$a/staged"
    stage_config "$a/staged" "$work/conf/sklo-boot/identity" >/dev/null
    [[ $(stat -c %a "$a/staged/hooks/zz-sklo-strip-i915-fw") = 755 &&
       $(stat -c %a "$a/staged/sklo-boot/identity/product_uuid") = 600 ]] || fail 'stage modes'
    [[ $(find "$a/staged" -type f | wc -l) = 4 &&
       ! -e $a/staged/scripts && ! -e $a/staged/sklo-boot/theme ]] || fail 'stage contains more than P3.3'
    all_targets >"$a/targets"
    grep -Fxq /etc/initramfs-tools/hooks/zz-sklo-strip-i915-fw "$a/targets" || fail 'strip target'
    [[ $(grep -c '^/etc/initramfs-tools/' "$a/targets") = 4 ]] || fail 'extra initramfs targets'
)
pass 'атомарна заміна: відмова copy/cmp/mv зберігає старе; симлінки та явні права'

# Identity checks against synthetic DMI, never actual device identifiers.
sed "s|/sys/class/dmi/id/|$work/dmi/|g" "$repo/deploy/common.sh" >"$work/common-fixture.sh"
(
    source "$work/common-fixture.sh"
    check_identity "$work/conf/sklo-boot/identity"
)
cp -a "$work/conf/sklo-boot/identity" "$work/bad-identity"
printf 'wrong-product\n' >"$work/bad-identity/product_name"
if (source "$work/common-fixture.sh"; check_identity "$work/bad-identity") >"$work/identity-mismatch.log" 2>&1; then
    fail 'identity mismatch accepted'
fi
cp "$work/dmi/product_name" "$work/bad-identity/product_name"
printf '00000000-0000-0000-0000-000000000000\n' >"$work/bad-identity/product_uuid"
cp "$work/bad-identity/product_uuid" "$work/dmi/product_uuid"
if (source "$work/common-fixture.sh"; check_identity "$work/bad-identity") >"$work/identity-uuid.log" 2>&1; then
    fail 'zero UUID accepted'
fi
cp "$work/conf/sklo-boot/identity/product_uuid" "$work/dmi/product_uuid"
pass 'identity: точний DMI прийнято, незбіг і нульовий UUID відхилено'

# Verify the stock image contract without performing any real archive extraction.
archive="$work/archive"
mkdir -p "$archive/scripts/init-top" "$archive/scripts/init-premount" \
    "$archive/usr/share/plymouth/themes/sklo-pad" "$archive/etc/plymouth" "$work/image-bin"
cp "$repo/ref/_usr_share_initramfs-tools_scripts_init-top_udev" "$archive/scripts/init-top/udev"
cp "$repo/ref/_usr_share_initramfs-tools_scripts_init-premount_plymouth" "$archive/scripts/init-premount/plymouth"
cp -a "$repo/theme/." "$archive/usr/share/plymouth/themes/sklo-pad/"
cp "$repo/ref/_etc_plymouth_plymouthd.conf" "$archive/etc/plymouth/plymouthd.conf"
# Representative stock binaries/renderers; not mandatory for the new contract.
mkdir -p "$archive/usr/sbin" "$archive/usr/bin" "$archive/usr/lib/x86_64-linux-gnu/plymouth/renderers"
touch "$archive/usr/sbin/plymouthd" "$archive/usr/bin/plymouth" \
    "$archive/usr/lib/x86_64-linux-gnu/plymouth/renderers/"{drm,frame-buffer}.so
cat >"$work/image-bin/lsinitramfs" <<'EOF'
#!/bin/bash
set -eu
cd "$FIXTURE_ARCHIVE"
find . -mindepth 1 -printf '%P\n'
EOF
cat >"$work/image-bin/unmkinitramfs" <<'EOF'
#!/bin/bash
set -eu
if [[ ${FIXTURE_FLAT:-0} = 1 ]]; then
    mkdir -p "$2"
    cp -a "$FIXTURE_ARCHIVE/." "$2/"
else
    mkdir -p "$2/main"
    cp -a "$FIXTURE_ARCHIVE/." "$2/main/"
fi
EOF
chmod +x "$work/image-bin/"*
export FIXTURE_ARCHIVE="$archive"
export PATH="$work/image-bin:$PATH"
touch "$work/fixture.img"
for kernel in 6.12.118+deb13-amd64 6.12.118-sklocp1; do
    mkdir -p "$archive/usr/lib/modules/$kernel/kernel/drivers/gpu/drm/i915"
    touch "$archive/usr/lib/modules/$kernel/kernel/drivers/gpu/drm/i915/i915.ko.xz"
    "$repo/deploy/verify-image.sh" "$work/fixture.img" "$kernel" >"$work/verify-$kernel.log"
done
FIXTURE_FLAT=1 "$repo/deploy/verify-image.sh" "$work/fixture.img" 6.12.118-sklocp1 >"$work/verify-flat.log"
pass 'verify-image: штатний мінус firmware прийнято для обох ядер і двох структур розпакування'
verify_reject() {
    local expected=$1
    if "$repo/deploy/verify-image.sh" "$work/fixture.img" 6.12.118-sklocp1 >"$work/verify-bad.log" 2>&1; then
        fail "verifier не відхилив: $expected"
    fi
    grep -Fq "$expected" "$work/verify-bad.log" || { cat "$work/verify-bad.log"; fail "не та причина: $expected"; }
}
mkdir -p "$archive/usr/lib/firmware/i915"
for name in forbidden.bin forbidden.bin.xz forbidden.bin.zst; do
    touch "$archive/usr/lib/firmware/i915/$name"
    verify_reject 'i915 firmware залишилося'
    rm "$archive/usr/lib/firmware/i915/$name"
done
module=usr/lib/modules/6.12.118-sklocp1/kernel/drivers/gpu/drm/i915/i915.ko.xz
mv "$archive/$module" "$work/missing-module"
verify_reject 'немає i915.ko'
mv "$work/missing-module" "$archive/$module"
pass 'verify-image: відхиляє firmware і відсутній модуль саме потрібного ядра'
# Generate all three historical early-start paths from the component names.
for suffix in plymouth stock-udev; do
    entries=("scripts/sklo-$suffix")
    if [[ $suffix = plymouth ]]; then entries+=("scripts/init-top/00-sklo-$suffix"); fi
    for entry in "${entries[@]}"; do
        touch "$archive/$entry"
        verify_reject 'залишилися скрипти П3.2'
        rm "$archive/$entry"
    done
done
pass 'verify-image: відхиляє всі три залишкові скрипти П3.2'
for entry in scripts/init-top/udev scripts/init-premount/plymouth; do
    mv "$archive/$entry" "$work/original-script"
    # If absent, the new criterion explicitly permits this.
    "$repo/deploy/verify-image.sh" "$work/fixture.img" 6.12.118-sklocp1 >"$work/verify-optional.log"
    printf 'non-stock\n' >"$archive/$entry"
    verify_reject "нештатний $entry"
    mv "$work/original-script" "$archive/$entry"
done
pass 'verify-image: наявні штатні udev/Plymouth звіряє побайтно; відсутність дозволена'
config=etc/plymouth/plymouthd.conf
mv "$archive/$config" "$work/original-config"
verify_reject 'має бути один штатний'
printf '[Daemon]\nTheme=other\n' >"$archive/$config"
verify_reject 'інша тема'
mv "$work/original-config" "$archive/$config"
entry=usr/share/plymouth/themes/sklo-pad/sklo-pad.plymouth
mv "$archive/$entry" "$work/original-theme"
verify_reject "немає $entry"
mv "$work/original-theme" "$archive/$entry"
pass 'verify-image: відхиляє відсутню/іншу конфігурацію теми та відсутню тему'
echo 'Офлайн-фікстури пройдено. Реальний initrd та завантаження тут не перевірялися.'
