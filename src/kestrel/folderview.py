"""Kestrel — one folder tab (FolderView): toolbar, path bar, the three views over one model,
view levels, navigation and history, counters and selection. The proxy, the view widgets and
the search live in folderproxy.py, views.py and foldersearch.py."""
from __future__ import annotations

import os

from PySide6.QtCore import (QDir, QEvent, QItemSelectionModel, QModelIndex, QPoint, QSettings,
                            QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListView, QMenu, QMessageBox, QPushButton, QStackedWidget,
                               QToolButton, QTreeWidget, QVBoxLayout, QWidget)

from .core import APP_NAME, HOME, human_size, pretty_path, readable_folder
from .i18n import tr, tr_n
from .dirmodel import DirModel
from .folderproxy import FolderProxy
from .foldersearch import FolderSearchMixin
from .views import LINE_ROLE, FastTree, ResultNameDelegate, ViewLevelPopup, _SearchBridge
from .look import T, GridDelegate, ListDelegate, NameDelegate, icon_for, services, smooth, ui_icon
from .pathbar import PathBar
from .transition import ViewTransition
from .widgets import FillColumn, SepHeader, _system_open, tool_button, vsep


def open_files(paths, fallback=None):
    """Open files with their default applications (properties.py loads on first use)."""
    from .properties import open_files as _open
    _open(paths, fallback)


class FolderView(FolderSearchMixin, QWidget):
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
    restoreRequested = Signal(list)          # trashed items to put back
    emptyTrashRequested = Signal()
    networkRequested = Signal(str)           # a network address typed in the path bar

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
        self.file_opener = None   # in the file chooser: called with the files to "open" (choose)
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
        self.user_hidden = {int(c) for c in (settings.value("hiddenCols", [], list) or []) if str(c).isdigit()}

        self.model = DirModel(self)
        self.model.stats_get = lambda p: services()["stats"].cache.get(p)
        self.model.drop_handler = lambda op, paths, dst: self.dropRequested.emit(op, paths, dst)
        self.model.renameFailed.connect(lambda msg: self.toast(msg, 5000))
        self.model.rootGone.connect(self._root_gone)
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
        self.b_back = tool_button("back", tr("Précédent"), self.back, action="back")
        self.b_fwd = tool_button("forward", tr("Suivant"), self.forward, action="forward")
        self.b_up = tool_button("up", tr("Dossier parent (Retour arrière)"), self.up)
        self.b_hist = tool_button("chev-down", tr("Historique"), size=16)
        self.b_hist.setPopupMode(QToolButton.InstantPopup)
        hm = QMenu(self.b_hist)
        hm.aboutToShow.connect(lambda: self._fill_history(hm))
        self.b_hist.setMenu(hm)
        self.b_lock = tool_button("lock-open", tr("Verrouiller l'onglet"), lambda: self.set_locked(not self.locked))
        self.b_book = tool_button("bookmark", tr("Ajouter aux favoris"),
                                  lambda: self.bookmarkRequested.emit(self.current))
        self.pathbar = PathBar()
        self.pathbar.navigateRequested.connect(self._path_requested)
        self.pathbar.networkRequested.connect(self.networkRequested)
        self.b_more = tool_button("more", tr("Menu"))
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
        self.results.setHeaderLabels([tr("Nom"), tr("Dossier"), tr("Taille"), tr("Modifié le"), tr("Lignes")])
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.results.setSortingEnabled(True)
        self.results.sortByColumn(1, Qt.AscendingOrder)
        self.results.setIconSize(QSize(18, 18))
        self.results.setMouseTracking(True)
        self.results.setItemDelegateForColumn(0, ResultNameDelegate(
            self.results, lambda: "" if self.b_content.isChecked() else self.filter.text().strip(),
            lambda: self.filter.text().strip() if self.b_content.isChecked() else ""))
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
        self.filter.setPlaceholderText(tr("Filtrer…"))
        self.filter.setClearButtonEnabled(True)
        self.filter.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.filter.setMaximumWidth(320)
        self.filter.setMinimumWidth(120)
        self.filter.textChanged.connect(self._filter_changed)
        self.filter.installEventFilter(self)
        self.b_rec = tool_button("subfolders", tr("Filtrer aussi dans les sous-dossiers"), size=16)
        self.b_rec.setCheckable(True)
        self.b_rec.setObjectName("barToggle")
        self.b_rec.toggled.connect(self._rec_toggled)
        self.b_content = tool_button("text-search", tr("Chercher dans le contenu des fichiers"), size=16)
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
        self.b_dirs = toggle("folder", tr("Dossiers visibles — cliquer pour les masquer"))
        self.b_dirs.clicked.connect(self._toggle_dirs)
        self.b_files = toggle("file", tr("Fichiers"))
        self.b_files.clicked.connect(lambda: self.view().selectAll())
        self.b_mixed = toggle("list", "")
        self.b_mixed.clicked.connect(self._toggle_mixed)
        self.b_level = QToolButton()
        self.b_level.setObjectName("pill")
        self.b_level.setToolTip(tr("Affichage : Détails, Liste, Petites icônes, Vignettes"))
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

        # --- the trash's bar: what it holds, restore, empty
        self.trash_bar = QWidget()
        self.trash_bar.setObjectName("trashBar")
        tbl = QHBoxLayout(self.trash_bar)
        tbl.setContentsMargins(12, 6, 10, 6)
        tbl.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(ui_icon("trash", T["dim"]).pixmap(16, 16))
        self.trash_lbl = QLabel()
        self.trash_lbl.setObjectName("trashText")
        self.b_restore = QPushButton(ui_icon("undo"), tr("Restaurer"))
        self.b_restore.setToolTip(tr("Remettre les éléments sélectionnés à leur emplacement d'origine"))
        self.b_restore.clicked.connect(lambda: self.restoreRequested.emit(self.selected_paths()))
        self.b_empty = QPushButton(ui_icon("trash"), tr("Vider la corbeille"))
        self.b_empty.clicked.connect(self.emptyTrashRequested.emit)
        tbl.addWidget(ic)
        tbl.addWidget(self.trash_lbl, 1)
        tbl.addWidget(self.b_restore)
        tbl.addWidget(self.b_empty)
        self.trash_bar.hide()
        self.selectionChanged.connect(self._update_trash_bar)
        for sig in (self.model.rowsInserted, self.model.rowsRemoved, self.model.modelReset):
            sig.connect(self._update_trash_bar)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(tb)
        lay.addWidget(self.trash_bar)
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
        if self.model.trash_view:   # where the items came from and when they were deleted
            hidden -= {2, 4}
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
        self.b_level.setText(tr("{pct} %", pct=self.level))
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
                self.toast(tr("Impossible d'ouvrir ce dossier"))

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
        self.b_dirs.setToolTip(tr("Dossiers masqués — cliquer pour les afficher") if self.proxy.hide_dirs
                               else tr("Dossiers visibles — cliquer pour les masquer"))
        self.toast(tr("Dossiers masqués") if self.proxy.hide_dirs else tr("Dossiers visibles"))
        self._update_counts()

    def _toggle_mixed(self):
        """Toggle between folders first and mixed folder/file sorting."""
        self.proxy.mixed = not self.proxy.mixed
        self.settings.setValue("mixedSort", self.proxy.mixed)
        self.proxy.invalidate()
        self.proxy.sort(self.tree.header().sortIndicatorSection(), self.tree.header().sortIndicatorOrder())
        self._sync_mixed_button()
        self.toast(tr("Fichiers et dossiers mélangés") if self.proxy.mixed else tr("Dossiers d'abord, puis fichiers"))

    def _sync_mixed_button(self):
        """Update the mixed-sort button's icon and tooltip."""
        self.b_mixed.setIcon(ui_icon("file" if self.proxy.mixed else "places", T["dim"]))
        self.b_mixed.setToolTip(tr("Fichiers et dossiers mélangés — cliquer pour les dossiers d'abord") if self.proxy.mixed
                                else tr("Dossiers d'abord — cliquer pour mélanger"))

    def apply_hidden(self, show: bool):
        """Show or hide hidden files in the model."""
        f = QDir.AllEntries | QDir.NoDotAndDotDot | QDir.AllDirs | QDir.System
        if show:
            f |= QDir.Hidden
        self.model.setFilter(f)

    def title(self) -> str:
        """Return the tab title for the current folder."""
        if self.model.trash_view:
            return tr("Corbeille")
        net = self.pathbar._network_root(self.current)
        if net is not None and net[1] == self.current.rstrip("/"):
            return net[0]   # a network place's top: its name
        if self.current == HOME:
            return os.path.basename(HOME) or tr("Dossier personnel")
        return os.path.basename(self.current.rstrip("/")) or tr("Ordinateur")

    def set_bookmarked(self, on: bool):
        """Update the bookmark button for the current folder's state."""
        self.b_book.setIcon(ui_icon("bookmark-on" if on else "bookmark", T["acc"] if on else None))
        self.b_book.setToolTip(tr("Retirer des favoris") if on else tr("Ajouter aux favoris"))

    def set_locked(self, on: bool):
        """Lock or unlock the tab (a locked tab opens folders in new tabs)."""
        self.locked = on
        self.b_lock.setIcon(ui_icon("lock" if on else "lock-open", T["acc"] if on else None))
        self.b_lock.setToolTip(tr("Onglet verrouillé : les dossiers s'ouvrent dans un nouvel onglet — cliquer pour "
                                  "déverrouiller") if on else tr("Verrouiller l'onglet"))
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
            QMessageBox.warning(self, APP_NAME, tr("Dossier introuvable :\n{path}", path=path))
            return
        if not os.access(path, os.R_OK | os.X_OK):
            QMessageBox.warning(self, APP_NAME, tr("Accès refusé :\n{path}", path=path))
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
        if record and not (0 <= self.hpos < len(self.history) and self.history[self.hpos] == path):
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
        old = self.hpos
        self.hpos = i
        self.navigate(self.history[i], record=False)
        if self.current != self.history[i]:   # the folder is gone: stay where we were
            self.hpos = old
            self._update_buttons()

    def _root_gone(self, path):
        """The folder shown was deleted or moved: go to its nearest readable parent."""
        if path != self.current:
            return
        parent = readable_folder(os.path.dirname(path.rstrip("/")) or "/")
        self.navigate(parent, force=True)   # force: a locked tab moves too (no new tab)
        self.toast(tr("Le dossier « {name} » n'existe plus", name=os.path.basename(path.rstrip("/")) or path), 5000)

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
        """Go to the parent folder (not above a network place's server, see _update_buttons)."""
        if not self.b_up.isEnabled():
            return
        parent = os.path.dirname(self.current.rstrip("/")) or "/"
        if parent != self.current:
            self.navigate(parent)

    def refresh(self):
        """Reload the folder, forgetting cached sizes and thumbnails."""
        services()["stats"].forget_under(self.current)
        services()["thumbs"].forget_under(self.current)
        p = self.current
        names = [] if self._results_on else [os.path.basename(x) for x in self.selected_paths()]
        text = self.filter.text()
        self.model.setRootPath("")
        self.navigate(p, record=False, force=True)
        if text:
            self.filter.setText(text)
        if names:
            self._pending_select = names

    def _update_buttons(self):
        """Enable or disable the back/forward/up buttons."""
        self.b_back.setEnabled(self.hpos > 0)
        self.b_fwd.setEnabled(self.hpos < len(self.history) - 1)
        from . import network
        net_top = bool(network.mounted_url(self.current)) and "/" not in network.mounted_url(self.current).split("://", 1)[1]
        # a server's top folder: above it is kio-fuse's own folder, not the network
        self.b_up.setEnabled(self.current != "/" and not self.model.trash_view and not net_top)

    def _update_trash_bar(self, *_):
        """Show the trash's bar in the trash, with its count and the buttons' states."""
        on = self.model.trash_view
        self.trash_bar.setVisible(on)
        if not on:
            return
        n = self.model.rowCount()
        self.trash_lbl.setText(tr_n(n, "{n} élément, de tous les disques", "{n} éléments, de tous les disques")
                               if n else tr("La corbeille est vide"))
        self.b_restore.setEnabled(bool(self.selected_paths()))
        self.b_empty.setEnabled(n > 0)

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
        elif self.file_opener is not None:
            self.file_opener([path])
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
            if self.file_opener is not None:
                self.file_opener(files)
            else:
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
            self.filter.setPlaceholderText(tr_n(n, "Filtrer {n} élément…", "Filtrer {n} éléments…"))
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
                    elif self.file_opener is not None:
                        self.file_opener([path])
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
            # a file and some of its matching lines may be selected together: each path once
            return list(dict.fromkeys(it.data(0, Qt.UserRole) for it in self.results.selectedItems()))
        rows = self.tree.selectionModel().selectedRows(0)
        return [self.model.filePath(self.proxy.mapToSource(i)) for i in rows]

    def current_line(self) -> int | None:
        """Line number of the current row when it is a matching line of a search in contents."""
        if self._results_on:
            it = self.results.currentItem()
            n = it.data(0, LINE_ROLE) if it else None
            return int(n) if n is not None else None
        return None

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
