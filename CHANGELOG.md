# Changelog

Versions before 1.5.15 were developed in the claude.ai web environment and shipped only as
AppImages; their individual changes were not recorded. This history starts when the code was
brought into a local repository.

## 1.5.36 — 2026-12-29
### Added
- **NAS and network shares.** Right-click in Storage → "Ajouter un NAS ou un partage réseau…"
  adds a network place: a NAS or
  Windows share (smb://truenas.local/films, \\\\nas\\films or just truenas.local/films), an SSH
  server (sftp://), WebDAV. The servers the local network announces (Avahi) are listed, a
  click fills in the address. The place stays in the sidebar with a NAS icon; a click mounts it
  through KDE's kio-fuse as a local folder and opens it. kio-fuse cannot ask for a password:
  when the server refuses, Kestrel asks for the user and password, mounts the place again with
  them, and keeps the password in the desktop's wallet (Secret Service: KWallet, GNOME
  Keyring…) if wanted; the next time it is taken from there, and a password the server no
  longer accepts is forgotten and asked again. The breadcrumbs and the tab show
  the place's name rather than kio-fuse's folder, Up stops at the server, and an address typed
  in the path bar opens the same way. Right-click: open in a new tab, edit, remove.

### Improved
- **Folders opened from outside go to the Kestrel window already open.** `kestrel FOLDER` (a
  terminal, a script, another application, a file manager action) while Kestrel runs opens
  FOLDER in a new tab of its last active window, and a file shown selected in its folder,
  instead of a second window; the second launch quits at once. `--new-window` starts a window
  of its own, as "Ouvrir dans une nouvelle fenêtre" does. Each Kestrel serves
  `org.kestrel.Kestrel` on the session bus (instance.py).

### Added
- **A complete trash.** The trash (sidebar → Corbeille) shows the items of every trash at once:
  yours and the other drives' (`.Trash-<uid>` at their top, where items deleted there go), with
  their original names (two "photo.jpg" stored as "photo.jpg" and "photo.jpg.2" both read
  "photo.jpg"), where they came from and when they were deleted (Emplacement d'origine, Supprimé
  le). A bar above the list counts them and offers **Restaurer** (back where they came from; a
  name taken meanwhile gets another one, a deleted folder is recreated) and **Vider la
  corbeille** (every drive, after confirmation; records left without their item go too). The
  context menu of trashed items starts with Restaurer; right-clicking the sidebar's Corbeille
  offers to empty it. Its icon is full when any trash holds something. Trashed items cannot be
  renamed and nothing can be dropped into the trash.

### Improved
- **Updates through an AppImage manager**: the AppImage's menu entry carries its version
  (X-AppImage-Version), so Shelly and the like show it and compare it with the latest GitHub
  release instead of "Unknown".

### Fixed
- An AppImage updated under another file name (an AppImage manager renaming it) made the watch
  on the desktop's choice of file manager believe Kestrel was gone and give its roles back: it
  now starts the program of Kestrel's menu entry, which then points everything at the new file.
- Uninstalled by Shelly, Kestrel could not clean up: Shelly deletes ~/.local/share/Kestrel,
  where the watch's script was, so the file dialogs stayed Kestrel's until the next request.
  The script now sits next to its systemd units.

## 1.5.32 — 2026-12-22
### Improved
- **The file chooser window looks like the explorer**: the places panel is drawn as the
  sidebar (Favoris, Emplacements, Stockage with the drives' usage bars, the current place lit);
  the bottom is a tidy grid as in KDE's dialogs, the name field with the main button at its
  right and the type with Cancel below it; "New folder" is a button in the toolbar. In "Open"
  the field shows the chosen file's name, and a name or path can be typed there. A disabled
  main button no longer looks enabled.

### Fixed
- The desktop's choice of file manager could be missed when mimeapps.list changed twice within
  a clock tick (file times are coarse on many kernels): the files' contents are compared now.
  Kestrel's own install or uninstall decides when the desktop sets no file manager at all.

## 1.5.31 — 2026-12-22
### Changed
- **The desktop's choice of file manager decides** (KDE's System Settings → Default
  Applications, GNOME's…): when it is Kestrel, Kestrel also answers Firefox's "Show in folder"
  and the other applications' "Open…" / "Save as…" windows; when it is another one, all of it
  goes back to the desktop. The two switches in Options → Système are gone: the page shows the
  current file manager and opens the desktop's settings. An installed Kestrel sets up a systemd
  user watch (kestrel-roles.path) on mimeapps.list and the menu entries, so the change applies
  at once even when Kestrel is not running; if Kestrel was removed by another tool, the watch
  gives everything back and removes itself. The choice is read from mimeapps.list itself:
  xdg-mime skips a menu entry whose program path is quoted (as AppImage managers write them).

### Fixed
- **Kestrel uninstalled by another tool** (an AppImage manager such as Shelly deleting the
  AppImage): a file chooser process already running went on answering, so "Open…" dialogs
  still showed Kestrel, and "Show in folder" failed. Kestrel's background processes now
  notice their AppImage is gone, give the file dialogs back to the desktop and leave; the
  file manager service's activation file removes itself instead of failing.

### Improved
- **Faster start with the AppImage** (about 125 ms, a third: ~390 → ~265 ms to the first
  paint, measured cold): an AppImage is mounted afresh at every launch and its files read and
  decompressed again, so after the first launch of an AppImage Kestrel keeps a copy of the
  files every start loads outside it (~95 MB in ~/.cache/Kestrel/qt: Qt's libraries, PySide's
  modules, its own package and the standard modules it uses) and loads them from there. The
  copy belongs to one AppImage file and is replaced along with it; any mismatch means a
  normal start.
- **Smaller AppImage** (108 → 74 MB): the parts of PySide6-Essentials Kestrel never loads
  (QML, Quick, Designer, Qt's tools, unused plugins) are left out, keeping every library a
  kept file needs (checked at build time).
- The inspector is built when first shown, and the drives are listed while Qt starts; the
  AppImage starts Python directly instead of through two shells that stayed alive.

## 1.5.30 — 2026-12-21
### Fixed
- **Default file manager** (1.5.29): Kestrel took the desktop's file manager service
  (Firefox's "Show in folder") at start only when the file chooser option was on too.

### Improved
- **Faster start** (about 50 ms with the AppImage): with the split view closed, the second
  pane's tabs are built when it first opens instead of at start; the PDF and audio previews
  (QtPdf, QtMultimedia and QtNetwork) and the Properties window load on first use.

## 1.5.29 — 2026-12-20
### Improved
- **File chooser for other applications** (Options → Système, off by default): "Open…" and
  "Save as…" of the applications that ask the desktop portal for a file (GTK and Flatpak
  applications, Firefox, Chrome…) show Kestrel's folder view, with places, type filters, the
  application's options (encoding…), new folder and overwrite confirmation. Kestrel becomes
  the portal's FileChooser backend from the user's own configuration (no root): a
  `kestrel.portal` file, one line in `~/.config/xdg-desktop-portal/<desktop>-portals.conf`
  (the previous value kept and restored when the option is turned off) and a D-Bus
  activation file starting `kestrel --portal` on demand. Since the portal gives no dialog at
  all when its backend cannot start, the activation checks that Kestrel is still there (an
  AppImage replaced by a newer one) and otherwise hands the role back to the desktop's file
  chooser; the next Kestrel takes it again. D-Bus for this goes through jeepney (pure Python,
  MIT), shipped in `kestrel/vendor`.
- Locked tabs and each tab's back/forward history are kept across restarts.
- When the folder shown is deleted or moved away, the tab goes to its nearest parent (it
  stayed on an empty, dead folder).
- Copy/Move to the other pane (F7/F8) never acts on a folder the user cannot see: with the
  split closed, the first press only opens it (showing the destination), the next one copies
  or moves. When both panes show the same folder, it no longer makes "name (2)" copies but
  asks for a destination in the other pane.
- Text previews of Latin-1 / Windows-1252 and UTF-16 files.
- "Go to" leaves out files deleted since the index was built.
- "archive.tar.gz" copied next to itself becomes "archive (2).tar.gz", and batch rename keeps
  ".tar.gz" as the extension. A copy never replaces an existing file, even in a race.
- Zip extraction no longer restores setuid/setgid bits; 44.1 kHz audio shows as 44.1 kHz.
- Applications with Terminal=true start through xdg-terminal-exec when present, and with the
  right argument for gnome-terminal, kitty and foot.

### Fixed — data loss and freezes
- Ejecting a data partition of an SD card or eMMC disk that also holds the system unmounted
  /boot (and tried /) before powering the disk off: only that partition is unmounted now.
- Compressing a folder containing an unreadable subfolder made a zip/tar.gz silently missing
  its contents: the compression now stops with the error.
- Compressing search results with the same name from different folders (two README.md) kept
  only one of them in a zip: names are now relative to their common folder (zip, tar, 7z).
- 7z: a name with "*" or "?" also archived the files it matched as a wildcard, and links were
  followed (copying what they point to, or looping on "link → ."): stored as links now.
- Delete inside the Trash folder trashed the item a second time, losing where it came from: it
  now offers permanent deletion, which also removes its .trashinfo record.
- **Moving a folder into a symlink that points to it (or into it) deleted the whole folder.**
  The "into itself" check did not resolve symlinks; the rename then failed and the fallback
  copied the folder into itself and deleted the original. The check now resolves links
  (worker and drops), and a failed rename falls back to copy + delete only across
  filesystems (EXDEV). Copying into such a link no longer recurses for ever.
- Choosing a default application could empty ~/.config/mimeapps.list (all associations
  lost) when the file had a line without "=", a byte order mark or a non-UTF-8 byte; and
  rewriting it dropped every comment. Only the lines concerned are now changed.
- Selecting a named pipe with the inspector open, or opening its Properties, froze Kestrel
  (the preview code opened it). Copying a folder holding a pipe, or zipping it, hung for
  ever with Cancel ignored: pipes are now recreated, other special files reported.
- Batch rename: "\0" in regex mode is the whole match (as in sed), names with a NUL or over
  255 bytes are flagged in the preview, an error rolls every name back (it could leave all
  files named "*.kestrel-tmp-…"), and names close to 255 bytes can be renamed.

### Fixed
- Opening a folder from another application (desktop, xdg-open, kestrel FOLDER) replaced the
  saved tabs with that folder when the window closed: such windows keep the saved session.
- --uninstall left Kestrel as the default file manager (D-Bus activation file pointing at the
  removed program, folders associated with a missing menu entry): both are undone first.
- --install from a source folder wrote a menu entry that could not start (No module named kestrel).
- file://localhost/… and file:/… arguments were ignored; a file:// address of another machine
  no longer opens the local path of the same name.
- Shortcut chips in menus and the palette showed "Del", "Shift" in French: "Suppr", "Maj".
- Sizes in French used a decimal point ("1.5 Go"): "1,5 Go", as in Properties.
- "1 o (1 octets)", "1 sur 1 éléments", "1 éléments/s": singular forms.
- Properties of items from different folders showed the first one's folder, and "0 fichier".
- A hand-edited geometry or hiddenCols setting could stop Kestrel from starting.
- The window activation token received from another application was passed on to every
  application started afterwards.
- Zip refused files dated before 1980; extracted folders were private (0700).
- Content search with ripgrep: a binary-file notice showed as a result; very long lines (minified
  code) showed "[Omitted long matching line]"; an outdated search kept scanning until done.
- A thumbnail stayed the old image after the file was edited, until F5. A video whose
  ffmpegthumbnailer timed out got no thumbnail (no ffmpeg fallback) and left a temp file.
- Mounting a drive whose label ends with "." opened a folder that does not exist.
- Middle-click on a drive not mounted yet opened a bogus tab instead of mounting it.
- Unmounting a drive kept a locked tab on it and cleared the wrong folder-size cache.
- Two windows indexing at once crashed one indexer ("Go to" then slowed the window).
- "Go to" could not open a folder whose name is not UTF-8.
- After cancelling a trash operation, the message counted every item as trashed.
- Tags were offered on symlinks (which cannot hold them); "&" in tag and device names was
  shown as a keyboard accelerator.
- "Open with <application>" did nothing since 1.5.25 (see the split below).
- A tab opened on a folder that is gone or unreadable (Reopen closed tab, a moved tab, a
  restored session, another application's request) had no folder: New folder and Paste
  then acted on the process's working directory. It opens the nearest readable parent.
- Reopen closed tab reopened tabs that had been moved between panes, not the closed one.
- Session restore picked the wrong current tab when an earlier tab's folder was gone.
- Moving the right pane's only tab to the left kept it on both sides; a tab dropped from
  another window onto "split right/bottom" kept the split's placeholder tab.
- Back/Forward to a deleted folder left the history position wrong; going to the folder
  already shown added duplicate history entries.
- The path bar read relative paths against the process's folder, and an empty entry jumped
  there; they are now relative to the folder shown.
- F5 kept the selection and the filter; after typing a filter, Enter opens the highlighted
  file; content search no longer keeps the previous results when the query gets too short.
- Clearing the sidebar filter restores the sections the user had collapsed.
- One file named with a superscript or a circled digit (cm2², ①) emptied the folder view.
  Names now sort with accents and case ignored (École with E, Œuvre with OE).
- F2 then Enter on a name with a leading or trailing space renamed it.
- Changing only the case of a name ("Photo.JPG" → "photo.jpg") on a disk that ignores case
  (exFAT, FAT, NTFS USB drives) was refused as "already exists" (F2, Properties, batch
  rename); and on exFAT a direct rename silently did nothing. It now goes through a
  temporary name. Checked on a real exFAT disk.
- Zip archives failed on a non-UTF-8 file name.
- Properties of a link: the size, contents and checksums are the target's; the owner is
  shown, and the note says a link's own permissions cannot change. Recursive permissions
  that remove the owner's access are applied to the contents first.
- Applications: Hidden=true entries ("deleted" ones) and entries whose TryExec program is
  missing are ignored; field codes inside an argument (--file=%f) and the escapes of the
  Exec key are expanded.
- A shortcut on the ";" key was lost after a restart: shortcuts are now stored as a JSON list
  (the older ";"-joined values are still read).
- Batch rename of a whole folder that was deleted or became unreadable raised an error;
  FileManager1 properties for missing files too.
- test_fileops removes its temporary folder in ~/.cache even after an interrupted run.

- Code: "Open with" broke in 1.5.25 because the window's new relaunch method had the same
  name as the file menu's and replaced it. The two are now named apart, and a test fails if
  the window and its mixins define a method twice.
- Code: the window's desktop side (new window, restart, install, default file manager)
  moved from app.py to desktop.py.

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
