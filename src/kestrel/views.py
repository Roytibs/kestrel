"""Kestrel — the widgets of a folder tab: the fast details tree (row cache at fractional
scales), recursive search result items and their delegate, and the view level popup."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QModelIndex, QObject, QSize, Qt, Signal
from PySide6.QtCore import QPointF, QRect, QRectF
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QStyleOptionViewItem, QFrame, QHBoxLayout,
                               QSizePolicy, QSlider, QStyle, QStyledItemDelegate, QToolButton,
                               QTreeView, QTreeWidgetItem, QVBoxLayout)

from .core import natural_key
from .i18n import tr
from .look import T, draw_name, ui_icon

if TYPE_CHECKING:
    from .folderview import FolderView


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


LINE_ROLE = int(Qt.UserRole) + 1   # line number of a "matching line" row of a content search


class ResultNameDelegate(QStyledItemDelegate):
    """Name column of the recursive search results: the usual item, with the letters that
    match the search in the accent colour. The rows under a file found by a search in
    contents show a line number and the line, with the searched text in the accent colour."""

    def __init__(self, view, query, content_query=lambda: ""):
        super().__init__(view)
        self.query = query
        self.content_query = content_query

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
        line = index.data(LINE_ROLE)
        if line is not None:
            self._paint_line(p, tr, int(line), name, opt.fontMetrics, selected)
            return
        p.save()
        draw_name(p, tr.adjusted(2, 0, -2, 0), name, opt.fontMetrics, Qt.AlignLeft,
                  QColor(T["seltext"] if selected else T["text"]), self.query(), selected)
        p.restore()


    def _paint_line(self, p, rect, line: int, text: str, fm, selected: bool):
        """Line number in a dim gutter, then the line with every occurrence highlighted."""
        p.save()
        gutter = fm.horizontalAdvance("00000") + 10
        dim = QColor(T["seltext"] if selected else T["dim"])
        p.setPen(dim)
        p.drawText(QRect(rect.x(), rect.y(), gutter - 10, rect.height()), Qt.AlignRight | Qt.AlignVCenter, str(line))
        r = QRect(rect.x() + gutter, rect.y(), max(0, rect.width() - gutter), rect.height())
        shown = fm.elidedText(text, Qt.ElideRight, r.width())
        q = self.content_query()
        spans = []
        if q:
            hay, needle = (shown, q) if q != q.lower() else (shown.lower(), q.lower())   # smart case
            at = hay.find(needle)
            while at >= 0:
                spans.append((at, at + len(needle)))
                at = hay.find(needle, at + len(needle))
        color = QColor(T["seltext"] if selected else T["text"])
        hl = QColor(T["seltext"] if selected else T["acc"])
        x, pos = float(r.x()), 0
        base = QFont(p.font())
        bold = QFont(base)
        bold.setBold(True)
        fmb = QFontMetrics(bold)
        for a, b in spans + [(len(shown), len(shown))]:
            if a > pos:
                part = shown[pos:a]
                p.setFont(base)
                p.setPen(color)
                p.drawText(QRectF(x, r.y(), r.right() - x, r.height()), Qt.AlignLeft | Qt.AlignVCenter, part)
                x += fm.horizontalAdvance(part)
            if b > a:
                part = shown[a:b]
                p.setFont(bold)
                p.setPen(hl)
                p.drawText(QRectF(x, r.y(), r.right() - x, r.height()), Qt.AlignLeft | Qt.AlignVCenter, part)
                w = fmb.horizontalAdvance(part)
                if selected:
                    p.drawLine(QPointF(x, r.bottom() - 2), QPointF(x + w, r.bottom() - 2))
                x += w
            pos = b
        p.restore()


class ResultItem(QTreeWidgetItem):
    """Result row with natural sort and numeric sort of sizes and dates. The matching lines
    under a file always stay in line order."""

    dim_columns = ()   # columns drawn in the theme's dim color, read at each paint

    def data(self, column, role):
        if role == Qt.ForegroundRole and column in self.dim_columns:
            return QColor(T["dim"])
        return super().data(column, role)

    def __lt__(self, other):
        """Compare by the current sort column, then by natural name order."""
        la, lb = self.data(0, LINE_ROLE), other.data(0, LINE_ROLE)
        if la is not None and lb is not None:
            tw = self.treeWidget()
            desc = tw is not None and tw.header().sortIndicatorOrder() == Qt.DescendingOrder
            return la > lb if desc else la < lb   # always top-down, whatever the sort order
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
    LEVELS = ((tr("Icônes XL"), "grid", 100, 83, 101), (tr("Grandes icônes"), "grid", 65, 48, 83),
              (tr("Icônes moyennes"), "grid", 30, 30, 48), (tr("Liste"), "list", 20, 20, 30),
              (tr("Arbre"), "subfolders", 10, 10, 20), (tr("Détails"), "columns", 0, 0, 10))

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
