"""Kestrel — the desktop's file chooser (org.freedesktop.impl.portal.FileChooser).

Applications that ask the desktop portal for a file ("Open…", "Save as…": GTK and Flatpak
applications, Firefox, Chrome…) get the dialog of the portal backend chosen in
~/.config/xdg-desktop-portal/<desktop>-portals.conf. With the "file chooser" option on, that
backend is Kestrel: a ``kestrel.portal`` file in ~/.local/share/xdg-desktop-portal/portals names
the D-Bus service, which the session bus starts on demand (``kestrel --portal``).

The backend methods answer with a ``u`` and nested vardicts (filters ``a(sa(us))``…) that
PySide6's QtDBus cannot decode nor build, so this module speaks D-Bus through jeepney (pure
Python, MIT, shipped in kestrel/vendor): a thread receives the calls and hands them to the GUI
thread as ``Request`` objects; the answer is sent from the GUI thread.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import threading

from PySide6.QtCore import QObject, Signal


SERVICE = os.environ.get("KESTREL_PORTAL_SERVICE", "org.freedesktop.impl.portal.desktop.kestrel")
OBJECT_PATH = "/org/freedesktop/portal/desktop"
INTERFACE = "org.freedesktop.impl.portal.FileChooser"
REQUEST_INTERFACE = "org.freedesktop.impl.portal.Request"
SETTING = "fileChooser"
MARK = "# kestrel"   # marks the lines Kestrel wrote in the portals configuration

# responses (org.freedesktop.impl.portal.Request)
SUCCESS, CANCELLED, ENDED = 0, 1, 2

INTROSPECTION = """<!DOCTYPE node PUBLIC "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
 <interface name="org.freedesktop.impl.portal.FileChooser">
""" + "".join(f"""  <method name="{m}">
   <arg type="o" name="handle" direction="in"/>
   <arg type="s" name="app_id" direction="in"/>
   <arg type="s" name="parent_window" direction="in"/>
   <arg type="s" name="title" direction="in"/>
   <arg type="a{{sv}}" name="options" direction="in"/>
   <arg type="u" name="response" direction="out"/>
   <arg type="a{{sv}}" name="results" direction="out"/>
  </method>
""" for m in ("OpenFile", "SaveFile", "SaveFiles")) + """ </interface>
 <interface name="org.freedesktop.DBus.Introspectable">
  <method name="Introspect"><arg type="s" name="xml_data" direction="out"/></method>
 </interface>
</node>
"""


# --------------------------------------------------------------------------
# Requests
# --------------------------------------------------------------------------
def _path_option(value) -> str:
    """A path option (``ay``, NUL-terminated bytes) as a str ("" if absent)."""
    if isinstance(value, (bytes, bytearray)):
        return os.fsdecode(bytes(value).rstrip(b"\0"))
    return value if isinstance(value, str) else ""


class Request:
    """One OpenFile / SaveFile / SaveFiles call, with its options decoded to plain values."""

    def __init__(self, method: str, handle: str, app_id: str, parent_window: str, title: str,
                 options: dict, message=None):
        self.method, self.handle, self.app_id = method, handle, app_id
        self.parent_window, self.title, self.message = parent_window, title, message
        opts = {k: v[1] if isinstance(v, tuple) and len(v) == 2 else v for k, v in (options or {}).items()}
        self.save = method in ("SaveFile", "SaveFiles")
        self.save_files = method == "SaveFiles"
        self.multiple = bool(opts.get("multiple", False)) and not self.save
        self.directory = bool(opts.get("directory", False)) or self.save_files
        self.accept_label = str(opts.get("accept_label") or "")
        self.current_name = str(opts.get("current_name") or "")
        self.current_folder = _path_option(opts.get("current_folder"))
        self.current_file = _path_option(opts.get("current_file"))
        # SaveFiles: the names of the files the application will write in the chosen folder
        self.files = [os.path.basename(_path_option(f)) for f in (opts.get("files") or [])]
        # filters: [(label, [(0 glob | 1 mime type, pattern)])]
        self.filters = [(str(n), [(int(k), str(p)) for k, p in rules]) for n, rules in (opts.get("filters") or [])]
        cur = opts.get("current_filter")
        self.current_filter = (str(cur[0]), [(int(k), str(p)) for k, p in cur[1]]) if cur else None
        # choices: [(id, label, [(choice id, label)], default)]; no options = a check box
        self.choices = [(str(i), str(lb), [(str(a), str(b)) for a, b in ch], str(d))
                        for i, lb, ch, d in (opts.get("choices") or [])]
        self.closed = False   # the application gave up (Request.Close)

    @staticmethod
    def results(paths: list[str], current_filter=None, choices=None) -> dict:
        """The results vardict for the chosen paths."""
        from PySide6.QtCore import QUrl
        out = {"uris": ("as", [QUrl.fromLocalFile(p).toString(QUrl.FullyEncoded) for p in paths])}
        if current_filter is not None:
            out["current_filter"] = ("(sa(us))", current_filter)   # i18n: no (a D-Bus signature)
        if choices:
            out["choices"] = ("a(ss)", list(choices))
        return out


# --------------------------------------------------------------------------
# The D-Bus side
# --------------------------------------------------------------------------
class PortalServer(QObject):
    """Owns the backend's bus name and turns its method calls into Qt signals (GUI thread)."""
    requested = Signal(object)   # Request
    closed = Signal(str)         # handle of a request the application closed

    def __init__(self, parent=None):
        super().__init__(parent)
        self.conn = None
        self._thread = None

    def start(self) -> bool:
        """Connect, take the bus name and listen; False if the name is held by someone else."""
        from .vendor.jeepney import HeaderFields, MessageType
        from .vendor.jeepney.bus_messages import message_bus
        from .vendor.jeepney.io.threading import open_dbus_connection
        try:
            self.conn = open_dbus_connection("SESSION")
        except Exception:   # noqa: BLE001  (no session bus)
            return False
        serial = next(self.conn.outgoing_serial)
        self.conn.send(message_bus.RequestName(SERVICE, 4), serial=serial)   # 4: DO_NOT_QUEUE
        while True:   # the RequestName answer (calls cannot come before we own the name)
            msg = self.conn.receive(timeout=5)
            if msg.header.message_type in (MessageType.method_return, MessageType.error) \
                    and msg.header.fields.get(HeaderFields.reply_serial) == serial:
                break
        if msg.header.message_type == MessageType.error or msg.body[0] != 1:   # 1: primary owner
            self.conn.close()
            self.conn = None
            return False
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def _loop(self):
        from .vendor.jeepney import MessageType
        while True:
            try:
                msg = self.conn.receive()
            except Exception:   # noqa: BLE001  (connection closed)
                return
            if msg.header.message_type == MessageType.method_call:
                try:
                    self._dispatch(msg)
                except Exception as e:   # noqa: BLE001  (a bad call must not stop the service)
                    self._error(msg, "org.freedesktop.DBus.Error.InvalidArgs", str(e))

    def _dispatch(self, msg):
        from .vendor.jeepney import HeaderFields, new_method_return
        f = msg.header.fields
        member, iface, path = f.get(HeaderFields.member), f.get(HeaderFields.interface), f.get(HeaderFields.path)
        if member == "Introspect":
            self.conn.send(new_method_return(msg, "s", (INTROSPECTION if path == OBJECT_PATH else
                                                         '<node><interface name="%s"/></node>' % REQUEST_INTERFACE,)))
        elif member in ("OpenFile", "SaveFile", "SaveFiles") and iface in (INTERFACE, None) and path == OBJECT_PATH:
            handle, app_id, parent, title, options = msg.body
            self.requested.emit(Request(member, handle, app_id, parent, title, options, msg))
        elif member == "Close" and iface in (REQUEST_INTERFACE, None):
            self.conn.send(new_method_return(msg))
            self.closed.emit(path)
        elif member == "Ping":
            self.conn.send(new_method_return(msg))
        else:
            self._error(msg, "org.freedesktop.DBus.Error.UnknownMethod", f"no method {member}")

    def _error(self, msg, name, text):
        from .vendor.jeepney import new_error
        try:
            self.conn.send(new_error(msg, name, "s", (text,)))
        except Exception:   # noqa: BLE001
            pass

    def reply(self, request: Request, response: int, results: dict | None = None):
        """Answer a request (from the GUI thread)."""
        from .vendor.jeepney import new_method_return
        if self.conn is None or request.message is None:
            return
        try:
            self.conn.send(new_method_return(request.message, "ua{sv}", (response, results or {})))
        except Exception:   # noqa: BLE001  (the portal went away)
            pass
        request.message = None


# --------------------------------------------------------------------------
# Installation in the user's portal configuration
# --------------------------------------------------------------------------
def _data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def _config_home() -> str:
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


def portal_file() -> str:
    return os.path.join(_data_home(), "xdg-desktop-portal", "portals", "kestrel.portal")


def service_file() -> str:
    return os.path.join(_data_home(), "dbus-1", "services", SERVICE + ".service")


def desktop_name() -> str:
    """The desktop as portals.conf names it ("kde" for XDG_CURRENT_DESKTOP=KDE), or ""."""
    cur = os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")[0].strip().lower()
    return re.sub(r"[^a-z0-9_-]", "", cur)


def conf_file() -> str:
    """The user's portals configuration for this desktop (the one the portal reads first)."""
    name = desktop_name()
    return os.path.join(_config_home(), "xdg-desktop-portal", f"{name}-portals.conf" if name else "portals.conf")


def _system_conf() -> list[str]:
    """Lines of the configuration the portal would use without the user's file."""
    name = desktop_name()
    dirs = [d for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d] + ["/etc"]
    dirs += [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    dirs.append("/usr/share")
    for d in dirs:
        for f in ([f"{name}-portals.conf"] if name else []) + ["portals.conf"]:
            p = os.path.join(d, "xdg-desktop-portal", f)
            try:
                return open(p, encoding="utf-8").read().splitlines()
            except OSError:
                continue
    return ["[preferred]", "default=*"]


def _write(path: str, text: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".kestrel-tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, os.path.realpath(path) if os.path.islink(path) else path)


def _set_file_chooser(lines: list[str], on: bool) -> list[str]:
    """The configuration lines with the FileChooser entry naming Kestrel (on), or as it was
    before (off). An entry Kestrel replaced is kept as a marked comment, restored when off."""
    key = "org.freedesktop.impl.portal.FileChooser"
    saved = f"{MARK} previous "
    out = []
    for ln in lines:   # back to the user's own state first
        s = ln.strip()
        if _is_ours_line(s):
            continue
        out.append(s[len(saved):] if s.startswith(saved) else ln)
    if not on:
        return out
    heads = [i for i, ln in enumerate(out) if ln.strip().startswith("[")]
    start = next((i for i in heads if out[i].strip() == "[preferred]"), None)
    if start is None:
        out += ["[preferred]"]
        start = len(out) - 1
    end = next((i for i in heads if i > start), len(out))
    for i in range(start + 1, end):
        if not out[i].strip().startswith("#") and out[i].split("=", 1)[0].strip() == key:
            out[i] = saved + out[i].strip()
    out.insert(start + 1, f"{key}=kestrel;")
    return out


def _is_ours_line(line: str) -> bool:
    return line.strip() == "org.freedesktop.impl.portal.FileChooser=kestrel;"


def set_enabled(on: bool, cmd: list[str], env: dict) -> bool:
    """Make Kestrel the desktop's file chooser, or give the role back. True if the portal's
    configuration changed (the portal must then be restarted to read it)."""
    conf = conf_file()
    try:
        existing = open(conf, encoding="utf-8").read().splitlines()
    except OSError:
        existing = None
    if on:
        write_service_file(cmd, env)
        _write(portal_file(), f"[portal]\nDBusName={SERVICE}\nInterfaces={INTERFACE};\n")
        base = existing if existing is not None else [f"{MARK} created"] + _system_conf()
        new = _set_file_chooser(base, True)
        changed = new != existing
        if changed:
            _write(conf, "\n".join(new) + "\n")
        _reload_bus()
        return changed
    changed = False
    if existing is not None:
        lines = _set_file_chooser(existing, False)
        if lines and lines[0].strip() == f"{MARK} created" and \
                [x.strip() for x in lines[1:]] == [x.strip() for x in _system_conf()]:
            os.remove(conf)   # ours, unchanged since: the system's configuration takes over
        else:
            _write(conf, "\n".join(lines) + "\n")
        changed = lines != existing
    for p in (portal_file(), service_file()):
        if os.path.exists(p):
            os.remove(p)
            changed = True
    _reload_bus()
    return changed


def healed_marker() -> str:
    """Left when the file chooser role was given back because Kestrel could not start."""
    return os.path.join(_data_home(), "kestrel", "portal-healed")


def _restart_command() -> str:
    """The shell command restarting the desktop portal; a no-op for the test suites, which run
    in the user's session (KESTREL_NO_PORTAL_RESTART)."""
    if os.environ.get("KESTREL_NO_PORTAL_RESTART"):
        return "true"
    return "systemctl --user try-restart xdg-desktop-portal.service"


def _heal_script() -> str:
    """Shell commands giving the file dialogs back to the desktop: the portal does not fall
    back by itself, and without a working backend no application would get a file dialog."""
    q = shlex.quote
    # no backslash: the .service format reads "\." as an escape and drops the whole file
    key = "org.freedesktop.impl.portal.FileChooser=kestrel;".replace(".", "[.]")
    return (f"sed -i -e {q('/^' + key + '$/d')} -e {q('s/^' + MARK + ' previous //')} {q(conf_file())} ; "
            f"rm -f {q(portal_file())} ; mkdir -p {q(os.path.dirname(healed_marker()))} ; "
            f"touch {q(healed_marker())} ; "
            f"( sleep 2 ; {_restart_command()} ) >/dev/null 2>&1 &")


def write_service_file(cmd: list[str], env: dict) -> bool:
    """Write the activation file that starts ``kestrel --portal``; True if it changed.
    It first checks that Kestrel is still there (an AppImage replaced by a newer one has
    another name): if not, it gives the file dialogs back to the desktop instead."""
    parts = list(cmd)
    if env.get("PYTHONPATH") and not env.get("APPIMAGE"):
        root = env["PYTHONPATH"].split(os.pathsep)[0]
        parts = ["/usr/bin/env", "PYTHONPATH=" + env["PYTHONPATH"]] + parts
        probe = os.path.join(root, "kestrel", "__init__.py")
    else:
        probe = cmd[0]
    script = (f'if [ -e "$0" ]; then exec "$@" --portal; fi ; {_heal_script()} exit 1')
    exec_line = " ".join(shlex.quote(p) for p in ["/bin/sh", "-c", script, probe] + parts)
    if "\\" in exec_line:   # a path with a backslash: no check, as before
        exec_line = " ".join(shlex.quote(p) for p in parts + ["--portal"])
    text = f"[D-BUS Service]\nName={SERVICE}\nExec={exec_line}\n"
    try:
        if open(service_file(), encoding="utf-8").read() == text:
            return False
    except OSError:
        pass
    _write(service_file(), text)
    _reload_bus()
    return True


def enabled() -> bool:
    """True if the portal configuration currently names Kestrel's file chooser."""
    try:
        return any(_is_ours_line(x) for x in open(conf_file(), encoding="utf-8")) and os.path.exists(portal_file())
    except OSError:
        return False


def resume(cmd: list[str], env: dict) -> bool:
    """At Kestrel's start, with the option on: point the activation file at this Kestrel (an
    updated AppImage has another name), and take the role back if it was handed back because
    Kestrel could not start. True if the portal must be restarted."""
    try:
        if enabled():
            write_service_file(cmd, env)
            return False
        if os.path.exists(healed_marker()):
            os.remove(healed_marker())
            return set_enabled(True, cmd, env)
    except OSError:
        pass
    return False


def heal():
    """Give the file dialogs back to the desktop now (Kestrel's file chooser cannot start)."""
    try:
        subprocess.Popen(["/bin/sh", "-c", _heal_script()], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def restart_portal() -> bool:
    """Restart the desktop portal so that it reads its configuration again (applications
    asking for a file at that very moment get an error and can ask again)."""
    if os.environ.get("KESTREL_NO_PORTAL_RESTART"):
        return True
    if not shutil.which("systemctl"):
        return False
    r = subprocess.run(["systemctl", "--user", "try-restart", "xdg-desktop-portal.service"],
                       capture_output=True, timeout=30)
    return r.returncode == 0


def restart_portal_later():
    """restart_portal() two seconds from now, from a separate process: for the file chooser
    process itself, which must first answer the portal's pending call."""
    try:
        subprocess.Popen(["/bin/sh", "-c", f"sleep 2 ; {_restart_command()}"],
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def _reload_bus():
    from .fm1 import _reload_bus as reload
    try:
        reload()
    except Exception:   # noqa: BLE001  (no bus: the next session reads the files anyway)
        pass
