"""Kestrel — custom item rendering: names with highlighted matches, list, grid, sidebar and
command rows."""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .icons import ext_of, ui_icon
from .palette import T
from .thumbs import draw_preview, PREVIEWS, services, VIDEO_EXTS


# --------------------------------------------------------------------------
# Rendus personnalisés
# --------------------------------------------------------------------------
def _rounded(p: QPainter, r, radius, fill=None, pen=None):
    """Fill and/or stroke a rounded rectangle."""
    path = QPainterPath()
    path.addRoundedRect(QRectF(r), radius, radius)
    if fill is not None:
        p.fillPath(path, QColor(fill))
    if pen is not None:
        p.strokePath(path, pen)


def draw_name(p: QPainter, rect: QRect, name: str, fm, align, color: QColor, query: str = "",
              selected: bool = False):
    """Draw name elided in the middle, with the characters matching the filter query in the
    accent colour (underlined in the selection colour on a selected row)."""
    shown = fm.elidedText(name, Qt.ElideMiddle, rect.width())
    from .core import fuzzy_positions
    pos = fuzzy_positions(query, name) if query else []
    if not pos:
        p.setPen(color)
        p.drawText(rect, align | Qt.AlignVCenter, shown)
        return
    if shown != name:   # map positions through the middle ellipsis
        k = shown.find("\u2026")
        hit = set()
        if k >= 0:
            tail = len(shown) - k - 1
            for i in pos:
                if i < k:
                    hit.add(i)
                elif i >= len(name) - tail:
                    hit.add(k + 1 + i - (len(name) - tail))
    else:
        hit = set(pos)
    width = fm.horizontalAdvance(shown)
    x = float(rect.x()) if not align & Qt.AlignHCenter else rect.x() + (rect.width() - width) / 2
    hl = QColor(T["seltext"] if selected else T["acc"])
    base_font = p.font()
    runs, cur, on = [], "", None
    for i, ch in enumerate(shown):
        h = i in hit
        if on is None or h == on:
            cur += ch
        else:
            runs.append((cur, on))
            cur = ch
        on = h
    runs.append((cur, on))
    for text, h in runs:
        adv = fm.horizontalAdvance(text)
        if h:
            f = QFont(base_font)
            f.setUnderline(selected)
            p.setFont(f)
            p.setPen(hl)
        else:
            p.setFont(base_font)
            p.setPen(color)
        p.drawText(QRectF(x, rect.y(), adv + 1, rect.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        x += adv
    p.setFont(base_font)


class NameDelegate(QStyledItemDelegate):
    """Delegate for the "Name" column of the details view: checkbox + icon + name.

    In tree mode (``tree`` True) each row is indented by its depth and folders get an
    expand arrow in front; ``node_of(index)`` returns the row's model Entry (depth, is_dir,
    expanded)."""
    CB, ICON_X, TEXT_X = 10, 34, 60
    ARROW_W, STEP = 22, 18   # tree mode: width of the arrow column, indentation per level

    def __init__(self, view, path_of, node_of=None):
        super().__init__(view)
        self.view = view
        self.path_of = path_of
        self.node_of = node_of
        self.row_h = 30
        self.tree = False
        self.query = lambda: ""   # current filter text, set by the view (matching letters in blue)

    def sizeHint(self, option, index):
        """Return the row size."""
        return QSize(200, self.row_h)

    def text_x(self):
        """Return the x offset of the name text (before tree indentation)."""
        return self.TEXT_X

    def indent(self, index) -> int:
        """Horizontal shift of the checkbox, icon and name (tree mode: arrow column + depth)."""
        if not self.tree:
            return 0
        e = self.node_of(index) if self.node_of else None
        return self.ARROW_W + self.STEP * (e.depth if e is not None else 0)

    def arrow_rect(self, index, row_rect: QRect) -> QRect | None:
        """Clickable area of the expand arrow of a folder row (tree mode), else None."""
        if not self.tree or self.node_of is None:
            return None
        e = self.node_of(index)
        if e is None or not e.is_dir:
            return None
        x = row_rect.x() + self.STEP * e.depth + 4
        return QRect(x, row_rect.y(), self.ARROW_W, row_rect.height())

    def paint(self, p, option, index):
        """Paint the expand arrow (tree mode), checkbox, icon or thumbnail, and the elided name."""
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else None
        if style:
            style.drawPrimitive(QStyle.PE_PanelItemViewItem, opt, p, opt.widget)
        selected = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        full = opt.rect
        ind = self.indent(index)
        r = QRect(full.x() + ind, full.y(), max(0, full.width() - ind), full.height())
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        ar = self.arrow_rect(index, full)
        if ar is not None:
            e = self.node_of(index)
            c = QColor(T["seltext"] if selected else T["dim"])
            cx, cy = ar.x() + 7.5, ar.center().y() + 0.5
            path = QPainterPath()
            if e.expanded:
                path.moveTo(cx - 4, cy - 2); path.lineTo(cx, cy + 2); path.lineTo(cx + 4, cy - 2)
            else:
                path.moveTo(cx - 2, cy - 4); path.lineTo(cx + 2, cy); path.lineTo(cx - 2, cy + 4)
            p.strokePath(path, QPen(c, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        cb = QRectF(r.x() + self.CB, r.center().y() - 7.5, 15, 15)
        if selected:
            _rounded(p, cb, 3.5, pen=QPen(QColor(T["seltext"]), 1.5))
            path = QPainterPath()
            path.moveTo(cb.x() + 3.5, cb.y() + 7.8)
            path.lineTo(cb.x() + 6.3, cb.y() + 10.6)
            path.lineTo(cb.x() + 11.6, cb.y() + 4.6)
            p.strokePath(path, QPen(QColor(T["seltext"]), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        else:
            c = QColor(T["dim"])
            c.setAlpha(150 if hover else 70)
            _rounded(p, cb, 3.5, pen=QPen(c, 1.2))
        icon = index.data(Qt.DecorationRole)
        tx = self.text_x()
        # petite miniature à la place de l'icône (comme Dolphin)
        path = self.path_of(index) if PREVIEWS["on"] else None
        thumbs = services()["thumbs"]
        pm = thumbs.get(path) if path and thumbs.can_preview(path) else None
        if pm is not None and not pm.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            box = QRect(r.x() + self.ICON_X - 4, r.y() + 4, 26, r.height() - 8)
            draw_preview(p, box, pm, False, T["border"])
        elif isinstance(icon, QIcon):
            icon.paint(p, QRect(r.x() + self.ICON_X, r.center().y() - 9, 18, 18))
        tr = QRect(r.x() + tx, r.y(), r.width() - tx - 6, r.height())
        draw_name(p, tr, index.data(Qt.DisplayRole) or "", opt.fontMetrics, Qt.AlignLeft,
                  QColor(T["seltext"] if selected else T["text"]), self.query(), selected)
        p.restore()

    def updateEditorGeometry(self, editor, option, index):
        """Place the rename editor over the name text."""
        r = option.rect
        tx = self.text_x() + self.indent(index)
        h = min(r.height() - 4, 28)
        editor.setGeometry(QRect(r.x() + tx - 4, r.center().y() - h // 2, r.width() - tx, h))


_ITEM_CACHE: OrderedDict = OrderedDict()


def cached_item_paint(p: QPainter, option, index, impl, extra=()):
    """At fractional scale factors, Qt repaints the whole view on every scroll frame:
    render each item once into a pixmap and blit it afterwards."""
    dev = p.device()
    dpr = dev.devicePixelRatioF() if dev is not None else 1.0
    if abs(dpr - round(dpr)) < 0.01:
        return impl(p, option, index)
    r = option.rect
    st = option.state
    key = (id(impl.__self__), index.row(), index.internalId(), r.width(), r.height(),
           bool(st & QStyle.State_Selected), bool(st & QStyle.State_MouseOver), dpr) + tuple(extra)
    pm = _ITEM_CACHE.get(key)
    if pm is None:
        from math import ceil
        pm = QPixmap(ceil(r.width() * dpr), ceil(r.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(T["base"]))
        p2 = QPainter(pm)
        p2.setFont(p.font())
        opt = QStyleOptionViewItem(option)
        opt.rect = QRect(0, 0, r.width(), r.height())
        impl(p2, opt, index)
        p2.end()
        _ITEM_CACHE[key] = pm
        if len(_ITEM_CACHE) > 400:
            _ITEM_CACHE.popitem(last=False)
    else:
        _ITEM_CACHE.move_to_end(key)
    p.drawPixmap(r.topLeft(), pm)


def clear_item_cache():
    """Clear the rendered item pixmap cache."""
    _ITEM_CACHE.clear()


class ListDelegate(QStyledItemDelegate):
    """Delegate for the list view: thumbnail (or icon) + name, with a rounded selection."""

    def __init__(self, view, path_of):
        super().__init__(view)
        self.view = view
        self.path_of = path_of
        self.query = lambda: ""   # current filter text (matching letters in blue)

    def sizeHint(self, option, index):
        return QSize(240, 28)

    def paint(self, p, option, index):
        """Paint through the pixmap cache, keyed on path and thumbnail state."""
        path = self.path_of(index)
        thumbs = services()["thumbs"]
        pm = thumbs.cache.get(path) if path in thumbs.cache else None
        cached_item_paint(p, option, index, self._paint,
                          (path, pm.cacheKey() if pm is not None else 0, PREVIEWS["on"], self.query()))

    def _paint(self, p, option, index):
        """Paint the row background, thumbnail or icon, and name."""
        r = option.rect.adjusted(2, 1, -4, -1)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if selected:
            _rounded(p, r, 5, fill=T["sel"])
        elif hover:
            _rounded(p, r, 5, fill=T["hover"])
        path = self.path_of(index) if PREVIEWS["on"] else None
        thumbs = services()["thumbs"]
        pm = thumbs.get(path) if path and thumbs.can_preview(path) else None
        if pm is not None and not pm.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            draw_preview(p, QRect(r.x() + 4, r.y() + 3, 26, r.height() - 6), pm, False, T["border"])
        else:
            icon = index.data(Qt.DecorationRole)
            if isinstance(icon, QIcon):
                icon.paint(p, QRect(r.x() + 8, r.center().y() - 9, 18, 18))
        tr = QRect(r.x() + 36, r.y(), r.width() - 40, r.height())
        draw_name(p, tr, index.data(Qt.DisplayRole) or "", option.fontMetrics, Qt.AlignLeft,
                  QColor(T["seltext"] if selected else T["text"]), self.query(), selected)
        p.restore()

    def updateEditorGeometry(self, editor, option, index):
        """Place the rename editor over the name text."""
        r = option.rect
        editor.setGeometry(QRect(r.x() + 34, r.y() + 1, r.width() - 38, r.height() - 2))


class GridDelegate(QStyledItemDelegate):
    """Delegate for the icon view: a card with thumbnail, name and size."""

    def __init__(self, view, path_of, size_text):
        super().__init__(view)
        self.view = view
        self.path_of = path_of
        self.size_text = size_text
        self.thumb = 150
        self.query = lambda: ""   # current filter text (matching letters in blue)

    def cell(self) -> QSize:
        """Return the grid cell size for the current thumbnail size."""
        s = self.thumb
        return QSize(s + 40, int(s * 0.75) + 72)

    def sizeHint(self, option, index):
        return self.cell()

    def paint(self, p, option, index):
        """Paint through the pixmap cache, keyed on path, thumbnail state and size text."""
        path = self.path_of(index)
        thumbs = services()["thumbs"]
        pm = thumbs.cache.get(path) if path in thumbs.cache else None
        cached_item_paint(p, option, index, self._paint,
                          (path, pm.cacheKey() if pm is not None else 0, PREVIEWS["on"], self.thumb,
                           self.size_text(index), self.query()))

    def _paint(self, p, option, index):
        """Paint the card background, thumbnail or icon, name and size."""
        r = option.rect.adjusted(5, 5, -5, -5)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if selected:
            c = QColor(T["selb"])
            c.setAlpha(40)
            _rounded(p, r, 6, fill=c, pen=QPen(QColor(T["selb"]), 1.4))
        elif hover:
            _rounded(p, r, 6, fill=T["hover"])
        s = self.thumb
        th = QRect(r.x() + (r.width() - s) // 2, r.y() + 10, s, int(s * 0.75))
        path = self.path_of(index)
        pm = None
        thumbs = services()["thumbs"]
        if path and PREVIEWS["on"] and thumbs.can_preview(path):
            pm = thumbs.get(path)
        if pm is not None and not pm.isNull():
            draw_preview(p, th, pm, ext_of(path) in VIDEO_EXTS, T["border"])
        else:
            icon = index.data(Qt.DecorationRole)
            if isinstance(icon, QIcon):
                isz = min(th.height(), int(s * 0.62))
                ir = QRect(0, 0, isz, isz)
                ir.moveCenter(th.center())
                icon.paint(p, ir)
        fm = option.fontMetrics
        name = index.data(Qt.DisplayRole) or ""
        nr = QRect(r.x() + 6, th.bottom() + 8, r.width() - 12, fm.height())
        draw_name(p, nr, name, fm, Qt.AlignHCenter, QColor(T["text"]), self.query())
        sz = self.size_text(index)
        if sz:
            sr = QRect(nr.x(), nr.bottom() + 3, nr.width(), fm.height())
            p.setPen(QColor(T["dim"]))
            f = p.font()
            f.setPointSizeF(max(7.0, f.pointSizeF() * 0.9))
            p.setFont(f)
            p.drawText(sr, Qt.AlignHCenter | Qt.AlignVCenter, sz)
        p.restore()

    def updateEditorGeometry(self, editor, option, index):
        """Place the rename editor over the name below the thumbnail."""
        r = option.rect
        fm = option.fontMetrics
        y = r.y() + 15 + int(self.thumb * 0.75) + 6
        editor.setGeometry(QRect(r.x() + 8, y, r.width() - 16, fm.height() + 8))


class SidebarDelegate(QStyledItemDelegate):
    """Delegate for the sidebar: section headers, places and devices with usage bar and eject button."""
    KIND, PATH, FRACTION = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2
    EJECT, UNMOUNTED, DEVICE = Qt.UserRole + 3, Qt.UserRole + 4, Qt.UserRole + 5

    @staticmethod
    def eject_rect(r: QRect) -> QRect:
        """Return the eject button rectangle within a row rectangle."""
        return QRect(r.right() - 32, r.center().y() - 11, 22, 22)

    def sizeHint(self, option, index):
        """Return a taller row for devices showing a usage bar."""
        kind = index.data(self.KIND)
        if kind == "section":
            return QSize(150, 32)
        return QSize(150, 36 if index.data(self.FRACTION) is not None else 30)

    def paint(self, p, option, index):
        """Paint a section header (with chevron) or a place/device row (usage bar, eject button)."""
        kind = index.data(self.KIND)
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        fm = option.fontMetrics
        icon = index.data(Qt.DecorationRole)
        text = index.data(Qt.DisplayRole) or ""
        if kind == "section":
            hover = bool(option.state & QStyle.State_MouseOver)
            if hover:
                _rounded(p, r.adjusted(4, 1, -4, -1), 5, fill=T["hover"])
            if isinstance(icon, QIcon):
                icon.paint(p, QRect(r.x() + 12, r.center().y() - 8, 16, 16))
            p.setPen(QColor(T["text"] if hover else T["dim"]))
            p.drawText(QRect(r.x() + 38, r.y(), r.width() - 70, r.height()), Qt.AlignVCenter, text)
            expanded = bool(option.state & QStyle.State_Open)
            chev = ui_icon("chev-down" if expanded else "chev-right", T["dim"])
            chev.paint(p, QRect(r.right() - 26, r.center().y() - 8, 16, 16))
        else:
            sel = bool(option.state & QStyle.State_Selected)
            hover = bool(option.state & QStyle.State_MouseOver)
            box = r.adjusted(6, 1, -6, -1)
            if sel:
                _rounded(p, box, 5, fill=T["sel"])
            elif hover:
                _rounded(p, box, 5, fill=T["hover"])
            frac = index.data(self.FRACTION)
            ty = r.y() if frac is None else r.y() - 4
            off = bool(index.data(self.UNMOUNTED))
            if isinstance(icon, QIcon):
                ir = QRect(r.x() + 30, ty + (r.height() - 18) // 2, 18, 18)
                if off:
                    p.setOpacity(0.5)
                icon.paint(p, ir)
                p.setOpacity(1.0)
            p.setPen(QColor(T["seltext"] if sel else (T["dim"] if off else T["text"])))
            eject = bool(index.data(self.EJECT))
            tr = QRect(r.x() + 58, ty, r.width() - (100 if eject else 70), r.height())
            if eject:
                er = self.eject_rect(r)
                if hover:
                    _rounded(p, er, 4, fill=T["chip"])
                ui_icon("eject", T["seltext"] if sel else T["dim"]).paint(p, er.adjusted(3, 3, -3, -3))
            p.drawText(tr, Qt.AlignVCenter, fm.elidedText(text, Qt.ElideRight, tr.width()))
            if frac is not None:
                bw = min(tr.width() - 4, 130)
                bar = QRectF(r.x() + 58, r.bottom() - 9, bw, 3)
                _rounded(p, bar, 1.5, fill=T["border"])
                col = T["danger"] if frac > 0.9 else T["acc"]
                _rounded(p, QRectF(bar.x(), bar.y(), max(2.0, bw * frac), 3), 1.5, fill=col)
        p.restore()


class ActionDelegate(QStyledItemDelegate):
    """Delegate for rows of the searchable context menu: icon, label, shortcut chips."""
    ROLE = Qt.UserRole

    def sizeHint(self, option, index):
        """Return a thin height for separators and a normal one for actions."""
        return QSize(280, 9 if index.data(self.ROLE) is None else 32)

    def _has_switches(self, model) -> bool:
        """Whether any row of the menu has an on/off switch."""
        for row in range(model.rowCount()):
            a = model.index(row, 0).data(self.ROLE)
            if a is not None and a.isCheckable():
                return True
        return False

    def paint(self, p, option, index):
        """Paint a separator line or an action row with icon, label, shortcut chips, on/off
        switch (checkable actions) and submenu arrow."""
        act = index.data(self.ROLE)
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if act is None:
            p.setPen(QPen(QColor(T["border"]), 1))
            p.drawLine(r.x() + 8, r.center().y(), r.right() - 8, r.center().y())
            p.restore()
            return
        sel = bool(option.state & QStyle.State_Selected)
        enabled = act.isEnabled()
        if sel:
            _rounded(p, r.adjusted(4, 1, -4, -1), 5, fill=T["sel"])
        icon = act.icon()
        if not icon.isNull():
            mode = QIcon.Normal if enabled else QIcon.Disabled
            icon.paint(p, QRect(r.x() + 14, r.center().y() - 8, 16, 16), Qt.AlignCenter, mode)
        fm = option.fontMetrics
        x_right = r.right() - 12
        f = p.font()
        small = QFontMetrics(f)
        if act.isCheckable():   # on / off switch, File Pilot style
            on = act.isChecked()
            sw = QRectF(x_right - 28, r.center().y() - 8, 28, 16)
            track = QColor(T["acc"]) if on else (QColor(255, 255, 255, 45) if sel and T["dark"] else QColor(T["border"]))
            _rounded(p, sw, 8, fill=track)
            knob = QColor("#ffffff") if on else QColor(T["seltext"] if sel else T["dim"])
            p.setPen(Qt.NoPen)
            p.setBrush(knob)
            p.drawEllipse(QRectF(sw.right() - 14 if on else sw.left() + 2, sw.top() + 2, 12, 12))
            x_right -= 28 + 10
        elif self._has_switches(index.model()):
            x_right -= 28 + 10   # keep the shortcut chips in one column
        from .widgets import seq_text   # here: widgets imports look, which imports this module
        chips = [seq_text(s) for s in act.shortcuts() if not s.isEmpty()]
        for sc in reversed(chips[:3]):
            w = small.horizontalAdvance(sc) + 14
            cr = QRectF(x_right - w, r.center().y() - 10, w, 20)
            fill = QColor(255, 255, 255, 40) if sel and T["dark"] else QColor(T["chip"])
            _rounded(p, cr, 4, fill=fill)
            p.setPen(QColor(T["seltext"] if sel else T["dim"]))
            p.drawText(cr, Qt.AlignCenter, sc)
            x_right -= w + 6
        label = act.text().replace("&", "")
        p.setPen(QColor(T["seltext"] if sel else (T["text"] if enabled else T["dim"])))
        tr = QRect(r.x() + 40, r.y(), x_right - r.x() - 44, r.height())
        p.drawText(tr, Qt.AlignVCenter, fm.elidedText(label, Qt.ElideRight, tr.width()))
        if act.menu() is not None:
            ui_icon("chev-right", T["dim"]).paint(p, QRect(r.right() - 24, r.center().y() - 8, 16, 16))
        p.restore()
