"""Kestrel — customisable keyboard shortcuts: storage in the settings and the editing dialog.

Each action keeps its built-in shortcuts (``defaults``). A changed action is stored under
``shortcuts/<action key>`` as a JSON list of the portable texts of its sequences (an empty
list means "no shortcut"); actions not stored use their defaults. Older versions joined the
texts with ";", which a ";" key made ambiguous: such values are still read.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout,
                               QHeaderView, QKeySequenceEdit, QLabel, QLineEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from .i18n import tr
from .look import T, ui_icon

GROUP = "shortcuts"


def _text(seqs) -> str:
    return ";".join(s.toString(QKeySequence.PortableText) for s in seqs if not s.isEmpty())


def _store(seqs) -> str:
    """The stored value: a JSON list, so that no key (";" "+" ",") can be mistaken for a separator."""
    return json.dumps([s.toString(QKeySequence.PortableText) for s in seqs if not s.isEmpty()])


def _seqs(text: str) -> list[QKeySequence]:
    """Sequences from a stored value: a JSON list, or the older ";"-joined text."""
    if text.startswith("["):
        try:
            return [QKeySequence(t) for t in json.loads(text) if isinstance(t, str) and t]
        except ValueError:
            pass
    # older text: an empty piece after "Ctrl+" was the ";" key itself ("Ctrl+;" → "Ctrl+", "")
    out = []
    for piece in text.split(";"):
        if piece:
            out.append(piece)
        elif out and out[-1].endswith("+"):
            out[-1] += ";"
    return [QKeySequence(t) for t in out]


def stored(settings: QSettings) -> dict[str, list[QKeySequence]]:
    """The user's shortcuts, by action key (only the changed actions)."""
    settings.beginGroup(GROUP)
    try:
        return {k: _seqs(str(settings.value(k, "") or "")) for k in settings.childKeys()}
    finally:
        settings.endGroup()


def apply(acts: dict, defaults: dict, settings: QSettings):
    """Give every action its custom shortcuts, or its defaults."""
    custom = stored(settings)
    for key, act in acts.items():
        if key in custom:
            act.setShortcuts(custom[key])
        else:
            act.setShortcuts(defaults.get(key, []))


def save(settings: QSettings, chosen: dict[str, list[QKeySequence]], defaults: dict):
    """Store the actions whose shortcuts differ from the defaults (and forget the others)."""
    settings.remove(GROUP)
    settings.beginGroup(GROUP)
    for key, seqs in chosen.items():
        if _text(seqs) != _text(defaults.get(key, [])):
            settings.setValue(key, _store(seqs))
    settings.endGroup()


def conflicts(chosen: dict[str, list[QKeySequence]]) -> dict[str, list[str]]:
    """Shortcut text -> action keys, for the shortcuts given to more than one action."""
    users: dict[str, list[str]] = {}
    for key, seqs in chosen.items():
        for s in seqs:
            if not s.isEmpty():
                users.setdefault(s.toString(QKeySequence.PortableText), []).append(key)
    return {t: keys for t, keys in users.items() if len(keys) > 1}


class ShortcutsDialog(QDialog):
    """Table of every action with its shortcut. Click a shortcut and press the new keys;
    the cross removes it. Conflicts are shown in red and block saving."""

    def __init__(self, parent, acts: dict, defaults: dict, settings: QSettings):
        super().__init__(parent)
        self.setWindowTitle(tr("Raccourcis clavier"))
        self.resize(640, 620)
        self.acts, self.defaults, self.settings = acts, defaults, settings
        # one primary sequence editable; the other built-in ones are kept and listed
        self.keys = sorted(acts, key=lambda k: acts[k].text().replace("&", "").lower())
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Chercher une action ou un raccourci…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.table = QTableWidget(len(self.keys), 3)
        self.table.setHorizontalHeaderLabels([tr("Action"), tr("Raccourci"), tr("Aussi")])
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.Fixed)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        h.resizeSection(1, 190)
        self.edits: dict[str, QKeySequenceEdit] = {}
        self.extra: dict[str, list[QKeySequence]] = {}
        for r, key in enumerate(self.keys):
            act = self.acts[key]
            name = QTableWidgetItem(act.icon(), act.text().replace("&", ""))
            self.table.setItem(r, 0, name)
            seqs = act.shortcuts()
            ed = QKeySequenceEdit(seqs[0] if seqs else QKeySequence())
            ed.setMaximumSequenceLength(1)
            ed.setClearButtonEnabled(True)
            line = ed.findChild(QLineEdit)
            if line is not None:
                line.setPlaceholderText(tr("Aucun"))   # Qt's own text is English
            ed.keySequenceChanged.connect(self._check)
            self.edits[key] = ed
            self.extra[key] = list(seqs[1:])
            self.table.setCellWidget(r, 1, ed)
            more = QTableWidgetItem(", ".join(s.toString(QKeySequence.NativeText) for s in seqs[1:]))
            more.setForeground(QColor(T["dim"]))
            if seqs[1:]:
                more.setToolTip(tr("Cliquer pour retirer ces raccourcis"))
            self.table.setItem(r, 2, more)
        self.table.cellClicked.connect(self._drop_extra)
        self.status = QLabel()
        self.status.setObjectName("shortcutStatus")   # dim, or red on a clash (stylesheet)
        self.status.setWordWrap(True)
        reset = QPushButton(ui_icon("refresh"), tr("Valeurs par défaut"))
        reset.setToolTip(tr("Remettre tous les raccourcis d'origine"))
        reset.clicked.connect(self._reset)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText(tr("Enregistrer"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("Annuler"))
        self.ok = bb.button(QDialogButtonBox.Save)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(reset)
        bottom.addStretch(1)
        bottom.addWidget(bb)
        lay = QVBoxLayout(self)
        lay.addWidget(self.search)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.status)
        lay.addLayout(bottom)
        self._check()

    def chosen(self) -> dict[str, list[QKeySequence]]:
        """Action key -> its shortcuts as currently set in the dialog."""
        out = {}
        for key, ed in self.edits.items():
            first = ed.keySequence()
            out[key] = ([first] if not first.isEmpty() else []) + [
                s for s in self.extra[key] if s != first]
        return out

    def _check(self, *_):
        """Show conflicts in red and allow saving only without them."""
        clash = conflicts(self.chosen())
        bad = {k for keys in clash.values() for k in keys}
        for r, key in enumerate(self.keys):
            it = self.table.item(r, 0)
            it.setData(Qt.ForegroundRole, QColor("#e5534b") if key in bad else None)   # None: the theme's text
        if clash:
            t, keys = next(iter(clash.items()))
            names = tr(" et ").join(tr("« {action} »", action=self.acts[k].text().replace("&", "")) for k in keys)
            self.status.setText(tr("{shortcut} est donné à {actions}.",
                                   shortcut=QKeySequence(t).toString(QKeySequence.NativeText), actions=names))
            self._set_clash(True)
        else:
            self.status.setText(tr("Cliquez sur un raccourci puis appuyez sur les nouvelles touches."))
            self._set_clash(False)
        self.ok.setEnabled(not clash)

    def _set_clash(self, on: bool):
        """Color the status line through the stylesheet (dim, or red on a clash)."""
        if self.status.property("clash") != on:
            self.status.setProperty("clash", on)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)

    def retheme(self):
        """Called after a theme change: recolor the dim cells (the rest follows the stylesheet)."""
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 2)
            if it is not None:
                it.setForeground(QColor(T["dim"]))

    def _drop_extra(self, row, col):
        """A click in the "Aussi" column removes that action's other shortcuts."""
        if col == 2 and self.extra[self.keys[row]]:
            self.extra[self.keys[row]] = []
            self.table.item(row, 2).setText("")
            self.table.item(row, 2).setToolTip("")
            self._check()

    def _filter(self, text):
        t = text.strip().lower()
        for r, key in enumerate(self.keys):
            hay = (self.table.item(r, 0).text() + " " + self.edits[key].keySequence().toString(
                QKeySequence.NativeText) + " " + self.table.item(r, 2).text()).lower()
            self.table.setRowHidden(r, bool(t) and t not in hay)

    def _reset(self):
        for key, ed in self.edits.items():
            d = self.defaults.get(key, [])
            self.extra[key] = list(d[1:])
            ed.blockSignals(True)
            ed.setKeySequence(d[0] if d else QKeySequence())
            ed.blockSignals(False)
            r = self.keys.index(key)
            self.table.item(r, 2).setText(", ".join(s.toString(QKeySequence.NativeText) for s in d[1:]))
        self._check()

    def _save(self):
        save(self.settings, self.chosen(), self.defaults)
        apply(self.acts, self.defaults, self.settings)
        self.accept()
