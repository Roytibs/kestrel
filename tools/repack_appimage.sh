#!/bin/sh
# Rebuild a Kestrel AppImage by repacking a previous release with the current sources.
#
# Usage: tools/repack_appimage.sh BASE.AppImage OUTPUT.AppImage
#
# Why repacking: the original AppImage (embedded Python 3.12 + PySide6) was produced in the
# claude.ai web environment, and that build pipeline is not reproducible locally. Only the
# pure-Python package and the icons change between releases, so we reuse the base AppImage's
# runtime, interpreter and Qt libraries and swap in src/kestrel and the icons.
#
# Requires: squashfs-tools (mksquashfs). The base must be an x86_64 type-2 AppImage.
set -eu
BASE=$(readlink -f "$1"); OUT=$2
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
cp "$BASE" "$WORK/base.AppImage"; chmod +x "$WORK/base.AppImage"
OFFSET=$("$WORK/base.AppImage" --appimage-offset)
(cd "$WORK" && ./base.AppImage --appimage-extract >/dev/null)
R="$WORK/squashfs-root"
PKG=$(dirname "$(find "$R/usr/python/lib" -path '*/site-packages/kestrel/__init__.py' | head -n1)")
cp "$ROOT"/src/kestrel/*.py "$ROOT"/src/kestrel/kestrel.png "$ROOT"/src/kestrel/kestrel.svg "$PKG/"
rm -rf "$PKG/__pycache__"
rm -f "$R/.DirIcon"
cp "$ROOT/src/kestrel/kestrel.png" "$R/kestrel.png"
cp "$ROOT/src/kestrel/kestrel.png" "$R/.DirIcon"
cp "$ROOT/src/kestrel/kestrel.png" "$R/usr/share/icons/hicolor/256x256/apps/kestrel.png"
cp "$ROOT/src/kestrel/kestrel.svg" "$R/usr/share/icons/hicolor/scalable/apps/kestrel.svg"
mksquashfs "$R" "$WORK/fs.sqfs" -root-owned -noappend -comp zstd -quiet >/dev/null
head -c "$OFFSET" "$WORK/base.AppImage" > "$OUT"
cat "$WORK/fs.sqfs" >> "$OUT"
chmod +x "$OUT"
echo "Built $OUT"
