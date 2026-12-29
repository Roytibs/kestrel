"""Kestrel — network places: a NAS, a shared folder, a server.

Kestrel works on local paths. A network address (smb://nas/share, sftp://host/dir…) is
mounted as a local folder by KDE's kio-fuse (the org.kde.KIOFuse D-Bus service): the call
returns a path such as $XDG_RUNTIME_DIR/kio-fuse-AbCdEf/smb/nas/share, and every program,
Kestrel included, then reads it as any folder. A password is asked by KDE (kpasswdserver)
and kept in KWallet when the user agrees: Kestrel never handles it.

The places the user added are kept in the settings (``networkPlaces``, JSON: name and
address) and listed under Storage in the sidebar. Servers announced on the local network
(Avahi: SMB, SFTP, WebDAV, NFS) are offered when adding one."""
from __future__ import annotations

import json
import os
import re
import shutil
from urllib.parse import quote, unquote, urlsplit

from PySide6.QtCore import QObject, QProcess, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtDBus import QDBusConnection, QDBusMessage, QDBusPendingCallWatcher
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QVBoxLayout)

from .i18n import tr

KIOFUSE = os.environ.get("KESTREL_KIOFUSE_SERVICE") or "org.kde.KIOFuse"   # the tests use a fake one
KIOFUSE_PATH = "/org/kde/KIOFuse"
KIOFUSE_IFACE = "org.kde.KIOFuse.VFS"
SCHEMES = ("smb", "sftp", "ftp", "ftps", "webdav", "webdavs", "nfs", "fish")
MOUNT_TIMEOUT_MS = 5 * 60 * 1000   # the password dialog may wait for the user
SETTING = "networkPlaces"


# ----- addresses

def is_address(text: str) -> bool:
    """Whether text is a network address rather than a path: scheme://…, //host/share or
    \\\\host\\share."""
    t = text.strip()
    if t.startswith(("\\\\", "//")) and len(t) > 2:
        return True
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*)://", t)
    return bool(m) and m.group(1).lower() in SCHEMES + ("dav", "davs", "cifs")


def normalize(text: str, bare_host: bool = False) -> str:
    """The address as kio-fuse takes it, or "" if it is not one.
    ``\\\\nas\\share`` and ``//nas/share`` are Windows shares (smb); dav(s) and cifs are
    spelled as KIO knows them; a trailing slash is dropped. With bare_host, "nas/share"
    (no scheme) is a Windows share too."""
    t = text.strip()
    if bare_host and re.match(r"[A-Za-z0-9][A-Za-z0-9.-]*(/|$)", t) and "://" not in t:
        t = "smb://" + t
    if t.startswith("\\\\"):
        t = "smb://" + t[2:].replace("\\", "/")
    elif t.startswith("//"):
        t = "smb:" + t
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*)://(.*)", t)
    if not m:
        return ""
    scheme = m.group(1).lower()
    scheme = {"dav": "webdav", "davs": "webdavs", "cifs": "smb"}.get(scheme, scheme)
    if scheme not in SCHEMES:
        return ""
    rest = m.group(2).rstrip("/")
    if not rest or rest.startswith("/"):
        return ""
    return f"{scheme}://{rest}"


def strip_user(url: str) -> str:
    """The address without its user (and password): smb://ana@nas/x -> smb://nas/x."""
    m = re.match(r"([a-z]+://)[^/@]*@(.*)", url)
    return m.group(1) + m.group(2) if m else url


def user_of(url: str) -> str:
    """The user written in an address ("" if none)."""
    m = re.match(r"[a-z]+://([^/@:]*)(:[^/@]*)?@", url)
    return unquote(m.group(1)) if m else ""


def with_user(url: str, user: str = "", password: str | None = None) -> str:
    """The address with user (and password) for kio-fuse: smb://ana:secret@nas/x. Neither
    is kept in the mounted folder's path (…/smb/ana@nas/x)."""
    url = strip_user(url)
    if not user:
        return url
    scheme, rest = url.split("://", 1)
    cred = quote(user, safe="")
    if password is not None:
        cred += ":" + quote(password, safe="")
    return f"{scheme}://{cred}@{rest}"


def default_name(url: str) -> str:
    """A name for an address: its last folder, else its host ("partage", "truenas")."""
    u = urlsplit(url)
    last = unquote(u.path.rstrip("/").rsplit("/", 1)[-1]) if u.path.strip("/") else ""
    host = u.hostname or u.netloc
    if host.endswith(".local"):
        host = host[:-6]
    return last or host or url


# ----- saved places

def load(settings) -> list[dict]:
    """The saved places, [{"name", "url"}], in their order; bad entries are skipped."""
    try:
        data = json.loads(settings.value(SETTING, "[]", str) or "[]")
    except (TypeError, ValueError):
        return []
    out = []
    for p in data if isinstance(data, list) else []:
        if isinstance(p, dict) and normalize(str(p.get("url", ""))):
            url = normalize(p["url"])
            out.append({"name": str(p.get("name") or default_name(url)), "url": strip_user(url),
                        "user": str(p.get("user") or user_of(url))})
    return out


def save(settings, places: list[dict]):
    """Keep the places in the settings."""
    settings.setValue(SETTING, json.dumps(places, ensure_ascii=False))


def add(settings, name: str, url: str, user: str = "") -> bool:
    """Add a place (or rename the one with the same address); False if url is not an address.
    A user written in the address (smb://ana@nas/x) is kept apart."""
    url = normalize(url)
    if not url:
        return False
    user = user or user_of(url)
    url = strip_user(url)
    old = next((p for p in load(settings) if p["url"] == url), None)
    places = [p for p in load(settings) if p["url"] != url]
    places.append({"name": name.strip() or default_name(url), "url": url,
                   "user": user or (old["user"] if old else "")})
    save(settings, places)
    return True


def set_user(settings, url: str, user: str):
    """Remember the user a place was opened with."""
    places = load(settings)
    for p in places:
        if p["url"] == strip_user(url):
            p["user"] = user
    save(settings, places)


def remove(settings, url: str):
    """Forget a place."""
    save(settings, [p for p in load(settings) if p["url"] != url])


# ----- where a network folder is mounted

def _kiofuse_re():
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return re.compile(re.escape(run.rstrip("/")) + r"/kio-fuse-[^/]+/([a-z]+)/([^/]+)(/.*)?$")


def mounted_url(path: str) -> str:
    """The address of a folder mounted by kio-fuse ("" for a local folder)."""
    m = _kiofuse_re().match(path.rstrip("/"))
    if not m:
        return ""
    return strip_user(f"{m.group(1)}://{m.group(2)}{m.group(3) or ''}")


def crumb_root(path: str, places: list[dict]) -> tuple[str, str] | None:
    """For a folder inside a mounted place: (the place's name, its local root), to start
    the breadcrumbs there instead of $XDG_RUNTIME_DIR/kio-fuse-…; the server's name when the
    folder belongs to no saved place. None for a local folder."""
    path = path.rstrip("/")
    url = mounted_url(path)
    if not url:
        return None
    best = None
    for p in places:
        pu = p["url"]
        if url == pu or url.startswith(pu + "/"):
            if best is None or len(pu) > len(best["url"]):
                best = p
    if best is not None:
        root = path[:len(path) - (len(url) - len(best["url"]))]
        return best["name"], root
    m = _kiofuse_re().match(path)
    root = path[:len(path) - len(m.group(3) or "")]
    return default_name(strip_user(f"{m.group(1)}://{m.group(2)}")), root


# ----- mounting

def available() -> bool:
    """Whether kio-fuse can be reached (running or started by the session bus on demand)."""
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    iface = bus.interface()
    r = iface.isServiceRegistered(KIOFUSE)
    if r.isValid() and bool(r.value()):
        return True
    msg = QDBusMessage.createMethodCall("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                        "org.freedesktop.DBus", "ListActivatableNames")
    reply = bus.call(msg, timeout=2000)
    return reply.type() == QDBusMessage.ReplyMessage and bool(reply.arguments()) \
        and KIOFUSE in list(reply.arguments()[0])


_watchers = set()   # pending calls, kept alive until they answer


def mount(url: str, done):
    """Mount url through kio-fuse without blocking; done(path, error) is called with the
    local folder, or with "" and a message for the user."""
    url = normalize(url)
    if not url:
        QTimer.singleShot(0, lambda: done("", tr("Adresse réseau non reconnue.")))
        return
    if not available():
        QTimer.singleShot(0, lambda: done("", tr(
            "Kestrel ouvre les dossiers réseau avec kio-fuse, qui n'est pas installé "
            "(paquet kio-fuse).")))
        return
    msg = QDBusMessage.createMethodCall(KIOFUSE, KIOFUSE_PATH, KIOFUSE_IFACE, "mountUrl")
    msg.setArguments([url])
    watcher = QDBusPendingCallWatcher(QDBusConnection.sessionBus().asyncCall(msg, MOUNT_TIMEOUT_MS))
    _watchers.add(watcher)

    def finished(w):
        _watchers.discard(w)
        reply = w.reply()
        w.deleteLater()
        if reply.type() == QDBusMessage.ReplyMessage and reply.arguments():
            path = str(reply.arguments()[0])
            if os.path.isdir(path):
                done(path, "")
                return
            done("", tr("Le dossier réseau n'est pas accessible :\n{path}", path=path))
            return
        done("", friendly_error(reply.errorMessage() or reply.errorName()))
    watcher.finished.connect(finished)


class _Call(QObject):
    """Run fn in the thread pool and hand its result to done in the GUI thread."""
    result = Signal(object)

    def __init__(self, fn, done):
        super().__init__()
        self.fn = fn
        self.result.connect(lambda r: (_calls.discard(self), done(r)))
        _calls.add(self)
        call = self

        class Job(QRunnable):
            def run(self):
                try:
                    r = call.fn()
                except Exception as e:   # noqa: BLE001
                    r = e
                call.result.emit(r)
        QThreadPool.globalInstance().start(Job())


_calls = set()


def in_thread(fn, done):
    """Call fn in a worker thread, then done(result) in the GUI thread (an exception is the
    result when fn raises)."""
    _Call(fn, done)


def probe(path: str) -> str:
    """Read a mounted folder once (in a worker thread): "" when it lists, "denied" when the
    server refuses (no or wrong credentials), else the error's text."""
    import errno
    try:
        os.listdir(path)
        return ""
    except PermissionError:
        return "denied"
    except OSError as e:
        if e.errno in (errno.EPERM, errno.EACCES):
            return "denied"
        return e.strerror or str(e)


def friendly_error(msg: str) -> str:
    """kio-fuse's message, shortened, with a hint for the usual causes."""
    low = (msg or "").lower()
    hint = ""
    if "access denied" in low or "authentication" in low or "accès refusé" in low or "permission" in low:
        hint = tr("Accès refusé : vérifiez le nom d'utilisateur et le mot de passe.")
    elif "unknown host" in low or "could not connect" in low or "connexion impossible" in low \
            or "hôte inconnu" in low or "timed out" in low or "timeout" in low or "no route" in low:
        hint = tr("Serveur injoignable : vérifiez l'adresse et que l'appareil est allumé.")
    elif "does not exist" in low or "n'existe pas" in low or "not found" in low:
        hint = tr("Ce partage n'existe pas sur le serveur.")
    text = (msg or tr("Erreur inconnue")).strip()
    if len(text) > 400:
        text = text[:400] + "…"
    return text + ("\n\n" + hint if hint else "")


# ----- servers announced on the local network

_SERVICES = {"_smb._tcp": "smb", "_sftp-ssh._tcp": "sftp", "_webdav._tcp": "webdav",
             "_webdavs._tcp": "webdavs", "_nfs._tcp": "nfs"}


def _unescape(name: str) -> str:
    """Avahi's escapes, in decimal: "My\\032NAS" is "My NAS", "a\\.b" is "a.b"."""
    name = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1))), name)
    return re.sub(r"\\(.)", r"\1", name)


def parse_avahi(out: str) -> list[tuple[str, str]]:
    """[(label, address)] from ``avahi-browse -tprk`` output, one per server and protocol."""
    seen, found = set(), []
    for line in out.splitlines():
        f = line.split(";")
        if len(f) < 9 or f[0] != "=":
            continue
        name, stype, host = f[3], f[4], f[6]
        scheme = _SERVICES.get(stype)
        if not scheme or not host:
            continue
        url = f"{scheme}://{host}"
        if url in seen:
            continue
        seen.add(url)
        name = _unescape(name)
        found.append((f"{name} ({scheme.upper()})", url))
    return sorted(found, key=lambda x: x[0].casefold())


class Discovery(QObject):
    """Ask Avahi which file servers the local network announces; found(list) once done."""
    found = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._procs, self._out = [], []

    def start(self) -> bool:
        exe = shutil.which("avahi-browse")
        if not exe:
            return False
        for stype in _SERVICES:
            p = QProcess(self)
            p.finished.connect(lambda *_a, p=p: self._finished(p))
            p.errorOccurred.connect(lambda _e, p=p: p.state() == QProcess.NotRunning and self._finished(p))
            p.start(exe, ["-tprk", stype])   # -k: service types as such, not their descriptions
            self._procs.append(p)
        QTimer.singleShot(8000, self.stop)
        return True

    def _finished(self, p):
        if p not in self._procs:
            return
        self._procs.remove(p)
        self._out.append(bytes(p.readAllStandardOutput()).decode(errors="replace"))
        if not self._procs:
            self.found.emit(parse_avahi("\n".join(self._out)))

    def stop(self):
        """Stop the searches still running (their results so far are kept)."""
        for p in list(self._procs):
            p.kill()
            p.waitForFinished(500)


class PlaceDialog(QDialog):
    """Add (or change) a network place: address, name, and the servers the network announces."""

    def __init__(self, parent, name: str = "", url: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("Modifier l'emplacement réseau") if url else tr("Ajouter un emplacement réseau"))
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.address = QLineEdit(url)
        self.address.setPlaceholderText("smb://truenas.local/partage")
        self.name = QLineEdit(name)
        form.addRow(tr("Adresse"), self.address)
        form.addRow(tr("Nom"), self.name)
        lay.addLayout(form)
        hint = QLabel(tr("Partage Windows ou NAS : smb://serveur/partage · SSH : sftp://utilisateur@serveur/dossier"
                         " · WebDAV : webdav://serveur/dossier. Le mot de passe est demandé par KDE à "
                         "l'ouverture, et peut être gardé dans son portefeuille."))
        hint.setWordWrap(True)
        hint.setObjectName("dimLabel")
        lay.addWidget(hint)
        lay.addSpacing(6)
        lay.addWidget(QLabel(tr("Sur le réseau local")))
        self.servers = QListWidget()
        self.servers.setMaximumHeight(150)
        self.servers.itemClicked.connect(self._pick)
        self.servers.itemDoubleClicked.connect(lambda it: (self._pick(it), self.accept()))
        lay.addWidget(self.servers)
        self.status = QLabel(tr("Recherche des serveurs…"))
        self.status.setObjectName("dimLabel")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText(tr("Enregistrer") if url else tr("Ajouter"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.address.textChanged.connect(self._changed)
        self._changed()
        self.discovery = Discovery(self)
        self.discovery.found.connect(self._found)
        if not self.discovery.start():
            self.status.setText(tr("Recherche indisponible (avahi-browse absent) : saisissez l'adresse."))

    def _changed(self, *_):
        url = normalize(self.address.text(), bare_host=True)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(url))
        self.name.setPlaceholderText(default_name(url) if url else "")

    def _found(self, servers):
        from .look import color_icon
        for label, url in servers:
            it = QListWidgetItem(color_icon("nas"), label)
            it.setData(Qt.UserRole, url)
            it.setToolTip(url)
            self.servers.addItem(it)
        self.status.setText(tr("Cliquez sur un serveur, puis complétez l'adresse avec le partage "
                               "(ou laissez-la telle quelle pour voir tous ses partages).")
                            if servers else tr("Aucun serveur annoncé sur le réseau : saisissez l'adresse."))

    def _pick(self, it):
        self.address.setText(it.data(Qt.UserRole) + "/")
        self.address.setFocus()
        self.address.end(False)

    def values(self) -> tuple[str, str]:
        """(name, address) as entered; the name defaults to the address's last part."""
        url = normalize(self.address.text(), bare_host=True)
        return (self.name.text().strip() or default_name(url)), url

    def done(self, r):
        self.discovery.stop()
        super().done(r)


class LoginDialog(QDialog):
    """User name and password for a network place, and whether to keep the password."""

    def __init__(self, parent, name: str, url: str, user: str = "", error: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("Connexion à « {name} »", name=name))
        self.setMinimumWidth(400)
        lay = QVBoxLayout(self)
        head = QLabel(tr("<b>{name}</b> demande un identifiant.", name=name) + "<br>" + url)
        head.setTextFormat(Qt.RichText)
        lay.addWidget(head)
        if error:
            err = QLabel(error)
            err.setObjectName("dangerLabel")
            err.setWordWrap(True)
            lay.addWidget(err)
        form = QFormLayout()
        self.user = QLineEdit(user)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        form.addRow(tr("Utilisateur"), self.user)
        form.addRow(tr("Mot de passe"), self.password)
        lay.addLayout(form)
        self.remember = QCheckBox(tr("Mémoriser le mot de passe (portefeuille du bureau)"))
        self.remember.setChecked(True)
        lay.addWidget(self.remember)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Se connecter"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        lay.addWidget(buttons)
        self.user.textChanged.connect(lambda t: self.ok.setEnabled(bool(t.strip())))
        self.ok.setEnabled(bool(user.strip()))
        (self.password if user else self.user).setFocus()

    def values(self) -> tuple[str, str, bool]:
        """(user, password, keep the password)."""
        return self.user.text().strip(), self.password.text(), self.remember.isChecked()
