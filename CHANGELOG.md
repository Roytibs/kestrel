# Changelog

Versions before 1.5.15 were developed in the claude.ai web environment and shipped only as
AppImages; their individual changes were not recorded. This history starts when the code was
brought into a local repository.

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
