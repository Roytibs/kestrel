# Changelog

Versions before 1.5.15 were developed in the claude.ai web environment and shipped only as
AppImages; their individual changes were not recorded. This history starts when the code was
brought into a local repository.

## Unreleased
- Holding the mouse's back/forward side button (or the middle button) and moving no longer
  drags the item clicked just before. Qt's item views start a drag when the mouse moves with
  any button held; the folder views now ignore moves unless the left button is held. It showed
  when there was no previous folder, because going back otherwise reloads the view.
- `KESTREL_DESKTOP_ID` environment variable: the desktop entry the window declares (Wayland app
  id, default `kestrel`). A launcher with its own `.desktop` file (e.g. a `kestrel-dev` entry
  running the sources) sets it so Plasma can match and pin the window.

## 1.5.20 — 2026-12-12
- New file model for the folder views (`dirmodel.py`), replacing Qt's `QFileSystemModel`.
  Folders are listed with `os.scandir`, sorted once with precomputed keys and shown in one go;
  folders that take more than 25 ms to read are finished in a background thread and shown in
  batches. UI freeze when opening a folder (measured headless):

  | Folder | 1.5.18 | 1.5.20 |
  |---|---|---|
  | `/usr/lib` (5,033 entries) | 830 ms | ~90 ms |
  | `/usr/bin` (3,503 entries) | 850 ms | ~75 ms |
  | `/etc` (209 entries) | ~55 ms | ~35 ms |
  | 60,000 files | 5.4 s (9 s busy) | 0.55 s longest freeze, 0.1 s before rows appear |
- Dragging files onto a folder or into another view now copies or moves them in the background
  with the progress dialog (it used to block the window while `QFileSystemModel` copied).
- Rename errors (name taken, invalid name, permission) are shown in the bottom bar.
- Sorting by type in mixed mode: folders now sort under "Dossier", the text shown in the Type
  column (they used to sort under the untranslated "Folder").
- Tests: `tests/test_dirmodel.py` (live updates, drag and drop, hidden files, huge folders);
  `KESTREL_INDEX_ROOTS` lets the tests keep the "Go to" index away from the host's drives, so
  `tests/test_app.py` now passes on any machine.

## 1.5.19 — 2026-12-12
- Faster opening of large folders. The folder sort is no longer recomputed on every comparison:
  the per-file sort data (folder flag, natural-sort key, size, dates, type) is computed once
  and cached. Opening `/usr/lib` (5,000 entries) blocks the UI for ~595 ms instead of ~830 ms.
  The sort order is unchanged (checked on 96 column / order / mixed / filter combinations).
- Fixed the window buttons being placed in the wrong header at startup when the split view or
  the inspector was restored from the previous session.

## 1.5.18 — 2026-12-06
- New application icon: the folder was redrawn taller (front panel 122 → 142 px on a 256 px
  canvas, back panel and paper raised) so it no longer looks squashed. Same colors, band and bolt.
- PNG icons are now rendered from `src/kestrel/kestrel.svg` (`tools/render_icon.py`).

## 1.5.17 — 2026-12-06
- Closing the last tab of the main pane (middle click, tab close button, Ctrl+W or the
  "Fermer l'onglet" menu entry) now closes the window, as in a browser. A locked tab still
  refuses to close. In split view the old behaviour is kept (see docs/STATUS.md).
- Split view: clicking a tab, including the tab that is already current in the other pane,
  makes that pane active and moves keyboard focus into its file view.

## 1.5.16 — 2026-12-06
- Title-bar buttons (minimise / maximise / close) are now exactly 46×38 px with centred icons.
  The generic `QToolButton { padding: 4px }` rule used to inflate them to 54×46 px, which pushed
  the icons down.
- Tab close button: dedicated `tab-close` glyph (thicker stroke) drawn in a 20×20 box with a
  rounded hover/pressed background, instead of a tiny, blurry 24 px icon scaled into 16 px.

## 1.5.15
- Baseline imported from the claude.ai web environment.
