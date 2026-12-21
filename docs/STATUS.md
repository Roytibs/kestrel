# Project status — December 2026

**Version 1.5.30** (see [CHANGELOG.md](../CHANGELOG.md)). Its author
uses it daily from the sources, through a `kestrel-dev` launcher (`python3 -m kestrel` with
`PYTHONPATH` pointing at `src/`), so every change is live at the next start. No AppImage is
installed; `tools/build_appimage.sh` builds one when a release is wanted.

## History

- **Up to 1.5.15.** Developed in the claude.ai web environment and released as AppImages.
  Individual changes were not recorded.
- **1.5.16 → 1.5.20.** Developed locally with Claude Code and released as repacked AppImages:
  window chrome, tabs, icon, custom folder model (`DirModel`) for fast large folders.
- **1.5.18.** Code published to Git for the first time, documented in English.
- **1.5.30** (2026-12-21): faster start; the default file manager no longer needs the file chooser option on.
- **1.5.29** (2026-12-20): Kestrel as the file chooser of other applications (option), many fixes from a bug hunt.
- **1.5.28** (2026-12-20): offers to stop a file manager's background helper (dolphin --daemon) holding FileManager1.
- **1.5.27** (2026-12-20): Kestrel can be the desktop's file manager (org.freedesktop.FileManager1: Firefox's "Show in folder").
- **1.5.26** (2026-12-20): fixes the AppImage starting Kestrel over and over (1.5.21–1.5.25).
- **1.5.25** (2026-12-20): restart button for the language, "Open in new window" fixed from sources, look.py split.
- **1.5.24** (2026-12-20): the AppImage reads PDF pages on systems without Qt (bundled libQt6Pdf).
- **1.5.23** (2026-12-20): theme change reaches every window and dialog; AppImage with every PDF page and the audio player.
- **1.5.22** (2026-12-20): English interface (system language or Options), French plurals.
- **1.5.21** (2026-12-19), the first GitHub release, its AppImage built from scratch:
  - Rounded window and tabs.
  - Tree view.
  - File Pilot–style view levels, with animated transitions.
  - Filter letters highlighted.
  - File operations in the background, with byte progress and cancel.
  - Behaviour fixes: split-view tab closing, reopened-tab history, batch rename, index rules.
  - Tree polish.
  - Richer inspector previews.
  - Search in file contents.
  - Customisable shortcuts.
  - `app.py` split into modules.
  - AppImage built from scratch.
  - Options window, short main menu, switches in the menus, live theme switch.
  - Transfer window (speed, time left, pause), clean cancel on close.
  - Shorter pauses on big folders, "Go to" in the background.
  - Every matching line in the search in contents.
  - `app.py` and `folderview.py` split further; tests on GitHub Actions (Python 3.9 and 3.13).

## What works

Everything in the README's feature list is implemented and in daily use. The headless tests
(see the README) cover:
- the application as a whole, which includes filtering, sorting, "Go to", tabs and split view, batch rename, archives, devices with fake tools, the sidebar and the inspector;
- the folder model;
- the tree view and view levels;
- file operations;
- tab and rename behaviour;
- previews and the search in contents;
- the shortcut editor;
- the Options window and the main menu, including the default file manager option
  (org.freedesktop.FileManager1 under a test name, the activation file, the folder
  association), and the file chooser for other applications (the dialog in every mode, the
  portal configuration turned on and off, the hand-back when Kestrel cannot start).

Kestrel can be the desktop's file manager (Options → System): folders and other
applications' "Show in folder" requests (Firefox's downloads) open in Kestrel. Checked with
Firefox on KDE Plasma (Wayland) in December 2026.

Kestrel can also be the file chooser of other applications (Options → System): "Open…" and
"Save as…" of the applications using the desktop portal. Checked end to end against the real
xdg-desktop-portal 1.22 on an isolated bus (open, save, folder, cancel, close, activation from
sources and from the AppImage, restart after idle, hand-back when the AppImage is gone); not
yet seen on a real Wayland screen.

## Known issues

### Behaviour
- GPU rendering and the native title bar only take effect after a restart (the theme changes
  at once, in every Kestrel window). A language change offers to restart Kestrel at once,
  reopening the same tabs.

- The file chooser is a separate window: on Wayland it cannot be attached to the
  application's window (the portal's `wayland:` handle needs xdg-foreign, which Qt does not
  expose), so it is neither modal to it nor centred on it. On X11 it is.
- Thumbnails of files whose name is not valid UTF-8 are not shown (Qt cannot open such paths;
  reading the bytes in Python would fix it).

### Possible UI freezes
- Opening a folder of 60,000 entries still pauses the UI once: ~70 ms in the list and icon
  views, ~200 ms in Détails, where QTreeView lays out every row through two Python flags()
  calls and one index() call (measured again in December 2026: the C++→Python calls are the
  cost, and flags() already answers without mapToSource). Removing them would mean native Qt
  model and view classes for Détails, losing the Python drag, rename and filter code: not
  worth ~0.1 s once per very large folder.
- Each folder change costs ~20 ms for a screenful of rows (the first paint computes every cell).

### Tests
- `QTest.qWait` keeps the Python GIL while it waits, so worker threads barely run during it.
  Tests that wait for background work use a wait that sleeps between event-loop passes.

### Code health
- `properties.py` (~1,250 lines) and `app.py` (~1,000) are the largest modules. `look.py` is
  split into five; the window's desktop side (new window, restart, install, default file
  manager) is in `desktop.py`.

### Packaging
- The AppImage bundles Qt's PDF library (since 1.5.24) for the PDF image plugin, but not the
  QtPdf Python module (not in the pip wheels): PDF pages are images, without text selection
  (see [BUILDING.md](BUILDING.md)).

## Ideas

- `kestrel FOLDER` while Kestrel runs could open a tab in that window instead of a new one.
- Trash: restore and empty from Kestrel; list the trashes of other drives.
- Archives: ask for the password of protected archives; progress and cancel inside one big file.
