# Project status — December 2026

**Version 1.5.20** plus the unreleased changes in [CHANGELOG.md](../CHANGELOG.md). Its author
uses it daily from the sources, through a `kestrel-dev` launcher (`python3 -m kestrel` with
`PYTHONPATH` pointing at `src/`), so every change is live at the next start. No AppImage is
installed; `tools/build_appimage.sh` builds one when a release is wanted.

## History

- **Up to 1.5.15.** Developed in the claude.ai web environment and released as AppImages.
  Individual changes were not recorded.
- **1.5.16 → 1.5.20.** Developed locally with Claude Code and released as repacked AppImages:
  window chrome, tabs, icon, custom folder model (`DirModel`) for fast large folders.
- **1.5.18.** Code published to Git for the first time, documented in English.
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
- the Options window and the main menu.

## Known issues

### Behaviour
- GPU rendering and the native title bar only take effect after a restart (the theme changes
  at once). Other open Kestrel windows (separate processes) keep their theme until restarted.
- A few transient dialogs (Properties, shortcut editor) take their colors when opened, so one
  left open across a theme change keeps the old ones.

### Possible UI freezes
- Opening a folder of 60,000 entries still pauses the UI once: ~70 ms in the list and icon
  views, ~200 ms in Détails, where QTreeView lays out every row through two Python flags()
  calls (~130 ms at that size, a floor while the model is written in Python).
- Each folder change costs ~20 ms for a screenful of rows (the first paint computes every cell).

### Tests
- `QTest.qWait` keeps the Python GIL while it waits, so worker threads barely run during it.
  Tests that wait for background work use a wait that sleeps between event-loop passes.

### Code health
- `look.py` (~1,800 lines: palette, icons, stylesheet, thumbnails, delegates, smooth scrolling)
  is now the largest module; `properties.py` (~1,200) comes next.

### Packaging
- The AppImage uses PySide6-Essentials from PyPI: a PDF shows as an image of its first page
  (no QtPdf module in the pip wheels) and there is no audio player (see
  [BUILDING.md](BUILDING.md)).

## Ideas

- An English UI: an i18n layer with French kept as a translation. Around 600–700 strings,
  several with French plurals built in f-strings.
