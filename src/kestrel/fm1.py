"""Kestrel as the desktop's file manager: the org.freedesktop.FileManager1 D-Bus service.

Applications reveal files through this service: Firefox's "Show in folder" calls ShowItems,
others call ShowFolders or ShowItemProperties. When Kestrel is the default file manager (an
option, see set_default()):
- every running Kestrel asks for the service name, queued behind the current owner;
- a D-Bus activation file (~/.local/share/dbus-1/services) makes the bus start Kestrel with
  --dbus-service when no one owns the name. That Kestrel shows no window until the first call;
- folders (inode/directory) open with Kestrel's desktop entry.
The activation file names the command that started this Kestrel; it is rewritten at each start
while the option is on, since an updated AppImage has another file name.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from urllib.parse import unquote, urlparse

from PySide6.QtCore import ClassInfo, QObject, Slot
from PySide6.QtDBus import QDBusConnection, QDBusConnectionInterface, QDBusMessage

INTERFACE = "org.freedesktop.FileManager1"
SERVICE = os.environ.get("KESTREL_FM1_SERVICE", "org.freedesktop.FileManager1")   # tests use another name
OBJECT_PATH = "/org/freedesktop/FileManager1"
SETTING = "defaultFileManager"


def _data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def service_file() -> str:
    """Path of the user's D-Bus activation file for the service (it overrides the system's)."""
    return os.path.join(_data_home(), "dbus-1", "services", SERVICE + ".service")


def to_path(uri: str) -> str | None:
    """Local path of a file:// URI (or of a plain path); None for other schemes."""
    if uri.startswith("/"):
        return uri
    u = urlparse(uri)
    if u.scheme != "file" or u.netloc not in ("", "localhost"):   # another machine's file: not here
        return None
    path = unquote(u.path, errors="surrogateescape")
    return "/" + os.path.normpath(path).lstrip("/") if path.startswith("/") else None


@ClassInfo({"D-Bus Interface": INTERFACE})
class FileManager1(QObject):
    """The exported object. handler(kind, paths, startup_id), kind being "folders", "items"
    or "properties", does the work in the window."""

    def __init__(self, handler):
        super().__init__()
        self.handler = handler

    def _call(self, kind, uris, startup_id):
        paths = [p for p in (to_path(str(u)) for u in uris) if p]
        if paths:
            self.handler(kind, paths, str(startup_id or ""))

    @Slot("QStringList", str)
    def ShowFolders(self, uris, startup_id):  # noqa: N802 (D-Bus names)
        self._call("folders", uris, startup_id)

    @Slot("QStringList", str)
    def ShowItems(self, uris, startup_id):  # noqa: N802
        self._call("items", uris, startup_id)

    @Slot("QStringList", str)
    def ShowItemProperties(self, uris, startup_id):  # noqa: N802
        self._call("properties", uris, startup_id)


_registered = {}


def register(handler) -> bool:
    """Export the object and ask for the service name, queued behind its current owner (the
    name comes to this Kestrel when the owner quits). True if this Kestrel owns it now."""
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    if "obj" not in _registered:
        obj = FileManager1(handler)
        if not bus.registerObject(OBJECT_PATH, obj, QDBusConnection.ExportAllSlots):
            return False
        _registered["obj"] = obj
    reply = bus.interface().registerService(SERVICE, QDBusConnectionInterface.QueueService,
                                            QDBusConnectionInterface.AllowReplacement)
    # PySide6 gives the reply as a plain int (0 not registered, 1 registered, 2 queued)
    return reply.isValid() and int(getattr(reply.value(), "value", reply.value())) == 1


def unregister():
    """Give the name and the object back."""
    bus = QDBusConnection.sessionBus()
    if "obj" in _registered:
        bus.interface().unregisterService(SERVICE)
        bus.unregisterObject(OBJECT_PATH)
        del _registered["obj"]


def owner() -> str:
    """Unique bus name of the service's current owner ("" if none)."""
    reply = QDBusConnection.sessionBus().interface().serviceOwner(SERVICE)
    return reply.value() if reply.isValid() else ""


def owner_pid() -> int:
    """Process id of the service's current owner (0 if none or unknown)."""
    who = owner()
    if not who:
        return 0
    reply = QDBusConnection.sessionBus().interface().servicePid(who)
    try:
        return int(reply.value()) if reply.isValid() else 0
    except (TypeError, ValueError):
        return 0


def background_owner() -> int:
    """Pid of the owner if it is another file manager's windowless helper, started only to
    serve this name (Dolphin's "dolphin --daemon", Nautilus's "--gapplication-service"…): it
    stays until the session ends, so "close it" cannot be asked of the user. 0 otherwise."""
    pid = owner_pid()
    if not pid or pid == os.getpid():
        return 0
    try:
        args = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
    except OSError:
        return 0
    flags = {a.decode(errors="replace") for a in args[1:] if a}
    return pid if flags & {"--daemon", "--gapplication-service"} and "kestrel" not in args[0].decode(errors="replace").lower() else 0


def owner_name() -> str:
    """Process name of the service's current owner ("" if unknown)."""
    iface = QDBusConnection.sessionBus().interface()
    who = owner()
    if not who:
        return ""
    pid = iface.servicePid(who)
    try:
        return open(f"/proc/{pid.value()}/comm", encoding="utf-8").read().strip().capitalize()
    except (OSError, TypeError):
        return ""


def desktop_id() -> str | None:
    """The desktop entry that starts this Kestrel: kestrel.desktop (Kestrel's own install, or
    an AppImage manager's), else the one named by KESTREL_DESKTOP_ID, if it exists."""
    dirs = [_data_home()] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    for name in ("kestrel", os.environ.get("KESTREL_DESKTOP_ID", "")):
        if name and any(os.path.isfile(os.path.join(d, "applications", name + ".desktop")) for d in dirs):
            return name + ".desktop"
    return None


def _service_text(cmd: list[str], env: dict) -> str:
    """Content of the activation file for this launch command (its PYTHONPATH kept)."""
    parts = list(cmd)
    if env.get("PYTHONPATH") and not env.get("APPIMAGE"):
        parts = ["/usr/bin/env", "PYTHONPATH=" + env["PYTHONPATH"]] + parts
    exec_line = " ".join(shlex.quote(p) for p in parts + ["--dbus-service"])
    if env.get("APPIMAGE") and len(parts) == 1:
        # an AppImage deleted by another tool (uninstalled, replaced): the file removes itself
        # instead of failing at every "Show in folder"; the bus then finds the other file
        # managers' service again
        script = f'if [ -e "$0" ]; then exec "$0" --dbus-service; fi ; rm -f {shlex.quote(service_file())} ; exit 1'
        checked = " ".join(shlex.quote(p) for p in ["/bin/sh", "-c", script, parts[0]])
        if "\\" not in checked:   # the .service format reads a backslash as an escape
            exec_line = checked
    return f"[D-BUS Service]\nName={SERVICE}\nExec={exec_line}\n"


def _is_ours(path: str) -> bool:
    try:
        return "--dbus-service" in open(path, encoding="utf-8").read()
    except OSError:
        return False


def drop_stale_service():
    """Remove our activation file (its Kestrel is gone) and have the bus forget it."""
    if _is_ours(service_file()):
        try:
            os.remove(service_file())
        except OSError:
            return
        _reload_bus()


def write_service_file(cmd: list[str], env: dict) -> bool:
    """Write (or refresh) the activation file; True if it changed."""
    path = service_file()
    text = _service_text(cmd, env)
    try:
        if open(path, encoding="utf-8").read() == text:
            return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    _reload_bus()
    return True


def _reload_bus():
    """Have the session bus read the activation files again."""
    QDBusConnection.sessionBus().call(QDBusMessage.createMethodCall(
        "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReloadConfig"))


def _mimeapps() -> str:
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
                        "mimeapps.list")


def _mimeapps_lists() -> list[str]:
    """The mimeapps.list files in the freedesktop lookup order (desktop-specific first)."""
    desktops = [d.lower() for d in (os.environ.get("XDG_CURRENT_DESKTOP") or "").split(":") if d]
    config = [os.path.dirname(_mimeapps())] + (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":")
    data = [_data_home()] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    out = []
    for d in config + [os.path.join(d, "applications") for d in data]:
        out += [os.path.join(d, f"{de}-mimeapps.list") for de in desktops] + [os.path.join(d, "mimeapps.list")]
    return out


def _installed(desktop_file: str) -> bool:
    dirs = [_data_home()] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    return any(os.path.isfile(os.path.join(d, "applications", desktop_file)) for d in dirs)


def folder_handler() -> str:
    """The desktop entry that opens folders now, read from the mimeapps.list files as the
    desktop writes them (KDE's default applications…): "" if none is set. Not xdg-mime, which
    skips an entry whose Exec path is quoted (as Shelly writes them) and falls back to another."""
    for path in _mimeapps_lists():
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        section = ""
        for ln in lines:
            ln = ln.strip()
            if ln.startswith("["):
                section = ln
            elif section == "[Default Applications]" and ln.partition("=")[0].strip() == "inode/directory":
                for app in ln.partition("=")[2].split(";"):
                    if app.strip() and _installed(app.strip()):
                        return app.strip()
    return ""


_chosen = {}   # the mimeapps.list files' contents -> who opens folders


def folder_choice() -> str:
    """Who opens folders now, as chosen in Kestrel or in the desktop's settings (KDE's
    default applications…): "kestrel", "other", or "" when unsure (no Kestrel menu entry,
    nothing set). Works it out again only when a file's content changed (not its time: two
    writes within a clock tick keep the same one on many kernels); a few small files, cheap
    enough to check often."""
    stamp = []
    for path in _mimeapps_lists():
        try:
            with open(path, "rb") as f:
                stamp.append(f.read())
        except OSError:
            stamp.append(None)
    if _chosen.get("stamp") != stamp:
        did, handler = desktop_id(), folder_handler()
        _chosen.update(stamp=stamp, choice="" if not (did and handler) else
                       "kestrel" if handler == did else "other")
    return _chosen["choice"]


_seen = {}   # the last choice acted upon


def choice_changed() -> str:
    """folder_choice() when it differs from the last one seen ("" otherwise): Kestrel follows
    a choice made elsewhere once, and never undoes its own (note_choice() after a change)."""
    choice = folder_choice()
    if choice and choice != _seen.get("choice"):
        _seen["choice"] = choice
        return choice
    return ""


def note_choice():
    """The current choice is Kestrel's own doing: not a change to follow."""
    _seen["choice"] = folder_choice()


def chose_other() -> bool:
    """True when another file manager opens folders now: Kestrel gives its roles back."""
    return folder_choice() == "other"


def set_default(on: bool, cmd: list[str], env: dict) -> str:
    """Make Kestrel the default file manager, or stop being it. Returns "" or a message about
    what could not be done."""
    did = desktop_id()
    if on:
        write_service_file(cmd, env)
        if did and shutil.which("xdg-mime"):
            subprocess.run(["xdg-mime", "default", did, "inode/directory"], capture_output=True)
        return "" if did else "no-desktop-entry"
    path = service_file()
    if os.path.exists(path) and _is_ours(path):
        os.remove(path)
        _reload_bus()
    if did:
        # drop Kestrel's association: the system's default file manager takes over again
        p = _mimeapps()
        try:
            lines = open(p, encoding="utf-8").read().splitlines(True)
        except OSError:
            lines = []
        keep = []
        for ln in lines:
            key, _, value = ln.strip().partition("=")
            if key == "inode/directory":
                apps = [a for a in value.split(";") if a and a != did]
                if not apps:
                    continue
                ln = f"{key}={';'.join(apps)};\n"
            keep.append(ln)
        if keep != lines:
            with open(p, "w", encoding="utf-8") as f:
                f.writelines(keep)
    return ""
