"""Archive compression and extraction ("Compresser" / "Extraire" context menu entries).

zip and tar.* are handled in Python; 7z, rar, iso… go through 7z, bsdtar, unrar or unar when installed.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import zipfile

from PySide6.QtCore import QObject, Signal

from .core import unique_dest, clean_env
from .i18n import tr

TAR_MODES = {"tar.gz": "w:gz", "tar.xz": "w:xz", "tar.bz2": "w:bz2", "tar": "w"}
COMPOUND = (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tar.lz", ".tar.lzma", ".tar.z")
ARCHIVE_EXTS = {"zip", "tar", "gz", "tgz", "xz", "txz", "bz2", "tbz", "tbz2", "zst", "7z", "rar", "cab", "lz",
                "lzma", "iso", "cpio", "jar", "apk", "deb", "rpm", "z", "lz4", "arj", "lha", "lzh", "xpi", "cbz",
                "cbr", "epub"}
# extensions affichées dans le menu « Extraire » (les paquets/livres restent ouvrables par leur application)
EXTRACT_MENU_EXTS = ARCHIVE_EXTS - {"deb", "rpm", "apk", "epub", "xpi", "jar", "cbz", "cbr"}



# tarfile's "data" filter (Python 3.12, and 3.8–3.11 security releases) refuses members that
# would escape the target folder, links pointing outside it, devices, and strips set-id bits.
# The same checks are done here when it is missing, so Python 3.9+ stays enough.
_HAS_DATA_FILTER = hasattr(tarfile, "data_filter")


def _safe_member(m, out: str):
    """The member to extract (set-id bits dropped). Raises tarfile.TarError, as the data filter
    does, for absolute or escaping paths, links leading outside out, devices and FIFOs."""
    import copy
    base = os.path.realpath(out)

    def inside(p: str) -> bool:
        p = os.path.realpath(p)
        return p == base or p.startswith(base + os.sep)
    name = m.name
    if os.path.isabs(name) or not inside(os.path.join(base, name)):
        raise tarfile.TarError(tr("« {name} » serait extrait hors du dossier de destination", name=name))
    if m.ischr() or m.isblk() or m.isfifo():
        raise tarfile.TarError(tr("« {name} » est un fichier spécial (périphérique ou tube)", name=name))
    if m.issym():
        target = os.path.join(base, os.path.dirname(name), m.linkname)
        if os.path.isabs(m.linkname) or not inside(target):
            raise tarfile.TarError(tr("le lien « {name} » pointe hors du dossier de destination", name=name))
    if m.islnk() and (os.path.isabs(m.linkname) or not inside(os.path.join(base, m.linkname))):
        raise tarfile.TarError(tr("le lien « {name} » pointe hors du dossier de destination", name=name))
    m = copy.copy(m)
    # like the data filter: no set-id / sticky bits, no group or other write, owner can read/write
    m.mode = (m.mode & 0o755) | (0o700 if m.isdir() else 0o600)
    return m


def _which(*names) -> str | None:
    """Return the path of the first of names found as an executable, or None."""
    for n in names:
        p = shutil.which(n) or next((os.path.join(d, n) for d in ("/usr/bin", "/usr/local/bin", "/bin")
                                     if os.access(os.path.join(d, n), os.X_OK)), None)
        if p:
            return p
    return None


def seven_zip() -> str | None:
    """Return the path of the 7-Zip executable, if installed."""
    return _which("7z", "7zz", "7za")


def compress_formats() -> list[tuple[str, str]]:
    """(key, label) of the offered formats."""
    fmts = [("zip", tr("Archive ZIP (.zip)")), ("tar.gz", tr("Archive TAR/GZip (.tar.gz)")),
            ("tar.xz", tr("Archive TAR/XZ (.tar.xz)"))]
    if seven_zip():
        fmts.append(("7z", tr("Archive 7-Zip (.7z)")))
    return fmts


def is_archive(path: str) -> bool:
    """Return True if path is a file with an extractable archive extension."""
    name = os.path.basename(path).lower()
    if os.path.isdir(path):
        return False
    return name.endswith(COMPOUND) or name.rsplit(".", 1)[-1] in EXTRACT_MENU_EXTS


def archive_stem(path: str) -> str:
    """Return the archive name without its (possibly compound) extension."""
    name = os.path.basename(path)
    low = name.lower()
    for suf in COMPOUND:
        if low.endswith(suf):
            return name[: -len(suf)] or name
    return name.rsplit(".", 1)[0] if "." in name[1:] else name + tr("-extrait")


def default_archive_name(paths: list[str]) -> str:
    """Suggest an archive name (without extension) for the given paths."""
    if len(paths) == 1:
        base = os.path.basename(os.path.normpath(paths[0]))
        return base.rsplit(".", 1)[0] if os.path.isfile(paths[0]) and "." in base[1:] else base
    parent = os.path.basename(os.path.dirname(os.path.normpath(paths[0])))
    return parent or "Archive"


class Cancelled(Exception):
    """Raised when the user cancels a compression or extraction."""
    pass


def _root(paths) -> str:
    """The folder names in the archive are relative to: the common parent of the selection
    (search results may come from several folders, and two "README.md" must not collide)."""
    return os.path.commonpath([os.path.dirname(os.path.normpath(p)) for p in paths])


def _raise(err):
    raise err


def _walk(paths):
    """(absolute path, name in archive) for each file/folder, relative to the common parent.
    An unreadable folder stops the compression: an archive silently missing it could be
    trusted, and the originals deleted."""
    root = _root(paths)
    for p in paths:
        p = os.path.normpath(p)
        yield p, os.path.relpath(p, root)
        if os.path.isdir(p) and not os.path.islink(p):
            for d, dirs, files in os.walk(p, onerror=_raise):
                dirs.sort()
                for n in sorted(dirs) + sorted(files):
                    full = os.path.join(d, n)
                    yield full, os.path.relpath(full, root)


def compress(paths: list[str], dest: str, fmt: str, progress=None, cancelled=lambda: False):
    """Compress paths into dest using fmt (zip, tar.*, 7z); delete dest on failure; return dest."""
    entries = list(_walk(paths))
    total = sum(os.path.getsize(f) for f, _ in entries if os.path.isfile(f) and not os.path.islink(f)) or 1
    done = 0

    def tick(name, n=0):
        nonlocal done
        done += n
        if progress:
            progress(min(done, total), total, name)
        if cancelled():
            raise Cancelled()
    try:
        if fmt == "zip":
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=6,
                                 strict_timestamps=False) as zf:   # files dated before 1980 too
                for full, arc in entries:
                    tick(arc)
                    # zip names are UTF-8: a name in another encoding is kept readable
                    arc = os.fsencode(arc).decode("utf-8", "backslashreplace")
                    if os.path.islink(full):
                        info = zipfile.ZipInfo(arc)
                        info.create_system = 3
                        info.external_attr = (stat.S_IFLNK | 0o777) << 16
                        zf.writestr(info, os.readlink(full))
                    elif os.path.isdir(full):
                        zf.write(full, arc + "/")
                    elif not stat.S_ISREG(os.stat(full).st_mode):
                        continue   # a pipe or device: zip cannot hold it (reading a pipe hangs)
                    else:
                        zf.write(full, arc)
                        tick(arc, os.path.getsize(full))
        elif fmt in TAR_MODES:
            with tarfile.open(dest, TAR_MODES[fmt]) as tf:
                for full, arc in entries:
                    tick(arc)
                    tf.add(full, arc, recursive=False)
                    if os.path.isfile(full) and not os.path.islink(full):
                        tick(arc, os.path.getsize(full))
        elif fmt == "7z":
            exe = seven_zip()
            if not exe:
                raise OSError(tr("7-Zip n'est pas installé (paquet 7zip ou p7zip)"))
            root = _root(paths)
            names = [os.path.relpath(os.path.normpath(p), root) for p in paths]
            # -spd: names are names, not wildcards ("a*"); -snl: links stored as links, like zip/tar
            _run_tool([exe, "a", "-t7z", "-y", "-bsp1", "-spd", "-snl", dest, "--", *names],
                      root, progress, cancelled, total)
        else:
            raise ValueError(tr("format inconnu : {fmt}", fmt=fmt))
    except BaseException:
        try:
            os.remove(dest)
        except OSError:
            pass
        raise
    if progress:
        progress(total, total, "")
    return dest


def _run_tool(cmd, cwd, progress, cancelled, total=100):
    """Run an external archive tool, parsing "NN%" progress from its stdout; raise on failure or cancellation."""
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env(),
                            stdin=subprocess.DEVNULL)
    import re
    import threading
    err = []
    threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True).start()
    buf = b""
    while True:
        chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
        if not chunk:
            break
        buf = (buf + chunk)[-400:]
        m = re.findall(rb"(\d{1,3})%", buf)
        if m and progress:
            progress(int(m[-1]) * total // 100, total, os.path.basename(cmd[-1]))
        if cancelled():
            proc.kill()
            proc.wait()
            raise Cancelled()
    rc = proc.wait()
    if rc != 0:
        msg = (err[0] if err else b"").decode(errors="replace").strip().splitlines()
        raise OSError(msg[-1] if msg else tr("{tool} a échoué (code {rc})", tool=os.path.basename(cmd[0]), rc=rc))


def _safe(dest_root: str, name: str) -> str:
    """Return the real target path of name inside dest_root; refuse path traversal."""
    target = os.path.realpath(os.path.join(dest_root, name))
    if not (target + os.sep).startswith(os.path.realpath(dest_root) + os.sep) and target != os.path.realpath(dest_root):
        raise OSError(tr("chemin refusé dans l'archive : {name}", name=name))
    return target


def _extract_raw(archive: str, out: str, progress, cancelled):
    """Extract the raw contents of the archive into the (existing) out folder."""
    low = archive.lower()
    if zipfile.is_zipfile(archive) and not low.endswith((".7z", ".rar")):
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            total = sum(i.file_size for i in infos) or 1
            done = 0
            for info in infos:
                if cancelled():
                    raise Cancelled()
                if progress:
                    progress(done, total, info.filename)
                target = _safe(out, info.filename)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    link = zf.read(info).decode()
                    if os.path.isabs(link) or ".." in link.split("/"):
                        continue
                    os.symlink(link, target)
                    continue
                zf.extract(info, out)
                if mode and not info.is_dir():
                    # rights only: no setuid, setgid or sticky bit from an archive
                    os.chmod(target, (stat.S_IMODE(mode) & 0o777) | stat.S_IRUSR)
                done += info.file_size
        return
    try:
        is_tar = tarfile.is_tarfile(archive)
    except OSError:
        is_tar = False
    if is_tar:
        with tarfile.open(archive) as tf:
            members = tf.getmembers()
            total = sum(m.size for m in members) or 1
            done = 0
            for m in members:
                if cancelled():
                    raise Cancelled()
                if progress:
                    progress(done, total, m.name)
                if _HAS_DATA_FILTER:
                    tf.extract(m, out, filter="data")
                else:
                    tf.extract(_safe_member(m, out), out)
                done += m.size
        return
    # autres formats : outil externe
    exe = seven_zip()
    if exe:
        _run_tool([exe, "x", "-y", "-bsp1", f"-o{out}", "--", archive], out, progress, cancelled)
        return
    bsdtar = _which("bsdtar")
    if bsdtar:
        _run_tool([bsdtar, "-xf", archive, "-C", out], out, None, cancelled)
        return
    if low.endswith(".rar") and _which("unrar"):
        _run_tool([_which("unrar"), "x", "-o+", "-y", archive, out + os.sep], out, progress, cancelled)
        return
    if _which("unar"):
        _run_tool([_which("unar"), "-f", "-o", out, archive], out, None, cancelled)
        return
    raise OSError(tr("aucun outil pour ce format : installez 7zip (ou p7zip), libarchive (bsdtar) ou unrar"))


def extract(archive: str, dest_dir: str, subfolder: str = "auto", progress=None, cancelled=lambda: False) -> str:
    """Extract archive into dest_dir.
    subfolder="auto": a single top-level item is placed as is, otherwise a folder named after the archive;
    "always": always into a folder named after the archive. Return the created path."""
    os.makedirs(dest_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".kestrel-extraction-", dir=dest_dir)
    try:
        _extract_raw(archive, tmp, progress, cancelled)
        top = os.listdir(tmp)
        if subfolder == "auto" and len(top) == 1:
            src = os.path.join(tmp, top[0])
            dst = unique_dest(dest_dir, top[0])
            shutil.move(src, dst)
        else:
            dst = unique_dest(dest_dir, archive_stem(archive))
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(tmp, 0o777 & ~umask)   # mkdtemp made it private (0700)
            os.rename(tmp, dst)
            tmp = None
        return dst
    finally:
        if tmp and os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)


class ArchiveWorker(QObject):
    """Run a compression or extractions in a thread (same interface as FileOpWorker)."""
    progress = Signal(int, int, str)
    done = Signal(list)

    def __init__(self, kind: str, **kw):
        super().__init__()
        self.kind, self.kw = kind, kw
        self.cancelled = False
        self.results: list[str] = []

    def _prog(self, i, n, name):
        """Emit progress scaled to 0…1000."""
        # QProgressDialog travaille en entiers : ramener à 0…1000
        self.progress.emit(int(i * 1000 / max(1, n)), 1000, name)

    def run(self):
        """Perform the job, then emit done with the error list."""
        errors = []
        stop = lambda: self.cancelled  # noqa: E731
        try:
            if self.kind == "compress":
                self.results.append(compress(self.kw["paths"], self.kw["dest"], self.kw["fmt"], self._prog, stop))
            else:
                for arc in self.kw["archives"]:
                    try:
                        self.results.append(extract(arc, self.kw["dest_dir"], self.kw.get("subfolder", "auto"),
                                                    self._prog, stop))
                    except Cancelled:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        errors.append(tr("{name} : {error}", name=os.path.basename(arc), error=exc))
        except Cancelled:
            errors.append(tr("Opération annulée"))
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
        self.progress.emit(1000, 1000, "")
        self.done.emit(errors)
