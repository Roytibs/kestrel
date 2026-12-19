"""Kestrel — file commands of the main window: clipboard, copy / move / trash / delete in the
background, new items, rename, archives and devices, as a mixin of MainWindow."""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import QMimeData, QMimeDatabase, Qt, QThread, QTimer, QUrl
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QPushButton, QHBoxLayout, QInputDialog, QLineEdit,
                               QMessageBox, QProgressDialog)

from .core import (APP_NAME, HOME, BatchRenameDialog, clean_env, FileOpWorker, OpBridge,
                   open_terminal, unique_dest)
from .opdialog import FileOpDialog
from .properties import AppChooser, PropertiesDialog, set_default_app
from . import archive, devices
from .look import services


class FileActionsMixin:
    """File, archive and device commands of MainWindow (see app.py)."""

    # ----- périphériques
    def launch_detached(self, cmd):
        """Run an external command detached from Kestrel."""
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
            thread.wait(2000)   # really stopped: a QThread destroyed while running aborts Kestrel
            thread.deleteLater()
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

    def stop_workers(self, timeout_ms: int = 10000):
        """Cancel the file operations still running and wait for their threads (a cancelled
        copy removes its partial file before it stops)."""
        for thread, worker, _bridge in list(self._workers):
            worker.cancelled = True
            if hasattr(worker, "paused"):
                worker.paused = False
        for thread, _worker, _bridge in list(self._workers):
            thread.quit()
            thread.wait(timeout_ms)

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
            thread.wait(2000)   # really stopped: a QThread destroyed while running aborts Kestrel
            thread.deleteLater()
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
