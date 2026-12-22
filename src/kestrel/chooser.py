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
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QSplitter, QVBoxLayout)

from .core import APP_NAME, HOME, appimage_gone, unique_dest
from .folderview import FolderView
from .i18n import tr
from .icons import color_icon, icon_for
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


def places() -> list[tuple[str, str, object]]:
    """(label, path, icon) of the places listed on the left: Kestrel's bookmarks, the user
    folders and the mounted drives."""
    out, seen = [], set()

    def add(label, path, icon):
        if path and path not in seen and os.path.isdir(path):
            seen.add(path)
            out.append((label, path, icon))
    s = QSettings(APP_NAME, APP_NAME)
    for p in s.value("bookmarks", [], list) or []:
        add(os.path.basename(p.rstrip("/")) or p, p, icon_for(p, True))
    add(os.path.basename(HOME) or tr("Dossier personnel"), HOME, color_icon("home"))
    loc = QStandardPaths.writableLocation
    for label, kind in ((tr("Bureau"), QStandardPaths.DesktopLocation),
                        (tr("Téléchargements"), QStandardPaths.DownloadLocation),
                        (tr("Documents"), QStandardPaths.DocumentsLocation), (tr("Musique"), QStandardPaths.MusicLocation),
                        (tr("Images"), QStandardPaths.PicturesLocation), (tr("Vidéos"), QStandardPaths.MoviesLocation)):
        p = loc(kind)
        if p != HOME:
            add(label, p, icon_for(p, True))
    add(tr("Système"), "/", color_icon("drive"))
    for vol in QStorageInfo.mountedVolumes():
        mp = vol.rootPath()
        if vol.isValid() and vol.isReady() and mp.startswith(("/run/media/", "/media/", "/mnt/")):
            add(vol.displayName() or os.path.basename(mp), mp,
                color_icon("usb" if mp.startswith(("/run/media", "/media")) else "hdd"))
    return out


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

        # ----- left: places; right: the folder
        self.places = QListWidget()
        self.places.setObjectName("chooserPlaces")
        self.places.setFrameShape(QListWidget.NoFrame)
        for label, path, icon in places():
            it = QListWidgetItem(icon, label)
            it.setData(Qt.UserRole, path)
            it.setToolTip(path)
            self.places.addItem(it)
        self.places.itemClicked.connect(lambda it: self.view.navigate(it.data(Qt.UserRole)))

        start = self._start_folder()
        self.view = FolderView(start, self.settings)
        self.view.file_opener = self._files_activated
        self.view.selectionChanged.connect(self._selection_changed)
        self.view.pathChanged.connect(lambda _p: self._update_ok())
        self.view.contextRequested.connect(self._context_menu)
        self.view.menuRequested.connect(lambda b: self._context_menu(None, b.mapToGlobal(b.rect().bottomLeft())))
        for b in (self.view.b_lock, self.view.b_book):
            b.hide()
        split = QSplitter()
        split.addWidget(self.places)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setSizes([180, 720])

        # ----- bottom: name (save), type filter, application choices, buttons
        bottom = QVBoxLayout()
        bottom.setContentsMargins(10, 6, 10, 10)
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("Nom du fichier"))
        if r.save and not r.save_files:
            row.addWidget(QLabel(tr("Nom :")))
            name = r.current_name or os.path.basename(r.current_file)
            self.name.setText(name)
            self.name.textChanged.connect(self._update_ok)
            self.name.returnPressed.connect(self._accept)
            row.addWidget(self.name, 1)
            QTimer.singleShot(0, lambda: self._select_stem())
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
            if not r.save or r.save_files:
                row.addStretch(1)
            row.addWidget(QLabel(tr("Type :")))
            row.addWidget(self.filters)
        if row.count():
            bottom.addLayout(row)
        self.choice_widgets = []
        if r.choices:
            crow = QHBoxLayout()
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
            bottom.addLayout(crow)
        brow = QHBoxLayout()
        self.b_new = QPushButton(color_icon("folder"), tr("Nouveau dossier"))
        self.b_new.clicked.connect(self._new_folder)
        brow.addWidget(self.b_new)
        brow.addStretch(1)
        cancel = QPushButton(tr("Annuler"))
        cancel.clicked.connect(self.reject)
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
        brow.addWidget(cancel)
        brow.addWidget(self.ok)
        bottom.addLayout(brow)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(split, 1)
        lay.addLayout(bottom)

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
            self.resize(960, 600)
        self._update_ok()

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
        if r.save and not r.save_files and len(files) == 1:
            self.name.setText(os.path.basename(files[0]))
        self._update_ok()

    def _update_ok(self, *_):
        r = self.request
        dirs, files = self._selected()
        if r.save and not r.save_files:
            ok = bool(self.name.text().strip())
        elif r.directory:
            ok = bool(self.view.current)
        else:
            ok = bool(files) or len(dirs) == 1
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
