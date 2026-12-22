"""Kestrel — the Options window: settings grouped by category, applied as soon as they change.

Each setting goes through the same code as its action (the window's toggle methods), so the
menus, the palette and this window stay in step. Settings that only take effect at the next
start (theme, title bar, GPU rendering) say so next to them.
"""
from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton, QRadioButton,
                               QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from . import look, roles
from .i18n import LANG, LANGUAGES, resolve_language, tr
from .widgets import shortcut_text
from .look import ui_icon

if TYPE_CHECKING:
    from .app import MainWindow


class _Page(QScrollArea):
    """One category: a title, then setting rows, scrolling if needed."""

    def __init__(self, title: str):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(26, 22, 26, 22)
        self.lay.setSpacing(6)
        t = QLabel(title)
        t.setObjectName("optionsTitle")
        self.lay.addWidget(t)
        self.lay.addSpacing(8)
        self.setWidget(body)

    def heading(self, text: str):
        """A small section heading inside the page."""
        self.lay.addSpacing(12)
        h = QLabel(text)
        h.setObjectName("optionsHeading")
        self.lay.addWidget(h)

    def note(self, text: str) -> QLabel:
        """A dim explanation line."""
        n = QLabel(text)
        n.setObjectName("optionsNote")
        n.setWordWrap(True)
        self.lay.addWidget(n)
        return n

    def switch(self, text: str, on: bool, slot, note: str = "") -> QCheckBox:
        """An on/off row; slot(bool) runs when it changes."""
        row = QHBoxLayout()
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        sw = QCheckBox()
        sw.setObjectName("switch")
        sw.setCursor(Qt.PointingHandCursor)
        sw.setChecked(on)
        sw.toggled.connect(slot)
        lbl.mousePressEvent = lambda _e, sw=sw: sw.toggle()   # the label toggles too
        row.addWidget(lbl, 1)
        row.addWidget(sw)
        self.lay.addSpacing(4)
        self.lay.addLayout(row)
        if note:
            self.note(note)
        return sw

    def choice(self, options: list[tuple[str, str]], current: str, slot) -> QButtonGroup:
        """Radio buttons for (value, label) options; slot(value) runs on a new choice."""
        group = QButtonGroup(self)
        box = QVBoxLayout()
        box.setSpacing(4)
        for value, label in options:
            rb = QRadioButton(label)
            rb.setCursor(Qt.PointingHandCursor)
            rb.setChecked(value == current)
            rb.toggled.connect(lambda on, v=value: on and slot(v))
            group.addButton(rb)
            box.addWidget(rb)
        self.lay.addLayout(box)
        return group

    def button(self, text: str, icon: str, slot) -> QPushButton:
        b = QPushButton(ui_icon(icon), text)
        b.clicked.connect(slot)
        row = QHBoxLayout()
        row.addWidget(b)
        row.addStretch(1)
        self.lay.addSpacing(4)
        self.lay.addLayout(row)
        return b

    def end(self):
        self.lay.addStretch(1)


class OptionsDialog(QDialog):
    """Categories on the left, their settings on the right; changes apply immediately."""

    def _language(self, value: str):
        """Store the language; offer to restart when it differs from the one in use."""
        self.win.settings.setValue("language", value)
        self.restart_btn.setVisible(resolve_language(value) != LANG)

    def _restart(self):
        """Restart Kestrel in the chosen language, reopening the same tabs."""
        self.close()
        self.win.restart()

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(tr("Options"))
        self.setObjectName("options")
        self.resize(720, 500)
        s = win.settings
        self.cats = QListWidget()
        self.cats.setObjectName("optionsCats")
        self.cats.setFixedWidth(190)
        self.cats.setIconSize(QSize(18, 18))
        self.cats.setSpacing(1)
        self.pages = QStackedWidget()

        # --- Général
        p = _Page(tr("Général"))
        p.switch(tr("Afficher les fichiers cachés"), s.value("showHidden", False, bool), self._hidden,
                 tr("Les fichiers et dossiers dont le nom commence par un point."))
        p.switch(tr("Mélanger dossiers et fichiers"), win.view().proxy.mixed, self._mixed,
                 tr("Sinon, les dossiers sont listés avant les fichiers."))
        p.switch(tr("Afficher les aperçus des fichiers"), look.PREVIEWS["on"], self._previews,
                 tr("Miniatures des images, vidéos et documents à la place des icônes."))
        p.heading(tr("Langue"))
        lang = str(s.value("language", "auto") or "auto")
        p.choice([(key, name or tr("Automatique (langue du système)")) for key, name in LANGUAGES],
                 lang if lang in dict(LANGUAGES) else "auto", self._language)
        p.note(tr("Appliquée au prochain démarrage."))
        self.restart_btn = p.button(tr("Redémarrer maintenant"), "refresh", self._restart)
        self.restart_btn.setVisible(False)
        p.end()
        self._add(p, "general", tr("Général"), "folder")

        # --- Apparence
        p = _Page(tr("Apparence"))
        p.heading(tr("Thème"))
        p.choice([("dark", tr("Sombre")), ("light", tr("Clair"))], "dark" if s.value("dark", True, bool) else "light",
                 lambda v: win.set_theme(v == "dark"))
        p.heading(tr("Inspecteur"))
        p.choice([("right", tr("À droite")), ("bottom", tr("En bas"))], win.inspector_pos, self._inspector_pos)
        p.heading(tr("Fenêtre"))
        p.switch(tr("Utiliser la barre de titre du système"), s.value("nativeFrame", False, bool),
                 lambda on: self._restart_setting("nativeFrame", "nativeframe", on),
                 tr("Au lieu des onglets dans la barre de titre. Appliqué au prochain démarrage."))
        p.switch(tr("Rendu par la carte graphique (expérimental)"), s.value("gpuRender", False, bool),
                 lambda on: self._restart_setting("gpuRender", "gpurender", on),
                 tr("Appliqué au prochain démarrage. En cas de problème, lancez Kestrel avec QT_WIDGETS_RHI=0."))
        p.end()
        self._add(p, "appearance", tr("Apparence"), "theme")

        # --- Défilement
        p = _Page(tr("Défilement"))
        p.switch(tr("Défilement animé"), look.SCROLL["smooth"], self._smooth)
        p.heading(tr("Vitesse"))
        p.choice([("slow", tr("Lente")), ("normal", tr("Normale")), ("fast", tr("Rapide"))],
                 s.value("scrollSpeed", "normal"), lambda v: self._scroll("scrollSpeed", v))
        p.heading(tr("Durée de l'animation"))
        p.choice([("short", tr("Courte")), ("normal", tr("Normale")), ("long", tr("Longue (moins de flou)"))],
                 s.value("scrollAnim", "normal"), lambda v: self._scroll("scrollAnim", v))
        p.end()
        self._add(p, "scrolling", tr("Défilement"), "scroll")

        # --- Raccourcis
        p = _Page(tr("Raccourcis clavier"))
        p.note(tr("Chaque commande peut recevoir le raccourci de votre choix ; les conflits sont signalés."))
        p.button(tr("Modifier les raccourcis…"), "keyboard", win.edit_shortcuts)
        k = shortcut_text(win.acts.get("palette"))
        p.note(tr("Toutes les commandes et leurs raccourcis sont aussi dans la palette ({key}).", key=k) if k
               else tr("Toutes les commandes et leurs raccourcis sont aussi dans la palette."))
        p.end()
        self._add(p, "shortcuts", tr("Raccourcis"), "keyboard")

        # --- Système
        p = _Page(tr("Système"))
        p.heading(tr("Index « Aller à »"))
        k = shortcut_text(win.acts.get("goto"))
        p.note(tr("Kestrel indexe votre dossier personnel et les disques montés pour « Aller à » ({key}).", key=k) if k
               else tr("Kestrel indexe votre dossier personnel et les disques montés pour « Aller à »."))
        p.button(tr("Reconstruire l'index"), "refresh", win.reindex)
        p.heading(tr("Intégration au bureau"))
        name = roles.handler_name()
        on = s.value("defaultFileManager", False, bool)
        p.note(tr("Explorateur de fichiers par défaut : {name}.", name="Kestrel" if on else name)
               if (name or on) else tr("Explorateur de fichiers par défaut : non défini."))
        p.note(tr("Il se choisit dans les paramètres du bureau. Quand c'est Kestrel, il ouvre aussi les "
                  "dossiers demandés par les autres applications (« Afficher dans le dossier » de "
                  "Firefox…) et leurs fenêtres « Ouvrir… » et « Enregistrer sous… » (applications GTK "
                  "et Flatpak, Firefox… ; les applications KDE gardent la leur). Quand c'en est un "
                  "autre, tout revient au bureau."))
        cmd = roles.settings_command()
        if cmd:
            p.button(tr("Choisir l'explorateur par défaut…"), "app", lambda: subprocess.Popen(
                cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        p.button(tr("Installer / intégrer au système…"), "download", lambda: win.offer_install(force=True))
        p.button(tr("Désinstaller Kestrel"), "trash", win.do_uninstall)
        p.end()
        self._add(p, "system", tr("Système"), "app")

        self.cats.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.cats.setCurrentRow(0)
        close = QPushButton(tr("Fermer"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 12, 12)
        right.addWidget(self.pages, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)
        right.addLayout(bottom)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.cats)
        lay.addLayout(right, 1)

    def _add(self, page: _Page, key: str, name: str, icon: str):
        self.pages.addWidget(page)
        it = QListWidgetItem(ui_icon(icon), name)
        it.setData(Qt.UserRole, key)
        it.setSizeHint(QSize(0, 36))
        self.cats.addItem(it)

    def open_page(self, name: str):
        """Show a category, by its key (general, appearance, scrolling, shortcuts, system) or the
        name it is shown with."""
        for i in range(self.cats.count()):
            it = self.cats.item(i)
            if name in (it.data(Qt.UserRole), it.text()):
                self.cats.setCurrentRow(i)

    # ----- settings, through the window's own code
    def _hidden(self, on):
        self.win.acts["hidden"].setChecked(on)
        self.win.toggle_hidden(on)

    def _mixed(self, on):
        for pane in self.win.panes:
            for v in pane.views():
                if v.proxy.mixed != on:
                    v._toggle_mixed()

    def _previews(self, on):
        self.win.acts["previews"].setChecked(on)
        self.win.toggle_previews(on)

    def _inspector_pos(self, pos):
        if self.win.inspector_pos != pos:
            self.win.toggle_inspector_pos()

    def _restart_setting(self, key, act, on):
        self.win.settings.setValue(key, on)
        self.win.acts[act].setChecked(on)

    def _smooth(self, on):
        self.win.acts["smoothscroll"].setChecked(on)
        self.win.toggle_smooth_scroll(on)

    def _scroll(self, key, val):
        self.win.set_scroll(key, val)
        if f"{key}_{val}" in self.win.acts:
            self.win.acts[f"{key}_{val}"].setChecked(True)
