"""Kestrel — a fast file manager for Linux.

Inspired by the ergonomics of File Pilot (tabbed title bar, split view,
instant "Go to", command palette, batch rename, preview), but written
from scratch in Python + Qt."""
from __future__ import annotations

import os
import subprocess
import sys
import time

from PySide6.QtCore import (QEvent, QLibraryInfo, QLocale, QPoint, QSettings, QStandardPaths, Qt,
                            QTimer, QTranslator, QUrl)
from PySide6.QtCore import QRect
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QIcon, QKeySequence, QPalette
from PySide6.QtDBus import QDBusConnection
from PySide6.QtWidgets import (QApplication, QDialog, QMainWindow, QMessageBox, QScrollBar,
                               QSplitter, QVBoxLayout, QWidget)

from . import fm1
from .core import (APP_NAME, APP_VERSION, HOME, FileIndex, InstallDialog, install, is_installed,
                   pretty_path, uninstall)
from . import i18n, look
from .i18n import tr
from . import shortcuts
from .inspector import Inspector
from .filemenu import FileMenuMixin
from .fileactions import FileActionsMixin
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
class MainWindow(FileMenuMixin, FileActionsMixin, QMainWindow):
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
        """Sync window buttons and frame styling on maximize/restore; on activation, take the
        theme another Kestrel window (another process) may have switched to."""
        if ev.type() == QEvent.ActivationChange and self.isActiveWindow():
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
        if zone in ("right", "bottom"):
            self.split_to(Qt.Horizontal if zone == "right" else Qt.Vertical)
            dst = self.panes[1]
        else:
            dst = zone[1] if isinstance(zone, tuple) else self.active_pane
        dst.new_tab(path, focus=True)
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

    @staticmethod
    def launch_command() -> tuple[list[str], dict]:
        """Command and environment that start this same Kestrel: the AppImage file when running
        from one, else this Python with this package first on its path (a dev checkout run
        through PYTHONPATH, or an installed copy), without the current folder on sys.path."""
        env = dict(os.environ)
        appimage = env.get("APPIMAGE")
        if appimage and os.path.isfile(appimage):
            return [appimage], env
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env["PYTHONPATH"] = os.pathsep.join([root] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
        env.pop("PYTHONHOME", None)
        flags = ["-P"] if sys.version_info >= (3, 11) else []
        return [sys.executable, *flags, "-m", "kestrel"], env

    def _launch(self, args: list[str], keep_language: bool = True) -> bool:
        """Start another Kestrel process with args; False (and a message) if it cannot start.
        Without keep_language, a language forced through KESTREL_LANG gives way to the setting."""
        cmd, env = self.launch_command()
        if not keep_language:
            env.pop("KESTREL_LANG", None)
        try:
            subprocess.Popen(cmd + args, env=env, start_new_session=True, cwd=HOME)
            return True
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return False

    # ----- ouvert par les autres applications (org.freedesktop.FileManager1, ligne de commande)
    _fresh_tab = False   # started by D-Bus: the first tab waits for the first request

    def handle_fm1(self, kind: str, paths: list[str], startup_id: str = ""):
        """A FileManager1 request: show folders, reveal items, or their properties."""
        if kind == "properties":
            self.bring_to_front(startup_id)
            from .properties import PropertiesDialog
            PropertiesDialog(self, [p for p in paths if os.path.lexists(p)]).show()
            return
        self.show_paths(paths, reveal=(kind == "items"), startup_id=startup_id)

    def show_paths(self, paths: list[str], reveal: bool = True, startup_id: str = ""):
        """Open each folder, or with reveal each item's folder with the item selected, in new
        tabs of the active pane, then bring the window to the front."""
        groups: dict[str, list[str]] = {}
        for p in paths:
            p = os.path.abspath(p).rstrip("/") or "/"
            if not os.path.lexists(p):
                continue
            if reveal and p != "/":
                groups.setdefault(os.path.dirname(p), []).append(os.path.basename(p))
            elif os.path.isdir(p):
                groups.setdefault(p, [])
        for folder, names in groups.items():
            if self._fresh_tab:
                self._fresh_tab = False
                v = self.view()
                v.navigate(folder)
            else:
                v = self.active_pane.new_tab(folder)
            if names:
                v._pending_select = names   # selected once the folder is listed
        if groups:
            self.bring_to_front(startup_id)

    def bring_to_front(self, startup_id: str = ""):
        """Show and activate the window; startup_id is the requesting application's activation
        token (Wayland's xdg-activation reads it from XDG_ACTIVATION_TOKEN)."""
        if startup_id:
            os.environ["XDG_ACTIVATION_TOKEN"] = startup_id
            os.environ["DESKTOP_STARTUP_ID"] = startup_id
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def open_in_window(self, path: str):
        """Open path in a new Kestrel process without session restore."""
        self._launch(["--no-session", path])

    def restart(self):
        """Close this window (saving its session) and start Kestrel again: used to apply the
        language. A window opened without session restore reopens its folders."""
        args = []
        if self.no_session:
            args = ["--no-session"] + [v.current for v in self.panes[0].views()]
        if self.close():
            self._launch(args, keep_language=False)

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
                  "preview": self.preview.isVisible(), "recursive": v.b_rec.isChecked(),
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
        if self.preview.isVisible():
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
        self.preview.viewer.setBackgroundBrush(QColor(T["base"]))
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
            QMessageBox.critical(self, APP_NAME, tr("Installation impossible :\n{error}", error=e))
            return
        self.settings.setValue("noInstallPrompt", True)
        if dlg.default.isChecked():
            self.set_default_file_manager(True, quiet=True)
        QMessageBox.information(self, APP_NAME, tr("Kestrel est installé.\n\n{path}\n\n"
                                   "Vous le trouverez dans le menu des applications.", path=pretty_path(where)))

    def do_uninstall(self):
        """Uninstall Kestrel after confirmation (settings are kept)."""
        if QMessageBox.question(self, APP_NAME, tr("Retirer Kestrel du menu des applications et supprimer la copie "
                                "installée ?\n(Vos réglages sont conservés.)")) == QMessageBox.Yes:
            if self.settings.value(fm1.SETTING, False, bool):
                self.set_default_file_manager(False, quiet=True)
            uninstall()
            QMessageBox.information(self, APP_NAME, tr("Kestrel a été désinstallé."))

    def take_over_fm1(self) -> bool:
        """If the file manager service is held by another file manager's background helper
        (no window: "close it" cannot work), offer to stop it so that Kestrel gets the name.
        True if it was stopped and Kestrel now holds the service."""
        pid = fm1.background_owner()
        if not pid:
            return False
        name = fm1.owner_name() or tr("une autre application")
        if QMessageBox.question(self, APP_NAME, tr(
                "{name} tourne en arrière-plan, sans fenêtre, et répond encore aux autres applications "
                "à la place de Kestrel (par exemple « Afficher dans le dossier » de Firefox).\n\n"
                "L'arrêter pour que Kestrel prenne le relais ? Il ne sera plus relancé pour ce rôle.",
                name=name)) != QMessageBox.Yes:
            return False
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return False
        for _ in range(30):   # the queued request gets the name when the helper quits
            QApplication.processEvents()
            time.sleep(0.1)
            if fm1.owner() == QDBusConnection.sessionBus().baseService():
                self.toast(tr("Kestrel est l'explorateur de fichiers par défaut"))
                return True
        return False

    def set_default_file_manager(self, on: bool, quiet: bool = False):
        """Make Kestrel the desktop's file manager (folders, FileManager1 requests such as
        Firefox's "Show in folder"), or give the role back to the system's."""
        cmd, env = self.launch_command()
        problem = fm1.set_default(on, cmd, env)
        self.settings.setValue(fm1.SETTING, on)
        if not on:
            fm1.unregister()
            if not quiet:
                self.toast(tr("Kestrel n'est plus l'explorateur de fichiers par défaut"))
            return
        owns = fm1.register(self.handle_fm1)
        if quiet:
            return
        if problem == "no-desktop-entry":
            self.toast(tr("Aucune entrée de menu Kestrel : les dossiers restent associés à l'explorateur actuel"))
        elif not owns and self.take_over_fm1():
            return
        elif not owns:
            name = fm1.owner_name() or tr("une autre application")
            self.toast(tr("{name} tient encore ce rôle : fermez-le une fois pour que Kestrel prenne le relais",
                          name=name))
        else:
            self.toast(tr("Kestrel est l'explorateur de fichiers par défaut"))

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
        print(tr("Installé :"), install("--install-default" in sys.argv))
        if "--install-default" in sys.argv:
            # the D-Bus part (Firefox's "Show in folder"…) is set up at Kestrel's next start
            QSettings(APP_NAME, APP_NAME).setValue(fm1.SETTING, True)
        return
    if "--uninstall" in sys.argv:
        uninstall()
        print(tr("Kestrel désinstallé."))
        return
    if "--version" in sys.argv:
        print(APP_NAME, APP_VERSION)
        return
    if "--help" in sys.argv or "-h" in sys.argv:
        print(tr("{app} {version} — explorateur de fichiers\n\n"
                 "Usage : kestrel [DOSSIER…]\n"
                 "  --install          installer dans ~/.local (menu des applications + commande kestrel)\n"
                 "  --install-default  idem, et définir Kestrel comme explorateur par défaut\n"
                 "  --uninstall        désinstaller\n  --version", app=APP_NAME, version=APP_VERSION))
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
    if i18n.LANG == "fr":   # Qt's own texts (standard buttons, dialogs); English is Qt's default
        qt_tr = QTranslator(app)
        tdir = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
        if qt_tr.load(QLocale(), "qtbase", "_", tdir) or qt_tr.load("qtbase_fr", tdir):
            app.installTranslator(qt_tr)
    settings = QSettings(APP_NAME, APP_NAME)
    apply_theme(app, settings.value("dark", True, bool))
    look.init_special_dirs()
    services()
    paths, files = [], []   # folders to open; files, shown selected in their folder
    for a in [a for a in sys.argv[1:] if not a.startswith("-")]:
        if a.startswith("file://"):
            a = QUrl(a).toLocalFile()
        a = os.path.abspath(os.path.expanduser(a))
        if os.path.isdir(a):
            paths.append(a)
        elif os.path.lexists(a):
            files.append(a)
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
    if dbus_started or settings.value(fm1.SETTING, False, bool):
        if settings.value(fm1.SETTING, False, bool):
            cmd, env = MainWindow.launch_command()
            fm1.write_service_file(cmd, env)   # an updated AppImage has another file name
        owns = fm1.register(w.handle_fm1)
        if not owns and not dbus_started and fm1.background_owner():
            QTimer.singleShot(800, w.take_over_fm1)
        if dbus_started:
            # nothing to do if another Kestrel got the name, or if no request comes
            QTimer.singleShot(0 if not owns else 20000, lambda: w.isVisible() or app.quit())
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
