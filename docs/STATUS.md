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
- **After 1.5.20 (unreleased).**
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

## What works

Everything in the README's feature list is implemented and in daily use. The headless tests
(see the README) cover:
- the application as a whole, which includes filtering, sorting, "Go to", tabs and split view, batch rename, archives, devices with fake tools, the sidebar and the inspector;
- the folder model;
- the tree view and view levels;
- file operations;
- tab and rename behaviour;
- previews and the search in contents;
- the shortcut editor.

## Known issues

### Behaviour
- The theme, GPU rendering and native title bar settings only take effect after a restart.
- With multiple items selected, the Permissions tab shows the first item's mode and applies it
  to all of them. Folders and files are treated the same.
- The tab drag MIME data only contains pane and index numbers. A tab dropped from another
  Kestrel window would be read incorrectly.
- Some tooltips and messages that name a shortcut keep the default one after it is changed
  (the menus and the palette show the real one).

### Possible UI freezes
- Folders of tens of thousands of entries can still freeze the UI for up to ~0.5 s while the
  last batch is merged and re-sorted.
- Each folder change costs ~20 ms for a screenful of rows (the first paint computes every cell).
- The "Go to" search runs on the UI thread. It is fast in practice, but has no upper bound.

### Tests
- `QTest.qWait` keeps the Python GIL while it waits, so worker threads barely run during it.
  Tests that wait for background work use a wait that sleeps between event-loop passes.

### Code health
- `folderview.py` (~1,500 lines) and `app.py` (~1,600, mostly `MainWindow`) are still large.
- Thumbnail jobs ignore unexpected exceptions, so such a file stays "pending" forever.
  Failed thumbnails are never retried during a session.
- `devices.py` and `archive.py` import `properties.clean_env` lazily. That helper belongs in
  `core.py`.
- Tar extraction uses `filter="data"`, which needs Python 3.12+ (or a recent 3.8–3.11
  patch release), although `pyproject.toml` allows ≥ 3.9.

### Packaging
- The AppImage uses PySide6-Essentials from PyPI: a PDF shows as an image of its first page
  (no QtPdf module in the pip wheels) and there is no audio player (see
  [BUILDING.md](BUILDING.md)).

## Ideas

- An English UI: an i18n layer with French kept as a translation. Around 600–700 strings,
  several with French plurals built in f-strings.
- Run the tests in CI.
- Content search: show every matching line of a file, not only the first.
