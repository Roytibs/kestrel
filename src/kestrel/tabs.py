"""Kestrel — a pane: tab bar of folder views, tab drag and drop, closed-tab memory."""
from __future__ import annotations

import os

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QMimeData, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtCore import QPointF
from PySide6.QtGui import QAction, QCursor, QDrag, QIcon, QMouseEvent
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QMenu, QSizePolicy, QStackedWidget,
                               QTabBar, QVBoxLayout, QWidget)

from .core import HOME, readable_folder
from .i18n import tr
from .look import T, icon_for, ui_icon
from .folderview import FolderView
from .widgets import tool_button

if TYPE_CHECKING:
    from .app import MainWindow


# --------------------------------------------------------------------------
# Panneau d'onglets (un « pane »)
# --------------------------------------------------------------------------
TAB_MIME = "application/x-kestrel-tab"
# set by a drop handled in this process, so the source tells a local move from one into
# another Kestrel process (separate windows are separate processes)
TAB_DROP = {"local": False}


def tab_payload(win, pane_index: int, tab: int, path: str) -> bytes:
    """The dragged tab: process, window, pane, index and folder (for another process)."""
    import json
    return json.dumps({"pid": os.getpid(), "win": id(win), "pane": pane_index,
                       "tab": tab, "path": path}).encode()


def read_tab_payload(data) -> dict | None:
    import json
    try:
        d = json.loads(bytes(data).decode())
        return d if isinstance(d, dict) and "pane" in d else None
    except (ValueError, UnicodeDecodeError):
        return None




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
        self.plus = tool_button("plus", tr("Nouvel onglet"),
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
        # tabs restored in a hidden pane, built on first use rather than at start
        self._pending = None

    def defer_tabs(self, tabs, current: int):
        """Restore tabs later: [(path, history or None, locked)], and the current index.
        A hidden second pane costs nothing at start; any use of its tabs builds them."""
        self._pending = (list(tabs), current)

    def _build_pending(self):
        """Build the deferred tabs, once."""
        if self._pending is None:
            return
        tabs, current = self._pending
        self._pending = None
        for path, history, locked in tabs:
            v = self.new_tab(path, focus=False, history=history)
            if locked:
                v.set_locked(True)
        self.setCurrentIndex(min(current, self.count() - 1))

    def tab_states(self):
        """[(path, locked, history, hpos)] per tab and the current index, for the session,
        without building deferred tabs."""
        if self._pending is not None:
            tabs, current = self._pending
            return [(p, locked, list(h[0]) if h else [], h[1] if h else -1)
                    for p, h, locked in tabs], current
        return [(v.current, v.locked, v.history, v.hpos) for v in self.views()], self.currentIndex()

    def _relayout(self):
        """Force the header layout to recompute the tab bar size."""
        self.bar.updateGeometry()
        self.header.layout().invalidate()
        self.header.layout().activate()

    def showEvent(self, ev):
        """Build deferred tabs and relayout the header once shown."""
        self._build_pending()
        super().showEvent(ev)
        QTimer.singleShot(0, self._relayout)

    # API de type QTabWidget
    def count(self):
        """Return the number of tabs."""
        self._build_pending()
        return self.bar.count()

    def widget(self, i) -> FolderView:
        """Return the FolderView of tab i."""
        self._build_pending()
        return self.stack.widget(i)

    def current_view(self) -> FolderView | None:
        """Return the current tab's FolderView."""
        self._build_pending()
        return self.stack.currentWidget()

    currentWidget = current_view

    def currentIndex(self):
        """Return the current tab index."""
        self._build_pending()
        return self.bar.currentIndex()

    def setCurrentIndex(self, i):
        """Make tab i current."""
        self._build_pending()
        self.bar.setCurrentIndex(i)

    def indexOf(self, w):
        """Return the tab index of a FolderView."""
        self._build_pending()
        return self.stack.indexOf(w)

    def tabBar(self):
        """Return the tab bar."""
        self._build_pending()
        return self.bar

    def views(self) -> list[FolderView]:
        """Return all FolderViews, in tab order."""
        self._build_pending()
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
        """Open a new tab on path, optionally restoring its history, and wire its signals.
        A missing or unreadable folder gives way to its nearest readable parent: a tab on no
        folder would make New folder, Paste… act on the process's working directory."""
        self._build_pending()   # deferred tabs first, in their order
        path = readable_folder(path)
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
        v.restoreRequested.connect(self.win.restore_trash)
        v.emptyTrashRequested.connect(self.win.empty_trash)
        v.networkRequested.connect(lambda url, v=v: self.win.open_network(url, view=v))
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
                v.toast(tr("Onglet verrouillé — déverrouillez-le pour le fermer"))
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
            v.toast(tr("Onglet verrouillé — déverrouillez-le pour le fermer"))
            return False
        if self.count() <= 1:
            if self is self.win.panes[1] and self.isVisible():
                self.win.acts["split"].setChecked(False)
                self.win.toggle_split(False)
                return False
            right = self.win.panes[1]
            if self is self.win.panes[0] and right.isVisible():
                # last tab of the left pane: the right pane's tabs take its place and the
                # split closes (mirror of closing the right pane's last tab)
                for rv in list(right.views()):
                    nv = self.new_tab(rv.current, focus=rv is right.current_view(), history=(rv.history, rv.hpos))
                    if rv.locked:
                        nv.set_locked(True)
                for rv in list(right.views())[:-1]:
                    right.close_tab(right.indexOf(rv), force=True)
                self.win.acts["split"].setChecked(False)
                self.win.toggle_split(False)
                return self.close_tab(self.indexOf(v), force=force)
            return False
        if not force:   # forced closes are tab moves: nothing to reopen
            self.win.remember_closed(v)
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
            if sc:   # shown only: the window's action of that key does the work
                a.setShortcut(self.win.acts[sc].shortcut())
                a.setShortcutContext(Qt.WidgetShortcut)
            a.setEnabled(enabled)
            a.triggered.connect(slot)
            m.addAction(a)
            return a
        act("arrow-left", tr("Décaler l'onglet à gauche"), lambda: (self.bar.setCurrentIndex(i), self.move_tab(-1)),
            "tableft", i > 0)
        act("arrow-right", tr("Décaler l'onglet à droite"), lambda: (self.bar.setCurrentIndex(i), self.move_tab(1)),
            "tabright", i < self.count() - 1)
        m.addSeparator()
        act("window", tr("Ouvrir dans une nouvelle fenêtre"), lambda: self.win.open_in_window(v.current))
        act("tab", tr("Dupliquer l'onglet"), lambda: self.new_tab(v.current, history=(v.history, v.hpos)))
        act("panel-right", tr("Déplacer vers l'autre panneau"), lambda: self.win.move_tab_to_pane(self, i, None))
        act("lock-open" if v.locked else "lock", tr("Déverrouiller l'onglet") if v.locked else tr("Verrouiller l'onglet"),
            lambda: v.set_locked(not v.locked))
        m.addSeparator()
        act("close", tr("Fermer l'onglet"), lambda: self.user_close_tab(i), "closetab", not v.locked)
        act(None, tr("Fermer les autres onglets"), lambda: self.close_others(i))
        act(None, tr("Fermer les onglets à droite"), lambda: self.close_right(i), None, i < self.count() - 1)
        act(None, tr("Fermer tous les onglets"), self.close_all, "closealltabs")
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
        v = self.widget(i)
        md.setData(TAB_MIME, tab_payload(self.win, self.pane_index, i, v.current if v else ""))
        drag.setMimeData(md)
        r = self.bar.tabRect(i)
        if r.isValid():
            drag.setPixmap(self.bar.grab(r))
            drag.setHotSpot(QPoint(r.width() // 2, r.height() // 2))
        TAB_DROP["local"] = False
        result = drag.exec(Qt.MoveAction)
        self.win.drop_overlay.hide()
        # taken by a Kestrel window of another process (it opened the folder): the tab moved
        if result == Qt.MoveAction and not TAB_DROP["local"] and v is not None and self.indexOf(v) >= 0:
            if self.count() > 1:
                self.close_tab(self.indexOf(v), force=True)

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
