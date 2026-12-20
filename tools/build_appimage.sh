#!/bin/sh
# Build a Kestrel AppImage from scratch with python-appimage (no previous release needed).
#
# Usage: tools/build_appimage.sh [OUTPUT_DIR]      (default: the current directory)
#
# It bundles a manylinux CPython 3.12, PySide6-Essentials from PyPI and this repository's
# package, using the files in recipe/. Needs network access the first time (python-appimage
# downloads the base Python AppImage and appimagetool; pip downloads PySide6), and python3
# with venv. python-appimage is installed in a throwaway virtualenv unless it is on PATH.
#
# The pip PySide6 wheels have no QtPdf Python module: the AppImage shows PDF pages through
# Qt's PDF image plugin (in Essentials). The audio player needs QtMultimedia, which is in
# PySide6-Addons (154 MB installed): only QtMultimedia and its FFmpeg libraries are taken from
# it (~60 MB installed, ~25 MB in the AppImage), added after python-appimage has built the
# image, which is then repacked (needs squashfs-tools). KESTREL_AUDIO=0 leaves them out.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=$(readlink -f "${1:-.}")
VERSION=$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$ROOT/src/kestrel/core.py")
WORK=$(mktemp -d); trap 'rm -rf "$WORK" "$ROOT/src/kestrel_files.egg-info"' EXIT

if command -v python-appimage >/dev/null 2>&1; then
    PA=python-appimage
else
    python3 -m venv "$WORK/venv"
    "$WORK/venv/bin/pip" install -q python-appimage
    PA="$WORK/venv/bin/python-appimage"
fi

cp -r "$ROOT/recipe" "$WORK/recipe"
# the application itself comes from this checkout
printf 'PySide6-Essentials\n%s\n' "$ROOT" > "$WORK/recipe/requirements.txt"
(cd "$WORK" && "$PA" build app -p 3.12 -l manylinux2014_x86_64 "$WORK/recipe")
IMG="$WORK/Kestrel-x86_64.AppImage"

if [ "${KESTREL_AUDIO:-1}" != 0 ]; then
    # audio player: QtMultimedia and FFmpeg from PySide6-Addons, same version as Essentials
    OFFSET=$("$IMG" --appimage-offset)
    (cd "$WORK" && "$IMG" --appimage-extract >/dev/null)
    R="$WORK/squashfs-root"
    SP=$(dirname "$(find "$R" -path '*/site-packages/PySide6/__init__.py' | head -n1)")
    PSV=$(ls -d "$(dirname "$SP")"/pyside6_essentials-*.dist-info | sed 's/.*essentials-\(.*\)\.dist-info/\1/')
    python3 -m venv "$WORK/dl" && "$WORK/dl/bin/pip" download -q --no-deps --only-binary=:all: \
        "PySide6-Addons==$PSV" -d "$WORK/addons"
    python3 - "$WORK"/addons/*.whl "$(dirname "$SP")" <<'PY'
import sys, zipfile
wheel, site = sys.argv[1], sys.argv[2]
def wanted(n):
    if "Quick" in n or "/qml/" in n:
        return False
    return (n.startswith("PySide6/QtMultimedia") or n.startswith("PySide6/Qt/lib/libQt6Multimedia")
            or n.startswith(("PySide6/Qt/lib/libav", "PySide6/Qt/lib/libsw")) or "FFmpegStub" in n
            or n.startswith("PySide6/Qt/plugins/multimedia/"))
z = zipfile.ZipFile(wheel)
names = [n for n in z.namelist() if wanted(n)]
for n in names:
    z.extract(n, site)
    if n.endswith(".so") or ".so." in n:
        import os; os.chmod(os.path.join(site, n), 0o755)
print(f"audio: {len(names)} files from {wheel.rsplit('/', 1)[-1]}")
PY
    mksquashfs "$R" "$WORK/fs.sqfs" -root-owned -noappend -comp zstd -quiet >/dev/null
    head -c "$OFFSET" "$IMG" > "$WORK/audio.AppImage"
    cat "$WORK/fs.sqfs" >> "$WORK/audio.AppImage"
    chmod +x "$WORK/audio.AppImage"
    IMG="$WORK/audio.AppImage"
fi

mkdir -p "$OUT"
mv "$IMG" "$OUT/Kestrel-$VERSION-x86_64.AppImage"
echo "Built $OUT/Kestrel-$VERSION-x86_64.AppImage"
