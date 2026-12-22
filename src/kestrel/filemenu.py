"""Kestrel — the context menu of files and folders and its submenus (open with, compress,
extract, tags, share), as a mixin of MainWindow."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

from PySide6.QtCore import QMimeDatabase, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox

from .core import APP_NAME, clean_env, open_terminal
from . import archive, tags
from .i18n import tr, tr_n
from .look import ui_icon
from .folderview import FolderView
from .pickers import ActionPopup


class FileMenuMixin:
    """Context menus of MainWindow (see app.py)."""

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
        from . import trash
        if v.model.trash_view and all(trash.info_file(p) for p in paths):
            # trashed items: put back, open to look, copy out, or delete for good
            return [a["restore"], None, a["open"], a["copy"], a["copypath"], None, a["delete"], None, a["props"]]
        items = []
        if all_dirs:
            items += [a["open"], a["opentab"],
                      T_(tr("Ouvrir dans une nouvelle fenêtre"), lambda: [self.open_in_window(p) for p in paths], "window"),
                      T_(tr("Ouvrir dans le panneau scindé"), lambda: self.open_in_split(paths[0]), "columns")]
        else:
            mt = QMimeDatabase().mimeTypeForFile(paths[0])
            from .properties import default_app
            app = default_app(mt.name())
            if app is not None:
                items.append(T_(tr("Ouvrir avec {app}", app=app.name), lambda: self._launch_app(app, paths), qicon=app.qicon()))
            else:
                items.append(a["open"])
        items.append(T_(tr("Ouvrir avec"), menu=self._open_with_menu(paths, holder), icon="app"))
        items += [None, a["cut"], a["copy"], a["copypath"], a["dup"], a["rename"]]
        if len(paths) > 1:
            items.append(a["batch"])
        items += [None, a["trash"], a["delete"], None]
        term_dir = paths[0] if os.path.isdir(paths[0]) else os.path.dirname(paths[0])
        items.append(T_(tr("Ouvrir un terminal ici"), lambda: self._terminal_at(term_dir), "terminal"))
        items.append(T_(tr("Déplacer vers un nouveau dossier…"), lambda: self.move_to_new_folder(paths), "folder-move"))
        items.append(T_(tr("Compresser"), menu=self._compress_menu(paths, holder), icon="archive"))
        if all(archive.is_archive(p) for p in paths):
            items.append(T_(tr("Extraire"), menu=self._extract_menu(paths, holder), icon="extract"))
        if tags.supported(paths[0]) and not any(os.path.islink(p) for p in paths):
            items.append(T_(tr("Attribuer des étiquettes"), menu=self._tags_menu(paths, holder), icon="tag"))
        share = self._share_menu(paths, holder)
        if share is not None:
            items.append(T_(tr("Partager"), menu=share, icon="share"))
        if all_dirs:
            items.append(a["bookmark"])
        items += [None, a["props"]]
        return items

    def _launch_app(self, app, paths):
        """Launch an application on paths, warning on failure."""
        if not app.launch(paths):
            QMessageBox.warning(self, APP_NAME, tr("Impossible de lancer {app}.", app=app.name))

    def _terminal_at(self, path):
        """Open a terminal in path."""
        if not open_terminal(path):
            QMessageBox.information(self, APP_NAME, tr("Aucun terminal trouvé."))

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
            act = m.addAction(app.qicon(), app.name + (tr("  (par défaut)") if dflt is not None and app.id == dflt.id else ""))
            act.triggered.connect(lambda _=False, app=app: QTimer.singleShot(0, lambda: self._launch_app(app, paths)))
        if rec:
            m.addSeparator()
        m.addAction(ui_icon("app"), tr("Autre application…")).triggered.connect(
            lambda: QTimer.singleShot(0, self.open_with))
        return m

    def _compress_menu(self, paths, holder):
        """Build the "Compress" submenu (one entry per format, plus a dialog)."""
        m = self._menu(holder)
        base = archive.default_archive_name(paths)
        for fmt, label in archive.compress_formats():
            m.addAction(ui_icon("archive"), tr("Ici ({name})", name=f"{base}.{fmt}")).triggered.connect(
                lambda _=False, fmt=fmt: QTimer.singleShot(0, lambda: self.compress(paths, fmt)))
        m.addSeparator()
        m.addAction(ui_icon("archive"), tr("Compresser vers…")).triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self.compress_dialog(paths)))
        return m

    def _extract_menu(self, paths, holder):
        """Build the "Extract" submenu."""
        m = self._menu(holder)
        here = os.path.dirname(paths[0])
        m.addAction(ui_icon("extract"), tr("Extraire ici (sous-dossier si nécessaire)")).triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self.extract(paths, here, "auto")))
        names = [archive.archive_stem(p) for p in paths]
        label = (tr("Extraire dans un dossier « {name} »", name=names[0]) if len(names) == 1
                 else tr("Extraire dans un dossier au nom de chaque archive"))
        m.addAction(ui_icon("folder-plus"), label).triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self.extract(paths, here, "always")))
        m.addSeparator()
        m.addAction(ui_icon("folder"), tr("Extraire vers…")).triggered.connect(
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
            act = m.addAction(t.replace("&", "&&"))
            act.setCheckable(True)
            act.setChecked(t in on_all)
            act.toggled.connect(lambda on, t=t: self._apply_tag(paths, t, on))
        if known:
            m.addSeparator()
        m.addAction(ui_icon("plus"), tr("Nouvelle étiquette…")).triggered.connect(
            lambda: QTimer.singleShot(0, lambda: self._new_tag(paths)))
        return m

    def _apply_tag(self, paths, tag, on):
        """Add or remove a tag on paths."""
        errors = tags.toggle_tag(paths, tag, on)
        if errors:
            QMessageBox.warning(self, APP_NAME, tr("Étiquette non appliquée :") + "\n\n" + "\n".join(errors[:10]))
        else:
            self.toast(tr("Étiquette « {tag} » ajoutée", tag=tag) if on else tr("Étiquette « {tag} » retirée", tag=tag))

    def _new_tag(self, paths):
        """Ask for a new tag name, remember it and apply it."""
        name, ok = QInputDialog.getText(self, tr("Nouvelle étiquette"), tr("Nom de l'étiquette :"))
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
            m.addAction(ui_icon("mail"), tr("Envoyer par courriel…")).triggered.connect(
                lambda: QTimer.singleShot(0, lambda: self._send_mail(files)))
        for dev_id, name in self._kdeconnect_devices():
            m.addAction(ui_icon("phone"), tr("Envoyer vers {device} (KDE Connect)", device=name.replace("&", "&&"))).triggered.connect(
                lambda _=False, d=dev_id, n=name: QTimer.singleShot(0, lambda: self._send_kdeconnect(d, n, files)))
        m.addAction(ui_icon("copy"), tr("Copier le chemin")).triggered.connect(lambda: self.acts["copypath"].trigger())
        return m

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
        cmd = ["xdg-email"]
        for f in files:
            cmd += ["--attach", f]
        try:
            subprocess.Popen(cmd, env=clean_env(), start_new_session=True)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))

    def _send_kdeconnect(self, dev_id, name, files):
        """Send files to a KDE Connect device."""
        for f in files:
            subprocess.Popen(["kdeconnect-cli", "-d", dev_id, "--share", f], env=clean_env(), start_new_session=True)
        self.toast(tr_n(len(files), "{n} fichier envoyé vers {device}", "{n} fichiers envoyés vers {device}", device=name))

    def open_in_split(self, path):
        """Open path in the second pane, opening the split if needed."""
        if not self.panes[1].isVisible():
            self.acts["split"].setChecked(True)
            self.toggle_split(True)
        self.panes[1].current_view().navigate(path)
        self.set_active_pane(self.panes[1])
