# Design decisions

The main choices made so far and why they were made. Choices that come from
the 1.5.16–1.5.18 work are marked with their version; the others were reconstructed from
the code and its comments.

## Platform and stack

- **Python + PySide6 widgets.**
  - The project can be modified quickly, and Qt widgets provide native file models
    (`QFileSystemModel`), item views, system move and resize for a frameless window, and
    access to the freedesktop standards.
  - The pip dependency is `PySide6-Essentials`, the smallest PySide6 package. QtSvg, used for
    the icons, is part of it.
- **Linux only.** Devices (UDisks2, lsblk), trash, thumbnails, tags (xattr) and MIME
  associations all follow freedesktop conventions. No portability layer was written.
- **French source texts, English as a translation** (after 1.5.21).
  - Interface texts are written in French in the code and pass through `i18n.tr()`; the
    English texts live in `lang_en.py`, a dict keyed by the French text. No gettext / Qt
    Linguist toolchain: one target language, a dict is enough, and the French texts stay
    readable where they are used.
  - Values go in named placeholders (`tr("{n} fichiers", n=n)`) and counts through
    `tr_n()`, since French and English differ on the plural of 0.
  - The language is fixed at startup (before any window exists), so module-level labels can
    be translated at import; changing it in Options applies at the next start.
  - `tests/test_i18n.py` reads the source: every French-looking literal must go through
    `tr()` (or be marked `# i18n: no`) and every `tr()` text needs an English entry with the
    same placeholders.
  - Docstrings and repository documentation are in English (from 1.5.18).
  - Older `#` comments in the code are still in French.

## Window and navigation

- **Frameless window with tabs in the title bar** (as in File Pilot and browsers).
  - The tab bar is the title bar: dragging empty space moves the window, a double-click
    maximises.
  - `WindowControls` are re-parented into whichever header is in the top-right corner, which
    depends on split orientation and the inspector position.
  - A setting ("Utiliser la barre de titre du système") switches back to native decorations.
- **Two fixed panes.** The second pane always exists and is shown or hidden. This keeps the
  layout code simple and preserves its tabs between toggles.
- **Tab drag-and-drop.** Dragging a tab vertically detaches it and shows drop zones: split
  right, split bottom, or move to the other pane. Horizontal drags still reorder tabs.
- **Closing the last tab closes the window** (1.5.17).
  - Requested behaviour, as in browsers. It applies to middle click, the close button,
    Ctrl+W and the menu, so that every way of closing behaves the same.
  - Locked tabs are protected.
  - In split view, closing the last tab of the right pane closes the split; the left pane's
    last tab is not closable (unchanged).
- **Clicking a tab activates its pane** (1.5.17). Before, activation relied on
  `currentChanged`, which doesn't fire when clicking the tab that is already current. The
  click handler now activates the pane and moves keyboard focus into its view.
- **All commands are `QAction`s.** The menu, the command palette, shortcuts and context menus
  share one registry, so every feature can be found in the palette.

## Performance

- **"Go to" index in a separate process** (`indexer.py`, `nice 10`). The walk has no effect
  on the UI or the GIL. Its output is plain text files, so a search is a fast linear scan.
- **Background services.** Thumbnails, folder statistics and recursive search run in threads
  and send results back with signals. Only the affected rows are repainted, debounced at
  50 ms.
- **`sys.setswitchinterval(0.0005)`** so worker threads hand the GIL back to the UI more often.
- **Own file model instead of `QFileSystemModel`** (1.5.20). Measured: a minimal Qt program
  freezes ~320 ms opening `/usr/lib` and ~1 s on `/usr/bin` with `QFileSystemModel`, while
  `os.scandir` + `stat` lists `/usr/lib` in ~9 ms. `QFileSystemModel` inserts entries in batches
  on the GUI thread and re-sorts after each one. Dolphin avoids this with KIO. `DirModel` is
  flat (one folder), reads small folders directly (25 ms budget) and big ones in a thread, sorts
  once with Python's `sorted()` on precomputed keys, and patches rows from a background re-scan
  when the folder changes. Rewriting Kestrel in Rust was considered and rejected: the bottleneck
  was this Qt component, not Python, and a Rust version would have used the same component.
- **Sorting lives in the model, not the proxy** (1.5.20). `FolderProxy.sort()` forwards to
  `DirModel.sort_entries()`, so the proxy never sorts and only filters. A Python `lessThan`
  is called from C++ once per comparison (~94,000 calls for 5,000 files); one `sorted()` call
  is a few milliseconds.
- **Cached sort keys** (1.5.19, superseded by 1.5.20). `FolderProxy.lessThan` is called from C++ once per
  comparison — about 94,000 times while a 5,000-file folder loads, because `QFileSystemModel`
  re-sorts after each batch and the proxy re-sorts with it. Each file's sort data is computed
  once (`_sort_info`) and cached by node id; the cache is dropped before rows are inserted or
  removed, on reset, and for rows whose data changed (rename, refresh), because node ids can be
  reused. Folder-size and count columns still read the live stats cache.
- **Row pixmap cache at fractional scaling.** At 125/150 % Qt repaints the whole viewport while
  scrolling, so each row is rendered once and blitted afterwards.
- **Custom smooth scrolling.** A spring model with frame-accurate timers, tuned with the
  built-in cadence diagnostic (Ctrl+Shift+F12).

## Look

- **Icons are SVG in the source**, not taken from the system icon theme. The look is the
  same on every desktop and follows the palette. They are written to disk because Qt
  stylesheets can only reference files.
- **A single QSS stylesheet** built from the palette dict. Light and dark themes are two
  dicts.
- **Title-bar buttons** (1.5.16): `#winBtn` and `#winClose` get `padding: 0; margin: 0`,
  because the global `QToolButton { padding: 4px }` rule otherwise adds to the fixed
  46×38 size.
- **Tab close glyph** (1.5.16): a dedicated `tab-close` SVG (2 px stroke) shown in a 20×20
  box, because the generic `close` icon shrunk into 16 px was tiny and blurry.
- **Application icon** (1.5.18): a yellow folder with a blue band and a white bolt.
  - Redrawn taller so it no longer looks squashed.
  - `kestrel.svg` is the source; the PNGs are rendered from it with `tools/render_icon.py`.
  - `tools/make_icon.py` (the first, purple design) is obsolete.

## Integration

- **Follow freedesktop standards rather than inventing storage.**
  - Thumbnails go in the shared `~/.cache/thumbnails`.
  - Tags in `user.xdg.tags`, compatible with KDE.
  - Default applications in `mimeapps.list`.
  - Trash through `QFile.moveToTrash`.
- **MIME associations are resolved in Python** rather than by calling `xdg-mime`, which is
  slow and inconsistent between desktops.
- **AppImage self-install.**
  - On first launch from an AppImage, Kestrel offers to copy itself into `~/.local` and
    register a desktop entry.
  - `clean_env()` removes AppImage variables (`PYTHONHOME`, `LD_LIBRARY_PATH`, …) before
    starting other programs, so they don't inherit the bundled Python and Qt.
- **Devices through UDisks2** (`udisksctl`, `gdbus`), so no root rights are needed.
  - Formatting requires an explicit confirmation checkbox.
  - Tabs open on a volume are moved to the home folder before it is unmounted.
- **Archive extraction is protected against path traversal** (`_safe()`, tar
  `filter="data"`, unsafe zip symlinks dropped). Archives go through a temporary folder so a
  failed extraction leaves nothing behind.

## Build and release

- **AppImage built from scratch** with `tools/build_appimage.sh` (December 2026): python-appimage
  bundles a manylinux CPython 3.12, PySide6-Essentials from PyPI and the package from the
  checkout, with the files in `recipe/`. Essentials rather than the full PySide6: the pip wheels
  have no QtPdf module at all (PDF pages come from Qt's PDF image plugin instead), and of
  PySide6-Addons only QtMultimedia and FFmpeg are copied in, for the audio player
  (96 MB → 105 MB instead of 133 MB with all of Addons). `libQt6Pdf`, needed by the PDF
  image plugin and in no wheel, comes from Qt's own binaries of the same version (+2 MB).
- **`app.py` split into modules** (December 2026), one per top-level part (folder view, pane,
  sidebar, pickers, path bar, transition, small widgets). The split follows the existing
  classes without changing them; the modules import each other without cycles (the back
  references to the main window are type annotations only, under `TYPE_CHECKING`).
- **AppImage built by repacking** (1.5.16 → 1.5.20, still possible).
  - The original AppImage (bundled Python 3.12 + PySide6) was produced in the claude.ai web
    environment, and that pipeline isn't available locally.
  - Releases only change the pure-Python package and the icons, so
    `tools/repack_appimage.sh` reuses the previous AppImage's runtime, interpreter and Qt
    libraries.
  - See [BUILDING.md](BUILDING.md).
- **Version number** in two places: `APP_VERSION` in `src/kestrel/core.py` (shown in the app)
  and `version` in `pyproject.toml`. Bump both, one patch version per release.
