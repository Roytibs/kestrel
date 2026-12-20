# Changelog

Versions before 1.5.15 were developed in the claude.ai web environment and shipped only as
AppImages; their individual changes were not recorded. This history starts when the code was
brought into a local repository.

## 1.5.28 — 2026-12-20

- Default file manager: Dolphin's background helper ("dolphin --daemon", no window) kept the
  FileManager1 service until the session ended, so Firefox's "Show in folder" still opened
  Dolphin and "close it once" could not be done. Kestrel now detects such a helper (Dolphin's
  --daemon, Nautilus's --gapplication-service) when the option is turned on or at start, and
  offers to stop it; Kestrel then gets the service, and the helper is not started again for it.

## 1.5.27 — 2026-12-20

- New option, Options → System → "Default file manager": Kestrel takes the desktop's file
  manager role. Folders open in Kestrel, and so do requests from other applications through
  the org.freedesktop.FileManager1 D-Bus service: Firefox's "Show in folder" in its downloads
  opens the folder in a new tab with the file selected (ShowItems), likewise ShowFolders and
  ShowItemProperties. A running Kestrel takes the service name (queued behind Dolphin's until
  it quits); when none runs, the session bus starts one through an activation file in
  ~/.local/share/dbus-1/services, with no window until the request arrives. Turning the
  option off gives everything back. `--install-default` turns it on.
- Files given on the command line now open their folder with the file selected.

## 1.5.26 — 2026-12-20

- Fixed, AppImage: Kestrel kept opening new windows at start. The "Go to" indexer was started
  with sys.executable, which inside the AppImage names the AppImage itself: each indexer
  started a whole new Kestrel (with the indexer's path as a folder to open), which started
  another indexer, and so on. Affected every AppImage from 1.5.21 to 1.5.25, whenever the
  index had to be built. The indexer now runs with the Python binary itself.
- The AppImage workflow now starts the AppImage for real and fails unless exactly one
  Kestrel runs and the index gets built.

## 1.5.25 — 2026-12-20

- Changing the language in Options offers "Redémarrer maintenant" / "Restart now": Kestrel
  restarts in the new language with the same tabs.
- Fixed: "Open in new window" started nothing when Kestrel runs from its sources through
  PYTHONPATH (the kestrel-dev launcher): the new process ignored PYTHONPATH. It now gets this
  package's folder on its path.
- Code: look.py split into palette.py, icons.py, thumbs.py, scrolling.py and delegates.py
  (re-exported by look.py; no behaviour change).

## 1.5.24 — 2026-12-20

- AppImage: PDF pages on every system. Qt's PDF image plugin needs libQt6Pdf, which the pip
  wheels lack: the 1.5.23 AppImage read PDFs only where the system had Qt's own library. The
  build now bundles libQt6Pdf from Qt's binaries of the same version (+2 MB).
- A new workflow builds the AppImage on a machine without Qt and runs the tests with its
  Python (release tags, or on demand).

## 1.5.23 — 2026-12-20

- A theme change reaches everything at once: dialogs left open (Properties, shortcut editor),
  the dim columns of search results, and other Kestrel windows, which take the new theme
  when activated.
- AppImage: every PDF page in the inspector (read through Qt's PDF image plugin when QtPdf is
  missing, as with pip PySide6), and the audio player (QtMultimedia and FFmpeg taken from
  PySide6-Addons: +10 MB).
- Tests: theme change with dialogs open, PDF pages without QtPdf, audio player.

## 1.5.22 — 2026-12-20

- English interface. Kestrel follows the system language (French when the system is in
  French, English otherwise), or the choice in Options → General (applied at the next start).
  Dates, sizes, counts and Qt's own texts (file types, dialog buttons) follow the language.
- French counts read properly: "1 fichier, 4 dossiers" instead of "fichier(s)", "1 élément
  copié" instead of "élément(s) copié(s)".
- Tests: tests/test_i18n.py checks in the source that every text is translated, with the same
  placeholders; tests/test_english.py runs the English interface and looks for French left.
  The other suites force French, so they pass whatever the system language.

## 1.5.21 — 2026-12-19

First version published as a GitHub release, with an AppImage built from scratch
(tools/build_appimage.sh).

- Tests run on GitHub Actions at every push and pull request (Python 3.9 and 3.13, PySide6-
  Essentials from PyPI, Qt offscreen); tools/run_tests.sh runs every suite locally the same way.
- Closing the window during a file operation asks whether to cancel it; if so it is cancelled
  cleanly (no partial file) before Kestrel quits. Kestrel used to abort ("QThread destroyed
  while still running"), and could do so even just after an operation ended: each operation
  now waits for its thread to stop.
- Search in contents lists every matching line: each file found unfolds into its lines (line
  number, the line with every occurrence of the text in the accent colour), up to 500 lines a
  file and 20,000 in all. Choosing a line scrolls the inspector's preview to it with the text
  selected (without sliding long lines sideways when the text fits). The "Lignes" column gives
  the count per file and the summary the total. Lines stay in order whatever the sort.
- Code split (no behaviour change; every function's source is unchanged): app.py 1,660 → 975
  lines with filemenu.py and fileactions.py (mixins of MainWindow); folderview.py 1,525 → 953
  with folderproxy.py, views.py and foldersearch.py (mixin of FolderView).
- clean_env moved to core.py (it was imported lazily from properties.py by four modules).
- Tar extraction stays safe on Python 3.9–3.11 without tarfile's "data" filter: the same
  checks (escaping paths, outside links, devices, set-id bits) are done by hand, and an unsafe
  archive is refused in both cases.
- Big folders open with much shorter pauses (60,000 entries: Détails 590 → ~200 ms, list and
  icons 230 → ~70 ms). The scan thread now builds, keys and sorts the entries and the UI only
  merges them in one reset (no more per-batch re-sort; a slow folder still shows what it has
  every second); the view proxy answers flags() itself while nothing is filtered; the
  "loaded" work runs after the rows are painted. A selection made during the load is kept.
- "Aller à" searches the index in a background thread: typing never waits, a superseded search
  stops early, and Enter first brings the results up to date. Ranking 20,000 hits for a
  one-letter query went from ~120 ms to ~35 ms (natural order only among the best scores).
- The theme changes at once (Options → Apparence, or the palette), without a restart: icons
  are drawn by an engine that follows the current theme (look._ThemedEngine).
- Properties of several items: the Permissions tab shows "Mixte (inchangé)" where they differ
  and changes only what is chosen, each item from its own bits; folders and files can be
  mixed (a choice is translated for each), the executable box is tri-state, and recursive
  changes keep the executable bit of files inside folders. Ownership lists every owner.
- A failed preview no longer stays "pending" after an unexpected error, and is tried again
  when its file changes (a photo still being copied) or two minutes later.
- A tab dragged to another Kestrel window opens there and closes in the first window
  (the drag carries the folder; it carried only pane and tab numbers).
- Tooltips quote the current shortcut of their action, not the default one; so do the About
  box and the Options window.
- New transfer window for copies, moves, trash and delete (opdialog.py), instead of
  QProgressDialog: what is copied where, the current file, amount done out of the total,
  percentage (also in the window title), speed (averaged over 2 s), time left, file count, a graph of the recent speed, and Pause /
  Resume and Cancel buttons. It still shows only after 0.4 s. FileOpWorker counts files and
  sends these figures about 10 times a second (stats signal), and can pause between chunks.
- Menus and command palette: actions that show a state have an on/off switch (view mode,
  previews, hidden files, mixed sort, inspector, sidebar, tab lock, recursive and content
  search), synced with the current tab before each menu opens. New "Affichage arbre" action
  (Ctrl+4). "Dossiers d'abord / mélangés" is now "Mélanger dossiers et fichiers".
- The main menu (⋮ button) is much shorter: new tab / window, reopen, "Go to", palette, split
  view, inspector, sidebar, Options, about, quit. It uses the same searchable popup as the
  context menu, so its on/off actions show their switch. Every command stays in the palette.
- New Options window (menu → Options…, Ctrl+,), with categories: Général (hidden files, mixed
  sort, previews), Apparence (theme, inspector position, title bar, GPU rendering), Défilement
  (animation, speed, duration), Raccourcis, Système (rebuild the index, install / uninstall).
  Settings apply at once through the same code as their actions; the title bar and GPU
  rendering say they need a restart. QMenus show the same switch for on/off actions and a radio button for exclusive choices.
- Properties dialog: the tabs scroll instead of squeezing their rows (the media rows arrive
  after ffprobe and cut the full path in half), and paths (full path, location, link target)
  wrap anywhere in a read-only text field, since a long file name has no space to wrap at.
- Faster start: the window shows in ~0.3 s instead of ~1.4 s. The inspector's audio player
  (QMediaPlayer loads FFmpeg and the audio output, ~1.1 s) and PDF view are created on first
  use. Loading the "Go to" index (tens of MB of paths) splits it 1 MB at a time, so it no
  longer holds the GIL for ~140 ms (a freeze 1.5 s after start). The KDE Connect device list
  is first read 8 s after start.
- Smoother window corners: the border is now a ring one device pixel wide, filled (not
  stroked half a logical pixel in), after clearing outside its inner outline, so the outer
  edge gets exact partial transparency at any scale. The border also runs along the straight
  edges instead of stopping 11 px from each corner.
- Fixed: after a quick copy, move, trash, delete or archive job (under 0.4 s), the progress
  dialog appeared afterwards and stayed open at 100 %. Closing it did not stop
  QProgressDialog's "show after the minimum duration" timer; the dialogs are now cancelled
  (which stops it) and deleted. Test added to test_fileops.py.
- Tree view: the folder and file counters include the rows of unfolded folders, and follow
  them as folders are unfolded or folded.
- Tree view: unfolded subfolders are remembered per folder (50 folders per tab) and unfolded
  again when coming back to the folder, or back to the tree view.
- Tree view: dragging files over a folder highlights its whole row, unfolded subfolders
  included, instead of Qt's thin drop line.
- Fixed: leaving the tree view could keep the rows of unfolded folders when the model's row
  count changed (collapse_all now removes each subtree with removeRows).
- Inspector: syntax colouring for code and configuration files (Python, C/C++, Rust, Go,
  JS/TS, Java/Kotlin, shell, SQL, CSS, JSON, YAML, INI/TOML, XML/HTML, Markdown), scrollable
  PDF pages with the page count (QtPdf), and an audio player with seek bar (QtMultimedia),
  which stops when the selection changes. Without those modules the plain previews remain.
- Search in file contents (Ctrl+Alt+F, or the button next to the recursive filter): lists the
  files containing the text with the matching line, case-insensitive unless the text has a
  capital letter. Uses ripgrep when installed, otherwise reads the files (binary files, files
  over 20 MB and the folders the index skips are left out). The inspector jumps to the match.
- Customisable keyboard shortcuts (Options → Raccourcis, or the palette): every action, its
  shortcut and its other built-in ones, conflicts shown and refused, reset to defaults. Only
  the changed actions are stored. The tab menu shows the shortcuts actually set.
- `app.py` split into modules: folderview, tabs, sidebar, pickers, pathbar, transition,
  widgets (no change of behaviour).
- `tools/build_appimage.sh` builds the AppImage from scratch with python-appimage (no previous
  release needed).
- View mode numbering is the same everywhere (0 details, 1 tree, 2 list, 3 icons).
- The search messages go away with the search results through a flag, not by matching their
  French text.
- tests/test_previews_search.py, tests/test_shortcuts.py; tree checks added to test_tree.py.
- Split view: closing the last tab of the left pane moves the right pane's tabs (with their
  history) to the left and closes the split, like closing the right pane's last tab.
- Ctrl+Shift+T restores the reopened tab's back/forward history; the closed-tab list keeps the
  last 25.
- Batch rename with no selection leaves out hidden files when they are hidden in the view.
- "Go to" index: one exclusion rule for the indexer process and its thread fallback
  (`indexer.skip_dir`). System folders (proc, sys, dev, run, snap) are skipped only at the
  root of the filesystem, so ~/dev is indexed; the home trash and other disks' .Trash-*
  folders are skipped by their real path.
- tests/test_behaviour.py.
- Moving to the trash and deleting permanently run in the background with a progress dialog
  (only shown after 0.4 s), like copies; a trash that refuses still offers permanent deletion.
- Copies and moves report progress by bytes and can be cancelled in the middle of a large file;
  the partial copy is removed. Moves across filesystems copy in chunks too.
- Fixed: closing the progress dialog at the end counted as a cancel (QProgressDialog emits
  canceled on close), which skipped the "delete permanently?" question.
- The KDE Connect device list for the Share menu is read in the background (at startup, then
  every 30 s at most) instead of blocking the context menu for up to 1.5 s.
- Changing folder costs about 40 % less: the folder proxy answers the roles it never provides,
  and its constant colours and alignments, without computing or caching them.
- tests/test_fileops.py.
- Tree view: the "Nom" column title moves right with the names (by the arrow column), so it
  stays aligned with them.
- Short vertical bars between column headers (details view and search results), and a
  separator between the bookmark button and the path, as in File Pilot.
- The letters in blue now follow the filter as you type, also when the files shown stay the
  same (the views were not repainted then).
- Rounded window corners (10 px) in frameless mode: the window is translucent and a
  mouse-transparent overlay, masked to the four corners, clears outside the rounded outline
  and draws the border arcs. Square again when maximized or full screen.
- Rounded tabs: the tab bar is 32 px, bottom-aligned in the 38 px header, so the tabs' rounded
  tops stand free and the selected tab joins the toolbar; the gap above still moves the window.
- View levels as in File Pilot: Détails 0 %, Arbre 10 %, Liste 20 %, icons from 30 % (medium,
  64 px) through 65 % (large, 160 px) to 100 % (XL, 256 px). The "details with previews" levels
  (3–9 %) are gone.
- Ctrl+wheel and Ctrl+= / Ctrl+- step 10 % from Détails to the first icons level (0, 10, 20,
  30), then 5 % through the icon sizes (30–100 %).
- New tree view (10 %): the details view with expandable folders. DirModel stays flat: expanding
  a folder lists it and inserts its entries right below, one level deeper, and watches it.
  Arrow click, Right/Left keys; leaving the tree view folds everything. tests/test_tree.py.
- While filtering (typing in a folder, or a recursive search), the letters of each name that
  match are drawn in the accent colour (underlined on a selected row), in every view and in the
  search results.
- View transitions run on their own frame clock, like smooth scrolling: a precise timer locked
  to the refresh rate of the window's screen, the animation stepped by exact refresh periods,
  and a steady cadence (every frame, or every 2nd or 3rd refresh when frames cost more) chosen
  from the median frame cost. The hidden real view is frozen meanwhile, and only the item
  content (not its empty cell) is scaled. The scroll diagnostic (Ctrl+Shift+F12) also reports
  each animation's frame rate and pacing.
- Details <-> tree is animated too: row contents slide sideways while the expand arrows fade in.
- Every visible change of view level (mode, icon size) is animated
  item by item over 300 ms (chained smoothly on quick Ctrl+wheel steps): each
  visible file flies from its place in the old layout to its place in the new one, growing or
  shrinking, its old look dissolving into the new; headers, columns and items only one layout
  shows cross-fade behind. Done on an opaque overlay built from grabs of both views.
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
