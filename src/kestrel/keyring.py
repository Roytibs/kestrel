"""Kestrel — passwords kept in the desktop's wallet (the freedesktop Secret Service: KWallet,
GNOME Keyring, KeePassXC…), for the network places (network.py).

The calls block: they run in a worker thread. The secret travels over the session bus in a
"plain" session, as with libsecret's default: the bus is local to the user. A locked wallet
asks the desktop to unlock it (its own dialog) and waits for the answer.
Speaks D-Bus through the vendored jeepney, as portal.py does."""
from __future__ import annotations

SERVICE = "org.freedesktop.secrets"
PATH = "/org/freedesktop/secrets"
SVC_IFACE = "org.freedesktop.Secret.Service"
ITEM_IFACE = "org.freedesktop.Secret.Item"
DEFAULT = "/org/freedesktop/secrets/aliases/default"
APP = "kestrel"
PROMPT_TIMEOUT = 120


class _Wallet:
    """One connection and one plain session to the Secret Service."""

    def __init__(self):
        from .vendor.jeepney.io.blocking import open_dbus_connection
        from .vendor.jeepney import DBusAddress
        self.conn = open_dbus_connection("SESSION")
        self.svc = DBusAddress(PATH, bus_name=SERVICE, interface=SVC_IFACE)
        self.session = self.call(self.svc, "OpenSession", "sv", ("plain", ("s", "")))[1]

    def call(self, addr, method, sig=None, body=(), timeout=10):
        from .vendor.jeepney import MessageType, new_method_call
        reply = self.conn.send_and_get_reply(new_method_call(addr, method, sig, body), timeout=timeout)
        if reply.header.message_type == MessageType.error:
            raise RuntimeError(reply.body[0] if reply.body else "Secret Service error")
        return reply.body

    def addr(self, path, iface):
        from .vendor.jeepney import DBusAddress
        return DBusAddress(path, bus_name=SERVICE, interface=iface)

    def prompt(self, path) -> bool:
        """Run a prompt (the desktop's unlock dialog) and wait for it; False if dismissed."""
        if path in ("", "/"):
            return True
        from .vendor.jeepney import MatchRule
        from .vendor.jeepney.bus_messages import message_bus
        rule = MatchRule(type="signal", interface="org.freedesktop.Secret.Prompt", member="Completed", path=path)
        self.call(message_bus, "AddMatch", "s", (rule.serialise(),))
        with self.conn.filter(rule) as queue:
            self.call(self.addr(path, "org.freedesktop.Secret.Prompt"), "Prompt", "s", ("",))
            msg = self.conn.recv_until_filtered(queue, timeout=PROMPT_TIMEOUT)
        return not msg.body[0]   # Completed(dismissed, result)

    def unlock(self, paths) -> list:
        if not paths:
            return []
        done, prompt = self.call(self.svc, "Unlock", "ao", (list(paths),))
        if prompt != "/" and not self.prompt(prompt):
            return list(done)
        return list(paths) if prompt != "/" else list(done)

    def search(self, attrs: dict) -> list:
        unlocked, locked = self.call(self.svc, "SearchItems", "a{ss}", (attrs,))
        return list(unlocked) + self.unlock(locked)

    def close(self):
        self.conn.close()


def _attrs(url: str, user: str) -> dict:
    return {"application": APP, "url": url, "user": user}


def lookup(url: str, user: str) -> str | None:
    """The password kept for user at url, or None (none kept, no wallet, wallet refused)."""
    try:
        w = _Wallet()
    except Exception:   # noqa: BLE001  (no session bus, no Secret Service)
        return None
    try:
        items = w.search(_attrs(url, user))
        if not items:
            return None
        secrets = w.call(w.svc, "GetSecrets", "aoo", (items[:1], w.session))[0]
        for _item, (_session, _params, value, _ctype) in secrets.items():
            return bytes(value).decode("utf-8")
        return None
    except Exception:   # noqa: BLE001
        return None
    finally:
        w.close()


def store(url: str, user: str, password: str, label: str) -> bool:
    """Keep the password in the wallet's default collection (replacing an older one)."""
    try:
        w = _Wallet()
    except Exception:   # noqa: BLE001
        return False
    try:
        coll = w.addr(DEFAULT, "org.freedesktop.Secret.Collection")
        props = {ITEM_IFACE + ".Label": ("s", label), ITEM_IFACE + ".Attributes": ("a{ss}", _attrs(url, user))}
        secret = (w.session, b"", password.encode("utf-8"), "text/plain; charset=utf8")
        w.unlock([DEFAULT])
        _item, prompt = w.call(coll, "CreateItem", "a{sv}(oayays)b", (props, secret, True))
        return w.prompt(prompt)
    except Exception:   # noqa: BLE001
        return False
    finally:
        w.close()


def forget(url: str, user: str) -> None:
    """Remove the password kept for user at url (a wrong one, or a removed place)."""
    try:
        w = _Wallet()
    except Exception:   # noqa: BLE001
        return
    try:
        for item in w.search(_attrs(url, user)):
            _, = w.call(w.addr(item, ITEM_IFACE), "Delete")
    except Exception:   # noqa: BLE001
        pass
    finally:
        w.close()
