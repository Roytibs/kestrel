"""Kestrel — a fast file manager for Linux.

Inspired by the ergonomics of File Pilot (tabbed title bar, split view,
instant "Go to", command palette, batch rename, preview), but written
from scratch in Python + Qt."""
from __future__ import annotations

import json
import os
import sys

from PySide6.QtCore import (QEvent, QLibraryInfo, QLocale, QPoint, QSettings, QStandardPaths, Qt,
                            QTimer, QTranslator)
from PySide6.QtCore import QByteArray, QRect
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QIcon, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QMainWindow, QMessageBox, QScrollBar,
                               QSplitter, QVBoxLayout, QWidget)

from . import devices, fm1, instance, portal, qtcache, roles
from .core import (APP_NAME, APP_VERSION, HOME, appimage_gone, FileIndex, install, is_installed,
                   pretty_path, uninstall)
from . import i18n, look
from .i18n import tr
from . import shortcuts
from .filemenu import FileMenuMixin
from .fileactions import FileActionsMixin
from .desktop import DesktopMixin
from .look import T, ActionDelegate, SidebarDelegate, services, ui_icon  # noqa: F401  (delegates: tests)
from .folderview import FolderView
from .pickers import ActionPopup, CommandPalette, GoToPicker
from .sidebar import Sidebar
from .tabs import Pane, TAB_DROP, TAB_MIME, read_tab_payload
from .widgets import DropOverlay, WindowControls, WindowCorners, empty_icons, shortcut_text, tool_button
from .folderproxy import FolderProxy  # noqa: F401  (reached through kestrel.app by the tests)


# --------------------------------------------------------------------------
# Fenêtre principale
# --------------------------------------------------------------------------
class MainWindow(FileMenuMixin, FileActionsMixin, DesktopMixin, QMainWindow):
    """Main window: frameless by default, with the sidebar, two tab panes (split view),
    the inspector (preview), the "Go to" picker, the command palette, all actions and file operations."""
    EDGE = 6

    def __init__(self, start_paths: list[str], no_session: bool = False):
        """Build the window layout, restore the session (tabs, split, panels, geometry) and start indexing."""
        super().__init__()
        self.settings = QSettings(APP_NAME, APP_NAME)
        self.no_session = no_session
        # opened on given folders (double-click on the desktop, xdg-open…): the user's saved tabs
        # are not replaced by these when the window closes
        self.keep_saved_tabs = bool(start_paths)
        self.native_frame = self.settings.value("nativeFrame", False, bool)
        if not self.native_frame:
            self.setWindowFlag(Qt.FramelessWindowHint, True)
            # translucent so WindowCorners can cut rounded corners out of the window
            self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QApplication.windowIcon())
        self.resize(1360, 820)
        self.setMinimumSize(640, 400)
        self.closed_tabs: list[tuple[str, list[str], int]] = []   # (folder, history, position)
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
        QTimer.singleShot(8000, self._refresh_kdeconnect)   # device list for the Share menu; not at startup (starting a process stalls the UI)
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
        self.b_expand = tool_button("sidebar", tr("Afficher la barre latérale"),
                                    lambda: self.toggle_sidebar(True), 17, action="sidebar")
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
        self._preview = None   # the inspector: built when first shown (see preview)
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
        self.main_split.setSizes([230, 840])
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.main_split)

        self.goto = GoToPicker(self)
        self.palette_ = CommandPalette(self)
        self._build_actions()

        saved0 = start_paths or self.settings.value("tabs0", [], list) or []
        saved1 = self.settings.value("tabs1", [], list) or []
        # each tab's lock and back/forward history, saved in the same order ("tabState0/1")
        states = {}
        for key, saved in (("tabState0", saved0), ("tabState1", saved1)):
            st = []
            if not start_paths and not no_session:
                try:
                    st = json.loads(self.settings.value(key, "[]", str) or "[]")
                except ValueError:
                    st = []
            if not (isinstance(st, list) and len(st) == len(saved)):
                st = [{}] * len(saved)
            states[key] = [(t, s if isinstance(s, dict) else {}) for t, s in zip(saved, st) if os.path.isdir(t)]
        tabs0 = [t for t, _ in states["tabState0"]] or [HOME]
        tabs1 = [t for t, _ in states["tabState1"]] or [tabs0[0]]

        def kept_index(saved, key):
            """The saved current tab's index among the tabs whose folder still exists."""
            cur = self.settings.value(key, 0, int)
            return sum(1 for t in saved[:cur] if os.path.isdir(t))
        if no_session:
            tabs1 = tabs0[:1]
        split = self.settings.value("split", False, bool) and not no_session
        for pane, tabs, key in ((self.panes[0], tabs0, "tabState0"), (self.panes[1], tabs1, "tabState1")):
            kept = states[key] if [t for t, _ in states[key]] == tabs else [(t, {}) for t in tabs]
            restore = []
            for t, st in kept:
                hist = [h for h in st.get("history", []) if isinstance(h, str)]
                hpos = st.get("hpos", -1)
                ok = hist and isinstance(hpos, int) and 0 <= hpos < len(hist) and hist[hpos] == t
                restore.append((t, (hist, hpos) if ok else None, st.get("locked") is True))
            current = (len(tabs) - 1 if start_paths and pane is self.panes[0] else
                       min(kept_index(saved0 if pane is self.panes[0] else saved1,
                                      "cur0" if pane is self.panes[0] else "cur1"), len(tabs) - 1))
            pane.defer_tabs(restore, current)
            if pane is self.panes[0] or split:
                pane._build_pending()   # the hidden second pane: built when first used
        self.panes[1].setVisible(split)
        self.acts["split"].setChecked(split)
        if self.settings.value("preview", False, bool):
            self.preview.setVisible(True)
        self.acts["preview"].setChecked(self.preview_shown())
        side = self.settings.value("sidebar", True, bool)
        self.sidebar.setVisible(side)
        self.b_expand.setVisible(not side)
        geo = self.settings.value("geometry")
        if isinstance(geo, (QByteArray, bytes)):   # anything else: a hand-edited value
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
        if self._preview is not None and self._preview.isVisibleTo(self) and self.inspector_pos == "right":
            target = self.preview.right_slot
        elif self.panes[1].isVisibleTo(self) and self.panes_split.orientation() == Qt.Horizontal:
            target = self.panes[1].right_slot
        else:
            target = self.panes[0].right_slot
        target.addWidget(self.controls)
        self.controls.show()

    def changeEvent(self, ev):
        """Sync window buttons and frame styling on maximize/restore; on activation, take the
        theme another Kestrel window (another process) may have switched to."""
        if ev.type() == QEvent.ActivationChange and self.isActiveWindow():
            MainWindow._last_active = self   # the window folders opened from outside go to
            self.settings.sync()
            dark = self.settings.value("dark", True, bool)
            if bool(look.T.get("dark")) != dark:
                self.set_theme(dark)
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
            return "right", QRect(r.width() // 2, 0, r.width() - r.width() // 2, r.height()), tr("Scinder à droite")
        if p.y() > r.height() * 0.72:
            return "bottom", QRect(0, r.height() // 2, r.width(), r.height() - r.height() // 2), tr("Scinder en bas")
        for pane in self.panes:
            if pane.isVisible():
                g = QRect(pane.mapTo(host, QPoint(0, 0)), pane.size())
                if g.contains(p):
                    return ("pane", pane), g, tr("Déplacer ici")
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
            info = read_tab_payload(md.data(TAB_MIME))
            zone = self._drop_zone
            if info is None or zone is None:
                ev.ignore()
                return True
            src_win = None
            if info["pid"] == os.getpid():
                src_win = next((w for w in QApplication.topLevelWidgets()
                                if isinstance(w, MainWindow) and id(w) == info["win"]), None)
            if src_win is None or src_win is not self:
                self._take_foreign_tab(src_win, info, zone)
                ev.setDropAction(Qt.MoveAction)
                ev.accept()
                return True
            TAB_DROP["local"] = True
            src_pane, i = info["pane"], info["tab"]
            src = self.panes[src_pane]
            if zone in ("right", "bottom"):
                self.split_to(Qt.Horizontal if zone == "right" else Qt.Vertical, move_from=(src, i))
            elif isinstance(zone, tuple) and zone[1] is not src:
                self.move_tab_to_pane(src, i, zone[1])
            ev.acceptProposedAction()
            return True
        return False

    def _take_foreign_tab(self, src_win, info: dict, zone):
        """A tab dropped from another Kestrel window: open its folder here (in the pane or the
        split it was dropped on). From this process the source tab is closed here; from
        another process the source closes it when the drop reports a move."""
        path = info.get("path") or ""
        if not os.path.isdir(path):
            return
        placeholder = []
        if zone in ("right", "bottom"):
            newly = not self.panes[1].isVisible()
            old = self.panes[1].views()
            self.split_to(Qt.Horizontal if zone == "right" else Qt.Vertical)
            dst = self.panes[1]
            # as for a local drop: the split's default tab gives way to the dropped one
            placeholder = self.panes[1].views() if newly and not old else (old if newly else [])
        else:
            dst = zone[1] if isinstance(zone, tuple) else self.active_pane
        dst.new_tab(path, focus=True)
        for ov in placeholder:
            dst.close_tab(dst.indexOf(ov), force=True)
        self.set_active_pane(dst)
        if src_win is not None:   # same process, other window
            TAB_DROP["local"] = True
            src = src_win.panes[info["pane"]]
            if 0 <= info["tab"] < src.count() and src.count() > 1:
                src.close_tab(info["tab"], force=True)
        self.activateWindow()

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
        elif src is self.panes[1] and src.isVisible():
            # its only tab left: the split closes, as when that tab is closed
            self.acts["split"].setChecked(False)
            self.toggle_split(False)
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

    # ----- inspecteur
    @property
    def preview(self):
        """The inspector, built on first use: hidden, it costs nothing at start (its module
        and its widgets)."""
        if self._preview is None:
            from .inspector import Inspector
            self._preview = Inspector(self)
            self._preview.setVisible(False)
            self._preview.positionToggled.connect(self.toggle_inspector_pos)
            self._place_inspector()
            if self.inspector_pos != "bottom":
                side, center = self.main_split.sizes()[:2]
                self.main_split.setSizes([side, max(200, center - 320), 320])
        return self._preview

    def preview_shown(self) -> bool:
        """Whether the inspector is on (as set: also before the window is first shown)."""
        return self._preview is not None and self._preview.isVisibleTo(self)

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

        self.default_shortcuts: dict[str, list[QKeySequence]] = {}

        def add(key, text, shortcut, slot, icon=None, checkable=False):
            a = QAction(text, self)
            seqs = [QKeySequence(s) for s in (shortcut if isinstance(shortcut, list) else [shortcut])] if shortcut else []
            self.default_shortcuts[key] = seqs
            a.setShortcuts(seqs)
            a.setShortcutContext(Qt.WindowShortcut)   # any action may get a shortcut later
            if icon:
                a.setIcon(ui_icon(icon))
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            self.addAction(a)
            self.acts[key] = a
            return a
        V = lambda: self.view()  # noqa: E731
        add("goto", tr("Aller à…"), ["Ctrl+P", "Ctrl+G"], self.goto.popup, "search")
        add("palette", tr("Palette de commandes…"), "Ctrl+Shift+P", self.palette_.popup, "palette")
        add("newtab", tr("Nouvel onglet"), "Ctrl+T", lambda: self.active_pane.new_tab(V().current), "tab")
        add("closetab", tr("Fermer l'onglet"), "Ctrl+W", lambda: self.active_pane.user_close_tab(self.active_pane.currentIndex()), "close")
        add("reopen", tr("Rouvrir l'onglet fermé"), "Ctrl+Shift+T", self.reopen_tab, "refresh")
        add("nexttab", tr("Onglet suivant"), "Ctrl+Tab", lambda: self._cycle_tab(1))
        add("prevtab", tr("Onglet précédent"), "Ctrl+Shift+Tab", lambda: self._cycle_tab(-1))
        add("split", tr("Vue scindée"), "Ctrl+\\", self.toggle_split, "split", checkable=True)
        add("splitright", tr("Scinder à droite"), "Ctrl+Shift+S", lambda: self.split_to(Qt.Horizontal), "panel-right")
        add("splitbottom", tr("Scinder en bas"), "Ctrl+S", lambda: self.split_to(Qt.Vertical), "panel-bottom")
        add("tableft", tr("Décaler l'onglet à gauche"), "Ctrl+Shift+PgUp", lambda: self.active_pane.move_tab(-1), "arrow-left")
        add("tabright", tr("Décaler l'onglet à droite"), "Ctrl+Shift+PgDown", lambda: self.active_pane.move_tab(1), "arrow-right")
        add("closealltabs", tr("Fermer tous les onglets"), "Ctrl+Shift+W", lambda: self.active_pane.close_all())
        add("locktab", tr("Verrouiller l'onglet"), None, lambda: V().set_locked(not V().locked), "lock", checkable=True)
        add("newwindow", tr("Ouvrir dans une nouvelle fenêtre"), "Ctrl+N", lambda: self.open_in_window(V().current), "window")
        add("inspectorpos", tr("Inspecteur à droite / en bas"), None, self.toggle_inspector_pos, "panel-bottom")
        add("recursive", tr("Filtrer dans les sous-dossiers"), "Ctrl+Shift+F", self.recursive_filter, "subfolders",
            checkable=True)
        add("content_search", tr("Chercher dans le contenu des fichiers"), "Ctrl+Alt+F", self.content_filter,
            "text-search", checkable=True)
        add("mixed", tr("Mélanger dossiers et fichiers"), None, lambda: V()._toggle_mixed(), "list", checkable=True)
        add("listmode", tr("Affichage liste"), "Ctrl+3", lambda: self.set_mode(2), "list", checkable=True)
        add("treemode", tr("Affichage arbre"), "Ctrl+4", lambda: self.set_mode(1), "subfolders", checkable=True)
        add("otherpane", tr("Passer à l'autre panneau"), "F6", self.switch_pane)
        add("preview", tr("Inspecteur"), ["Space", "F3"], self.toggle_preview, "eye", checkable=True)
        add("sidebar", tr("Barre latérale"), "Ctrl+B", lambda: self.toggle_sidebar(not self.sidebar.isVisible()), "sidebar",
            checkable=True)
        add("back", tr("Précédent"), "Alt+Left", lambda: V().back(), "back")
        add("forward", tr("Suivant"), "Alt+Right", lambda: V().forward(), "forward")
        add("up", tr("Dossier parent"), ["Alt+Up", "Backspace"], lambda: V().up(), "up")
        add("home", tr("Dossier personnel"), "Alt+Home", lambda: V().navigate(HOME), "home")
        add("address", tr("Modifier le chemin"), ["Ctrl+L", "Alt+D"], lambda: V().pathbar.start_edit(), "rename")
        add("filter", tr("Filtrer le dossier"), "Ctrl+F", lambda: V().filter.setFocus(), "search")
        add("refresh", tr("Actualiser"), "F5", lambda: V().refresh(), "refresh")
        add("open", tr("Ouvrir"), None, lambda: V().open_selected(), "open")
        add("opentab", tr("Ouvrir dans un nouvel onglet"), None, self.open_in_tab, "tab")
        add("openwith", tr("Ouvrir avec…"), None, self.open_with, "open")
        add("rename", tr("Renommer"), "F2", self.rename, "rename")
        add("batch", tr("Renommage par lot…"), "Ctrl+Shift+R", self.batch_rename, "batch")
        add("copy", tr("Copier"), "Ctrl+C", lambda: self.clip_set(False), "copy")
        add("cut", tr("Couper"), "Ctrl+X", lambda: self.clip_set(True), "cut")
        add("paste", tr("Coller"), "Ctrl+V", self.paste, "paste")
        add("dup", tr("Dupliquer"), "Ctrl+Shift+D", self.duplicate, "copy")
        add("copyto", tr("Copier vers l'autre panneau"), "F7", lambda: self.to_other(False), "copy")
        add("moveto", tr("Déplacer vers l'autre panneau"), "F8", lambda: self.to_other(True), "forward")
        add("copypath", tr("Copier le chemin"), "Ctrl+Shift+C", self.copy_path, "link")
        add("trash", tr("Mettre à la corbeille"), "Delete", self.trash, "trash")
        add("delete", tr("Supprimer définitivement"), "Shift+Delete", self.delete_perm, "trash")
        add("restore", tr("Restaurer"), None, lambda: self.restore_trash(), "undo")
        add("emptytrash", tr("Vider la corbeille"), None, lambda: self.empty_trash(), "trash")
        add("newfolder", tr("Nouveau dossier"), "Ctrl+Shift+N", self.new_folder, "folder-plus")
        add("newfile", tr("Nouveau fichier"), "Ctrl+Alt+N", self.new_file, "file-plus")
        add("selectall", tr("Tout sélectionner"), "Ctrl+A", lambda: V().view().selectAll(), "check")
        add("hidden", tr("Afficher les fichiers cachés"), "Ctrl+H", self.toggle_hidden, "eye", checkable=True)
        add("previews", tr("Afficher les aperçus"), "F12", self.toggle_previews, "image", checkable=True)
        add("details", tr("Affichage détails"), "Ctrl+1", lambda: self.set_mode(0), "list", checkable=True)
        add("icons", tr("Affichage vignettes"), "Ctrl+2", lambda: self.set_mode(3), "grid", checkable=True)
        add("zoomin", tr("Agrandir l'affichage"), "Ctrl+=", lambda: V().step_level(1))
        add("zoomout", tr("Réduire l'affichage"), "Ctrl+-", lambda: V().step_level(-1))
        add("bookmark", tr("Ajouter / retirer des favoris"), "Ctrl+D", lambda: self.toggle_bookmark(V().current), "bookmark")
        add("terminal", tr("Ouvrir un terminal ici"), "Ctrl+Alt+T", self.terminal, "terminal")
        add("props", tr("Propriétés"), "Alt+Return", self.properties, "info")
        add("reindex", tr("Reconstruire l'index « Aller à »"), None, self.reindex, "refresh")
        add("theme", tr("Basculer thème clair / sombre"), None, self.toggle_theme, "theme")
        add("nativeframe", tr("Utiliser la barre de titre du système"), None, self.toggle_native_frame, checkable=True)
        add("gpurender", tr("Rendu par la carte graphique (expérimental)"), None, self.toggle_gpu, checkable=True)
        add("scrolldebug", tr("Diagnostic du défilement"), "Ctrl+Shift+F12", self.toggle_scroll_debug, checkable=True)
        add("smoothscroll", tr("Défilement animé"), None, self.toggle_smooth_scroll, checkable=True)
        self._scroll_groups = {}
        for key, choices in (("scrollSpeed", (("slow", tr("Vitesse : lente")), ("normal", tr("Vitesse : normale")),
                                              ("fast", tr("Vitesse : rapide")))),
                             ("scrollAnim", (("short", tr("Animation : courte")), ("normal", tr("Animation : normale")),
                                             ("long", tr("Animation : longue (moins de flou)"))))):
            grp = QActionGroup(self)
            grp.setExclusive(True)
            for val, label in choices:
                act = add(f"{key}_{val}", label, None, lambda on, k=key, v=val: on and self.set_scroll(k, v),
                          checkable=True)
                grp.addAction(act)
            self._scroll_groups[key] = grp
        add("install", tr("Installer / intégrer au système…"), None, lambda: self.offer_install(force=True), "download")
        add("uninstall", tr("Désinstaller Kestrel"), None, self.do_uninstall, "trash")
        add("shortcuts", tr("Raccourcis clavier…"), None, self.edit_shortcuts, "keyboard")
        add("options", tr("Options…"), "Ctrl+,", self.show_options, "settings")
        add("about", tr("À propos de Kestrel"), None, self.about, "info")
        add("quit", tr("Quitter"), "Ctrl+Q", self.close, "power")
        shortcuts.apply(self.acts, self.default_shortcuts, self.settings)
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

    def sync_action_states(self):
        """Tick the actions that show a state (view mode, panels, the current tab's lock, sort,
        filters) to match it; called before any menu or the palette shows them."""
        a, v = self.acts, self.view()
        mode = v.mode_of(v.level)
        states = {"details": mode == 0, "treemode": mode == 1, "listmode": mode == 2, "icons": mode == 3,
                  "mixed": v.proxy.mixed, "sidebar": self.sidebar.isVisible(), "locktab": v.locked,
                  "preview": self.preview_shown(), "recursive": v.b_rec.isChecked(),
                  "content_search": v.b_content.isChecked(), "previews": look.PREVIEWS["on"],
                  "hidden": self.settings.value("showHidden", False, bool)}
        for key, on in states.items():
            if key in a and a[key].isChecked() != on:
                a[key].blockSignals(True)
                a[key].setChecked(on)
                a[key].blockSignals(False)

    def show_main_menu(self, button):
        """Show the main menu (the … button) under button: a short list of the everyday
        commands (the settings are in Options, every command in the palette), in the same
        searchable popup as the context menu so its on/off actions show their switch."""
        a = self.acts
        pop = ActionPopup(self)
        pop.setAttribute(Qt.WA_DeleteOnClose)
        pop.set_actions([a[k] if k else None for k in
                         ("newtab", "newwindow", "reopen", None, "goto", "palette", None,
                          "split", "preview", "sidebar", None, "options", None, "about", "quit")])
        width = 340
        pop.show_at(button.mapToGlobal(QPoint(button.width() - width, button.height())), width)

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

    def content_filter(self):
        """Toggle the search in file contents of the current view and focus it."""
        v = self.view()
        v.b_content.setChecked(not v.b_content.isChecked())
        v.filter.setFocus()

    def show_options(self, page: str = ""):
        """Open the Options window (one per main window), optionally on a category."""
        from .options import OptionsDialog
        dlg = getattr(self, "_options", None)
        if dlg is None:
            dlg = self._options = OptionsDialog(self)
            dlg.finished.connect(lambda *_: setattr(self, "_options", None))
            dlg.setAttribute(Qt.WA_DeleteOnClose)
        if page:
            dlg.open_page(page)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def edit_shortcuts(self):
        """Open the keyboard shortcuts editor."""
        shortcuts.ShortcutsDialog(self, self.acts, self.default_shortcuts, self.settings).exec()

    def recursive_filter(self):
        """Toggle the recursive filter of the current view and focus it."""
        v = self.view()
        v.b_rec.setChecked(not v.b_rec.isChecked())
        v.filter.setFocus()

    def toggle_preview(self, on: bool):
        """Show or hide the inspector."""
        if on or self._preview is not None:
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

    CLOSED_TABS_MAX = 25

    def remember_closed(self, v: "FolderView"):
        """Remember a closed tab (folder and back/forward history) for Ctrl+Shift+T."""
        self.closed_tabs.append((v.current, list(v.history), v.hpos))
        del self.closed_tabs[:-self.CLOSED_TABS_MAX]

    def reopen_tab(self):
        """Reopen the last closed tab, with its back/forward history."""
        if self.closed_tabs:
            path, history, hpos = self.closed_tabs.pop()
            self.active_pane.new_tab(path, history=(history, hpos) if history else None)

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
        if self._preview is not None and self._preview.isVisible():
            # a search in contents: the text preview jumps to the searched text
            self.preview.find_text = v.filter.text().strip() if v._results_on and v.b_content.isChecked() else ""
            self.preview.find_line = v.current_line()
            self.preview.show_path(v.current_path() or v.current)

    def toast(self, msg):
        """Show a transient message in the current view."""
        self.view().toast(msg)

    # ----- favoris / barre latérale
    def toggle_bookmark(self, path: str):
        """Add or remove a folder from bookmarks."""
        if path in self.bookmarks:
            self.bookmarks.remove(path)
            self.toast(tr("Retiré des favoris : {path}", path=pretty_path(path)))
        else:
            self.bookmarks.append(path)
            self.toast(tr("Ajouté aux favoris : {path}", path=pretty_path(path)))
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
        """Set the view mode of every tab (0 details, 1 tree, 2 list, 3 icons)."""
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
        self.toast(tr("Aperçus affichés") if on else tr("Aperçus masqués"))

    def toggle_hidden(self, on):
        """Show or hide hidden files in all views."""
        self.settings.setValue("showHidden", on)
        for p in self.panes:
            for v in p.views():
                v.apply_hidden(on)


    KDECONNECT_TTL = 30.0   # seconds a device list stays fresh


    def reindex(self):
        """Rebuild the "Go to" file index."""
        self.index.ready = False
        self.index.start()
        self.toast(tr("Reconstruction de l'index…"))

    def toggle_theme(self):
        """Switch between the light and dark theme, at once."""
        self.set_theme(not self.settings.value("dark", True, bool))

    def set_theme(self, dark: bool):
        """Apply the light or dark theme now and remember it. Icons follow by themselves
        (look._ThemedEngine); colors kept by widgets or models are refreshed here."""
        self.settings.setValue("dark", dark)
        if bool(look.T.get("dark")) == dark:
            return
        apply_theme(QApplication.instance(), dark)
        for pane in self.panes:
            for v in pane.views():
                v.proxy._dim = None
                for view in (v.tree, v.listv, v.grid):
                    view.viewport().update()
        if self._preview is not None:
            self._preview.viewer.setBackgroundBrush(QColor(T["base"]))
        for w in QApplication.allWidgets():
            if hasattr(w, "retheme"):
                w.retheme()   # dialogs with colors set in code
            w.update()

    def toggle_scroll_debug(self, on):
        """Toggle scroll diagnostics shown as toasts."""
        look.SCROLL_DEBUG["on"] = on
        look.SCROLL_DEBUG["hook"] = (lambda msg: self.view().toast(msg, 15000)) if on else None
        self.toast(tr("Diagnostic activé : faites défiler avec la molette ou changez d'affichage") if on
                   else tr("Diagnostic du défilement désactivé"))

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
        QMessageBox.information(self, APP_NAME, tr(
            "Le rendu par la carte graphique sera activé au prochain démarrage de Kestrel.\n\n"
            "S'il pose problème, désactivez-le ici ou lancez Kestrel avec la variable QT_WIDGETS_RHI=0.")
            if on else tr(
            "Le rendu par la carte graphique sera désactivé au prochain démarrage de Kestrel.\n\n"
            "S'il pose problème, désactivez-le ici ou lancez Kestrel avec la variable QT_WIDGETS_RHI=0."))

    def toggle_native_frame(self, on):
        """Toggle the system title bar (applied on next start)."""
        self.settings.setValue("nativeFrame", on)
        QMessageBox.information(self, APP_NAME, tr("Le changement sera appliqué au prochain démarrage de Kestrel."))

    def about(self):
        """Show the About box with display and rendering information."""
        h = self.windowHandle()
        scr = h.screen() if h is not None else None
        plat = QApplication.platformName()
        hz = f"{scr.refreshRate():.0f} Hz" if scr is not None else "?"
        rhi = tr("carte graphique") if os.environ.get("QT_WIDGETS_RHI") == "1" else tr("processeur")
        display = "Wayland" if plat.startswith("wayland") else ("X11" if plat == "xcb" else plat)
        sys_line = tr("<p><small>Affichage : {display} · écran de la fenêtre : {screen} à {hz} · rendu : {render}"
                      "</small></p>", display=display, screen=scr.name() if scr else "?", hz=hz, render=rhi)
        QMessageBox.about(self, APP_NAME,
                          f"<h3>{APP_NAME} {APP_VERSION}</h3>" + sys_line +
                          tr("<p>Explorateur de fichiers rapide pour Linux, inspiré de l'ergonomie de File Pilot.</p>")
                          + "<p>" + " · ".join(f"<b>{shortcut_text(self.acts[k])}</b> {lbl}" for k, lbl in (
                              ("goto", tr("Aller à")), ("palette", tr("palette")), ("split", tr("vue scindée")),
                              ("preview", tr("inspecteur")), ("sidebar", tr("barre latérale")),
                              ("batch", tr("renommage par lot")), ("options", tr("options")))
                              if shortcut_text(self.acts[k]))
                          + tr(" · <b>Ctrl+molette</b> taille des vignettes · tapez pour filtrer.</p>"))

    def closeEvent(self, ev):
        """Save the session (tabs, panels, bookmarks, recents, geometry) on close. A file
        operation still running is cancelled first, if the user agrees (else the window stays)."""
        if self._workers:
            r = QMessageBox.question(self, APP_NAME, tr("Une opération sur des fichiers est en cours.\n\n"
                                        "L'annuler et quitter ?"), QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                ev.ignore()
                return
            self.stop_workers()
        s = self.settings
        if self.no_session:
            super().closeEvent(ev)
            return
        if not self.keep_saved_tabs:
            self._save_tabs(s)
        s.setValue("preview", self._preview is not None and self._preview.isVisible())
        s.setValue("sidebar", self.sidebar.isVisible())
        s.setValue("sideExpanded", self.sidebar.expanded_keys())
        s.setValue("bookmarks", self.bookmarks)
        s.setValue("recent", self.recent_dirs)
        s.setValue("geometry", self.saveGeometry())
        super().closeEvent(ev)

    def _save_tabs(self, s):
        """Save the tabs of both panes, with each one's lock and history, for the next start."""
        for i in (0, 1):
            tabs, current = self.panes[i].tab_states()   # a pane never shown stays unbuilt
            s.setValue(f"tabs{i}", [path for path, _, _, _ in tabs])
            s.setValue(f"tabState{i}", json.dumps([
                {"locked": locked, "history": history[-50:], "hpos": hpos - max(0, len(history) - 50)}
                for _, locked, history, hpos in tabs]))
            s.setValue(f"cur{i}", current)
        s.setValue("split", self.panes[1].isVisible())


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
        print(tr("Installé :"), install("--install-default" in sys.argv))
        if "--install-default" in sys.argv:
            # the D-Bus part (Firefox's "Show in folder"…) is set up at Kestrel's next start
            QSettings(APP_NAME, APP_NAME).setValue(fm1.SETTING, True)
        return
    if "--sync-roles" in sys.argv:
        # from the watch on the desktop's choice of file manager (kestrel-roles.path)
        from PySide6.QtCore import QCoreApplication
        core_app = QCoreApplication(sys.argv[:1])   # the D-Bus calls need one
        roles.apply(QSettings(APP_NAME, APP_NAME), *MainWindow.launch_command())
        del core_app
        return
    if "--uninstall" in sys.argv:
        settings = QSettings(APP_NAME, APP_NAME)
        if settings.value(fm1.SETTING, False, bool):
            # before the menu entry goes: Firefox's "Show in folder" and folders go back to the
            # previous file manager, not to a Kestrel that no longer exists
            fm1.set_default(False, *MainWindow.launch_command())
            settings.setValue(fm1.SETTING, False)
        if settings.value(portal.SETTING, False, bool) or portal.enabled():
            # the other applications' file dialogs go back to the desktop's
            if portal.set_enabled(False, *MainWindow.launch_command()):
                portal.restart_portal()
            settings.setValue(portal.SETTING, False)
        settings.sync()
        uninstall()
        print(tr("Kestrel désinstallé."))
        return
    if "--version" in sys.argv:
        print(APP_NAME, APP_VERSION)
        return
    if "--help" in sys.argv or "-h" in sys.argv:
        print(tr("{app} {version} — explorateur de fichiers\n\n"
                 "Usage : kestrel [DOSSIER…]   (dans la fenêtre Kestrel déjà ouverte, s'il y en a une)\n"
                 "  --new-window       ouvrir une nouvelle fenêtre\n"
                 "  --install          installer dans ~/.local (menu des applications + commande kestrel)\n"
                 "  --install-default  idem, et définir Kestrel comme explorateur par défaut\n"
                 "  --uninstall        désinstaller\n  --version", app=APP_NAME, version=APP_VERSION))
        return
    paths, files = [], []   # folders to open; files, shown selected in their folder
    for a in [a for a in sys.argv[1:] if not a.startswith("-")]:
        if a.startswith("file:"):   # file:///…, file://localhost/…, file:/…
            a = fm1.to_path(a) or a
        a = os.path.abspath(os.path.expanduser(a))
        if os.path.isdir(a):
            paths.append(a)
        elif os.path.lexists(a):
            files.append(a)
    dbus_started = "--dbus-service" in sys.argv
    if ((paths or files) and not dbus_started and "--portal" not in sys.argv
            and not any(f in sys.argv for f in instance.NEW_WINDOW_FLAGS)
            and instance.forward(paths, files)):
        return   # opened in the Kestrel window already there (instance.py)
    if "--portal" not in sys.argv:
        devices.prefetch()   # lsblk runs while Qt starts; the sidebar lists the drives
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
    if i18n.LANG == "fr":   # Qt's own texts (standard buttons, dialogs); English is Qt's default
        qt_tr = QTranslator(app)
        tdir = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
        if qt_tr.load(QLocale(), "qtbase", "_", tdir) or qt_tr.load("qtbase_fr", tdir):
            app.installTranslator(qt_tr)
    settings = QSettings(APP_NAME, APP_NAME)
    apply_theme(app, settings.value("dark", True, bool))
    look.init_special_dirs()
    services()
    if "--portal" in sys.argv:
        # started by the session bus: the file chooser for other applications (portal.py)
        try:
            from .chooser import run_portal
            code = run_portal(app)
        except Exception:
            # without its backend the portal gives no file dialog at all: hand the role back
            # to the desktop rather than leave every application without one
            portal.heal()
            raise
        sys.exit(code)
    dbus_started = "--dbus-service" in sys.argv
    if dbus_started:
        # started by the session bus for a FileManager1 request: no window until it arrives
        w = MainWindow([HOME], no_session=True)
        w._fresh_tab = True
    else:
        w = MainWindow(paths, no_session="--no-session" in sys.argv)
        w.show()
        if files:
            w.show_paths(files)
    desktop_roles(app, w, settings, dbus_started)
    instance.serve(lambda folders, files, token: _open_from_outside(w, folders, files, token))
    qtcache.fill_later()   # AppImage: copy Qt out of it for the next starts (once)
    sys.exit(app.exec())


def _open_from_outside(first, folders, files, token):
    """``kestrel FOLDER`` started while this Kestrel runs: new tabs in its last active window."""
    wins = [x for x in QApplication.topLevelWidgets() if isinstance(x, MainWindow) and x.isVisible()]
    last = getattr(MainWindow, "_last_active", None)
    target = last if last in wins else (wins[-1] if wins else first)
    if folders:
        target.show_paths(folders, reveal=False, startup_id=token)
    if files:
        target.show_paths(files, startup_id=token)


def _watch_roles(app, w, settings, dbus_started):
    """Every 2 s: the file manager chosen in the desktop's settings decides the roles of this
    running Kestrel too (the FileManager1 name it holds, a message); the FileManager1 helper
    process stops answering once its AppImage is deleted (uninstalled by another tool)."""
    if dbus_started and appimage_gone():
        fm1.unregister()
        fm1.drop_stale_service()
        if not w.isVisible():
            app.quit()
        return
    if not fm1.choice_changed():
        return
    was = settings.value(fm1.SETTING, False, bool)
    on = roles.apply(settings, *MainWindow.launch_command())
    if on:
        fm1.register(w.handle_fm1)
    else:
        fm1.unregister()
        if dbus_started and not w.isVisible():
            app.quit()
    if on != was and w.isVisible():
        w.toast(tr("Kestrel est l'explorateur de fichiers par défaut, fenêtres « Ouvrir » et "
                   "« Enregistrer » des autres applications comprises") if on else
                tr("Un autre explorateur de fichiers a été choisi : Kestrel lui rend la main"))


def desktop_roles(app, w, settings, dbus_started=False):
    """Take up the desktop roles if Kestrel is the file manager chosen in the desktop's
    settings: folders, the FileManager1 service (Firefox's "Show in folder") and the file
    dialogs of other applications, all together (roles.py)."""
    cmd, env = MainWindow.launch_command()
    on = roles.apply(settings, cmd, env)
    if dbus_started or on:
        owns = fm1.register(w.handle_fm1)
        if not owns and not dbus_started and fm1.background_owner():
            QTimer.singleShot(800, w.take_over_fm1)
        if dbus_started:
            # nothing to do if another Kestrel got the name, or if no request comes
            QTimer.singleShot(0 if not owns else 20000, lambda: w.isVisible() or app.quit())
    # the choice may change while Kestrel runs; the systemd watch (installed in the background,
    # systemctl is slow) covers the times when Kestrel is not running
    app._roles_watch = QTimer(app)
    app._roles_watch.timeout.connect(lambda: _watch_roles(app, w, settings, dbus_started))
    app._roles_watch.start(2000)
    if not dbus_started:
        import threading
        threading.Thread(target=roles.ensure_watch, args=(cmd, env), daemon=True).start()


if __name__ == "__main__":
    main()
