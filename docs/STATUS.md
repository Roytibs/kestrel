# Project status — December 2026

**Version 1.5.36** (see [CHANGELOG.md](../CHANGELOG.md)). Its author uses the released
AppImage daily (installed in `~/.local/bin` with its menu entry); changes are tried from the
sources (`PYTHONPATH=src python3 -m kestrel`) or from an AppImage built with
`tools/build_appimage.sh`.

## History

- **Up to 1.5.15.** Developed in the claude.ai web environment and released as AppImages.
  Individual changes were not recorded.
- **1.5.16 → 1.5.20.** Developed locally with Claude Code and released as repacked AppImages:
  window chrome, tabs, icon, custom folder model (`DirModel`) for fast large folders.
- **1.5.18.** Code published to Git for the first time, documented in English.
- **1.5.36** (2026-12-29): NAS and network shares (right-click in Storage), mounted through kio-fuse; Kestrel asks for the credentials and keeps the password in the desktop's wallet.
- **1.5.35** (2026-12-22): `kestrel FOLDER` while Kestrel runs opens a new tab in its window instead of a second window (`--new-window` for one).
- **1.5.34** (2026-12-22): a complete trash: every drive's trash in one view, original names and folders, deletion dates, restore, empty.
- **1.5.33** (2026-12-22): AppImage carries its version for AppImage managers (Shelly); the desktop-role watch survives a renamed AppImage and Shelly's uninstall.
- **1.5.32** (2026-12-22): the file chooser window looks like the explorer (sidebar, KDE-style bottom grid); desktop choice detection no longer depends on file times.
- **1.5.31** (2026-12-22): the desktop's choice of file manager decides Kestrel's roles (file chooser included, no switch); ~125 ms faster AppImage start, 74 MB AppImage; uninstall by another tool handled.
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

Being the default file manager also makes Kestrel the file chooser of other applications:
"Open…" and "Save as…" of the applications using the desktop portal. Since 1.5.31 the desktop's
own choice of file manager decides (no switch in Kestrel), applied by a systemd user watch
(roles.py) even when Kestrel is not running.
Checked end to end against the real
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
- Start-up from the AppImage: the first launch of a new AppImage reads Qt through the
  AppImage's FUSE mount (~365 ms to the first paint); from the next launch on, Qt and the
  Python files come from the copy in `~/.cache/Kestrel/qt` (~265 ms, ~95 MB on disk). From
  the sources, ~205 ms. Measured cold in December 2026, offscreen: Qt itself loads in ~65 ms,
  the window is built in ~75 ms, a quarter of it Qt's style sheet.

## Ideas

- `kestrel FOLDER` while Kestrel runs could open a tab in that window instead of a new one.
- Archives: ask for the password of protected archives; progress and cancel inside one big file.
