# Building

## Python package

```sh
pip install .            # installs the `kestrel` command
python -m build          # builds a wheel and sdist in dist/ (needs the `build` package)
```

## AppImage

Kestrel ships as an x86_64 type-2 AppImage. It contains:

```
AppRun                      → usr/python/bin/python3.12 -I -m kestrel "$@"
kestrel.desktop, kestrel.png, .DirIcon
usr/python/                 bundled CPython 3.12 + PySide6
usr/python/lib/python3.12/site-packages/kestrel/   the application
usr/share/icons/hicolor/{256x256,scalable}/apps/kestrel.{png,svg}
```

### Building from scratch (current method)

```sh
tools/build_appimage.sh [OUTPUT_DIR]     # → OUTPUT_DIR/Kestrel-<version>-x86_64.AppImage
```

It runs [python-appimage](https://github.com/niess/python-appimage) (installed in a throwaway
virtualenv unless already on `PATH`) with the files in `recipe/`: a manylinux CPython 3.12,
PySide6-Essentials from PyPI, and the `kestrel` package built from the checkout. It needs
network access (the base Python AppImage, appimagetool and the wheels) and takes well under a
minute once downloaded. The result is about 74 MB: `tools/prune_pyside.py` leaves out the
parts of PySide6-Essentials Kestrel never loads (QML, Quick, Designer, Qt's tools, unused
plugins and translations), keeping every library of `Qt/lib` that a kept file needs (its ELF
`NEEDED` entries, followed transitively, read with `readelf`); the build fails if a kept file
needs a missing bundled library. `recipe/entrypoint.sh` starts the interpreter itself with
`exec` (python-appimage's `usr/bin/python` wrapper is a second shell).

At run time, `src/kestrel/qtcache.py` keeps a copy of what every start loads outside the
AppImage (`~/.cache/Kestrel/qt/<key>/`, ~95 MB): a mounted AppImage is read through FUSE,
afresh at each launch, which cost about 125 ms of a ~390 ms start. The copy is made 20 s after
the first launch of an AppImage and used from the next one; `KESTREL_NO_QT_CACHE=1` turns it
off.

Compared with the distribution's PySide6:
- **PDF pages**: the pip wheels have no QtPdf Python module. The inspector then reads every
  page through Qt's PDF image plugin (in Essentials), rendered as they scroll into view;
  only QtPdf's text selection is missing. That plugin needs `libQt6Pdf.so.6`, which no PyPI
  wheel has (without it the plugin silently fails to load, unless the system happens to have
  Qt's own): the script takes it from Qt's binaries of the same version on download.qt.io
  (`extensions/qtpdf`, checked by SHA-1, +2 MB). `KESTREL_PDF=0` skips that step.
- **Checked on a machine without Qt**: the `AppImage` workflow (release tags, or run by
  hand) builds the image on Ubuntu and runs the test suites with its embedded Python.
- **Audio player**: QtMultimedia is in PySide6-Addons (154 MB installed). After
  python-appimage has built the image, the script extracts it, adds only QtMultimedia and its
  FFmpeg libraries from the Addons wheel of the same version (+10 MB to the AppImage) and
  repacks it with `mksquashfs` (squashfs-tools). `KESTREL_AUDIO=0` skips that step. The
  player needs the system's PulseAudio (or PipeWire's pulse) library; without it the
  inspector shows no player.

### Repacking a previous release

The first AppImages were built in the claude.ai web environment, and that pipeline is not
reproducible locally. Releases only change the `kestrel` package and the icons, so a new
AppImage is made by swapping those into the previous release:

```sh
# needs squashfs-tools (mksquashfs)
tools/repack_appimage.sh Kestrel-1.5.17-x86_64.AppImage Kestrel-1.5.18-x86_64.AppImage
```

The script:
1. extracts the base AppImage;
2. copies `src/kestrel/*.py` and the icons into it;
3. rebuilds the squashfs image with zstd compression (same as the original);
4. puts the base AppImage's runtime in front of it.

Keep at least one AppImage around as the base. If the bundled Python or PySide6 must change
(a new dependency, a Qt update), a full build is needed instead.

### Release checklist

1. Bump `APP_VERSION` in `src/kestrel/core.py` and `version` in `pyproject.toml`, and add the
   release to `recipe/kestrel.appdata.xml`.
2. Update `CHANGELOG.md`.
3. If the icon changed, run `python3 tools/render_icon.py` to regenerate the PNGs.
4. Build with `tools/build_appimage.sh`.
5. Check it: `./Kestrel-X-x86_64.AppImage --appimage-extract` and compare it with `src/`, then
   run it once with `QT_QPA_PLATFORM=offscreen` to check that it starts.

### The recipe

`recipe/` holds the python-appimage recipe: `entrypoint.sh`, `requirements.txt`, the desktop
file, the AppStream metadata and the icon. `tools/build_appimage.sh` copies it and adds this
checkout to `requirements.txt`, since the recipe alone only lists PySide6.
