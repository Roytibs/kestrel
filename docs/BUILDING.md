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

### Repacking a previous release (current method)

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
4. Build with `tools/repack_appimage.sh`.
5. Check it: `./Kestrel-X-x86_64.AppImage --appimage-extract` and compare it with `src/`, then
   run it once with `QT_QPA_PLATFORM=offscreen` to check that it starts.

### Building from scratch (not yet done)

`recipe/` contains the files for a
[python-appimage](https://github.com/niess/python-appimage) recipe: `entrypoint.sh`,
`requirements.txt`, the desktop file, the AppStream metadata and the icon. Something like
`python-appimage build app -p 3.12 recipe` should work but hasn't been tested. Before that,
`requirements.txt` must point at a wheel built from this repository, or at the repository
itself.
