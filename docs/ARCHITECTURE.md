# Architecture

Kestrel is a single Python package, `src/kestrel`, built on PySide6 widgets (not QML). Startup
goes through `kestrel.app.main()`, which `python -m kestrel`, the `kestrel` console script and
the AppImage entry point all call.

```
main()  ──► MainWindow
              ├── Sidebar                      (recents, bookmarks, storage, places)
              ├── panes_host (QSplitter)
              │     ├── Pane 0 ── QTabBar (= title bar) + QStackedWidget of FolderView
              │     └── Pane 1 ── same, shown only in split view
              ├── Inspector                    (right or bottom)
              ├── WindowControls               (re-parented to the top-right header)
              ├── CommandPalette / GoToPicker  (popups)
              └── DropOverlay                  (tab drag-and-drop targets)
```

## Modules

### Window and views

The window and its views were one `app.py` until December 2026. They are now split into
modules by part, without behaviour changes:

| Module | Contents |
|---|---|
| `folderview.py` | `FolderView`: toolbar, the three views, view levels, navigation, counters |
| `folderproxy.py` | `FolderProxy`, the filter proxy between `DirModel` and the views |
| `views.py` | `FastTree`, the result list classes, `ViewLevelPopup` |
| `foldersearch.py` | `FolderSearchMixin`: filter, recursive and content search of `FolderView` |
| `tabs.py` | `Pane` and the tab MIME type |
| `sidebar.py` | `Sidebar` |
| `pickers.py` | `QuickPicker`, `GoToPicker`, `ActionPopup`, `CommandPalette` |
| `pathbar.py` | `PathBar` |
| `transition.py` | `ViewTransition` |
| `widgets.py` | `tool_button`, `vsep`, `SepHeader`, `FillColumn`, `WindowCorners`, `WindowControls`, `DropOverlay` |
| `app.py` | `MainWindow` (window, actions, panes, settings, session), `apply_theme()`, `main()` |
| `filemenu.py` | `FileMenuMixin`: the file context menu and its submenus (open with, tags, share…) |
| `fileactions.py` | `FileActionsMixin`: clipboard, file operations, new items, archives, devices |
| `desktop.py` | `DesktopMixin`: launching Kestrel again (new window, restart), install, being the default file manager |
| `fm1.py` | the `org.freedesktop.FileManager1` D-Bus object, its activation file and the folder association |
| `network.py` | network places: addresses (smb, sftp, webdav…) normalized, saved in the settings (`networkPlaces`), servers announced by Avahi, mounted through kio-fuse's D-Bus `mountUrl`, credentials asked by Kestrel when the server refuses and passed in the address, breadcrumb root and tab name inside a mounted place |
| `keyring.py` | passwords in the desktop's wallet through the freedesktop Secret Service (vendored jeepney): lookup, store, forget, unlock prompt |
| `instance.py` | one window for folders opened from outside: each Kestrel serves `org.kestrel.Kestrel` (queued on the session bus); a launch with folders or files asks the owner to open them in new tabs and quits; `--new-window` and `--no-session` skip it |
| `trash.py` | the freedesktop trash: the home trash and the other drives' (`.Trash-<uid>`), `.trashinfo` records (original path, deletion date), restore, empty; DirModel merges the other trashes into the home trash's view |
| `roles.py` | the desktop roles (FileManager1 + file chooser) follow the file manager chosen in the desktop's settings, read from `mimeapps.list`; `kestrel --sync-roles` and the systemd user watch `kestrel-roles.path` that runs it |
| `portal.py` | the `org.freedesktop.impl.portal.FileChooser` backend: `PortalServer` (bus name, calls → `Request` objects, replies) and the portal configuration (`kestrel.portal`, `<desktop>-portals.conf`, activation file with its self-healing check) |
| `chooser.py` | `FileChooserDialog` (places, a `FolderView`, name, type filter, choices) and `run_portal`, the `kestrel --portal` process |
| `qtcache.py` | AppImage only, imported first by `__init__`: `preload()` loads Qt's libraries (ctypes, by absolute path, before PySide6), PySide's modules (an import finder) and Python files from a copy in `~/.cache/Kestrel/qt/<key>/`; `fill()` makes that copy once per AppImage file. No Qt import |
| `vendor/jeepney/` | jeepney 0.9.0 (MIT), pure-Python D-Bus: the portal methods take and return nested types (`u`, `a(sa(us))`…) that PySide6's QtDBus can neither decode nor build |

`MainWindow` and `FolderView` inherit their mixins (plain classes listed before the Qt base),
so `self` is the window or the tab in every method, wherever it is written.

The imports between them have no cycles. The back references to `MainWindow` are type
annotations only, imported under `TYPE_CHECKING`.


- **Model layer.**
  - `DirModel` (in `dirmodel.py`, see below) lists the current folder; each `FolderView` has
    its own.
  - `FolderProxy` (`QSortFilterProxyModel`) filters the folder with fuzzy matching and provides
    icons, sizes, dates and counts. It doesn't sort itself: `sort()` forwards to
    `DirModel.sort_entries()`. It caches `data()` per (row, column, role, id), up to 60k
    entries, and clears the cache on any model signal.
  - Folder sizes and counts come from the background `StatsService` (in `thumbs.py`). `…` means
    pending, `+` means partial.
- **`FolderView`: one tab.**
  - Toolbar with back/forward/up and history, the lock and bookmark buttons, the `PathBar` and
    the menu button. `PathBar` shows breadcrumbs with sub-folder drop-downs and turns into a
    `QLineEdit` with completion when clicked.
  - A `QStackedWidget` holds three views that share one selection model (`FastTree` details,
    list, grid), plus a tree for recursive search results.
  - One *view level* from 0 to 100 drives everything, with File Pilot's stops: 0 details,
    10 tree (the details view with expandable folders), 20 list, 30–100 icons whose size grows
    with the level (64 px at 30, 160 at 65, 256 at 100). Ctrl+wheel steps 10 up to 30, then 5;
    `ViewLevelPopup` offers the six stops and a slider.
  - `ViewTransition` animates every visible level change: it grabs the view before and after,
    and moves each visible item from its old rectangle to its new one on an opaque overlay,
    driven by a precise timer locked to the screen's refresh rate at a steady cadence.
  - Bottom bar: filter field (typing anywhere in the view goes there), recursive toggle, toast,
    counters, mixed-sort toggle, zoom pill.
  - Recursive search runs `os.walk` in a thread and sends results in batches through
    `_SearchBridge`. A token discards stale searches. Limits: 5,000 hits, 400k entries, 10 s.
  - Search in contents (`core.content_search`) runs ripgrep (`--fixed-strings --smart-case
    --max-count 1`) or, without it, reads the files itself. It uses the same bridge and token,
    and adds a "Ligne trouvée" column. Limit: 2,000 files.
  - Tree mode remembers, per folder, which subfolders were unfolded (`_expanded_memory`,
    50 folders per tab) and unfolds them again in `_dir_loaded`.
- **`Pane`: tab bar plus stack of `FolderView`s.** It exposes a `QTabWidget`-like API.
  - The tab bar is the window's title bar. Dragging empty space calls `startSystemMove`, and a
    double-click maximises.
  - Dragging a tab more than 34 px vertically ends Qt's internal tab move (with a synthetic
    mouse release) and starts a real `QDrag` with MIME type `application/x-kestrel-tab`.
  - `user_close_tab()` handles closes the user asks for; closing the last tab closes the
    window. `close_tab()` is the low-level close.
- **`MainWindow`.**
  - Builds the layout and saves the session (tabs, split, panels, bookmarks, recents,
    geometry) to `QSettings("Kestrel", "Kestrel")` on close.
  - Every command is a `QAction` in `self.acts`, created in `_build_actions`. The main menu,
    the command palette and the keyboard shortcuts all use the same actions.
  - Each action's built-in shortcuts are kept in `default_shortcuts`. `shortcuts.py` applies
    the user's changes, stored under `shortcuts/<action key>`, and provides the editor.
  - The context menu is an `ActionPopup`: a searchable popup with hover sub-menus. It is not a
    `QMenu`.
  - `GoToPicker` searches `FileIndex` (home, `/media`, `/mnt`, `/run/media`), completes typed
    paths, and shows recents and bookmarks when empty.
  - File operations run on `QThread`s (`FileOpWorker`, `ArchiveWorker`) with a progress dialog.
  - Frameless resizing: an application-wide event filter detects the window edges and calls
    `startSystemResize`.
- **`Sidebar`.** Sections can be filtered and hidden, and so can individual drives. It polls
  `/proc/self/mounts` and `/dev/disk/by-uuid` every 1.5 s.
- **`main()`.**
  - Handles the flags `--install[-default]`, `--uninstall`, `--version`, `--no-session` and
    `file://` arguments.
  - Calls `sys.setswitchinterval(0.0005)` so background threads yield to the UI more often.
  - Turns on GPU rendering (`QT_WIDGETS_RHI`) if the setting is enabled, and loads Qt's own
    translations.

### `dirmodel.py` — the folder model

- A flat `QAbstractTableModel` with 7 columns. Rows are the entries of one folder, and the
  views use the invalid index as their root. For the tree view, `expand()` inserts a folder's
  entries right below it with a greater `Entry.depth` (and watches that folder); the model
  stays flat, so selection, rename and drag and drop work unchanged.
- `setRootPath()` reads the folder with `os.scandir` on the GUI thread for up to 25 ms. If the
  folder isn't finished by then, a worker thread reads the rest and publishes batches every
  250 ms. `directoryLoaded` is emitted when the folder is complete. A generation counter
  discards results from a folder the user has already left.
- Sorting: `sort_entries(column, ascending, mixed, scorer)` sorts with Python's `sorted()` on
  keys (folder group, fuzzy score, column value, natural name). Persistent indexes (selection,
  current item) are moved with the rows.
- Watching: a `QFileSystemWatcher` on the folder triggers a background re-scan (200 ms
  debounce). Only the rows that were removed, added or changed are updated.
- Rename through `setData()` (errors through `renameFailed`). Drag and drop through `mimeData()`
  and `dropMimeData()`; drops go to `drop_handler`, which `FolderView` connects to
  `MainWindow.run_op` (background copy or move).
- It keeps the QFileSystemModel calls Kestrel uses: `index(path)`, `filePath`, `fileName`,
  `isDir`, `size`, `lastModified`, `fileInfo`, `type`, `setFilter` (hidden files),
  `directoryLoaded`.

### Look and feel: `look.py` and its modules

`look.py` was one 1,800-line module until December 2026. It now keeps the stylesheet and
`set_palette()`, and re-exports the names of five modules, so `look.X` still works:
`palette.py`, `icons.py`, `thumbs.py`, `scrolling.py`, `delegates.py` (no behaviour change;
none of them imports `look`, so there is no cycle).

- **Palette** (`palette.py`). `DARK` and `LIGHT` dicts. The global `T` holds the active palette, and
  `set_palette()` swaps its contents.
- **Icons** (`icons.py`). All icons are SVG strings in the source:
  - `LINE`: line pictograms in the theme colour.
  - `COLOR`: folders, special places, devices.
  - `_file_svg()`: per-category file icons.
  
  They are written to `~/.cache/Kestrel/icons/` (only when their content changes) so the
  stylesheet can reference them with `url()`. `QIcon`s are memoised. `icon_for()` handles XDG
  special folders, the trash, symlinks and file types.
- **Stylesheet** (`look.py`). `stylesheet()` returns one QSS f-string built from `T`.
- **`ThumbService`** (`thumbs.py`, like `StatsService`). A pool of 2–4 threads with a 2,000-pixmap LRU cache. It reads and writes
  the shared freedesktop thumbnail cache (`~/.cache/thumbnails`). Video frames come from
  `ffmpegthumbnailer`, or `ffmpeg` as a fallback.
- **`StatsService`.** A worker that computes folder size and item count. It stops after 40k
  entries or 2 s and marks the result as partial.
- **`SmoothScroller`** (`scrolling.py`). Critically damped spring animation driven by a precise timer at the
  screen refresh rate. Touchpad input is followed directly.
- **Item delegates** (`delegates.py`). `NameDelegate`, `ListDelegate`, `GridDelegate`, `SidebarDelegate` and
  `ActionDelegate`. At fractional display scales, `cached_item_paint` renders each row once
  to a pixmap.

### `core.py` — logic without UI

- Helpers: `human_size`, `natural_key` (natural sort), `fuzzy_score`, `unique_dest`,
  `open_terminal`.
- `FileIndex`. Starts `indexer.py` with `QProcess` (falls back to a thread) and caches the
  result in `$XDG_CACHE_HOME/Kestrel/index.{dirs,files}`. Search is a linear scan with
  heuristic scoring.
- `FileOpWorker` / `OpBridge`: copy and move in a worker thread.
- `BatchRenameDialog`: template-based renaming in two passes, with rollback on error.
- Self-install, used when running from an AppImage:
  - `install()` copies the AppImage to `~/.local/opt/kestrel/` and symlinks it as
    `~/.local/bin/kestrel`.
  - It writes `kestrel.desktop` and the icons, then refreshes the desktop and icon caches.
    `--install-default` also makes Kestrel the default file manager (`xdg-mime`).
  - `uninstall()` removes these files.

### Other modules

- **`indexer.py`.** Standalone process, run at `nice 10`. Walks the tree depth-first and
  avoids symlink loops with `realpath`. Writes its output atomically through `.part` files
  and reports progress on stderr.
- **`inspector.py`.** The inspector panel:
  - metadata;
  - image viewer (zoom, fit, 1:1, fullscreen);
  - text preview (first 300 KB, binary files detected), coloured by `previews.CodeHighlighter`
    when the extension or shebang names a known language, and scrolled to the searched text
    during a search in contents;
  - PDF pages (`previews.PdfPreview`: QtPdf when installed, else every page read through
    Qt's PDF image plugin and rendered as it scrolls into view) and an audio player
    (`previews.AudioPreview`, QtMultimedia, only when installed);
  - folder listing (up to 800 entries);
  - video thumbnail drawn as a film strip.
  
  Updates are debounced by 70 ms.
- **`previews.py`.** A small regex highlighter per language family (keywords, strings,
  numbers, comments, multi-line comments or strings), and the PDF and audio widgets.
- **`shortcuts.py`.** Applies, stores and edits the customisable shortcuts.
- **`options.py`.** The Options window: a category list and one scrolling page per category.
  Each control calls the window's own toggle method (the one its action uses) and ticks the
  action, so the menus, the palette and the window agree. `MainWindow.sync_action_states()`
  ticks the on/off actions from the current state before any menu shows them.
- **`properties.py`.** Properties dialog with General, Permissions, Checksums and Details tabs,
  each slow job in a thread.
  - `DesktopApp` and `all_apps()` parse `.desktop` files (XDG, Flatpak, Snap) and expand `Exec`
    field codes.
  - MIME associations read and write `mimeapps.list` directly rather than calling `xdg-mime`.
    `AppChooser` is the "Open with" dialog.
  - `clean_env()` removes AppImage environment variables before starting other programs.
- **`devices.py`.** Parses `lsblk -J -b` and filters out loop, zram and system partitions.
  - Mount and unmount: `udisksctl`, then `gio mount`, then `umount`.
  - Eject: `udisksctl power-off`.
  - Format: UDisks2 `Block.Format` through `gdbus`.
  - `CommandChain` runs these commands with `QProcess` and turns errors into short French
    messages.
- **`archive.py`.** zip and tar in pure Python; 7z, rar and others through external tools.
  Archives are extracted into a hidden temporary folder, then moved into place: a single
  top-level item is moved as is, otherwise everything goes into a folder named after the
  archive.
- **`tags.py`.** Reads and writes the `user.xdg.tags` extended attribute.
- **`i18n.py` and `lang_en.py`.** Interface language. Texts are written in French and pass
  through `tr()` (templates with named placeholders) or `tr_n()` (counts); in English they
  are looked up in `lang_en.CATALOG`, keyed by the French text. The language is fixed at the
  first import: `KESTREL_LANG`, else the `language` setting, else the system language. Qt's
  default locale follows it, so MIME type names and Qt dialogs match. Dates use
  `date_format()`, sizes and counts format their own separators per language.

## Data on disk

| What | Where |
|---|---|
| Settings and session | `~/.config/Kestrel/Kestrel.conf` (QSettings) |
| "Go to" index | `~/.cache/Kestrel/index.dirs`, `index.files` |
| Generated SVG icons | `~/.cache/Kestrel/icons/` |
| Thumbnails | `~/.cache/thumbnails/` (shared freedesktop cache) |
| Tags | extended attributes on the files themselves |
| Default applications | `~/.config/mimeapps.list` |
| Self-install | `~/.local/opt/kestrel/`, `~/.local/bin/kestrel`, `~/.local/share/applications/kestrel.desktop`, `~/.local/share/icons/hicolor/…` |
