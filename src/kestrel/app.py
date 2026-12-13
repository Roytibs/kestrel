"""Kestrel — a fast file manager for Linux.

Inspired by the ergonomics of File Pilot (tabbed title bar, split view,
instant "Go to", command palette, batch rename, preview), but written
from scratch in Python + Qt."""
from __future__ import annotations

import datetime as _dt
import os
import shutil
import stat
import subprocess
import sys
import threading
import time

from PySide6.QtCore import (QDir, QEvent, QFileInfo, QFileSystemWatcher, QItemSelectionModel,
                            QLibraryInfo, QLocale, QMimeData, QMimeDatabase,
                            QModelIndex, QObject, QPoint, QSettings, QSize,
                            QSortFilterProxyModel, QStandardPaths,
                            QStorageInfo, Qt, QThread, QTimer, QTranslator,
                            QUrl, Signal, Slot)
from PySide6.QtCore import QEasingCurve, QElapsedTimer, QPointF, QRect, QRectF
from PySide6.QtGui import (QAbstractFileIconProvider, QAction, QActionGroup, QColor,
                           QCursor, QDesktopServices, QDrag, QFont, QIcon,
                           QImageReader, QKeySequence, QMouseEvent, QPainter,
                           QPainterPath, QPalette, QPen, QPixmap, QRegion, QBitmap)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCompleter, QStyleOptionViewItem,
                               QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFileSystemModel, QFormLayout,
                               QPushButton, QFrame, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit,
                               QListView, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                               QProgressDialog, QScrollBar, QSizePolicy, QSlider, QSplitter,
                               QStackedWidget, QStyle, QStyledItemDelegate, QTabBar, QToolButton,
                               QTreeView, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .core import (APP_NAME, APP_VERSION, HOME, BatchRenameDialog, FileIndex,
                   FileOpWorker, InstallDialog, OpBridge, fuzzy_score,
                   human_size, install, is_installed, natural_key,
                   open_terminal, pretty_path, uninstall, unique_dest)
from . import look
from .dirmodel import DirModel
from .inspector import Inspector
from .properties import AppChooser, PropertiesDialog, open_files, set_default_app
from . import archive, devices, tags
from .look import (T, ActionDelegate, GridDelegate, ListDelegate, NameDelegate, draw_name,
                   SidebarDelegate, color_icon, icon_for, services, smooth,
                   special_name, ui_icon)

_EMPTY_ICONS = None  # fournisseur d'icônes vide : on dessine nos propres icônes


def empty_icons():
    """Return the shared empty icon provider (Kestrel draws its own icons)."""
    global _EMPTY_ICONS
    if _EMPTY_ICONS is None:
        _EMPTY_ICONS = QAbstractFileIconProvider()
    return _EMPTY_ICONS


def _system_open(path: str):
    """Last resort: let the desktop choose (xdg-open), with a clean environment."""
    from .properties import clean_env
    if shutil.which("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", path], env=clean_env(), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def tool_button(icon_name: str, tip: str, slot=None, size: int = 18) -> QToolButton:
    """Build a flat toolbar button with an icon, tooltip and optional click slot."""
    b = QToolButton()
    b.setIcon(ui_icon(icon_name))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setCursor(Qt.ArrowCursor)
    if slot:
        b.clicked.connect(slot)
    return b


def vsep() -> QFrame:
    """Build a thin vertical separator for toolbars."""
    f = QFrame()
    f.setObjectName("vsep")
    f.setFixedSize(1, 18)
    return f


class SepHeader(QHeaderView):
    """Column header with a short vertical bar between sections (as in File Pilot)."""

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        # what QTreeView sets on the header it creates itself
        self.setStretchLastSection(True)
        self.setSectionsMovable(True)
        self.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)

    def paintSection(self, painter, rect, logical):
        """Paint the section as usual, then its separator on the right (not after the last)."""
        super().paintSection(painter, rect, logical)
        if self.visualIndex(logical) >= self.count() - 1 - self.hiddenSectionCount() \
                or rect.width() < 2:
            return
        painter.save()
        painter.setPen(QPen(QColor(T["border"]), 1))
        h = rect.height()
        x = rect.right()
        painter.drawLine(x, rect.top() + h // 4, x, rect.bottom() - h // 4)
        painter.restore()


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

    def data(self, index, role=Qt.DisplayRole):
        """Return item data, served from the cache for file-only roles."""
        r = int(role)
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


# --------------------------------------------------------------------------
# Fil d'Ariane
# --------------------------------------------------------------------------
class PathBar(QStackedWidget):
    """Breadcrumb address bar: clickable path segments with subfolder drop-down menus,
    collapsing into an overflow menu; switches to an editable line edit on click."""
    navigateRequested = Signal(str)

    def __init__(self):
        """Build the breadcrumb widget and the path line edit with directory completion."""
        super().__init__()
        self.path = ""
        self.crumbs = QWidget()
        self.crumbs.setCursor(Qt.IBeamCursor)
        self.lay = QHBoxLayout(self.crumbs)
        self.lay.setContentsMargins(2, 0, 2, 0)
        self.lay.setSpacing(0)
        self.edit = QLineEdit()
        self.edit.setObjectName("pathEdit")
        comp_model = QFileSystemModel(self)
        comp_model.setFilter(QDir.AllDirs | QDir.NoDotAndDotDot)
        comp_model.setRootPath("/")
        comp = QCompleter(comp_model, self)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        self.edit.setCompleter(comp)
        self.edit.returnPressed.connect(self._entered)
        self.edit.installEventFilter(self)
        self.crumbs.installEventFilter(self)
        self.addWidget(self.crumbs)
        self.addWidget(self.edit)
        self.setFixedHeight(30)
        self._buttons: list[QWidget] = []
        self._overflow = None

    def segments(self, path: str):
        """Split a path into (label, path) crumbs, rooted at home or at the computer root."""
        if path == HOME or path.startswith(HOME + "/"):
            segs = [(os.path.basename(HOME) or "Dossier personnel", HOME)]
            rest = path[len(HOME):].strip("/")
            base = HOME
        else:
            segs = [("Ordinateur", "/")]
            rest = path.strip("/")
            base = ""
        for part in [p for p in rest.split("/") if p]:
            base = base + "/" + part
            segs.append((part, base))
        return segs

    def set_path(self, path: str):
        """Rebuild the breadcrumb buttons and separators for a new path."""
        self.path = path
        while self.lay.count():
            it = self.lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._buttons = []
        segs = self.segments(path)
        self._overflow = QToolButton()
        self._overflow.setObjectName("crumb")
        self._overflow.setText("…")
        self._overflow.setPopupMode(QToolButton.InstantPopup)
        self._overflow.setCursor(Qt.ArrowCursor)
        self._overflow.setMenu(QMenu(self._overflow))
        self.lay.addWidget(self._overflow)
        for i, (label, p) in enumerate(segs):
            b = QToolButton()
            b.setObjectName("crumbLast" if i == len(segs) - 1 else "crumb")
            b.setText(label)
            b.setCursor(Qt.ArrowCursor)
            b.setToolTip(p)
            b.clicked.connect(lambda _=False, p=p: self.navigateRequested.emit(p))
            group = [b]
            self.lay.addWidget(b)
            if i < len(segs) - 1 or self._has_subdirs(p):
                s = QToolButton()
                s.setObjectName("crumbSep")
                s.setIcon(ui_icon("chev-right", T["dim"]))
                s.setIconSize(QSize(14, 14))
                s.setCursor(Qt.ArrowCursor)
                s.setPopupMode(QToolButton.InstantPopup)
                m = QMenu(s)
                m.aboutToShow.connect(lambda m=m, p=p: self._fill_subdirs(m, p))
                s.setMenu(m)
                self.lay.addWidget(s)
                group.append(s)
            self._buttons.append((label, p, group))
        self.lay.addStretch(1)
        self.setCurrentIndex(0)
        QTimer.singleShot(0, self._fit)

    @staticmethod
    def _has_subdirs(p):
        """Tell whether a folder has at least one visible subfolder."""
        try:
            with os.scandir(p) as it:
                return any(e.is_dir() and not e.name.startswith(".") for e in it)
        except OSError:
            return False

    def _fill_subdirs(self, menu: QMenu, path: str):
        """Fill a separator's menu with the subfolders of a path."""
        menu.clear()
        try:
            dirs = sorted((e for e in os.scandir(path) if e.is_dir() and not e.name.startswith(".")),
                          key=lambda e: natural_key(e.name))
        except OSError:
            dirs = []
        for e in dirs[:400]:
            a = menu.addAction(icon_for(e.path, True), e.name)
            a.triggered.connect(lambda _=False, p=e.path: self.navigateRequested.emit(p))
        if not dirs:
            menu.addAction("(aucun sous-dossier)").setEnabled(False)

    def resizeEvent(self, ev):
        """Refit the crumbs to the new width."""
        super().resizeEvent(ev)
        self._fit()

    def _fit(self):
        """Hide leading crumbs that don't fit and list them in the overflow menu."""
        if not self._buttons or self._overflow is None:
            return
        avail = self.width() - 30
        for _, _, g in self._buttons:
            for w in g:
                w.show()
        widths = [sum(w.sizeHint().width() for w in g) for _, _, g in self._buttons]
        hidden = []
        total = sum(widths)
        i = 0
        while total > avail and i < len(self._buttons) - 1:
            for w in self._buttons[i][2]:
                w.hide()
            total -= widths[i]
            hidden.append(self._buttons[i])
            i += 1
        self._overflow.setVisible(bool(hidden))
        m = self._overflow.menu()
        m.clear()
        for label, p, _ in hidden:
            a = m.addAction(icon_for(p, True), label)
            a.triggered.connect(lambda _=False, p=p: self.navigateRequested.emit(p))

    def start_edit(self):
        """Switch to the editable text field, with the current path selected."""
        self.edit.setText(self.path)
        self.setCurrentIndex(1)
        self.edit.setFocus()
        self.edit.selectAll()

    def _entered(self):
        """Navigate to the typed path and return to breadcrumb mode."""
        self.navigateRequested.emit(os.path.expanduser(self.edit.text().strip()))
        self.setCurrentIndex(0)

    def eventFilter(self, obj, ev):
        """Enter edit mode on click; leave it on Escape or focus loss."""
        if obj is self.crumbs and ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self.start_edit()
            return True
        if obj is self.edit:
            if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
                self.setCurrentIndex(0)
                return True
            if ev.type() == QEvent.FocusOut and not (self.edit.completer() and self.edit.completer().popup().isVisible()):
                QTimer.singleShot(0, lambda: self.setCurrentIndex(0))
        return super().eventFilter(obj, ev)


# --------------------------------------------------------------------------
# Vue d'un dossier (un onglet)
# --------------------------------------------------------------------------
class FillColumn(QObject):
    """A column (Name) takes the remaining space, without Qt's "stretch" mode.
    With stretching, enlarging another column shrinks Name by as much: the grabbed edge stays
    still and the column grows leftwards, opposite to the mouse. Here, while dragging, the edge
    follows the mouse; Name re-fits on release and when the view is resized."""

    def __init__(self, view, col: int, minw: int = 180):
        """Attach to a view's header and viewport to manage the fill column."""
        super().__init__(view)
        self.view, self.col, self.minw = view, col, minw
        self._busy = False
        self._dragged = None
        self._pressed = False
        self._width = -1
        hdr = view.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(col, QHeaderView.Interactive)
        hdr.sectionResized.connect(self._resized)
        view.viewport().installEventFilter(self)
        hdr.viewport().installEventFilter(self)

    def _resized(self, logical, old, new):
        """Remember which section the user is resizing."""
        if not self._busy and self._pressed:
            self._dragged = logical

    def eventFilter(self, obj, ev):
        """Forward events to _filter, ignoring views being destroyed."""
        try:
            self._filter(obj, ev.type())
        except RuntimeError:          # vue en cours de destruction
            pass
        return False

    def _filter(self, obj, t):
        """Schedule a refit on viewport resize or at the end of a header drag."""
        if t == QEvent.Resize and obj is self.view.viewport():
            if self.view.viewport().width() != self._width:   # pas pour la barre horizontale
                QTimer.singleShot(0, self.fit)
        elif obj is self.view.header().viewport():
            if t == QEvent.MouseButtonPress:
                self._pressed = True
            elif t == QEvent.MouseButtonRelease:
                self._pressed = False
                dragged, self._dragged = self._dragged, None
                if dragged is not None and dragged != self.col:
                    QTimer.singleShot(0, self.fit)

    def fit(self):
        """Refit the fill column, ignoring views being destroyed."""
        try:
            self._fit()
        except RuntimeError:
            pass

    def _fit(self):
        """Resize the fill column to the space left by the other visible columns."""
        hdr = self.view.header()
        avail = self.view.viewport().width()
        if avail <= 0 or self._pressed or hdr.isSectionHidden(self.col):
            return
        self._width = avail
        others = sum(hdr.sectionSize(i) for i in range(hdr.count())
                     if i != self.col and not hdr.isSectionHidden(i))
        w = max(self.minw, avail - others)
        if w != hdr.sectionSize(self.col):
            self._busy = True
            try:
                hdr.resizeSection(self.col, w)
            finally:
                self._busy = False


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

    def drawRow(self, painter, option, index):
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
        self.proxy.mixed = settings.value("mixedSort", False, bool)

        # --- barre d'outils
        tb = QWidget()
        tb.setObjectName("toolBar")
        tb.setFixedHeight(40)
        tl = QHBoxLayout(tb)
        tl.setContentsMargins(8, 0, 6, 0)
        tl.setSpacing(2)
        self.b_back = tool_button("back", "Précédent (Alt+←)", self.back)
        self.b_fwd = tool_button("forward", "Suivant (Alt+→)", self.forward)
        self.b_up = tool_button("up", "Dossier parent (Retour arrière)", self.up)
        self.b_hist = tool_button("chev-down", "Historique", size=16)
        self.b_hist.setPopupMode(QToolButton.InstantPopup)
        hm = QMenu(self.b_hist)
        hm.aboutToShow.connect(lambda: self._fill_history(hm))
        self.b_hist.setMenu(hm)
        self.b_lock = tool_button("lock-open", "Verrouiller l'onglet", lambda: self.set_locked(not self.locked))
        self.b_book = tool_button("bookmark", "Ajouter aux favoris (Ctrl+D)",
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
            v.setDropIndicatorShown(True)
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
        self.results.setHeaderLabels(["Nom", "Dossier", "Taille", "Modifié le"])
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.results.setSortingEnabled(True)
        self.results.sortByColumn(1, Qt.AscendingOrder)
        self.results.setIconSize(QSize(18, 18))
        self.results.setMouseTracking(True)
        self.results.setItemDelegateForColumn(0, ResultNameDelegate(self.results, lambda: self.filter.text().strip()))
        smooth(self.results)
        rh = self.results.header()
        rh.setSectionResizeMode(0, QHeaderView.Interactive)
        rh.resizeSection(0, 300)
        rh.resizeSection(2, 90)
        rh.resizeSection(3, 130)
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
        self.b_rec.toggled.connect(lambda _: self._filter_changed(self.filter.text()))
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
                self.model.collapse_all()
            self.name_delegate.tree = tree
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

    def toggle_expand(self, index):
        """Tree mode: unfold or fold the folder at a proxy index."""
        src = self.proxy.mapToSource(index.siblingAtColumn(0))
        if self.model.is_expanded(src):
            self.model.collapse(src)
        elif not self.model.expand(src):
            e = self.model.entry(src)
            if e is not None and e.is_dir:
                self.toast("Impossible d'ouvrir ce dossier")

    def set_mode(self, mode: int):
        """Switch to a mode (0 details, 1 icons, 2 list, 3 tree) at its default level."""
        self.set_level({0: 0, 1: 65, 2: 20, 3: 10}.get(mode, 0))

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
        self.b_book.setToolTip("Retirer des favoris (Ctrl+D)" if on else "Ajouter aux favoris (Ctrl+D)")

    def set_locked(self, on: bool):
        """Lock or unlock the tab (a locked tab opens folders in new tabs)."""
        self.locked = on
        self.b_lock.setIcon(ui_icon("lock" if on else "lock-open", T["acc"] if on else None))
        self.b_lock.setToolTip("Onglet verrouillé : les dossiers s'ouvrent dans un nouvel onglet — cliquer pour "
                               "déverrouiller" if on else "Verrouiller l'onglet")
        self.lockChanged.emit(on)

    def toast(self, msg: str, ms: int = 3000):
        """Show a transient message in the bottom bar."""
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
        if not self.filter.text():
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
    def _filter_changed(self, text):
        """Apply the filter: fuzzy in-folder filter, or a delayed recursive search."""
        if self.b_rec.isChecked() and text.strip():
            self.proxy.set_pattern("")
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
            if self.results.topLevelItemCount() or self.toast_lbl.text().startswith(("Recherche", "0 ", "1")) \
                    or "sous-dossiers" in self.toast_lbl.text():
                self.toast_lbl.hide()
            self.results.clear()
            self.stack.setCurrentIndex(self.MODE_WIDGET[self.mode_of(self.level)])

    def _start_search(self):
        """Start a recursive name search in a background thread."""
        query = self.filter.text().strip().lower()
        if not query:
            return
        self._search_token += 1
        token = self._search_token
        self.results.clear()
        self._show_results(True)
        self.toast("Recherche dans les sous-dossiers…", 60000)
        show_hidden = self.settings.value("showHidden", False, bool)
        threading.Thread(target=self._search_worker, args=(token, self.current, query.split(), show_hidden),
                         daemon=True).start()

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
        for p, is_dir, size, mtime in batch:
            rel = os.path.relpath(os.path.dirname(p), self.current)
            it = ResultItem([os.path.basename(p), "" if rel == "." else rel,
                                  "" if is_dir else human_size(size),
                                  _dt.datetime.fromtimestamp(mtime).strftime("%d/%m/%Y %H:%M") if mtime else ""])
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
        if done:
            self.toast(f"{n} résultat{'s' if n > 1 else ''} dans les sous-dossiers ({scanned:,} éléments parcourus)"
                       .replace(",", " "), 6000)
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


# --------------------------------------------------------------------------
# Boutons de fenêtre (barre de titre intégrée)
# --------------------------------------------------------------------------
class ViewTransition(QWidget):
    """Animated change of view mode (details, list, thumbnails), item by item.

    Before the switch, capture() grabs the folder view and the rectangle of every visible
    item; after it, the same is done for the new view. Each item present in both is then cut
    out of the two grabs and flies from its old rectangle to its new one, growing or shrinking
    as it goes, its old look dissolving into the new. Everything else (headers, columns, items
    that only one layout shows) cross-fades in the background. The overlay is opaque and covers
    only the view, so the real view underneath is not repainted during the animation."""
    DURATION = 300
    MAX_ITEMS = 600
    XFADE = (0.3, 0.7)   # part of the animation (eased time) where items swap old look for new

    def __init__(self, parent: QWidget):
        """Create the hidden, mouse-transparent overlay."""
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.NoFocus)
        self.hide()
        self._t = 1.0
        self._bg_old = self._bg_new = None
        self._items = []
        self._rows = []
        # Frame clock, like SmoothScroller: a precise timer at the refresh rate of the window's
        # screen, and the animation advanced by exact multiples of the refresh period (Qt's
        # animation timer runs at a coarse ~60 Hz, which judders on a 120-240 Hz screen).
        self._ease = QEasingCurve(QEasingCurve.InOutCubic)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._t0 = None
        self._period = 1e9 / 60
        self._refresh = 1e9 / 60
        self._cost = 0.0    # typical time to paint and show a frame (ns), median of _costs
        self._costs = []

    @classmethod
    def capture(cls, stack: QWidget, view: QAbstractItemView, key_of):
        """Grab stack and return (pixmap, {key_of(index): rect in stack coordinates}) for the
        visible items (key_of gives a stable key, the path, so items match across layouts)."""
        pm = stack.grab()
        vp = view.viewport()
        off = vp.mapTo(stack, QPoint(0, 0))
        area = vp.rect()
        model, root = view.model(), view.rootIndex()
        rects = {}
        seen = False
        tree = isinstance(view, QTreeView)
        name_delegate = view.itemDelegateForColumn(0) if tree else None
        indent = getattr(name_delegate, "indent", None)
        for row in range(model.rowCount(root)):
            idx = model.index(row, 0, root)
            r = view.visualRect(idx)
            if r.isValid() and r.intersects(area):
                if tree:
                    # the row's content (checkbox, icon, name), after the tree arrow and indentation:
                    # entering the tree view slides it right while the arrows fade in behind
                    if indent is not None:
                        r = r.adjusted(indent(idx), 0, 0, 0)
                    rects[key_of(idx)] = r.translated(off)
                else:
                    rects[key_of(idx)] = r.intersected(area).translated(off)
                seen = True
                if len(rects) >= cls.MAX_ITEMS:
                    break
            elif seen and isinstance(view, QTreeView):
                break   # rows are stacked: past the last visible one
        return pm, rects

    @staticmethod
    def _crop(pm: QPixmap, r: QRect) -> QPixmap:
        """Cut r (logical coordinates) out of pm, honouring its device pixel ratio."""
        d = pm.devicePixelRatio()
        sub = pm.copy(QRect(round(r.x() * d), round(r.y() * d), round(r.width() * d), round(r.height() * d)))
        sub.setDevicePixelRatio(d)
        return sub

    def start(self, old, new, base: QColor):
        """Animate from capture old to capture new (both from capture())."""
        self._timer.stop()
        (pm_old, rects_old), (pm_new, rects_new) = old, new
        common = [row for row in rects_old if row in rects_new]
        self._items = [(QRectF(rects_old[r]), QRectF(rects_new[r]),
                        self._trim(self._crop(pm_old, rects_old[r]), base),
                        self._trim(self._crop(pm_new, rects_new[r]), base)) for r in common]
        self._rows = common
        # backgrounds: the grabs with the flying items blanked out
        self._bg_old, self._bg_new = QPixmap(pm_old), QPixmap(pm_new)
        for pm, rects in ((self._bg_old, rects_old), (self._bg_new, rects_new)):
            p = QPainter(pm)
            for r in common:
                p.fillRect(rects[r], base)
            p.end()
        self._base = base
        self._t = 0.0
        stack = self.parentWidget().stack
        self.setGeometry(stack.geometry())
        self.raise_()
        self.show()
        # the real view is hidden under the overlay: freeze its painting meanwhile (a thumbnail
        # arriving would repaint it, and the overlay over it, off the frame cadence)
        stack.setUpdatesEnabled(False)
        scr = self.screen()
        hz = scr.refreshRate() if scr is not None else 60.0
        self._refresh = 1e9 / (hz if hz >= 30 else 60.0)
        self._period = self._refresh
        self._period = self._cadence(self._refresh, self._cost)
        self._t0 = None    # the clock starts at the first frame actually shown
        self._frames = []  # (time, cost) of each frame, for the diagnostic (Ctrl+Shift+F12)
        self._timer.start(0)

    def is_running(self) -> bool:
        """True while a transition is on screen."""
        return self.isVisible() and self._bg_old is not None

    def _cadence(self, refresh: float, cost: float) -> float:
        """Frame period: the screen's refresh period, or a multiple of it when a frame takes
        too long to paint (every 2nd refresh at 180 Hz = 90 steady frames per second looks
        smoother than 180 Hz with irregularly dropped frames). Hysteresis keeps it from
        flipping between two cadences."""
        n = max(1, round(self._period / refresh)) if refresh else 1
        while n < 3 and cost > 0.85 * n * refresh:
            n += 1
        while n > 1 and cost < 0.5 * (n - 1) * refresh:
            n -= 1
        return n * refresh

    def _tick(self):
        """Advance to the current frame of the refresh cadence and schedule the next one."""
        now = self._clock.nsecsElapsed()
        if self._t0 is None:
            self._t0 = now
        k = max(0, round((now - self._t0) / self._period))
        progress = min(1.0, k * self._period / (self.DURATION * 1e6))
        if progress >= 1.0:
            self._report()
            self._done()
            return
        self._t = self._ease.valueForProgress(progress)
        self.repaint()    # now, so the frame is timed (painting and flushing to the screen)
        dt = self._clock.nsecsElapsed() - now
        self._frames.append((now, dt))
        if k > 0:   # the first frame also pays for warming up: not representative
            # median of the last frames: one slow frame (another app, the compositor) must
            # not slow the whole animation down
            self._costs = (self._costs + [dt])[-7:]
            self._cost = sorted(self._costs)[len(self._costs) // 2]
        # within one animation the cadence may only slow down: switching back and forth is
        # exactly the irregular pacing this avoids
        period = max(self._period, self._cadence(self._refresh, self._cost))
        if period != self._period:   # switch cadence keeping the current time
            self._t0 = now - progress * self.DURATION * 1e6
            self._period = period
            k = int((now - self._t0) / period)
        now = self._clock.nsecsElapsed()      # after painting
        nxt = self._t0 + (int((now - self._t0) / self._period) + 1) * self._period
        if nxt - now < 1e6:    # under the timer's 1 ms resolution: take the following slot
            nxt += self._period
        self._timer.start(max(1, int(round((nxt - now) / 1e6))))

    def _report(self):
        """With the scroll diagnostic on (Ctrl+Shift+F12), show this animation's frame pacing."""
        fr = self._frames
        if not look.SCROLL_DEBUG["on"] or not look.SCROLL_DEBUG["hook"] or len(fr) < 4:
            return
        gaps = [(b[0] - a[0]) / 1e6 for a, b in zip(fr[1:], fr[2:])]
        costs = [c / 1e6 for _, c in fr[1:]]
        fps = 1000 * len(gaps) / sum(gaps) if sum(gaps) else 0
        look.SCROLL_DEBUG["hook"](
            f"Animation : {fps:.0f} i/s · cadence ÷{round(self._period / self._refresh)} · écran "
            f"{1e9 / self._refresh:.0f} Hz · intervalle {min(gaps):.1f}–{max(gaps):.1f} ms · image "
            f"{sorted(costs)[len(costs) // 2]:.1f} ms (max {max(costs):.1f}) · {len(self._items)} éléments")

    def seek(self, progress: float):
        """Show the frame at progress (0-1) and stop the clock there (tests, screenshots)."""
        self._timer.stop()
        self._t = self._ease.valueForProgress(max(0.0, min(1.0, progress)))
        self.repaint()

    def _rect_at(self, a: QRectF, b: QRectF) -> QRectF:
        """Interpolated rectangle of an item at the current time."""
        t = self._t
        return QRectF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t,
                      a.width() + (b.width() - a.width()) * t, a.height() + (b.height() - a.height()) * t)

    def current_capture(self):
        """While animating, a capture of what is on screen (to chain a new transition
        smoothly, e.g. Ctrl+wheel steps in quick succession); None otherwise."""
        if not self.is_running():
            return None
        pm = self.grab()
        rects = {row: self._rect_at(a, b).toAlignedRect() for row, (a, b, _o, _n) in zip(self._rows, self._items)}
        self._timer.stop()
        self._done()
        return pm, rects

    def _done(self):
        """Drop the pixmaps once the animation is over."""
        self._timer.stop()
        stack = self.parentWidget().stack
        if not stack.updatesEnabled():
            stack.setUpdatesEnabled(True)
        self.hide()
        self._items = []
        self._bg_old = self._bg_new = None

    @staticmethod
    def _trim(pm: QPixmap, base: QColor):
        """Cut an item image down to its content: (image, its rect inside the item, item size).

        The empty part of an item (most of an icon cell) is the plain background colour, which
        the background layer already shows; skipping it saves most of the scaled drawing."""
        d = pm.devicePixelRatio()
        w, h = pm.width() / d, pm.height() / d
        img = pm.toImage()
        mask = img.createMaskFromColor(base.rgb(), Qt.MaskOutColor)
        box = QRegion(QBitmap.fromImage(mask)).boundingRect()
        if box.isEmpty() or (box.width() >= pm.width() - 2 and box.height() >= pm.height() - 2):
            return pm, QRectF(0, 0, w, h), w, h
        box = box.adjusted(-1, -1, 1, 1).intersected(pm.rect())
        sub = pm.copy(box)
        sub.setDevicePixelRatio(d)
        return sub, QRectF(box.x() / d, box.y() / d, box.width() / d, box.height() / d), w, h

    @staticmethod
    def _draw_fit(p: QPainter, item, rect: QRectF):
        """Draw an item (from _trim) scaled uniformly to fit rect, anchored at its top-left."""
        pm, sub, w, h = item
        if w <= 0 or h <= 0 or pm.isNull():
            return
        if abs(rect.height() - h) < 0.5 and abs(rect.width() - w) < 0.25 * w:
            # same row, just shifted (details <-> tree): natural size, cut to the new width
            p.save()
            p.setClipRect(rect)
            p.drawPixmap(QPointF(rect.x() + sub.x(), rect.y() + sub.y()), pm)
            p.restore()
            return
        k = min(rect.width() / w, rect.height() / h)
        p.drawPixmap(QRectF(rect.x() + sub.x() * k, rect.y() + sub.y() * k, sub.width() * k, sub.height() * k),
                     pm, QRectF(pm.rect()))

    def paintEvent(self, ev):
        """Paint the current frame."""
        self._paint_frame()

    def _paint_frame(self):
        """Draw the background cross-fade, then every item at its interpolated place."""
        if self._bg_old is None:
            return
        t = self._t
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        # the new image is laid over the old one at rising opacity: where both look the same
        # (columns, unchanged rows) nothing flickers, unlike a fade-out + fade-in
        p.drawPixmap(0, 0, self._bg_old)
        p.setOpacity(t)
        p.drawPixmap(0, 0, self._bg_new)
        # Each item shows its old look, then its new one; both are drawn only while they
        # cross-fade, in the middle of the motion. Every item is a scaled, smoothed blit, the
        # costly part of a frame (two per item would halve the frame rate on a HiDPI screen).
        a0, a1 = self.XFADE
        x = min(1.0, max(0.0, (t - a0) / (a1 - a0)))
        if x <= 0.0:
            p.setOpacity(1.0)
            for a, b, pm_old, _pm_new in self._items:
                self._draw_fit(p, pm_old, self._rect_at(a, b))
        elif x >= 1.0:
            p.setOpacity(1.0)
            for a, b, _pm_old, pm_new in self._items:
                self._draw_fit(p, pm_new, self._rect_at(a, b))
        else:
            for a, b, pm_old, pm_new in self._items:
                r = self._rect_at(a, b)
                p.setOpacity(1.0 - x if x > 0.5 else 1.0)    # old fully under the new until halfway
                self._draw_fit(p, pm_old, r)
                p.setOpacity(min(1.0, 2.0 * x))
                self._draw_fit(p, pm_new, r)


class WindowCorners(QWidget):
    """Rounds the corners of the frameless window.

    The window is translucent and this widget sits above everything else, covering only the
    four corner squares (via a mask, so ordinary repaints elsewhere never reach it). There it
    clears the pixels outside the rounded outline, anti-aliased, and strokes the border arc.
    Children keep painting plain rectangles; when one repaints under a corner, Qt repaints this
    widget on top of it, so the corner stays round."""
    RADIUS = 10

    def __init__(self, win: QMainWindow):
        """Create the overlay over win; it ignores the mouse and never takes focus."""
        super().__init__(win)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)

    def fit(self):
        """Cover the window, mask to the corners and stay on top (call on resize and show)."""
        win = self.parentWidget()
        self.setGeometry(win.rect())
        s = self.RADIUS + 1
        w, h = self.width(), self.height()
        region = QRegion()
        for x, y in ((0, 0), (w - s, 0), (0, h - s), (w - s, h - s)):
            region += QRegion(x, y, s, s)
        self.setMask(region)
        self.raise_()

    def paintEvent(self, ev):
        """Clear outside the rounded outline and draw the border arcs."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        outline = QPainterPath()
        outline.addRoundedRect(r, self.RADIUS, self.RADIUS)
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillPath(outside.subtracted(outline), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setPen(QPen(QColor(T["border"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(outline)


class WindowControls(QWidget):
    """Minimize / maximize / close buttons for the integrated (frameless) title bar."""
    def __init__(self, win: QMainWindow):
        """Build the three window buttons."""
        super().__init__()
        self.win = win
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.b_min = tool_button("min", "Réduire", win.showMinimized, 16)
        self.b_max = tool_button("max", "Agrandir", self.toggle_max, 16)
        self.b_close = tool_button("close", "Fermer", win.close, 16)
        for b in (self.b_min, self.b_max):
            b.setObjectName("winBtn")
        self.b_close.setObjectName("winClose")
        for b in (self.b_min, self.b_max, self.b_close):
            lay.addWidget(b)

    def toggle_max(self):
        """Maximize or restore the window."""
        if self.win.isMaximized():
            self.win.showNormal()
        else:
            self.win.showMaximized()

    def sync(self):
        """Update the maximize button for the window state."""
        m = self.win.isMaximized()
        self.b_max.setIcon(ui_icon("restore" if m else "max"))
        self.b_max.setToolTip("Restaurer" if m else "Agrandir")


# --------------------------------------------------------------------------
# Panneau d'onglets (un « pane »)
# --------------------------------------------------------------------------
TAB_MIME = "application/x-kestrel-tab"


class Pane(QWidget):
    """A tab pane: a header holding the tab bar (which doubles as the title bar) and a stack
    of FolderViews. Exposes a QTabWidget-like API; two panes make the split view."""
    activated = Signal(object)

    def __init__(self, win: "MainWindow", index: int):
        """Build the header (slots, tab bar, + button) and the view stack."""
        super().__init__()
        self.win = win
        self.pane_index = index
        self.header = QWidget()
        self.header.setObjectName("paneHeader")
        self.header.setFixedHeight(38)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        self.left_slot = QHBoxLayout()
        self.left_slot.setSpacing(0)
        self.right_slot = QHBoxLayout()
        self.right_slot.setSpacing(0)
        self.bar = QTabBar()
        self.bar.setObjectName("tabs")
        self.bar.setTabsClosable(True)
        self.bar.setMovable(True)
        self.bar.setExpanding(False)
        self.bar.setDrawBase(False)
        self.bar.setDocumentMode(True)
        self.bar.setElideMode(Qt.ElideRight)
        self.bar.setUsesScrollButtons(True)
        self.bar.setIconSize(QSize(16, 16))
        # 6 px shorter than the header and aligned to its bottom: the tabs' rounded tops stand
        # free and the selected tab joins the toolbar below (the gap above drags the window)
        self.bar.setFixedHeight(32)
        self.bar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.bar.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bar.customContextMenuRequested.connect(self._tab_menu)
        self.plus = tool_button("plus", "Nouvel onglet (Ctrl+T)",
                                lambda: self.new_tab(self.current_view().current if self.current_view() else HOME), 16)
        self.plus.setFixedSize(34, 30)
        hl.addLayout(self.left_slot)
        hl.addWidget(self.bar, 0, Qt.AlignBottom)
        hl.addSpacing(4)
        hl.addWidget(self.plus)
        hl.addStretch(1)
        hl.addLayout(self.right_slot)
        self.stack = QStackedWidget()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.header)
        lay.addWidget(self.stack, 1)
        self.bar.currentChanged.connect(self._current_changed)
        self.bar.tabMoved.connect(self._tab_moved)
        self.bar.tabCloseRequested.connect(self.user_close_tab)
        for w in (self.header, self.bar):
            w.installEventFilter(self)
        self._press = None
        self._synthetic = False

    def _relayout(self):
        """Force the header layout to recompute the tab bar size."""
        self.bar.updateGeometry()
        self.header.layout().invalidate()
        self.header.layout().activate()

    def showEvent(self, ev):
        """Relayout the header once shown."""
        super().showEvent(ev)
        QTimer.singleShot(0, self._relayout)

    # API de type QTabWidget
    def count(self):
        """Return the number of tabs."""
        return self.bar.count()

    def widget(self, i) -> FolderView:
        """Return the FolderView of tab i."""
        return self.stack.widget(i)

    def current_view(self) -> FolderView | None:
        """Return the current tab's FolderView."""
        return self.stack.currentWidget()

    currentWidget = current_view

    def currentIndex(self):
        """Return the current tab index."""
        return self.bar.currentIndex()

    def setCurrentIndex(self, i):
        """Make tab i current."""
        self.bar.setCurrentIndex(i)

    def indexOf(self, w):
        """Return the tab index of a FolderView."""
        return self.stack.indexOf(w)

    def tabBar(self):
        """Return the tab bar."""
        return self.bar

    def views(self) -> list[FolderView]:
        """Return all FolderViews, in tab order."""
        return [self.stack.widget(i) for i in range(self.stack.count())]

    def set_active(self, on: bool):
        """Mark the pane as active (styling) in split view."""
        self.bar.setProperty("active", on)
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)

    def _current_changed(self, i):
        """Show the view of the newly selected tab."""
        if 0 <= i < self.stack.count():
            self.stack.setCurrentIndex(i)
        self.activated.emit(self)

    def _focus_current(self):
        """Make this pane active and give focus to the current tab's view."""
        self.activated.emit(self)
        v = self.current_view()
        if v:
            v.view().setFocus()

    def _tab_moved(self, frm, to):
        """Keep the view stack in the same order as the tabs."""
        w = self.stack.widget(frm)
        self.stack.removeWidget(w)
        self.stack.insertWidget(to, w)
        self.stack.setCurrentIndex(self.bar.currentIndex())

    def new_tab(self, path: str, focus: bool = True, history=None) -> FolderView:
        """Open a new tab on path, optionally restoring its history, and wire its signals."""
        v = FolderView(path, self.win.settings)
        if history:
            v.history, v.hpos = list(history[0]), history[1]
            v._update_buttons()
        self.stack.addWidget(v)
        i = self.bar.addTab(icon_for(v.current, True), v.title())
        self.bar.setTabToolTip(i, v.current)
        v.pathChanged.connect(lambda p, v=v: self._retitle(v, p))
        v.focused.connect(lambda: self.activated.emit(self))
        v.selectionChanged.connect(lambda v=v: self.win.on_selection(v))
        v.openRequested.connect(lambda p: self.new_tab(p, focus=False))
        v.openFocusedRequested.connect(lambda p: self.new_tab(p, focus=True))
        v.menuRequested.connect(self.win.show_main_menu)
        v.bookmarkRequested.connect(self.win.toggle_bookmark)
        v.lockChanged.connect(lambda on, v=v: self._lock_changed(v, on))
        v.contextRequested.connect(lambda view, pos, v=v: self.win.context_menu(v, view, pos))
        v.dropRequested.connect(self.win.run_op)
        v.set_bookmarked(v.current in self.win.bookmarks)
        if focus:
            self.bar.setCurrentIndex(i)
            v.view().setFocus()
        QTimer.singleShot(0, self._relayout)
        return v

    def _retitle(self, v: FolderView, path: str):
        """Update a tab's title, tooltip and icon after navigation."""
        i = self.indexOf(v)
        if i >= 0:
            self.bar.setTabText(i, v.title())
            self.bar.setTabToolTip(i, path)
            self.bar.setTabIcon(i, ui_icon("lock", T["acc"]) if v.locked else icon_for(path, True))
            QTimer.singleShot(0, self._relayout)
        v.set_bookmarked(path in self.win.bookmarks)
        self.win.on_path_changed(v)

    def _lock_changed(self, v: FolderView, on: bool):
        """Show the lock icon and hide the close button of a locked tab."""
        i = self.indexOf(v)
        if i < 0:
            return
        self.bar.setTabIcon(i, ui_icon("lock", T["acc"]) if on else icon_for(v.current, True))
        btn = self.bar.tabButton(i, QTabBar.RightSide)
        if btn:
            btn.setVisible(not on)

    def user_close_tab(self, i: int):
        """Close requested by the user (middle click, cross, Ctrl+W, menu):
        on the last tab of the main pane without split view, closes Kestrel."""
        if (self.count() == 1 and 0 <= i < self.count() and self is self.win.panes[0]
                and not self.win.panes[1].isVisible()):
            v = self.stack.widget(i)
            if v.locked:
                v.toast("Onglet verrouillé — déverrouillez-le pour le fermer")
                return False
            self.win.close()
            return True
        return self.close_tab(i)

    def close_tab(self, i: int, force: bool = False):
        """Close tab i unless locked; closing the last tab of the second pane closes the split."""
        if not (0 <= i < self.count()):
            return False
        v = self.stack.widget(i)
        if v.locked and not force:
            v.toast("Onglet verrouillé — déverrouillez-le pour le fermer")
            return False
        if self.count() <= 1:
            if self is self.win.panes[1] and self.isVisible():
                self.win.acts["split"].setChecked(False)
                self.win.toggle_split(False)
            return False
        self.win.closed_tabs.append(v.current)
        self.bar.removeTab(i)
        self.stack.removeWidget(v)
        self.stack.setCurrentIndex(self.bar.currentIndex())
        v.deleteLater()
        return True

    def move_tab(self, d: int):
        """Move the current tab left or right by d."""
        i = self.bar.currentIndex()
        j = i + d
        if 0 <= j < self.count():
            self.bar.moveTab(i, j)

    def close_others(self, keep: int):
        """Close all unlocked tabs except tab keep."""
        w = self.widget(keep)
        for v in self.views():
            if v is not w and not v.locked:
                self.close_tab(self.indexOf(v))

    def close_right(self, i: int):
        """Close unlocked tabs to the right of tab i."""
        for v in self.views()[i + 1:]:
            if not v.locked:
                self.close_tab(self.indexOf(v))

    def close_all(self):
        """Close all unlocked tabs, keeping a fresh tab on the current folder if needed."""
        keep = self.current_view().current if self.current_view() else HOME
        unlocked = [v for v in self.views() if not v.locked]
        if len(unlocked) == self.count():
            self.new_tab(keep)
            unlocked = [v for v in self.views()[:-1]]
        for v in unlocked:
            self.close_tab(self.indexOf(v))

    def _tab_menu(self, pos):
        """Show the tab context menu."""
        i = self.bar.tabAt(pos)
        if i < 0:
            return
        v = self.widget(i)
        m = QMenu(self)

        def act(icon, text, slot, sc=None, enabled=True):
            a = QAction(ui_icon(icon) if icon else QIcon(), text, m)
            if sc:
                a.setShortcut(QKeySequence(sc))
                a.setShortcutContext(Qt.WidgetShortcut)
            a.setEnabled(enabled)
            a.triggered.connect(slot)
            m.addAction(a)
            return a
        act("arrow-left", "Décaler l'onglet à gauche", lambda: (self.bar.setCurrentIndex(i), self.move_tab(-1)),
            "Ctrl+Shift+PgUp", i > 0)
        act("arrow-right", "Décaler l'onglet à droite", lambda: (self.bar.setCurrentIndex(i), self.move_tab(1)),
            "Ctrl+Shift+PgDown", i < self.count() - 1)
        m.addSeparator()
        act("window", "Ouvrir dans une nouvelle fenêtre", lambda: self.win.open_in_window(v.current))
        act("tab", "Dupliquer l'onglet", lambda: self.new_tab(v.current, history=(v.history, v.hpos)))
        act("panel-right", "Déplacer vers l'autre panneau", lambda: self.win.move_tab_to_pane(self, i, None))
        act("lock-open" if v.locked else "lock", "Déverrouiller l'onglet" if v.locked else "Verrouiller l'onglet",
            lambda: v.set_locked(not v.locked))
        m.addSeparator()
        act("close", "Fermer l'onglet", lambda: self.user_close_tab(i), "Ctrl+W", not v.locked)
        act(None, "Fermer les autres onglets", lambda: self.close_others(i))
        act(None, "Fermer les onglets à droite", lambda: self.close_right(i), None, i < self.count() - 1)
        act(None, "Fermer tous les onglets", self.close_all, "Ctrl+Shift+W")
        m.exec(self.bar.mapToGlobal(pos))

    def _start_tab_drag(self, i):
        """Start dragging tab i out of the tab bar (to another pane or a split)."""
        # termine le déplacement interne de la barre d'onglets avant le glisser-déposer
        self._synthetic = True
        p = self.bar.mapFromGlobal(QCursor.pos())
        rel = QMouseEvent(QEvent.MouseButtonRelease, QPointF(p), QPointF(QCursor.pos()),
                          Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        QApplication.sendEvent(self.bar, rel)
        self._synthetic = False
        drag = QDrag(self.bar)
        md = QMimeData()
        md.setData(TAB_MIME, f"{self.pane_index}:{i}".encode())
        drag.setMimeData(md)
        r = self.bar.tabRect(i)
        if r.isValid():
            drag.setPixmap(self.bar.grab(r))
            drag.setHotSpot(QPoint(r.width() // 2, r.height() // 2))
        drag.exec(Qt.MoveAction)
        self.win.drop_overlay.hide()

    def eventFilter(self, obj, ev):
        """Handle header mouse input: tab drag start, middle-click close/new tab,
        and window move / maximize on empty title-bar areas."""
        t = ev.type()
        if self._synthetic:
            return False
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.MouseButtonRelease, QEvent.MouseMove):
            pos = ev.position().toPoint()
            on_tab = obj is self.bar and self.bar.tabAt(pos) >= 0
            if t == QEvent.MouseMove and obj is self.bar and self._press is not None and ev.buttons() & Qt.LeftButton:
                if abs(pos.y() - self._press[1].y()) > 34:
                    i = self._press[0]
                    self._press = None
                    self._start_tab_drag(i)
                    return True
                return False
            if t == QEvent.MouseButtonRelease and ev.button() == Qt.MiddleButton and obj is self.bar:
                if on_tab:
                    self.user_close_tab(self.bar.tabAt(pos))
                else:
                    self.new_tab(self.current_view().current if self.current_view() else HOME)
                return True
            if t == QEvent.MouseButtonRelease:
                self._press = None
            if t == QEvent.MouseButtonPress and on_tab and ev.button() == Qt.LeftButton:
                self._press = (self.bar.tabAt(pos), pos)
                QTimer.singleShot(0, self._focus_current)
                return False
            if not on_tab and t != QEvent.MouseMove and ev.button() == Qt.LeftButton:
                if t == QEvent.MouseButtonDblClick:
                    self.win.controls.toggle_max()
                    return True
                if t == QEvent.MouseButtonPress:
                    self.win.start_move()
                    return True
        return super().eventFilter(obj, ev)


class DropOverlay(QWidget):
    """Highlighted area shown while dragging a tab (right, bottom or onto a pane)."""

    def __init__(self, parent):
        """Create the hidden, mouse-transparent overlay."""
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.target = None
        self.label = ""
        self.hide()

    def show_zone(self, rect, label):
        """Show the overlay highlighting rect with a label."""
        self.setGeometry(self.parent().rect())
        self.target = rect
        self.label = label
        self.raise_()
        self.show()
        self.update()

    def paintEvent(self, ev):
        """Paint the highlighted drop zone and its label."""
        if self.target is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(T["acc"])
        c.setAlpha(55)
        r = self.target.adjusted(6, 6, -6, -6)
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 8, 8)
        p.fillPath(path, c)
        p.setPen(QPen(QColor(T["acc"]), 2, Qt.DashLine))
        p.drawPath(path)
        p.setPen(QColor(T["text"]))
        f = p.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        f.setBold(True)
        p.setFont(f)
        p.drawText(r, Qt.AlignCenter, self.label)


# --------------------------------------------------------------------------
# Barre latérale
# --------------------------------------------------------------------------
class Sidebar(QWidget):
    """Left sidebar: Recents, Bookmarks, Storage (drives with mount/eject/format) and Places,
    with a filter field; also acts as a title-bar drag area."""
    navigate = Signal(str, bool)  # chemin, nouvel onglet

    def __init__(self, win: "MainWindow"):
        """Build the header, filter and tree, and start polling for mount changes."""
        super().__init__()
        self.win = win
        self.setObjectName("sidebarBox")
        head = QWidget()
        head.setObjectName("sideHeader")
        head.setFixedHeight(38)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(12, 0, 4, 0)
        logo = QLabel()
        logo.setPixmap(QApplication.windowIcon().pixmap(20, 20))
        hl.addWidget(logo)
        hl.addStretch(1)
        self.b_collapse = tool_button("sidebar", "Masquer la barre latérale (Ctrl+B)", size=17)
        hl.addWidget(self.b_collapse)
        head.installEventFilter(self)
        self.head = head
        self.filter = QLineEdit()
        self.filter.setObjectName("sideFilter")
        self.filter.setPlaceholderText("Filtrer…")
        self.filter.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.tree = QTreeWidget()
        self.tree.setObjectName("sidebar")
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setMouseTracking(True)
        self.tree.setItemDelegate(SidebarDelegate(self.tree))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setFocusPolicy(Qt.NoFocus)
        smooth(self.tree, "side")
        self.tree.itemClicked.connect(self._clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.viewport().installEventFilter(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(head)
        fl = QHBoxLayout()
        fl.setContentsMargins(6, 0, 6, 0)
        fl.addWidget(self.filter)
        lay.addLayout(fl)
        lay.addWidget(self.tree, 1)
        self.setMinimumWidth(180)
        self.show_hidden = False
        self._mount_sig = self._mounts_signature()
        self._mount_timer = QTimer(self)
        self._mount_timer.setInterval(1500)
        self._mount_timer.timeout.connect(self._poll_mounts)
        self._mount_timer.start()

    def _section(self, key, label, icon):
        """Add a collapsible section header item."""
        it = QTreeWidgetItem([label])
        it.setData(0, SidebarDelegate.KIND, "section")
        it.setData(0, SidebarDelegate.PATH, key)
        it.setIcon(0, ui_icon(icon, T["dim"]))
        it.setFlags(Qt.ItemIsEnabled)
        self.tree.addTopLevelItem(it)
        return it

    def _entry(self, parent, label, path, icon, frac=None):
        """Add a place entry under a section (optionally with a usage bar)."""
        it = QTreeWidgetItem([label])
        it.setData(0, SidebarDelegate.KIND, "place")
        it.setData(0, SidebarDelegate.PATH, path)
        it.setToolTip(0, path)
        it.setIcon(0, icon)
        if frac is not None:
            it.setData(0, SidebarDelegate.FRACTION, frac)
        parent.addChild(it)
        return it

    def refresh(self):
        """Rebuild all sections, restoring expanded and hidden state."""
        expanded = self.win.settings.value("sideExpanded", ["bookmarks", "storage", "places"], list) or []
        self.tree.clear()
        rec = self._section("recents", "Récents", "clock")
        self.sec_recent = rec
        self._fill_recents()
        bm = self._section("bookmarks", "Favoris", "bookmark")
        for p in self.win.bookmarks:
            self._entry(bm, os.path.basename(p.rstrip("/")) or p, p, icon_for(p, True))
        stg = self._section("storage", "Stockage", "drive")
        self._fill_storage(stg)
        pl = self._section("places", "Emplacements", "places")
        loc = QStandardPaths.writableLocation
        for label, kind in (("Bureau", QStandardPaths.DesktopLocation), ("Téléchargements", QStandardPaths.DownloadLocation),
                            ("Documents", QStandardPaths.DocumentsLocation), ("Musique", QStandardPaths.MusicLocation),
                            ("Images", QStandardPaths.PicturesLocation), ("Vidéos", QStandardPaths.MoviesLocation)):
            p = loc(kind)
            if p and p != HOME and os.path.isdir(p):
                self._entry(pl, label, p, icon_for(p, True))
        self._entry(pl, os.path.basename(HOME) or "Dossier personnel", HOME, color_icon("home"))
        trash = os.path.join(HOME, ".local/share/Trash/files")
        if os.path.isdir(trash):
            self._trash_item = self._entry(pl, "Corbeille", trash, look.trash_icon())
            # icône vide / pleine tenue à jour
            if getattr(self, "_trash_watch", None) is None:
                self._trash_watch = QFileSystemWatcher([trash], self)
                self._trash_watch.directoryChanged.connect(self._update_trash_icon)
        # ordre d'affichage : Récents, Favoris, Stockage, Emplacements
        hidden_secs = set(self.win.settings.value("hiddenSections", [], list) or [])
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            it.setExpanded(it.data(0, SidebarDelegate.PATH) in expanded)
            it.setData(0, Qt.UserRole + 9, it.data(0, SidebarDelegate.PATH) in hidden_secs)
        self._apply_filter(self.filter.text())

    # ----- stockage
    def _fill_storage(self, stg):
        """List the system volume, block devices (mounted or not) and other mounts."""
        D = SidebarDelegate
        self.devices = devices.list_devices()
        hidden = set(self.win.settings.value("hiddenDrives", [], list) or [])
        show_hidden = getattr(self, "show_hidden", False)
        seen = set()

        def add_volume(name, mp, icon, dev=None):
            vol = QStorageInfo(mp)
            total = vol.bytesTotal()
            frac = 1 - vol.bytesAvailable() / total if total else 0
            it = self._entry(stg, name, mp, icon, frac)
            tip = f"{mp}\n{human_size(vol.bytesAvailable())} libres sur {human_size(total)}"
            if dev is not None:
                tip += f"\n{dev.path} · {dev.fstype}{' · ' + dev.model if dev.model else ''}"
            it.setToolTip(0, tip)
            return it
        root = QStorageInfo.root()
        if root.isValid():
            rdev = devices.device_for_mount("/", self.devices)
            it = add_volume("Système", "/", color_icon("drive"), rdev)
            if rdev is not None:
                it.setData(0, D.DEVICE, rdev.path)
            seen.add("/")
        # ordre par nom (lsblk suit sda, sdb… qui ne reflète pas les étiquettes) ;
        # espaces ignorés pour que « HDD 2 » passe avant « HDD3 »
        for d in sorted(self.devices, key=lambda d: natural_key("".join(d.display_name().split()))):
            if d.system or (d.key in hidden and not show_hidden):
                continue
            kind = "usb" if d.removable else "hdd"
            if d.mountpoints:
                if d.mountpoint in seen:
                    continue
                seen.add(d.mountpoint)
                it = add_volume(d.display_name(), d.mountpoint, color_icon(kind), d)
                it.setData(0, D.EJECT, d.removable)
            else:
                it = self._entry(stg, d.display_name(), "device:" + d.path, color_icon(kind))
                it.setData(0, D.UNMOUNTED, True)
                it.setToolTip(0, f"{d.path} · {d.fstype} · {human_size(d.size)}"
                                 f"{' · ' + d.model if d.model else ''}\nNon monté : cliquer pour l'ouvrir")
            it.setData(0, D.DEVICE, d.path)
        known = {d.path for d in self.devices}
        # autres volumes montés (partages réseau, montages sans lsblk…)
        for vol in QStorageInfo.mountedVolumes():
            r = vol.rootPath()
            if r in seen or not vol.isValid() or not vol.isReady():
                continue
            if bytes(vol.device()).decode(errors="replace") in known:
                continue
            if not r.startswith(("/media", "/mnt", "/run/media", HOME)):
                continue
            seen.add(r)
            add_volume(vol.displayName() or os.path.basename(r), r,
                       color_icon("usb" if r.startswith(("/run/media", "/media")) else "hdd"))

    def device(self, path: str):
        """Return the device with the given /dev path, or None."""
        return next((d for d in getattr(self, "devices", []) if d.path == path), None)

    def _mounts_signature(self):
        """Return a hash of the mount table and disk UUIDs, to detect changes."""
        try:
            with open("/proc/self/mounts", "rb") as fh:
                m = fh.read()
        except OSError:
            m = b""
        try:
            ids = tuple(sorted(os.listdir("/dev/disk/by-uuid")))
        except OSError:
            ids = ()
        return hash((m, ids))

    def _poll_mounts(self):
        """Refresh the sidebar when mounts or disks changed."""
        sig = self._mounts_signature()
        if sig != self._mount_sig:
            self._mount_sig = sig
            self.refresh()

    def _fill_recents(self):
        """Fill the Recents section with recently visited folders."""
        rec = self.sec_recent
        rec.takeChildren()
        for p in [p for p in self.win.recent_dirs if os.path.isdir(p)][:12]:
            label = os.path.basename(p.rstrip("/")) or p
            if p == HOME:
                label = os.path.basename(HOME) or "Dossier personnel"
            it = self._entry(rec, label, p, icon_for(p, True))
            it.setToolTip(0, pretty_path(p))

    def _update_trash_icon(self, *_):
        """Update the trash icon (empty / full)."""
        it = getattr(self, "_trash_item", None)
        try:
            if it is not None:
                it.setIcon(0, look.trash_icon())
        except RuntimeError:
            pass

    def refresh_recents(self):
        """Update only the “Recents” section (called on every navigation)."""
        if getattr(self, "sec_recent", None) is None:
            return
        self._fill_recents()
        self._apply_filter(self.filter.text())

    def expanded_keys(self):
        """Return the keys of the expanded sections."""
        return [self.tree.topLevelItem(i).data(0, SidebarDelegate.PATH)
                for i in range(self.tree.topLevelItemCount()) if self.tree.topLevelItem(i).isExpanded()]

    def _apply_filter(self, text):
        """Show only entries matching the filter, and honour hidden sections."""
        q = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            sec = self.tree.topLevelItem(i)
            any_vis = False
            for j in range(sec.childCount()):
                ch = sec.child(j)
                vis = not q or fuzzy_score(q, ch.text(0)) >= 0
                ch.setHidden(not vis)
                any_vis |= vis
            sec_hidden = bool(sec.data(0, Qt.UserRole + 9)) and not self.show_hidden
            sec.setHidden((bool(q) and not any_vis) or sec_hidden)
            if q and any_vis:
                sec.setExpanded(True)

    def _clicked(self, it, _col):
        """Toggle a section, or navigate to (or mount) the clicked entry."""
        if it.data(0, SidebarDelegate.KIND) == "section":
            it.setExpanded(not it.isExpanded())
            self.win.settings.setValue("sideExpanded", self.expanded_keys())
            return
        p = it.data(0, SidebarDelegate.PATH)
        new_tab = bool(QApplication.keyboardModifiers() & Qt.ControlModifier)
        self.tree.clearSelection()
        if p.startswith("device:"):
            dev = self.device(p[7:])
            if dev is not None:
                self.win.mount_device(dev, lambda mp: self.navigate.emit(mp, new_tab))
            return
        self.navigate.emit(p, new_tab)

    def _menu(self, pos):
        """Show the context menu for a section, place or drive."""
        it = self.tree.itemAt(pos)
        m = QMenu(self)
        if it is not None and it.data(0, SidebarDelegate.KIND) == "section":
            key = it.data(0, SidebarDelegate.PATH)
            act = m.addAction(ui_icon("eye-off"), f"Masquer la section « {it.text(0)} »")
            act.setCheckable(True)
            act.setChecked(bool(it.data(0, Qt.UserRole + 9)))
            act.toggled.connect(lambda on, k=key: self._hide_section(k, on))
        elif it is not None:
            p = it.data(0, SidebarDelegate.PATH)
            dev = self.device(it.data(0, SidebarDelegate.DEVICE) or "")
            mounted = not p.startswith("device:")
            w = self.win
            if dev is not None and not dev.system:
                if mounted:
                    if dev.removable:   # démonter + mettre hors tension : on peut débrancher
                        m.addAction(ui_icon("eject"), "Enlever en toute sécurité", lambda: w.eject_device(dev))
                    else:               # disque interne : il reste branché
                        m.addAction(ui_icon("eject"), "Démonter", lambda: w.unmount_device(dev))
                else:
                    m.addAction(ui_icon("drive"), "Monter", lambda: w.mount_device(dev, None))
                m.addSeparator()
                ok, why = devices.can_format(dev)
                fa = m.addAction(ui_icon("format"), "Formater…", lambda: w.format_device(dev))
                fa.setEnabled(ok)
                if not ok:
                    fa.setText(f"Formater… ({why})")
                pm = devices.partition_manager_cmd(dev)
                pa = m.addAction(ui_icon("drive"), "Re-formater ou modifier avec le gestionnaire de partitions",
                                 lambda: w.launch_detached(pm))
                pa.setEnabled(bool(pm))
                if not pm:
                    pa.setText("Gestionnaire de partitions (non installé : partitionmanager)")
                m.addSeparator()
            if mounted:
                m.addAction(ui_icon("tab"), "Ouvrir dans un nouvel onglet", lambda: self.navigate.emit(p, True))
                m.addAction(ui_icon("window"), "Ouvrir dans une nouvelle fenêtre", lambda: w.open_in_window(p))
                m.addAction(ui_icon("columns"), "Ouvrir dans le panneau scindé", lambda: w.open_in_split(p))
                m.addAction(ui_icon("terminal"), "Ouvrir un terminal ici", lambda: open_terminal(p))
                if p in w.bookmarks:
                    m.addAction(ui_icon("bookmark"), "Retirer des favoris", lambda: w.toggle_bookmark(p))
                else:
                    m.addAction(ui_icon("bookmark"), "Ajouter aux favoris", lambda: w.toggle_bookmark(p))
                m.addAction(ui_icon("info"), "Propriétés", lambda: PropertiesDialog(w, [p]).show())
            if dev is not None and not dev.system:
                m.addSeparator()
                hidden = list(w.settings.value("hiddenDrives", [], list) or [])
                act = m.addAction(ui_icon("eye-off"), "Cacher")
                act.setCheckable(True)
                act.setChecked(dev.key in hidden)
                act.toggled.connect(lambda on, k=dev.key: self._hide_drive(k, on))
            sec = it.parent()
            if sec is not None:
                act = m.addAction(ui_icon("eye-off"), f"Masquer la section « {sec.text(0)} »")
                act.setCheckable(True)
                act.setChecked(bool(sec.data(0, Qt.UserRole + 9)))
                act.toggled.connect(lambda on, k=sec.data(0, SidebarDelegate.PATH): self._hide_section(k, on))
        m.addSeparator()
        sh = m.addAction(ui_icon("eye"), "Afficher les éléments cachés")
        sh.setCheckable(True)
        sh.setChecked(self.show_hidden)
        sh.toggled.connect(self._set_show_hidden)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _hide_drive(self, key, on):
        """Hide or show a drive and persist the choice."""
        hidden = [k for k in (self.win.settings.value("hiddenDrives", [], list) or []) if k != key]
        if on:
            hidden.append(key)
        self.win.settings.setValue("hiddenDrives", hidden)
        self.refresh()

    def _hide_section(self, key, on):
        """Hide or show a section and persist the choice."""
        hidden = [k for k in (self.win.settings.value("hiddenSections", [], list) or []) if k != key]
        if on:
            hidden.append(key)
        self.win.settings.setValue("hiddenSections", hidden)
        self.refresh()

    def _set_show_hidden(self, on):
        """Temporarily show hidden drives and sections."""
        self.show_hidden = on
        self.refresh()

    def _eject_hit(self, pos):
        """Return the item whose eject button is at pos, or None."""
        it = self.tree.itemAt(pos)
        if it is None or not it.data(0, SidebarDelegate.EJECT):
            return None
        if SidebarDelegate.eject_rect(self.tree.visualItemRect(it)).contains(pos):
            return it
        return None

    def eventFilter(self, obj, ev):
        """Handle eject clicks, middle-click to open in a new tab, and window drag on the header."""
        if (obj is self.tree.viewport() and ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                                                          QEvent.MouseButtonDblClick)
                and ev.button() == Qt.LeftButton):
            it = self._eject_hit(ev.position().toPoint())
            if it is not None:
                if ev.type() == QEvent.MouseButtonRelease:
                    dev = self.device(it.data(0, SidebarDelegate.DEVICE) or "")
                    if dev is not None:
                        self.win.eject_device(dev)
                return True
        if obj is self.tree.viewport() and ev.type() == QEvent.MouseButtonRelease and ev.button() == Qt.MiddleButton:
            it = self.tree.itemAt(ev.position().toPoint())
            if it and it.data(0, SidebarDelegate.KIND) == "place":
                self.win.active_pane.new_tab(it.data(0, SidebarDelegate.PATH), focus=False)
            return True
        if obj is self.head and ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self.win.start_move()
            return True
        if obj is self.head and ev.type() == QEvent.MouseButtonDblClick:
            self.win.controls.toggle_max()
            return True
        return super().eventFilter(obj, ev)


# --------------------------------------------------------------------------
# Fenêtres surgissantes : « Aller à », palette, menu contextuel
# --------------------------------------------------------------------------
class QuickPicker(QFrame):
    """Base popup with a search field and a result list (used by "Go to").
    Subclasses implement update_items(text), on_choose(data) and on_enter_text(text)."""
    def __init__(self, parent, placeholder: str):
        """Build the search field, list and hint, with a short debounce on typing."""
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("popup")
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.edit = QLineEdit()
        self.edit.setObjectName("popupEdit")
        self.edit.setPlaceholderText(placeholder)
        self.edit.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.setIconSize(QSize(18, 18))
        self.list.setMouseTracking(True)
        smooth(self.list, "card")
        self.list.itemEntered.connect(self.list.setCurrentItem)
        self.hint = QLabel()
        self.hint.setObjectName("popupHint")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        lay.setSpacing(6)
        lay.addWidget(self.edit)
        lay.addWidget(self.list)
        lay.addWidget(self.hint)
        self.edit.textChanged.connect(lambda: self._t.start())
        self.edit.installEventFilter(self)
        self.list.itemClicked.connect(self._choose)
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.setInterval(40)
        self._t.timeout.connect(lambda: self.update_items(self.edit.text()))

    def popup(self):
        """Show the picker centred near the top of the parent window."""
        p = self.parent()
        w = min(760, int(p.width() * 0.6))
        self.resize(w, 460)
        g = p.geometry()
        self.move(g.x() + (g.width() - w) // 2, g.y() + 60)
        self.edit.clear()
        self.update_items("")
        self.show()
        self.edit.setFocus()

    def eventFilter(self, obj, ev):
        """Route arrow keys to the list; Enter chooses, Escape closes."""
        if ev.type() == QEvent.KeyPress:
            k = ev.key()
            if k in (Qt.Key_Down, Qt.Key_Up, Qt.Key_PageDown, Qt.Key_PageUp):
                QApplication.sendEvent(self.list, ev)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                it = self.list.currentItem()
                if it:
                    self._choose(it)
                else:
                    self.on_enter_text(self.edit.text())
                return True
            if k == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)

    def _choose(self, item):
        """Close and pass the chosen item's data to on_choose."""
        data = item.data(Qt.UserRole)
        self.close()
        self.on_choose(data)

    def update_items(self, text): ...
    def on_choose(self, data): ...
    def on_enter_text(self, text): ...


class GoToPicker(QuickPicker):
    """Instant "Go to" popup: searches the file index, completes typed paths,
    and lists recent folders and bookmarks when empty."""
    def __init__(self, win: "MainWindow"):
        """Create the picker and follow the file index progress."""
        super().__init__(win, "Aller à… (nom de fichier ou de dossier, ou chemin)")
        self.win = win
        win.index.progress.connect(self._progress)
        win.index.finished.connect(self._index_done)

    @Slot(int)
    def _index_done(self, n):
        """Refresh results when indexing finishes."""
        self._progress(n)
        if self.isVisible():
            self.update_items(self.edit.text())

    @Slot(int)
    def _progress(self, n):
        """Show the indexed item count and key hints."""
        state = "prêt" if self.win.index.ready and not self.win.index.running else "indexation…"
        self.hint.setText(f"{n:,} éléments indexés ({state})   ·   Entrée : ouvrir   ·   Ctrl+Entrée : nouvel onglet"
                          .replace(",", " "))

    def update_items(self, text):
        """List path completions, recent folders/bookmarks, or index matches for text."""
        self.list.clear()
        text = text.strip()
        rows: list[tuple[str, bool]] = []
        if text.startswith(("/", "~")):
            p = os.path.expanduser(text)
            base, part = os.path.split(p)
            if os.path.isdir(p):
                rows.append((p, True))
            try:
                for e in sorted(os.scandir(base or "/"), key=lambda e: natural_key(e.name)):
                    if e.name.lower().startswith(part.lower()) and e.path != p:
                        rows.append((e.path, e.is_dir()))
                        if len(rows) > 100:
                            break
            except OSError:
                pass
        elif not text:
            seen = set()
            for p in self.win.recent_dirs + self.win.bookmarks:
                if p not in seen and os.path.isdir(p):
                    seen.add(p)
                    rows.append((p, True))
        else:
            rows = self.win.index.search(text)
        for path, is_dir in rows:
            name = os.path.basename(path.rstrip("/")) or path
            it = QListWidgetItem(icon_for(path, is_dir), f"{name}     {pretty_path(os.path.dirname(path))}")
            it.setData(Qt.UserRole, path)
            it.setToolTip(path)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._progress(len(self.win.index.paths))

    def on_choose(self, path):
        """Go to the chosen path (new tab with Ctrl)."""
        self.win.go_to(path, bool(QApplication.keyboardModifiers() & Qt.ControlModifier))

    def on_enter_text(self, text):
        """Go to a typed path if it exists."""
        p = os.path.expanduser(text.strip())
        if os.path.exists(p):
            self.win.go_to(p, False)
            self.close()


class ActionPopup(QFrame):
    """Searchable action list with shortcut chips (context menu and palette)."""

    def __init__(self, parent, placeholder="Rechercher une commande…"):
        """Build the search field, action list and submenu hover timers."""
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("popup")
        self.edit = QLineEdit()
        self.edit.setObjectName("popupEdit")
        self.edit.setPlaceholderText(placeholder)
        self.edit.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.edit.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setItemDelegate(ActionDelegate(self.list))
        self.list.setMouseTracking(True)
        smooth(self.list, "card")
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.list.itemEntered.connect(self._entered)
        self.list.itemClicked.connect(self._choose)
        self._sub_timer = QTimer(self)
        self._sub_timer.setSingleShot(True)
        self._sub_timer.setInterval(220)
        self._sub_timer.timeout.connect(self._hover_sub)
        self._sub_item = None
        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(160)
        self._leave_timer.timeout.connect(self._leave_check)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        lay.addWidget(self.edit)
        lay.addWidget(self.list)
        self.edit.textChanged.connect(self._filter)
        self.edit.installEventFilter(self)
        self.sorted_mode = False

    def set_actions(self, actions: list):
        """Set the actions to show (None for separators)."""
        self._actions = list(actions)
        self._populate(self._actions)

    def _populate(self, actions):
        """Fill the list with actions and separators."""
        self.list.clear()
        for a in actions:
            it = QListWidgetItem()
            if a is None:
                it.setFlags(Qt.NoItemFlags)
                it.setData(ActionDelegate.ROLE, None)
            else:
                it.setData(ActionDelegate.ROLE, a)
                it.setText(a.text().replace("&", ""))
                if not a.isEnabled():
                    it.setFlags(Qt.ItemIsEnabled)
            self.list.addItem(it)
        self._select_first()

    def _select_first(self):
        """Make the first selectable row current."""
        for i in range(self.list.count()):
            it = self.list.item(i)
            if not it.isHidden() and it.flags() & Qt.ItemIsSelectable:
                self.list.setCurrentItem(it)
                return

    def _filter(self, text):
        """Show actions matching text, best fuzzy score first."""
        q = text.strip()
        if not q:
            self._populate(self._actions)
            return
        scored = []
        for n, a in enumerate(self._actions):
            if a is None:
                continue
            sc = fuzzy_score(q, a.text().replace("&", ""))
            if sc >= 0:
                scored.append((-sc, n, a))
        scored.sort(key=lambda t: (t[0], t[1]))
        self._populate([a for _, _, a in scored])

    def show_at(self, pos: QPoint, width=320):
        """Show the popup at pos, kept on screen and sized to its content."""
        rows = sum(9 if self.list.item(i).data(ActionDelegate.ROLE) is None else 32 for i in range(self.list.count()))
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        h = min(rows + 64, avail.height() - 40)
        self.resize(width, h)
        x = min(pos.x(), avail.right() - width - 4)
        y = pos.y() if pos.y() + h < avail.bottom() else max(avail.top(), pos.y() - h)
        self.move(x, y)
        self.edit.clear()
        self.show()
        self.edit.setFocus()

    def _menu_mouse(self, menu, gp):
        """Mouse left the submenu: it closes, unless it stays on the row that opened it.
        A short delay leaves time to reach the submenu diagonally."""
        if menu.rect().contains(menu.mapFromGlobal(gp)) or self._on_owner(gp):
            self._leave_timer.stop()
            return
        self._leave_menu = menu
        if not self._leave_timer.isActive():
            self._leave_timer.start()

    def _on_owner(self, gp) -> bool:
        """Tell whether a global position is on the row that owns the open submenu."""
        owner = getattr(self, "_sub_owner", None)
        if owner is None:
            return False
        vp = self.list.viewport()
        return self.list.visualItemRect(owner).contains(vp.mapFromGlobal(gp))

    def _leave_check(self):
        """Close the submenu if the mouse is still outside it after the delay."""
        menu = getattr(self, "_leave_menu", None)
        if menu is None or not menu.isVisible():
            return
        gp = QCursor.pos()
        if menu.rect().contains(menu.mapFromGlobal(gp)) or self._on_owner(gp):
            return
        menu.close()
        self._sub_owner = None
        vp = self.list.viewport()
        lp = vp.mapFromGlobal(gp)
        it = self.list.itemAt(lp) if vp.rect().contains(lp) else None
        if it is not None:
            self._entered(it)

    def _menu_click(self, menu, gp) -> bool:
        """Click outside the submenu: one click is enough (menu row chosen, or everything closed)."""
        if menu.rect().contains(menu.mapFromGlobal(gp)):
            return False
        menu.close()
        self._sub_owner = None
        vp = self.list.viewport()
        lp = vp.mapFromGlobal(gp)
        if vp.rect().contains(lp):
            it = self.list.itemAt(lp)
            if it is not None:
                self._choose(it)
        elif not self.rect().contains(self.mapFromGlobal(gp)):
            self.close()
        return True

    def eventFilter(self, obj, ev):
        """Handle submenu mouse events and keyboard navigation (arrows, Enter, Right, Escape)."""
        if isinstance(obj, QMenu):
            t = ev.type()
            if t == QEvent.MouseMove:
                self._menu_mouse(obj, ev.globalPosition().toPoint())
            elif t == QEvent.MouseButtonPress:
                return self._menu_click(obj, ev.globalPosition().toPoint())
            return False
        if ev.type() == QEvent.KeyPress:
            k = ev.key()
            if k in (Qt.Key_Down, Qt.Key_Up):
                self._step(1 if k == Qt.Key_Down else -1)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                it = self.list.currentItem()
                if it:
                    self._choose(it)
                return True
            if k == Qt.Key_Right and not self.edit.text():
                it = self.list.currentItem()
                a = it.data(ActionDelegate.ROLE) if it else None
                if a is not None and a.menu() is not None:
                    self._open_sub(it)
                    m = a.menu()
                    if m.actions():
                        m.setActiveAction(next((x for x in m.actions() if not x.isSeparator()), None))
                    return True
            if k == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)

    def _step(self, d):
        """Move the current row by d, skipping separators and hidden rows."""
        n = self.list.count()
        i = self.list.currentRow()
        for _ in range(n):
            i = (i + d) % n
            it = self.list.item(i)
            if not it.isHidden() and it.flags() & Qt.ItemIsSelectable:
                self.list.setCurrentItem(it)
                return

    def _entered(self, it):
        """Track the hovered row and arm the submenu timer if it has one."""
        if it.flags() & Qt.ItemIsSelectable:
            self.list.setCurrentItem(it)
        a = it.data(ActionDelegate.ROLE)
        self._sub_item = it if a is not None and a.menu() is not None and a.isEnabled() else None
        if self._sub_item is not None:
            self._sub_timer.start()
        else:
            self._sub_timer.stop()

    def _hover_sub(self):
        """Open the submenu of the row still hovered."""
        if self._sub_item is not None and self.list.currentItem() is self._sub_item:
            self._open_sub(self._sub_item)

    def _open_sub(self, it):
        """Pop up a row's submenu next to it (or on the left if out of screen)."""
        a = it.data(ActionDelegate.ROLE)
        menu = a.menu()
        if menu is None or menu.isVisible():
            return
        r = self.list.visualItemRect(it)
        gp = self.list.viewport().mapToGlobal(QPoint(r.right() - 4, r.top() - 6))
        if not getattr(menu, "_kestrel_hooked", False):
            menu._kestrel_hooked = True
            menu.triggered.connect(lambda _a: self.close())
            # un sous-menu ouvert capte la souris : il surveille lui-même le retour sur la liste
            menu.installEventFilter(self)
        self._sub_owner = it
        scr = QApplication.screenAt(gp) or QApplication.primaryScreen()
        if gp.x() + menu.sizeHint().width() > scr.availableGeometry().right():
            gp = self.list.viewport().mapToGlobal(QPoint(r.left(), r.top())) - QPoint(menu.sizeHint().width(), 6)
        menu.popup(gp)

    def _choose(self, it):
        """Trigger the chosen action, or open its submenu."""
        a = it.data(ActionDelegate.ROLE)
        if a is None or not a.isEnabled():
            return
        if a.menu() is not None:
            self._open_sub(it)
            return
        self.close()
        QTimer.singleShot(0, a.trigger)


class CommandPalette(ActionPopup):
    """Command palette: every window action, searchable by name."""
    def __init__(self, win):
        """Create the palette for a main window."""
        super().__init__(win, "Commande…")
        self.win = win

    def popup(self):
        """Show all actions, sorted by name, centred near the top of the window."""
        acts = sorted(self.win.acts.values(), key=lambda a: a.text().replace("&", "").lower())
        self.set_actions(acts)
        g = self.win.geometry()
        w = min(620, int(g.width() * 0.55))
        self.show_at(QPoint(g.x() + (g.width() - w) // 2, g.y() + 60), w)
        self.resize(w, min(self.height(), 480))


# --------------------------------------------------------------------------
# Fenêtre principale
# --------------------------------------------------------------------------
class MainWindow(QMainWindow):
    """Main window: frameless by default, with the sidebar, two tab panes (split view),
    the inspector (preview), the "Go to" picker, the command palette, all actions and file operations."""
    EDGE = 6

    def __init__(self, start_paths: list[str], no_session: bool = False):
        """Build the window layout, restore the session (tabs, split, panels, geometry) and start indexing."""
        super().__init__()
        self.settings = QSettings(APP_NAME, APP_NAME)
        self.no_session = no_session
        self.native_frame = self.settings.value("nativeFrame", False, bool)
        if not self.native_frame:
            self.setWindowFlag(Qt.FramelessWindowHint, True)
            # translucent so WindowCorners can cut rounded corners out of the window
            self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QApplication.windowIcon())
        self.resize(1360, 820)
        self.setMinimumSize(640, 400)
        self.closed_tabs: list[str] = []
        self.recent_dirs: list[str] = list(self.settings.value("recent", [], list) or [])
        self.bookmarks: list[str] = list(self.settings.value("bookmarks", [], list) or [])
        if not self.bookmarks and not self.settings.contains("bookmarks"):
            self.bookmarks = [p for p in (
                QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation),
                QStandardPaths.writableLocation(QStandardPaths.DownloadLocation),
            ) if p and os.path.isdir(p) and p != HOME]
        roots = [HOME] + [m for m in ("/media", "/mnt", "/run/media") if os.path.isdir(m)]
        if os.environ.get("KESTREL_INDEX_ROOTS"):  # override (tests): os.pathsep-separated folders
            roots = [r for r in os.environ["KESTREL_INDEX_ROOTS"].split(os.pathsep) if os.path.isdir(r)]
        self.index = FileIndex(roots)
        self.active_pane: Pane | None = None
        self._workers = []
        self._recents_timer = QTimer(self)
        self._recents_timer.setSingleShot(True)
        self._recents_timer.setInterval(150)
        self._recents_timer.timeout.connect(lambda: self.sidebar.refresh_recents())
        self._edge_cursor = False

        root = QWidget()
        root.setObjectName("root")
        root.setProperty("frameless", not self.native_frame)
        self.setCentralWidget(root)
        self.controls = WindowControls(self)
        self.controls.setVisible(not self.native_frame)
        self.corners = WindowCorners(self) if not self.native_frame else None

        self.sidebar = Sidebar(self)
        self.sidebar.navigate.connect(self._sidebar_nav)
        self.sidebar.b_collapse.clicked.connect(lambda: self.toggle_sidebar(False))
        self.b_expand = tool_button("sidebar", "Afficher la barre latérale (Ctrl+B)",
                                    lambda: self.toggle_sidebar(True), 17)
        self.b_expand.setFixedSize(40, 38)
        self.b_expand.hide()

        self.split_orient = Qt.Vertical if self.settings.value("splitOrient", "h") == "v" else Qt.Horizontal
        self.panes_split = QSplitter(self.split_orient)
        self.panes_split.setChildrenCollapsible(False)
        self.panes_split.setHandleWidth(1)
        self.panes = [Pane(self, 0), Pane(self, 1)]
        for p in self.panes:
            p.activated.connect(self.set_active_pane)
            self.panes_split.addWidget(p)
        self.panes[0].left_slot.addWidget(self.b_expand)
        # hôte des panneaux : reçoit les onglets glissés
        self.panes_host = QWidget()
        hl_ = QVBoxLayout(self.panes_host)
        hl_.setContentsMargins(0, 0, 0, 0)
        hl_.addWidget(self.panes_split)
        self.panes_host.setAcceptDrops(True)
        self.panes_host.installEventFilter(self)
        self.drop_overlay = DropOverlay(self.panes_host)
        self._drop_zone = None
        self.preview = Inspector(self)
        self.preview.positionToggled.connect(self.toggle_inspector_pos)
        self.center_split = QSplitter(Qt.Vertical)
        self.center_split.setHandleWidth(1)
        self.center_split.setChildrenCollapsible(False)
        self.center_split.addWidget(self.panes_host)
        self.main_split = QSplitter(Qt.Horizontal)
        self.main_split.setHandleWidth(1)
        self.main_split.addWidget(self.sidebar)
        self.main_split.addWidget(self.center_split)
        self.main_split.setStretchFactor(1, 1)
        self.main_split.setCollapsible(1, False)
        self.inspector_pos = self.settings.value("inspectorPos", "right")
        self._place_inspector()
        self.main_split.setSizes([230, 840, 320])
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.main_split)

        self.goto = GoToPicker(self)
        self.palette_ = CommandPalette(self)
        self._build_actions()

        tabs0 = [t for t in (start_paths or self.settings.value("tabs0", [], list) or []) if os.path.isdir(t)] or [HOME]
        tabs1 = [t for t in (self.settings.value("tabs1", [], list) or []) if os.path.isdir(t)] or [tabs0[0]]
        if no_session:
            tabs1 = tabs0[:1]
        for t in tabs0:
            self.panes[0].new_tab(t, focus=False)
        for t in tabs1:
            self.panes[1].new_tab(t, focus=False)
        self.panes[0].setCurrentIndex(len(tabs0) - 1 if start_paths else
                                      min(self.settings.value("cur0", 0, int), len(tabs0) - 1))
        self.panes[1].setCurrentIndex(min(self.settings.value("cur1", 0, int), len(tabs1) - 1))
        self.panes[1].setVisible(self.settings.value("split", False, bool) and not no_session)
        self.acts["split"].setChecked(self.panes[1].isVisible())
        self.preview.setVisible(self.settings.value("preview", False, bool))
        self.acts["preview"].setChecked(self.preview.isVisible())
        side = self.settings.value("sidebar", True, bool)
        self.sidebar.setVisible(side)
        self.b_expand.setVisible(not side)
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self.set_active_pane(self.panes[0])
        self.panes[0].current_view().view().setFocus()
        self.sidebar.refresh()
        self.place_controls()
        QApplication.instance().installEventFilter(self)
        QTimer.singleShot(300, self.index.start)
        if os.environ.get("APPIMAGE") and not is_installed() and not self.settings.value("noInstallPrompt", False, bool):
            QTimer.singleShot(800, self.offer_install)

    # ----- barre de titre intégrée
    def start_move(self):
        """Start a system window move (frameless mode)."""
        if self.native_frame:
            return
        h = self.windowHandle()
        if h is not None:
            h.startSystemMove()

    def place_controls(self):
        """Put the window buttons in the top-right header (inspector, right pane or main pane)."""
        if self.native_frame:
            return
        # isVisibleTo(self), not isVisible(): before the window is first shown every child
        # reports isVisible() == False, which put the buttons in the wrong header at startup.
        if self.preview.isVisibleTo(self) and self.inspector_pos == "right":
            target = self.preview.right_slot
        elif self.panes[1].isVisibleTo(self) and self.panes_split.orientation() == Qt.Horizontal:
            target = self.panes[1].right_slot
        else:
            target = self.panes[0].right_slot
        target.addWidget(self.controls)
        self.controls.show()

    def changeEvent(self, ev):
        """Sync window buttons and frame styling on maximize/restore."""
        if ev.type() == QEvent.WindowStateChange:
            self.controls.sync()
            root = self.centralWidget()
            root.setProperty("frameless", not self.native_frame and not self.isMaximized())
            root.style().unpolish(root)
            root.style().polish(root)
            self._fit_corners()
        super().changeEvent(ev)

    def _fit_corners(self):
        """Round the corners only while the window is neither maximized nor full screen."""
        if self.corners is None:
            return
        rounded = not (self.isMaximized() or self.isFullScreen())
        self.corners.setVisible(rounded)
        if rounded:
            self.corners.fit()

    def resizeEvent(self, ev):
        """Keep the rounded corners in place."""
        super().resizeEvent(ev)
        self._fit_corners()

    def showEvent(self, ev):
        """Fit the rounded corners once the window is shown."""
        super().showEvent(ev)
        self._fit_corners()

    def _edges(self, pos: QPoint, margin: int | None = None):
        """Return the window edges within margin of pos, for resizing."""
        e = Qt.Edge(0)
        r = self.rect()
        m = self.EDGE if margin is None else margin
        if pos.x() <= m:
            e |= Qt.LeftEdge
        if pos.x() >= r.width() - m:
            e |= Qt.RightEdge
        if pos.y() <= m:
            e |= Qt.TopEdge
        if pos.y() >= r.height() - m:
            e |= Qt.BottomEdge
        return e

    # ----- glisser-déposer d'onglets
    def _zone_at(self):
        """Return the drop zone under the cursor for a dragged tab: right, bottom or a pane."""
        host = self.panes_host
        p = host.mapFromGlobal(QCursor.pos())
        r = host.rect()
        if p.x() > r.width() * 0.72:
            return "right", QRect(r.width() // 2, 0, r.width() - r.width() // 2, r.height()), "Scinder à droite"
        if p.y() > r.height() * 0.72:
            return "bottom", QRect(0, r.height() // 2, r.width(), r.height() - r.height() // 2), "Scinder en bas"
        for pane in self.panes:
            if pane.isVisible():
                g = QRect(pane.mapTo(host, QPoint(0, 0)), pane.size())
                if g.contains(p):
                    return ("pane", pane), g, "Déplacer ici"
        return None, None, ""

    def _tab_drag_event(self, ev):
        """Handle tab drag/drop over the panes host; return True if handled."""
        t = ev.type()
        if t == QEvent.DragLeave:
            self.drop_overlay.hide()
            return True
        md = ev.mimeData()
        if not md.hasFormat(TAB_MIME):
            return False
        if t in (QEvent.DragEnter, QEvent.DragMove):
            zone, rect, label = self._zone_at()
            self._drop_zone = zone
            if zone is None:
                self.drop_overlay.hide()
                ev.ignore()
            else:
                self.drop_overlay.show_zone(rect, label)
                ev.acceptProposedAction()
            return True
        if t == QEvent.Drop:
            self.drop_overlay.hide()
            src_pane, i = (int(x) for x in bytes(md.data(TAB_MIME)).decode().split(":"))
            zone = self._drop_zone
            src = self.panes[src_pane]
            if zone in ("right", "bottom"):
                self.split_to(Qt.Horizontal if zone == "right" else Qt.Vertical, move_from=(src, i))
            elif isinstance(zone, tuple) and zone[1] is not src:
                self.move_tab_to_pane(src, i, zone[1])
            ev.acceptProposedAction()
            return True
        return False

    def move_tab_to_pane(self, src: Pane, i: int, dst):
        """Move tab i of src to dst (the other pane if None, opening the split if needed)."""
        if dst is None:
            dst = self.panes[1] if src is self.panes[0] else self.panes[0]
            if dst is self.panes[1] and not dst.isVisible():
                self.split_to(self.panes_split.orientation(), move_from=(src, i))
                return
        v = src.widget(i)
        if v is None:
            return
        nv = dst.new_tab(v.current, focus=True, history=(v.history, v.hpos))
        if v.locked:
            nv.set_locked(True)
        if src.count() > 1:
            src.close_tab(i, force=True)
        self.set_active_pane(dst)

    def split_to(self, orient, move_from=None):
        """Open the split view in the given orientation, optionally moving a tab into it."""
        self.panes_split.setOrientation(orient)
        self.settings.setValue("splitOrient", "v" if orient == Qt.Vertical else "h")
        newly = not self.panes[1].isVisible()
        if newly:
            self.panes[1].setVisible(True)
            self.acts["split"].setChecked(True)
            self.panes_split.setSizes([1, 1])
        if move_from is not None:
            src, i = move_from
            if src is self.panes[1] and not newly:
                v = src.widget(i)
                if v is not None and src.count() > 1:
                    self.move_tab_to_pane(src, i, self.panes[1])
            else:
                v = src.widget(i)
                if v is not None:
                    if newly:
                        # le panneau de droite reçoit l'onglet ; on retire ses onglets par défaut
                        old = self.panes[1].views()
                        self.move_tab_to_pane(src, i, self.panes[1])
                        for ov in old:
                            self.panes[1].close_tab(self.panes[1].indexOf(ov), force=True)
                    else:
                        self.move_tab_to_pane(src, i, self.panes[1])
        elif newly and self.panes[1].count() == 0:
            self.panes[1].new_tab(self.view().current)
        self.set_active_pane(self.active_pane)
        self.place_controls()

    def open_in_window(self, path: str):
        """Open path in a new Kestrel process without session restore."""
        appimage = os.environ.get("APPIMAGE")
        cmd = [appimage] if appimage and os.path.isfile(appimage) else [sys.executable, "-I", "-m", "kestrel"]
        try:
            subprocess.Popen(cmd + ["--no-session", path], start_new_session=True)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))

    # ----- inspecteur
    def _place_inspector(self):
        """Put the inspector on the right or at the bottom."""
        bottom = self.inspector_pos == "bottom"
        if bottom:
            self.center_split.addWidget(self.preview)
            self.center_split.setSizes([600, 260])
        else:
            self.main_split.addWidget(self.preview)
        self.preview.set_bottom(bottom)

    def toggle_inspector_pos(self):
        """Move the inspector between the right and the bottom."""
        self.inspector_pos = "right" if self.inspector_pos == "bottom" else "bottom"
        self.settings.setValue("inspectorPos", self.inspector_pos)
        self._place_inspector()
        self.place_controls()

    def eventFilter(self, obj, ev):
        """Application-wide filter: tab drops on the panes host, and edge resizing with
        cursor feedback for the frameless window."""
        t = ev.type()
        if obj is self.panes_host and t in (QEvent.DragEnter, QEvent.DragMove, QEvent.DragLeave, QEvent.Drop):
            if self._tab_drag_event(ev):
                return True
        if (not self.native_frame and t in (QEvent.MouseMove, QEvent.MouseButtonPress)
                and isinstance(obj, QWidget) and obj.window() is self and not self.isMaximized()):
            pos = self.mapFromGlobal(ev.globalPosition().toPoint())
            # sur une barre de défilement collée au bord, la zone de redimensionnement se réduit à
            # 2 px : sinon la moitié de la barre lance le redimensionnement au lieu de défiler
            edges = self._edges(pos, 2 if isinstance(obj, QScrollBar) or isinstance(obj.parent(), QScrollBar)
                                else self.EDGE)
            if t == QEvent.MouseMove and not ev.buttons():
                if edges:
                    if edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
                        shape = Qt.SizeFDiagCursor
                    elif edges in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
                        shape = Qt.SizeBDiagCursor
                    elif edges & (Qt.LeftEdge | Qt.RightEdge):
                        shape = Qt.SizeHorCursor
                    else:
                        shape = Qt.SizeVerCursor
                    if self._edge_cursor:
                        QApplication.changeOverrideCursor(QCursor(shape))
                    else:
                        QApplication.setOverrideCursor(QCursor(shape))
                        self._edge_cursor = True
                elif self._edge_cursor:
                    QApplication.restoreOverrideCursor()
                    self._edge_cursor = False
            elif t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton and edges:
                if self._edge_cursor:
                    QApplication.restoreOverrideCursor()
                    self._edge_cursor = False
                self.windowHandle().startSystemResize(edges)
                return True
        return super().eventFilter(obj, ev)

    # ----- actions
    def _build_actions(self):
        """Create all window actions with their shortcuts and restore their checked state."""
        self.acts: dict[str, QAction] = {}

        def add(key, text, shortcut, slot, icon=None, checkable=False):
            a = QAction(text, self)
            if shortcut:
                a.setShortcuts([QKeySequence(s) for s in (shortcut if isinstance(shortcut, list) else [shortcut])])
                a.setShortcutContext(Qt.WindowShortcut)
            if icon:
                a.setIcon(ui_icon(icon))
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            self.addAction(a)
            self.acts[key] = a
            return a
        V = lambda: self.view()  # noqa: E731
        add("goto", "Aller à…", ["Ctrl+P", "Ctrl+G"], self.goto.popup, "search")
        add("palette", "Palette de commandes…", "Ctrl+Shift+P", self.palette_.popup, "palette")
        add("newtab", "Nouvel onglet", "Ctrl+T", lambda: self.active_pane.new_tab(V().current), "tab")
        add("closetab", "Fermer l'onglet", "Ctrl+W", lambda: self.active_pane.user_close_tab(self.active_pane.currentIndex()), "close")
        add("reopen", "Rouvrir l'onglet fermé", "Ctrl+Shift+T", self.reopen_tab, "refresh")
        add("nexttab", "Onglet suivant", "Ctrl+Tab", lambda: self._cycle_tab(1))
        add("prevtab", "Onglet précédent", "Ctrl+Shift+Tab", lambda: self._cycle_tab(-1))
        add("split", "Vue scindée", "Ctrl+\\", self.toggle_split, "split", checkable=True)
        add("splitright", "Scinder à droite", "Ctrl+Shift+S", lambda: self.split_to(Qt.Horizontal), "panel-right")
        add("splitbottom", "Scinder en bas", "Ctrl+S", lambda: self.split_to(Qt.Vertical), "panel-bottom")
        add("tableft", "Décaler l'onglet à gauche", "Ctrl+Shift+PgUp", lambda: self.active_pane.move_tab(-1), "arrow-left")
        add("tabright", "Décaler l'onglet à droite", "Ctrl+Shift+PgDown", lambda: self.active_pane.move_tab(1), "arrow-right")
        add("closealltabs", "Fermer tous les onglets", "Ctrl+Shift+W", lambda: self.active_pane.close_all())
        add("locktab", "Verrouiller / déverrouiller l'onglet", None, lambda: V().set_locked(not V().locked), "lock")
        add("newwindow", "Ouvrir dans une nouvelle fenêtre", "Ctrl+N", lambda: self.open_in_window(V().current), "window")
        add("inspectorpos", "Inspecteur à droite / en bas", None, self.toggle_inspector_pos, "panel-bottom")
        add("recursive", "Filtrer dans les sous-dossiers", "Ctrl+Shift+F", self.recursive_filter, "subfolders")
        add("mixed", "Dossiers d'abord / mélangés", None, lambda: V()._toggle_mixed(), "list")
        add("listmode", "Affichage liste", "Ctrl+3", lambda: self.set_mode(2), "list")
        add("otherpane", "Passer à l'autre panneau", "F6", self.switch_pane)
        add("preview", "Inspecteur", ["Space", "F3"], self.toggle_preview, "eye", checkable=True)
        add("sidebar", "Barre latérale", "Ctrl+B", lambda: self.toggle_sidebar(not self.sidebar.isVisible()), "sidebar")
        add("back", "Précédent", "Alt+Left", lambda: V().back(), "back")
        add("forward", "Suivant", "Alt+Right", lambda: V().forward(), "forward")
        add("up", "Dossier parent", ["Alt+Up", "Backspace"], lambda: V().up(), "up")
        add("home", "Dossier personnel", "Alt+Home", lambda: V().navigate(HOME), "home")
        add("address", "Modifier le chemin", ["Ctrl+L", "Alt+D"], lambda: V().pathbar.start_edit(), "rename")
        add("filter", "Filtrer le dossier", "Ctrl+F", lambda: V().filter.setFocus(), "search")
        add("refresh", "Actualiser", "F5", lambda: V().refresh(), "refresh")
        add("open", "Ouvrir", None, lambda: V().open_selected(), "open")
        add("opentab", "Ouvrir dans un nouvel onglet", None, self.open_in_tab, "tab")
        add("openwith", "Ouvrir avec…", None, self.open_with, "open")
        add("rename", "Renommer", "F2", self.rename, "rename")
        add("batch", "Renommage par lot…", "Ctrl+Shift+R", self.batch_rename, "batch")
        add("copy", "Copier", "Ctrl+C", lambda: self.clip_set(False), "copy")
        add("cut", "Couper", "Ctrl+X", lambda: self.clip_set(True), "cut")
        add("paste", "Coller", "Ctrl+V", self.paste, "paste")
        add("dup", "Dupliquer", "Ctrl+Shift+D", self.duplicate, "copy")
        add("copyto", "Copier vers l'autre panneau", "F7", lambda: self.to_other(False), "copy")
        add("moveto", "Déplacer vers l'autre panneau", "F8", lambda: self.to_other(True), "forward")
        add("copypath", "Copier le chemin", "Ctrl+Shift+C", self.copy_path, "link")
        add("trash", "Mettre à la corbeille", "Delete", self.trash, "trash")
        add("delete", "Supprimer définitivement", "Shift+Delete", self.delete_perm, "trash")
        add("newfolder", "Nouveau dossier", "Ctrl+Shift+N", self.new_folder, "folder-plus")
        add("newfile", "Nouveau fichier", "Ctrl+Alt+N", self.new_file, "file-plus")
        add("selectall", "Tout sélectionner", "Ctrl+A", lambda: V().view().selectAll(), "check")
        add("hidden", "Afficher les fichiers cachés", "Ctrl+H", self.toggle_hidden, "eye", checkable=True)
        add("previews", "Afficher les aperçus", "F12", self.toggle_previews, "image", checkable=True)
        add("details", "Affichage détails", "Ctrl+1", lambda: self.set_mode(0), "list")
        add("icons", "Affichage vignettes", "Ctrl+2", lambda: self.set_mode(1), "grid")
        add("zoomin", "Agrandir l'affichage", "Ctrl+=", lambda: V().step_level(1))
        add("zoomout", "Réduire l'affichage", "Ctrl+-", lambda: V().step_level(-1))
        add("bookmark", "Ajouter / retirer des favoris", "Ctrl+D", lambda: self.toggle_bookmark(V().current), "bookmark")
        add("terminal", "Ouvrir un terminal ici", "Ctrl+Alt+T", self.terminal, "terminal")
        add("props", "Propriétés", "Alt+Return", self.properties, "info")
        add("reindex", "Reconstruire l'index « Aller à »", None, self.reindex, "refresh")
        add("theme", "Basculer thème clair / sombre", None, self.toggle_theme, "theme")
        add("nativeframe", "Utiliser la barre de titre du système", None, self.toggle_native_frame, checkable=True)
        add("gpurender", "Rendu par la carte graphique (expérimental)", None, self.toggle_gpu, checkable=True)
        add("scrolldebug", "Diagnostic du défilement", "Ctrl+Shift+F12", self.toggle_scroll_debug, checkable=True)
        add("smoothscroll", "Défilement animé", None, self.toggle_smooth_scroll, checkable=True)
        self._scroll_groups = {}
        for key, choices in (("scrollSpeed", (("slow", "Vitesse : lente"), ("normal", "Vitesse : normale"),
                                              ("fast", "Vitesse : rapide"))),
                             ("scrollAnim", (("short", "Animation : courte"), ("normal", "Animation : normale"),
                                             ("long", "Animation : longue (moins de flou)")))):
            grp = QActionGroup(self)
            grp.setExclusive(True)
            for val, label in choices:
                act = add(f"{key}_{val}", label, None, lambda on, k=key, v=val: on and self.set_scroll(k, v),
                          checkable=True)
                grp.addAction(act)
            self._scroll_groups[key] = grp
        add("install", "Installer / intégrer au système…", None, lambda: self.offer_install(force=True), "download")
        add("uninstall", "Désinstaller Kestrel", None, self.do_uninstall, "trash")
        add("about", "À propos de Kestrel", None, self.about, "info")
        add("quit", "Quitter", "Ctrl+Q", self.close, "power")
        self.acts["hidden"].setChecked(self.settings.value("showHidden", False, bool))
        look.PREVIEWS["on"] = self.settings.value("previews", True, bool)
        self.acts["previews"].setChecked(look.PREVIEWS["on"])
        self.acts["nativeframe"].setChecked(self.native_frame)
        self.acts["gpurender"].setChecked(self.settings.value("gpuRender", False, bool))
        look.SCROLL["smooth"] = self.settings.value("smoothScroll", True, bool)
        self.acts["smoothscroll"].setChecked(look.SCROLL["smooth"])
        for key in ("scrollSpeed", "scrollAnim"):
            val = self.settings.value(key, "normal")
            if f"{key}_{val}" not in self.acts:
                val = "normal"
            self.acts[f"{key}_{val}"].setChecked(True)
            self.set_scroll(key, val, save=False)

    def show_main_menu(self, button):
        """Show the main menu (the … button) under button."""
        a = self.acts
        m = QMenu(self)

        def sub(title, icon, keys):
            s = m.addMenu(ui_icon(icon), title)
            for k in keys:
                s.addSeparator() if k is None else s.addAction(a[k])
        for k in ("goto", "palette"):
            m.addAction(a[k])
        m.addSeparator()
        for k in ("details", "listmode", "icons", "previews", None, "splitright", "splitbottom", "split", None,
                  "preview", "inspectorpos", "sidebar", "hidden", "recursive"):
            m.addSeparator() if k is None else m.addAction(a[k])
        m.addSeparator()
        sub("Onglets", "tab", ["newtab", "newwindow", "reopen", None, "tableft", "tabright", "locktab", None,
                               "closetab", "closealltabs"])
        sub("Fichier", "folder", ["newfolder", "newfile", None, "terminal", "props"])
        sub("Édition", "rename", ["copy", "cut", "paste", "dup", None, "rename", "batch", None, "trash", "delete",
                                  None, "selectall", "copypath"])
        sub("Défilement", "list", ["smoothscroll", None, "scrollSpeed_slow", "scrollSpeed_normal", "scrollSpeed_fast",
                                   None, "scrollAnim_short", "scrollAnim_normal", "scrollAnim_long", None,
                                   "scrolldebug"])
        sub("Réglages", "theme", ["theme", "nativeframe", "gpurender", "reindex", None, "install",
                                  "uninstall"])
        m.addSeparator()
        m.addAction(a["about"])
        m.addAction(a["quit"])
        m.exec(button.mapToGlobal(QPoint(button.width() - m.sizeHint().width(), button.height())))

    # ----- état courant
    def view(self) -> FolderView:
        """Return the current FolderView of the active pane."""
        return self.active_pane.current_view()

    def other_pane(self) -> Pane:
        """Return the inactive pane."""
        return self.panes[1] if self.active_pane is self.panes[0] else self.panes[0]

    def set_active_pane(self, pane: Pane):
        """Make a pane active and refresh title, recents and preview."""
        if pane is None or (pane is self.panes[1] and not pane.isVisible()):
            return
        self.active_pane = pane
        split = self.panes[1].isVisible()
        for p in self.panes:
            p.set_active(p is pane and split)
        v = pane.current_view()
        if v:
            self.on_path_changed(v)
            self.on_selection(v)

    def switch_pane(self):
        """Move focus to the other pane in split view."""
        if self.panes[1].isVisible():
            o = self.other_pane()
            self.set_active_pane(o)
            o.current_view().view().setFocus()

    def toggle_split(self, on: bool):
        """Show or hide the second pane."""
        self.panes[1].setVisible(on)
        if on:
            if self.panes[1].count() == 0:
                self.panes[1].new_tab(self.view().current)
            self.panes_split.setSizes([1, 1])
        else:
            self.set_active_pane(self.panes[0])
            self.panes[0].current_view().view().setFocus()
        self.set_active_pane(self.active_pane)
        self.place_controls()

    def recursive_filter(self):
        """Toggle the recursive filter of the current view and focus it."""
        v = self.view()
        v.b_rec.setChecked(not v.b_rec.isChecked())
        v.filter.setFocus()

    def toggle_preview(self, on: bool):
        """Show or hide the inspector."""
        self.preview.setVisible(on)
        self.place_controls()
        if on:
            self.on_selection(self.view())

    def toggle_sidebar(self, on: bool):
        """Show or hide the sidebar."""
        self.sidebar.setVisible(on)
        self.b_expand.setVisible(not on)

    def _cycle_tab(self, d):
        """Switch to the next or previous tab of the active pane."""
        p = self.active_pane
        p.setCurrentIndex((p.currentIndex() + d) % p.count())
        p.current_view().view().setFocus()

    def reopen_tab(self):
        """Reopen the last closed tab."""
        if self.closed_tabs:
            self.active_pane.new_tab(self.closed_tabs.pop())

    def on_path_changed(self, v: FolderView):
        """Update the window title and recent folders after navigation in the current view."""
        if self.active_pane is None or v is not self.view():
            return
        self.setWindowTitle(f"{v.title()} — {APP_NAME}")
        p = v.current
        if p in self.recent_dirs:
            self.recent_dirs.remove(p)
        self.recent_dirs.insert(0, p)
        del self.recent_dirs[30:]
        self._recents_timer.start()

    def on_selection(self, v: FolderView):
        """Show the current item in the inspector."""
        if self.active_pane is None or v is not self.view():
            return
        if self.preview.isVisible():
            self.preview.show_path(v.current_path() or v.current)

    def toast(self, msg):
        """Show a transient message in the current view."""
        self.view().toast(msg)

    # ----- favoris / barre latérale
    def toggle_bookmark(self, path: str):
        """Add or remove a folder from bookmarks."""
        if path in self.bookmarks:
            self.bookmarks.remove(path)
            self.toast(f"Retiré des favoris : {pretty_path(path)}")
        else:
            self.bookmarks.append(path)
            self.toast(f"Ajouté aux favoris : {pretty_path(path)}")
        self.settings.setValue("bookmarks", self.bookmarks)
        for p in self.panes:
            for v in p.views():
                v.set_bookmarked(v.current in self.bookmarks)
        self.sidebar.refresh()

    def _sidebar_nav(self, path, newtab):
        """Navigate to a sidebar entry, in a new tab if requested."""
        if newtab:
            self.active_pane.new_tab(path)
        else:
            self.view().navigate(path)
            self.view().view().setFocus()

    def go_to(self, path: str, newtab: bool):
        """Go to a file or folder from "Go to", in a new tab if requested."""
        if newtab:
            v = self.active_pane.new_tab(os.path.dirname(path) if os.path.isfile(path) else path)
            if os.path.isfile(path):
                v.navigate(path)
        else:
            self.view().navigate(path)
        self.view().view().setFocus()

    def set_mode(self, m):
        """Set the view mode of every tab."""
        for p in self.panes:
            for v in p.views():
                v.set_mode(m)

    def toggle_previews(self, on):
        """Show or hide file previews in all views."""
        look.PREVIEWS["on"] = on
        self.settings.setValue("previews", on)
        for p in self.panes:
            for v in p.views():
                v.tree.clear_row_cache()
                v.stack.currentWidget().viewport().update()
        self.toast("Aperçus affichés" if on else "Aperçus masqués")

    def toggle_hidden(self, on):
        """Show or hide hidden files in all views."""
        self.settings.setValue("showHidden", on)
        for p in self.panes:
            for v in p.views():
                v.apply_hidden(on)

    # ----- menu contextuel
    def context_menu(self, v: FolderView, widget, gpos):
        """Show the context menu for the item under gpos, or for the folder background."""
        a = self.acts
        # actions temporaires : gardées jusqu'au menu suivant (les sous-menus survivent à la fermeture)
        old = getattr(self, "_ctx_holder", None)
        if old is not None:
            old.deleteLater()
        holder = self._ctx_holder = QObject(self)
        pop = ActionPopup(self)
        pop.setAttribute(Qt.WA_DeleteOnClose)
        if v.prepare_context(widget, gpos):
            items = self._file_menu_items(v, holder)
        else:
            items = [a[k] if k else None for k in
                     ["paste", None, "newfolder", "newfile", None, "terminal", "refresh", "bookmark", None,
                      "details", "listmode", "icons", "previews", "hidden", "mixed", None, "preview", "splitright",
                      "splitbottom", None, "props"]]
        pop.set_actions(items)
        pop.show_at(gpos, 340)

    # ----- menu contextuel des fichiers
    def _tmp(self, holder, text, slot=None, icon=None, qicon=None, shortcut=None, menu=None, checkable=False,
             checked=False, enabled=True):
        """Create a temporary action owned by holder (lives until the next menu)."""
        act = QAction(text, holder)
        if qicon is not None:
            act.setIcon(qicon)
        elif icon:
            act.setIcon(ui_icon(icon))
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        if checkable:
            act.setCheckable(True)
            act.setChecked(checked)
        act.setEnabled(enabled)
        if menu is not None:
            act.setMenu(menu)
        if slot is not None:
            act.triggered.connect(lambda *_: QTimer.singleShot(0, slot))
        return act

    def _file_menu_items(self, v: FolderView, holder) -> list:
        """Build the context menu entries for the selected files or folders."""
        a = self.acts
        paths = [p for p in (v.selected_paths() or [v.current_path()]) if p]
        if not paths:
            return [a["props"]]
        all_dirs = all(os.path.isdir(p) for p in paths)
        T_ = lambda *args, **kw: self._tmp(holder, *args, **kw)  # noqa: E731
        items = []
        if all_dirs:
            items += [a["open"], a["opentab"],
                      T_("Ouvrir dans une nouvelle fenêtre", lambda: [self.open_in_window(p) for p in paths], "window"),
                      T_("Ouvrir dans le panneau scindé", lambda: self.open_in_split(paths[0]), "columns")]
        else:
            mt = QMimeDatabase().mimeTypeForFile(paths[0])
            from .properties import default_app
            app = default_app(mt.name())
            if app is not None:
                items.append(T_(f"Ouvrir avec {app.name}", lambda: self._launch(app, paths), qicon=app.qicon()))
            else:
                items.append(a["open"])
        items.append(T_("Ouvrir avec", menu=self._open_with_menu(paths, holder), icon="app"))
        items += [None, a["cut"], a["copy"], a["copypath"], a["dup"], a["rename"]]
        if len(paths) > 1:
            items.append(a["batch"])
        items += [None, a["trash"], a["delete"], None]
        term_dir = paths[0] if os.path.isdir(paths[0]) else os.path.dirname(paths[0])
        items.append(T_("Ouvrir un terminal ici", lambda: self._terminal_at(term_dir), "terminal"))
        items.append(T_("Déplacer vers un nouveau dossier…", lambda: self.move_to_new_folder(paths), "folder-move"))
        items.append(T_("Compresser", menu=self._compress_menu(paths, holder), icon="archive"))
        if all(archive.is_archive(p) for p in paths):
            items.append(T_("Extraire", menu=self._extract_menu(paths, holder), icon="extract"))
        if tags.supported(paths[0]):
            items.append(T_("Attribuer des étiquettes", menu=self._tags_menu(paths, holder), icon="tag"))
        share = self._share_menu(paths, holder)
        if share is not None:
            items.append(T_("Partager", menu=share, icon="share"))
        if all_dirs:
            items.append(a["bookmark"])
        items += [None, a["props"]]
        return items

    def _launch(self, app, paths):
        """Launch an application on paths, warning on failure."""
        if not app.launch(paths):
            QMessageBox.warning(self, APP_NAME, f"Impossible de lancer {app.name}.")

    def _terminal_at(self, path):
        """Open a terminal in path."""
        if not open_terminal(path):
            QMessageBox.information(self, APP_NAME, "Aucun terminal trouvé.")

    def _menu(self, holder, title=""):
        """Create a submenu deleted together with holder."""
        m = QMenu(title, None)
        m.setAttribute(Qt.WA_DeleteOnClose, False)
        holder.destroyed.connect(m.deleteLater)
        return m

    def _open_with_menu(self, paths, holder):
        """Build the "Open with" submenu from the applications for the file type."""
        from .properties import apps_for, default_app
        m = self._menu(holder)
        mt = QMimeDatabase().mimeTypeForFile(paths[0])
        rec, _other = apps_for(mt.name())
        dflt = default_app(mt.name())
        if dflt is not None and dflt.id not in {x.id for x in rec}:
            rec.insert(0, dflt)
        for app in rec[:14]:
            act = m.addAction(app.qicon(), app.name + ("  (par défaut)" if dflt is not None and app.id == dflt.id else ""))
            act.triggered.connect(lambda _=False, app=app: QTimer.singleShot(0, lambda: self._launch(app, paths)))
        if rec:
            m.addSeparator()
        m.addAction(ui_icon("app"), "Autre application…").triggered.connect(
            lambda: QTimer.singleShot(0, self.open_with))
        return m

    def _compress_menu(self, paths, holder):
        """Build the "Compress" submenu (one entry per format, plus a dialog)."""
        m = self._menu(holder)
        base = archive.default_archive_name(paths)
        for fmt, label in archive.compress_formats():
            m.addAction(ui_icon("archive"), f"Ici ({base}.{fmt})").triggered.connect(
                lambda _=False, fmt=fmt: QTimer.singleShot(0, lambda: self.compress(paths, fmt)))
        m.addSeparator()
        m.addAction(ui_icon("archive"), "Compresser vers…").triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self.compress_dialog(paths)))
        return m

    def _extract_menu(self, paths, holder):
        """Build the "Extract" submenu."""
        m = self._menu(holder)
        here = os.path.dirname(paths[0])
        m.addAction(ui_icon("extract"), "Extraire ici (sous-dossier si nécessaire)").triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self.extract(paths, here, "auto")))
        names = [archive.archive_stem(p) for p in paths]
        label = f"« {names[0]} »" if len(names) == 1 else "au nom de chaque archive"
        m.addAction(ui_icon("folder-plus"), f"Extraire dans un dossier {label}").triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self.extract(paths, here, "always")))
        m.addSeparator()
        m.addAction(ui_icon("folder"), "Extraire vers…").triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self.extract_to(paths)))
        return m

    def _tags_menu(self, paths, holder):
        """Build the tags submenu with known tags checked when on all paths."""
        m = self._menu(holder)
        current = [set(tags.get_tags(p)) for p in paths]
        on_all = set.intersection(*current) if current else set()
        known = list(self.settings.value("knownTags", [], list) or [])
        for t in set().union(*current):
            if t not in known:
                known.append(t)
        for t in sorted(known, key=str.lower):
            act = m.addAction(t)
            act.setCheckable(True)
            act.setChecked(t in on_all)
            act.toggled.connect(lambda on, t=t: self._apply_tag(paths, t, on))
        if known:
            m.addSeparator()
        m.addAction(ui_icon("plus"), "Nouvelle étiquette…").triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self._new_tag(paths)))
        return m

    def _apply_tag(self, paths, tag, on):
        """Add or remove a tag on paths."""
        errors = tags.toggle_tag(paths, tag, on)
        if errors:
            QMessageBox.warning(self, APP_NAME, "Étiquette non appliquée :\n\n" + "\n".join(errors[:10]))
        else:
            self.toast(f"Étiquette « {tag} » {'ajoutée' if on else 'retirée'}")

    def _new_tag(self, paths):
        """Ask for a new tag name, remember it and apply it."""
        name, ok = QInputDialog.getText(self, "Nouvelle étiquette", "Nom de l'étiquette :")
        name = name.strip().replace(",", " ")
        if not ok or not name:
            return
        known = list(self.settings.value("knownTags", [], list) or [])
        if name not in known:
            known.append(name)
            self.settings.setValue("knownTags", known)
        self._apply_tag(paths, name, True)

    def _share_menu(self, paths, holder):
        """Build the "Share" submenu (e-mail, KDE Connect devices), or None for no files."""
        files = [p for p in paths if os.path.isfile(p)]
        if not files:
            return None
        m = self._menu(holder)
        if shutil.which("xdg-email"):
            m.addAction(ui_icon("mail"), "Envoyer par courriel…").triggered.connect(
                lambda: QTimer.singleShot(0, lambda: self._send_mail(files)))
        for dev_id, name in self._kdeconnect_devices():
            m.addAction(ui_icon("phone"), f"Envoyer vers {name} (KDE Connect)").triggered.connect(
                lambda _=False, d=dev_id, n=name: QTimer.singleShot(0, lambda: self._send_kdeconnect(d, n, files)))
        m.addAction(ui_icon("copy"), "Copier le chemin").triggered.connect(lambda: self.acts["copypath"].trigger())
        return m

    def _kdeconnect_devices(self) -> list[tuple[str, str]]:
        """Return (id, name) of available KDE Connect devices."""
        if not shutil.which("kdeconnect-cli"):
            return []
        try:
            from .properties import clean_env
            out = subprocess.run(["kdeconnect-cli", "-a", "--id-name-only"], capture_output=True, text=True,
                                 timeout=1.5, env=clean_env()).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
        devs = []
        for line in out.splitlines():
            if " " in line.strip():
                i, n = line.strip().split(" ", 1)
                devs.append((i, n))
        return devs

    def _send_mail(self, files):
        """Open an e-mail with files attached via xdg-email."""
        from .properties import clean_env
        cmd = ["xdg-email"]
        for f in files:
            cmd += ["--attach", f]
        try:
            subprocess.Popen(cmd, env=clean_env(), start_new_session=True)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))

    def _send_kdeconnect(self, dev_id, name, files):
        """Send files to a KDE Connect device."""
        from .properties import clean_env
        for f in files:
            subprocess.Popen(["kdeconnect-cli", "-d", dev_id, "--share", f], env=clean_env(), start_new_session=True)
        self.toast(f"{len(files)} fichier(s) envoyé(s) vers {name}")

    def open_in_split(self, path):
        """Open path in the second pane, opening the split if needed."""
        if not self.panes[1].isVisible():
            self.acts["split"].setChecked(True)
            self.toggle_split(True)
        self.panes[1].current_view().navigate(path)
        self.set_active_pane(self.panes[1])

    # ----- périphériques
    def launch_detached(self, cmd):
        """Run an external command detached from Kestrel."""
        from .properties import clean_env
        try:
            subprocess.Popen(cmd, env=clean_env(), start_new_session=True)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))

    def _run_chain(self, cmds, on_done):
        """Run device commands in sequence and call on_done(ok, err, out)."""
        if not cmds:
            QMessageBox.warning(self, APP_NAME, "Outil introuvable : installez udisks2 (udisksctl).")
            return
        chain = devices.CommandChain(cmds, self)
        chain.finished.connect(on_done)
        chain.start()

    def _leave_mounts(self, mounts):
        """Tabs open on a volume about to be unmounted go back to the home folder."""
        mounts = [m.rstrip("/") + "/" for m in mounts if m]
        for pane in self.panes:
            for v in pane.views():
                if any((v.current.rstrip("/") + "/").startswith(m) for m in mounts):
                    v.navigate(HOME)
                    services()["stats"].forget_under(v.current)

    def mount_device(self, dev, then=None):
        """Mount a device, then call then(mountpoint) on success."""
        def done(ok, err, out):
            if not ok:
                QMessageBox.warning(self, APP_NAME, f"Impossible de monter « {dev.display_name()} » :\n{err}")
                return
            mp = devices.parse_mounted_path(out)
            if not mp:
                d2 = next((d for d in devices.list_devices() if d.path == dev.path), None)
                mp = d2.mountpoint if d2 else ""
            self.sidebar.refresh()
            if mp and then:
                then(mp)
        self._run_chain([devices.mount_cmd(dev)], done)

    def unmount_device(self, dev):
        """Unmount a device (it stays connected)."""
        self._leave_mounts(dev.mountpoints)
        name = dev.display_name()

        def done(ok, err, _out):
            self.sidebar.refresh()
            if ok:
                self.toast(f"« {name} » démonté")
            else:
                QMessageBox.warning(self, APP_NAME, f"Impossible de démonter « {name} » :\n{err}")
        self._run_chain([devices.unmount_cmd(dev)], done)

    def eject_device(self, dev):
        """Unmount all partitions of a removable disk and power it off."""
        devs = devices.list_devices()
        parts = devices.partitions_of(dev.disk, devs) or [dev]
        self._leave_mounts([m for p in parts for m in p.mountpoints])
        name = dev.display_name()

        def done(ok, err, _out):
            self.sidebar.refresh()
            if ok:
                self.toast(f"« {name} » peut être retiré en toute sécurité")
            else:
                QMessageBox.warning(self, APP_NAME, f"Impossible d'éjecter « {name} » :\n{err}")
        self._run_chain(devices.eject_cmds(dev, devs), done)

    def format_device(self, dev):
        """Ask for format options, then unmount, format and remount a device."""
        ok, why = devices.can_format(dev)
        if not ok:
            QMessageBox.information(self, APP_NAME, f"Formatage impossible : {why}.")
            return
        dlg = devices.FormatDialog(self, dev)
        if dlg.exec() != QDialog.Accepted:
            return
        fstype, label, erase = dlg.values()
        self._leave_mounts(dev.mountpoints)
        cmds = ([devices.unmount_cmd(dev)] if dev.mountpoints else []) + [devices.format_cmd(dev, fstype, label, erase)]
        busy = QProgressDialog(f"Formatage de « {dev.display_name()} » en {fstype}…", None, 0, 0, self)
        busy.setWindowTitle("Formatage")
        busy.setWindowModality(Qt.WindowModal)
        busy.setMinimumDuration(0)
        busy.show()

        def done(ok, err, _out):
            busy.close()
            if not ok:
                self.sidebar.refresh()
                QMessageBox.warning(self, APP_NAME, f"Le formatage a échoué :\n{err}")
                return
            self.toast(f"Volume formaté en {fstype}")
            QTimer.singleShot(800, lambda: self.mount_device(
                next((d for d in devices.list_devices() if d.path == dev.path), dev),
                lambda mp: self.view().navigate(mp)))
        self._run_chain(cmds, done)

    def move_to_new_folder(self, paths):
        """Move paths into a new folder created next to them."""
        here = os.path.dirname(paths[0])
        name, ok = QInputDialog.getText(self, "Déplacer vers un nouveau dossier", "Nom du nouveau dossier :",
                                        text="Nouveau dossier")
        name = name.strip()
        if not ok or not name or "/" in name:
            return
        dst = unique_dest(here, name)
        try:
            os.makedirs(dst)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.run_op("move", paths, dst)
        v = self.view()
        if v.current == here:
            QTimer.singleShot(400, lambda: v.select_names([os.path.basename(dst)]))

    # ----- archives
    def compress(self, paths, fmt, dest=None):
        """Compress paths into an archive of format fmt."""
        here = os.path.dirname(os.path.normpath(paths[0]))
        dest = dest or unique_dest(here, f"{archive.default_archive_name(paths)}.{fmt}")
        self._run_archive(archive.ArchiveWorker("compress", paths=paths, dest=dest, fmt=fmt),
                          "Compression", os.path.dirname(dest))

    def compress_dialog(self, paths):
        """Ask for archive name, format and folder, then compress."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Compresser")
        lay = QFormLayout(dlg)
        name = QLineEdit(archive.default_archive_name(paths))
        fmt = QComboBox()
        for k, label in archive.compress_formats():
            fmt.addItem(label, k)
        folder = QLineEdit(os.path.dirname(os.path.normpath(paths[0])))
        browse = QPushButton("Parcourir…")
        row = QHBoxLayout()
        row.addWidget(folder, 1)
        row.addWidget(browse)
        browse.clicked.connect(lambda: folder.setText(
            QFileDialog.getExistingDirectory(dlg, "Dossier de destination", folder.text()) or folder.text()))
        lay.addRow("Nom de l'archive :", name)
        lay.addRow("Format :", fmt)
        lay.addRow("Dossier :", row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Compresser")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addRow(bb)
        dlg.resize(520, dlg.sizeHint().height())
        if dlg.exec() != QDialog.Accepted or not name.text().strip():
            return
        f = fmt.currentData()
        n = name.text().strip()
        if n.lower().endswith("." + f):
            n = n[: -len(f) - 1]
        d = folder.text().strip()
        if not os.path.isdir(d):
            QMessageBox.warning(self, APP_NAME, "Dossier de destination introuvable.")
            return
        self.compress(paths, f, unique_dest(d, f"{n}.{f}"))

    def extract(self, archives, dest_dir, subfolder="auto"):
        """Extract archives into dest_dir."""
        self._run_archive(archive.ArchiveWorker("extract", archives=archives, dest_dir=dest_dir, subfolder=subfolder),
                          "Extraction", dest_dir)

    def extract_to(self, archives):
        """Ask for a destination folder, then extract."""
        d = QFileDialog.getExistingDirectory(self, "Extraire vers", os.path.dirname(archives[0]))
        if d:
            self.extract(archives, d, "auto")

    def _run_archive(self, worker, title, dst):
        """Run an archive worker in a thread with a progress dialog."""
        thread = QThread(self)
        worker.moveToThread(thread)
        dlg = QProgressDialog("Préparation…", "Annuler", 0, 1000, self)
        dlg.setWindowTitle(title)
        dlg.setMinimumDuration(400)
        dlg.setAutoClose(True)
        dlg.canceled.connect(lambda: setattr(worker, "cancelled", True))

        def finished(errors):
            thread.quit()
            dlg.close()
            self._workers.remove((thread, worker, bridge))
            bridge.deleteLater()
            services()["stats"].forget_under(dst)
            if errors:
                QMessageBox.warning(self, APP_NAME, f"{title} :\n\n" + "\n".join(errors[:20]))
            names = [os.path.basename(r) for r in worker.results]
            if names:
                self.toast(f"{title} terminée : {', '.join(names[:3])}{'…' if len(names) > 3 else ''}")
                v = self.view()
                if os.path.normpath(v.current) == os.path.normpath(dst):
                    QTimer.singleShot(400, lambda: v.select_names(names))
        bridge = OpBridge(dlg, finished, self)
        worker.progress.connect(bridge.progress)
        worker.done.connect(bridge.done)
        thread.started.connect(worker.run)
        self._workers.append((thread, worker, bridge))
        thread.start()

    def open_in_tab(self):
        """Open the selected folders in background tabs."""
        for p in self.view().selected_paths() or [self.view().current_path()]:
            if p and os.path.isdir(p):
                self.active_pane.new_tab(p, focus=False)

    # ----- opérations fichiers
    def clip_set(self, cut: bool):
        """Copy or cut the selection to the clipboard (GNOME and KDE formats)."""
        paths = self.view().selected_paths()
        if not paths and self.view().current_path():
            paths = [self.view().current_path()]
        if not paths:
            return
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        gnome = ("cut" if cut else "copy") + "\n" + "\n".join(QUrl.fromLocalFile(p).toString() for p in paths)
        md.setData("x-special/gnome-copied-files", gnome.encode())
        md.setData("application/x-kde-cutselection", b"1" if cut else b"0")
        md.setText("\n".join(paths))
        QApplication.clipboard().setMimeData(md)
        self.toast(f"{len(paths)} élément(s) {'coupé(s)' if cut else 'copié(s)'}")

    def paste(self):
        """Paste clipboard files into the current folder (move if they were cut)."""
        md = QApplication.clipboard().mimeData()
        if not md or not md.hasUrls():
            return
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        cut = False
        if md.hasFormat("x-special/gnome-copied-files"):
            cut = bytes(md.data("x-special/gnome-copied-files")).startswith(b"cut")
        elif md.hasFormat("application/x-kde-cutselection"):
            cut = bytes(md.data("application/x-kde-cutselection")) == b"1"
        self.run_op("move" if cut else "copy", paths, self.view().current)
        if cut:
            QApplication.clipboard().clear()

    def duplicate(self):
        """Copy the selection into the same folder."""
        paths = self.view().selected_paths()
        if paths:
            self.run_op("copy", paths, self.view().current)

    def to_other(self, move: bool):
        """Copy or move the selection to the other pane's folder."""
        if not self.panes[1].isVisible():
            self.acts["split"].setChecked(True)
            self.toggle_split(True)
        paths = self.view().selected_paths()
        if paths:
            self.run_op("move" if move else "copy", paths, self.other_pane().current_view().current)

    def run_op(self, op: str, paths: list[str], dst: str):
        """Run a copy/move in a worker thread with a progress dialog."""
        if not paths:
            return
        worker = FileOpWorker(op, paths, dst)
        thread = QThread(self)
        worker.moveToThread(thread)
        dlg = QProgressDialog("Préparation…", "Annuler", 0, len(paths), self)
        dlg.setWindowTitle("Copie" if op == "copy" else "Déplacement")
        dlg.setMinimumDuration(400)
        dlg.setAutoClose(True)
        dlg.canceled.connect(lambda: setattr(worker, "cancelled", True))
        names = [os.path.basename(p) for p in paths]

        def finished(errors):
            thread.quit()
            dlg.close()
            self._workers.remove((thread, worker, bridge))
            bridge.deleteLater()
            services()["stats"].forget_under(dst)
            if errors:
                QMessageBox.warning(self, APP_NAME, "Certaines opérations ont échoué :\n\n" + "\n".join(errors[:20]))
            v = self.view()
            if v.current == dst:
                QTimer.singleShot(300, lambda: v.select_names(names))
        bridge = OpBridge(dlg, finished, self)
        worker.progress.connect(bridge.progress)
        worker.done.connect(bridge.done)
        thread.started.connect(worker.run)
        self._workers.append((thread, worker, bridge))
        thread.start()

    def trash(self):
        """Move the selection to the trash, offering permanent deletion on failure."""
        paths = self.view().selected_paths()
        if not paths:
            return
        from PySide6.QtCore import QFile
        failed = [p for p in paths if not QFile.moveToTrash(p)]
        if failed:
            r = QMessageBox.question(self, APP_NAME,
                                     f"{len(failed)} élément(s) n'ont pas pu aller à la corbeille.\n"
                                     "Les supprimer définitivement ?")
            if r == QMessageBox.Yes:
                self._rm(failed)
        else:
            self.toast(f"{len(paths)} élément(s) mis à la corbeille")
        services()["stats"].forget_under(self.view().current)

    def delete_perm(self):
        """Permanently delete the selection after confirmation."""
        paths = self.view().selected_paths()
        if not paths:
            return
        what = os.path.basename(paths[0]) if len(paths) == 1 else f"ces {len(paths)} éléments"
        r = QMessageBox.warning(self, APP_NAME, f"Supprimer définitivement {what} ?\nCette action est irréversible.",
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if r == QMessageBox.Yes:
            self._rm(paths)

    def _rm(self, paths):
        """Delete paths permanently, reporting errors."""
        errs = []
        for p in paths:
            try:
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
            except OSError as e:
                errs.append(f"{os.path.basename(p)} : {e}")
        if errs:
            QMessageBox.warning(self, APP_NAME, "\n".join(errs[:20]))

    def rename(self):
        """Rename the current item inline, or batch-rename a multiple selection."""
        if len(self.view().selected_paths()) > 1:
            self.batch_rename()
        else:
            self.view().rename_current()

    def batch_rename(self):
        """Open the batch rename dialog on the selection (or the whole folder)."""
        v = self.view()
        paths = v.selected_paths()
        if not paths:
            paths = [os.path.join(v.current, n) for n in sorted(os.listdir(v.current))]
        if not paths:
            return
        dlg = BatchRenameDialog(self, paths)
        if dlg.exec() == QDialog.Accepted:
            QTimer.singleShot(300, lambda: v.select_names([os.path.basename(p) for p in dlg.renamed]))

    def new_folder(self):
        """Create a new folder in the current folder."""
        self._new_item(True)

    def new_file(self):
        """Create a new empty file in the current folder."""
        self._new_item(False)

    def _new_item(self, folder: bool):
        """Ask for a name and create a folder or an empty file."""
        v = self.view()
        name, ok = QInputDialog.getText(self, APP_NAME, "Nom du dossier :" if folder else "Nom du fichier :",
                                        text="Nouveau dossier" if folder else "nouveau.txt")
        if not ok or not name.strip():
            return
        target = unique_dest(v.current, name.strip())
        try:
            if folder:
                os.makedirs(target)
            else:
                open(target, "x").close()
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        QTimer.singleShot(250, lambda: v.select_names([os.path.basename(target)]))

    def copy_path(self):
        """Copy the selected paths as text."""
        paths = self.view().selected_paths() or [self.view().current_path() or self.view().current]
        QApplication.clipboard().setText("\n".join(paths))
        self.toast("Chemin copié")

    def open_with(self):
        """Choose an application to open the selection with."""
        v = self.view()
        paths = [p for p in (v.selected_paths() or [v.current_path()]) if p]
        if not paths:
            return
        mt = QMimeDatabase().mimeTypeForFile(paths[0])
        label = os.path.basename(paths[0]) if len(paths) == 1 else f"{len(paths)} éléments"
        dlg = AppChooser(self, mt.name(), mt.comment(), label, open_mode=True)
        if dlg.exec() == QDialog.Accepted and dlg.chosen():
            app = dlg.chosen()
            if dlg.remember.isChecked():
                set_default_app(app, mt.name())
            if not app.launch(paths):
                QMessageBox.warning(self, APP_NAME, f"Impossible de lancer {app.name}.")

    def terminal(self):
        """Open a terminal in the current folder."""
        if not open_terminal(self.view().current):
            QMessageBox.information(self, APP_NAME, "Aucun terminal trouvé.")

    def properties(self):
        """Show the properties dialog for the selection or the folder."""
        v = self.view()
        paths = v.selected_paths() or ([v.current_path()] if v.current_path() else [v.current])
        PropertiesDialog(self, paths).show()

    def reindex(self):
        """Rebuild the "Go to" file index."""
        self.index.ready = False
        self.index.start()
        self.toast("Reconstruction de l'index…")

    def toggle_theme(self):
        """Switch between light and dark theme (applied on next start)."""
        dark = not self.settings.value("dark", True, bool)
        self.settings.setValue("dark", dark)
        QMessageBox.information(self, APP_NAME, "Le nouveau thème sera appliqué au prochain démarrage de Kestrel.")

    def toggle_scroll_debug(self, on):
        """Toggle scroll diagnostics shown as toasts."""
        look.SCROLL_DEBUG["on"] = on
        look.SCROLL_DEBUG["hook"] = (lambda msg: self.view().toast(msg, 15000)) if on else None
        self.toast("Diagnostic activé : faites défiler avec la molette ou changez d'affichage" if on
                   else "Diagnostic du défilement désactivé")

    def toggle_smooth_scroll(self, on):
        """Toggle animated scrolling."""
        look.SCROLL["smooth"] = on
        self.settings.setValue("smoothScroll", on)

    def set_scroll(self, key, val, save=True):
        """Set the scroll speed or animation length."""
        if key == "scrollSpeed":
            look.SCROLL["step"] = look.SCROLL_SPEEDS.get(val, 120)
        else:
            look.SCROLL["omega"] = look.SCROLL_ANIMS.get(val, 24.0)
        if save:
            self.settings.setValue(key, val)

    def toggle_gpu(self, on):
        """Toggle GPU rendering (applied on next start)."""
        self.settings.setValue("gpuRender", on)
        QMessageBox.information(self, APP_NAME, "Le rendu par la carte graphique sera "
                                f"{'activé' if on else 'désactivé'} au prochain démarrage de Kestrel.\n\n"
                                "S'il pose problème, désactivez-le ici ou lancez Kestrel avec la variable "
                                "QT_WIDGETS_RHI=0.")

    def toggle_native_frame(self, on):
        """Toggle the system title bar (applied on next start)."""
        self.settings.setValue("nativeFrame", on)
        QMessageBox.information(self, APP_NAME, "Le changement sera appliqué au prochain démarrage de Kestrel.")

    def offer_install(self, force: bool = False):
        """Offer to install Kestrel into the system (AppImage)."""
        dlg = InstallDialog(self)
        ok = dlg.exec() == QDialog.Accepted
        if dlg.ask.isChecked():
            self.settings.setValue("noInstallPrompt", True)
        if not ok:
            return
        try:
            where = install(dlg.default.isChecked())
        except OSError as e:
            QMessageBox.critical(self, APP_NAME, f"Installation impossible :\n{e}")
            return
        self.settings.setValue("noInstallPrompt", True)
        QMessageBox.information(self, APP_NAME, f"Kestrel est installé.\n\n{pretty_path(where)}\n\n"
                                "Vous le trouverez dans le menu des applications.")

    def do_uninstall(self):
        """Uninstall Kestrel after confirmation (settings are kept)."""
        if QMessageBox.question(self, APP_NAME, "Retirer Kestrel du menu des applications et supprimer la copie "
                                "installée ?\n(Vos réglages sont conservés.)") == QMessageBox.Yes:
            uninstall()
            QMessageBox.information(self, APP_NAME, "Kestrel a été désinstallé.")

    def about(self):
        """Show the About box with display and rendering information."""
        h = self.windowHandle()
        scr = h.screen() if h is not None else None
        plat = QApplication.platformName()
        hz = f"{scr.refreshRate():.0f} Hz" if scr is not None else "?"
        rhi = "carte graphique" if os.environ.get("QT_WIDGETS_RHI") == "1" else "processeur"
        sys_line = (f"<p><small>Affichage : {'Wayland' if plat.startswith('wayland') else ('X11' if plat == 'xcb' else plat)}"
                    f" · écran de la fenêtre : {scr.name() if scr else '?'} à {hz} · rendu : {rhi}</small></p>")
        QMessageBox.about(self, APP_NAME,
                          f"<h3>{APP_NAME} {APP_VERSION}</h3>" + sys_line +
                          "<p>Explorateur de fichiers rapide pour Linux, inspiré de l'ergonomie de File Pilot.</p>"
                          "<p><b>Ctrl+P</b> Aller à · <b>Ctrl+Shift+P</b> palette · <b>Ctrl+\\</b> vue scindée · "
                          "<b>F3</b> aperçu · <b>Ctrl+B</b> barre latérale · <b>Ctrl+Shift+R</b> renommage par lot · "
                          "<b>Ctrl+molette</b> taille des vignettes · tapez pour filtrer.</p>")

    def closeEvent(self, ev):
        """Save the session (tabs, panels, bookmarks, recents, geometry) on close."""
        s = self.settings
        if self.no_session:
            super().closeEvent(ev)
            return
        s.setValue("tabs0", [v.current for v in self.panes[0].views()])
        s.setValue("tabs1", [v.current for v in self.panes[1].views()])
        s.setValue("cur0", self.panes[0].currentIndex())
        s.setValue("cur1", self.panes[1].currentIndex())
        s.setValue("split", self.panes[1].isVisible())
        s.setValue("preview", self.preview.isVisible())
        s.setValue("sidebar", self.sidebar.isVisible())
        s.setValue("sideExpanded", self.sidebar.expanded_keys())
        s.setValue("bookmarks", self.bookmarks)
        s.setValue("recent", self.recent_dirs)
        s.setValue("geometry", self.saveGeometry())
        super().closeEvent(ev)


# --------------------------------------------------------------------------
# Thème
# --------------------------------------------------------------------------
def apply_theme(app: QApplication, dark: bool):
    """Apply the Fusion style, the palette and the stylesheet for the light or dark theme."""
    look.set_palette(dark)
    app.setStyle("Fusion")
    p = QPalette()
    for role, key in ((QPalette.Window, "side"), (QPalette.Base, "base"), (QPalette.AlternateBase, "side"),
                      (QPalette.Text, "text"), (QPalette.WindowText, "text"), (QPalette.Button, "chip"),
                      (QPalette.ButtonText, "text"), (QPalette.Highlight, "sel"),
                      (QPalette.HighlightedText, "seltext"), (QPalette.ToolTipBase, "card"),
                      (QPalette.ToolTipText, "text"), (QPalette.PlaceholderText, "dim"), (QPalette.Link, "acc")):
        p.setColor(role, QColor(T[key]))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(T["dim"]))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(T["dim"]))
    app.setPalette(p)
    app.setStyleSheet(look.stylesheet())


def main():
    """Entry point: handle command-line options, set up Qt and show the main window."""
    if "--install" in sys.argv or "--install-default" in sys.argv:
        print("Installé :", install("--install-default" in sys.argv))
        return
    if "--uninstall" in sys.argv:
        uninstall()
        print("Kestrel désinstallé.")
        return
    if "--version" in sys.argv:
        print(APP_NAME, APP_VERSION)
        return
    if "--help" in sys.argv or "-h" in sys.argv:
        print(f"{APP_NAME} {APP_VERSION} — explorateur de fichiers\n\n"
              "Usage : kestrel [DOSSIER…]\n"
              "  --install          installer dans ~/.local (menu des applications + commande kestrel)\n"
              "  --install-default  idem, et définir Kestrel comme explorateur par défaut\n"
              "  --uninstall        désinstaller\n  --version")
        return
    # les tâches de fond (index, tailles, recherche) rendent la main plus souvent à l'interface
    sys.setswitchinterval(0.0005)
    QApplication.setApplicationName(APP_NAME)
    QApplication.setOrganizationName(APP_NAME)
    if QSettings(APP_NAME, APP_NAME).value("gpuRender", False, bool) and "QT_WIDGETS_RHI" not in os.environ:
        # dessin des fenêtres par la carte graphique (moins de copies vers le compositeur)
        os.environ["QT_WIDGETS_RHI"] = "1"
        os.environ.setdefault("QT_WIDGETS_RHI_BACKEND", "opengl")
    # The desktop entry the window belongs to (Wayland app id, used to pin it in the task
    # manager). The kestrel-dev launcher sets KESTREL_DESKTOP_ID=kestrel-dev.
    QApplication.setDesktopFileName(os.environ.get("KESTREL_DESKTOP_ID", "kestrel"))
    app = QApplication(sys.argv)
    empty_icons()
    icon_path = os.path.join(os.path.dirname(__file__), "kestrel.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    tr = QTranslator(app)
    tdir = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
    if tr.load(QLocale(), "qtbase", "_", tdir) or tr.load("qtbase_fr", tdir):
        app.installTranslator(tr)
    settings = QSettings(APP_NAME, APP_NAME)
    apply_theme(app, settings.value("dark", True, bool))
    look.init_special_dirs()
    services()
    paths = []
    for a in [a for a in sys.argv[1:] if not a.startswith("-")]:
        if a.startswith("file://"):
            a = QUrl(a).toLocalFile()
        a = os.path.abspath(os.path.expanduser(a))
        if os.path.exists(a):
            paths.append(a if os.path.isdir(a) else os.path.dirname(a))
    w = MainWindow(paths, no_session="--no-session" in sys.argv)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
