"""The window's ties with the desktop: starting Kestrel again (new window, restart), installing
it, and being the desktop's file manager (org.freedesktop.FileManager1 requests such as
Firefox's "Show in folder", see fm1.py)."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

from PySide6.QtDBus import QDBusConnection
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from . import fm1, portal
from .core import APP_NAME, HOME, InstallDialog, install, pretty_path, uninstall
from .i18n import tr


class DesktopMixin:
    """MainWindow's part that deals with the desktop and other processes."""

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

    def _start_kestrel(self, args: list[str], keep_language: bool = True) -> bool:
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
            paths = [p for p in paths if os.path.lexists(p)]
            if not paths:
                return
            self.bring_to_front(startup_id)
            from .properties import PropertiesDialog
            PropertiesDialog(self, paths).show()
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
        self._start_kestrel(["--no-session", path])

    def restart(self):
        """Close this window (saving its session) and start Kestrel again: used to apply the
        language. A window opened without session restore reopens its folders."""
        args = []
        if self.no_session:
            args = ["--no-session"] + [v.current for v in self.panes[0].views()]
        if self.close():
            self._start_kestrel(args, keep_language=False)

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

    def set_file_chooser(self, on: bool):
        """Serve the file dialogs ("Open…", "Save as…") of the applications that ask the desktop
        portal for them (GTK and Flatpak applications, Firefox…), or give them back to the desktop."""
        cmd, env = self.launch_command()
        try:
            changed = portal.set_enabled(on, cmd, env)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.settings.setValue(portal.SETTING, on)
        if changed and not portal.restart_portal():
            self.toast(tr("Le changement s'appliquera à la prochaine session"))
            return
        self.toast(tr("Les autres applications choisissent leurs fichiers avec Kestrel") if on
                   else tr("Les autres applications retrouvent le sélecteur de fichiers du bureau"))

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
