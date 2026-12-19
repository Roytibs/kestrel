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
# The pip PySide6 wheels have no QtPdf Python module and QtMultimedia is in PySide6-Addons
# (+37 MB): the AppImage shows a PDF as an image of its first page (Qt's PDF image plugin is
# in Essentials) and has no audio player. Installs from the distribution (pacman PySide6) have both.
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
mkdir -p "$OUT"
mv "$WORK/Kestrel-x86_64.AppImage" "$OUT/Kestrel-$VERSION-x86_64.AppImage"
echo "Built $OUT/Kestrel-$VERSION-x86_64.AppImage"
