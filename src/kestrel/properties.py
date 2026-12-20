"""Kestrel — "Properties" dialog (General, Permissions, Checksums, Details tabs)
and choice of the application used to open files (system .desktop files)."""
from __future__ import annotations

import configparser
import grp
import hashlib
import json
import os
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import threading
import time

from PySide6.QtCore import QDateTime, QLocale, QMimeDatabase, QObject, QSize, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QImageReader, QTextOption
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QTabWidget, QTextEdit,
                               QVBoxLayout, QWidget)

from .core import APP_NAME, HOME, clean_env, name_taken, rename_path
from .i18n import LANG, tr, tr_n
from .look import T, icon_for, smooth, ui_icon

# long dates in the interface language
FR = QLocale(QLocale.French, QLocale.France) if LANG == "fr" else QLocale(QLocale.English, QLocale.UnitedStates)


def _grouped(n: int, sep: str = " ") -> str:
    """An integer with thousands separators: sep in French, a comma in English."""
    return f"{n:,}".replace(",", sep) if LANG == "fr" else f"{n:,}"


def size_fr(n: int) -> str:
    """Format a size the way Dolphin does: "3,0 Gio (3 167 970 198 octets)"."""
    if n < 1024:
        return tr_n(n, "{n} octet", "{n} octets")
    v = n / 1024
    units = (tr("Kio"), tr("Mio"), tr("Gio"), tr("Tio"))
    i = 0
    while v >= 1024 and i < len(units) - 1:
        v /= 1024
        i += 1
    short = f"{v:.1f}"
    if LANG == "fr":
        short = short.replace(".", ",")
    return tr("{size} {unit} ({bytes} octets)", size=short, unit=units[i], bytes=_grouped(n))


def date_fr(ts: float | None) -> str:
    """Format a timestamp as a long date in the interface language, or an em dash if missing."""
    if not ts:
        return "—"
    s = FR.toString(QDateTime.fromSecsSinceEpoch(int(ts)), tr("dddd d MMMM yyyy HH:mm:ss"))
    return s


def birth_time(path: str) -> float | None:
    """Return the file creation time if the filesystem provides it, else None."""
    try:
        st = os.stat(path, follow_symlinks=False)
        bt = getattr(st, "st_birthtime", None)
        if bt:
            return bt
    except OSError:
        return None
    from PySide6.QtCore import QFileInfo
    b = QFileInfo(path).birthTime()
    return b.toSecsSinceEpoch() if b.isValid() else None


# --------------------------------------------------------------------------
# Applications (.desktop)
# --------------------------------------------------------------------------
def _app_dirs():
    """Return existing XDG, Flatpak and Snap application directories, highest priority first."""
    dirs = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share"), "applications")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        dirs.append(os.path.join(d, "applications"))
    dirs += ["/var/lib/flatpak/exports/share/applications",
             os.path.join(HOME, ".local/share/flatpak/exports/share/applications"),
             "/var/lib/snapd/desktop/applications"]
    seen, out = set(), []
    for d in dirs:
        if d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    return out


class DesktopApp:
    """An application described by a .desktop file, able to build its command line and launch it."""
    def __init__(self, did, path, name, icon, exec_, mimes, nodisplay, terminal=False, workdir=""):
        self.id, self.path, self.name, self.icon, self.exec, self.mimes, self.nodisplay = (
            did, path, name, icon, exec_, mimes, nodisplay)
        self.terminal, self.workdir = terminal, workdir

    def qicon(self) -> QIcon:
        """Return the application's icon."""
        return app_icon(self.icon)

    def command(self, paths: list[str]) -> list[str]:
        """Build the command line from the Exec key, expanding field codes (%f, %F, %u, %U…)."""
        # string-level escapes of desktop files (\\s \\n \\t \\r \\\\), then the shell-like quoting
        value = re.sub(r"\\([sntr\\])", lambda m: {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}[m.group(1)],
                       self.exec)
        try:
            # inside double quotes, \$ and \` stand for $ and ` (shlex keeps the backslash)
            parts = [t.replace("\\$", "$").replace("\\`", "`") for t in shlex.split(value)]
        except ValueError:
            parts = value.split()
        out, used = [], False
        single = any("%f" in p or "%u" in p for p in parts)
        for p in parts:
            if p in ("@@", "@@u", "@@f"):          # marqueurs des lanceurs Flatpak
                continue
            if p in ("%f", "%u"):
                out += paths[:1]
                used = True
            elif p in ("%F", "%U"):
                out.extend(paths)
                used = True
            elif p == "%i":
                if self.icon:
                    out += ["--icon", self.icon]
            elif p == "%c":
                out.append(self.name)
            elif p == "%k":
                out.append(self.path)
            elif p in ("%d", "%D", "%n", "%N", "%v", "%m"):
                continue
            else:
                # a field code inside an argument (--file=%f, --name=%c)
                def code(m, paths=paths):
                    nonlocal used
                    c = m.group(1)
                    if c in "fu":
                        used = True
                        return paths[0] if paths else ""
                    return {"%": "%", "c": self.name, "k": self.path}.get(c, "")
                out.append(re.sub(r"%([%fuckdDnNvmiFU])", code, p))
        if not used:
            out.extend(paths)
        self._single = single
        return out

    def launch(self, paths: list[str]) -> bool:
        """Launch the application on paths (one instance per file for %f/%u); return False on failure."""
        cmds = []
        base = self.command(paths)
        if getattr(self, "_single", False) and len(paths) > 1:
            cmds = [self.command([p]) for p in paths]     # %f / %u : une instance par fichier
        else:
            cmds = [base]
        ok = True
        for cmd in cmds:
            if self.terminal:
                # how each terminal takes a command: xdg-terminal-exec and kitty as plain arguments,
                # gnome-terminal after "--" (its -e wants one string), the others after -e
                term = next((t for t in ("xdg-terminal-exec", "konsole", "gnome-terminal", "xfce4-terminal",
                                         "kitty", "alacritty", "foot", "x-terminal-emulator", "xterm")
                             if shutil.which(t)), None)
                if term:
                    sep = {"xdg-terminal-exec": [], "kitty": [], "foot": [], "gnome-terminal": ["--"]}.get(term, ["-e"])
                    cmd = [term] + sep + cmd
            try:
                subprocess.Popen(cmd, start_new_session=True, env=clean_env(),
                                 cwd=self.workdir if self.workdir and os.path.isdir(self.workdir) else None,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                ok = False
        return ok


def open_files(paths: list[str], fallback=None) -> None:
    """Open files with their registered default application (mimeapps.list).
    When no application is known, let the system decide (fallback)."""
    db = QMimeDatabase()
    groups: dict[str, list[str]] = {}
    for p in paths:
        groups.setdefault(db.mimeTypeForFile(p).name(), []).append(p)
    for mime, files in groups.items():
        app = default_app(mime)
        if app is not None and app.launch(files):
            continue
        if fallback:
            for f in files:
                fallback(f)


_APPS: dict[str, DesktopApp] | None = None


def all_apps() -> dict[str, DesktopApp]:
    """Parse and cache all installed .desktop applications, keyed by desktop file ID."""
    global _APPS
    if _APPS is not None:
        return _APPS
    apps: dict[str, DesktopApp] = {}
    lang = (QLocale().name() or "fr_FR")
    for base in reversed(_app_dirs()):  # les dossiers prioritaires écrasent les autres
        for root, _d, files in os.walk(base):
            for f in files:
                if not f.endswith(".desktop"):
                    continue
                path = os.path.join(root, f)
                did = os.path.relpath(path, base).replace("/", "-")
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                try:
                    cp.read(path, encoding="utf-8")
                    e = cp["Desktop Entry"]
                except (configparser.Error, KeyError, UnicodeDecodeError):
                    continue
                if e.get("Hidden", "false").lower() == "true":
                    apps.pop(did, None)   # "deleted" by the user or the system: gone everywhere
                    continue
                try_exec = e.get("TryExec", "")
                if try_exec and not (shutil.which(try_exec) if not os.path.isabs(try_exec)
                                     else os.access(try_exec, os.X_OK)):
                    apps.pop(did, None)   # its program is not installed
                    continue
                if e.get("Type", "Application") != "Application" or not e.get("Exec"):
                    continue
                name = e.get(f"Name[{lang}]") or e.get(f"Name[{lang[:2]}]") or e.get("Name") or did
                apps[did] = DesktopApp(did, path, name, e.get("Icon", ""), e.get("Exec", ""),
                                       [m for m in e.get("MimeType", "").split(";") if m],
                                       e.get("NoDisplay", "false").lower() == "true"
                                       or e.get("Hidden", "false").lower() == "true",
                                       e.get("Terminal", "false").lower() == "true", e.get("Path", ""))
    _APPS = apps
    return apps


def app_icon(name: str) -> QIcon:
    """Resolve an application icon from a path, the icon theme or common icon directories."""
    if not name:
        return ui_icon("open")
    if os.path.isabs(name) and os.path.exists(name):
        return QIcon(name)
    ic = QIcon.fromTheme(name)
    if not ic.isNull():
        return ic
    for base in ("/usr/share/icons/hicolor", "/usr/share/icons/breeze", "/usr/share/icons/Adwaita",
                 os.path.join(HOME, ".local/share/icons/hicolor"), "/var/lib/flatpak/exports/share/icons/hicolor"):
        for sub in ("scalable/apps", "256x256/apps", "128x128/apps", "64x64/apps", "48x48/apps", "apps/48"):
            for ext in (".svg", ".png"):
                p = os.path.join(base, sub, name + ext)
                if os.path.exists(p):
                    return QIcon(p)
    for ext in (".png", ".svg", ".xpm"):
        p = os.path.join("/usr/share/pixmaps", name + ext)
        if os.path.exists(p):
            return QIcon(p)
    return ui_icon("open")


# --------------------------------------------------------------------------
# Associations type → application (norme XDG « mimeapps.list »), sans dépendre de xdg-mime
# --------------------------------------------------------------------------
def mime_names(mime: str) -> list[str]:
    """Return the MIME name, its canonical name and aliases (e.g. video/matroska ⇄ video/x-matroska)."""
    db = QMimeDatabase()
    mt = db.mimeTypeForName(mime)
    names = [mime]
    if mt.isValid():
        for n in [mt.name()] + list(mt.aliases()):
            if n not in names:
                names.append(n)
    # alias connus absents de certaines versions de shared-mime-info
    extra = {"video/matroska": "video/x-matroska", "video/x-matroska": "video/matroska",
             "audio/matroska": "audio/x-matroska", "audio/x-matroska": "audio/matroska"}
    if mime in extra and extra[mime] not in names:
        names.append(extra[mime])
    return names


def _config_home():
    """Return the XDG config home directory."""
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")


def _mimeapps_files() -> list[str]:
    """Return existing mimeapps.list/defaults.list files in XDG lookup order."""
    desktops = [d.lower() for d in (os.environ.get("XDG_CURRENT_DESKTOP") or "").split(":") if d]
    cfg_dirs = [_config_home()] + (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":")
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share")
    data_dirs = [data_home] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    files = []
    for d in cfg_dirs:
        files += [os.path.join(d, f"{de}-mimeapps.list") for de in desktops] + [os.path.join(d, "mimeapps.list")]
    for d in data_dirs:
        ad = os.path.join(d, "applications")
        files += [os.path.join(ad, f"{de}-mimeapps.list") for de in desktops]
        files += [os.path.join(ad, "mimeapps.list"), os.path.join(ad, "defaults.list")]
    return [f for f in files if os.path.isfile(f)]


def _read_list(path):
    """Parse a mimeapps.list-style file, or return None on error."""
    cp = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",))
    cp.optionxform = str
    try:
        cp.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        return None
    return cp


def default_app(mime: str) -> DesktopApp | None:
    """Return the default application for a MIME type following the XDG mimeapps rules."""
    apps = all_apps()
    names = mime_names(mime)
    removed: set[str] = set()
    for f in _mimeapps_files():
        cp = _read_list(f)
        if cp is None:
            continue
        for sec in ("Default Applications",):
            if cp.has_section(sec):
                for n in names:
                    for did in cp.get(sec, n, fallback="").split(";"):
                        did = did.strip()
                        if did and did in apps and did not in removed:
                            return apps[did]
        if cp.has_section("Removed Associations"):
            for n in names:
                removed |= {x for x in cp.get("Removed Associations", n, fallback="").split(";") if x}
    # sinon : première application ajoutée puis première qui déclare le type
    for f in _mimeapps_files():
        cp = _read_list(f)
        if cp is not None and cp.has_section("Added Associations"):
            for n in names:
                for did in cp.get("Added Associations", n, fallback="").split(";"):
                    if did.strip() in apps and did.strip() not in removed:
                        return apps[did.strip()]
    rec, _ = apps_for(mime)
    return rec[0] if rec else None


def apps_for(mime_name: str) -> tuple[list[DesktopApp], list[DesktopApp]]:
    """Return (applications recommended for this type, all the others), sorted by name."""
    db = QMimeDatabase()
    names = set(mime_names(mime_name))
    for n in list(names):
        mt = db.mimeTypeForName(n)
        if mt.isValid():
            for anc in mt.allAncestors():
                if anc != "application/octet-stream":
                    names |= set(mime_names(anc))
    rec, other = [], []
    for a in all_apps().values():
        # NoDisplay only hides an app from menus (freedesktop spec): it stays a valid
        # handler for the types it declares, e.g. wine.desktop for .exe files.
        if names & set(a.mimes):
            rec.append(a)
        elif not a.nodisplay:
            other.append(a)
    key = lambda a: a.name.lower()  # noqa: E731
    return sorted(rec, key=key), sorted(other, key=key)


def _edit_list(path: str, changes: dict, only_existing: bool = False) -> bool:
    """Change some keys of a mimeapps.list-style file line by line, keeping everything else
    (comments, order, lines Kestrel does not understand, any encoding) as it is.
    changes: {section: {key: value, or None to remove}}. A key repeated in the file, or a
    section repeated, is changed everywhere (readers take the last one). With only_existing,
    keys that are not in the file already are left out. A symlinked file is written through
    its link. False if the file cannot be read or written."""
    path = os.path.realpath(path)
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as fh:
            lines = fh.read().splitlines(True)
    except FileNotFoundError:
        lines = []
    except OSError:
        return False

    def header(ln):
        st = ln.strip().lstrip("\ufeff")   # a byte order mark before the first section
        return st[1:-1] if st.startswith("[") and st.endswith("]") else None

    def key_of(ln):
        st = ln.strip()
        return st.split("=", 1)[0].strip() if "=" in st and not st.startswith("#") else None

    # sections as (name, first line, end line), in order
    spans, sec, start = [], None, 0
    for n, ln in enumerate(lines):
        h = header(ln)
        if h is not None:
            spans.append((sec, start, n))
            sec, start = h, n
    spans.append((sec, start, len(lines)))
    last_span = {name: k for k, (name, _a, _b) in enumerate(spans) if name is not None}
    present = {(name, key_of(lines[n])) for name, a, b in spans for n in range(a, b)}

    out = []
    for k, (name, a, b) in enumerate(spans):
        keys = changes.get(name, {})
        body = []
        for n in range(a, b):
            key = key_of(lines[n])
            if key in keys:
                val = keys[key]
                if val is not None:
                    body.append(f"{key}={val}\n")
                continue
            body.append(lines[n])
        if last_span.get(name) == k and not only_existing:
            adds = [f"{key}={val}\n" for key, val in keys.items()
                    if val is not None and (name, key) not in present]
            if adds:
                tail = 0   # new keys go before the section's trailing blank lines
                while tail < len(body) - 1 and not body[len(body) - 1 - tail].strip():
                    tail += 1
                at = len(body) - tail
                if at and not body[at - 1].endswith("\n"):
                    body[at - 1] += "\n"
                body[at:at] = adds
        out += body
    if not only_existing:
        for name, keys in changes.items():
            adds = {k: v for k, v in keys.items() if v is not None}
            if adds and name not in last_span:
                if out and not out[-1].endswith("\n"):
                    out[-1] += "\n"
                if out and out[-1].strip():
                    out.append("\n")
                out.append(f"[{name}]\n")
                out += [f"{k}={v}\n" for k, v in adds.items()]
    if out == lines:
        return True
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".kestrel-tmp"
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.writelines(out)
        os.replace(tmp, path)
    except OSError:
        return False
    return True


def _list_value(path: str, section: str, key: str) -> str:
    """A key's value in a mimeapps.list-style file ("" if absent), read leniently; the last
    one wins when the key or the section is repeated (as GLib reads it)."""
    sec, found = None, ""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            for ln in fh:
                st = ln.strip().lstrip("\ufeff")
                if st.startswith("[") and st.endswith("]"):
                    sec = st[1:-1]
                elif sec == section and "=" in st and st.split("=", 1)[0].strip() == key:
                    found = st.split("=", 1)[1].strip()
    except OSError:
        pass
    return found


def set_default_app(app: DesktopApp, mime: str) -> bool:
    """Write the association to ~/.config/mimeapps.list (read by KDE, GNOME, xdg-open…),
    changing only its lines: the rest of the file (other associations, comments) is kept."""
    path = os.path.join(_config_home(), "mimeapps.list")
    changes = {"Default Applications": {}, "Added Associations": {}, "Removed Associations": {}}
    for n in mime_names(mime):
        changes["Default Applications"][n] = app.id
        added = [x for x in _list_value(path, "Added Associations", n).split(";") if x and x != app.id]
        changes["Added Associations"][n] = ";".join([app.id] + added) + ";"
        removed = _list_value(path, "Removed Associations", n)
        if removed:
            rem = [x for x in removed.split(";") if x and x != app.id]
            changes["Removed Associations"][n] = ";".join(rem) + ";" if rem else None
    if not _edit_list(path, changes):
        return False
    # le fichier spécifique au bureau (ex. kde-mimeapps.list) a priorité : on le met à jour s'il existe
    for de in [d.lower() for d in (os.environ.get("XDG_CURRENT_DESKTOP") or "").split(":") if d]:
        dp = os.path.join(_config_home(), f"{de}-mimeapps.list")
        if os.path.isfile(dp):
            _edit_list(dp, {"Default Applications": {n: app.id for n in mime_names(mime)}}, only_existing=True)
    # prévenir KDE pour que Dolphin et les autres applications le voient tout de suite
    for tool in ("kbuildsycoca6", "kbuildsycoca5"):
        if shutil.which(tool):
            try:
                subprocess.Popen([tool], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            except OSError:
                pass
            break
    return True


class AppChooser(QDialog):
    """Application picker, for "Open with…" or for changing the default association."""

    def __init__(self, parent, mime_name: str, mime_comment: str, file_label: str, open_mode: bool):
        super().__init__(parent)
        self.setWindowTitle(tr("Ouvrir avec") if open_mode else tr("Choisir l'application par défaut"))
        self.resize(460, 560)
        self.mime = mime_name
        lay = QVBoxLayout(self)
        lbl = QLabel(tr("Choisissez l'application pour ouvrir <b>{file}</b>", file=file_label))
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        sub = QLabel(tr("Type : {comment} ({mime})", comment=mime_comment, mime=mime_name))
        sub.setObjectName("infoKey")   # dim, from the stylesheet
        sub.setWordWrap(True)
        lay.addWidget(sub)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher une application…"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        smooth(self.list)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        lay.addWidget(self.list, 1)
        self.remember = QCheckBox(tr("Toujours utiliser cette application pour ce type de fichier"))
        self.remember.setChecked(not open_mode)
        lay.addWidget(self.remember)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Ouvrir") if open_mode else tr("Valider"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("Annuler"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        rec, other = apps_for(mime_name)
        cur = default_app(mime_name)
        self._add_header(tr("Applications recommandées"))
        for a in rec:
            self._add_app(a, a is cur)
        if not rec:
            self._add_header("  " + tr("(aucune application déclarée pour ce type)"))
        self._add_header(tr("Autres applications"))
        for a in other:
            self._add_app(a, False)
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) is not None:
                self.list.setCurrentItem(it)
                break
        if cur:
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.UserRole) is cur:
                    self.list.setCurrentRow(i)

    def _add_header(self, text):
        """Append a bold, non-selectable section header to the list."""
        it = QListWidgetItem(text)
        it.setFlags(Qt.NoItemFlags)
        f = it.font()
        f.setBold(True)
        it.setFont(f)
        self.list.addItem(it)

    def _add_app(self, a, is_default):
        """Append an application entry to the list."""
        it = QListWidgetItem(a.qicon(), a.name + ("   " + tr("(par défaut)") if is_default else ""))
        it.setData(Qt.UserRole, a)
        it.setToolTip(a.exec)
        self.list.addItem(it)

    def _filter(self, text):
        """Hide applications whose name does not match the search text."""
        q = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            a = it.data(Qt.UserRole)
            it.setHidden(bool(q) and (a is None or q not in a.name.lower()))

    def chosen(self) -> DesktopApp | None:
        """Return the selected application, or None."""
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None


# --------------------------------------------------------------------------
# Fenêtre Propriétés
# --------------------------------------------------------------------------
class _Bridge(QObject):
    """Signals used by worker threads to hand results back to the dialog in the GUI thread."""
    sizeProgress = Signal(int, int, int, bool)       # octets, fichiers, dossiers, terminé
    hashProgress = Signal(str, int)                  # algo, pourcentage
    hashDone = Signal(str, str)                      # algo, valeur hexadécimale
    details = Signal(list)


def _is_hex(text: str) -> bool:
    """Tell whether a checksum field holds a computed value (not empty, "computing" or an error)."""
    return bool(text) and all(c in "0123456789abcdef" for c in text)


FILE_PERMS = [(tr("Interdit"), 0), (tr("Lecture seule"), 4), (tr("Lecture et écriture"), 6)]
DIR_PERMS = [(tr("Interdit"), 0), (tr("Peut afficher le contenu"), 5), (tr("Peut afficher et modifier le contenu"), 7)]


def _scrolled(w: QWidget) -> QScrollArea:
    """w in a frameless scroll area that follows the dialog's width."""
    sa = QScrollArea()
    sa.setWidget(w)
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sa.viewport().setAutoFillBackground(False)
    w.setAutoFillBackground(False)
    return sa


class PathText(QTextEdit):
    """Read-only, selectable text that wraps anywhere and grows to fit its lines, for paths:
    a QLabel only wraps at spaces, so a long file name overflowed or was cut."""

    def __init__(self, text: str):
        super().__init__()
        self.setPlainText(text)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet("QTextEdit { background: transparent; border: none; padding: 0; }")
        self.document().setDocumentMargin(0)
        self.viewport().setCursor(Qt.IBeamCursor)
        self._fit()

    def _fit(self):
        self.document().setTextWidth(max(1, self.viewport().width()))
        h = int(self.document().size().height() + 0.99)
        if self.height() != h:
            self.setFixedHeight(max(h, self.fontMetrics().height()))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()


class PropertiesDialog(QDialog):
    """Properties dialog for one or several paths: General, Permissions, Checksums and Details tabs.
    Changes (permissions, group, rename) are applied on OK."""
    def __init__(self, win, paths: list[str]):
        super().__init__(win)
        self.win = win
        self.paths = [os.path.normpath(p) for p in paths]
        self.single = len(self.paths) == 1
        self.path = self.paths[0]
        self._alive = True
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.mime_db = QMimeDatabase()
        name = os.path.basename(self.path) or self.path
        self.setWindowTitle(tr("Propriétés de {name}", name=name) if self.single
                            else tr("Propriétés de {n} éléments", n=len(self.paths)))
        self.resize(560, 600)
        try:
            self.st = os.lstat(self.path)
        except OSError as e:
            self.st = None
            QMessageBox.warning(win, APP_NAME, str(e))
        self.is_dir = self.single and os.path.isdir(self.path)
        self.mt = self.mime_db.mimeTypeForFile(self.path)
        self.bridge = _Bridge(self)
        self.bridge.sizeProgress.connect(self._size_progress)
        self.bridge.hashProgress.connect(self._hash_progress)
        self.bridge.hashDone.connect(self._hash_done)
        self.bridge.details.connect(self._details_ready)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        # the tabs scroll rather than squeeze their rows (the media rows arrive after ffprobe)
        self.tabs.addTab(_scrolled(self._general()), tr("Général"))
        self.tabs.addTab(_scrolled(self._perms()), tr("Droits d'accès"))
        self.hash_tab = self.tabs.addTab(_scrolled(self._checksums()), tr("Sommes de contrôle"))
        tst = self._target_stat()
        self.tabs.setTabEnabled(self.hash_tab, self.single and not self.is_dir and tst is not None
                                and stat.S_ISREG(tst.st_mode))
        self.tabs.addTab(_scrolled(self._details()), tr("Détails"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Ok"))
        bb.button(QDialogButtonBox.Ok).setIcon(ui_icon("check"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("Annuler"))
        bb.button(QDialogButtonBox.Cancel).setIcon(ui_icon("close"))
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(bb)
        if self.is_dir or not self.single:
            threading.Thread(target=self._size_worker, daemon=True).start()

    def done(self, r):
        """Mark the dialog as closed so worker threads stop, then close it."""
        self._alive = False
        super().done(r)

    # ----- Général
    def _row(self, form, key, value, selectable=True, path=False):
        """Add a "key: value" row to a form and return the value widget. A path is shown in a
        PathText, which wraps anywhere (a long file name has no space to wrap at)."""
        v = value if isinstance(value, QWidget) else PathText(value) if path else QLabel(value)
        if isinstance(v, QLabel):
            v.setWordWrap(True)
            if selectable:
                v.setTextInteractionFlags(Qt.TextSelectableByMouse)
        k = QLabel(tr("{key} :", key=key))
        k.setObjectName("infoKey")
        form.addRow(k, v)
        return v

    def _sep(self, form):
        """Add a horizontal separator line to a form."""
        f = QFrame()
        f.setFrameShape(QFrame.HLine)
        f.setObjectName("formSep")   # colored by the stylesheet, so it follows the theme
        form.addRow(f)

    def _target_stat(self):
        """stat of the single item, links followed (None if it cannot be read, or a broken link)."""
        try:
            return os.stat(self.path)
        except OSError:
            return None

    def _general(self):
        """Build the General tab: name, type, location, sizes, dates and device usage."""
        w = QWidget()
        form = QFormLayout(w)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        form.setContentsMargins(18, 18, 18, 18)
        top = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(icon_for(self.path, self.is_dir).pixmap(56, 56) if self.single
                       else ui_icon("copy").pixmap(48, 48))
        icon.setFixedSize(64, 64)
        icon.setAlignment(Qt.AlignCenter)
        self.name_edit = QLineEdit(os.path.basename(self.path) if self.single else tr("{n} éléments", n=len(self.paths)))
        self.name_edit.setEnabled(self.single and self.path != "/")
        top.addWidget(icon)
        top.addWidget(self.name_edit, 1)
        form.addRow(top)
        self._sep(form)
        st = self.st
        if self.single:
            comment = tr("Dossier") if self.is_dir else (self.mt.comment() or self.mt.name())
            self._row(form, tr("Type"), comment)
            if self.is_dir:
                self.content_lbl = self._row(form, tr("Contenu"), tr("Calcul en cours…"))
            else:
                self._row(form, tr("Contenu"), self.mt.name())
            if st and stat.S_ISLNK(st.st_mode):
                self._row(form, tr("Lien vers"), os.readlink(self.path), path=True)
            if not self.is_dir:
                self._open_with_row(form)
        else:
            nd = sum(1 for p in self.paths if os.path.isdir(p))
            nf = len(self.paths) - nd
            self._row(form, tr("Type"), ", ".join(
                [tr_n(nf, "{n} fichier", "{n} fichiers")] * bool(nf) + [tr_n(nd, "{n} dossier", "{n} dossiers")] * bool(nd)))
            self.content_lbl = self._row(form, tr("Contenu"), tr("Calcul en cours…"))
        self._sep(form)
        # items from several folders (search results, Firefox…): the folder they share
        where = os.path.commonpath([os.path.dirname(os.path.normpath(p)) or "/" for p in self.paths])
        self._row(form, tr("Emplacement"), where or "/", path=True)
        if self.single and not self.is_dir and st:
            tst = self._target_stat() or st   # a link: the size of what it points to
            self._row(form, tr("Taille"), size_fr(tst.st_size))
            self._row(form, tr("Taille sur disque"), size_fr(tst.st_blocks * 512))
        else:
            self.size_lbl = self._row(form, tr("Taille"), tr("Calcul en cours…"))
            self.disk_lbl = self._row(form, tr("Taille sur disque"), tr("Calcul en cours…"))
        if self.single and st:
            self._sep(form)
            self._row(form, tr("Création"), date_fr(birth_time(self.path)))
            self._row(form, tr("Modification"), date_fr(st.st_mtime))
            self._row(form, tr("Accès"), date_fr(st.st_atime))
        if self.single:
            from PySide6.QtCore import QStorageInfo
            # a pipe would block QStorageInfo: ask about its folder
            si = QStorageInfo(self.path if self.is_dir or (self.st and stat.S_ISREG(self.st.st_mode))
                              else os.path.dirname(self.path))
            if si.isValid() and si.bytesTotal():
                self._sep(form)
                used = si.bytesTotal() - si.bytesAvailable()
                bar = QProgressBar()
                bar.setRange(0, 1000)
                bar.setValue(int(used / si.bytesTotal() * 1000))
                bar.setTextVisible(False)
                bar.setFixedHeight(8)
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(4)
                bl.addWidget(QLabel(f"{si.displayName() or si.rootPath()} ({bytes(si.fileSystemType()).decode()})"))
                bl.addWidget(bar)
                free = QLabel(tr("{free} libres sur {total}", free=size_fr(si.bytesAvailable()).split(" (")[0],
                                 total=size_fr(si.bytesTotal()).split(" (")[0]))
                free.setObjectName("infoKey")
                bl.addWidget(free)
                self._row(form, tr("Périphérique"), box)
        return w

    def _open_with_row(self, form):
        """Add the "Open with" row showing the default application and a change button."""
        box = QWidget()
        hl = QHBoxLayout(box)
        hl.setContentsMargins(0, 0, 0, 0)
        self.app_icon_lbl = QLabel()
        self.app_name_lbl = QLabel()
        btn = QPushButton(ui_icon("rename"), tr("Modifier…"))
        btn.clicked.connect(self._change_app)
        hl.addWidget(self.app_icon_lbl)
        hl.addWidget(self.app_name_lbl, 1)
        hl.addWidget(btn)
        self._row(form, tr("Ouvrir avec"), box)
        self._refresh_app()

    def _refresh_app(self):
        """Update the "Open with" row with the current default application."""
        a = default_app(self.mt.name())
        if a:
            self.app_icon_lbl.setPixmap(a.qicon().pixmap(20, 20))
            self.app_name_lbl.setText(a.name)
        else:
            self.app_icon_lbl.clear()
            self.app_name_lbl.setText(tr("Aucune application par défaut"))

    def _change_app(self):
        """Let the user pick a new default application for this file type."""
        dlg = AppChooser(self, self.mt.name(), self.mt.comment(), os.path.basename(self.path), open_mode=False)
        if dlg.exec() == QDialog.Accepted and dlg.chosen():
            if set_default_app(dlg.chosen(), self.mt.name()):
                self._refresh_app()
            else:
                QMessageBox.warning(self, APP_NAME, tr("Impossible d'écrire ~/.config/mimeapps.list."))

    def _size_worker(self):
        """Compute total size, disk usage and item counts recursively (worker thread)."""
        total = disk = files = dirs = 0
        last = time.monotonic()
        stack = []
        for p in self.paths:
            try:
                # one item: a link stands for its target; several: each counted as itself
                st = os.stat(p) if self.single else os.lstat(p)
            except OSError:
                try:
                    st = os.lstat(p)   # broken link
                except OSError:
                    continue
            if stat.S_ISDIR(st.st_mode):
                stack.append(p)
                if not self.single:
                    dirs += 1
            else:
                files += 1
                total += st.st_size
                disk += st.st_blocks * 512
        while stack and self._alive:
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if stat.S_ISDIR(st.st_mode):
                            dirs += 1
                            stack.append(e.path)
                        else:
                            files += 1
                            total += st.st_size
                            disk += st.st_blocks * 512
            except OSError:
                continue
            if time.monotonic() - last > 0.2:
                last = time.monotonic()
                self._disk = disk
                self.bridge.sizeProgress.emit(total, files, dirs, False)
        self._disk = disk
        if self._alive:
            self.bridge.sizeProgress.emit(total, files, dirs, True)

    @Slot(int, int, int, bool)
    def _size_progress(self, total, files, dirs, done):
        """Display size computation progress in the General tab."""
        suffix = "" if done else "  " + tr("(calcul en cours…)")
        def n(x):
            return _grouped(x, "\u202f")
        self.content_lbl.setText(tr_n(files, "{count} fichier", "{count} fichiers", count=n(files)) + ", "
                                 + tr_n(dirs, "{count} sous-dossier", "{count} sous-dossiers", count=n(dirs))
                                 + suffix)
        self.size_lbl.setText(size_fr(total))
        self.disk_lbl.setText(size_fr(getattr(self, "_disk", 0)))

    # ----- Droits d'accès
    def _perms(self):
        """Build the Permissions tab: owner/group/other access, executable flag, ownership.

        With several items, each class shows the common choice or "Mixte (inchangé)", which
        leaves every item's own bits alone; folders and files may be mixed (a choice is
        translated for each: "Lecture seule" is r-- on a file, r-x on a folder). The
        executable box is tri-state when the files differ."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(18, 18, 18, 18)
        self.perm_targets = []   # (path, lstat, is_dir), symlinks left out
        link_stats = []          # symlinks: their owner is shown, their rights cannot change
        for p in self.paths:
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISLNK(st.st_mode):
                self.perm_targets.append((p, st, stat.S_ISDIR(st.st_mode)))
            else:
                link_stats.append(st)
        only_links = bool(link_stats) and not self.perm_targets
        kinds = {d for _, _, d in self.perm_targets}
        self.any_dir, self.any_file = True in kinds, False in kinds
        self.perm_opts = DIR_PERMS if kinds == {True} else FILE_PERMS
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        lay.addWidget(QLabel("<b>" + tr("Droits d'accès") + "</b>"))
        self.perm_boxes = []
        for r, (label, shift) in enumerate(((tr("Propriétaire"), 6), (tr("Groupe"), 3), (tr("Autres"), 0))):
            cb = QComboBox()
            for text, val in self.perm_opts:
                cb.addItem(text, val)
            # each item's bits, in the options' terms (x of a file is the separate box)
            vals = {self._as_choice((st.st_mode >> shift) & 7, is_dir) for _, st, is_dir in self.perm_targets}
            raw = {(st.st_mode >> shift) & 7 for _, st, _ in self.perm_targets}
            idx = -1
            if len(vals) == 1:
                v = next(iter(vals))
                idx = next((i for i, (_, ov) in enumerate(self.perm_opts) if ov == v), -1)
                if idx < 0:
                    cb.addItem(tr("Particulier ({rwx})", rwx=self._rwx(next(iter(raw)))), -1)
                    idx = cb.count() - 1
            elif vals:
                cb.addItem(tr("Mixte (inchangé)"), -1)
                idx = cb.count() - 1
            cb.setCurrentIndex(max(0, idx))
            k = QLabel(tr("{key} :", key=label))
            k.setObjectName("infoKey")
            grid.addWidget(k, r, 0, Qt.AlignRight)
            grid.addWidget(cb, r, 1)
            self.perm_boxes.append((cb, shift))
        lay.addLayout(grid)
        self.exec_cb = QCheckBox(tr("Est exécutable") if self.single or not self.any_dir else tr("Fichiers exécutables"))
        execs = {bool(st.st_mode & 0o100) for _, st, d in self.perm_targets if not d}
        if len(execs) > 1:
            self.exec_cb.setTristate(True)
            self.exec_cb.setCheckState(Qt.PartiallyChecked)
            self.exec_cb.setToolTip(tr("État intermédiaire : chaque fichier garde le sien"))
        else:
            self.exec_cb.setChecked(execs == {True})
        self.exec_cb.setVisible(self.any_file)
        self._exec_initial = self.exec_cb.checkState()
        lay.addWidget(self.exec_cb)
        self.recursive_cb = QCheckBox(tr("Appliquer aussi au contenu du dossier") if self.single
                                      else tr("Appliquer aussi au contenu des dossiers"))
        self.recursive_cb.setVisible(self.any_dir)
        lay.addWidget(self.recursive_cb)
        lay.addSpacing(14)
        lay.addWidget(QLabel("<b>" + tr("Propriété") + "</b>"))
        og = QGridLayout()
        og.setHorizontalSpacing(14)
        og.setVerticalSpacing(10)

        def name_of(get, ident):
            try:
                return get(ident)
            except KeyError:
                return str(ident)
        shown = [st for _, st, _ in self.perm_targets] or link_stats
        owners = {name_of(lambda u: pwd.getpwuid(u).pw_name, st.st_uid) for st in shown}
        groups = {name_of(lambda g: grp.getgrgid(g).gr_name, st.st_gid) for st in shown}
        k1 = QLabel(tr("Utilisateur :"))
        k1.setObjectName("infoKey")
        og.addWidget(k1, 0, 0, Qt.AlignRight)
        og.addWidget(QLabel(", ".join(sorted(owners)) or "?"), 0, 1)
        k2 = QLabel(tr("Groupe :"))
        k2.setObjectName("infoKey")
        self.group_cb = QComboBox()
        names = []
        for gid in sorted(set(os.getgroups()) | {os.getgid()}):
            try:
                names.append(grp.getgrgid(gid).gr_name)
            except KeyError:
                pass
        self.group_mixed = len(groups) > 1
        if self.group_mixed:
            names.insert(0, self.MIXED_GROUP)
        elif groups and next(iter(groups)) not in names:
            names.insert(0, next(iter(groups)))
        self.group_cb.addItems(names)
        self.group_cb.setCurrentText(self.MIXED_GROUP if self.group_mixed else next(iter(groups), ""))
        mine = bool(self.perm_targets) and all(st.st_uid == os.getuid() or os.getuid() == 0
                                               for _, st, _ in self.perm_targets)
        self.group_cb.setEnabled(mine)
        og.addWidget(k2, 1, 0, Qt.AlignRight)
        og.addWidget(self.group_cb, 1, 1)
        og.setColumnStretch(1, 1)
        lay.addLayout(og)
        lay.addSpacing(10)
        self.mode_lbl = QLabel()
        self.mode_lbl.setObjectName("infoKey")
        lay.addWidget(self.mode_lbl)
        lay.addStretch(1)
        for cb, _ in self.perm_boxes:
            cb.setEnabled(mine)
            cb.currentIndexChanged.connect(self._update_mode_lbl)
        self.exec_cb.setEnabled(mine)
        self.exec_cb.stateChanged.connect(self._update_mode_lbl)
        if not mine:
            note = QLabel(tr("Les droits d'un lien symbolique ne se modifient pas : ce sont ceux de sa cible "
                             "qui comptent.") if only_links else
                          tr("Vous n'êtes pas le propriétaire : les droits ne peuvent pas être modifiés.")
                          if self.single else tr("Certains éléments ne vous appartiennent pas : "
                                                 "les droits ne peuvent pas être modifiés."))
            note.setObjectName("infoKey")
            note.setWordWrap(True)
            lay.insertWidget(lay.count() - 1, note)
        self._update_mode_lbl()
        return w

    MIXED_GROUP = tr("(groupes variés : inchangé)")

    @staticmethod
    def _as_choice(bits: int, is_dir: bool) -> int:
        """A class's 3 bits as the option value: folders keep rwx, files drop x (own box)."""
        return bits if is_dir else bits & 6

    @staticmethod
    def _for_kind(val: int, is_dir: bool) -> int:
        """An option value for an item of the other kind: r/rw on a folder also opens it (x);
        a folder value on a file drops x."""
        if is_dir:
            return val | 1 if val & 4 else val
        return val & 6

    @staticmethod
    def _rwx(b):
        """Return the rwx string for a 3-bit permission value."""
        return ("r" if b & 4 else "-") + ("w" if b & 2 else "-") + ("x" if b & 1 else "-")

    def _mode_for(self, st, is_dir: bool, inside: bool = False) -> int:
        """The permission bits one item gets from the current choices (its own where unchanged).
        The executable box acts only once changed, and never on the files inside folders."""
        mode = stat.S_IMODE(st.st_mode)
        state = self.exec_cb.checkState()
        if inside or not self.any_file or state == self._exec_initial:
            state = Qt.PartiallyChecked   # keep each file's own x bits
        for cb, shift in self.perm_boxes:
            val = cb.currentData()
            if val == -1:
                continue
            bits = self._for_kind(val, is_dir)
            if not is_dir:
                old_x = (mode >> shift) & 1
                x = 0 if not val & 4 else 1 if state == Qt.Checked else 0 if state == Qt.Unchecked else old_x
                bits |= x
            mode = (mode & ~(7 << shift)) | (bits << shift)
        if not is_dir:
            if state == Qt.Checked:
                mode |= 0o100
                mode |= (mode & 0o044) >> 2   # x where it can be read
            elif state == Qt.Unchecked:
                mode &= ~0o111
        return mode

    def _new_mode(self) -> int | None:
        """The resulting bits when every item ends up with the same ones, else None."""
        modes = {self._mode_for(st, d) for _, st, d in self.perm_targets}
        return next(iter(modes)) if len(modes) == 1 else None

    def _update_mode_lbl(self):
        """Show the resulting symbolic and octal mode (or that it varies)."""
        if not self.perm_targets:
            return
        m = self._new_mode()
        if m is None:
            self.mode_lbl.setText(tr("Mode : variable selon les éléments"))
        else:
            _, st, _ = self.perm_targets[0]
            self.mode_lbl.setText(tr("Mode : {mode}   ({octal})", mode=stat.filemode((st.st_mode & ~0o7777) | m),
                                       octal=f"{m:04o}"))

    # ----- Sommes de contrôle
    def _checksums(self):
        """Build the Checksums tab: compare field and MD5/SHA-1/SHA-256/SHA-512 rows."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.addWidget(QLabel("<b>" + tr("Comparer") + "</b>"))
        self.compare = QLineEdit()
        self.compare.setPlaceholderText(tr("Collez ici la somme de contrôle attendue (MD5, SHA-1, SHA-256 ou SHA-512)"))
        self.compare.textChanged.connect(self._compare_changed)
        lay.addWidget(self.compare)
        self.compare_lbl = QLabel()
        lay.addWidget(self.compare_lbl)
        lay.addSpacing(10)
        lay.addWidget(QLabel("<b>" + tr("Calculer") + "</b>"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.hash_rows = {}
        for r, (algo, label) in enumerate((("md5", "MD5"), ("sha1", "SHA-1"), ("sha256", "SHA-256"),
                                           ("sha512", "SHA-512"))):
            k = QLabel(tr("{key} :", key=label))
            k.setObjectName("infoKey")
            field = QLineEdit()
            field.setReadOnly(True)
            field.setFont(self._mono())
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            bar.hide()
            calc = QPushButton(tr("Calculer"))
            calc.clicked.connect(lambda _=False, a=algo: self._start_hash(a))
            copy = QPushButton(ui_icon("copy"), "")
            copy.setToolTip(tr("Copier"))
            copy.setEnabled(False)
            copy.clicked.connect(lambda _=False, f=field: QApplication.clipboard().setText(f.text()))
            cell = QVBoxLayout()
            cell.setSpacing(2)
            cell.addWidget(field)
            cell.addWidget(bar)
            grid.addWidget(k, r, 0, Qt.AlignRight)
            grid.addLayout(cell, r, 1)
            grid.addWidget(calc, r, 2)
            grid.addWidget(copy, r, 3)
            self.hash_rows[algo] = (field, bar, calc, copy)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        lay.addStretch(1)
        return w

    @staticmethod
    def _mono():
        """Return a small monospace font for hash fields."""
        from PySide6.QtGui import QFont
        f = QFont("monospace")
        f.setStyleHint(QFont.Monospace)
        f.setPointSize(9)
        return f

    def _start_hash(self, algo):
        """Start computing a checksum in a background thread."""
        field, bar, calc, copy = self.hash_rows[algo]
        calc.setEnabled(False)
        bar.setValue(0)
        bar.show()
        field.setText(tr("Calcul en cours…"))
        threading.Thread(target=self._hash_worker, args=(algo,), daemon=True).start()

    def _hash_worker(self, algo):
        """Hash the file in 4 MiB chunks, reporting progress (worker thread)."""
        h = hashlib.new(algo)
        try:
            size = os.path.getsize(self.path) or 1
            done = 0
            last = 0
            with open(self.path, "rb") as fh:
                while self._alive:
                    chunk = fh.read(4 * 1024 * 1024)
                    if not chunk:
                        break
                    h.update(chunk)
                    done += len(chunk)
                    pct = int(done * 100 / size)
                    if pct != last:
                        last = pct
                        self.bridge.hashProgress.emit(algo, pct)
            if self._alive:
                self.bridge.hashDone.emit(algo, h.hexdigest())
        except OSError as e:
            if self._alive:
                self.bridge.hashDone.emit(algo, tr("Erreur : {error}", error=e))

    @Slot(str, int)
    def _hash_progress(self, algo, pct):
        """Update a checksum progress bar."""
        self.hash_rows[algo][1].setValue(pct)

    @Slot(str, str)
    def _hash_done(self, algo, value):
        """Show a computed checksum and re-run the comparison."""
        field, bar, calc, copy = self.hash_rows[algo]
        bar.hide()
        field.setText(value)
        field.setCursorPosition(0)
        calc.setEnabled(True)
        copy.setEnabled(_is_hex(value))
        self._compare_changed(self.compare.text())

    def _compare_changed(self, text):
        """Detect the algorithm from the pasted checksum length and compare, computing it if needed."""
        t = text.strip().lower()
        if not t:
            self.compare_lbl.setText("")
            return
        algo = {32: "md5", 40: "sha1", 64: "sha256", 128: "sha512"}.get(len(t))
        if not algo:
            self.compare_lbl.setText(f"<span style='color:{T['danger']}'>" + tr("Longueur non reconnue") + "</span>")
            return
        field = self.hash_rows[algo][0]
        if not _is_hex(field.text()):   # empty, being computed or an error
            self.compare_lbl.setText(tr("Somme {algo} reconnue — calcul…", algo=algo.upper()))
            if self.hash_rows[algo][2].isEnabled():
                self._start_hash(algo)
            return
        ok = field.text().lower() == t
        self.compare_lbl.setText(
            "<span style='color:#3fbf7f'>✓ " + tr("Les sommes de contrôle correspondent ({algo})", algo=algo.upper())
            + "</span>" if ok
            else f"<span style='color:{T['danger']}'>✗ "
            + tr("Les sommes de contrôle ne correspondent pas ({algo})", algo=algo.upper()) + "</span>")

    # ----- Détails
    def _details(self):
        """Build the Details tab: MIME, inode, device, image info, and media info via ffprobe."""
        w = QWidget()
        self.details_form = QFormLayout(w)
        self.details_form.setLabelAlignment(Qt.AlignRight)
        self.details_form.setHorizontalSpacing(14)
        self.details_form.setVerticalSpacing(8)
        self.details_form.setContentsMargins(18, 18, 18, 18)
        st = self.st
        rows = []
        full_path = tr("Chemin complet")
        if self.single and st:
            rows += [(tr("Type MIME"), self.mt.name()),
                     (tr("Extensions connues"), ", ".join(self.mt.suffixes()) or "—"),
                     (tr("Inode"), str(st.st_ino)), (tr("Liens physiques"), str(st.st_nlink)),
                     (tr("Périphérique"), f"{os.major(st.st_dev)}:{os.minor(st.st_dev)}"),
                     (full_path, self.path)]
            tst = self._target_stat()
            fmt = bytes(QImageReader.imageFormat(self.path)).decode() if tst and stat.S_ISREG(tst.st_mode) else ""
            if fmt:
                r = QImageReader(self.path)
                sz = r.size()
                rows += [(tr("Format d'image"), fmt.upper())]
                if sz.isValid():
                    mp = sz.width() * sz.height() / 1e6
                    rows += [(tr("Dimensions"), tr("{width} × {height} px ({mp} Mpx)", width=sz.width(), height=sz.height(),
                                                    mp=f"{mp:.1f}"))]
        for k, v in rows:
            self._row(self.details_form, k, v, path=k == full_path)
        mime = self.mt.name()
        if self.single and not self.is_dir and (mime.startswith(("video/", "audio/")) or mime in (
                "application/x-matroska", "application/ogg")) and shutil.which("ffprobe"):
            self.media_lbl = self._row(self.details_form, tr("Média"), tr("Analyse en cours…"))
            threading.Thread(target=self._ffprobe, daemon=True).start()
        return w

    def _ffprobe(self):
        """Read container and stream information with ffprobe (worker thread)."""
        try:
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                  "format=duration,bit_rate,format_long_name:format_tags=title:"
                                  "stream=codec_type,codec_long_name,codec_name,width,height,channels,"
                                  "sample_rate,r_frame_rate:stream_tags=language",
                                  "-of", "json", self.path], capture_output=True, text=True, timeout=15).stdout
            data = json.loads(out or "{}")
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            data = {}
        rows = []
        fmt = data.get("format", {})
        if fmt.get("format_long_name"):
            rows.append((tr("Conteneur"), fmt["format_long_name"]))
        if fmt.get("tags", {}).get("title"):
            rows.append((tr("Titre"), fmt["tags"]["title"]))
        if fmt.get("duration"):
            d = int(float(fmt["duration"]))
            rows.append((tr("Durée"), f"{d // 3600}:{d % 3600 // 60:02d}:{d % 60:02d}"))
        if fmt.get("bit_rate"):
            rows.append((tr("Débit"), tr("{rate} kbit/s", rate=_grouped(round(int(fmt["bit_rate"]) / 1000)))))
        audio = subs = 0
        for s in data.get("streams", []):
            t = s.get("codec_type")
            lang = s.get("tags", {}).get("language", "")
            lang = f" [{lang}]" if lang and lang != "und" else ""
            if t == "video" and s.get("width"):
                fps = s.get("r_frame_rate", "0/1").split("/")
                try:
                    f = float(fps[0]) / float(fps[1])
                except (ValueError, ZeroDivisionError):
                    f = 0
                rows.append((tr("Vidéo"), f"{s.get('codec_name', '?').upper()} — {s['width']} × {s['height']}"
                             + (" — " + tr("{fps} i/s", fps=f"{f:.3g}") if f else "")))
            elif t == "audio":
                audio += 1
                rows.append((tr("Audio {n}", n=audio), f"{s.get('codec_name', '?').upper()} — "
                             + tr("{channels} canaux", channels=s.get("channels", "?"))
                             + f" — {int(s.get('sample_rate', 0)) / 1000:g} kHz{lang}"))
            elif t == "subtitle":
                subs += 1
                rows.append((tr("Sous-titres {n}", n=subs), f"{s.get('codec_name', '?')}{lang}"))
        self.bridge.details.emit(rows)

    @Slot(list)
    def _details_ready(self, rows):
        """Replace the "analysing" placeholder with the media information rows."""
        if not rows:
            self.media_lbl.setText(tr("Aucune information disponible"))
            return
        self.details_form.removeRow(self.details_form.rowCount() - 1)
        for k, v in rows:
            self._row(self.details_form, k, v)

    # ----- validation
    def _apply(self):
        """Apply permission, group and name changes, report errors, and close."""
        errors = []
        # droits : each item from its own bits
        def chmod(path, mode, name):
            try:
                os.chmod(path, mode)
            except OSError as e:
                errors.append(tr("{name} : {error}", name=name, error=e))

        for p, st, is_dir in self.perm_targets:
            new = self._mode_for(st, is_dir)
            if not (is_dir and self.recursive_cb.isChecked()):
                if new != stat.S_IMODE(st.st_mode):
                    chmod(p, new, os.path.basename(p))
                continue
            # Walking the tree needs to enter each folder: a folder whose new rights let its
            # owner in is changed before it is entered (it may unlock its contents); one whose
            # new rights shut the owner out is changed after its contents, deepest first.
            def lets_in(mode):
                return mode & 0o500 == 0o500

            folders = []
            if new != stat.S_IMODE(st.st_mode):
                if lets_in(new):
                    chmod(p, new, os.path.basename(p))
                else:
                    folders.append((p, new, os.path.basename(p)))
            for root, ds, fs in os.walk(p, onerror=lambda e: errors.append(
                    tr("{name} : {error}", name=os.path.basename(e.filename or ""), error=e.strerror or e))):
                for d in ds:
                    dp = os.path.join(root, d)
                    try:
                        dst = os.lstat(dp)
                        if not stat.S_ISLNK(dst.st_mode):
                            dmode = self._mode_for(dst, True)
                            if lets_in(dmode):
                                if dmode != stat.S_IMODE(dst.st_mode):
                                    os.chmod(dp, dmode)   # before os.walk goes into it
                            else:
                                folders.append((dp, dmode, d))
                    except OSError as e:
                        errors.append(tr("{name} : {error}", name=d, error=e))
                for f in fs:
                    fp = os.path.join(root, f)
                    try:
                        fst = os.lstat(fp)
                        if not stat.S_ISLNK(fst.st_mode):
                            os.chmod(fp, self._mode_for(fst, False, inside=True))
                    except OSError as e:
                        errors.append(tr("{name} : {error}", name=f, error=e))
            for path, mode, name in reversed(folders):
                chmod(path, mode, name)
        # groupe
        if self.group_cb.isEnabled() and self.group_cb.currentText() != self.MIXED_GROUP:
            try:
                gid = grp.getgrnam(self.group_cb.currentText()).gr_gid
                for p, st, _ in self.perm_targets:
                    if gid != st.st_gid:
                        os.chown(p, -1, gid, follow_symlinks=False)
            except (KeyError, OSError) as e:
                errors.append(tr("Groupe : {error}", error=e))
        # renommage
        if self.single and self.name_edit.isEnabled():
            new_name = self.name_edit.text().strip()
            if new_name and new_name != os.path.basename(self.path):
                if "/" in new_name:
                    errors.append(tr("Le nom ne peut pas contenir « / »."))
                else:
                    target = os.path.join(os.path.dirname(self.path), new_name)
                    if name_taken(self.path, target):
                        errors.append(tr("« {name} » existe déjà.", name=new_name))
                    else:
                        try:
                            rename_path(self.path, target)
                            v = self.win.view()
                            from PySide6.QtCore import QTimer
                            QTimer.singleShot(300, lambda: v.select_names([new_name]))
                        except OSError as e:
                            errors.append(tr("Renommage : {error}", error=e))
        if errors:
            QMessageBox.warning(self, APP_NAME, tr("Certaines modifications n'ont pas pu être appliquées :") + "\n\n"
                                + "\n".join(errors[:15]))
        self.accept()
