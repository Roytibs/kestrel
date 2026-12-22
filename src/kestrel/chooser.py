"""Kestrel — the file chooser dialog served to other applications through the desktop portal
(see portal.py): open one or more files, choose a folder, save a file or files in a folder.

The folder itself is shown by a FolderView, the same view as in Kestrel's tabs (view levels,
filter field, search, sorting); what changes is that "opening" a file chooses it.
"""
from __future__ import annotations

import fnmatch
import os

from PySide6.QtCore import QMimeDatabase, QSettings, QStandardPaths, QStorageInfo, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QWindow
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSplitter,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .core import APP_NAME, HOME, appimage_gone, unique_dest
from .folderview import FolderView
from .i18n import tr
from .delegates import SidebarDelegate
from .icons import color_icon, icon_for, ui_icon
from .look import T
from .widgets import tool_button
from . import fm1, portal, roles

_MIME = QMimeDatabase()


def filter_matcher(rules):
    """A name -> bool test for a portal filter's rules [(0, glob) | (1, mime type)], or None
    when the filter lets every file through ("*")."""
    globs, mimes = [], []
    for kind, pattern in rules:
        if kind == 0:
            if pattern.strip() in ("*", "*.*"):
                return None
            globs.append(pattern.lower())
        else:
            if pattern in ("*", "*/*", "application/octet-stream"):
                return None
            mimes.append(pattern)
    by_ext: dict[str, object] = {}

    def match(name: str) -> bool:
        low = name.lower()
        if any(fnmatch.fnmatchcase(low, g) for g in globs):
            return True
        if not mimes:
            return False
        ext = low.rsplit(".", 1)[-1] if "." in low[1:] else ""
        mt = by_ext.get(ext)
        if mt is None:   # by name only: reading every file's start would be slow
            mt = by_ext[ext] = _MIME.mimeTypeForFile(name, QMimeDatabase.MatchExtension)
        for m in mimes:
            if m.endswith("/*") and mt.name().startswith(m[:-1]):
                return True
            if mt.inherits(m):
                return True
        return False
    return match


def _first_extension(rules) -> str:
    """The extension of a filter's first simple glob ("*.png" -> ".png"), or ""."""
    for kind, pattern in rules:
        if kind == 0 and pattern.startswith("*.") and not any(c in pattern[2:] for c in "*?[]"):
            return pattern[1:]
    for kind, pattern in rules:
        if kind == 1:
            suffix = _MIME.mimeTypeForName(pattern).preferredSuffix()
            if suffix:
                return "." + suffix
    return ""


def place_groups() -> list[tuple[str, str, str, list]]:
    """The sections of the places panel, as in the explorer's sidebar: (key, title, icon,
    [(label, path, icon, used fraction or None)]) for the bookmarks, the user folders and the
    drives."""
    seen = set()

    def entries(items):
        out = []
        for label, path, icon, frac in items:
            if path and path not in seen and os.path.isdir(path):
                seen.add(path)
                out.append((label, path, icon, frac))
        return out

    def used(path):
        vol = QStorageInfo(path)
        total = vol.bytesTotal()
        return 1 - vol.bytesAvailable() / total if total else 0.0
    s = QSettings(APP_NAME, APP_NAME)
    marks = entries((os.path.basename(p.rstrip("/")) or p, p, icon_for(p, True), None)
                    for p in s.value("bookmarks", [], list) or [])
    loc = QStandardPaths.writableLocation
    folders = [(os.path.basename(HOME) or tr("Dossier personnel"), HOME, color_icon("home"), None)]
    for label, kind in ((tr("Bureau"), QStandardPaths.DesktopLocation),
                        (tr("Téléchargements"), QStandardPaths.DownloadLocation),
                        (tr("Documents"), QStandardPaths.DocumentsLocation), (tr("Musique"), QStandardPaths.MusicLocation),
                        (tr("Images"), QStandardPaths.PicturesLocation), (tr("Vidéos"), QStandardPaths.MoviesLocation)):
        p = loc(kind)
        if p != HOME:
            folders.append((label, p, icon_for(p, True), None))
    folders = entries(folders)
    drives = [(tr("Système"), "/", color_icon("drive"), used("/"))]
    for vol in sorted(QStorageInfo.mountedVolumes(), key=lambda v: (v.displayName() or v.rootPath()).casefold()):
        mp = vol.rootPath()
        if vol.isValid() and vol.isReady() and mp.startswith(("/run/media/", "/media/", "/mnt/")):
            drives.append((vol.displayName() or os.path.basename(mp), mp,
                           color_icon("usb" if mp.startswith(("/run/media", "/media")) else "hdd"), used(mp)))
    drives = entries(drives)
    groups = [("bookmarks", tr("Favoris"), "bookmark", marks), ("places", tr("Emplacements"), "places", folders),
              ("storage", tr("Stockage"), "drive", drives)]
    return [g for g in groups if g[3]]


def places() -> list[tuple[str, str, object]]:
    """(label, path, icon) of every place of the panel, in order."""
    return [(label, path, icon) for _k, _t, _i, items in place_groups() for label, path, icon, _f in items]


class FileChooserDialog(QDialog):
    """The dialog for one portal request. done(code) carries the result: accepted with
    ``chosen`` (paths), ``current_filter`` and ``choice_values`` set."""

    def __init__(self, request: "portal.Request", settings: QSettings | None = None, parent=None):
        super().__init__(parent)
        self.request = request
        self.settings = settings or QSettings(APP_NAME, APP_NAME)
        self.chosen: list[str] = []
        self.current_filter = None
        self.choice_values: list[tuple[str, str]] = []
        r = request
        if r.title:
            title = r.title
        elif r.save_files:
            title = tr("Enregistrer dans un dossier")
        elif r.save:
            title = tr("Enregistrer")
        elif r.directory:
            title = tr("Choisir un dossier")
        else:
            title = tr("Ouvrir")
        self.setWindowTitle(title)
        self.setWindowIcon(QApplication.windowIcon())

        # ----- left: the places, drawn as the explorer's sidebar; right: the folder
        self.places = QTreeWidget()
        self.places.setObjectName("sidebar")
        self.places.setHeaderHidden(True)
        self.places.setRootIsDecorated(False)
        self.places.setIndentation(0)
        self.places.setMouseTracking(True)
        self.places.setItemDelegate(SidebarDelegate(self.places))
        self.places.setFocusPolicy(Qt.NoFocus)
        self.places.setExpandsOnDoubleClick(False)
        D = SidebarDelegate
        for key, title, icon, items in place_groups():
            sec = QTreeWidgetItem([title])
            sec.setData(0, D.KIND, "section")
            sec.setData(0, D.PATH, key)
            sec.setIcon(0, ui_icon(icon, T["dim"]))
            sec.setFlags(Qt.ItemIsEnabled)
            self.places.addTopLevelItem(sec)
            for label, path, ic, frac in items:
                it = QTreeWidgetItem([label])
                it.setData(0, D.KIND, "place")
                it.setData(0, D.PATH, path)
                it.setToolTip(0, path)
                it.setIcon(0, ic)
                if frac is not None:
                    it.setData(0, D.FRACTION, frac)
                sec.addChild(it)
            sec.setExpanded(True)
        self.places.itemClicked.connect(self._place_clicked)
        side = QWidget()
        side.setObjectName("sidebarBox")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 8, 0, 0)
        sl.addWidget(self.places)
        side.setMinimumWidth(170)

        start = self._start_folder()
        self.view = FolderView(start, self.settings)
        self.view.file_opener = self._files_activated
        self.view.selectionChanged.connect(self._selection_changed)
        self.view.pathChanged.connect(self._path_changed)
        self.view.contextRequested.connect(self._context_menu)
        self.view.menuRequested.connect(lambda b: self._context_menu(None, b.mapToGlobal(b.rect().bottomLeft())))
        # the tab's lock and bookmark make no sense here: a new folder button in their place
        bar = self.view.b_book.parentWidget().layout()
        self.b_new = tool_button("folder-plus", tr("Nouveau dossier") + " (Ctrl+Shift+N)", self._new_folder)
        bar.insertWidget(bar.indexOf(self.view.b_book) + 1, self.b_new)
        for b in (self.view.b_lock, self.view.b_book):
            b.hide()
        split = QSplitter()
        split.setHandleWidth(1)
        split.addWidget(side)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setCollapsible(1, False)
        split.setSizes([220, 900])

        # ----- bottom, a grid as in KDE's dialogs: the name (or the folder) with the main button
        # at its right, the type with Cancel at its right; the application's options below
        foot = QWidget()
        foot.setObjectName("chooserFoot")
        grid = QGridLayout(foot)
        grid.setContentsMargins(14, 10, 14, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.name = QLineEdit()
        self.name.setClearButtonEnabled(True)
        if r.save and not r.save_files:
            name_label = tr("Nom :")
            self.name.setText(r.current_name or os.path.basename(r.current_file))
            QTimer.singleShot(0, lambda: self._select_stem())
        elif r.directory:
            name_label = tr("Dossier :")
            self.name.setReadOnly(True)
            self.name.setClearButtonEnabled(False)
        else:
            name_label = tr("Fichier :")
            self.name.setPlaceholderText(tr("Choisissez un fichier, ou tapez son nom"))
        self.name.textEdited.connect(self._update_ok)
        self.name.returnPressed.connect(self._accept)
        if r.accept_label:
            ok_text = r.accept_label.replace("_", "&")   # GTK mnemonics use "_"
        elif r.save:
            ok_text = tr("Enregistrer")
        elif r.directory:
            ok_text = tr("Choisir ce dossier")
        else:
            ok_text = tr("Ouvrir")
        self.ok = QPushButton(ok_text)
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._accept)
        cancel = QPushButton(tr("Annuler"))
        cancel.clicked.connect(self.reject)
        width = max(110, self.ok.sizeHint().width(), cancel.sizeHint().width())
        for b in (self.ok, cancel):
            b.setMinimumWidth(width)
        grid.addWidget(QLabel(name_label), 0, 0, Qt.AlignRight)
        grid.addWidget(self.name, 0, 1)
        grid.addWidget(self.ok, 0, 2)
        self.filters = QComboBox()
        if r.filters:
            for label, rules in r.filters:
                self.filters.addItem(label, (label, rules))
            idx = 0
            if r.current_filter is not None:
                for i, (label, rules) in enumerate(r.filters):
                    if label == r.current_filter[0] or rules == r.current_filter[1]:
                        idx = i
                        break
            self.filters.setCurrentIndex(idx)
            self.filters.currentIndexChanged.connect(self._filter_changed)
            grid.addWidget(QLabel(tr("Type :")), 1, 0, Qt.AlignRight)
            grid.addWidget(self.filters, 1, 1)
        grid.addWidget(cancel, 1, 2)
        grid.setColumnStretch(1, 1)
        self.choice_widgets = []
        if r.choices:
            crow = QHBoxLayout()
            crow.setSpacing(10)
            for cid, label, options, default in r.choices:
                if options:
                    crow.addWidget(QLabel(label))
                    cb = QComboBox()
                    for oid, olabel in options:
                        cb.addItem(olabel, oid)
                    i = cb.findData(default)
                    cb.setCurrentIndex(max(0, i))
                    crow.addWidget(cb)
                    self.choice_widgets.append((cid, cb))
                else:
                    chk = QCheckBox(label)
                    chk.setChecked(default == "true")
                    crow.addWidget(chk)
                    self.choice_widgets.append((cid, chk))
            crow.addStretch(1)
            grid.addLayout(crow, 2, 1, 1, 2)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(split, 1)
        lay.addWidget(foot)

        for keys, slot in ((QKeySequence.Back, self.view.back), (QKeySequence.Forward, self.view.forward),
                           ("Alt+Up", self.view.up), ("Ctrl+H", self._toggle_hidden),
                           ("Ctrl+L", self.view.pathbar.start_edit), (QKeySequence.Refresh, self.view.refresh),
                           ("Ctrl+Shift+N", self._new_folder)):
            QShortcut(QKeySequence(keys), self, slot)
        self._filter_changed()
        geo = self.settings.value("chooser/geometry")
        if hasattr(geo, "size") or isinstance(geo, (bytes, bytearray)):
            self.restoreGeometry(geo)
        else:
            self.resize(1000, 640)
        self._path_changed(self.view.current)

    # ----- start
    def _start_folder(self) -> str:
        """The folder shown first: the one the application asked for, else the last one used
        by this application, else the last one used in the chooser, else the home folder."""
        r = self.request
        for p in (r.current_folder, os.path.dirname(r.current_file) if r.current_file else "",
                  self.settings.value(f"chooser/app/{r.app_id or '-'}", "", str),
                  self.settings.value("chooser/last", "", str)):
            if p and os.path.isdir(p):
                return p
        return HOME

    def _select_stem(self):
        """Select the name without its extension, ready to be typed over."""
        self.name.setFocus()
        text = self.name.text()
        stem = text.rsplit(".", 1)[0] if "." in text[1:] else text
        self.name.setSelection(0, len(stem))

    def set_parent_window(self, ident: str):
        """Stay above the application's window (X11 only: Wayland gives no usable handle)."""
        if ident.startswith("x11:"):
            try:
                parent = QWindow.fromWinId(int(ident[4:], 16))
            except ValueError:
                return
            self.winId()
            if self.windowHandle() is not None:
                self.windowHandle().setTransientParent(parent)

    # ----- filter, selection, buttons
    def _filter_changed(self, *_):
        data = self.filters.currentData() if self.filters.count() else None
        self.current_filter = data
        self.view.proxy.file_filter = filter_matcher(data[1]) if data else None
        if self.request.directory and not self.request.save_files:
            self.view.proxy.file_filter = lambda _name: False   # folders only
        self.view.proxy.invalidateFilter()
        if data and self.request.save and not self.request.save_files:
            ext = _first_extension(data[1])
            text = self.name.text()
            if ext and text and "." in text[1:] and not text.lower().endswith(ext.lower()):
                self.name.setText(text.rsplit(".", 1)[0] + ext)   # as KDE does: follow the type
        self._update_ok()

    def _selected(self):
        paths = self.view.selected_paths()
        return [p for p in paths if os.path.isdir(p)], [p for p in paths if not os.path.isdir(p)]

    def _selection_changed(self):
        r = self.request
        dirs, files = self._selected()
        if r.save and not r.save_files:
            if len(files) == 1:
                self.name.setText(os.path.basename(files[0]))
        elif r.directory:
            self._show_folder()
        else:   # "Open": the chosen files' names, as KDE's dialog shows them
            names = [os.path.basename(f) for f in files]
            self.name.setText(names[0] if len(names) == 1 else " ".join(f'"{n}"' for n in names))
        self._update_ok()

    def _path_changed(self, path):
        """Another folder: its place lit in the panel, the folder field (directory mode)."""
        if self.request.directory:
            self._show_folder()
        elif not (self.request.save and not self.request.save_files):
            self.name.clear()
        best, best_len = None, -1
        for i in range(self.places.topLevelItemCount()):
            sec = self.places.topLevelItem(i)
            for j in range(sec.childCount()):
                it = sec.child(j)
                p = it.data(0, SidebarDelegate.PATH)
                if (path == p or path.startswith(p.rstrip("/") + "/")) and len(p) > best_len:
                    best, best_len = it, len(p)
        self.places.setCurrentItem(best) if best is not None else self.places.clearSelection()
        self._update_ok()

    def _show_folder(self):
        dirs, _files = self._selected()
        self.name.setText(os.path.basename(dirs[0]) if len(dirs) == 1
                          else os.path.basename(self.view.current.rstrip("/")) or self.view.current)

    def _place_clicked(self, item):
        if item.data(0, SidebarDelegate.KIND) == "section":
            item.setExpanded(not item.isExpanded())
        else:
            self.view.navigate(item.data(0, SidebarDelegate.PATH))

    def _typed(self) -> str:
        """The path typed in the "Open" name field ("" if nothing or a selection's names)."""
        text = os.path.expanduser(self.name.text().strip())
        if not text or text.startswith('"'):
            return ""
        return text if os.path.isabs(text) else os.path.join(self.view.current, text)

    def _update_ok(self, *_):
        r = self.request
        dirs, files = self._selected()
        if r.save and not r.save_files:
            ok = bool(self.name.text().strip())
        elif r.directory:
            ok = bool(self.view.current)
        else:
            ok = bool(files) or len(dirs) == 1 or bool(self._typed())
        self.ok.setEnabled(ok)

    # ----- actions
    def _toggle_hidden(self):
        show = not self.settings.value("showHidden", False, bool)
        self.settings.setValue("showHidden", show)
        self.view.apply_hidden(show)

    def _context_menu(self, _view, pos):
        m = QMenu(self)
        m.addAction(color_icon("folder"), tr("Nouveau dossier"), self._new_folder)
        act = m.addAction(tr("Afficher les fichiers cachés"), self._toggle_hidden)
        act.setCheckable(True)
        act.setChecked(self.settings.value("showHidden", False, bool))
        m.exec(pos)

    def _new_folder(self):
        name, ok = QInputDialog.getText(self, APP_NAME, tr("Nom du dossier :"), text=tr("Nouveau dossier"))
        if not ok or not name.strip() or "/" in name:
            return
        target = unique_dest(self.view.current, name.strip())
        try:
            os.makedirs(target)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.view.navigate(target)

    def _files_activated(self, paths: list[str]):
        """A file was double-clicked or Enter pressed on files: choose them."""
        r = self.request
        if r.directory:
            return
        if r.save:
            self.name.setText(os.path.basename(paths[0]))
            self._accept()
            return
        self._finish(paths if r.multiple else paths[:1])

    def _accept(self):
        r = self.request
        dirs, files = self._selected()
        if r.save_files:
            folder = dirs[0] if len(dirs) == 1 else self.view.current
            targets = [os.path.join(folder, n) for n in r.files]
            existing = [t for t in targets if os.path.lexists(t)]
            if existing and not self._confirm_replace(existing):
                return
            self._finish([folder], record=folder)
        elif r.save:
            name = os.path.expanduser(self.name.text().strip())
            target = name if os.path.isabs(name) else os.path.join(self.view.current, name)
            if os.path.isdir(target):   # a folder typed or picked: go into it
                self.view.navigate(target)
                self.name.setText(r.current_name)
                return
            if not os.path.isdir(os.path.dirname(target)):
                QMessageBox.warning(self, APP_NAME, tr("Le dossier « {path} » n'existe pas.",
                                                       path=os.path.dirname(target)))
                return
            if os.path.lexists(target) and not self._confirm_replace([target]):
                return
            self._finish([target])
        elif r.directory:
            chosen = dirs if dirs and (r.multiple or len(dirs) == 1) else [self.view.current]
            self._finish(chosen if r.multiple else chosen[:1])
        elif files:
            self._finish(files if r.multiple else files[:1])
        elif len(dirs) == 1:   # "Open" on a folder: go into it
            self.view.navigate(dirs[0])
        elif self._typed():   # a name or a path typed
            target = self._typed()
            if os.path.isdir(target):
                self.view.navigate(target)
            elif os.path.isfile(target):
                self._finish([target])
            else:
                QMessageBox.warning(self, APP_NAME, tr("« {path} » n'existe pas.", path=target))

    def _confirm_replace(self, paths: list[str]) -> bool:
        if len(paths) == 1:
            text = tr("« {name} » existe déjà. Le remplacer ?", name=os.path.basename(paths[0]))
        else:
            text = tr("{n} fichiers existent déjà dans ce dossier. Les remplacer ?", n=len(paths))
        return QMessageBox.question(self, APP_NAME, text, QMessageBox.Yes | QMessageBox.Cancel,
                                    QMessageBox.Cancel) == QMessageBox.Yes

    def _finish(self, paths: list[str], record: str = ""):
        self.chosen = [os.path.abspath(p) for p in paths]
        self.choice_values = [(cid, w.currentData() if isinstance(w, QComboBox) else
                               ("true" if w.isChecked() else "false")) for cid, w in self.choice_widgets]
        folder = record or self.view.current
        self.settings.setValue(f"chooser/app/{self.request.app_id or '-'}", folder)
        self.settings.setValue("chooser/last", folder)
        self.accept()

    def done(self, code):
        self.settings.setValue("chooser/geometry", self.saveGeometry())
        super().done(code)


# --------------------------------------------------------------------------
# The service process (kestrel --portal)
# --------------------------------------------------------------------------
IDLE_QUIT_MS = 10 * 60 * 1000   # stays a while after a dialog: the next one then opens at once
FIRST_IDLE_MS = 60 * 1000       # the portal starts it at login: leave soon if nothing comes


def run_portal(app: QApplication) -> int:
    """Serve file chooser requests until idle; 0 when done (or when another Kestrel serves)."""
    server = portal.PortalServer()
    if not server.start():
        return 0
    app.setQuitOnLastWindowClosed(False)
    dialogs: dict[str, FileChooserDialog] = {}
    idle = QTimer()
    idle.setSingleShot(True)
    idle.timeout.connect(lambda: dialogs or app.quit())
    scale = float(os.environ.get("KESTREL_PORTAL_IDLE_SCALE", "1") or 1)   # tests: shorter waits
    idle.start(int(FIRST_IDLE_MS * scale))

    # uninstalled meanwhile (deleted AppImage), or another file manager chosen (Dolphin, in the
    # desktop's settings): give the file dialogs back to the desktop and leave, rather than
    # answer in Kestrel's name; open dialogs finish first
    gone = {"healed": False}

    def check_gone():
        if not gone["healed"] and appimage_gone():
            gone["healed"] = True
            portal.heal()
        elif not gone["healed"] and fm1.choice_changed():
            # the systemd watch does the same; this covers a session without it
            from .app import MainWindow
            if not roles.apply(QSettings(APP_NAME, APP_NAME), *MainWindow.launch_command(), restart_now=False):
                gone["healed"] = True
        if gone["healed"] and not dialogs:
            app.quit()
    watch = QTimer()
    watch.timeout.connect(check_gone)
    watch.start(2000)

    def requested(req):
        check_gone()
        if gone["healed"]:
            server.reply(req, portal.CANCELLED)   # the application can ask again: KDE's then
            return
        idle.stop()
        dlg = FileChooserDialog(req)
        dialogs[req.handle] = dlg

        def finished(code):
            dialogs.pop(req.handle, None)
            if not req.closed:
                if code == QDialog.Accepted and dlg.chosen:
                    server.reply(req, portal.SUCCESS,
                                 portal.Request.results(dlg.chosen, dlg.current_filter, dlg.choice_values))
                else:
                    server.reply(req, portal.CANCELLED)
            dlg.deleteLater()
            if not dialogs:
                idle.start(int(IDLE_QUIT_MS * scale))
                if gone["healed"]:
                    app.quit()
        dlg.finished.connect(finished)
        dlg.set_parent_window(req.parent_window)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def closed(handle):
        dlg = dialogs.get(handle)
        if dlg is not None:
            dlg.request.closed = True
            dlg.reject()
    server.requested.connect(requested)
    server.closed.connect(closed)
    return app.exec()
