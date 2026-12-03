#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Reconstruct the original DKMS source layout; no installation or DKMS invocation.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
module=sklo-pad-power
archive=/usr/src/linux-source-6.12.tar.xz
output=/usr/src/$module-1.0
tree=
explicit_archive=no
explicit_tree=no
while [ "$#" -gt 0 ]; do
    case "$1" in
        --tree) [ "$#" -ge 2 ] || exit 2; tree=$2; explicit_tree=yes; shift 2 ;;
        --archive) [ "$#" -ge 2 ] || exit 2; archive=$2; explicit_archive=yes; shift 2 ;;
        --output) [ "$#" -ge 2 ] || exit 2; output=$2; shift 2 ;;
        *) echo "usage: $0 [--tree DIR | --archive FILE] [--output DIR]" >&2; exit 2 ;;
    esac
done
die() { echo "E: $*" >&2; exit 1; }
[ -n "$output" ] || die 'empty output'
while [ "${output%/}" != "$output" ] && [ "$output" != / ]; do output=${output%/}; done
[ "$explicit_tree" = no ] || [ -n "$tree" ] || die 'empty tree'
[ ! -e "$output" ] && [ ! -L "$output" ] || die "output already exists: $output"
parent=$(dirname -- "$output")
[ -d "$parent" ] || die "output parent must exist: $parent"
[ "$explicit_tree" = no ] || [ "$explicit_archive" = no ] || die 'choose tree or archive'
work=$(mktemp -d "$parent/.sklo-prepare.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -- "$work/base" "$work/result"
tab=$(printf '\t')
if [ "$explicit_tree" = no ]; then
    if [ "$explicit_archive" = no ]; then
        [ "$(dpkg-query -W -f='${Version}' linux-source-6.12)" = 6.12.118-1 ] || die 'requires Debian linux-source-6.12 6.12.118-1'
    fi
    [ "$(sha256sum <"$archive" | cut -d ' ' -f1)" = 17cab14f737ae8cd261506833b1a88925777f59ee977e38a8c916909108ef131 ] || die 'unexpected Debian source archive SHA-256'
    cut -f2 "$here/source-files.tsv" | sed 's|^|linux-source-6.12/|' >"$work/tar-list"
    if [ -s "$work/tar-list" ]; then
        tar -xJf "$archive" -C "$work/base" -T "$work/tar-list"
    fi
    tree=$work/base/linux-source-6.12
else
    [ -f "$tree/Makefile" ] || die 'missing kernel Makefile'
    [ "$(sha256sum <"$tree/Makefile" | cut -d ' ' -f1)" = 48fedb21f48d612d9157fc6bf8ab8c3a8df095a338731b04e21e743954d8865a ] || die 'unexpected kernel Makefile SHA-256'
    for pair in 'VERSION = 6' 'PATCHLEVEL = 12' 'SUBLEVEL = 118'; do
        grep -Fxq "$pair" "$tree/Makefile" || die 'requires Linux 6.12.118'
    done
fi
# Each selected source is pinned by its original Debian file digest, including unchanged files.
mkdir -- "$work/kernel"
while IFS="$tab" read -r hash source dest; do
    [ -f "$tree/$source" ] && [ ! -L "$tree/$source" ] || die "missing source: $source"
    [ "$(sha256sum <"$tree/$source" | cut -d ' ' -f1)" = "$hash" ] || die "wrong source: $source"
    mkdir -p -- "$work/kernel/$(dirname -- "$source")"
    cp -p -- "$tree/$source" "$work/kernel/$source"
done <"$here/source-files.tsv"
for p in "$here"/patches/*.patch; do
    [ -f "$p" ] || continue
    (cd -- "$work/kernel"; patch --batch --forward --fuzz=0 -p1 <"$p")
done
while IFS="$tab" read -r hash source dest; do
    mkdir -p -- "$work/result/$(dirname -- "$dest")"
    cp -p -- "$work/kernel/$source" "$work/result/$dest"
done <"$here/source-files.tsv"
if [ -d "$here/files" ]; then cp -a -- "$here/files/." "$work/result/"; fi
# Repository-owned build metadata has an SPDX notice. Remove only the new first
# line in the reconstructed snapshot to reproduce the original tablet bytes.
while IFS= read -r dest; do
    [ -n "$dest" ] || continue
    [ "$(head -n 1 -- "$work/result/$dest")" = '# SPDX-License-Identifier: GPL-2.0-only' ] || die "missing SPDX: $dest"
    sed -i '1d' "$work/result/$dest"
done <"$here/licensed-build-files.list"
[ ! -e "$output" ] && [ ! -L "$output" ] || die 'output appeared during preparation'
mv -T -- "$work/result" "$output"
printf 'Prepared %s at %s (no DKMS actions)\n' "$module" "$output"
