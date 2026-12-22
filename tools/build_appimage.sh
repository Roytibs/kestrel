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
# After python-appimage has built the image, two parts PySide6-Essentials lacks are added, the
# parts of Qt Kestrel never loads are removed (tools/prune_pyside.py) and the image is repacked
# (needs squashfs-tools, readelf, and 7z or bsdtar):
# - the audio player: QtMultimedia and its FFmpeg libraries from the PySide6-Addons wheel of
#   the same version (154 MB installed; this part ~60 MB, +10 MB to the AppImage);
#   KESTREL_AUDIO=0 leaves it out;
# - PDF pages: libQt6Pdf, which Qt's PDF image plugin (in Essentials) needs and no PyPI wheel
#   has, from Qt's own binaries of the same version on download.qt.io (+2 MB);
#   KESTREL_PDF=0 leaves it out. The pip wheels have no QtPdf Python module either: the
#   inspector shows PDF pages through that image plugin.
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
    if [ -n "${GITHUB_TOKEN:-}" ]; then
        # python-appimage asks api.github.com for its base images without authentication:
        # CI machines share their addresses and hit the anonymous rate limit. With a token
        # (the workflow passes its own), its requests to the API carry it.
        SITE=$("$WORK/venv/bin/python" -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
        cat > "$SITE/sitecustomize.py" <<'PYEOF'
import os
import urllib.request


class _GitHubToken(urllib.request.BaseHandler):
    def http_request(self, req):
        if req.host == "api.github.com" and not req.has_header("Authorization"):
            req.add_unredirected_header("Authorization", "Bearer " + os.environ["GITHUB_TOKEN"])
        return req

    https_request = http_request


urllib.request.install_opener(urllib.request.build_opener(_GitHubToken()))
PYEOF
    fi
fi

cp -r "$ROOT/recipe" "$WORK/recipe"
# the application itself comes from this checkout
printf 'PySide6-Essentials\n%s\n' "$ROOT" > "$WORK/recipe/requirements.txt"
(cd "$WORK" && "$PA" build app -p 3.12 -l manylinux2014_x86_64 "$WORK/recipe")
IMG="$WORK/Kestrel-x86_64.AppImage"

AUDIO=${KESTREL_AUDIO:-1}; PDF=${KESTREL_PDF:-1}
OFFSET=$("$IMG" --appimage-offset)
(cd "$WORK" && "$IMG" --appimage-extract >/dev/null)
R="$WORK/squashfs-root"
SP=$(dirname "$(find "$R" -path '*/site-packages/PySide6/__init__.py' | head -n1)")
PSV=$(ls -d "$(dirname "$SP")"/pyside6_essentials-*.dist-info | sed 's/.*essentials-\(.*\)\.dist-info/\1/')

if [ "$AUDIO" != 0 ]; then
    # audio player: QtMultimedia and FFmpeg from PySide6-Addons, same version as Essentials
    python3 -m venv "$WORK/dl" && "$WORK/dl/bin/pip" download -q --no-deps --only-binary=:all: \
        "PySide6-Addons==$PSV" -d "$WORK/addons"
    python3 - "$WORK"/addons/*.whl "$(dirname "$SP")" <<'PY'
import os, sys, zipfile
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
        os.chmod(os.path.join(site, n), 0o755)
print(f"audio: {len(names)} files from {wheel.rsplit('/', 1)[-1]}")
PY
fi

if [ "$PDF" != 0 ]; then
    # PDF pages: Qt's PDF image plugin is in Essentials but needs libQt6Pdf, which no PyPI
    # wheel has. Take it from Qt's own binaries of the same version (checked by SHA-1).
    python3 - "$PSV" "$WORK/qtpdf.7z" <<'PY'
import hashlib, re, sys, urllib.request, xml.etree.ElementTree as ET
ver, out = sys.argv[1], sys.argv[2]
base = f"https://download.qt.io/online/qtsdkrepository/linux_x64/extensions/qtpdf/{ver.replace('.', '')}/"
get = lambda url: urllib.request.urlopen(url, timeout=60).read()
builds = sorted(set(re.findall(r'href="(\d+)/"', get(base).decode())), key=int)
if not builds:
    sys.exit(f"no Qt PDF {ver} build at {base}")
repo = f"{base}{builds[-1]}/x86_64/"
pkg = next(p for p in ET.fromstring(get(repo + "Updates.xml")).iter("PackageUpdate")
           if p.findtext("Name").endswith("linux_gcc_64"))
name, version = pkg.findtext("Name"), pkg.findtext("Version")
archive = pkg.findtext("DownloadableArchives").split(",")[0].strip()
url = f"{repo}{name}/{version}{archive}"
data = get(url)
if hashlib.sha1(data).hexdigest() != get(url + ".sha1").decode().split()[0]:
    sys.exit(f"SHA-1 mismatch for {url}")
open(out, "wb").write(data)
print(f"pdf: {url.rsplit('/', 1)[-1]}")
PY
    # only the library file itself (the archive's chained symlinks upset 7z), then its soname link
    mkdir -p "$WORK/qtpdf"
    if command -v bsdtar >/dev/null 2>&1; then
        bsdtar -xf "$WORK/qtpdf.7z" -C "$WORK/qtpdf" 'lib/libQt6Pdf.so.6.*'
    else
        7z x -y -o"$WORK/qtpdf" "$WORK/qtpdf.7z" 'lib/libQt6Pdf.so.6.*' >/dev/null
    fi
    LIB=$(ls "$WORK"/qtpdf/lib/libQt6Pdf.so.6.* | head -n1)
    cp "$LIB" "$SP/Qt/lib/"
    ln -sf "$(basename "$LIB")" "$SP/Qt/lib/libQt6Pdf.so.6"
    echo "pdf: $(basename "$LIB")"
fi

# the parts of PySide6-Essentials Kestrel never loads (QML, Quick, Designer, Qt's tools…)
python3 "$ROOT/tools/prune_pyside.py" "$(dirname "$SP")"

# the version in the menu entry: AppImage managers (Shelly…) show it and compare it with the
# latest release
for d in "$R"/*.desktop; do
    sed -i '/^X-AppImage-Version=/d' "$d"
    printf 'X-AppImage-Version=%s\n' "$VERSION" >> "$d"
done

mksquashfs "$R" "$WORK/fs.sqfs" -root-owned -noappend -comp zstd -quiet >/dev/null
head -c "$OFFSET" "$IMG" > "$WORK/full.AppImage"
cat "$WORK/fs.sqfs" >> "$WORK/full.AppImage"
chmod +x "$WORK/full.AppImage"
IMG="$WORK/full.AppImage"

mkdir -p "$OUT"
mv "$IMG" "$OUT/Kestrel-$VERSION-x86_64.AppImage"
echo "Built $OUT/Kestrel-$VERSION-x86_64.AppImage"
