"""Kestrel — the filter proxy between a folder's DirModel and its views: name filter,
folder sizes and counts from the stats service, and a per-role data cache."""
from __future__ import annotations

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor

from .core import fuzzy_score, human_size
from .i18n import date_format, date_strftime, tr, tr_n
from .look import T, icon_for, services


# --------------------------------------------------------------------------
# Modèle filtré / trié (dossiers d'abord, tri naturel) + icônes et tailles
# --------------------------------------------------------------------------
class FolderProxy(QSortFilterProxyModel):
    """Sort/filter proxy for a folder view: folders first (optional), natural sort,
    fuzzy name filter, folder sizes/counts from the stats service, and a per-role data cache."""
    HEADERS = (tr("Nom"), tr("Taille"), tr("Type"), tr("Modifié le"), tr("Créé le"), tr("Dossiers"), tr("Fichiers"))
    # in the trash: where the items came from and when they were deleted
    TRASH_HEADERS = {2: tr("Emplacement d'origine"), 4: tr("Supprimé le")}

    def __init__(self, parent=None):
        """Set up the filter state and clear the data cache on any model change."""
        super().__init__(parent)
        self.root_path = ""
        self.pattern = ""
        self.hide_dirs = False
        self.file_filter = None   # name -> bool, for files (file chooser)
        self.mixed = False  # False = dossiers d'abord
        self.setDynamicSortFilter(True)
        self._cache: dict = {}
        self._asc = True
        self._sort_column = 0
        for sig in (self.layoutChanged, self.modelReset, self.rowsInserted, self.rowsRemoved,
                    self.rowsMoved, self.dataChanged, self.layoutAboutToBeChanged):
            sig.connect(self.clear_cache)

    def sort(self, column, order=Qt.AscendingOrder):
        """Sort by forwarding to the file model (DirModel sorts in one pass with precomputed
        keys); the proxy itself never sorts, it only filters and keeps the model's order."""
        self._asc = order == Qt.AscendingOrder
        self._sort_column = column
        pattern = self.pattern
        scorer = (lambda name: fuzzy_score(pattern, name)) if pattern and column == 0 else None
        self.sourceModel().sort_entries(column, self._asc, self.mixed, scorer)

    def clear_cache(self, *args):
        """Drop all cached data and paths."""
        self._cache.clear()

    def set_root(self, path: str):
        """Set the directory whose direct children are filtered."""
        self.root_path = path
        self._cache.clear()
        self.invalidateFilter()

    def set_pattern(self, text: str):
        """Set the fuzzy filter pattern and re-filter."""
        self.pattern = text.strip().lower()
        self._update_identity()
        self._cache.clear()
        self.invalidateFilter()

    def path_of(self, index) -> str:
        """Return the file path for a proxy index (cached)."""
        key = (index.row(), -1, index.internalId())
        p = self._cache.get(key)
        if p is None:
            p = self._cache[key] = self.sourceModel().filePath(self.mapToSource(index))
        return p

    _MISS = object()
    # rôles dont la valeur ne dépend que du fichier : mis en cache entre deux images
    _CACHED_ROLES = frozenset((int(Qt.DisplayRole), int(Qt.DecorationRole), int(Qt.ForegroundRole),
                               int(Qt.TextAlignmentRole), int(Qt.FontRole), int(Qt.BackgroundRole),
                               int(Qt.CheckStateRole), int(Qt.SizeHintRole), int(Qt.ToolTipRole),
                               int(Qt.StatusTipRole), int(Qt.WhatsThisRole), int(Qt.AccessibleTextRole)))

    # the only roles the folder views get anything for (DirModel answers Display/Edit only):
    # Qt asks for about a dozen roles per cell when it paints, the rest are answered at once
    _PROVIDED_ROLES = frozenset((int(Qt.DisplayRole), int(Qt.EditRole), int(Qt.DecorationRole),
                                 int(Qt.ForegroundRole), int(Qt.TextAlignmentRole)))

    _R_FG, _R_ALIGN, _R_DECO = int(Qt.ForegroundRole), int(Qt.TextAlignmentRole), int(Qt.DecorationRole)
    _ALIGN_RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)
    _dim = None

    def data(self, index, role=Qt.DisplayRole):
        """Return item data, served from the cache for file-only roles."""
        r = int(role)
        if r not in self._PROVIDED_ROLES:
            return None
        col = index.column()
        # constant answers, no need to compute or cache them
        if r == self._R_FG:
            if col == 0:
                return None
            if self._dim is None:
                self._dim = QColor(T["dim"])
            return self._dim
        if r == self._R_ALIGN:
            return self._ALIGN_RIGHT if col in (1, 5, 6) else None
        if r == self._R_DECO and col != 0:
            return None
        if r in self._CACHED_ROLES:
            key = (index.row(), index.column(), r, index.internalId())
            v = self._cache.get(key, self._MISS)
            if v is self._MISS:
                v = self._data(index, role)
                if len(self._cache) > 60000:
                    self._cache.clear()
                self._cache[key] = v
            return v
        return self._data(index, role)

    def dir_size_text(self, path: str, short=False) -> str:
        """Format a folder's size (or item count if short) from the stats service."""
        st = services()["stats"].get(path)
        if st is None:
            return "…"
        dirs, files, size, partial, ok = st
        if not ok:
            return "—"
        if short:
            n = dirs + files
            return tr_n(n, "{n} élément", "{n} éléments")
        return human_size(size) + ("+" if partial else "")

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        """Return the column titles and right-align numeric columns."""
        if orientation == Qt.Horizontal and section < 7:
            if role == Qt.DisplayRole:
                if section in self.TRASH_HEADERS and getattr(self.sourceModel(), "trash_view", False):
                    return self.TRASH_HEADERS[section]
                return self.HEADERS[section]
            if role == Qt.TextAlignmentRole and section in (1, 5, 6):
                return int(Qt.AlignRight | Qt.AlignVCenter)
        return super().headerData(section, orientation, role)

    def _data(self, index, role=Qt.DisplayRole):
        """Compute uncached data: icons, sizes, type, dates and folder/file counts."""
        col = index.column()
        if role == Qt.DecorationRole and col == 0:
            src = self.sourceModel()
            info = src.fileInfo(self.mapToSource(index))
            path = info.absoluteFilePath()
            if src.trash_view and not info.isDir():   # "photo.jpg.2" in the trash: a photo's icon
                from . import trash
                path = trash.display_name(path)
            return icon_for(path, info.isDir(), info.isSymLink())
        if role == Qt.DisplayRole and col > 0:
            src = self.sourceModel()
            si = self.mapToSource(index).siblingAtColumn(0)
            if col == 1:
                if src.isDir(si):
                    return self.dir_size_text(src.filePath(si))
                return human_size(src.size(si))
            if col == 2:
                if src.trash_view or not src.isDir(si):
                    return super().data(index, role)
                return tr("Dossier")
            if col == 3:
                dt = src.lastModified(si)
                return dt.toString(date_format()) if dt.isValid() else ""
            if col == 4 and src.trash_view:
                from . import trash
                when = trash.deletion_time(src.filePath(si))
                return when.strftime(date_strftime()) if when else "--"
            if col == 4:
                bt = src.fileInfo(si).birthTime()
                return bt.toString(date_format()) if bt.isValid() else "--"
            if col in (5, 6):
                if not src.isDir(si):
                    return "--"
                st = services()["stats"].get(src.filePath(si))
                if st is None:
                    return "…"
                n = st[0] if col == 5 else st[1]
                return str(n) if n else "--"
        if role == Qt.ForegroundRole and col > 0:
            return QColor(T["dim"])
        if role == Qt.TextAlignmentRole and col in (1, 5, 6):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if col >= 4:
            return None
        return super().data(index, role)

    def flags(self, index):
        """Without a filter the proxy rows are the model rows (it never sorts): answer from the
        model directly. A view lays out every row through flags() (twice per row), and going
        through mapToSource cost two more Python calls each: ~0.3 s at 60,000 rows."""
        f = self._flags_at
        if f is not None:
            return f(index.row(), index.column()) if index.isValid() else super().flags(index)
        return super().flags(index)

    _flags_at = None   # the model's flags_at while nothing is filtered (DirModel rows are flat)

    def _update_identity(self):
        src = self.sourceModel()
        self._flags_at = (getattr(src, "flags_at", None)
                          if not self.pattern and not self.hide_dirs else None)

    def filterAcceptsRow(self, row, parent):
        """Accept rows of the root folder matching the pattern (and folder visibility)."""
        if self.file_filter is not None:   # the file chooser's type filter: files only, at every level
            src = self.sourceModel()
            idx = src.index(row, 0, parent)
            if not src.isDir(idx) and not self.file_filter(src.fileName(idx)):
                return False
        if not self.pattern and not self.hide_dirs:  # nothing to filter: the common case
            return True
        src = self.sourceModel()
        if src.filePath(parent) != self.root_path:
            return True
        idx = src.index(row, 0, parent)
        if self.hide_dirs and src.isDir(idx):
            return False
        if not self.pattern:
            return True
        name = src.data(idx) if src.trash_view else src.fileName(idx)   # the original name in the trash
        return fuzzy_score(self.pattern, name) >= 0

