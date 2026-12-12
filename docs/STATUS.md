# Project status — December 2026

**Version 1.5.19.** Installed and used by its author as an AppImage.

## History

- **Up to 1.5.15.** Developed in the claude.ai web environment and released as AppImages.
  Individual changes were not recorded.
- **1.5.16 → 1.5.18.** Developed locally with Claude Code:
  - title-bar button alignment;
  - tab close glyph;
  - closing the last tab closes the window;
  - clicking a tab activates its pane in split view;
  - new application icon.
  
  See [CHANGELOG.md](../CHANGELOG.md).
- **1.5.18.** Code published to Git for the first time. All docstrings translated to or
  written in English, and the repository documented.

## What works

Everything listed in the README's feature list is implemented and in daily use. The
headless smoke test (`tests/test_app.py`) covers:

- filtering, sorting and "Go to";
- tabs and split view;
- batch rename;
- archives;
- devices (with fake `lsblk` / `udisksctl`);
- the sidebar;
- the inspector.

## Known issues

### Tests
- **`tests/test_app.py` is not isolated from the host.** The "Go to" index also scans
  `/media`, `/mnt` and `/run/media`. On a machine with real drives mounted there, the
  `Aller à 'rapport'` assertion fails because real folders rank above the test file.
  - Fix: make the index roots configurable (or derive them from `HOME`) and point them at the
    temporary folder in the test.

### Behaviour
- In split view, closing the last tab of the **left** pane does nothing. The right pane
  closes the split in the same situation. A possible improvement: move the right pane's tabs
  to the left and close the split.
- The theme, GPU rendering and native title bar settings only take effect after a restart.
- A reopened tab (Ctrl+Shift+T) loses its back/forward history, and the closed-tab list has
  no size limit.
- With multiple items selected, the Permissions tab shows the first item's mode and applies it
  to all of them. Folders and files are treated the same.
- Batch rename with no selection includes hidden files even when they are hidden in the view.
- The tab drag MIME data only contains pane and index numbers. A tab dropped from another
  Kestrel window would be read incorrectly.

### Possible UI freezes
- **Large folders freeze the UI while they load** (~595 ms for `/usr/lib`, 5,000 entries;
  ~700 ms for `/usr/bin`, measured headless). Most of it is Qt's `QFileSystemModel`: a minimal
  Qt program without any Kestrel code freezes ~320 ms on `/usr/lib` and ~1 s on `/usr/bin`,
  while listing `/usr/lib` from Python takes ~9 ms. Dolphin does not have the problem because
  it uses KIO, which loads in the background. Rewriting in another language would not change
  this, since the same Qt component would be used. The planned fix is a custom file model
  (folder listed in a worker thread, sorted once, inserted in one go) — work in progress on a
  separate branch.
- Each folder change costs a fixed ~50–80 ms even for tiny folders (rows are painted about
  four times while the view settles, and the proxy's data cache is cleared on every model
  signal).
- Deleting permanently (`shutil.rmtree`) and moving to the trash run on the UI thread.
- Building the context menu calls `kdeconnect-cli` (timeout 1.5 s).
- The "Go to" search runs on the UI thread. It is fast in practice, but has no upper bound.
- Copies can only be cancelled between files, not in the middle of a large file.

### Code health
- `SKIP_DIRS` in `core.py` and `SKIP` in `indexer.py` are duplicated and differ.
  - Both skip any folder named `dev`, `run`, `sys`, `proc` or `snap` at any depth, so for
    example `~/dev` is never indexed.
  - `".local/share/Trash"` can never match, because only single folder names are compared.
- View mode numbering differs between `set_mode` (0 details, 1 thumbnails, 2 list) and
  `mode_of` (0 details, 1 list, 2 grid).
- `_show_results` decides whether to hide a toast by matching French text prefixes. This is
  fragile.
- Thumbnail jobs ignore unexpected exceptions, so such a file stays "pending" forever.
  Failed thumbnails are never retried during a session.
- `devices.py` and `archive.py` import `properties.clean_env` lazily. That helper belongs in
  `core.py`.
- Tar extraction uses `filter="data"`, which needs Python 3.12+ (or a recent 3.8–3.11
  patch release), although `pyproject.toml` allows ≥ 3.9.
- The `.dist-info` folder in the AppImage still reports version 1.0.0 (only metadata; the app
  shows the right version).

### Packaging
- Nothing can build an AppImage from scratch yet (see [BUILDING.md](BUILDING.md)). Each release
  repacks the previous one.

## Ideas

- An i18n layer (English UI), with French kept as a translation.
- An AppImage build from scratch, for example with `python-appimage` and the recipe in
  `recipe/`.
- Run the smoke test in CI once it is isolated from the host.
- Split `app.py` (~4,200 lines) into modules: views, pane, sidebar, popups, main window.
