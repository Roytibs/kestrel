"""Kestrel — the path bar: clickable breadcrumbs that turn into an editable address."""
from __future__ import annotations

import os

from PySide6.QtCore import QDir, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCompleter, QFileSystemModel, QHBoxLayout, QLineEdit, QMenu,
                               QStackedWidget, QToolButton, QWidget)

from .core import HOME, natural_key
from .i18n import tr
from .look import T, icon_for, ui_icon


# --------------------------------------------------------------------------
# Fil d'Ariane
# --------------------------------------------------------------------------
class PathBar(QStackedWidget):
    """Breadcrumb address bar: clickable path segments with subfolder drop-down menus,
    collapsing into an overflow menu; switches to an editable line edit on click."""
    navigateRequested = Signal(str)
    networkRequested = Signal(str)   # a typed network address (smb://…, \\\\nas\\share)

    def __init__(self):
        """Build the breadcrumb widget and the path line edit with directory completion."""
        super().__init__()
        self.path = ""
        self.crumbs = QWidget()
        self.crumbs.setCursor(Qt.IBeamCursor)
        self.lay = QHBoxLayout(self.crumbs)
        self.lay.setContentsMargins(2, 0, 2, 0)
        self.lay.setSpacing(0)
        self.edit = QLineEdit()
        self.edit.setObjectName("pathEdit")
        comp_model = QFileSystemModel(self)
        comp_model.setFilter(QDir.AllDirs | QDir.NoDotAndDotDot)
        comp_model.setRootPath("/")
        comp = QCompleter(comp_model, self)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        self.edit.setCompleter(comp)
        self.edit.returnPressed.connect(self._entered)
        self.edit.installEventFilter(self)
        self.crumbs.installEventFilter(self)
        self.addWidget(self.crumbs)
        self.addWidget(self.edit)
        self.setFixedHeight(30)
        self._buttons: list[QWidget] = []
        self._overflow = None

    def segments(self, path: str):
        """Split a path into (label, path) crumbs, rooted at home or at the computer root."""
        from . import trash
        if trash.is_trash_view(path):
            return [(tr("Corbeille"), path)]
        net = self._network_root(path)
        if net is not None:   # a network place: its name, not $XDG_RUNTIME_DIR/kio-fuse-…
            label, root = net
            segs, base = [(label, root)], root
            for part in [p for p in path[len(root):].split("/") if p]:
                base = base + "/" + part
                segs.append((part, base))
            return segs
        if path == HOME or path.startswith(HOME + "/"):
            segs = [(os.path.basename(HOME) or tr("Dossier personnel"), HOME)]
            rest = path[len(HOME):].strip("/")
            base = HOME
        else:
            segs = [(tr("Ordinateur"), "/")]
            rest = path.strip("/")
            base = ""
        for part in [p for p in rest.split("/") if p]:
            base = base + "/" + part
            segs.append((part, base))
        return segs

    def _network_root(self, path: str):
        """(name, local root) of the network place holding path, or None (network.py)."""
        if "/kio-fuse-" not in path:
            return None
        from . import network
        from PySide6.QtCore import QSettings
        from .core import APP_NAME
        return network.crumb_root(path, network.load(QSettings(APP_NAME, APP_NAME)))

    def set_path(self, path: str):
        """Rebuild the breadcrumb buttons and separators for a new path."""
        self.path = path
        while self.lay.count():
            it = self.lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._buttons = []
        segs = self.segments(path)
        self._overflow = QToolButton()
        self._overflow.setObjectName("crumb")
        self._overflow.setText("…")
        self._overflow.setPopupMode(QToolButton.InstantPopup)
        self._overflow.setCursor(Qt.ArrowCursor)
        self._overflow.setMenu(QMenu(self._overflow))
        self.lay.addWidget(self._overflow)
        for i, (label, p) in enumerate(segs):
            b = QToolButton()
            b.setObjectName("crumbLast" if i == len(segs) - 1 else "crumb")
            b.setText(label)
            b.setCursor(Qt.ArrowCursor)
            b.setToolTip(p)
            b.clicked.connect(lambda _=False, p=p: self.navigateRequested.emit(p))
            group = [b]
            self.lay.addWidget(b)
            if i < len(segs) - 1 or self._has_subdirs(p):
                s = QToolButton()
                s.setObjectName("crumbSep")
                s.setIcon(ui_icon("chev-right", T["dim"]))
                s.setIconSize(QSize(14, 14))
                s.setCursor(Qt.ArrowCursor)
                s.setPopupMode(QToolButton.InstantPopup)
                m = QMenu(s)
                m.aboutToShow.connect(lambda m=m, p=p: self._fill_subdirs(m, p))
                s.setMenu(m)
                self.lay.addWidget(s)
                group.append(s)
            self._buttons.append((label, p, group))
        self.lay.addStretch(1)
        self.setCurrentIndex(0)
        QTimer.singleShot(0, self._fit)

    @staticmethod
    def _has_subdirs(p):
        """Tell whether a folder has at least one visible subfolder."""
        try:
            with os.scandir(p) as it:
                return any(e.is_dir() and not e.name.startswith(".") for e in it)
        except OSError:
            return False

    def _fill_subdirs(self, menu: QMenu, path: str):
        """Fill a separator's menu with the subfolders of a path."""
        menu.clear()
        try:
            dirs = sorted((e for e in os.scandir(path) if e.is_dir() and not e.name.startswith(".")),
                          key=lambda e: natural_key(e.name))
        except OSError:
            dirs = []
        for e in dirs[:400]:
            a = menu.addAction(icon_for(e.path, True), e.name)
            a.triggered.connect(lambda _=False, p=e.path: self.navigateRequested.emit(p))
        if not dirs:
            menu.addAction(tr("(aucun sous-dossier)")).setEnabled(False)

    def resizeEvent(self, ev):
        """Refit the crumbs to the new width."""
        super().resizeEvent(ev)
        self._fit()

    def _fit(self):
        """Hide leading crumbs that don't fit and list them in the overflow menu."""
        if not self._buttons or self._overflow is None:
            return
        avail = self.width() - 30
        for _, _, g in self._buttons:
            for w in g:
                w.show()
        widths = [sum(w.sizeHint().width() for w in g) for _, _, g in self._buttons]
        hidden = []
        total = sum(widths)
        i = 0
        while total > avail and i < len(self._buttons) - 1:
            for w in self._buttons[i][2]:
                w.hide()
            total -= widths[i]
            hidden.append(self._buttons[i])
            i += 1
        self._overflow.setVisible(bool(hidden))
        m = self._overflow.menu()
        m.clear()
        for label, p, _ in hidden:
            a = m.addAction(icon_for(p, True), label)
            a.triggered.connect(lambda _=False, p=p: self.navigateRequested.emit(p))

    def start_edit(self):
        """Switch to the editable text field, with the current path selected."""
        self.edit.setText(self.path)
        self.setCurrentIndex(1)
        self.edit.setFocus()
        self.edit.selectAll()

    def _entered(self):
        """Navigate to the typed path and return to breadcrumb mode."""
        text = self.edit.text().strip()
        self.setCurrentIndex(0)
        if not text:
            return
        from . import network
        if network.is_address(text):
            self.networkRequested.emit(text)
            return
        p = os.path.expanduser(text)
        if not os.path.isabs(p):
            p = os.path.join(self.path, p)
        self.navigateRequested.emit(p)

    def eventFilter(self, obj, ev):
        """Enter edit mode on click; leave it on Escape or focus loss."""
        if obj is self.crumbs and ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self.start_edit()
            return True
        if obj is self.edit:
            if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
                self.setCurrentIndex(0)
                return True
            if ev.type() == QEvent.FocusOut and not (self.edit.completer() and self.edit.completer().popup().isVisible()):
                QTimer.singleShot(0, lambda: self.setCurrentIndex(0))
        return super().eventFilter(obj, ev)
