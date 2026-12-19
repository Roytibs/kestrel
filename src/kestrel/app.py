"""Kestrel — a fast file manager for Linux.

Inspired by the ergonomics of File Pilot (tabbed title bar, split view,
instant "Go to", command palette, batch rename, preview), but written
from scratch in Python + Qt."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time

from PySide6.QtCore import (QEvent, QLibraryInfo, QLocale, QMimeData, QMimeDatabase, QObject,
                            QPoint, QSettings, QStandardPaths, Qt, QThread, QTimer, QTranslator,
                            QUrl)
from PySide6.QtCore import QRect
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QIcon, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QPushButton, QHBoxLayout, QInputDialog, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QProgressDialog, QScrollBar,
                               QSplitter, QVBoxLayout, QWidget)

from .core import (APP_NAME, APP_VERSION, HOME, BatchRenameDialog, FileIndex, FileOpWorker,
                   InstallDialog, OpBridge, install, is_installed, open_terminal, pretty_path,
                   uninstall, unique_dest)
from . import look
from . import shortcuts
from .inspector import Inspector
from .opdialog import FileOpDialog
from .properties import AppChooser, PropertiesDialog, set_default_app
from . import archive, devices, tags
from .look import T, ActionDelegate, SidebarDelegate, services, ui_icon  # noqa: F401  (delegates: tests)
from .folderview import FolderView
from .pickers import ActionPopup, CommandPalette, GoToPicker
from .sidebar import Sidebar
from .tabs import Pane, TAB_DROP, TAB_MIME, read_tab_payload
from .widgets import DropOverlay, WindowControls, WindowCorners, empty_icons, shortcut_text, tool_button
from .folderview import FolderProxy  # noqa: F401  (reached through kestrel.app by the tests)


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
        self.b_expand = tool_button("sidebar", "Afficher la barre latérale",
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
        add("locktab", "Verrouiller l'onglet", None, lambda: V().set_locked(not V().locked), "lock", checkable=True)
        add("newwindow", "Ouvrir dans une nouvelle fenêtre", "Ctrl+N", lambda: self.open_in_window(V().current), "window")
        add("inspectorpos", "Inspecteur à droite / en bas", None, self.toggle_inspector_pos, "panel-bottom")
        add("recursive", "Filtrer dans les sous-dossiers", "Ctrl+Shift+F", self.recursive_filter, "subfolders",
            checkable=True)
        add("content_search", "Chercher dans le contenu des fichiers", "Ctrl+Alt+F", self.content_filter,
            "text-search", checkable=True)
        add("mixed", "Mélanger dossiers et fichiers", None, lambda: V()._toggle_mixed(), "list", checkable=True)
        add("listmode", "Affichage liste", "Ctrl+3", lambda: self.set_mode(2), "list", checkable=True)
        add("treemode", "Affichage arbre", "Ctrl+4", lambda: self.set_mode(1), "subfolders", checkable=True)
        add("otherpane", "Passer à l'autre panneau", "F6", self.switch_pane)
        add("preview", "Inspecteur", ["Space", "F3"], self.toggle_preview, "eye", checkable=True)
        add("sidebar", "Barre latérale", "Ctrl+B", lambda: self.toggle_sidebar(not self.sidebar.isVisible()), "sidebar",
            checkable=True)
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
        add("details", "Affichage détails", "Ctrl+1", lambda: self.set_mode(0), "list", checkable=True)
        add("icons", "Affichage vignettes", "Ctrl+2", lambda: self.set_mode(3), "grid", checkable=True)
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
        add("shortcuts", "Raccourcis clavier…", None, self.edit_shortcuts, "keyboard")
        add("options", "Options…", "Ctrl+,", self.show_options, "settings")
        add("about", "À propos de Kestrel", None, self.about, "info")
        add("quit", "Quitter", "Ctrl+Q", self.close, "power")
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
                      "details", "treemode", "listmode", "icons", "previews", "hidden", "mixed", None, "preview",
                      "splitright",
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

    KDECONNECT_TTL = 30.0   # seconds a device list stays fresh

    def _kdeconnect_devices(self) -> list[tuple[str, str]]:
        """Return the (id, name) of available KDE Connect devices, from a cache.

        Asking kdeconnect-cli takes up to 1.5 s, too long to wait for while a context menu
        opens: the list is refreshed in a background thread (at startup, then when it is older
        than KDECONNECT_TTL) and the menu shows the last known devices."""
        if not shutil.which("kdeconnect-cli"):
            return []
        cache = getattr(self, "_kdc_cache", None)
        if cache is None or time.monotonic() - cache[0] > self.KDECONNECT_TTL:
            self._refresh_kdeconnect()
        return list(cache[1]) if cache else []

    def _refresh_kdeconnect(self):
        """List KDE Connect devices in a background thread and update the cache."""
        if getattr(self, "_kdc_busy", False) or not shutil.which("kdeconnect-cli"):
            return
        self._kdc_busy = True

        def work():
            devs = []
            try:
                from .properties import clean_env
                out = subprocess.run(["kdeconnect-cli", "-a", "--id-name-only"], capture_output=True, text=True,
                                     timeout=5, env=clean_env()).stdout
                for line in out.splitlines():
                    if " " in line.strip():
                        i, n = line.strip().split(" ", 1)
                        devs.append((i, n))
            except (OSError, subprocess.TimeoutExpired):
                pass
            self._kdc_cache = (time.monotonic(), devs)   # a tuple swap: safe to read from the UI thread
            self._kdc_busy = False
        threading.Thread(target=work, daemon=True).start()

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
            busy.cancel()
            busy.hide()
            busy.deleteLater()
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
            dlg.canceled.disconnect()   # closing emits canceled: not a user cancel
            dlg.cancel()   # also stops the "show after 0.4 s" timer (see run_op)
            dlg.hide()
            dlg.deleteLater()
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

    OP_TITLES = {"copy": "Copie", "move": "Déplacement", "trash": "Mise à la corbeille",
                 "delete": "Suppression"}

    def run_op(self, op: str, paths: list[str], dst: str = ""):
        """Run a copy, move, trash or delete in a worker thread with a progress dialog
        (shown only if it lasts more than 0.4 s); the UI stays responsive meanwhile."""
        if not paths:
            return
        worker = FileOpWorker(op, paths, dst)
        thread = QThread(self)
        worker.moveToThread(thread)
        title = self.OP_TITLES.get(op, op)
        names = [os.path.basename(os.path.normpath(p)) for p in paths]
        where = dst or self.view().current
        what = f"« {names[0]} »" if len(names) == 1 else f"{len(names)} éléments"
        heading = f"{title} de {what}" + (f" vers {os.path.basename(dst.rstrip('/')) or dst}"
                                          if op in ("copy", "move") else "")
        dlg = FileOpDialog(self, title, heading, by_bytes=op in ("copy", "move"))
        dlg.cancelRequested.connect(lambda: setattr(worker, "cancelled", True))
        dlg.pauseToggled.connect(lambda on: setattr(worker, "paused", on))
        worker.stats.connect(dlg.update_stats)

        def finished(errors):
            thread.quit()
            dlg.finish()   # also stops its "show after 0.4 s" timer
            self._workers.remove((thread, worker, bridge))
            bridge.deleteLater()
            stats = services()["stats"]
            stats.forget_under(where)
            for p in paths:
                stats.forget_under(os.path.dirname(os.path.normpath(p)))
            if errors:
                QMessageBox.warning(self, APP_NAME, f"{title} : certaines opérations ont échoué :\n\n"
                                    + "\n".join(errors[:20]))
            if op == "trash":
                done = len(paths) - len(worker.failed) - len(errors)
                if worker.failed and not worker.cancelled:
                    r = QMessageBox.question(self, APP_NAME,
                                             f"{len(worker.failed)} élément(s) n'ont pas pu aller à la corbeille.\n"
                                             "Les supprimer définitivement ?")
                    if r == QMessageBox.Yes:
                        self.run_op("delete", worker.failed)
                if done > 0:
                    self.toast(f"{done} élément(s) mis à la corbeille")
            elif op == "delete":
                if not worker.cancelled and not errors:
                    self.toast(f"{len(paths)} élément(s) supprimé(s)")
            elif worker.cancelled:
                self.toast(f"{title} annulée")
            else:
                v = self.view()
                if v.current == dst:
                    QTimer.singleShot(300, lambda: v.select_names(names))
        bridge = OpBridge(dlg, finished, self)
        worker.done.connect(bridge.done)
        thread.started.connect(worker.run)
        self._workers.append((thread, worker, bridge))
        thread.start()

    def trash(self):
        """Move the selection to the trash (in the background), offering permanent deletion
        for what cannot be trashed."""
        self.run_op("trash", self.view().selected_paths())

    def delete_perm(self):
        """Permanently delete the selection after confirmation (in the background)."""
        paths = self.view().selected_paths()
        if not paths:
            return
        what = os.path.basename(paths[0]) if len(paths) == 1 else f"ces {len(paths)} éléments"
        r = QMessageBox.warning(self, APP_NAME, f"Supprimer définitivement {what} ?\nCette action est irréversible.",
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if r == QMessageBox.Yes:
            self.run_op("delete", paths)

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
        if not paths:   # the whole folder, as shown: hidden files only if they are visible
            show_hidden = self.settings.value("showHidden", False, bool)
            paths = [os.path.join(v.current, n) for n in sorted(os.listdir(v.current))
                     if show_hidden or not n.startswith(".")]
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
            w.update()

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
                          "<p>" + " · ".join(f"<b>{shortcut_text(self.acts[k])}</b> {lbl}" for k, lbl in (
                              ("goto", "Aller à"), ("palette", "palette"), ("split", "vue scindée"),
                              ("preview", "inspecteur"), ("sidebar", "barre latérale"),
                              ("batch", "renommage par lot"), ("options", "options"))
                              if shortcut_text(self.acts[k]))
                          + " · <b>Ctrl+molette</b> taille des vignettes · tapez pour filtrer.</p>")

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
