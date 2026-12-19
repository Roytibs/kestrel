"""Kestrel — one folder tab: the filter proxy, the fast tree view, recursive search results,
the view level popup and FolderView itself."""
from __future__ import annotations

import datetime as _dt
import os
import threading
import time

from PySide6.QtCore import (QDir, QEvent, QItemSelectionModel, QModelIndex, QObject, QPoint,
                            QSettings, QSize, QSortFilterProxyModel, Qt, QTimer, Signal, Slot)
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QCursor, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QStyleOptionViewItem, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListView, QMenu,
                               QMessageBox, QSizePolicy, QSlider, QStackedWidget, QStyle,
                               QStyledItemDelegate, QToolButton, QTreeView, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .core import APP_NAME, HOME, content_search, fuzzy_score, human_size, natural_key, pretty_path
from .dirmodel import DirModel
from .properties import open_files
from .look import (T, GridDelegate, ListDelegate, NameDelegate, draw_name, icon_for, services,
                   smooth, ui_icon)
from .pathbar import PathBar
from .transition import ViewTransition
from .widgets import FillColumn, SepHeader, _system_open, tool_button, vsep


# --------------------------------------------------------------------------
# Modèle filtré / trié (dossiers d'abord, tri naturel) + icônes et tailles
# --------------------------------------------------------------------------
class FolderProxy(QSortFilterProxyModel):
    """Sort/filter proxy for a folder view: folders first (optional), natural sort,
    fuzzy name filter, folder sizes/counts from the stats service, and a per-role data cache."""
    HEADERS = ("Nom", "Taille", "Type", "Modifié le", "Créé le", "Dossiers", "Fichiers")

    def __init__(self, parent=None):
        """Set up the filter state and clear the data cache on any model change."""
        super().__init__(parent)
        self.root_path = ""
        self.pattern = ""
        self.hide_dirs = False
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
            return f"{n} élément{'s' if n > 1 else ''}"
        return human_size(size) + ("+" if partial else "")

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        """Return French column titles and right-align numeric columns."""
        if orientation == Qt.Horizontal and section < 7:
            if role == Qt.DisplayRole:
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
            return icon_for(info.absoluteFilePath(), info.isDir(), info.isSymLink())
        if role == Qt.DisplayRole and col > 0:
            src = self.sourceModel()
            si = self.mapToSource(index).siblingAtColumn(0)
            if col == 1:
                if src.isDir(si):
                    return self.dir_size_text(src.filePath(si))
                return human_size(src.size(si))
            if col == 2:
                if src.isDir(si):
                    return "Dossier"
                return super().data(index, role)
            if col == 3:
                dt = src.lastModified(si)
                return dt.toString("dd/MM/yyyy HH:mm") if dt.isValid() else ""
            if col == 4:
                bt = src.fileInfo(si).birthTime()
                return bt.toString("dd/MM/yyyy HH:mm") if bt.isValid() else "--"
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
        return fuzzy_score(self.pattern, src.fileName(idx)) >= 0



class FastTree(QTreeView):
    """Details view with a row cache for fractional scaling (125 %, 133 %, 150 %…).

    At these scales Qt cannot shift the image when scrolling and repaints the whole view on every
    frame. Each row is therefore rendered once into an image at the screen's resolution, then simply
    pasted again; it is only re-rendered when its content or state changes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from collections import OrderedDict
        self._rows = OrderedDict()
        self._sig = None
        self._hover = -1
        self._cur = -1
        self._focus = False
        self._drop_row = None   # (row, internal id) of the folder a drag hovers, highlighted

    def clear_row_cache(self, *args):
        """Drop all cached row images."""
        self._rows.clear()

    def invalidate_row(self, row: int, iid: int):
        """Drop cached images for one row."""
        for k in [k for k in self._rows if k[0] == row and k[1] == iid]:
            del self._rows[k]

    def _fractional(self) -> bool:
        """Tell whether the device pixel ratio is fractional."""
        dpr = self.viewport().devicePixelRatioF()
        return abs(dpr - round(dpr)) > 0.01

    def paintEvent(self, ev):
        """Capture the header/hover/focus state used as cache key, trim the cache, then paint."""
        if self._fractional():
            hdr = self.header()
            self._sig = (tuple((hdr.sectionViewportPosition(c), hdr.sectionSize(c), hdr.isSectionHidden(c))
                               for c in range(hdr.count())), self.viewport().devicePixelRatioF())
            pos = self.viewport().mapFromGlobal(QCursor.pos())
            hi = self.indexAt(pos) if self.viewport().rect().contains(pos) else QModelIndex()
            self._hover = hi.row() if hi.isValid() else -1
            ci = self.currentIndex()
            self._cur = ci.row() if ci.isValid() else -1
            self._focus = self.hasFocus()
            limit = self.viewport().height() // max(1, self.sizeHintForRow(0) if self.model() and self.model().rowCount(self.rootIndex()) else 30) + 30
            while len(self._rows) > limit:
                self._rows.popitem(last=False)
        super().paintEvent(ev)

    # ----- drop target: the whole row of the folder under a drag, in the accent colour
    def _set_drop_row(self, idx):
        """Highlight the folder row at idx (or nothing for an invalid index / a file)."""
        key = None
        if idx.isValid():
            idx = idx.siblingAtColumn(0)
            if self.model().flags(idx) & Qt.ItemIsDropEnabled:
                key = (idx.row(), idx.internalId())
        if key != self._drop_row:
            self._drop_row = key
            self.viewport().update()

    def dragMoveEvent(self, ev):
        """Track the folder under the drag."""
        super().dragMoveEvent(ev)
        self._set_drop_row(self.indexAt(ev.position().toPoint()) if ev.isAccepted() else QModelIndex())

    def dragLeaveEvent(self, ev):
        """Drop the highlight."""
        super().dragLeaveEvent(ev)
        self._set_drop_row(QModelIndex())

    def dropEvent(self, ev):
        """Drop the highlight."""
        super().dropEvent(ev)
        self._set_drop_row(QModelIndex())

    def drawRow(self, painter, option, index):
        """Draw a row (from its cached pixmap at fractional scales), then the drop highlight."""
        self._draw_row(painter, option, index)
        if self._drop_row is not None and self._drop_row == (index.row(), index.internalId()):
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            c = QColor(T["acc"])
            r = QRectF(option.rect).adjusted(2.5, 1.5, -2.5, -1.5)
            painter.setPen(QPen(c, 1.5))
            c.setAlpha(45)
            painter.setBrush(c)
            painter.drawRoundedRect(r, 5, 5)
            painter.restore()

    def _draw_row(self, painter, option, index):
        """Draw a row from its cached pixmap, rendering it first if needed."""
        if self._sig is None or not self._fractional():
            return super().drawRow(painter, option, index)
        r = option.rect
        row = index.row()
        sel = self.selectionModel().isRowSelected(row, index.parent()) if self.selectionModel() else False
        key = (row, index.internalId(), r.width(), r.height(), sel, row == self._hover,
               row == self._cur and self._focus, self._sig)
        pm = self._rows.get(key)
        if pm is None:
            dpr = self._sig[1]
            from math import ceil
            pm = QPixmap(ceil(r.width() * dpr), ceil(r.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(self.viewport().palette().color(QPalette.Base))
            p2 = QPainter(pm)
            p2.setFont(painter.font())
            opt = QStyleOptionViewItem(option)
            opt.rect = QRect(0, 0, r.width(), r.height())
            p2.translate(-r.x(), 0)
            opt.rect = QRect(r.x(), 0, r.width(), r.height())
            super().drawRow(p2, opt, index)
            p2.end()
            self._rows[key] = pm
        else:
            self._rows.move_to_end(key)
        painter.drawPixmap(r.topLeft(), pm)



class ResultNameDelegate(QStyledItemDelegate):
    """Name column of the recursive search results: the usual item, with the letters that
    match the search in the accent colour."""

    def __init__(self, view, query):
        super().__init__(view)
        self.query = query

    def paint(self, p, option, index):
        """Paint the row without its text, then the name with the matches highlighted."""
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        name = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, p, opt.widget)
        tr = style.subElementRect(QStyle.SE_ItemViewItemText, opt, opt.widget)
        selected = bool(opt.state & QStyle.State_Selected)
        p.save()
        draw_name(p, tr.adjusted(2, 0, -2, 0), name, opt.fontMetrics, Qt.AlignLeft,
                  QColor(T["seltext"] if selected else T["text"]), self.query(), selected)
        p.restore()



class ResultItem(QTreeWidgetItem):
    """Result row with natural sort and numeric sort of sizes and dates."""

    def __lt__(self, other):
        """Compare by the current sort column, then by natural name order."""
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        def key(it):
            name = natural_key(it.text(0))
            if col == 1:
                return (natural_key(it.text(1)), name)
            if col == 2:
                return (it.data(2, Qt.UserRole) or 0, name)
            if col == 3:
                return (it.data(3, Qt.UserRole) or 0, name)
            return (name,)
        return key(self) < key(other)



class _SearchBridge(QObject):
    """Signal carrier delivering recursive-search results from the worker thread to the UI."""
    found = Signal(int, list, bool, int)



class ViewLevelPopup(QFrame):
    """View selector: mode buttons + slider (like File Pilot's % pill)."""
    LEVELS = (("Icônes XL", "grid", 100, 83, 101), ("Grandes icônes", "grid", 65, 48, 83),
              ("Icônes moyennes", "grid", 30, 30, 48), ("Liste", "list", 20, 20, 30),
              ("Arbre", "subfolders", 10, 10, 20), ("Détails", "columns", 0, 0, 10))

    def __init__(self, view: "FolderView"):
        """Build one button per view level and the vertical zoom slider."""
        super().__init__(view, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("popup")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.view = view
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.buttons = []
        for label, icon, lvl, _lo, _hi in self.LEVELS:
            b = QToolButton()
            b.setObjectName("levelBtn")
            b.setText(label)
            b.setIcon(ui_icon(icon))
            b.setIconSize(QSize(16, 16))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, l=lvl: self._set(l))
            col.addWidget(b)
            self.buttons.append((b, lvl))
        col.addStretch(1)
        self.slider = QSlider(Qt.Vertical)
        self.slider.setRange(0, 100)
        self.slider.setValue(view.level)
        self.slider.valueChanged.connect(self._set)
        lay.addLayout(col, 1)
        lay.addWidget(self.slider)
        self._sync(view.level)
        self.setFixedSize(230, 232)

    def _set(self, lvl):
        """Apply a view level and sync the slider and buttons."""
        self.view.set_level(lvl)
        self.slider.blockSignals(True)
        self.slider.setValue(lvl)
        self.slider.blockSignals(False)
        self._sync(lvl)

    def _sync(self, lvl):
        """Check the button whose level range contains the current level."""
        for (b, _l), (_lab, _ic, _v, lo, hi) in zip(self.buttons, self.LEVELS):
            b.setChecked(lo <= lvl < hi)



class FolderView(QWidget):
    """Contents of one tab: toolbar with history and breadcrumbs, a stack of views
    (details, list, thumbnails, recursive search results) sharing one selection model, and a bottom bar
    with the filter field, counters and the view-level pill."""
    pathChanged = Signal(str)
    focused = Signal()
    selectionChanged = Signal()
    openRequested = Signal(str)        # nouvel onglet en arrière-plan
    openFocusedRequested = Signal(str)  # nouvel onglet au premier plan (onglet verrouillé)
    menuRequested = Signal(object)
    bookmarkRequested = Signal(str)
    lockChanged = Signal(bool)
    contextRequested = Signal(object, object)
    dropRequested = Signal(str, list, str)  # op ("copy"/"move"), paths, destination folder

    COL_ORDER = (0, 2, 4, 3, 5, 6, 1)        # Nom, Type, Créé, Modifié, Dossiers, Fichiers, Taille
    COL_WIDTH = {1: 90, 2: 140, 3: 128, 4: 128, 5: 70, 6: 70}
    AUTO_HIDE = (4, 3, 5, 6, 2)               # ordre de masquage quand la place manque

    # view levels, as in File Pilot: Détails 0, Arbre 10, Liste 20, icônes 30 (M) … 65 (L) … 100 (XL)
    MODE_WIDGET = (0, 0, 1, 2)   # mode -> page of the stack: details and tree share the tree view

    @staticmethod
    def mode_of(level: int) -> int:
        """Map a view level (0-100) to a mode: 0 details, 1 tree, 2 list, 3 icons."""
        return 0 if level < 10 else 1 if level < 20 else 2 if level < 30 else 3

    @staticmethod
    def thumb_of(level: int) -> int:
        """Icon size for an icons level: 64 px at 30 %, 160 px at 65 %, 256 px at 100 %."""
        return int(64 + (max(30, level) - 30) * 192 / 70)

    def __init__(self, path: str, settings: QSettings, parent=None):
        """Build the toolbar, the three folder views, the results list and the bottom bar, then open path."""
        super().__init__(parent)
        self.settings = settings
        self.history: list[str] = []
        self.hpos = -1
        self._expanded_memory: dict[str, list[str]] = {}   # folder -> unfolded subfolders (tree mode)
        self.current = ""
        self.locked = False
        self._pending_select = None
        self._totals = (0, 0)
        self._search_token = 0
        self._results_on = False
        self.level = settings.value("viewLevel", 50 if settings.value("viewMode", 0, int) else 0, int)
        self.user_hidden = {int(c) for c in (settings.value("hiddenCols", [], list) or [])}

        self.model = DirModel(self)
        self.model.stats_get = lambda p: services()["stats"].cache.get(p)
        self.model.drop_handler = lambda op, paths, dst: self.dropRequested.emit(op, paths, dst)
        self.model.renameFailed.connect(lambda msg: self.toast(msg, 5000))
        self.apply_hidden(settings.value("showHidden", False, bool))
        self.proxy = FolderProxy(self)
        self.proxy.setSourceModel(self.model)
        self.proxy._update_identity()
        self.model.keeps_rows = lambda: any(vw.selectionModel() is not None and vw.selectionModel().hasSelection()
                                            for vw in self.folder_views)
        self.proxy.mixed = settings.value("mixedSort", False, bool)

        # --- barre d'outils
        tb = QWidget()
        tb.setObjectName("toolBar")
        tb.setFixedHeight(40)
        tl = QHBoxLayout(tb)
        tl.setContentsMargins(8, 0, 6, 0)
        tl.setSpacing(2)
        self.b_back = tool_button("back", "Précédent", self.back, action="back")
        self.b_fwd = tool_button("forward", "Suivant", self.forward, action="forward")
        self.b_up = tool_button("up", "Dossier parent (Retour arrière)", self.up)
        self.b_hist = tool_button("chev-down", "Historique", size=16)
        self.b_hist.setPopupMode(QToolButton.InstantPopup)
        hm = QMenu(self.b_hist)
        hm.aboutToShow.connect(lambda: self._fill_history(hm))
        self.b_hist.setMenu(hm)
        self.b_lock = tool_button("lock-open", "Verrouiller l'onglet", lambda: self.set_locked(not self.locked))
        self.b_book = tool_button("bookmark", "Ajouter aux favoris",
                                  lambda: self.bookmarkRequested.emit(self.current))
        self.pathbar = PathBar()
        self.pathbar.navigateRequested.connect(self._path_requested)
        self.b_more = tool_button("more", "Menu")
        self.b_more.clicked.connect(lambda: self.menuRequested.emit(self.b_more))
        for w in (self.b_back, self.b_fwd, self.b_up, self.b_hist):
            tl.addWidget(w)
        tl.addSpacing(6)
        tl.addWidget(vsep())
        tl.addSpacing(6)
        tl.addWidget(self.b_lock)
        tl.addWidget(self.b_book)
        tl.addSpacing(6)
        tl.addWidget(vsep())
        tl.addSpacing(4)
        tl.addWidget(self.pathbar, 1)
        tl.addWidget(self.b_more)

        # --- vue détails
        self.tree = FastTree(self)
        self.tree.setHeader(SepHeader(self.tree))
        self.tree.setModel(self.proxy)
        for sig in (self.proxy.layoutChanged, self.proxy.modelReset, self.proxy.rowsInserted, self.proxy.rowsRemoved,
                    self.proxy.dataChanged):
            sig.connect(self.tree.clear_row_cache)
        self.tree.setRootIsDecorated(False)
        self.tree.setItemsExpandable(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.AscendingOrder)
        self.tree.setMouseTracking(True)
        self.tree.setIndentation(0)
        self.name_delegate = NameDelegate(self.tree, self.proxy.path_of,
                                          lambda i: self.model.entry(self.proxy.mapToSource(i)))
        self.tree.setItemDelegateForColumn(0, self.name_delegate)
        self.name_delegate.query = lambda: self.proxy.pattern
        hdr = self.tree.header()
        hdr.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hdr.setHighlightSections(False)
        hdr.setSectionsMovable(True)
        for vis, logical in enumerate(self.COL_ORDER):
            hdr.moveSection(hdr.visualIndex(logical), vis)
        for c, w in self.COL_WIDTH.items():
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
            hdr.resizeSection(c, w)
        self._fill = FillColumn(self.tree, 0, 240)
        hdr.setContextMenuPolicy(Qt.CustomContextMenu)
        hdr.customContextMenuRequested.connect(self._header_menu)

        # --- vue liste
        self.listv = QListView(self)
        self.listv.setObjectName("listv")
        self.listv.setModel(self.proxy)
        self.listv.setViewMode(QListView.ListMode)
        self.listv.setFlow(QListView.TopToBottom)
        self.listv.setWrapping(True)
        self.listv.setResizeMode(QListView.Adjust)
        self.listv.setUniformItemSizes(True)
        self.listv.setIconSize(QSize(18, 18))
        self.listv.setGridSize(QSize(260, 30))
        self.listv.setMouseTracking(True)
        self.listv.setTextElideMode(Qt.ElideMiddle)
        self.listv.setItemDelegate(ListDelegate(self.listv, self.proxy.path_of))
        self.listv.itemDelegate().query = lambda: self.proxy.pattern

        # --- vue vignettes
        self.grid = QListView(self)
        self.grid.setModel(self.proxy)
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setMouseTracking(True)
        self.grid.setSpacing(4)
        self.grid_delegate = GridDelegate(self.grid, self.proxy.path_of, self._grid_size_text)
        self.grid_delegate.query = lambda: self.proxy.pattern
        self.grid.setItemDelegate(self.grid_delegate)
        self.listv.setSelectionModel(self.tree.selectionModel())
        self.grid.setSelectionModel(self.tree.selectionModel())
        self.folder_views = (self.tree, self.listv, self.grid)
        for v in self.folder_views:
            smooth(v)
            v.setSelectionMode(QAbstractItemView.ExtendedSelection)
            v.setEditTriggers(QAbstractItemView.EditKeyPressed)
            v.setDragEnabled(True)
            v.setAcceptDrops(True)
            v.setDropIndicatorShown(v is not self.tree)   # the tree highlights the whole folder row
            v.setDragDropMode(QAbstractItemView.DragDrop)
            v.setDefaultDropAction(Qt.MoveAction)
            v.activated.connect(self._activated)
            v.installEventFilter(self)
            v.viewport().installEventFilter(self)
            v.setContextMenuPolicy(Qt.CustomContextMenu)
            v.customContextMenuRequested.connect(
                lambda pos, v=v: self.contextRequested.emit(v, v.viewport().mapToGlobal(pos)))

        # --- résultats du filtre récursif
        self.results = QTreeWidget(self)
        self.results.setHeader(SepHeader(self.results))
        self.results.setObjectName("results")
        self.results.setHeaderLabels(["Nom", "Dossier", "Taille", "Modifié le", "Ligne trouvée"])
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.results.setSortingEnabled(True)
        self.results.sortByColumn(1, Qt.AscendingOrder)
        self.results.setIconSize(QSize(18, 18))
        self.results.setMouseTracking(True)
        self.results.setItemDelegateForColumn(0, ResultNameDelegate(
            self.results, lambda: "" if self.b_content.isChecked() else self.filter.text().strip()))
        smooth(self.results)
        rh = self.results.header()
        rh.setSectionResizeMode(0, QHeaderView.Interactive)
        rh.resizeSection(0, 300)
        rh.resizeSection(2, 90)
        rh.resizeSection(3, 130)
        rh.resizeSection(4, 360)
        self.results.setColumnHidden(4, True)   # shown for a search in file contents
        self._fill_results = FillColumn(self.results, 1, 160)
        self.results.itemActivated.connect(lambda it, _c: self._open_path(it.data(0, Qt.UserRole)))
        self.results.itemSelectionChanged.connect(self._sel_changed)
        self.results.currentItemChanged.connect(lambda *_: self.selectionChanged.emit())
        self.results.installEventFilter(self)
        self.results.setContextMenuPolicy(Qt.CustomContextMenu)
        self.results.customContextMenuRequested.connect(
            lambda pos: self.contextRequested.emit(self.results, self.results.viewport().mapToGlobal(pos)))
        self._bridge = _SearchBridge(self)
        self._bridge.found.connect(self._search_found)

        self.stack = QStackedWidget(self)
        for w in (self.tree, self.listv, self.grid, self.results):
            self.stack.addWidget(w)
        self._transition = ViewTransition(self)
        sm = self.tree.selectionModel()
        sm.selectionChanged.connect(lambda *_: self._sel_changed())
        sm.currentChanged.connect(lambda *_: self.selectionChanged.emit())
        self.model.directoryLoaded.connect(self._dir_loaded)
        # counters follow rows appearing or vanishing (unfolding, live changes), coalesced
        self._counts_timer = QTimer(self)
        self._counts_timer.setSingleShot(True)
        self._counts_timer.setInterval(30)
        self._counts_timer.timeout.connect(self._update_counts)
        for sig in (self.model.rowsInserted, self.model.rowsRemoved):
            sig.connect(lambda *_: self._counts_timer.start())
        self._ready_paths: set[str] = set()
        self._repaint = QTimer(self)
        self._repaint.setSingleShot(True)
        self._repaint.setInterval(50)
        self._repaint.timeout.connect(self._flush_ready)
        services()["thumbs"].ready.connect(self._service_ready)
        services()["stats"].ready.connect(self._service_ready)

        # --- barre du bas
        bb = QWidget()
        bb.setObjectName("bottomBar")
        bb.setFixedHeight(36)
        bl = QHBoxLayout(bb)
        bl.setContentsMargins(6, 0, 8, 0)
        bl.setSpacing(4)
        self.filter = QLineEdit()
        self.filter.setObjectName("bottomFilter")
        self.filter.setPlaceholderText("Filtrer…")
        self.filter.setClearButtonEnabled(True)
        self.filter.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.filter.setMaximumWidth(320)
        self.filter.setMinimumWidth(120)
        self.filter.textChanged.connect(self._filter_changed)
        self.filter.installEventFilter(self)
        self.b_rec = tool_button("subfolders", "Filtrer aussi dans les sous-dossiers", size=16)
        self.b_rec.setCheckable(True)
        self.b_rec.setObjectName("barToggle")
        self.b_rec.toggled.connect(self._rec_toggled)
        self.b_content = tool_button("text-search", "Chercher dans le contenu des fichiers", size=16)
        self.b_content.setCheckable(True)
        self.b_content.setObjectName("barToggle")
        self.b_content.toggled.connect(self._content_toggled)
        self.toast_lbl = QLabel()
        self.toast_lbl.setObjectName("toast")
        self.toast_lbl.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self.toast_lbl.hide)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self._start_search)

        def toggle(icon, tip):
            b = QToolButton()
            b.setObjectName("barToggle")
            b.setIcon(ui_icon(icon, T["dim"]))
            b.setIconSize(QSize(15, 15))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setToolTip(tip)
            return b
        self.b_dirs = toggle("folder", "Dossiers visibles — cliquer pour les masquer")
        self.b_dirs.clicked.connect(self._toggle_dirs)
        self.b_files = toggle("file", "Fichiers")
        self.b_files.clicked.connect(lambda: self.view().selectAll())
        self.b_mixed = toggle("list", "")
        self.b_mixed.clicked.connect(self._toggle_mixed)
        self.b_level = QToolButton()
        self.b_level.setObjectName("pill")
        self.b_level.setToolTip("Affichage : Détails, Liste, Petites icônes, Vignettes")
        self.b_level.clicked.connect(self._level_popup)
        bl.addWidget(self.filter, 1)
        bl.addWidget(self.b_rec)
        bl.addWidget(self.b_content)
        bl.addWidget(self.toast_lbl)
        bl.addStretch(1)
        for w in (self.b_dirs, self.b_files, self.b_mixed):
            bl.addWidget(w)
        bl.addSpacing(4)
        bl.addWidget(self.b_level)
        self._sync_mixed_button()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(tb)
        lay.addWidget(self.stack, 1)
        lay.addWidget(bb)
        self.set_level(self.level, save=False)
        self.navigate(path, force=True)

    # ----- affichage
    def resizeEvent(self, ev):
        """Re-apply automatic column hiding on resize."""
        super().resizeEvent(ev)
        self._apply_columns()

    def _apply_columns(self):
        """Hide optional columns (user choice, then by priority) when space runs out."""
        hdr = self.tree.header()
        avail = self.tree.viewport().width() or self.width()
        hidden = set(self.user_hidden)
        width = lambda c: hdr.sectionSize(c) or self.COL_WIDTH[c]
        need = 240 + sum(width(c) for c in self.COL_WIDTH if c not in hidden)
        for c in self.AUTO_HIDE:
            if need <= avail:
                break
            if c not in hidden:
                hidden.add(c)
                need -= width(c)
        for c in range(1, 7):
            self.tree.setColumnHidden(c, c in hidden)
        if getattr(self, "_fill", None) is not None:
            QTimer.singleShot(0, self._fill.fit)

    def _header_menu(self, pos):
        """Show the column visibility menu for the details header."""
        m = QMenu(self)
        for c in (2, 4, 3, 5, 6, 1):
            a = m.addAction(FolderProxy.HEADERS[c])
            a.setCheckable(True)
            a.setChecked(c not in self.user_hidden)
            a.toggled.connect(lambda on, c=c: self._set_col(c, on))
        m.exec(self.tree.header().mapToGlobal(pos))

    def _set_col(self, c, on):
        """Show or hide a column and persist the choice."""
        if on:
            self.user_hidden.discard(c)
        else:
            self.user_hidden.add(c)
        self.settings.setValue("hiddenCols", sorted(self.user_hidden))
        self._apply_columns()

    def view(self) -> QAbstractItemView:
        """View of the current folder (details, list or thumbnails)."""
        return self.folder_views[self.MODE_WIDGET[self.mode_of(self.level)]]

    def active_widget(self):
        """Return the results list when a recursive search is shown, else the folder view."""
        return self.results if self._results_on else self.view()

    def _layout_key(self, level: int):
        """What the views look like at level: (mode, icon size in icons mode)."""
        mode = self.mode_of(level)
        return mode, (self.thumb_of(level) if mode == 3 else None)

    def set_level(self, level: int, save: bool = True):
        """Set the view level (0-100): details, tree, list, or icons of a given size.

        Any visible change (mode, icon size) is animated by ViewTransition."""
        level = max(0, min(100, int(level)))
        old_key = self._layout_key(self.level) if hasattr(self, "grid_delegate") else None
        self.level = level
        mode, thumb = self._layout_key(level)
        animate = (old_key is not None and old_key != (mode, thumb) and not self._results_on
                   and self.stack.isVisible() and self.stack.width() > 0)
        before = None
        if animate:
            # a transition already running: start from what is on screen, not from the real view
            before = (self._transition.current_capture()
                      or ViewTransition.capture(self.stack, self.stack.currentWidget(), self.proxy.path_of))
        if mode == 3:
            self.grid_delegate.thumb = thumb
            self.grid.setGridSize(self.grid_delegate.cell())
        tree = mode == 1
        if self.name_delegate.tree != tree:
            if not tree:
                self._remember_expanded()
                self.model.collapse_all()
            self.name_delegate.tree = tree
            if tree:
                self._restore_expanded()
            # the "Nom" title follows the names, shifted right by the tree's arrow column
            hdr = self.tree.header()
            hdr.setProperty("tree", tree)
            hdr.style().unpolish(hdr)
            hdr.style().polish(hdr)
            hdr.viewport().update()
            self.tree.clear_row_cache()
            self.tree.viewport().update()
        if not self._results_on:
            had_focus = self.stack.currentWidget().hasFocus()
            self.stack.setCurrentIndex(self.MODE_WIDGET[mode])
            root = self.tree.rootIndex()
            self.view().setRootIndex(root)
            if before is not None:
                self.view().doItemsLayout()   # list views lay out lazily: place the items now
                self._transition.start(before, ViewTransition.capture(self.stack, self.view(), self.proxy.path_of),
                                       QColor(T["base"]))
            if had_focus:
                self.view().setFocus()
        icon = ("columns", "subfolders", "list", "grid")[mode]
        self.b_level.setIcon(ui_icon(icon))
        self.b_level.setIconSize(QSize(14, 14))
        self.b_level.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.b_level.setText(f"{self.level} %")
        if save:
            self.settings.setValue("viewLevel", self.level)

    def step_level(self, direction: int):
        """One zoom step (Ctrl+wheel, Ctrl+= / Ctrl+-): 10 % stops from Détails to the first
        icons level (0, 10, 20, 30), then 5 % steps through the icon sizes (30-100)."""
        lvl = self.level
        if direction > 0:
            new = (lvl // 10 + 1) * 10 if lvl < 30 else lvl + 5
        else:
            new = (lvl - 1) // 10 * 10 if lvl <= 30 else max(30, lvl - 5)
        self.set_level(max(0, min(100, new)))

    EXPANDED_MAX = 50   # folders whose unfolded subfolders are remembered (per tab)

    def _remember_expanded(self):
        """Tree mode: remember which subfolders of the current folder are unfolded."""
        if not self.current or not self.name_delegate.tree:
            return
        paths = self.model.expanded_paths()
        self._expanded_memory.pop(self.current, None)
        if paths:
            self._expanded_memory[self.current] = paths
            while len(self._expanded_memory) > self.EXPANDED_MAX:
                self._expanded_memory.pop(next(iter(self._expanded_memory)))

    def _restore_expanded(self):
        """Tree mode: unfold again the subfolders that were unfolded in this folder."""
        if not self.name_delegate.tree:
            return
        for p in self._expanded_memory.get(self.current, []):
            if os.path.isdir(p):
                self.model.expand_path(p)

    def toggle_expand(self, index):
        """Tree mode: unfold or fold the folder at a proxy index."""
        src = self.proxy.mapToSource(index.siblingAtColumn(0))
        if self.model.is_expanded(src):
            self.model.collapse(src)
        elif not self.model.expand(src):
            e = self.model.entry(src)
            if e is not None and e.is_dir:
                self.toast("Impossible d'ouvrir ce dossier")

    MODE_LEVEL = (0, 10, 20, 65)   # default level of each mode, numbered as mode_of() does

    def set_mode(self, mode: int):
        """Switch to a mode (0 details, 1 tree, 2 list, 3 icons, as mode_of) at its default level."""
        self.set_level(self.MODE_LEVEL[mode] if 0 <= mode < len(self.MODE_LEVEL) else 0)

    def set_thumb_size(self, s: int):
        """Set the level matching an icon size in pixels."""
        self.set_level(int(round(30 + (max(64, min(256, s)) - 64) * 70 / 192)))

    def _level_popup(self):
        """Open the view-level popup above the pill button."""
        pop = ViewLevelPopup(self)
        g = self.b_level.mapToGlobal(QPoint(self.b_level.width() - pop.width(), -pop.height() - 6))
        pop.move(g)
        pop.show()

    def _toggle_dirs(self):
        """Show or hide folders in the listing."""
        self.proxy.hide_dirs = not self.proxy.hide_dirs
        self.proxy._update_identity()
        self.proxy.invalidateFilter()
        self.b_dirs.setToolTip("Dossiers masqués — cliquer pour les afficher" if self.proxy.hide_dirs
                               else "Dossiers visibles — cliquer pour les masquer")
        self.toast("Dossiers masqués" if self.proxy.hide_dirs else "Dossiers visibles")
        self._update_counts()

    def _toggle_mixed(self):
        """Toggle between folders first and mixed folder/file sorting."""
        self.proxy.mixed = not self.proxy.mixed
        self.settings.setValue("mixedSort", self.proxy.mixed)
        self.proxy.invalidate()
        self.proxy.sort(self.tree.header().sortIndicatorSection(), self.tree.header().sortIndicatorOrder())
        self._sync_mixed_button()
        self.toast("Fichiers et dossiers mélangés" if self.proxy.mixed else "Dossiers d'abord, puis fichiers")

    def _sync_mixed_button(self):
        """Update the mixed-sort button's icon and tooltip."""
        self.b_mixed.setIcon(ui_icon("file" if self.proxy.mixed else "places", T["dim"]))
        self.b_mixed.setToolTip("Fichiers et dossiers mélangés — cliquer pour les dossiers d'abord" if self.proxy.mixed
                                else "Dossiers d'abord — cliquer pour mélanger")

    def apply_hidden(self, show: bool):
        """Show or hide hidden files in the model."""
        f = QDir.AllEntries | QDir.NoDotAndDotDot | QDir.AllDirs | QDir.System
        if show:
            f |= QDir.Hidden
        self.model.setFilter(f)

    def title(self) -> str:
        """Return the tab title for the current folder."""
        if self.current == HOME:
            return os.path.basename(HOME) or "Dossier personnel"
        return os.path.basename(self.current.rstrip("/")) or "Ordinateur"

    def set_bookmarked(self, on: bool):
        """Update the bookmark button for the current folder's state."""
        self.b_book.setIcon(ui_icon("bookmark-on" if on else "bookmark", T["acc"] if on else None))
        self.b_book.setToolTip("Retirer des favoris" if on else "Ajouter aux favoris")

    def set_locked(self, on: bool):
        """Lock or unlock the tab (a locked tab opens folders in new tabs)."""
        self.locked = on
        self.b_lock.setIcon(ui_icon("lock" if on else "lock-open", T["acc"] if on else None))
        self.b_lock.setToolTip("Onglet verrouillé : les dossiers s'ouvrent dans un nouvel onglet — cliquer pour "
                               "déverrouiller" if on else "Verrouiller l'onglet")
        self.lockChanged.emit(on)

    def toast(self, msg: str, ms: int = 3000, search: bool = False):
        """Show a transient message in the bottom bar (search: it is about the recursive search,
        and goes away with its results)."""
        self._search_toast = search
        self.toast_lbl.setText(msg)
        self.toast_lbl.show()
        self._toast_timer.start(ms)

    def _service_ready(self, path):
        """Queue a repaint for a path whose size or thumbnail just arrived."""
        if os.path.dirname(path) != self.current:
            return
        self._ready_paths.add(path)
        if not self._repaint.isActive():
            self._repaint.start()

    def _flush_ready(self):
        """Update only the rows whose size or thumbnail just arrived."""
        paths, self._ready_paths = self._ready_paths, set()
        if not paths or not self.isVisible():
            return
        view = self.stack.currentWidget()
        if view is self.results:
            return
        cache = self.proxy._cache
        for path in paths:
            src = self.model.index(path)
            if not src.isValid():
                continue
            pidx = self.proxy.mapFromSource(src)
            if not pidx.isValid():
                continue
            row, iid = pidx.row(), pidx.internalId()
            for k in [k for k in cache if k[0] == row and k[-1] == iid]:
                del cache[k]
            self.tree.invalidate_row(row, iid)
            r = view.visualRect(pidx)
            if r.isValid() and r.intersects(view.viewport().rect()):
                if view is self.tree:
                    r.setLeft(0)
                    r.setRight(view.viewport().width())
                view.viewport().update(r)

    def _prefetch_stats(self):
        """Compute subfolder sizes in advance, even before they are visible."""
        root = self.tree.rootIndex()
        stats = services()["stats"]
        for r in range(min(self.proxy.rowCount(root), 3000)):
            si = self.proxy.mapToSource(self.proxy.index(r, 0, root))
            if self.model.isDir(si):
                stats.get(self.model.filePath(si))

    def _grid_size_text(self, index):
        """Return the size caption shown under a thumbnail."""
        si = self.proxy.mapToSource(index)
        if self.model.isDir(si):
            return self.proxy.dir_size_text(self.model.filePath(si), short=True)
        return human_size(self.model.size(si))

    # ----- navigation
    def _path_requested(self, path):
        """Navigate from the breadcrumbs and focus the view."""
        self.navigate(path)
        self.view().setFocus()

    def navigate(self, path: str, record: bool = True, force: bool = False):
        """Open a folder (or a file's folder, selecting the file), recording history.
        A locked tab opens a new tab instead, unless force is set."""
        path = os.path.abspath(os.path.expanduser(path))
        if os.path.isfile(path):
            self.navigate(os.path.dirname(path), record, force)
            self.select_names([os.path.basename(path)])
            return
        if self.locked and not force and self.current and path != self.current:
            self.openFocusedRequested.emit(path)
            return
        if not os.path.isdir(path):
            QMessageBox.warning(self, APP_NAME, f"Dossier introuvable :\n{path}")
            return
        if not os.access(path, os.R_OK | os.X_OK):
            QMessageBox.warning(self, APP_NAME, f"Accès refusé :\n{path}")
            return
        prev = self.current
        self._remember_expanded()
        self.current = path
        self._search_token += 1
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.blockSignals(False)
        self._show_results(False)
        self.proxy.set_pattern("")
        self.proxy.set_root(path)
        self.tree.clear_row_cache()
        root = self.proxy.mapFromSource(self.model.setRootPath(path))
        for v in self.folder_views:
            v.setRootIndex(root)
        self.pathbar.set_path(path)
        if record:
            del self.history[self.hpos + 1:]
            self.history.append(path)
            self.hpos = len(self.history) - 1
        self._update_buttons()
        if prev and os.path.dirname(prev.rstrip("/")) == path:
            self._pending_select = [os.path.basename(prev.rstrip("/"))]
        else:
            self._pending_select = None
        QTimer.singleShot(0, self._ensure_current)
        QTimer.singleShot(0, self._update_counts)
        self.pathChanged.emit(path)

    def _fill_history(self, menu):
        """Fill the history menu, most recent first."""
        menu.clear()
        for i in range(len(self.history) - 1, -1, -1):
            p = self.history[i]
            a = menu.addAction(icon_for(p, True), pretty_path(p))
            a.setCheckable(True)
            a.setChecked(i == self.hpos)
            a.triggered.connect(lambda _=False, i=i: self._jump(i))

    def _jump(self, i):
        """Go to a history entry (in a new tab if locked)."""
        if self.locked:
            self.openFocusedRequested.emit(self.history[i])
            return
        self.hpos = i
        self.navigate(self.history[i], record=False)

    def _dir_loaded(self, path):
        """Finish setup once the model has loaded the current folder."""
        if path == self.current:
            self._restore_expanded()
            self._ensure_current()
            self._update_counts()
            self.selectionChanged.emit()
            QTimer.singleShot(200, self._prefetch_stats)

    def _ensure_current(self):
        """Select the pending names or make the first row current."""
        if self._pending_select and self.select_names(self._pending_select):
            self._pending_select = None
            return
        v = self.view()
        if not v.currentIndex().isValid() or v.currentIndex().parent() != v.rootIndex():
            first = self.proxy.index(0, 0, v.rootIndex())
            if first.isValid():
                v.selectionModel().setCurrentIndex(first, QItemSelectionModel.NoUpdate)

    def select_names(self, names: list[str]) -> bool:
        """Select the given names in the current folder; return True if any was found."""
        sm = self.tree.selectionModel()
        found = False
        for n in names:
            src = self.model.index(os.path.join(self.current, n))
            if not src.isValid():
                continue
            idx = self.proxy.mapFromSource(src)
            if not idx.isValid():
                continue
            if not found:
                sm.clearSelection()
                self.view().setCurrentIndex(idx)
                self.view().scrollTo(idx)
            sm.select(idx, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
            found = True
        return found

    def back(self):
        """Go back in history."""
        if self.hpos > 0:
            self._jump(self.hpos - 1)

    def forward(self):
        """Go forward in history."""
        if self.hpos < len(self.history) - 1:
            self._jump(self.hpos + 1)

    def up(self):
        """Go to the parent folder."""
        parent = os.path.dirname(self.current.rstrip("/")) or "/"
        if parent != self.current:
            self.navigate(parent)

    def refresh(self):
        """Reload the folder, forgetting cached sizes and thumbnails."""
        services()["stats"].forget_under(self.current)
        services()["thumbs"].forget_under(self.current)
        p = self.current
        self.model.setRootPath("")
        self.navigate(p, record=False, force=True)

    def _update_buttons(self):
        """Enable or disable the back/forward/up buttons."""
        self.b_back.setEnabled(self.hpos > 0)
        self.b_fwd.setEnabled(self.hpos < len(self.history) - 1)
        self.b_up.setEnabled(self.current != "/")

    def _open_path(self, path):
        """Open a folder (new tab with Ctrl) or a file with its application."""
        if not path:
            return
        if os.path.isdir(path):
            if QApplication.keyboardModifiers() & Qt.ControlModifier:
                self.openRequested.emit(path)
            else:
                self.navigate(path)
                self.view().setFocus()
        else:
            open_files([path], _system_open)

    def _activated(self, idx: QModelIndex):
        """Open the activated item."""
        self._open_path(self.model.filePath(self.proxy.mapToSource(idx)))

    def open_selected(self):
        """Open the selection: all files at once, or the current item."""
        sel = self.selected_paths()
        files = [p for p in sel if not os.path.isdir(p)]
        if len(sel) > 1 and files and len(files) == len(sel):
            open_files(files, _system_open)
            return
        self._open_path(self.current_path())

    # ----- compteurs
    def _update_counts(self):
        """Recount folders and files and update the filter placeholder."""
        root = self.view().rootIndex()
        n = self.proxy.rowCount(root)
        if n == self.model.rowCount():  # nothing filtered out: count from the model directly
            dirs = self.model.dir_count()
        else:
            dirs = 0
            for r in range(n):
                if self.model.isDir(self.proxy.mapToSource(self.proxy.index(r, 0, root))):
                    dirs += 1
        self._totals = (dirs, n - dirs)
        if not self.filter.text() and not self.b_content.isChecked():
            self.filter.setPlaceholderText(f"Filtrer {n} élément{'s' if n > 1 else ''}…")
        self._sel_changed()

    def _sel_changed(self):
        """Update the selected/total folder and file counters."""
        if self._results_on:
            paths = self.selected_paths()
            sd = sum(1 for p in paths if os.path.isdir(p))
            sf = len(paths) - sd
            td = sum(1 for i in range(self.results.topLevelItemCount())
                     if self.results.topLevelItem(i).data(1, Qt.UserRole))
            tf = self.results.topLevelItemCount() - td
        else:
            rows = self.tree.selectionModel().selectedRows(0)
            sd = sum(1 for i in rows if self.model.isDir(self.proxy.mapToSource(i)))
            sf = len(rows) - sd
            td, tf = self._totals
        self.b_dirs.setText(f"{sd}/{td}" if sd else str(td))
        self.b_files.setText(f"{sf}/{tf}" if sf else str(tf))
        self.selectionChanged.emit()

    # ----- filtre (simple et récursif)
    def _rec_toggled(self, on):
        """Recursive filter on/off (off also ends a search in contents)."""
        if not on and self.b_content.isChecked():
            self.b_content.blockSignals(True)
            self.b_content.setChecked(False)
            self.b_content.blockSignals(False)
            self._content_mode_changed()
        self._filter_changed(self.filter.text())

    def _content_toggled(self, on):
        """Search in file contents on/off; it searches the subfolders too."""
        self._content_mode_changed()
        if on and not self.b_rec.isChecked():
            self.b_rec.setChecked(True)   # starts the search through _rec_toggled
            return
        self._filter_changed(self.filter.text())

    def _content_mode_changed(self):
        on = self.b_content.isChecked()
        self.results.setColumnHidden(4, not on)
        self.filter.setPlaceholderText("Texte à chercher dans les fichiers…" if on else "")
        if not on:
            self._update_counts()

    def _filter_changed(self, text):
        """Apply the filter: fuzzy in-folder filter, or a delayed recursive search."""
        if self.b_rec.isChecked() and text.strip():
            self.proxy.set_pattern("")
            self._search_timer.setInterval(450 if self.b_content.isChecked() else 220)
            self._search_timer.start()
            self.results.viewport().update()   # results shown meanwhile: re-highlight the letters
            return
        self._search_token += 1
        self._show_results(False)
        self.proxy.set_pattern(text)
        # The letters in blue depend on the text: repaint even when the same rows stay shown
        # (typing "f" then "fa" keeps the same files, and nothing else would repaint them).
        self.tree.clear_row_cache()
        for view in self.folder_views:
            view.viewport().update()
        self.proxy.sort(self.tree.header().sortIndicatorSection(), self.tree.header().sortIndicatorOrder())
        first = self.proxy.index(0, 0, self.view().rootIndex())
        if first.isValid():
            self.view().selectionModel().setCurrentIndex(first, QItemSelectionModel.NoUpdate)
        self._update_counts()

    def _show_results(self, on: bool):
        """Switch between the recursive results list and the folder view."""
        self._results_on = on
        if on:
            self.stack.setCurrentWidget(self.results)
        else:
            if self.results.topLevelItemCount() or getattr(self, "_search_toast", False):
                self.toast_lbl.hide()
            self.results.clear()
            self.stack.setCurrentIndex(self.MODE_WIDGET[self.mode_of(self.level)])

    def _start_search(self):
        """Start a recursive name (or contents) search in a background thread."""
        if self.b_content.isChecked():
            query = self.filter.text().strip()
            if len(query) < 2:
                return
        else:
            query = self.filter.text().strip().lower()
            if not query:
                return
        self._search_token += 1
        token = self._search_token
        self.results.clear()
        self._show_results(True)
        show_hidden = self.settings.value("showHidden", False, bool)
        if self.b_content.isChecked():
            self.toast("Recherche dans le contenu des fichiers…", 60000, search=True)
            target, args = content_search, (token, self.current, query, show_hidden,
                                            lambda: token != self._search_token, self._bridge.found.emit)
        else:
            self.toast("Recherche dans les sous-dossiers…", 60000, search=True)
            target, args = self._search_worker, (token, self.current, query.split(), show_hidden)
        threading.Thread(target=target, args=args, daemon=True).start()

    def _search_worker(self, token, root, tokens, show_hidden):
        """Walk the tree matching name tokens and emit results in batches (thread)."""
        batch, total, scanned = [], 0, 0
        deadline = time.monotonic() + 10
        last = time.monotonic()
        for d, dirs, files in os.walk(root):
            if token != self._search_token:
                return
            time.sleep(0)
            if not show_hidden:
                dirs[:] = [x for x in dirs if not x.startswith(".")]
            for name, is_dir in [(x, True) for x in dirs] + [(x, False) for x in files]:
                scanned += 1
                if not show_hidden and name.startswith("."):
                    continue
                ln = name.lower()
                if all(t in ln for t in tokens):
                    p = os.path.join(d, name)
                    try:
                        st = os.lstat(p)
                        size, mtime = st.st_size, st.st_mtime
                    except OSError:
                        size, mtime = 0, 0
                    batch.append((p, is_dir, size, mtime))
                    total += 1
            now = time.monotonic()
            if batch and now - last > 0.25:
                self._bridge.found.emit(token, batch, False, scanned)
                batch, last = [], now
            if total >= 5000 or scanned > 400_000 or now > deadline:
                break
        self._bridge.found.emit(token, batch, True, scanned)

    @Slot(int, list, bool, int)
    def _search_found(self, token, batch, done, scanned):
        """Add a batch of search results, ignoring stale searches."""
        if token != self._search_token:
            return
        self.results.setSortingEnabled(False)
        for p, is_dir, size, mtime, *hit in batch:
            rel = os.path.relpath(os.path.dirname(p), self.current)
            it = ResultItem([os.path.basename(p), "" if rel == "." else rel,
                                  "" if is_dir else human_size(size),
                                  _dt.datetime.fromtimestamp(mtime).strftime("%d/%m/%Y %H:%M") if mtime else "",
                                  f"{hit[0]} : {hit[1]}" if hit else ""])
            if hit:
                it.setToolTip(4, f"Ligne {hit[0]} : {hit[1]}")
                it.setForeground(4, QColor(T["dim"]))
            it.setIcon(0, icon_for(p, is_dir))
            it.setData(0, Qt.UserRole, p)
            it.setData(1, Qt.UserRole, is_dir)
            it.setData(2, Qt.UserRole, -1 if is_dir else size)
            it.setData(3, Qt.UserRole, mtime)
            it.setForeground(1, QColor(T["dim"]))
            it.setForeground(2, QColor(T["dim"]))
            it.setForeground(3, QColor(T["dim"]))
            it.setTextAlignment(2, int(Qt.AlignRight | Qt.AlignVCenter))
            self.results.addTopLevelItem(it)
        self.results.setSortingEnabled(True)
        n = self.results.topLevelItemCount()
        if self.results.currentItem() is None and n:
            self.results.setCurrentItem(self.results.topLevelItem(0), 0, QItemSelectionModel.NoUpdate)
        if done and self.b_content.isChecked():
            self.toast(f"{n} fichier{'s' if n > 1 else ''} contien{'nent' if n > 1 else 't'} ce texte", 6000, search=True)
        elif done:
            self.toast(f"{n} résultat{'s' if n > 1 else ''} dans les sous-dossiers ({scanned:,} éléments parcourus)"
                       .replace(",", " "), 6000, search=True)
        self._sel_changed()

    def eventFilter(self, obj, ev):
        """Handle view input: focus tracking, checkbox clicks, middle-click to open
        in a new tab, mouse back/forward, Ctrl+wheel zoom, type-to-filter and Enter to open."""
        t = ev.type()
        views = self.folder_views
        viewports = tuple(v.viewport() for v in views)
        if t == QEvent.FocusIn and (obj in views or obj is self.filter or obj is self.results):
            self.focused.emit()
        if t == QEvent.MouseMove and obj in viewports:
            held = ev.buttons()
            if held != Qt.NoButton and not held & Qt.LeftButton:
                # Qt's item views start a drag of the last clicked item when the mouse moves with
                # *any* button held. Only the left button may select or drag: ignore moves while
                # only back/forward/middle/right are held (e.g. holding the back side button when
                # there is no previous folder used to drag the folder clicked just before).
                return True
        if t == QEvent.MouseButtonPress and obj in viewports:
            self.focused.emit()
            b = ev.button()
            if b == Qt.LeftButton and obj is self.tree.viewport():
                pos = ev.position().toPoint()
                idx = self.tree.indexAt(pos)
                if idx.isValid():
                    r = self.tree.visualRect(idx.siblingAtColumn(0))
                    ar = self.name_delegate.arrow_rect(idx.siblingAtColumn(0), r)
                    if ar is not None and ar.contains(pos):
                        self.toggle_expand(idx)
                        return True
                    cbx = r.x() + self.name_delegate.indent(idx.siblingAtColumn(0)) + NameDelegate.CB
                    if cbx - 5 <= pos.x() <= cbx + 20 and r.contains(pos):
                        sm = self.tree.selectionModel()
                        sm.select(idx, QItemSelectionModel.SelectionFlag.Toggle | QItemSelectionModel.SelectionFlag.Rows)
                        sm.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
                        return True
            if b == Qt.MiddleButton:
                view = views[viewports.index(obj)]
                idx = view.indexAt(ev.position().toPoint())
                if idx.isValid():
                    path = self.model.filePath(self.proxy.mapToSource(idx))
                    if os.path.isdir(path):
                        self.openRequested.emit(path)
                    else:
                        open_files([path], _system_open)
                else:
                    self.openRequested.emit(self.current)
                return True
            if b == Qt.BackButton:
                self.back()
                return True
            if b == Qt.ForwardButton:
                self.forward()
                return True
        if t == QEvent.Wheel and obj in viewports and ev.modifiers() & Qt.ControlModifier:
            self.step_level(1 if ev.angleDelta().y() > 0 else -1)
            return True
        if t == QEvent.MouseButtonDblClick and obj is self.tree.viewport() and self.name_delegate.tree:
            pos = ev.position().toPoint()
            idx = self.tree.indexAt(pos)
            if idx.isValid():
                ar = self.name_delegate.arrow_rect(idx.siblingAtColumn(0), self.tree.visualRect(idx.siblingAtColumn(0)))
                if ar is not None and ar.contains(pos):
                    self.toggle_expand(idx)   # a quick second click on the arrow: fold again
                    return True
        if (t == QEvent.KeyPress and obj is self.tree and self.name_delegate.tree
                and ev.key() in (Qt.Key_Right, Qt.Key_Left) and obj.state() != QAbstractItemView.EditingState
                and not ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            idx = self.tree.currentIndex()
            if idx.isValid():
                src = self.proxy.mapToSource(idx)
                e = self.model.entry(src)
                if ev.key() == Qt.Key_Right and e is not None and e.is_dir and not e.expanded:
                    self.toggle_expand(idx)
                elif ev.key() == Qt.Key_Left and e is not None and e.expanded:
                    self.toggle_expand(idx)
                elif ev.key() == Qt.Key_Left and e is not None and e.parent is not None:
                    up = self.proxy.mapFromSource(self.model.index(e.parent.path))
                    if up.isValid():
                        self.tree.setCurrentIndex(up)
                return True
        if t == QEvent.KeyPress:
            if obj in views or obj is self.results:
                editing = obj is not self.results and obj.state() == QAbstractItemView.EditingState
                txt = ev.text()
                if (txt and txt.isprintable() and not txt.isspace() and not editing
                        and not (ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))):
                    self.filter.setFocus()
                    self.filter.setText(self.filter.text() + txt)
                    return True
                if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and not editing:
                    self.open_selected()
                    return True
            elif obj is self.filter:
                if ev.key() == Qt.Key_Escape:
                    self.filter.clear()
                    self.active_widget().setFocus()
                    return True
                if ev.key() in (Qt.Key_Down, Qt.Key_Up, Qt.Key_PageDown):
                    w = self.active_widget()
                    w.setFocus()
                    QApplication.sendEvent(w, ev)
                    return True
                if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
                    self.active_widget().setFocus()
                    self.open_selected()
                    return True
        return super().eventFilter(obj, ev)

    # ----- sélection
    def selected_paths(self) -> list[str]:
        """Return the selected paths."""
        if self._results_on:
            return [it.data(0, Qt.UserRole) for it in self.results.selectedItems()]
        rows = self.tree.selectionModel().selectedRows(0)
        return [self.model.filePath(self.proxy.mapToSource(i)) for i in rows]

    def current_path(self) -> str | None:
        """Return the path of the current item, or None."""
        if self._results_on:
            it = self.results.currentItem()
            return it.data(0, Qt.UserRole) if it else None
        idx = self.view().currentIndex()
        if idx.isValid():
            return self.model.filePath(self.proxy.mapToSource(idx))
        return None

    def prepare_context(self, widget, gpos) -> bool:
        """Select the item under the cursor before showing the menu. Return True if there is one."""
        if widget is self.results:
            it = self.results.itemAt(self.results.viewport().mapFromGlobal(gpos))
            if it and not it.isSelected():
                self.results.setCurrentItem(it)
            return it is not None
        idx = widget.indexAt(widget.viewport().mapFromGlobal(gpos))
        if idx.isValid() and not self.tree.selectionModel().isSelected(idx):
            widget.setCurrentIndex(idx)
        return idx.isValid()

    def visible_count(self) -> int:
        """Return the number of visible items."""
        return self.proxy.rowCount(self.view().rootIndex())

    def rename_current(self):
        """Start inline renaming of the current item."""
        if self._results_on:
            return
        idx = self.view().currentIndex()
        if idx.isValid():
            self.view().edit(idx.siblingAtColumn(0))
