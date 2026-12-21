"""Kestrel — richer previews for the inspector: syntax-highlighted code, PDF pages, audio player.

PDF pages come from QtPdf when it is installed (the distribution's PySide6 has it), else from
Qt's PDF image plugin, which PySide6-Essentials has: the pip wheels have no QtPdf module. The
audio player needs QtMultimedia (PySide6-Addons with pip): without it ``AudioPreview()`` is
None and the inspector falls back to its plain previews. Both modules load on first use.
"""
from __future__ import annotations

import importlib.util
import os
import re

from PySide6.QtCore import QRegularExpression, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QFont, QImageReader, QPixmap, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget

from .i18n import tr
from .look import T, ui_icon

# --------------------------------------------------------------------------
# Code highlighting
# --------------------------------------------------------------------------
_KW = {   # keywords for syntax highlighting, not interface text
    "python": "and as assert async await break class continue def del elif else except False finally for "  # i18n: no
              "from global if import in is lambda None nonlocal not or pass raise return True try while with yield "
              "match case self",
    "c": "auto break case char const continue default do double else enum extern float for goto if inline int "  # i18n: no
         "long register return short signed sizeof static struct switch typedef union unsigned void volatile while "
         "bool true false nullptr class namespace public private protected template typename virtual override "
         "new delete this using include define ifdef ifndef endif pragma",
    "rust": "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match "  # i18n: no
            "mod move mut pub ref return self Self static struct super trait true type unsafe use where while",
    "go": "break case chan const continue default defer else fallthrough for func go goto if import interface map "  # i18n: no
          "package range return select struct switch type var true false nil",
    "js": "async await break case catch class const continue debugger default delete do else export extends false "  # i18n: no
          "finally for function if import in instanceof let new null return super switch this throw true try "
          "typeof undefined var void while with yield interface type enum implements from of",
    "java": "abstract boolean break byte case catch char class const continue default do double else enum extends "  # i18n: no
            "final finally float for if implements import instanceof int interface long native new null package "
            "private protected public return short static super switch synchronized this throw throws try void "
            "volatile while true false var val fun",
    "sh": "if then else elif fi for while until do done case esac function in return local export exit break "  # i18n: no
          "continue set unset readonly shift source echo",
    "sql": "select from where insert into values update set delete create table drop alter join left right inner "  # i18n: no
           "outer on group by order having limit and or not null as distinct union primary key index",
    "css": "", "json": "true false null", "yaml": "true false null yes no", "ini": "true false",
    "xml": "", "md": "",
}
_LANG_OF = {
    ".py": "python", ".pyw": "python", ".pyi": "python",
    ".c": "c", ".h": "c", ".cpp": "c", ".cc": "c", ".cxx": "c", ".hpp": "c", ".hh": "c", ".cs": "java",
    ".rs": "rust", ".go": "go",
    ".js": "js", ".mjs": "js", ".cjs": "js", ".ts": "js", ".tsx": "js", ".jsx": "js", ".vue": "js",
    ".java": "java", ".kt": "java", ".kts": "java", ".scala": "java", ".swift": "java", ".dart": "java",
    ".sh": "sh", ".bash": "sh", ".zsh": "sh", ".fish": "sh", ".pkgbuild": "sh",
    ".sql": "sql", ".css": "css", ".scss": "css", ".less": "css",
    ".json": "json", ".jsonc": "json", ".yaml": "yaml", ".yml": "yaml",
    ".ini": "ini", ".toml": "ini", ".conf": "ini", ".cfg": "ini", ".desktop": "ini", ".service": "ini",
    ".xml": "xml", ".html": "xml", ".htm": "xml", ".svg": "xml", ".ui": "xml", ".qrc": "xml",
    ".md": "md", ".markdown": "md",
}
_NAMES = {"PKGBUILD": "sh", "Makefile": "sh", ".bashrc": "sh", ".zshrc": "sh", ".profile": "sh",
          "Dockerfile": "sh", "CMakeLists.txt": "sh"}


def language_of(path: str, first_line: str = "") -> str | None:
    """Language family used to highlight a file (from its name or shebang), or None."""
    name = os.path.basename(path)
    if name in _NAMES:
        return _NAMES[name]
    lang = _LANG_OF.get(os.path.splitext(name)[1].lower())
    if lang is None and first_line.startswith("#!"):
        if "python" in first_line:
            lang = "python"
        elif re.search(r"\b(ba|z|fi|da)?sh\b", first_line):
            lang = "sh"
    return lang


def _fmt(color: str, bold=False, italic=False) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.DemiBold)
    if italic:
        f.setFontItalic(True)
    return f


class CodeHighlighter(QSyntaxHighlighter):
    """Light, generic highlighter: keywords, strings, numbers, comments, per language family."""

    def __init__(self, document, lang: str):
        super().__init__(document)
        dark = QColor(T["base"]).lightness() < 128
        pal = ({"kw": "#c792ea", "str": "#c3e88d", "num": "#f78c6c", "com": "#7f8c98", "tag": "#82aaff",
                "key": "#82aaff", "head": "#ffcb6b"} if dark else
               {"kw": "#7c3aed", "str": "#15803d", "num": "#c2410c", "com": "#6b7280", "tag": "#1d4ed8",
                "key": "#1d4ed8", "head": "#b45309"})
        self.rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        words = _KW.get(lang, "").split()
        if words:
            flags = QRegularExpression.CaseInsensitiveOption if lang == "sql" else QRegularExpression.NoPatternOption
            self.rules.append((QRegularExpression(r"\b(" + "|".join(map(re.escape, words)) + r")\b", flags),
                               _fmt(pal["kw"], bold=True)))
        self.rules.append((QRegularExpression(r"\b(0x[0-9a-fA-F]+|\d+(\.\d+)?([eE][+-]?\d+)?)\b"), _fmt(pal["num"])))
        if lang in ("json", "yaml", "ini"):
            key = {"json": r'"[^"\\]*"(?=\s*:)', "yaml": r"^\s*[\w.\-]+(?=\s*:)", "ini": r"^\s*[\w.\-]+(?=\s*=)"}[lang]
            self.rules.append((QRegularExpression(key), _fmt(pal["key"])))
            if lang == "ini":
                self.rules.append((QRegularExpression(r"^\s*\[.*\]"), _fmt(pal["head"], bold=True)))
        if lang == "xml":
            self.rules.append((QRegularExpression(r"</?[\w:.\-]+|/?>"), _fmt(pal["tag"])))
            self.rules.append((QRegularExpression(r"\b[\w:\-]+(?==)"), _fmt(pal["key"])))
        if lang == "css":
            self.rules.append((QRegularExpression(r"[\w\-]+(?=\s*:)"), _fmt(pal["key"])))
        if lang == "md":
            self.rules.append((QRegularExpression(r"^#{1,6}\s.*"), _fmt(pal["head"], bold=True)))
            self.rules.append((QRegularExpression(r"`[^`]+`"), _fmt(pal["str"])))
            self.rules.append((QRegularExpression(r"\*\*[^*]+\*\*"), _fmt(pal["kw"], bold=True)))
        else:
            self.rules.append((QRegularExpression(r'"([^"\\]|\\.)*"' + (r"|'([^'\\]|\\.)*'" if lang != "rust" else "")),
                               _fmt(pal["str"])))
        line_com = {"python": "#", "sh": "#", "yaml": "#", "ini": r"[#;]", "sql": "--"}.get(
            lang, "//" if lang in ("c", "rust", "go", "js", "java", "css") else None)
        if line_com:
            self.rules.append((QRegularExpression(r"(^|\s)" + line_com + r".*$" if lang in ("sh", "python", "yaml")
                                                  else line_com + r".*$"), _fmt(pal["com"], italic=True)))
        self.block = None
        if lang in ("c", "rust", "go", "js", "java", "css", "sql"):
            self.block = (QRegularExpression(r"/\*"), QRegularExpression(r"\*/"))
        elif lang == "xml":
            self.block = (QRegularExpression(r"<!--"), QRegularExpression(r"-->"))
        elif lang == "python":
            self.block = (QRegularExpression(r'"""|\'\'\''), QRegularExpression(r'"""|\'\'\''))
        self.block_fmt = _fmt(pal["str"] if lang == "python" else pal["com"], italic=lang != "python")

    def highlightBlock(self, text):
        """Apply the line rules, then the multi-line comment / string state."""
        for rx, fmt in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)
        if self.block is None:
            return
        start_rx, end_rx = self.block
        self.setCurrentBlockState(0)
        start = 0
        if self.previousBlockState() != 1:
            m = start_rx.match(text)
            start = m.capturedStart() if m.hasMatch() else -1
            skip = m.capturedLength() if m.hasMatch() else 0
        else:
            skip = 0
        while start >= 0:
            e = end_rx.match(text, start + skip)
            if e.hasMatch():
                length = e.capturedEnd() - start
                self.setFormat(start, length, self.block_fmt)
                m = start_rx.match(text, start + length)
                start = m.capturedStart() if m.hasMatch() else -1
                skip = m.capturedLength() if m.hasMatch() else 0
            else:
                self.setCurrentBlockState(1)
                self.setFormat(start, len(text) - start, self.block_fmt)
                break


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
# QtPdf and QtMultimedia are imported on first use, not at start (~10 ms and ~40 Qt enums)


def available(module: str) -> bool:
    """Whether a PySide6 module is installed, without importing it."""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


class _PdfPreview(QWidget):
    """Scrollable PDF pages, fitted to the panel width, with the page count."""

    def __init__(self):
        from PySide6.QtPdf import QPdfDocument   # ImportError: see PdfPreview()
        from PySide6.QtPdfWidgets import QPdfView
        super().__init__()
        self.Error = QPdfDocument.Error
        self.doc = QPdfDocument(self)
        self.view = QPdfView()
        self.view.setDocument(self.doc)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.view.setPageSpacing(8)
        self.label = QLabel()
        self.label.setObjectName("counter")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.label)
        lay.addWidget(self.view, 1)
        self.view.pageNavigator().currentPageChanged.connect(self._page)

    def load(self, path: str) -> bool:
        """Open path; False if it is not a readable PDF (encrypted, damaged…)."""
        self.doc.close()
        if self.doc.load(path) != self.Error.None_ or self.doc.pageCount() == 0:
            return False
        self._page(0)
        self.view.pageNavigator().jump(0, self.view.pageNavigator().currentLocation())
        return True

    def pages(self) -> int:
        return self.doc.pageCount()

    def _page(self, i):
        n = self.doc.pageCount()
        self.label.setText(tr("Page {i} / {n}", i=i + 1, n=n) if n else "")

    def clear(self):
        self.doc.close()


class _PdfPagesPreview(QWidget):
    """The same preview without QtPdf: every page read through Qt's PDF image plugin, rendered
    at the panel width when it scrolls into view (a few pages around it are kept)."""

    MAX_PAGES = 500   # placeholders laid out; a longer PDF shows its first pages

    def __init__(self):
        super().__init__()
        self.path = ""
        self.count = 0
        self.ratio = 1.414   # height / width of the first page
        self.rendered = {}   # page -> width it was rendered at
        self.label = QLabel()
        self.label.setObjectName("counter")
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.inner = QWidget()
        self.col = QVBoxLayout(self.inner)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(8)
        self.area.setWidget(self.inner)
        self.pages_ = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.label)
        lay.addWidget(self.area, 1)
        self._timer = QTimer(self, singleShot=True, interval=30, timeout=self._render_visible)
        self.area.verticalScrollBar().valueChanged.connect(lambda _v: self._timer.start())

    def load(self, path: str) -> bool:
        """Open path; False if Qt cannot read it as a PDF."""
        self.clear()
        r = QImageReader(path, b"pdf")
        if not r.canRead() or r.imageCount() < 1:
            return False
        size = r.size()
        self.path, self.count = path, r.imageCount()
        if size.width() > 0:
            self.ratio = size.height() / size.width()
        for _ in range(min(self.count, self.MAX_PAGES)):
            page = QLabel()
            page.setAlignment(Qt.AlignCenter)
            page.setStyleSheet("background: white;")
            self.col.addWidget(page)
            self.pages_.append(page)
        self.col.addStretch(1)
        self.area.verticalScrollBar().setValue(0)
        self._layout_pages()
        self._page(0)
        return True

    def pages(self) -> int:
        return self.count

    def _page(self, i):
        self.label.setText(tr("Page {i} / {n}", i=i + 1, n=self.count) if self.count else "")

    def _width(self) -> int:
        return max(120, self.area.viewport().width() - 2)

    def _layout_pages(self):
        """Size every placeholder for the current width; pages are drawn when visible."""
        w = self._width()
        for page in self.pages_:
            page.setFixedSize(w, int(w * self.ratio))
        self._timer.start()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.pages_:
            self._layout_pages()

    def _render_visible(self):
        """Render the pages in view (and one on each side); drop the far ones."""
        if not self.pages_:
            return
        top = self.area.verticalScrollBar().value()
        bottom = top + self.area.viewport().height()
        w = self._width()
        visible = [i for i, p in enumerate(self.pages_) if p.y() + p.height() >= top and p.y() <= bottom]
        if not visible:
            return
        self._page(visible[0])
        keep = set(range(max(0, visible[0] - 1), min(len(self.pages_), visible[-1] + 2)))
        for i in list(self.rendered):
            if i not in keep and abs(i - visible[0]) > 6:
                self.pages_[i].clear(); del self.rendered[i]
        dpr = self.devicePixelRatioF()
        for i in sorted(keep):
            if self.rendered.get(i) == w:
                continue
            r = QImageReader(self.path, b"pdf")
            if not r.jumpToImage(i):
                continue
            r.setScaledSize(QSize(int(w * dpr), int(w * self.ratio * dpr)))
            img = r.read()
            if img.isNull():
                continue
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
            self.pages_[i].setPixmap(pm)
            self.rendered[i] = w

    def clear(self):
        for page in self.pages_:
            page.deleteLater()
        self.pages_ = []
        self.rendered = {}
        while self.col.count():
            self.col.takeAt(0)
        self.count = 0
        self.path = ""


# without QtPdf, the image plugin; its load() fails, and the inspector falls back to the plain
# preview, if that plugin is missing too
def PdfPreview():
    """QtPdf's preview when that module loads (PySide6-Essentials has none), else the pages
    read through the image plugin."""
    try:
        return _PdfPreview()
    except ImportError:
        return _PdfPagesPreview()

# --------------------------------------------------------------------------
# Audio
# --------------------------------------------------------------------------
def _clock(ms: int) -> str:
    s = max(0, ms) // 1000
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class _AudioPreview(QWidget):
    """Play / pause button, seek bar and elapsed / total time for an audio file. Nothing plays
    until the button is pressed; changing selection stops it."""

    def __init__(self):
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer   # ImportError: see AudioPreview()
        super().__init__()
        self.Playing = QMediaPlayer.PlaybackState.PlayingState
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.output.setVolume(0.8)
        self.player.setAudioOutput(self.output)
        self.cover = QLabel()
        self.cover.setAlignment(Qt.AlignCenter)
        self.play = QToolButton()
        self.play.setIconSize(QSize(20, 20))
        self.play.setToolTip(tr("Lire / pause (Espace dans l'inspecteur)"))
        self.play.clicked.connect(self.toggle)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.sliderMoved.connect(self.player.setPosition)
        self.time = QLabel("0:00 / 0:00")
        self.time.setObjectName("counter")
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(self.play)
        bar.addWidget(self.seek, 1)
        bar.addWidget(self.time)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.cover, 1)
        lay.addLayout(bar)
        self.player.durationChanged.connect(self._duration)
        self.player.positionChanged.connect(self._position)
        self.player.playbackStateChanged.connect(lambda *_: self._sync())
        self._sync()

    def load(self, path: str, cover):
        """Prepare path (not playing) and show cover (a QPixmap) above the controls."""
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(path))
        self.cover.setPixmap(cover)
        self.seek.setValue(0)

    def toggle(self):
        if self.player.playbackState() == self.Playing:
            self.player.pause()
        else:
            self.player.play()

    def stop(self):
        """Stop and release the file."""
        self.player.stop()
        self.player.setSource(QUrl())

    def playing(self) -> bool:
        return self.player.playbackState() == self.Playing

    def _sync(self):
        self.play.setIcon(ui_icon("pause" if self.playing() else "play"))

    def _duration(self, d):
        self.seek.setRange(0, d)
        self._position(self.player.position())

    def _position(self, p):
        if not self.seek.isSliderDown():
            self.seek.setValue(p)
        self.time.setText(f"{_clock(p)} / {_clock(self.player.duration())}")


def AudioPreview():
    """The audio player, or None without QtMultimedia (PySide6-Essentials)."""
    try:
        return _AudioPreview()
    except ImportError:
        return None
