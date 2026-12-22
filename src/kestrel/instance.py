"""Kestrel — one window for the folders opened from outside.

``kestrel FOLDER`` (a terminal, another application, a menu entry with a file) while Kestrel
already runs opens FOLDER in a new tab of that window instead of a second window. Each
Kestrel process with a window serves ``org.kestrel.Kestrel`` on the session bus (queued: the
first one owns the name, the next takes it over when it quits); a new launch with folders or
files first asks the owner to open them, and quits if it did. ``--new-window`` (also used by
"Open in a new window") and ``--no-session`` always start a window of their own.

The request goes through a private bus connection, closed at once: the shared session
connection is left to the QApplication created afterwards."""
from __future__ import annotations

import os

from PySide6.QtCore import ClassInfo, QObject, Slot
from PySide6.QtDBus import QDBusConnection, QDBusConnectionInterface, QDBusMessage

SERVICE = os.environ.get("KESTREL_SERVICE") or "org.kestrel.Kestrel"   # the test suites use their own
OBJECT_PATH = "/org/kestrel/Kestrel"
INTERFACE = "org.kestrel.Kestrel"
NEW_WINDOW_FLAGS = ("--new-window", "--no-session")


@ClassInfo({"D-Bus Interface": INTERFACE})
class KestrelService(QObject):
    """The exported object: handler(folders, files, activation token) opens them."""

    def __init__(self, handler):
        super().__init__()
        self.handler = handler

    @Slot("QStringList", str, result=bool)
    def Open(self, paths, token):  # noqa: N802 (D-Bus name)
        """Open paths: folders in new tabs, other items selected in their folder."""
        paths = [str(p) for p in paths]
        folders = [p for p in paths if os.path.isdir(p)]
        files = [p for p in paths if not os.path.isdir(p) and os.path.lexists(p)]
        if not folders and not files:
            return False
        self.handler(folders, files, str(token or ""))
        return True


_served = {}


def serve(handler) -> bool:
    """Export the object and queue for the name; True if this process owns it now."""
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    if "obj" not in _served:
        obj = KestrelService(handler)
        if not bus.registerObject(OBJECT_PATH, obj, QDBusConnection.ExportAllSlots):
            return False
        _served["obj"] = obj
    reply = bus.interface().registerService(SERVICE, QDBusConnectionInterface.QueueService,
                                            QDBusConnectionInterface.DontAllowReplacement)
    return reply.isValid() and int(getattr(reply.value(), "value", reply.value())) == 1


def forward(folders: list[str], files: list[str], timeout_ms: int = 3000) -> bool:
    """Ask the running Kestrel to open folders and files; True if it did (this launch can
    quit). False when no Kestrel runs, or it did not answer in time. One list of paths: an
    empty Python list would go out as a list of variants, not the method's list of strings."""
    paths = list(folders) + list(files)
    if not paths:
        return False
    name = "kestrel-forward-%d" % os.getpid()
    bus = QDBusConnection.connectToBus(QDBusConnection.SessionBus, name)
    try:
        if not bus.isConnected():
            return False
        has = QDBusMessage.createMethodCall("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                            "org.freedesktop.DBus", "NameHasOwner")
        has.setArguments([SERVICE])
        r = bus.call(has, timeout=1000)
        if r.type() != QDBusMessage.ReplyMessage or not r.arguments() or not r.arguments()[0]:
            return False
        token = os.environ.get("XDG_ACTIVATION_TOKEN") or os.environ.get("DESKTOP_STARTUP_ID") or ""
        call = QDBusMessage.createMethodCall(SERVICE, OBJECT_PATH, INTERFACE, "Open")
        call.setArguments([paths, token])
        r = bus.call(call, timeout=timeout_ms)
        return r.type() == QDBusMessage.ReplyMessage and bool(r.arguments()) and bool(r.arguments()[0])
    finally:
        QDBusConnection.disconnectFromBus(name)
