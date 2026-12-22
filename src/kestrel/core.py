"""Kestrel — UI-independent logic: utilities, index, file operations, installation."""
from __future__ import annotations

import datetime as _dt
import errno
import functools
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import unicodedata

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from . import i18n
from .i18n import tr, tr_n

APP_NAME = "Kestrel"
APP_VERSION = "1.5.32"
HOME = os.path.expanduser("~")

# --------------------------------------------------------------------------
# Utilitaires
# --------------------------------------------------------------------------
def appimage_gone() -> bool:
    """True when this Kestrel runs from an AppImage that has been deleted since (uninstalled
    by another tool, or replaced by a newer file): a running process can go on, but must not
    keep serving the desktop in the name of a Kestrel that is no longer there."""
    appimage = os.environ.get("APPIMAGE")
    return bool(appimage) and not os.path.exists(appimage)


def clean_env() -> dict:
    """Return an environment for launching an external application, without AppImage-specific variables."""
    env = dict(os.environ)
    for k in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH",
              "QML2_IMPORT_PATH", "LD_PRELOAD",
              # a window activation token is for one window only (the one that received it)
              "XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID"):
        env.pop(k, None)
    if "APPDIR" in os.environ and "LD_LIBRARY_PATH" in env:
        env.pop("LD_LIBRARY_PATH", None)
    return env


_SIZE_UNITS = (tr("o"), tr("Ko"), tr("Mo"), tr("Go"), tr("To"))


def human_size(n: int) -> str:
    """Format a byte count as a human-readable size with French units (o, Ko, Mo…)."""
    last = len(_SIZE_UNITS) - 1
    for i, unit in enumerate(_SIZE_UNITS):
        if n < 1024 or i == last:
            if i == 0:
                return f"{n:.0f} {unit}"
            v = f"{n:.1f}"
            return f"{v.replace('.', ',') if i18n.LANG == 'fr' else v} {unit}"
        n /= 1024
    return str(n)


def pretty_path(p: str) -> str:
    """Return path with the home directory abbreviated to ``~``."""
    return "~" + p[len(HOME):] if p == HOME or p.startswith(HOME + os.sep) else p


_COMPOUND_EXTS = (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tar.lz", ".tar.lzma", ".tar.z")


def split_ext(name: str) -> tuple[str, str]:
    """(stem, extension) of a file name, "x.tar.gz" giving ("x", ".tar.gz"); a dot file
    such as ".bashrc" has no extension."""
    low = name.lower()
    for ext in _COMPOUND_EXTS:
        if low.endswith(ext) and len(name) > len(ext):
            return name[:-len(ext)], name[-len(ext):]
    stem, ext = os.path.splitext(name)
    return (name, "") if name.startswith(".") and stem == name else (stem, ext)


def unique_dest(dst_dir: str, name: str) -> str:
    """Return a free path in dst_dir ("name (2).ext", "archive (2).tar.gz"…)."""
    target = os.path.join(dst_dir, name)
    if not os.path.lexists(target):
        return target
    stem, ext = split_ext(name)
    i = 2
    while True:
        target = os.path.join(dst_dir, f"{stem} ({i}){ext}")
        if not os.path.lexists(target):
            return target
        i += 1


_NUM = re.compile(r"(\d+)")


def readable_folder(path: str) -> str:
    """path if it is a folder Kestrel can list, else its nearest such parent (else HOME)."""
    p = os.path.abspath(os.path.expanduser(path or HOME))
    while True:
        if os.path.isdir(p) and os.access(p, os.R_OK | os.X_OK):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return HOME
        p = parent


def name_taken(src: str, dst: str) -> bool:
    """True if renaming src to dst would meet another file. On a disk that ignores case
    (FAT, exFAT, NTFS on a USB stick), "Photo.JPG" → "photo.jpg" finds src itself under the new
    name: that is the same file, not a conflict."""
    if not os.path.lexists(dst):
        return False
    if os.path.basename(dst).casefold() != os.path.basename(src).casefold() or dst == src:
        return True
    try:
        return not os.path.samefile(src, dst)
    except OSError:
        return True


def trash_info(path: str) -> str:
    """The .trashinfo file of an item directly inside a trash's files/ folder, else ""."""
    d, name = os.path.split(os.path.normpath(path))
    if os.path.basename(d) != "files":
        return ""
    info = os.path.join(os.path.dirname(d), "info", name + ".trashinfo")
    return info if os.path.isfile(info) else ""


def rename_path(src: str, dst: str):
    """os.rename, and a case-only change also on disks that ignore case: there renaming
    "Photo.JPG" to "photo.jpg" directly does nothing (exFAT), so it goes through a temporary name."""
    if src != dst and os.path.basename(src).casefold() == os.path.basename(dst).casefold() \
            and os.path.lexists(dst) and os.path.samefile(src, dst):
        tmp = os.path.join(os.path.dirname(src), f".kestrel-case-{os.getpid()}")
        os.rename(src, tmp)
        try:
            os.rename(tmp, dst)
        except OSError:
            os.rename(tmp, src)
            raise
        return
    os.rename(src, dst)


def into_itself(src: str, dst_dir: str) -> bool:
    """True if dst_dir is the folder src or lies inside it, symlinks resolved (a link to the
    folder, or into it, is the folder itself)."""
    if not os.path.isdir(src) or os.path.islink(src):
        return False
    s = os.path.realpath(src)
    d = os.path.realpath(dst_dir)
    return d == s or d.startswith(s.rstrip(os.sep) + os.sep)


def _sort_text(t: str) -> str:
    """Text part of a sort key: case and accents ignored ("École" with "ecole", before "f"),
    the exact text breaking ties so that the order stays stable."""
    if t.isascii():   # most names: nothing to strip (and the folder listing stays fast)
        return t.casefold()
    base = "".join(c for c in unicodedata.normalize("NFKD", t.casefold()) if not unicodedata.combining(c))
    base = base.replace("œ", "oe").replace("æ", "ae").replace("ø", "o")   # letters NFKD keeps whole
    return base + "\0" + t.casefold()


@functools.lru_cache(maxsize=200_000)
def natural_key(name: str):
    """Natural sort key: "photo2" before "photo10", case-insensitive."""
    return tuple((0, int(t), t) if t.isdecimal() else (1, 0, _sort_text(t))
                 for t in _NUM.split(name) if t)


def fuzzy_score(query: str, text: str) -> int:
    """Approximate (subsequence) match score. -1 = no match."""
    if not query:
        return 0
    t = text.lower()
    q = query.lower()
    pos = t.find(q)
    if pos >= 0:
        return 1000 - pos * 2 - len(t) + (300 if pos == 0 else 0)
    score, ti, prev = 0, 0, -2
    for ch in q:
        ti = t.find(ch, ti)
        if ti < 0:
            return -1
        score += 10 if ti == prev + 1 else 1
        if ti == 0 or t[ti - 1] in " _-./":
            score += 8
        prev = ti
        ti += 1
    return score - len(t) // 4


def fuzzy_positions(query: str, text: str) -> list[int]:
    """Indexes of the characters of text that fuzzy_score matches with query (to highlight
    them): the substring if query appears as one, else the greedy subsequence. [] if no match."""
    if not query:
        return []
    t, q = text.lower(), query.lower()
    pos = t.find(q)
    if pos >= 0:
        return list(range(pos, pos + len(q)))
    out, ti = [], 0
    for ch in q:
        ti = t.find(ch, ti)
        if ti < 0:
            return []
        out.append(ti)
        ti += 1
    return out


def open_terminal(path: str) -> bool:
    """Open the first available terminal emulator in path; return True on success."""
    candidates = [
        ["x-terminal-emulator"], ["gnome-terminal", "--working-directory=" + path],
        ["konsole", "--workdir", path], ["xfce4-terminal", "--working-directory=" + path],
        ["kgx", "--working-directory=" + path], ["tilix", "-w", path],
        ["alacritty", "--working-directory", path], ["kitty", "-d", path],
        ["wezterm", "start", "--cwd", path], ["foot", "-D", path], ["xterm"],
    ]
    for cmd in candidates:
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(cmd, cwd=path, start_new_session=True)
                return True
            except OSError:
                continue
    return False


# --------------------------------------------------------------------------
# Index pour « Aller à »
# --------------------------------------------------------------------------
from .indexer import skip_dir   # one exclusion rule for the indexer process and the thread fallback


# --------------------------------------------------------------------------
# Search in file contents
# --------------------------------------------------------------------------
CONTENT_MAX_FILES = 2000        # files listed at most
CONTENT_MAX_PER_FILE = 500     # matching lines kept per file
CONTENT_MAX_LINES = 20000      # matching lines kept in all
CONTENT_MAX_SIZE = 20 << 20     # bigger files are not read
CONTENT_SNIPPET = 160           # characters of the matching line shown


def _snippet(line: str, query: str) -> str:
    """The matching line, trimmed around the first match of query."""
    line = line.strip().replace("\t", " ")
    if len(line) <= CONTENT_SNIPPET:
        return line
    at = line.lower().find(query.lower())
    start = max(0, at - CONTENT_SNIPPET // 3)
    cut = line[start:start + CONTENT_SNIPPET]
    return ("…" if start else "") + cut + ("…" if start + CONTENT_SNIPPET < len(line) else "")


def content_search(token, root: str, query: str, show_hidden: bool, stale, emit):
    """Find the text files under root containing query (case-insensitive unless query has a
    capital letter, like ripgrep's smart case), in a thread. Calls emit(token, batch, done,
    files) with batch rows (path, False, size, mtime, hits), hits being every matching
    (line number, snippet) of the file (at most CONTENT_MAX_PER_FILE); stops when stale()
    turns true. Uses ripgrep when installed, otherwise reads the files itself (binary files,
    the folders skipped by the index and files over 20 MB are left out)."""
    batch, files, lines, last = [], 0, 0, time.monotonic()

    def add(path, hits):
        nonlocal batch, files, lines, last
        try:
            st = os.stat(path)
            size, mtime = st.st_size, st.st_mtime
        except OSError:
            size, mtime = 0, 0
        batch.append((path, False, size, mtime, hits))
        files += 1
        lines += len(hits)
        now = time.monotonic()
        if now - last > 0.25:
            emit(token, batch, False, files)
            batch, last = [], now

    def full() -> bool:
        return files >= CONTENT_MAX_FILES or lines >= CONTENT_MAX_LINES

    rg = shutil.which("rg")
    if rg:
        cmd = [rg, "--fixed-strings", "--smart-case", "--max-count", str(CONTENT_MAX_PER_FILE),
               "--line-number", "--null", "--no-heading", "--color", "never", "--no-messages",
               "--no-ignore", "--max-filesize", str(CONTENT_MAX_SIZE)]   # long lines: _snippet trims them
        if show_hidden:
            cmd.append("--hidden")
        cmd += ["--glob", "!{.git,node_modules,__pycache__,.cache,.Trash-*}", "--", query, root]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            proc = None
        if proc is not None:
            cur, hits = None, []

            def watch():
                # a search made outdated by typing stops now, not at rg's next output line
                # (a tree with no match gives none: each query left a full scan running)
                while proc.poll() is None:
                    if stale():
                        proc.kill()
                        return
                    time.sleep(0.05)
            threading.Thread(target=watch, daemon=True).start()
            try:
                # ripgrep prints the lines of one file together (it buffers each file's output)
                for raw in proc.stdout:
                    if stale():
                        break
                    path, sep, rest = raw.partition(b"\0")
                    if not sep:   # a notice of rg ("WARNING: stopped searching binary file…")
                        continue
                    num, _, text = rest.partition(b":")
                    if not num.isdigit():
                        continue
                    if path != cur:
                        if cur is not None:
                            add(os.fsdecode(cur), hits)
                            if full():
                                cur = None
                                break
                        cur, hits = path, []
                    hits.append((int(num or 0), _snippet(text.decode("utf-8", "replace"), query)))
                if cur is not None and not stale():
                    add(os.fsdecode(cur), hits)
            finally:
                proc.kill()
                proc.wait()
            emit(token, batch, True, files)
            return

    smart = query != query.lower()
    needle = query if smart else query.lower()
    for d, dirs, names in os.walk(root):
        if stale():
            return
        dirs[:] = [x for x in dirs if not skip_dir(os.path.join(d, x), x)
                   and (show_hidden or not x.startswith("."))]
        for name in names:
            if not show_hidden and name.startswith("."):
                continue
            p = os.path.join(d, name)
            try:
                if not stat.S_ISREG(os.stat(p).st_mode) or os.path.getsize(p) > CONTENT_MAX_SIZE:
                    continue
                with open(p, "rb") as fh:
                    if b"\0" in fh.read(8192):
                        continue
                    fh.seek(0)
                    hits = []
                    for n, raw in enumerate(fh, 1):
                        line = raw.decode("utf-8", "replace")
                        if needle in (line if smart else line.lower()):
                            hits.append((n, _snippet(line, query)))
                            if len(hits) >= CONTENT_MAX_PER_FILE:
                                break
                if hits:
                    add(p, hits)
            except OSError:
                continue
            if full() or stale():
                break
        if full():
            break
    emit(token, batch, True, files)



def python_interpreter() -> str:
    """The Python binary running Kestrel, to start a stdlib-only script (the indexer).
    sys.executable will not do: in the AppImage it can name the AppImage itself, which starts
    Kestrel again instead of the script (each indexer then started another Kestrel)."""
    try:
        exe = os.path.realpath("/proc/self/exe")
    except OSError:
        exe = ""
    if exe and os.path.basename(exe).startswith("python") and os.access(exe, os.X_OK):
        return exe
    return sys.executable

class FileIndex(QObject):
    """In-memory index of every path under the given roots, used by "Go to".

    Built by the external indexer.py process (thread fallback); emits progress and finished."""
    progress = Signal(int)
    finished = Signal(int)

    def __init__(self, roots: list[str], limit: int = 3_000_000):
        super().__init__()
        self.roots = roots
        self.limit = limit
        self.paths: list[str] = []
        self.lower: list[str] = []
        self.isdir: list[bool] = []
        self.ready = False
        self.running = False
        self._lock = threading.Lock()

    def start(self):
        """Index in a separate process (no contention with the UI);
        fall back to a thread if the process cannot be started."""
        if self.running:
            return
        self.running = True
        from PySide6.QtCore import QProcess
        cache = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), APP_NAME)
        os.makedirs(cache, exist_ok=True)
        self._out = os.path.join(cache, "index")
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "indexer.py")
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.SeparateChannels)
        self.proc.readyReadStandardError.connect(self._proc_progress)
        self.proc.finished.connect(self._proc_finished)
        self.proc.errorOccurred.connect(self._proc_error)
        self.proc.start(python_interpreter(), ["-I", script, self._out, str(self.limit)] + list(self.roots))

    def _proc_progress(self):
        """Forward the latest entry count reported on the indexer's stderr."""
        data = bytes(self.proc.readAllStandardError()).decode(errors="replace").split()
        nums = [int(x) for x in data if x.isdigit()]
        if nums:
            self.progress.emit(nums[-1])

    def _proc_error(self, err):
        """Fall back to in-process indexing if the indexer could not start."""
        from PySide6.QtCore import QProcess
        if err == QProcess.FailedToStart:
            threading.Thread(target=self._run, daemon=True).start()

    def _proc_finished(self, code, status):
        """Load the indexer output, or fall back to a thread if it failed."""
        if code != 0 or not os.path.exists(self._out + ".files"):
            threading.Thread(target=self._run, daemon=True).start()
            return
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        """Read the .dirs/.files lists written by the indexer into memory."""
        def read(path):
            try:
                with open(path, encoding="utf-8", errors="surrogateescape") as fh:
                    return fh.read()
            except OSError:
                return ""
        def lines(text):
            """Split text into lines and their lowercase copies, 1 MB at a time: one split or
            lower() of tens of MB holds the GIL for over 100 ms and froze the UI at startup."""
            out, low, pos, size = [], [], 0, len(text)
            while pos < size:
                end = text.find("\n", min(size, pos + (1 << 20)))
                end = size if end < 0 else end
                part = text[pos:end]
                out += part.split("\n")
                low += part.lower().split("\n")
                pos = end + 1
                time.sleep(0)   # let the UI thread run between slices
            return out, low
        dirs, ldirs = lines(read(self._out + ".dirs"))
        files, lfiles = lines(read(self._out + ".files"))
        lower = ldirs + lfiles
        paths = dirs + files
        isdir = [True] * len(dirs) + [False] * len(files)
        with self._lock:
            self.paths, self.lower, self.isdir = paths, lower, isdir
            self.ready = True
        self.running = False
        self.finished.emit(len(paths))

    def _run(self):
        """Walk the roots in a background thread (fallback when the subprocess fails)."""
        paths, lower, isdir = [], [], []
        stack = list(self.roots)
        seen = set()
        last = time.monotonic()
        n_dirs = 0
        while stack and len(paths) < self.limit:
            d = stack.pop()
            n_dirs += 1
            if n_dirs % 8 == 0:
                time.sleep(0.0005)   # cède le GIL : l'interface reste fluide pendant l'indexation
            try:
                real = os.path.realpath(d)
                if real in seen:
                    continue
                seen.add(real)
                with os.scandir(d) as it:
                    for e in it:
                        name = e.name
                        try:
                            is_dir = e.is_dir(follow_symlinks=False)
                        except OSError:
                            is_dir = False
                        p = e.path
                        paths.append(p)
                        lower.append(p.lower())
                        isdir.append(is_dir)
                        if is_dir and not skip_dir(p, name):
                            stack.append(p)
            except (PermissionError, FileNotFoundError, NotADirectoryError, OSError):
                continue
            now = time.monotonic()
            if now - last > 0.25:
                last = now
                self.progress.emit(len(paths))
        with self._lock:
            self.paths, self.lower, self.isdir = paths, lower, isdir
            self.ready = True
        self.running = False
        self.finished.emit(len(paths))

    def search(self, query: str, max_results: int = 200, stale=None):
        """Return up to max_results (path, is_dir) pairs matching every query token, best first.
        stale() is polled now and then: when it turns true (a newer query was typed) the search
        stops and returns []."""
        tokens = query.lower().split()
        if not tokens:
            return []
        with self._lock:
            paths, lower, isdir = self.paths, self.lower, self.isdir
        hits = []
        first = tokens[0]
        rest = tokens[1:]
        for i, lp in enumerate(lower):
            if stale is not None and not i & 0x7FFF and stale():
                return []
            if first in lp and all(t in lp for t in rest):
                hits.append(i)
                if len(hits) > 20000:
                    break
        scored = []
        for i in hits:
            lp = lower[i]
            base = lp.rsplit("/", 1)[-1]
            s = 0
            for t in tokens:
                bp = base.find(t)
                if bp >= 0:
                    s += 400 + (200 if bp == 0 else 0)
            if base == tokens[-1]:
                s += 500
            if isdir[i]:
                s += 120
            s -= lp.count("/") * 15 + len(lp) // 3
            scored.append((s, i))
        if not scored:
            return []
        # natural order only among the best scores (a natural key for each of 20,000 hits
        # took ~0.1 s): sort by score, keep the scores that make the cut, then order those
        scored.sort(key=lambda t: -t[0])
        cut = scored[min(max_results, len(scored)) - 1][0]
        best = [t for t in scored if t[0] >= cut]
        best.sort(key=lambda t: (-t[0], natural_key(lower[t[1]])))
        return [(paths[i], isdir[i]) for _, i in best[:max_results]]


# --------------------------------------------------------------------------
# Opérations sur fichiers en arrière-plan
# --------------------------------------------------------------------------
class OpCancelled(Exception):
    """Raised inside a copy when the user cancels it."""


class FileOpWorker(QObject):
    """Copy, move, trash or delete a list of paths; meant to run in a worker thread.

    op is "copy" or "move" (into dst_dir), "trash" or "delete". Progress is reported in
    thousandths: by bytes for copies and moves (a cancel stops in the middle of a large
    file and removes the partial copy), by item for trash and delete. ``failed`` lists the
    paths that could not be trashed, for the caller to offer permanent deletion."""
    progress = Signal(int, int, str)
    # (bytes done, bytes total, files done, files total, current name), at most ~10 times a
    # second, for the transfer window (speed, time left, file count)
    stats = Signal(object)
    done = Signal(list)
    STEPS = 1000
    CHUNK = 4 << 20

    def __init__(self, op: str, sources: list[str], dst_dir: str = ""):
        super().__init__()
        self.op, self.sources, self.dst_dir = op, sources, dst_dir
        self.cancelled = False
        self.paused = False   # set from the UI: the copy waits between chunks
        self._files_total = 0
        self._files_done = 0
        self._stats_at = 0.0
        self.failed: list[str] = []
        self.trashed = 0
        self._total = 0
        self._done_bytes = 0
        self._last = -1
        self._name = ""

    # ----- progress
    def _report(self, frac: float, name: str):
        """Emit progress when the thousandth or the name changes, and the stats now and then."""
        k = int(max(0.0, min(1.0, frac)) * self.STEPS)
        if k != self._last or name != self._name:
            self._last, self._name = k, name
            self.progress.emit(k, self.STEPS, name)
        self._emit_stats()

    def _emit_stats(self, force: bool = False):
        now = time.monotonic()
        if force or now - self._stats_at >= 0.1:
            self._stats_at = now
            self.stats.emit((self._done_bytes, self._total, self._files_done, self._files_total, self._name))

    def _wait_if_paused(self):
        while self.paused and not self.cancelled:
            time.sleep(0.05)

    def _bytes(self, n: int):
        """Count copied bytes and report."""
        self._done_bytes += n
        if self._total:
            self._report(self._done_bytes / self._total, self._name)

    @staticmethod
    def _size(path: str) -> tuple[int, int]:
        """(bytes, files) a copy of path will write (symlinks count as a file of no size)."""
        try:
            if os.path.islink(path):
                return 0, 1
            if not os.path.isdir(path):
                return os.path.getsize(path), 1
        except OSError:
            return 0, 1
        total = files_n = 0
        for root, _dirs, files in os.walk(path):
            for f in files:
                files_n += 1
                try:
                    fp = os.path.join(root, f)
                    if not os.path.islink(fp):
                        total += os.path.getsize(fp)
                except OSError:
                    pass
        return total, files_n

    # ----- copying
    def _copy_file(self, src, dst, *, follow_symlinks=True):
        """shutil-compatible copy function: copy in chunks, checking for cancellation."""
        if os.path.islink(src) and not follow_symlinks:
            os.symlink(os.readlink(src), dst)
            self._files_done += 1
            return dst
        if os.path.isdir(dst):
            dst = os.path.join(dst, os.path.basename(src))
        mode = os.stat(src).st_mode
        if stat.S_ISFIFO(mode):   # opening a pipe for reading waits for a writer, for ever
            os.mkfifo(dst, stat.S_IMODE(mode))
            self._files_done += 1
            return dst
        if not stat.S_ISREG(mode):
            raise OSError(errno.EINVAL, tr("fichier spécial non copié"), src)
        fo = open(dst, "xb")   # FileExistsError rather than replacing anything
        try:
            with open(src, "rb") as fi, fo:
                while True:
                    self._wait_if_paused()
                    if self.cancelled:
                        raise OpCancelled()
                    buf = fi.read(self.CHUNK)
                    if not buf:
                        break
                    fo.write(buf)
                    self._bytes(len(buf))
        except BaseException:
            try:
                os.remove(dst)
            except OSError:
                pass
            raise
        shutil.copystat(src, dst, follow_symlinks=follow_symlinks)
        self._files_done += 1
        self._emit_stats()
        return dst

    def _copy_or_move(self, src_n: str):
        """Copy or move one source into dst_dir."""
        if self.op != "copy" and os.path.dirname(src_n) == os.path.normpath(self.dst_dir):
            return  # déplacer au même endroit : rien à faire
        if into_itself(src_n, self.dst_dir):
            raise OSError(tr("impossible de copier un dossier dans lui-même"))
        dst = unique_dest(self.dst_dir, os.path.basename(src_n))
        if self.op == "copy":
            if os.path.isdir(src_n) and not os.path.islink(src_n):
                try:
                    shutil.copytree(src_n, dst, symlinks=True, copy_function=self._copy_file)
                except BaseException:
                    if self.cancelled:   # leave nothing half-copied behind
                        shutil.rmtree(dst, ignore_errors=True)
                    raise
            else:
                self._copy_file(src_n, dst, follow_symlinks=False)
        else:
            # same filesystem: a rename, instant; otherwise copied in chunks then deleted
            try:
                os.rename(src_n, dst)
                self._files_done += self._files_of.get(src_n, 1)
                self._bytes(self._size_of.get(src_n, 0))
                return
            except OSError as e:
                # copy + delete only where a rename cannot work: another filesystem, or one
                # that does not rename (some FUSE mounts: MTP, rclone…). Any other refusal
                # stands (copying then deleting after EINVAL destroyed folders).
                if e.errno not in (errno.EXDEV, errno.EPERM, errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOTSUP):
                    raise
            if os.path.isdir(src_n) and not os.path.islink(src_n):
                try:
                    shutil.copytree(src_n, dst, symlinks=True, copy_function=self._copy_file)
                except BaseException:
                    shutil.rmtree(dst, ignore_errors=True)
                    raise
                shutil.rmtree(src_n)
            else:
                self._copy_file(src_n, dst, follow_symlinks=False)
                os.remove(src_n)

    # ----- run
    def run(self):
        """Perform the operation, emitting progress, then done with the error list."""
        errors = []
        total = len(self.sources)
        if self.op in ("copy", "move"):
            self._size_of, self._files_of = {}, {}
            for src in self.sources:
                if self.cancelled:
                    break
                self._report(0, tr("Calcul de la taille…"))
                n = os.path.normpath(src)
                self._size_of[n], self._files_of[n] = self._size(n)
            self._total = sum(self._size_of.values())
            self._files_total = sum(self._files_of.values())
        else:
            self._files_total = total
        for i, src in enumerate(self.sources):
            self._wait_if_paused()
            if self.cancelled:
                break
            src_n = os.path.normpath(src)
            name = os.path.basename(src_n)
            if self.op in ("copy", "move"):
                self._name = name
                if self._total:
                    self._report(self._done_bytes / self._total, name)
                else:
                    self._report(i / total, name)
            else:
                self._report(i / total, name)
            try:
                if self.op == "trash":
                    from PySide6.QtCore import QFile
                    if not QFile.moveToTrash(src_n):
                        self.failed.append(src_n)
                    else:
                        self.trashed += 1
                elif self.op == "delete":
                    info = trash_info(src_n)   # emptying from the trash: its record goes too
                    if os.path.isdir(src_n) and not os.path.islink(src_n):
                        shutil.rmtree(src_n)
                    else:
                        os.remove(src_n)
                    if info:
                        os.remove(info)
                else:
                    self._copy_or_move(src_n)
            except OpCancelled:
                break
            except Exception as exc:  # noqa: BLE001
                errors.append(tr("{name} : {error}", name=name, error=exc))
            if self.op in ("trash", "delete"):
                self._files_done = i + 1
        self.progress.emit(self.STEPS, self.STEPS, "")
        self._emit_stats(force=True)
        self.done.emit(errors)


class OpBridge(QObject):
    """Receive the worker thread's signals in the UI thread."""

    def __init__(self, dlg, on_done, parent=None):
        super().__init__(parent)
        self.dlg, self.on_done = dlg, on_done

    @Slot(int, int, str)
    def progress(self, i, n, name):
        """Update the progress dialog."""
        self.dlg.setValue(i)
        self.dlg.setLabelText(name)

    @Slot(list)
    def done(self, errors):
        """Hand the error list to the completion callback."""
        self.on_done(errors)


# --------------------------------------------------------------------------
# Renommage par lot
# --------------------------------------------------------------------------
class BatchRenameDialog(QDialog):
    """Batch rename dialog: find/replace (optionally regex), name template, numbering and case,
    with a live preview that flags conflicts."""
    def __init__(self, parent, paths: list[str]):
        super().__init__(parent)
        self.setWindowTitle(tr("Renommage par lot"))
        self.resize(820, 560)
        self.paths = sorted(paths, key=lambda p: natural_key(os.path.basename(p)))
        self.find = QLineEdit()
        self.replace = QLineEdit()
        self.regex = QCheckBox(tr("Expression régulière"))
        self.case = QCheckBox(tr("Respecter la casse"))
        self.template = QLineEdit("{nom}")
        self.template.setToolTip(tr("Jetons : {nom} {ext} {n} {n:3} (numéro sur 3 chiffres) {date} {dossier}"))
        self.start = QSpinBox(); self.start.setRange(0, 999999); self.start.setValue(1)
        self.step = QSpinBox(); self.step.setRange(1, 1000); self.step.setValue(1)
        self.casing = QComboBox(); self.casing.addItems([tr("Inchangée"), tr("minuscules"), tr("MAJUSCULES"), tr("Majuscule Initiale")])
        self.with_ext = QCheckBox(tr("Appliquer aussi à l'extension"))
        form = QFormLayout()
        row = QHBoxLayout(); row.addWidget(self.find); row.addWidget(QLabel("→")); row.addWidget(self.replace)
        form.addRow(tr("Rechercher / remplacer :"), row)
        row2 = QHBoxLayout(); row2.addWidget(self.regex); row2.addWidget(self.case); row2.addWidget(self.with_ext); row2.addStretch()
        form.addRow("", row2)
        form.addRow(tr("Modèle de nom :"), self.template)
        row3 = QHBoxLayout(); row3.addWidget(QLabel(tr("Départ"))); row3.addWidget(self.start); row3.addWidget(QLabel(tr("Pas"))); row3.addWidget(self.step); row3.addStretch()
        form.addRow(tr("Numérotation {n} :"), row3)
        form.addRow(tr("Casse :"), self.casing)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Nom actuel"), tr("Nouveau nom")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.status = QLabel()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Renommer"))
        self.ok = bb.button(QDialogButtonBox.Ok)
        bb.accepted.connect(self.apply)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.status)
        lay.addWidget(bb)
        for w in (self.find, self.replace, self.template):
            w.textChanged.connect(self.refresh)
        for w in (self.regex, self.case, self.with_ext):
            w.toggled.connect(self.refresh)
        for w in (self.start, self.step):
            w.valueChanged.connect(self.refresh)
        self.casing.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def compute(self) -> list[str]:
        """Return the new name of every path according to the current settings."""
        out = []
        tok = re.compile(r"\{(nom|ext|n|date|dossier)(?::(\d+))?\}")
        for i, p in enumerate(self.paths):
            name = os.path.basename(p)
            is_dir = os.path.isdir(p)
            stem, ext = (name, "") if (is_dir or self.with_ext.isChecked()) else split_ext(name)
            if name.startswith(".") and stem == "":
                stem, ext = name, ""
            f = self.find.text()
            if f:
                flags = 0 if self.case.isChecked() else re.IGNORECASE
                pat = f if self.regex.isChecked() else re.escape(f)
                if self.regex.isChecked():
                    # \0 is the whole match, as in sed and most editors (Python reads it as a NUL)
                    repl = re.sub(r"(?<!\\)\\0(?![0-9])", r"\\g<0>", self.replace.text())
                else:
                    repl = self.replace.text().replace("\\", "\\\\")
                try:
                    stem = re.sub(pat, repl, stem, flags=flags)
                except re.error:
                    pass
            n = self.start.value() + i * self.step.value()
            try:
                mtime = os.path.getmtime(p)
            except OSError:
                mtime = 0
            def sub(m):
                key, width = m.group(1), m.group(2)
                if key == "nom":
                    return stem
                if key == "ext":
                    return ext.lstrip(".")
                if key == "n":
                    return str(n).zfill(int(width)) if width else str(n)
                if key == "date":
                    return _dt.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
                if key == "dossier":
                    return os.path.basename(os.path.dirname(p))
                return m.group(0)
            new = tok.sub(sub, self.template.text() or "{nom}")
            c = self.casing.currentIndex()
            if c == 1: new = new.lower()
            elif c == 2: new = new.upper()
            elif c == 3: new = new.title()
            out.append(new + ext)
        return out

    def refresh(self):
        """Recompute the preview table, highlight changes and conflicts, update the OK button."""
        new = self.compute()
        self.table.setRowCount(len(self.paths))
        targets = {}
        problems = 0
        for i, (p, n) in enumerate(zip(self.paths, new)):
            targets.setdefault(os.path.join(os.path.dirname(p), n), []).append(i)
        src_set = set(self.paths)
        changed = 0
        for i, (p, n) in enumerate(zip(self.paths, new)):
            old = os.path.basename(p)
            a = QTableWidgetItem(old)
            b = QTableWidgetItem(n)
            tgt = os.path.join(os.path.dirname(p), n)
            bad = (not n or "/" in n or "\0" in n or n in (".", "..") or len(targets[tgt]) > 1
                   or len(os.fsencode(n)) > 255
                   or (tgt != p and tgt not in src_set and name_taken(p, tgt)))
            if bad:
                problems += 1
                b.setForeground(QColor("#ff6b6b"))
            elif n != old:
                changed += 1
                b.setForeground(QColor("#7bd88f"))
            self.table.setItem(i, 0, a)
            self.table.setItem(i, 1, b)
        self.status.setText(tr_n(changed, "{n} modification", "{n} modifications") + ", "
                            + tr_n(problems, "{n} conflit", "{n} conflits"))
        self.ok.setEnabled(problems == 0 and changed > 0)
        self._new = new

    def apply(self):
        """Rename in two passes through temporary names (handles swaps); roll back on error."""
        pairs = [(p, os.path.join(os.path.dirname(p), n)) for p, n in zip(self.paths, self._new)
                 if os.path.basename(p) != n]
        temps, done = [], []   # (tmp, dst, src); (dst, tmp)
        try:
            for i, (src, dst) in enumerate(pairs):  # passe 1 : noms temporaires (gère les permutations)
                # short, so that even a 255-byte name can go through it
                tmp = os.path.join(os.path.dirname(src), f".kestrel-tmp-{os.getpid()}-{i}")
                os.rename(src, tmp)
                temps.append((tmp, dst, src))
            for tmp, dst, src in temps:
                os.rename(tmp, dst)
                done.append((dst, tmp))
        except (OSError, ValueError) as e:
            # every name back as it was, through the temporary names (renaming a final name
            # straight back to a source could land on a file of the same rotation)
            for dst, tmp in reversed(done):
                try: os.rename(dst, tmp)
                except OSError: pass
            for tmp, _, src in temps:
                if os.path.lexists(tmp):
                    try: os.rename(tmp, src)
                    except OSError: pass
            QMessageBox.critical(self, APP_NAME, tr("Renommage interrompu :\n{error}", error=e))
            return
        self.renamed = [d for _, d in pairs]
        self.accept()


# --------------------------------------------------------------------------
# Installation (intégration au bureau)
# --------------------------------------------------------------------------
DATA = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share")
INSTALL_DIR = os.path.join(HOME, ".local/opt/kestrel")
INSTALLED_BIN = os.path.join(INSTALL_DIR, "Kestrel.AppImage")
DESKTOP_FILE = os.path.join(DATA, "applications/kestrel.desktop")
ICON_FILE = os.path.join(DATA, "icons/hicolor/256x256/apps/kestrel.png")
LINK_BIN = os.path.join(HOME, ".local/bin/kestrel")


def is_installed() -> bool:
    """Return True if the desktop launcher is installed."""
    return os.path.exists(DESKTOP_FILE)


def install(set_default: bool = False) -> str:
    """Copy the AppImage to ~/.local/opt, create the launcher, the icon and the "kestrel" command."""
    appimage = os.environ.get("APPIMAGE")
    if appimage and os.path.isfile(appimage):
        os.makedirs(INSTALL_DIR, exist_ok=True)
        if os.path.realpath(appimage) != os.path.realpath(INSTALLED_BIN):
            tmp = INSTALLED_BIN + ".part"
            shutil.copy2(appimage, tmp)
            os.chmod(tmp, 0o755)
            os.replace(tmp, INSTALLED_BIN)
        exec_cmd = f'"{INSTALLED_BIN}"'
        os.makedirs(os.path.dirname(LINK_BIN), exist_ok=True)
        if os.path.islink(LINK_BIN) or not os.path.exists(LINK_BIN):
            if os.path.islink(LINK_BIN):
                os.remove(LINK_BIN)
            os.symlink(INSTALLED_BIN, LINK_BIN)
    else:
        exec_cmd = f'"{sys.executable}" -m kestrel'
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if os.path.basename(root) not in ("site-packages", "dist-packages"):
            # run from a source folder: the menu entry must find the package there
            exec_cmd = f'env "PYTHONPATH={root}" "{sys.executable}" -P -m kestrel'
    os.makedirs(os.path.dirname(ICON_FILE), exist_ok=True)
    src_icon = os.path.join(os.path.dirname(__file__), "kestrel.png")
    if os.path.exists(src_icon):
        shutil.copy2(src_icon, ICON_FILE)
    src_svg = os.path.join(os.path.dirname(__file__), "kestrel.svg")
    if os.path.exists(src_svg):
        svg_dst = os.path.join(DATA, "icons/hicolor/scalable/apps/kestrel.svg")
        os.makedirs(os.path.dirname(svg_dst), exist_ok=True)
        shutil.copy2(src_svg, svg_dst)
    os.makedirs(os.path.dirname(DESKTOP_FILE), exist_ok=True)
    with open(DESKTOP_FILE, "w") as fh:
        fh.write(f"""[Desktop Entry]
Type=Application
Name=Kestrel
GenericName=File manager
GenericName[fr]=Explorateur de fichiers
Comment=Fast file manager: tabs, split view, instant Go to
Comment[fr]=Explorateur de fichiers rapide : onglets, vue scindée, Aller à instantané
Exec={exec_cmd} %U
Icon=kestrel
Terminal=false
Categories=System;FileTools;FileManager;Utility;
MimeType=inode/directory;
StartupWMClass=kestrel
Actions=NewWindow;

[Desktop Action NewWindow]
Name=New window
Name[fr]=Nouvelle fenêtre
Exec={exec_cmd}
""")  # i18n: no
    for cmd in (["update-desktop-database", os.path.dirname(DESKTOP_FILE)],
                ["gtk-update-icon-cache", "-q", "-t", os.path.join(DATA, "icons/hicolor")]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if set_default and shutil.which("xdg-mime"):
        subprocess.run(["xdg-mime", "default", "kestrel.desktop", "inode/directory"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return INSTALLED_BIN if appimage else DESKTOP_FILE


def uninstall():
    """Remove the launcher, icons, installed AppImage and command symlink."""
    for f in (DESKTOP_FILE, ICON_FILE, INSTALLED_BIN, os.path.join(DATA, "icons/hicolor/scalable/apps/kestrel.svg")):
        if os.path.exists(f):
            os.remove(f)
    if os.path.islink(LINK_BIN):
        os.remove(LINK_BIN)
    if os.path.isdir(INSTALL_DIR) and not os.listdir(INSTALL_DIR):
        os.rmdir(INSTALL_DIR)
    from . import qtcache, roles
    roles.remove_watch()   # the watch on the desktop's choice of file manager
    # the AppImage's copy of Qt (~95 MB); a running Kestrel keeps its mapping
    shutil.rmtree(qtcache.cache_root(), ignore_errors=True)


class InstallDialog(QDialog):
    """Dialog offering to install Kestrel for the current user, optionally as the default file manager."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Installer Kestrel"))
        lbl = QLabel(tr("<h3>Installer Kestrel sur cet ordinateur ?</h3>"
                        "<p>Kestrel sera copié dans <code>~/.local/opt/kestrel</code>, ajouté au menu des "
                        "applications et disponible avec la commande <code>kestrel</code>.<br>"
                        "Aucun droit administrateur n'est nécessaire.</p>"))
        lbl.setWordWrap(True)
        self.default = QCheckBox(tr("Utiliser Kestrel comme explorateur de fichiers par défaut"))
        self.ask = QCheckBox(tr("Ne plus me demander"))
        bb = QDialogButtonBox()
        bb.addButton(tr("Installer"), QDialogButtonBox.AcceptRole)
        bb.addButton(tr("Plus tard"), QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(lbl)
        lay.addWidget(self.default)
        lay.addWidget(self.ask)
        lay.addWidget(bb)
        self.setMinimumWidth(480)

