"""Kestrel — fast flat model of one folder, replacing QFileSystemModel for the folder views.

QFileSystemModel freezes the UI for 0.3–1 s when it loads a folder with thousands of entries:
it inserts the entries in batches on the GUI thread and re-sorts after each batch, and the
proxy re-sorts with it. This model lists the folder with ``os.scandir`` (about 10 ms for 5,000
entries), sorts it once with precomputed keys, and publishes everything in one go.

- Small folders are read directly on the GUI thread. If a listing takes longer than
  ``SYNC_BUDGET`` seconds (a huge folder or a slow disk), the rest is read in a worker thread
  and the rows are published in batches.
- Sorting happens here, not in the proxy: ``FolderProxy.sort`` forwards to ``sort_entries``.
- The folder is watched (``QFileSystemWatcher``). A change triggers a background re-scan, and
  only the rows that were added, removed or changed are updated, so selections survive.
- Rename (editing) and drag-and-drop are handled here. Drops are forwarded to
  ``drop_handler(op, paths, dst)``, which runs the copy or move in the background.

The model is flat: its rows are the entries of the current folder and the views use the
invalid index as their root. For the tree view a folder can be expanded (``expand``): its
entries are listed and inserted as rows right below it, one level deeper (``Entry.depth``),
and the folder is watched too. The list and thumbnail views simply never expand anything. It keeps the parts of the QFileSystemModel API that Kestrel uses
(``setRootPath``, ``index(path)``, ``filePath``, ``fileName``, ``isDir``, ``size``,
``lastModified``, ``fileInfo``, ``type``, ``setFilter``, ``directoryLoaded``).

The trash (the home trash's files/ folder, see trash.py) is shown with the other drives'
trashed items merged in: those entries are keyed by their absolute path instead of a name.
There the Name column shows the original name, the Type column the original folder and the
Created column the deletion date; items cannot be renamed nor anything dropped in.
"""
from __future__ import annotations

import heapq
import itertools
import os
import stat as _stat
import threading
import time

from PySide6.QtCore import (QAbstractTableModel, QDateTime, QDir, QFileInfo, QFileSystemWatcher,
                            QMimeData, QMimeDatabase, QModelIndex, Qt, QTimer, QUrl, Signal)

from .core import into_itself, name_taken, natural_key, pretty_path, rename_path
from .i18n import tr
from . import trash as _trash

_DIR_TYPE = tr("Dossier")   # Type column text of folders
SYNC_BUDGET = 0.025      # seconds of listing allowed on the GUI thread before going async
SLOW_BATCH_INTERVAL = 1.0   # s between two batches of a folder that is slow to read
BATCH_INTERVAL = 0.25    # seconds between published batches while a big folder loads
RESCAN_DELAY = 200       # ms to wait after a change notification before re-scanning
COLUMNS = 7              # Name, Size, Type, Modified, Created, Folders, Files

_MIME = QMimeDatabase()

# Item flags, combined once: flags() is called for every row when the current item changes,
# and combining Qt flag enums in Python is slow.
_F_ITEM = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled
_F_NAME = _F_ITEM | Qt.ItemIsEditable
_F_DIR_ITEM = _F_ITEM | Qt.ItemIsDropEnabled
_F_DIR_NAME = _F_NAME | Qt.ItemIsDropEnabled
_F_ROOT = Qt.ItemFlags(Qt.ItemIsDropEnabled) if hasattr(Qt, "ItemFlags") else Qt.ItemIsDropEnabled
_F_NONE = Qt.ItemFlags(0) if hasattr(Qt, "ItemFlags") else Qt.NoItemFlags


class Entry:
    """One directory entry, with the stat data the views and the sort need."""
    __slots__ = ("name", "path", "is_dir", "is_link", "size", "mtime_ms", "uid", "_type", "_birth", "_nat",
                 "parent", "depth", "expanded", "children")

    def __init__(self, name, path, is_dir, is_link, size, mtime_ms, uid, parent=None):
        """Store the listing data; type, birth time and sort key are computed on demand.
        parent is the expanded folder Entry this one was listed from (None at the top level)."""
        self.name, self.path = name, path
        self.is_dir, self.is_link = is_dir, is_link
        self.size, self.mtime_ms = size, mtime_ms
        self.uid = uid
        self._type = self._birth = self._nat = None
        self.parent = parent
        self.depth = parent.depth + 1 if parent is not None else 0
        self.expanded = False
        self.children: dict[str, Entry] = {}

    def signature(self):
        """Return the data that, when it changes, means the row must be refreshed."""
        return (self.is_dir, self.is_link, self.size, self.mtime_ms)

    @property
    def hidden(self) -> bool:
        """True for dot files (hidden on Linux)."""
        return self.name.startswith(".")

    @property
    def nat(self):
        """Natural-sort key of the name (cached)."""
        if self._nat is None:
            self._nat = natural_key(self.name)
        return self._nat

    def type_text(self) -> str:
        """Return the MIME type description shown in the Type column (cached)."""
        if self._type is None:
            self._type = "" if self.is_dir else _MIME.mimeTypeForFile(self.path).comment()
        return self._type

    def birth_ms(self) -> int:
        """Return the creation time in ms since the epoch, or -1 if unknown (cached)."""
        if self._birth is None:
            bt = QFileInfo(self.path).birthTime()
            self._birth = bt.toMSecsSinceEpoch() if bt.isValid() else -1
        return self._birth


def _stat_entry(de):
    """Return (is_dir, is_link, size, mtime_ms) for a DirEntry, or None if it vanished.

    Symlinks are followed, like QFileInfo: a link to a folder counts as a folder. Broken
    links fall back to the link's own data.
    """
    try:
        is_link = de.is_symlink()
        try:
            st = de.stat()
        except OSError:
            if not is_link:
                return None
            st = de.stat(follow_symlinks=False)
        return _stat.S_ISDIR(st.st_mode), is_link, st.st_size, st.st_mtime_ns // 1_000_000
    except OSError:
        return None


def _first2(t):
    """Sort key of a (key, uid, entry) triple: never compares the entries themselves."""
    return t[0], t[1]


class _Prepared:
    """Entries of a big folder built and sorted by the scan thread."""
    __slots__ = ("entries", "keyed", "spec", "show_hidden")

    def __init__(self, entries, keyed, spec, show_hidden):
        self.entries, self.keyed, self.spec, self.show_hidden = entries, keyed, spec, show_hidden


class DirModel(QAbstractTableModel):
    """Flat model of the current folder: listing, sorting, watching, renaming, drag and drop."""
    directoryLoaded = Signal(str)
    renameFailed = Signal(str)
    rootGone = Signal(str)   # the folder shown was deleted or moved away
    _batch = Signal(int, str, object, bool, bool)  # generation, folder, raw entries, final, rescan

    def __init__(self, parent=None):
        """Create an empty model; call setRootPath to load a folder."""
        super().__init__(parent)
        self._root = ""
        self._all: dict[str, Entry] = {}     # every entry of the folder, hidden ones included
        self._rows: list[Entry] = []          # visible entries, in display order
        self._row_of: dict[str, int] = {}     # path -> row
        self._expanded: dict[str, Entry] = {} # path -> expanded folder (tree view)
        self._show_hidden = False
        self._gen = 0
        # set by the view: True while rows must keep their selection (a reset would lose it;
        # the selection lives in the view proxy, so persistentIndexList() here does not see it)
        self.keeps_rows = None
        self._uids = itertools.count(1)   # next() is atomic: the scan thread takes uids too
        self._sort_spec = (0, True, False, None)  # column, ascending, mixed, fuzzy scorer
        self.stats_get = lambda path: None    # folder stats lookup, set by the view (size sort)
        self.drop_handler = None              # callable(op, paths, dst) for drops
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._schedule_rescan)
        self._rescan_timer = QTimer(self)
        self._rescan_timer.setSingleShot(True)
        self._rescan_timer.setInterval(RESCAN_DELAY)
        self._rescan_timer.timeout.connect(self._rescan)
        self._scanning = False
        self._batch.connect(self._on_batch, Qt.QueuedConnection)
        self._child_pending: set[str] = set()
        self._child_timer = QTimer(self)
        self._child_timer.setSingleShot(True)
        self._child_timer.setInterval(RESCAN_DELAY)
        self._child_timer.timeout.connect(self._refresh_children)
        self._trash = False        # showing the trash
        self._extras: list[str] = []   # the other drives' trash folders merged into it

    @property
    def trash_view(self) -> bool:
        """True while the trash is shown."""
        return self._trash

    def _extra_raw(self):
        """The other trashes' items, as listing tuples named by their absolute path."""
        raw = []
        for d in self._extras:
            for t in self._list(d) or []:
                raw.append((os.path.join(d, t[0]), *t[1:]))
        return raw

    def _trash_entry(self, e: Entry) -> Entry:
        """A trashed item sorts by its original name."""
        e._nat = natural_key(_trash.display_name(e.path))
        return e

    # ------------------------------------------------------------------ loading
    def rootPath(self) -> str:
        """Return the folder currently shown."""
        return self._root

    def setRootPath(self, path: str) -> QModelIndex:
        """Show the folder at path and return its index (the invalid root index).

        The folder is read on the GUI thread for up to SYNC_BUDGET seconds; a folder that
        takes longer is finished in a worker thread. directoryLoaded is emitted once it is
        complete (always asynchronously, like QFileSystemModel).
        """
        self._gen += 1
        self._rescan_timer.stop()
        self._scanning = False
        if self._root:
            self._watcher.removePath(self._root)
        if self._extras:
            self._watcher.removePaths(self._extras)
        self._trash = _trash.is_trash_view(path)
        self._extras = _trash.extra_folders(path) if self._trash else []
        if self._expanded:
            self._watcher.removePaths(list(self._expanded))
            self._expanded = {}
        self._child_pending.clear()
        self.beginResetModel()
        self._root = path
        self._all = {}
        self._rows = []
        self._row_of = {}
        self.endResetModel()
        if not path:
            return QModelIndex()
        self._watcher.addPath(path)
        if self._extras:
            self._watcher.addPaths(self._extras)
        gen = self._gen
        try:
            it = os.scandir(path)
        except OSError:
            QTimer.singleShot(0, lambda: self._emit_loaded(gen))
            return QModelIndex()
        raw = []
        deadline = time.perf_counter() + SYNC_BUDGET
        done = True
        try:
            for de in it:
                s = _stat_entry(de)
                if s is not None:
                    raw.append((de.name, *s))
                if time.perf_counter() > deadline:
                    done = False
                    break
        except OSError:
            pass
        if done:
            it.close()
            self._add_entries(raw + self._extra_raw())
            QTimer.singleShot(0, lambda: self._emit_loaded(gen))
        else:
            self._add_entries(raw)
            self._scanning = True
            threading.Thread(target=self._finish_scan, args=(gen, path, it), daemon=True).start()
        return QModelIndex()

    def _emit_loaded(self, gen: int):
        """Emit directoryLoaded if the folder is still the one that was loaded."""
        if gen == self._gen:
            self.directoryLoaded.emit(self._root)

    def _finish_scan(self, gen: int, path: str, it):
        """Worker thread: read the rest of a big folder, publishing batches."""
        raw = []
        last = time.perf_counter()
        try:
            for de in it:
                if gen != self._gen:
                    return
                s = _stat_entry(de)
                if s is not None:
                    # the natural sort key too: computed here, not on the GUI thread
                    raw.append((de.name, *s, natural_key(de.name)))
                # a big folder is shown in one go at the end: each intermediate batch cost a
                # full re-sort and view relayout (~0.2 s at 30,000 rows, the UI froze for up to
                # 0.6 s). Only a slow folder (network, USB) shows what it has so far, now and then.
                if time.perf_counter() - last > SLOW_BATCH_INTERVAL:
                    self._publish(gen, path, raw, False, False)
                    raw, last = [], time.perf_counter()
        except OSError:
            pass
        finally:
            it.close()
        if gen != self._gen:
            return
        raw += [(*t, natural_key(t[0])) for t in self._extra_raw()]
        self._publish(gen, path, self._prepare(path, raw), True, False)

    def _prepare(self, path: str, raw) -> "_Prepared":
        """Scan thread: turn the last listed entries into Entry objects, sorted with the current
        sort, so the GUI thread only merges them with the rows it already shows (building and
        sorting 50,000 entries took ~0.15 s there)."""
        entries = []
        for t in raw:
            e = Entry(t[0], os.path.join(path, t[0]), *t[1:5], next(self._uids))
            e._nat = t[5]
            if self._trash:
                self._trash_entry(e)
            entries.append(e)
        spec, show_hidden = self._sort_spec, self._show_hidden
        key = self._key_func()
        keyed = sorted(((key(e), e.uid, e) for e in entries if show_hidden or not e.hidden),
                       key=_first2, reverse=not spec[1])
        return _Prepared(entries, keyed, spec, show_hidden)

    def _publish(self, gen, path, raw, final, rescan):
        """Send a batch to the GUI thread (ignored if the model was deleted meanwhile)."""
        try:
            self._batch.emit(gen, path, raw, final, rescan)
        except RuntimeError:
            pass

    def _on_batch(self, gen, path, raw, final, rescan):
        """GUI thread: apply a batch from the worker thread."""
        if gen != self._gen or path != self._root:
            return
        if rescan:
            self._scanning = False
            if raw is not None:
                self._apply_rescan(raw)
            elif not os.path.isdir(path):  # the folder itself was deleted or moved away
                self.beginResetModel()
                self._all, self._rows, self._row_of = {}, [], {}
                self.endResetModel()
                self.rootGone.emit(path)
            return
        if isinstance(raw, _Prepared):
            self._add_prepared(raw)
        else:
            self._add_entries(raw)
        if final:
            self._scanning = False
            # a little later, so the new rows are painted (laid out) first and the "loaded"
            # work (current row, counts) runs in its own event, not in the same frozen frame
            QTimer.singleShot(30, lambda g=gen: self._emit_loaded(g))

    def _new_entry(self, name, is_dir, is_link, size, mtime_ms) -> Entry:
        """Create an Entry for a name of the current folder (an absolute path for the other
        drives' trashed items)."""
        e = Entry(name, os.path.join(self._root, name), is_dir, is_link, size, mtime_ms, next(self._uids))
        return self._trash_entry(e) if self._trash else e

    def _visible(self, e: Entry) -> bool:
        """True if the entry is shown with the current hidden-files setting."""
        return self._show_hidden or not e.hidden

    def _add_entries(self, raw):
        """Add listed entries to the folder and show them in sorted order."""
        if not raw:
            return
        new = []
        for t in raw:
            e = self._new_entry(*t[:5])
            if len(t) > 5 and not self._trash:
                e._nat = t[5]
            self._all[e.name] = e
            if self._visible(e):
                new.append(e)
        if not new:
            return
        if not self._rows or (len(new) > 2000 and not self._must_keep()):
            # nothing shown yet, or many rows and no selection to keep: one reset is much
            # cheaper for the proxy and the views than inserting then moving every row
            self.beginResetModel()
            self._rows = self._flatten()
            self._reindex()
            self.endResetModel()
            return
        first = len(self._rows)
        self.beginInsertRows(QModelIndex(), first, first + len(new) - 1)
        self._rows.extend(new)
        self._reindex()
        self.endInsertRows()
        self._resort()

    def _must_keep(self) -> bool:
        """True if rows are selected (or otherwise referenced) and must not be reset."""
        return bool(self.persistentIndexList()) or bool(self.keeps_rows and self.keeps_rows())

    def _add_prepared(self, prep: "_Prepared"):
        """Add entries built and sorted by the scan thread: merge them with the shown rows."""
        if not prep.entries:
            return
        for e in prep.entries:
            self._all[e.name] = e
        if (prep.spec != self._sort_spec or prep.show_hidden != self._show_hidden or self._expanded
                or self._must_keep()):
            # the sort or the hidden files changed meanwhile, or rows must keep their selection
            new = [e for e in prep.entries if self._visible(e)]
            if not new:
                return
            first = len(self._rows)
            self.beginInsertRows(QModelIndex(), first, first + len(new) - 1)
            self._rows.extend(new)
            self._reindex()
            self.endInsertRows()
            self._resort()
            return
        key = self._key_func()
        shown = sorted(((key(e), e.uid, e) for e in self._rows), key=_first2, reverse=not prep.spec[1])
        merged = heapq.merge(shown, prep.keyed, key=_first2, reverse=not prep.spec[1])
        self.beginResetModel()
        self._rows = [t[2] for t in merged]
        self._reindex()
        self.endResetModel()

    # ------------------------------------------------------------------ watching
    def _schedule_rescan(self, path: str):
        """Folder change notification: re-scan shortly (several changes are merged)."""
        if path == self._root or path in self._extras:
            self._rescan_timer.start()
        elif path in self._expanded:
            self._child_pending.add(path)
            self._child_timer.start()

    def _rescan(self):
        """Re-read the current folder in a worker thread."""
        if not self._root:
            return
        if self._scanning:  # a scan is running: try again after it
            self._rescan_timer.start()
            return
        self._scanning = True
        gen, path = self._gen, self._root
        threading.Thread(target=self._rescan_worker, args=(gen, path), daemon=True).start()

    def _rescan_worker(self, gen: int, path: str):
        """Worker thread: list the whole folder for a re-scan (None if it is gone)."""
        raw = []
        try:
            with os.scandir(path) as it:
                for de in it:
                    s = _stat_entry(de)
                    if s is not None:
                        raw.append((de.name, *s))
        except OSError:
            raw = None
        if raw is not None:
            raw += self._extra_raw()
        self._publish(gen, path, raw, True, True)
        if raw is not None and gen == self._gen:
            # the watch may have been dropped if the folder was replaced (e.g. atomic save)
            QTimer.singleShot(0, lambda: self._rewatch(gen))

    def _rewatch(self, gen):
        """Make sure the current folder is still watched."""
        if gen == self._gen and self._root and self._root not in self._watcher.directories():
            self._watcher.addPath(self._root)

    def _apply_rescan(self, raw):
        """Update rows from a fresh listing: remove, refresh and add only what changed."""
        fresh = {t[0]: t for t in raw}
        # removed entries (and entries that changed between file and folder: re-added below)
        gone = [n for n, e in self._all.items() if n not in fresh or fresh[n][1] != e.is_dir]
        for n in gone:
            self._remove_rows(self._all.pop(n))
        changed = False
        for n, e in self._all.items():
            t = fresh[n]
            if t[1:] != e.signature():
                if t[4] != e.mtime_ms and not e.is_dir:   # edited image: its preview is stale
                    from .thumbs import SERVICES   # only if previews are in use
                    thumbs = SERVICES.get("thumbs")
                    if thumbs is not None:
                        thumbs.forget(e.path)
                e.is_dir, e.is_link, e.size, e.mtime_ms = t[1:]
                e._type = e._birth = None
                if self._trash:
                    self._trash_entry(e)
                row = self._row_of.get(e.path)
                if row is not None:
                    self.dataChanged.emit(self.index(row, 0), self.index(row, COLUMNS - 1))
                    changed = True
        added = [t for n, t in fresh.items() if n not in self._all]
        if added:
            self._add_entries(added)
        elif changed:
            self._resort()

    # ------------------------------------------------------------------ tree (expanded folders)
    def _list(self, path: str):
        """List a folder now: [(name, is_dir, is_link, size, mtime_ms)], or None if unreadable."""
        raw = []
        try:
            with os.scandir(path) as it:
                for de in it:
                    s = _stat_entry(de)
                    if s is not None:
                        raw.append((de.name, *s))
        except OSError:
            return None
        return raw

    def _span_end(self, row: int) -> int:
        """Last row of the subtree starting at row (the row itself if nothing is expanded below)."""
        rows, depth, end = self._rows, self._rows[row].depth, row
        while end + 1 < len(rows) and rows[end + 1].depth > depth:
            end += 1
        return end

    def _unwatch(self, e: Entry):
        """Forget the expansions of e and of everything below it."""
        if e.expanded:
            e.expanded = False
            if self._expanded.pop(e.path, None) is not None:
                self._watcher.removePath(e.path)
            for c in e.children.values():
                self._unwatch(c)
            e.children = {}

    def _remove_rows(self, e: Entry):
        """Remove e's row and the rows of its expanded subtree, and drop its expansions."""
        row = self._row_of.get(e.path)
        if row is not None and self._rows[row] is e:
            end = self._span_end(row)
            self.beginRemoveRows(QModelIndex(), row, end)
            del self._rows[row:end + 1]
            self._reindex()
            self.endRemoveRows()
        self._unwatch(e)

    def is_expanded(self, index) -> bool:
        """True if the index is an expanded folder."""
        e = self.entry(index)
        return e is not None and e.expanded

    def expand(self, index) -> bool:
        """List a folder of the tree and show its entries below it. False if not possible."""
        e = self.entry(index)
        if e is None or not e.is_dir or e.expanded:
            return False
        raw = self._list(e.path)
        if raw is None:
            return False
        for t in raw:
            c = Entry(t[0], os.path.join(e.path, t[0]), *t[1:5], next(self._uids), parent=e)
            e.children[c.name] = c
        e.expanded = True
        self._expanded[e.path] = e
        self._watcher.addPath(e.path)
        row = self._row_of[e.path]
        kids = self._sorted([c for c in e.children.values() if self._visible(c)])
        if kids:
            self.beginInsertRows(QModelIndex(), row + 1, row + len(kids))
            self._rows[row + 1:row + 1] = kids
            self._reindex()
            self.endInsertRows()
        self.dataChanged.emit(self.index(row, 0), self.index(row, 0))
        return True

    def collapse(self, index) -> bool:
        """Hide the entries shown below an expanded folder."""
        e = self.entry(index)
        if e is None or not e.expanded:
            return False
        row = index.row()
        end = self._span_end(row)
        if end > row:
            self.beginRemoveRows(QModelIndex(), row + 1, end)
            del self._rows[row + 1:end + 1]
            self._reindex()
            self.endRemoveRows()
        self._unwatch(e)
        self.dataChanged.emit(self.index(row, 0), self.index(row, 0))
        return True

    def expanded_paths(self) -> list[str]:
        """Paths of the expanded folders, parents before their children."""
        return sorted(self._expanded, key=lambda p: (p.count("/"), p))

    def expand_path(self, path: str) -> bool:
        """Expand the shown folder at path (its parent must be shown already)."""
        row = self._row_of.get(path)
        return row is not None and self.expand(self.index(row, 0))

    def collapse_all(self):
        """Collapse every folder (when leaving the tree view). Each top-level subtree is removed
        with removeRows (a layout change may not change the row count)."""
        if not self._expanded:
            return
        row = len(self._rows) - 1
        while row >= 0:
            e = self._rows[row]
            if e.depth == 0:
                if e.expanded:
                    end = self._span_end(row)
                    if end > row:
                        self.beginRemoveRows(QModelIndex(), row + 1, end)
                        del self._rows[row + 1:end + 1]
                        self._reindex()
                        self.endRemoveRows()
                    self._unwatch(e)
            row -= 1
        self._expanded = {}

    def _refresh_children(self):
        """Apply changes in watched expanded folders (they are small: listed on the GUI thread)."""
        pending, self._child_pending = self._child_pending, set()
        for path in pending:
            e = self._expanded.get(path)
            raw = self._list(path) if e is not None else None
            if raw is not None:
                self._sync_children(e, raw)

    def _sync_children(self, e: Entry, raw):
        """Update an expanded folder's rows from a fresh listing."""
        fresh = {t[0]: t for t in raw}
        for n in [n for n, c in e.children.items() if n not in fresh or fresh[n][1] != c.is_dir]:
            self._remove_rows(e.children.pop(n))
        changed = False
        for n, c in e.children.items():
            t = fresh[n]
            if t[1:] != c.signature():
                c.is_dir, c.is_link, c.size, c.mtime_ms = t[1:]
                c._type = c._birth = None
                row = self._row_of.get(c.path)
                if row is not None:
                    self.dataChanged.emit(self.index(row, 0), self.index(row, COLUMNS - 1))
                    changed = True
        new = []
        for n, t in fresh.items():
            if n not in e.children:
                c = Entry(n, os.path.join(e.path, n), *t[1:5], next(self._uids), parent=e)
                e.children[n] = c
                if self._visible(c):
                    new.append(c)
        row = self._row_of.get(e.path)
        if new and row is not None:
            end = self._span_end(row)
            self.beginInsertRows(QModelIndex(), end + 1, end + len(new))
            self._rows[end + 1:end + 1] = new
            self._reindex()
            self.endInsertRows()
            changed = True
        if changed:
            self._resort()

    # ------------------------------------------------------------------ sorting
    def sort_entries(self, column: int, ascending: bool, mixed: bool, scorer=None):
        """Sort the rows: folders first (unless mixed), then the fuzzy-filter score if a scorer
        is given, then the column, then natural name order. Folders stay first in both
        directions and a better fuzzy score always comes first."""
        self._sort_spec = (column, ascending, mixed, scorer)
        self._resort()

    def sort(self, column, order=Qt.AscendingOrder):
        """Qt entry point: sort by column, keeping the current mixed / filter settings."""
        _, _, mixed, scorer = self._sort_spec
        self.sort_entries(column, order == Qt.AscendingOrder, mixed, scorer)

    def _key_func(self):
        """Build the sort key function for the current sort settings."""
        col, asc, mixed, scorer = self._sort_spec
        stats_get = self.stats_get
        # the list is reversed for descending order: flip the parts that must not reverse
        dir_first = 0 if asc else 1
        sign = -1 if asc else 1

        def group(e):
            return 0 if mixed else (dir_first if e.is_dir else 1 - dir_first)

        if col == 1:
            def primary(e):
                if e.is_dir:
                    st = stats_get(e.path)
                    return st[2] if st else -1
                return e.size
        elif col == 2 and self._trash:
            def primary(e):  # the original folder
                return os.path.dirname(_trash.original_path(e.path)).casefold()
        elif col == 4 and self._trash:
            def primary(e):  # the deletion date (ISO 8601 sorts as text)
                return _trash.read_info(e.path)[1]
        elif col == 2:
            def primary(e):  # same text as the Type column
                return _DIR_TYPE.casefold() if e.is_dir else e.type_text().casefold()
        elif col == 3:
            def primary(e):
                return e.mtime_ms
        elif col == 4:
            def primary(e):
                return e.birth_ms()
        elif col in (5, 6):
            k = 0 if col == 5 else 1

            def primary(e):
                st = stats_get(e.path)
                return st[k] if st else -1
        else:
            primary = None

        if col == 0 and scorer is not None:
            if self._trash:
                return lambda e: (group(e), sign * scorer(_trash.display_name(e.path)), e.nat)
            return lambda e: (group(e), sign * scorer(e.name), e.nat)
        if primary is None:
            return lambda e: (group(e), e.nat)
        return lambda e: (group(e), primary(e), e.nat)

    def _sorted(self, entries):
        """Return entries in display order."""
        asc = self._sort_spec[1]
        return sorted(entries, key=self._key_func(), reverse=not asc)

    def _flatten(self):
        """Return the visible entries in display order: each level sorted, the entries of an
        expanded folder right after it."""
        key, rev = self._key_func(), not self._sort_spec[1]
        out = []

        def add(entries):
            for e in sorted(entries, key=key, reverse=rev):
                out.append(e)
                if e.expanded:
                    add([c for c in e.children.values() if self._visible(c)])
        add([e for e in self._all.values() if self._visible(e)])
        return out

    def _resort(self):
        """Re-sort the rows, moving persistent indexes (selection, current item) with them."""
        if len(self._rows) < 2:
            return
        old = self._rows
        new = self._flatten() if self._expanded else self._sorted(old)
        if all(a is b for a, b in zip(old, new)):
            return
        self.layoutAboutToBeChanged.emit()
        pos = {e.uid: i for i, e in enumerate(new)}
        frm = self.persistentIndexList()
        to = []
        for idx in frm:
            e = old[idx.row()] if 0 <= idx.row() < len(old) else None
            to.append(self.createIndex(pos[e.uid], idx.column(), e.uid) if e else QModelIndex())
        self._rows = new
        self._reindex()
        self.changePersistentIndexList(frm, to)
        self.layoutChanged.emit()

    def _reindex(self):
        """Rebuild the path -> row map."""
        self._row_of = {e.path: i for i, e in enumerate(self._rows)}

    # ------------------------------------------------------------------ hidden files
    def setFilter(self, filters):
        """Show or hide dot files (only the QDir.Hidden flag is used; everything else is shown)."""
        show = bool(filters & QDir.Hidden)
        if show == self._show_hidden:
            return
        self._show_hidden = show
        if not self._root:
            return
        self.beginResetModel()
        self._rows = self._flatten()
        self._reindex()
        self.endResetModel()

    # ------------------------------------------------------------------ Qt model API
    def rowCount(self, parent=QModelIndex()):
        """Number of visible entries (the model is flat)."""
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        """Name, Size, Type, Modified, Created, Folders, Files."""
        return 0 if parent.isValid() else COLUMNS

    def index(self, *args):
        """index(row, column, parent=QModelIndex()) as usual, or index(path) for a shown entry
        (of the current folder or of an expanded folder; the invalid root index otherwise)."""
        a0 = args[0]
        if type(a0) is int:  # the common case: index(row, column[, parent])
            column = args[1]
            if (len(args) > 2 and args[2].isValid()) or not (0 <= a0 < len(self._rows)) \
                    or not (0 <= column < COLUMNS):
                return QModelIndex()
            return self.createIndex(a0, column, self._rows[a0].uid)
        if isinstance(a0, str):
            path = a0
            column = args[1] if len(args) > 1 else 0
            row = self._row_of.get(path.rstrip("/") or "/") if self._root else None
            if row is not None:
                return self.createIndex(row, column, self._rows[row].uid)
            return QModelIndex()
        row, column = args[0], args[1]
        parent = args[2] if len(args) > 2 else QModelIndex()
        if parent.isValid() or not (0 <= row < len(self._rows)) or not (0 <= column < COLUMNS):
            return QModelIndex()
        return self.createIndex(row, column, self._rows[row].uid)

    def dir_count(self) -> int:
        """Number of visible folders."""
        return sum(1 for e in self._rows if e.is_dir)

    def entry(self, index) -> Entry | None:
        """Return the Entry of an index, or None for the root / an invalid index."""
        if not index.isValid():
            return None
        r = index.row()
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def data(self, index, role=Qt.DisplayRole):
        """Name (column 0) and type (column 2); the proxy provides everything else."""
        e = self.entry(index)
        if e is None:
            return None
        col = index.column()
        if role in (Qt.DisplayRole, Qt.EditRole):
            if self._trash:
                if col == 0:
                    return _trash.display_name(e.path)
                if col == 2:
                    orig = _trash.original_path(e.path)
                    return pretty_path(os.path.dirname(orig)) if orig else ""
            if col == 0:
                return e.name
            if col == 2:
                return _DIR_TYPE if e.is_dir else e.type_text()
        return None

    def flags(self, index):
        """Items are selectable, draggable and renamable; folders and the root accept drops."""
        if not index.isValid():
            return _F_NONE if self._trash else _F_ROOT
        return self.flags_at(index.row(), index.column())

    def flags_at(self, r: int, column: int):
        """flags() of row r, column (also used by the view proxy, which skips mapToSource)."""
        rows = self._rows
        if not 0 <= r < len(rows) or self._trash:   # trashed items: no rename, no drop
            return _F_ITEM
        if rows[r].is_dir:
            return _F_DIR_NAME if column == 0 else _F_DIR_ITEM
        return _F_NAME if column == 0 else _F_ITEM

    def setData(self, index, value, role=Qt.EditRole):
        """Rename the entry (column 0, edit role)."""
        e = self.entry(index)
        if e is None or role != Qt.EditRole or index.column() != 0:
            return False
        new = str(value).strip()
        if not new or str(value) == e.name:   # unchanged, edge spaces included
            return False
        if "/" in new or new in (".", ".."):
            self.renameFailed.emit(tr("Nom invalide : « {name} »", name=new))
            return False
        dst = os.path.join(os.path.dirname(e.path), new)
        if name_taken(e.path, dst):
            self.renameFailed.emit(tr("« {name} » existe déjà", name=new))
            return False
        try:
            rename_path(e.path, dst)
        except OSError as err:
            self.renameFailed.emit(tr("Impossible de renommer : {error}", error=err.strerror or err))
            return False
        row = index.row()
        if e.expanded:  # its rows below carry the old path: fold it first
            self.collapse(self.index(row, 0))
        siblings = e.parent.children if e.parent is not None else self._all
        del siblings[e.name]
        e.name, e.path = new, dst
        e._type = e._nat = None
        siblings[new] = e
        if not self._visible(e):
            self.beginRemoveRows(QModelIndex(), row, row)
            del self._rows[row]
            self._reindex()
            self.endRemoveRows()
            return True
        self._reindex()
        self.dataChanged.emit(self.index(row, 0), self.index(row, COLUMNS - 1))
        self._resort()
        return True

    # ------------------------------------------------------------------ drag and drop
    def mimeTypes(self):
        """Dragged items are file URLs."""
        return ["text/uri-list"]

    def mimeData(self, indexes):
        """Return the URLs of the dragged entries."""
        seen, urls = set(), []
        for idx in indexes:
            e = self.entry(idx)
            if e is not None and e.uid not in seen:
                seen.add(e.uid)
                urls.append(QUrl.fromLocalFile(e.path))
        md = QMimeData()
        md.setUrls(urls)
        return md

    def supportedDragActions(self):
        """Entries can be copied or moved."""
        return Qt.CopyAction | Qt.MoveAction

    def supportedDropActions(self):
        """Drops copy or move."""
        return Qt.CopyAction | Qt.MoveAction

    def canDropMimeData(self, data, action, row, column, parent):
        """Accept local file URLs."""
        return data.hasUrls() and action in (Qt.CopyAction, Qt.MoveAction)

    def dropMimeData(self, data, action, row, column, parent):
        """Copy or move dropped files into the folder dropped on (or the current folder).

        The operation is handed to drop_handler, which runs it in the background. Files that
        are already in the target folder, and a folder dropped into itself, are skipped.
        """
        if action not in (Qt.CopyAction, Qt.MoveAction) or not data.hasUrls() or self.drop_handler is None:
            return False
        e = self.entry(parent)
        dst = e.path if (e is not None and e.is_dir) else self._root
        if not dst:
            return False
        paths = []
        for u in data.urls():
            if not u.isLocalFile():
                continue
            p = u.toLocalFile().rstrip("/") or "/"
            if os.path.dirname(p) == dst or p == dst or dst.startswith(p + "/") or into_itself(p, dst):
                continue
            paths.append(p)
        if not paths:
            return False
        op = "move" if action == Qt.MoveAction else "copy"
        handler = self.drop_handler
        QTimer.singleShot(0, lambda: handler(op, paths, dst))
        return True

    # ------------------------------------------------------------------ QFileSystemModel-like helpers
    def filePath(self, index) -> str:
        """Full path of an entry; the current folder for the root index."""
        e = self.entry(index)
        return e.path if e is not None else self._root

    def fileName(self, index) -> str:
        """Name of an entry (its name on disk; for the other drives' trashed items too)."""
        e = self.entry(index)
        if e is None:
            return os.path.basename(self._root.rstrip("/"))
        return os.path.basename(e.path) if self._trash else e.name

    def isDir(self, index) -> bool:
        """True for folders and links to folders (and for the root)."""
        e = self.entry(index)
        return e.is_dir if e is not None else True

    def size(self, index) -> int:
        """Size in bytes (of the link target for symlinks)."""
        e = self.entry(index)
        return e.size if e is not None else 0

    def lastModified(self, index) -> QDateTime:
        """Modification time."""
        e = self.entry(index)
        if e is None:
            return QDateTime()
        return QDateTime.fromMSecsSinceEpoch(e.mtime_ms)

    def fileInfo(self, index) -> QFileInfo:
        """QFileInfo of an entry (or of the current folder for the root)."""
        return QFileInfo(self.filePath(index))

    def type(self, index) -> str:
        """Type description, as in the Type column."""
        e = self.entry(index)
        if e is None:
            return _DIR_TYPE
        return _DIR_TYPE if e.is_dir else e.type_text()
