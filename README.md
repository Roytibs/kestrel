# Kestrel

[![Tests](https://github.com/Roytibs/kestrel/actions/workflows/tests.yml/badge.svg)](https://github.com/Roytibs/kestrel/actions/workflows/tests.yml)

A fast, keyboard-friendly file manager for Linux, written in Python with Qt (PySide6).

Kestrel borrows the ergonomics of File Pilot (tabs in the title bar, split view, instant
"Go to", command palette, batch rename, preview panel) but is written from scratch. The user
interface is in French or English: it follows the system language, or the choice in
Options → General.

![Kestrel](docs/screenshots/kestrel.png)

**Current version: 1.5.20.** See [CHANGELOG.md](CHANGELOG.md) and
[docs/STATUS.md](docs/STATUS.md) for where the project stands.

## Features

- **Tabs in the title bar.** Frameless window. You can drag a tab out to split the view right
  or bottom, lock a tab, reopen closed tabs (Ctrl+Shift+T), and close the window by closing
  its last tab.
- **Split view.** Two panes side by side or stacked. F6 switches pane; F7 and F8 copy or move
  to the other pane.
- **Instant "Go to"** (Ctrl+P). Fuzzy search over an index of your home folder and mounted
  volumes. A background process builds the index.
- **Command palette** (Ctrl+Shift+P). Every action with its shortcut, fuzzy-searchable.
- **Views.** Details, tree (expandable folders), list and icons. One zoom level (Ctrl+wheel)
  goes through them, with an animated morph between layouts.
- **Folder sizes and item counts** in the details view, computed in the background.
- **Inspector panel** (Space), on the right or at the bottom. Shows metadata and previews
  images (zoom, fullscreen), text and code (syntax colouring), PDF pages, audio (play / seek),
  folder contents and video thumbnails.
- **Filtering.** Type anywhere to filter the current folder; Ctrl+Shift+F searches subfolders
  too, Ctrl+Alt+F searches inside the files (with ripgrep when installed): each file unfolds
  into every matching line, and choosing a line shows it in the inspector.
- **Options window** (Ctrl+,): general, appearance, scrolling, shortcuts and system settings,
  applied at once.
- **Customisable shortcuts** (Options → Raccourcis), with conflict checks.
- **Batch rename** with templates (`{nom}`, `{ext}`, `{n}`, `{date}`, `{dossier}`). It works in
  two passes so names can be swapped, and rolls back on error.
- **Archives.** Compress to zip, tar.gz, tar.xz or 7z. Extract zip and tar natively, other
  formats with 7z, bsdtar, unrar or unar. Path-traversal protection.
- **Devices.** The sidebar shows drives with usage bars. Mount, unmount, eject and format
  through UDisks2.
- **Properties dialog.** Permissions, checksums (MD5 to SHA-512), media details, and choice of
  the default application per file type.
- **Tags** stored in the `user.xdg.tags` extended attribute, compatible with KDE.
- **Freedesktop integration.** Shared thumbnail cache, `mimeapps.list`, the trash (every drive's,
  with restore and empty), and self-install
  as a desktop application. Chosen as the **default file manager** in the desktop's settings
  (KDE's Default Applications…), Kestrel also handles Firefox's "Show in folder" and becomes the
  **file chooser of other applications**: "Open…" and "Save as…" of the applications that use
  the desktop portal (GTK and Flatpak applications, Firefox…) show Kestrel's folder view.
  Choosing another file manager there gives it all back, even while Kestrel is closed.
- Dark and light themes, animated smooth scrolling, optional GPU rendering.

## Running from source

Requirements: Python ≥ 3.9 (3.12+ recommended, see [docs/STATUS.md](docs/STATUS.md)) and
PySide6 ≥ 6.5.

```sh
pip install PySide6-Essentials        # or your distribution's pyside6 package
cd src && python3 -m kestrel
```

Or install it as a package:

```sh
pip install .
kestrel
```

To get a menu entry for a source checkout, point a `.desktop` file at a small launcher that
runs `python3 -m kestrel` with `PYTHONPATH` set to `src/`, and set
`KESTREL_DESKTOP_ID` to the name of that `.desktop` file (without `.desktop`) so the task
manager can match and pin the window.

Useful flags: `--no-session` (don't restore or save tabs), `--version`, `--install` and
`--uninstall` (desktop integration).

### Optional tools

Kestrel runs these external tools when they are installed:

| Feature | Tools |
|---|---|
| Devices | `lsblk`, `udisksctl`, `gdbus`, `gio`, `mkfs.*`, `eject`, `gparted` / `gnome-disks` / `partitionmanager` |
| Archives | `7z` / `7zz` / `7za`, `bsdtar`, `unrar`, `unar` |
| Video thumbnails and media info | `ffmpegthumbnailer`, `ffmpeg`, `ffprobe` |
| Terminal | the first of `x-terminal-emulator`, `gnome-terminal`, `konsole`, `kitty`, `alacritty`, … |
| Sharing | `kdeconnect-cli` |

## AppImage

Releases are distributed as `Kestrel-<version>-x86_64.AppImage` (embedded Python 3.12,
PySide6-Essentials, the audio part of PySide6-Addons and Qt's PDF library, see [docs/BUILDING.md](docs/BUILDING.md)). On first launch from an AppImage, Kestrel offers to install itself into
`~/.local` (desktop entry, icons and a `kestrel` launcher). An AppImage manager such as Shelly
works as well.

To build one from the current sources: `tools/build_appimage.sh` (details in
[docs/BUILDING.md](docs/BUILDING.md)).

## Tests

`tools/run_tests.sh` runs every suite and reports each one (set `PYTHON` to use another
interpreter). GitHub Actions runs it on every push and pull request, with Python 3.9 and 3.13
and PySide6-Essentials from PyPI. One suite at a time:

```sh
QT_QPA_PLATFORM=offscreen python3 tests/test_app.py       # whole application
QT_QPA_PLATFORM=offscreen python3 tests/test_dirmodel.py  # folder model
QT_QPA_PLATFORM=offscreen python3 tests/test_tree.py      # tree view, view levels
QT_QPA_PLATFORM=offscreen python3 tests/test_fileops.py   # copy, move, trash, delete
QT_QPA_PLATFORM=offscreen python3 tests/test_behaviour.py # tabs, batch rename, index rules
QT_QPA_PLATFORM=offscreen python3 tests/test_previews_search.py  # previews, search in contents
QT_QPA_PLATFORM=offscreen python3 tests/test_shortcuts.py # shortcut editor
QT_QPA_PLATFORM=offscreen python3 tests/test_options.py   # Options window, main menu
python3 tests/test_i18n.py                                 # every text translated (reads the source)
QT_QPA_PLATFORM=offscreen python3 tests/test_english.py   # English interface, no French left
```

The tests run headless in a temporary `HOME`. `test_app.py` uses fake `lsblk` and
`udisksctl` tools.

## Repository layout

```
src/kestrel/        the application (Python package)
  app.py            main window: actions, panes, settings, session, entry point
  filemenu.py       file context menu and its submenus (mixin of the main window)
  fileactions.py    clipboard, file operations, archives, devices (mixin of the main window)
  desktop.py        new window, restart, install, default file manager (mixin of the main window)
  fm1.py            the org.freedesktop.FileManager1 D-Bus service (Firefox's "Show in folder")
  network.py        NAS and network shares: saved places, Avahi discovery, mounting through kio-fuse
  keyring.py        passwords of network places in the desktop's wallet (Secret Service)
  instance.py       kestrel FOLDER while Kestrel runs: a new tab in its window (session bus)
  trash.py          the trash: every drive's trash, original paths, restore, empty
  roles.py          the desktop roles follow the desktop's choice of file manager (systemd watch)
  portal.py         the file chooser portal backend (D-Bus side, portal configuration)
  chooser.py        the file chooser dialog served to other applications (kestrel --portal)
  vendor/jeepney/   jeepney 0.9.0, pure-Python D-Bus (MIT), used by portal.py
  qtcache.py        AppImage only: Qt and Python files loaded from a copy outside it (faster start)
  folderview.py     one folder tab: toolbar, views, view levels, navigation
  folderproxy.py    filter proxy between the folder model and the views
  views.py          details tree, search result items, view level popup
  foldersearch.py   filter, recursive and content search (mixin of the folder tab)
  tabs.py           a pane: tab bar, tab drag and drop
  sidebar.py        places, bookmarks, drives, devices, tags
  pickers.py        "Go to" picker and command palette
  pathbar.py        breadcrumb / editable address bar
  transition.py     animated morph between view levels
  widgets.py        small shared widgets (window corners and controls, header bars…)
  dirmodel.py       folder model: background listing, sorting, watching, rename, drag and drop
  look.py           stylesheet and theme switch (re-exports the five modules below)
  palette.py        dark and light palettes, the active one in T
  icons.py          SVG icons: pictograms, places, file types, icon for a path
  thumbs.py         thumbnails and folder statistics, in background threads
  scrolling.py      smooth scrolling
  delegates.py      item rendering for the views, sidebar and command lists
  core.py           UI-independent logic: utilities, file index, file operations, batch rename, install
  indexer.py        standalone indexer process for "Go to"
  inspector.py      inspector / preview panel
  previews.py       code highlighting, PDF and audio previews
  shortcuts.py      customisable shortcuts and their editor
  options.py        the Options window
  opdialog.py       transfer window of file operations (speed, time left, pause)
  properties.py     properties dialog, "Open with", MIME associations
  devices.py        drives: lsblk, UDisks2 mount/unmount/eject/format
  archive.py        compression and extraction
  tags.py           extended-attribute tags
recipe/             AppImage metadata (desktop file, AppStream, icon, entry point)
tools/              AppImage build and repacking, icon rendering, screenshot scripts
tests/              headless tests
docs/               architecture, design decisions, status, build notes
```

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the code is organised.
- [docs/DECISIONS.md](docs/DECISIONS.md): design choices and why they were made.
- [docs/STATUS.md](docs/STATUS.md): current state, known issues, ideas.
- [docs/BUILDING.md](docs/BUILDING.md): building the AppImage.

## License

[MIT](LICENSE). `src/kestrel/vendor/jeepney` is [jeepney](https://gitlab.com/takluyver/jeepney)
0.9.0 by Thomas Kluyver, MIT licence (`src/kestrel/vendor/jeepney/LICENSE`), with only its
imports made relative.
