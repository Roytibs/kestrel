"""Kestrel — the trash, as the freedesktop.org Trash specification lays it out.

Each trash is a folder with ``files/`` (the trashed items) and ``info/`` (one
``<name>.trashinfo`` per item: its original path and deletion date). The user's own trash is
``~/.local/share/Trash``; an item trashed on another drive goes to that drive's top folder,
``<top>/.Trash-<uid>`` (or ``<top>/.Trash/<uid>``), and its recorded path is relative to the
top folder. Kestrel shows all of them in one view (the home trash's ``files/`` folder, with the
other drives' items merged in by the folder model), restores items where they came from and
empties them all."""
from __future__ import annotations

import os
import shutil
from datetime import datetime
from urllib.parse import quote, unquote

from .core import HOME, unique_dest

_PSEUDO_FS = {"proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2", "securityfs", "pstore",
              "bpf", "debugfs", "tracefs", "configfs", "fusectl", "mqueue", "hugetlbfs", "autofs",
              "binfmt_misc", "efivarfs", "ramfs", "rpc_pipefs", "nsfs", "overlay", "squashfs",
              "fuse.portal", "fuse.gvfsd-fuse", "fuse.appimage", "selinuxfs"}


def home_trash() -> str:
    """The user's own trash folder (``~/.local/share/Trash``)."""
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
    return os.path.join(data, "Trash")


def home_files() -> str:
    """The folder Kestrel opens as "Trash": the home trash's files/ (created if missing)."""
    path = os.path.join(home_trash(), "files")
    try:
        os.makedirs(path, exist_ok=True)
        os.makedirs(os.path.join(home_trash(), "info"), exist_ok=True)
    except OSError:
        pass
    return path


def is_trash_view(path: str) -> bool:
    """True for the folder shown as the trash (the home trash's files/)."""
    return bool(path) and os.path.normpath(path) == os.path.normpath(os.path.join(home_trash(), "files"))


def _mount_points() -> list[str]:
    """The mounted file systems that can hold a trash (pseudo file systems left out)."""
    out = []
    try:
        lines = open("/proc/self/mounts", encoding="utf-8", errors="surrogateescape").read().splitlines()
    except OSError:
        return out
    for ln in lines:
        parts = ln.split()
        if len(parts) < 3 or parts[2] in _PSEUDO_FS:
            continue
        mp = parts[1].replace("\\040", " ").replace("\\011", "\t").replace("\\134", "\\")
        if mp.startswith(("/proc", "/sys", "/dev", "/run/user/", "/snap/")) or "/.mount_" in mp:
            continue
        out.append(mp)
    return out


def other_trashes() -> list[tuple[str, str]]:
    """(trash folder, top folder) of the other drives' trashes that exist."""
    uid = str(os.getuid())
    out, seen = [], {os.path.realpath(home_trash())}
    for top in _mount_points():
        for t in (os.path.join(top, ".Trash-" + uid), os.path.join(top, ".Trash", uid)):
            real = os.path.realpath(t)
            if real in seen or not os.path.isdir(os.path.join(t, "files")):
                continue
            seen.add(real)
            out.append((t, top))
    return out


def all_trashes() -> list[tuple[str, str | None]]:
    """(trash folder, top folder or None for the home trash) of every trash."""
    return [(home_trash(), None)] + other_trashes()


def extra_folders(root: str) -> list[str]:
    """For the folder model: the other drives' files/ folders merged into the trash view."""
    return [os.path.join(t, "files") for t, _top in other_trashes()] if is_trash_view(root) else []


def _trash_of(path: str) -> tuple[str, str | None] | None:
    """(trash folder, top folder) of an item directly inside a trash's files/, else None."""
    files = os.path.dirname(os.path.abspath(path).rstrip("/"))
    if os.path.basename(files) != "files":
        return None
    trash = os.path.dirname(files)
    if os.path.normpath(trash) == os.path.normpath(home_trash()):
        return trash, None
    name = os.path.basename(trash)
    if name.startswith(".Trash-"):
        return trash, os.path.dirname(trash)
    if os.path.basename(os.path.dirname(trash)) == ".Trash":   # <top>/.Trash/<uid>
        return trash, os.path.dirname(os.path.dirname(trash))
    return None


def info_file(path: str) -> str:
    """The .trashinfo file of a trashed item ("" if it is not one)."""
    t = _trash_of(path)
    if t is None:
        return ""
    return os.path.join(t[0], "info", os.path.basename(path.rstrip("/")) + ".trashinfo")


_info_cache: dict[str, tuple[float, tuple[str, str]]] = {}


def read_info(path: str) -> tuple[str, str]:
    """(original path, deletion date as written, ISO 8601) of a trashed item; ("", "") if
    unknown. Cached by the info file's time."""
    info = info_file(path)
    if not info:
        return "", ""
    try:
        mtime = os.stat(info).st_mtime
    except OSError:
        return "", ""
    hit = _info_cache.get(info)
    if hit is not None and hit[0] == mtime:
        return hit[1]
    orig = date = ""
    try:
        with open(info, encoding="utf-8", errors="surrogateescape") as f:
            for ln in f:
                key, _, value = ln.strip().partition("=")
                if key == "Path" and not orig:
                    orig = unquote(value, errors="surrogateescape")
                elif key == "DeletionDate" and not date:
                    date = value
    except OSError:
        return "", ""
    if orig and not orig.startswith("/"):
        top = _trash_of(path)[1]
        orig = os.path.join(top or "/", orig)
    if len(_info_cache) > 5000:
        _info_cache.clear()
    _info_cache[info] = (mtime, (orig, date))
    return orig, date


def original_path(path: str) -> str:
    return read_info(path)[0]


def display_name(path: str) -> str:
    """The name to show for a trashed item: its original name (two items trashed with the same
    name are stored as "a" and "a.2"), else its name in the trash."""
    orig = original_path(path)
    return os.path.basename(orig) if orig else os.path.basename(path.rstrip("/"))


def deletion_time(path: str) -> datetime | None:
    date = read_info(path)[1]
    try:
        return datetime.fromisoformat(date) if date else None
    except ValueError:
        return None


def items() -> list[str]:
    """Every trashed item, in every trash."""
    out = []
    for trash, _top in all_trashes():
        try:
            with os.scandir(os.path.join(trash, "files")) as it:
                out += [de.path for de in it]
        except OSError:
            pass
    return out


def is_empty() -> bool:
    for trash, _top in all_trashes():
        try:
            with os.scandir(os.path.join(trash, "files")) as it:
                if next(it, None) is not None:
                    return False
        except OSError:
            pass
    return True


def restore(paths: list[str]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Put trashed items back where they came from. Returns (restored [(trashed path, new
    path)], failed [(trashed path, reason)]). A name already taken there gets another one
    ("a (2).txt"); a missing original folder is recreated."""
    done, failed = [], []
    for p in paths:
        orig = original_path(p)
        if not orig:
            failed.append((p, "no-info"))
            continue
        dest = orig if not os.path.lexists(orig) else unique_dest(os.path.dirname(orig), os.path.basename(orig))
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            try:
                os.rename(p, dest)
            except OSError as e:
                if e.errno != 18:   # EXDEV: another drive, copied then removed below
                    raise
                shutil.move(p, dest)
        except OSError as e:
            failed.append((p, e.strerror or str(e)))
            continue
        try:
            os.remove(info_file(p))
        except OSError:
            pass
        done.append((p, dest))
    return done, failed


def clean_orphans():
    """After emptying: drop the info files left without their item, and the cached folder
    sizes (directorysizes), in every trash."""
    for trash, _top in all_trashes():
        info_dir, files_dir = os.path.join(trash, "info"), os.path.join(trash, "files")
        try:
            with os.scandir(info_dir) as it:
                for de in it:
                    if de.name.endswith(".trashinfo") and not os.path.lexists(
                            os.path.join(files_dir, de.name[:-len(".trashinfo")])):
                        try:
                            os.remove(de.path)
                        except OSError:
                            pass
        except OSError:
            pass
        sizes = os.path.join(trash, "directorysizes")
        if os.path.exists(sizes) and is_empty():
            try:
                os.remove(sizes)
            except OSError:
                pass


def encode_path(path: str) -> str:
    """A path as a .trashinfo writes it (for the tests)."""
    return quote(path, safe="/", errors="surrogateescape")
