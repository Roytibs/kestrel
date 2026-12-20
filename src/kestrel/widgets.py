"""Kestrel — small shared widgets: tool buttons, separators, the column header with bars,
the filling column, window corners and controls, the drop overlay."""
from __future__ import annotations

import re
import shutil
import subprocess

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, QUrl
from PySide6.QtCore import QRectF
from PySide6.QtGui import (QKeySequence, QAbstractFileIconProvider, QColor, QDesktopServices, QPainter,
                           QPainterPath, QPen, QRegion)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QHeaderView, QMainWindow, QToolButton, QWidget

from .core import clean_env
from .i18n import tr
from .look import T, ui_icon


_EMPTY_ICONS = None  # fournisseur d'icônes vide : on dessine nos propres icônes



def empty_icons():
    """Return the shared empty icon provider (Kestrel draws its own icons)."""
    global _EMPTY_ICONS
    if _EMPTY_ICONS is None:
        _EMPTY_ICONS = QAbstractFileIconProvider()
    return _EMPTY_ICONS



def _system_open(path: str):
    """Last resort: let the desktop choose (xdg-open), with a clean environment."""
    if shutil.which("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", path], env=clean_env(), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))



def shortcut_text(act) -> str:
    """An action's first shortcut as shown to the user ("" if none)."""
    return seq_text(act.shortcut() if act is not None else None)


def seq_text(seq) -> str:
    """A key sequence as shown to the user, with the keys' names in the interface language
    ("Maj+Suppr" in French; "Ctrl++" and "Ctrl+;" kept whole)."""
    if seq is None or seq.isEmpty():
        return ""
    out = []
    for i in range(seq.count()):
        t = QKeySequence(seq[i]).toString(QKeySequence.PortableText)
        out.append("+".join(_KEY_NAMES.get(x, x) for x in re.split(r"\+(?=.)", t)))
    return ", ".join(out)


_KEY_NAMES = {"Left": "←", "Right": "→", "Up": "↑", "Down": "↓", "Shift": tr("Maj"), "Space": tr("Espace"),
              "Del": tr("Suppr"), "Ins": tr("Inser"), "Return": tr("Entrée"), "Enter": tr("Entrée"),
              "Esc": tr("Échap"), "Backspace": tr("Retour arrière"), "PgUp": tr("Page préc."),
              "PgDown": tr("Page suiv."), "Home": tr("Début"), "End": tr("Fin")}


class _ShortcutTip(QObject):
    """Completes a button's tooltip with its action's current shortcut, when it is shown (the
    shortcuts can be changed at any time)."""

    def __init__(self, parent, base: str, key: str):
        super().__init__(parent)
        self.base, self.key = base, key

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.ToolTip:
            acts = getattr(obj.window(), "acts", None) or {}
            k = shortcut_text(acts.get(self.key))
            obj.setToolTip(f"{self.base} ({k})" if k else self.base)
        return False


def tool_button(icon_name: str, tip: str, slot=None, size: int = 18, action: str = "") -> QToolButton:
    """Build a flat toolbar button with an icon, tooltip and optional click slot. With action
    (an action key), the tooltip shows that action's current shortcut."""
    b = QToolButton()
    b.setIcon(ui_icon(icon_name))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    if action:
        b.installEventFilter(_ShortcutTip(b, tip, action))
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



class WindowCorners(QWidget):
    """Rounds the corners of the frameless window and draws its 1-pixel border.

    The window is translucent and this widget sits above everything else, covering only the
    four corner squares and 1-pixel strips along the edges (via a mask, so ordinary repaints
    elsewhere never reach it). In the corners it clears the pixels outside the rounded inner
    outline, then fills the border as an anti-aliased ring one device pixel wide: filling (rather
    than stroking a path half a logical pixel in) puts exact partial transparency on the outer
    edge at any scale (1.3 included). Children keep painting plain rectangles; when one repaints
    under the overlay, Qt repaints the overlay on top of it."""
    RADIUS = 10

    def __init__(self, win: QMainWindow):
        """Create the overlay over win; it ignores the mouse and never takes focus."""
        super().__init__(win)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)

    def fit(self):
        """Cover the window, mask to the corners and edges and stay on top (call on resize and show)."""
        win = self.parentWidget()
        self.setGeometry(win.rect())
        s = self.RADIUS + 1
        w, h = self.width(), self.height()
        region = QRegion()
        for x, y in ((0, 0), (w - s, 0), (0, h - s), (w - s, h - s)):
            region += QRegion(x, y, s, s)
        for r in ((0, 0, w, 1), (0, h - 1, w, 1), (0, 0, 1, h), (w - 1, 0, 1, h)):
            region += QRegion(*r)
        self.setMask(region)
        self.raise_()

    def paintEvent(self, ev):
        """Clear outside the rounded shape and fill the border ring."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bw = 1 / max(1.0, self.devicePixelRatioF())   # one device pixel
        full = QRectF(self.rect())
        outer = QPainterPath()
        outer.addRoundedRect(full, self.RADIUS, self.RADIUS)
        inner = QPainterPath()
        inner.addRoundedRect(full.adjusted(bw, bw, -bw, -bw), self.RADIUS - bw, self.RADIUS - bw)
        everything = QPainterPath()
        everything.addRect(full)
        # clear the ring's place too, so its outer edge gets exactly its own coverage as alpha
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillPath(everything.subtracted(inner), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.fillPath(outer.subtracted(inner), QColor(T["border"]))


class WindowControls(QWidget):
    """Minimize / maximize / close buttons for the integrated (frameless) title bar."""
    def __init__(self, win: QMainWindow):
        """Build the three window buttons."""
        super().__init__()
        self.win = win
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.b_min = tool_button("min", tr("Réduire"), win.showMinimized, 16)
        self.b_max = tool_button("max", tr("Agrandir"), self.toggle_max, 16)
        self.b_close = tool_button("close", tr("Fermer"), win.close, 16)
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
        self.b_max.setToolTip(tr("Restaurer") if m else tr("Agrandir"))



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
