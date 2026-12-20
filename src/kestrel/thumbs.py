"""Kestrel — thumbnails (freedesktop cache, background threads) and folder statistics."""
from __future__ import annotations

from collections import OrderedDict
import os
import time

from PySide6.QtCore import QObject, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPixmap

from .core import HOME
from .icons import EXT_CAT, ext_of, IMAGE_EXTS


# --------------------------------------------------------------------------
# Services asynchrones : vignettes et statistiques de dossiers
# --------------------------------------------------------------------------
class _Job(QRunnable):
    """Thread-pool job running a callable and silently swallowing its exceptions."""
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.setAutoDelete(True)

    def run(self):
        """Run the wrapped callable."""
        try:
            self.fn()
        except Exception:  # noqa: BLE001
            pass


VIDEO_EXTS = {e for e, c in EXT_CAT.items() if c == "video"}
PREVIEWS = {"on": True}   # option « Afficher les aperçus »
PREVIEW_EXTS = IMAGE_EXTS | VIDEO_EXTS


def thumb_dirs():
    """Return the base freedesktop thumbnail cache directory."""
    base = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "thumbnails")
    return base


def _uri_md5(path: str) -> tuple[str, str]:
    """Return the file URI of a path and its MD5, as used for freedesktop thumbnail names."""
    import hashlib
    from PySide6.QtCore import QUrl
    uri = QUrl.fromLocalFile(path).toString(QUrl.FullyEncoded)
    return uri, hashlib.md5(uri.encode()).hexdigest()


class ThumbService(QObject):
    """Image and video previews, compatible with the freedesktop cache (~/.cache/thumbnails)
    shared with Dolphin, Nautilus, etc. Videos go through ffmpegthumbnailer or ffmpeg,
    in separate processes."""
    ready = Signal(str)
    _loaded = Signal(str, QImage)

    def __init__(self, limit: int = 2000):
        super().__init__()
        self.cache: OrderedDict[str, QPixmap | None] = OrderedDict()
        self.pending: set[str] = set()
        # failed previews: path -> (file mtime when it failed, when it failed, last check); retried
        # when the file changes (a photo still being copied) or after RETRY_AFTER seconds
        self.failed: dict[str, tuple[float, float, float]] = {}
        self.limit = limit
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(max(2, min(4, (os.cpu_count() or 2) // 2)))
        self._loaded.connect(self._on_loaded)
        import shutil as _sh
        self.ffmpegthumbnailer = _sh.which("ffmpegthumbnailer")
        self.ffmpeg = _sh.which("ffmpeg")
        self.ffprobe = _sh.which("ffprobe")

    def can_preview(self, path: str) -> bool:
        """Return True if a preview can be generated for this path."""
        ext = ext_of(path)
        return ext in IMAGE_EXTS or (ext in VIDEO_EXTS and bool(self.ffmpegthumbnailer or self.ffmpeg))

    def get(self, path: str):
        """Return the cached preview pixmap (None if failed), or None after queueing a background load."""
        if path in self.cache:
            self.cache.move_to_end(path)
            pm = self.cache[path]
            if pm is not None or not self._should_retry(path):
                return pm
            del self.cache[path]
        if path not in self.pending:
            self.pending.add(path)
            self.pool.start(_Job(lambda p=path: self._load(p)))
        return None

    # --- cache freedesktop
    def _from_cache(self, path, mtime):
        """Load an up-to-date thumbnail from the freedesktop cache, or return None."""
        uri, md5 = _uri_md5(path)
        base = thumb_dirs()
        for sub in ("x-large", "large", "normal"):
            f = os.path.join(base, sub, md5 + ".png")
            if os.path.exists(f):
                img = QImage(f)
                if img.isNull():
                    continue
                mt = img.text("Thumb::MTime")
                if mt and mt.isdigit() and int(mt) != int(mtime):
                    continue   # aperçu périmé
                return img
        return None

    def _to_cache(self, path, mtime, size, img: QImage):
        """Save a thumbnail (max 256 px) to the freedesktop "large" cache, atomically."""
        try:
            uri, md5 = _uri_md5(path)
            d = os.path.join(thumb_dirs(), "large")
            os.makedirs(d, mode=0o700, exist_ok=True)
            out = img
            if max(img.width(), img.height()) > 256:
                out = img.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            out = out.copy()
            out.setText("Thumb::URI", uri)
            out.setText("Thumb::MTime", str(int(mtime)))
            out.setText("Thumb::Size", str(size))
            out.setText("Software", "Kestrel")
            tmp = os.path.join(d, f".{md5}.{os.getpid()}.tmp.png")
            if out.save(tmp, "PNG"):
                os.chmod(tmp, 0o600)
                os.replace(tmp, os.path.join(d, md5 + ".png"))
        except OSError:
            pass

    # --- génération
    def _video_frame(self, path) -> QImage:
        """Extract a video frame with ffmpegthumbnailer, falling back to ffmpeg/ffprobe."""
        import subprocess
        import tempfile
        img = QImage()
        try:
            if self.ffmpegthumbnailer:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    out = tf.name
                try:
                    subprocess.run([self.ffmpegthumbnailer, "-i", path, "-o", out, "-s", "320", "-t", "15%",
                                    "-c", "png"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
                    img = QImage(out)
                except subprocess.TimeoutExpired:
                    pass   # ffmpeg below may still manage
                finally:
                    try:
                        os.unlink(out)
                    except OSError:
                        pass
            if img.isNull() and self.ffmpeg:
                pos = 30.0
                if self.ffprobe:
                    try:
                        r = subprocess.run([self.ffprobe, "-v", "error", "-show_entries", "format=duration",
                                            "-of", "default=nw=1:nk=1", path], capture_output=True, text=True,
                                           timeout=10)
                        dur = float(r.stdout.strip() or 0)
                        if dur > 0:
                            pos = dur * 0.15
                    except (ValueError, subprocess.TimeoutExpired):
                        pass
                for seek in (pos, 1.0, 0.0):
                    try:
                        r = subprocess.run([self.ffmpeg, "-v", "error", "-ss", f"{seek:.2f}", "-i", path,
                                            "-frames:v", "1", "-vf", "scale=320:320:force_original_aspect_ratio=decrease",
                                            "-f", "image2pipe", "-vcodec", "png", "-"],
                                           capture_output=True, timeout=25)
                    except subprocess.TimeoutExpired:
                        continue
                    if r.stdout:
                        img.loadFromData(r.stdout, "PNG")
                        if not img.isNull():
                            break
        except (OSError, Exception):  # noqa: BLE001
            pass
        return img

    RETRY_AFTER = 120.0

    def _should_retry(self, path: str) -> bool:
        """A failed preview is retried if its file changed, or some time later (checked at most
        every 3 s, as get() runs while painting)."""
        info = self.failed.get(path)
        if info is None:
            return False
        mtime, at, checked = info
        now = time.monotonic()
        if now - checked < 3.0:
            return False
        self.failed[path] = (mtime, at, now)
        if now - at > self.RETRY_AFTER:
            return True
        try:
            return os.stat(path).st_mtime != mtime
        except OSError:
            return False

    def _load(self, path):
        """Load or generate a thumbnail (worker thread) and always emit a result to the GUI
        thread, even on an unexpected error (else the path stayed "pending" for good)."""
        img = QImage()
        try:
            st = os.stat(path)
            img = self._from_cache(path, st.st_mtime) or QImage()
            if img.isNull():
                ext = ext_of(path)
                if ext in VIDEO_EXTS:
                    img = self._video_frame(path)
                elif st.st_size < 120 * 1024 * 1024:
                    r = QImageReader(path)
                    r.setAutoTransform(True)
                    sz = r.size()
                    if sz.isValid() and (sz.width() > 512 or sz.height() > 512):
                        r.setScaledSize(sz.scaled(512, 512, Qt.KeepAspectRatio))
                    img = r.read()
                if not img.isNull() and not path.startswith(thumb_dirs()):
                    try:
                        self._to_cache(path, st.st_mtime, st.st_size, img)
                    except Exception:  # noqa: BLE001  (a cache write failure keeps the preview)
                        pass
        except Exception:  # noqa: BLE001
            img = QImage()
        finally:
            self._loaded.emit(path, img)

    @Slot(str, QImage)
    def _on_loaded(self, path, img):
        """Store a loaded thumbnail in the LRU cache and notify listeners (GUI thread)."""
        self.pending.discard(path)
        self.cache[path] = QPixmap.fromImage(img) if not img.isNull() else None
        if img.isNull():
            try:
                mtime = os.stat(path).st_mtime
            except OSError:
                mtime = 0.0
            now = time.monotonic()
            self.failed[path] = (mtime, now, now)
            if len(self.failed) > self.limit:
                del self.failed[next(iter(self.failed))]
        else:
            self.failed.pop(path, None)
        while len(self.cache) > self.limit:
            self.cache.popitem(last=False)
        self.ready.emit(path)

    def forget(self, path: str):
        """Drop the cached preview of a file that changed (the next paint loads it again)."""
        self.cache.pop(path, None)
        self.failed.pop(path, None)

    def forget_under(self, folder: str):
        """Drop cached previews of files inside folder."""
        prefix = folder.rstrip("/") + "/"
        for k in [k for k in self.cache if k.startswith(prefix)]:
            del self.cache[k]
        for k in [k for k in self.failed if k.startswith(prefix)]:
            del self.failed[k]


_SCALED: OrderedDict = OrderedDict()


def _scaled(pm: QPixmap, size: QSize) -> QPixmap:
    """Return a resized preview, kept in memory so scrolling does not redo smoothing on every frame."""
    key = (pm.cacheKey(), size.width(), size.height())
    s = _SCALED.get(key)
    if s is None:
        s = pm.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        _SCALED[key] = s
        if len(_SCALED) > 1500:
            _SCALED.popitem(last=False)
    else:
        _SCALED.move_to_end(key)
    return s


def draw_preview(p: QPainter, target: QRect, pm: QPixmap, video: bool, border_color: str):
    """Draw a preview centered in target, with a film-strip frame for videos (like Dolphin); return the drawn rect."""
    if video:
        strip = max(5, int(target.height() * 0.11))
        inner = target.adjusted(strip, 0, -strip, 0)
        sp = _scaled(pm, inner.size())
        r = QRect(0, 0, sp.width(), sp.height())
        r.moveCenter(inner.center())
        frame = r.adjusted(-strip, 0, strip, 0)
        p.fillRect(frame, QColor("#0b0b0c"))
        p.drawPixmap(r.topLeft(), sp)
        hole_w, hole_h = max(2, int(strip * 0.5)), max(2, int(strip * 0.42))
        gap = max(hole_h * 2, 4)
        y = frame.top() + gap // 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(235, 235, 235, 230))
        while y + hole_h < frame.bottom():
            for x in (frame.left() + (strip - hole_w) // 2, frame.right() - strip + (strip - hole_w) // 2 + 1):
                p.drawRoundedRect(QRectF(x, y, hole_w, hole_h), 1.0, 1.0)
            y += gap
        return frame
    sp = _scaled(pm, target.size())
    r = QRect(0, 0, sp.width(), sp.height())
    r.moveCenter(target.center())
    p.drawPixmap(r.topLeft(), sp)
    p.setPen(QPen(QColor(border_color), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRect(r.adjusted(0, 0, -1, -1))
    return r


class StatsService(QObject):
    """Compute folders' direct item counts and (capped) recursive size in a background thread."""
    ready = Signal(str)
    _done = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.cache: dict[str, tuple] = {}
        self.pending: set[str] = set()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self._done.connect(self._on_done)

    def get(self, path: str):
        """Return cached (dirs, files, size, partial, ok) stats, or None after queueing a computation."""
        if path in self.cache:
            return self.cache[path]
        if path not in self.pending:
            self.pending.add(path)
            self.pool.start(_Job(lambda p=path: self._compute(p)))
        return None

    def _compute(self, path):
        """Count direct children and sum recursive size within a time/entry budget (worker thread)."""
        dirs = files = 0
        size = 0
        partial = False
        try:
            with os.scandir(path) as it:
                entries = list(it)
        except OSError:
            self._done.emit(path, (0, 0, 0, False, False))
            return
        stack = []
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    dirs += 1
                    stack.append(e.path)
                else:
                    files += 1
                    size += e.stat(follow_symlinks=False).st_size
            except OSError:
                pass
        budget, deadline = 40_000, time.monotonic() + 2.0
        while stack:
            time.sleep(0)   # laisse l'interface dessiner (GIL)
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        budget -= 1
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            else:
                                size += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
            except OSError:
                continue
            if budget <= 0 or time.monotonic() > deadline:
                partial = True
                break
        self._done.emit(path, (dirs, files, size, partial, True))

    @Slot(str, object)
    def _on_done(self, path, res):
        """Store computed folder stats and notify listeners (GUI thread)."""
        self.pending.discard(path)
        self.cache[path] = res
        self.ready.emit(path)

    def forget_under(self, folder: str):
        """Drop cached stats for folder, its descendants and its ancestors."""
        f = folder.rstrip("/")
        for k in [k for k in self.cache if k == f or k.startswith(f + "/") or f.startswith(k + "/")]:
            del self.cache[k]


SERVICES: dict = {}


def services():
    """Return the lazily created shared services ("thumbs" and "stats")."""
    if not SERVICES:
        SERVICES["thumbs"] = ThumbService()
        SERVICES["stats"] = StatsService()
    return SERVICES
