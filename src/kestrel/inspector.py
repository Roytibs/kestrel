"""Kestrel — inspector: zoomable image viewer, text, folder contents and metadata."""
from __future__ import annotations

import datetime as _dt
import os
import stat

from PySide6.QtCore import QEvent, QFileInfo, QMimeDatabase, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImageReader, QPainter, QPixmap, QTextCursor
from PySide6.QtWidgets import (QBoxLayout, QDialog, QFrame, QGraphicsPixmapItem,
                               QGraphicsScene, QGraphicsView, QGridLayout,
                               QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from .core import human_size, natural_key
from .i18n import LANG, date_format, date_strftime, tr, tr_n
from .previews import AudioPreview, CodeHighlighter, PdfPreview, language_of
from .look import T, VIDEO_EXTS, draw_preview, ext_of, icon_for, services, smooth, ui_icon


def _grouped(n: int) -> str:
    """A byte count with thousands separators ("3 167 970" in French, "3,167,970" in English)."""
    return f"{n:,}".replace(",", " ") if LANG == "fr" else f"{n:,}"


def _tool(icon, tip, slot, checkable=False):
    """Create a header tool button with icon, tooltip and click handler."""
    b = QToolButton()
    b.setIcon(ui_icon(icon))
    b.setIconSize(QSize(17, 17))
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.clicked.connect(slot)
    return b



def decode_text(data: bytes) -> str | None:
    """The text of a file's first bytes, or None if it does not look like text. UTF-8 first;
    UTF-16 with its byte order mark; else Windows-1252 / Latin-1 (old French text files)."""
    if not data:
        return None
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data[: len(data) // 2 * 2].decode("utf-16", errors="replace")
    if b"\x00" in data[:8192]:
        return None
    txt = data.decode("utf-8", errors="replace")
    if txt.count("\ufffd") < max(8, len(txt) // 50):
        return txt
    alt = data.decode("cp1252", errors="replace")
    controls = sum(1 for c in alt if ord(c) < 32 and c not in "\t\n\r\f")
    return alt if controls < max(8, len(alt) // 100) else None

class ImageViewer(QGraphicsView):
    """Image with mouse-wheel zoom, automatic fit and 1:1."""
    zoomChanged = Signal(float)

    def __init__(self):
        super().__init__()
        self.setObjectName("viewer")
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene_.addItem(self.item)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setBackgroundBrush(QColor(T["base"]))
        self.fit_mode = True

    def set_pixmap(self, pm: QPixmap):
        """Display pm and fit it to the view."""
        self.item.setPixmap(pm)
        self.scene_.setSceneRect(QRectF(pm.rect()))
        self.fit_mode = True
        QTimer.singleShot(0, self.fit)

    def fit(self):
        """Shrink the image to fit the view (never enlarge)."""
        self.fit_mode = True
        if self.item.pixmap().isNull():
            return
        self.resetTransform()
        r = self.scene_.sceneRect()
        vw, vh = self.viewport().width() - 4, self.viewport().height() - 4
        if r.width() > vw or r.height() > vh:
            self.fitInView(r, Qt.KeepAspectRatio)
        self.zoomChanged.emit(self.transform().m11())

    def actual(self):
        """Show the image at actual size (1:1)."""
        self.fit_mode = False
        self.resetTransform()
        self.zoomChanged.emit(1.0)

    def wheelEvent(self, ev):
        """Zoom in or out around the cursor."""
        f = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
        z = self.transform().m11() * f
        if 0.02 < z < 40:
            self.fit_mode = False
            self.scale(f, f)
            self.zoomChanged.emit(z)

    def mouseDoubleClickEvent(self, ev):
        """Toggle between fit and actual size."""
        self.actual() if self.fit_mode else self.fit()

    def resizeEvent(self, ev):
        """Refit the image on resize when in fit mode."""
        super().resizeEvent(ev)
        if self.fit_mode:
            self.fit()


class FullscreenViewer(QDialog):
    """Frameless fullscreen image viewer, closed with Escape, Space or Return."""
    def __init__(self, parent, path: str):
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        v = ImageViewer()
        v.setStyleSheet("QGraphicsView { background: #000; border: none; }")
        v.setBackgroundBrush(QColor("#000"))
        r = QImageReader(path)
        r.setAutoTransform(True)
        v.set_pixmap(QPixmap.fromImage(r.read()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(v)
        self.showFullScreen()

    def keyPressEvent(self, ev):
        """Close on Escape, Space or Return."""
        if ev.key() in (Qt.Key_Escape, Qt.Key_Space, Qt.Key_Return):
            self.close()


class Inspector(QFrame):
    """Side (or bottom) panel showing metadata and a preview of the selected item:
    image, text, folder listing, video thumbnail or icon."""
    positionToggled = Signal()

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("preview")
        self.setMinimumWidth(240)
        self.setMinimumHeight(160)
        self.mime = QMimeDatabase()
        self._path = None
        self._image_path = None

        # --- en-tête
        self.header = QWidget()
        self.header.setObjectName("previewHeader")
        self.header.setFixedHeight(38)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(10, 0, 0, 0)
        hl.setSpacing(2)
        cap = QLabel(tr("Inspecteur"))
        cap.setObjectName("counter")
        self.b_pos = _tool("panel-bottom", tr("Placer l'inspecteur en bas"), lambda: self.positionToggled.emit())
        self.b_fit = _tool("fit", tr("Ajuster à la fenêtre"), lambda: self.viewer.fit())
        self.b_one = _tool("one", tr("Taille réelle (1:1)"), lambda: self.viewer.actual())
        self.b_full = _tool("fullscreen", tr("Plein écran"), self._fullscreen)
        self.zoom_lbl = QLabel()
        self.zoom_lbl.setObjectName("counter")
        hl.addWidget(cap)
        hl.addStretch(1)
        hl.addWidget(self.b_pos)
        self.right_slot = QHBoxLayout()
        self.right_slot.setSpacing(0)
        hl.addLayout(self.right_slot)
        self.header.installEventFilter(self)

        # --- visionneuses
        self.viewer = ImageViewer()
        self.viewer.zoomChanged.connect(lambda z: self.zoom_lbl.setText(tr("{percent} %", percent=f"{z * 100:.0f}")))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        f = QFont("monospace")
        f.setStyleHint(QFont.Monospace)
        f.setPointSize(9)
        self.text.setFont(f)
        self.listing = QListWidget()
        self.listing.setIconSize(QSize(18, 18))
        smooth(self.listing)
        smooth(self.text)
        self.big = QLabel()
        self.big.setAlignment(Qt.AlignCenter)
        self._highlighter = None
        self.find_text = ""   # set by the window during a search in contents: jump to it
        self.find_line = None   # and the matching line chosen in the results, if any
        # PDF pages and an audio player, when QtPdf / QtMultimedia are installed
        # PDF pages and audio player: created on first use (QMediaPlayer loads FFmpeg and the
        # audio output, about 1 s, which used to delay every start)
        self._pdf = None
        self._audio = None
        self.stack = QStackedWidget()
        for w in (self.viewer, self.text, self.listing, self.big):
            self.stack.addWidget(w)

        # --- infos
        self.info = QWidget()
        self.grid = QGridLayout(self.info)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(4)
        self.title = QLabel()
        self.title.setObjectName("previewTitle")
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.rows: list[tuple[QLabel, QLabel]] = []
        info_box = QVBoxLayout()
        info_box.setSpacing(8)
        info_box.addWidget(self.title)
        info_box.addWidget(self.info)
        info_box.addStretch(1)
        self.info_wrap = QWidget()
        self.info_wrap.setLayout(info_box)

        # barre d'outils de l'image (au-dessus du visionneur)
        self.img_bar = QWidget()
        il = QHBoxLayout(self.img_bar)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(2)
        for b in (self.b_fit, self.b_one, self.b_full):
            il.addWidget(b)
        il.addWidget(self.zoom_lbl)
        il.addStretch(1)
        self.view_box = QWidget()
        vb = QVBoxLayout(self.view_box)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(4)
        vb.addWidget(self.img_bar)
        vb.addWidget(self.stack, 1)
        self.body = QBoxLayout(QBoxLayout.TopToBottom)
        self.body.setContentsMargins(12, 10, 12, 12)
        self.body.setSpacing(10)
        self.body.addWidget(self.info_wrap)
        self.body.addWidget(self.view_box, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.header)
        lay.addLayout(self.body, 1)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._render)
        self._waiting = None
        services()["thumbs"].ready.connect(self._thumb_ready)

    @property
    def pdf(self):
        """The PDF preview, created on first use (None without QtPdf)."""
        if self._pdf is None and PdfPreview is not None:
            self._pdf = PdfPreview()
            self.stack.addWidget(self._pdf)
        return self._pdf

    @property
    def audio(self):
        """The audio player, created on first use (None without QtMultimedia)."""
        if self._audio is None and AudioPreview is not None:
            self._audio = AudioPreview()
            self.stack.addWidget(self._audio)
        return self._audio

    def _thumb_ready(self, path):
        """Re-render when the awaited video thumbnail becomes available."""
        if path == self._waiting and path == self._path:
            self._waiting = None
            self._timer.start()

    # ----- disposition
    def set_bottom(self, bottom: bool):
        """Lay the panel out for the bottom (True) or right (False) position."""
        self.setProperty("bottom", bottom)
        self.style().unpolish(self)
        self.style().polish(self)
        if bottom:
            self.body.setDirection(QBoxLayout.RightToLeft)
            self.info_wrap.setFixedWidth(320)
            self.info_wrap.setMaximumHeight(16777215)
            self.b_pos.setIcon(ui_icon("panel-right"))
            self.b_pos.setToolTip(tr("Placer l'inspecteur à droite"))
        else:
            self.body.setDirection(QBoxLayout.TopToBottom)
            self.info_wrap.setMinimumWidth(0)
            self.info_wrap.setMaximumWidth(16777215)
            self.b_pos.setIcon(ui_icon("panel-bottom"))
            self.b_pos.setToolTip(tr("Placer l'inspecteur en bas"))

    def eventFilter(self, obj, ev):
        """Let the header drag the window and toggle maximize on double-click."""
        if obj is self.header and self.property("bottom") is not True:
            if ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self.win.start_move()
                return True
            if ev.type() == QEvent.MouseButtonDblClick:
                self.win.controls.toggle_max()
                return True
        return super().eventFilter(obj, ev)

    def _fullscreen(self):
        """Open the current image in the fullscreen viewer."""
        if self._image_path:
            FullscreenViewer(self.win, self._image_path)

    # ----- contenu
    def show_path(self, path):
        """Schedule display of path (debounced)."""
        self._path = path
        self._timer.start()

    def _set_rows(self, rows):
        """Fill the metadata grid with (key, value) rows."""
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for r, (k, v) in enumerate(rows):
            kl = QLabel(k)
            kl.setObjectName("infoKey")
            vl = QLabel(v)
            vl.setObjectName("infoVal")
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.grid.addWidget(kl, r, 0, Qt.AlignTop)
            self.grid.addWidget(vl, r, 1)
        self.grid.setColumnStretch(1, 1)

    def _scroll_left_if_visible(self):
        """Keep the text scrolled to its left edge when the selection fits in view (finding it
        scrolled long lines sideways and cut the start of every line)."""
        hs = self.text.horizontalScrollBar()
        before = hs.value()
        hs.setValue(0)
        if self.text.cursorRect().right() > self.text.viewport().width() - 8:
            hs.setValue(before)

    def _image_tools(self, on: bool):
        """Show or hide the image toolbar."""
        self.img_bar.setVisible(on)

    def _render(self):
        """Build the metadata rows and pick the preview for the current path."""
        path = self._path
        self._image_path = None
        if self._audio is not None and self._audio.player.source().toLocalFile() != path:
            self._audio.stop()   # another selection: the sound stops
        if self._pdf is not None and self.stack.currentWidget() is self._pdf:
            self._pdf.clear()
        if not path or not os.path.lexists(path):
            self.title.setText(tr("Aucune sélection"))
            self._set_rows([])
            self.big.clear()
            self.stack.setCurrentWidget(self.big)
            self._image_tools(False)
            return
        fi = QFileInfo(path)
        self.title.setText(fi.fileName() or path)
        try:
            st = os.lstat(path)
        except OSError as e:
            self._set_rows([(tr("Erreur"), str(e))])
            return
        try:
            target = os.stat(path)   # a link: what it points to (size, preview)
        except OSError:
            target = st             # broken link
        regular = stat.S_ISREG(target.st_mode)
        mt = self.mime.mimeTypeForFile(path)
        bt = fi.birthTime()
        rows = [(tr("Chemin"), os.path.dirname(path) or "/"),
                (tr("Type"), tr("Dossier") if fi.isDir() else (mt.comment() or mt.name()))]
        if not fi.isDir():
            if target.st_size < 1024:   # "1 o (1 octet)" says the same twice
                rows.append((tr("Taille"), tr_n(target.st_size, "{n} octet", "{n} octets")))
            else:
                rows.append((tr("Taille"), tr("{size}  ({bytes} octets)", size=human_size(target.st_size),
                                             bytes=_grouped(target.st_size))))
        if bt.isValid():
            rows.append((tr("Créé le"), bt.toString(date_format())))
        rows.append((tr("Modifié le"), _dt.datetime.fromtimestamp(st.st_mtime).strftime(date_strftime())))
        rows.append((tr("Droits"), stat.filemode(st.st_mode)))
        if fi.isSymLink():
            rows.append((tr("Lien vers"), fi.symLinkTarget()))
        if fi.isDir():
            try:
                entries = sorted(os.scandir(path), key=lambda e: (not e.is_dir(), natural_key(e.name)))
            except OSError as e:
                entries = []
                rows.append((tr("Erreur"), str(e)))
            nd = sum(1 for e in entries if e.is_dir())
            rows.insert(2, (tr("Contenu"), tr_n(nd, "{n} dossier", "{n} dossiers") + ", "
                            + tr_n(len(entries) - nd, "{n} fichier", "{n} fichiers")))
            self._set_rows(rows)
            self.listing.clear()
            for e in entries[:800]:
                try:
                    is_dir = e.is_dir()
                except OSError:
                    is_dir = False
                self.listing.addItem(QListWidgetItem(icon_for(e.path, is_dir), e.name))
            self.stack.setCurrentWidget(self.listing)
            self._image_tools(False)
            return
        if not regular:   # pipe, socket, device, broken link: reading it could block for ever
            self._set_rows(rows)
            self._image_tools(False)
            self.big.setPixmap(icon_for(path, False).pixmap(112, 112))
            self.stack.setCurrentWidget(self.big)
            return
        if PdfPreview is not None and mt.name() == "application/pdf" and self.pdf.load(path):
            rows.insert(3, (tr("Pages"), str(self.pdf.pages())))
            self._set_rows(rows)
            self._image_tools(False)
            self.stack.setCurrentWidget(self.pdf)
            return
        fmt = bytes(QImageReader.imageFormat(path)).decode()
        if fmt:
            r = QImageReader(path)
            r.setAutoTransform(True)
            sz = r.size()
            if sz.isValid():
                rows.insert(3, (tr("Dimensions"), f"{sz.width()} × {sz.height()} px"))
                if sz.width() > 4096 or sz.height() > 4096:
                    r.setScaledSize(sz.scaled(4096, 4096, Qt.KeepAspectRatio))
            img = r.read()
            self._set_rows(rows)
            if not img.isNull():
                self._image_path = path
                self.viewer.set_pixmap(QPixmap.fromImage(img))
                self.stack.setCurrentWidget(self.viewer)
                self._image_tools(True)
                return
        self._image_tools(False)
        if AudioPreview is not None and mt.name().startswith("audio/"):
            self._set_rows(rows)
            self.audio.load(path, icon_for(path, False).pixmap(96, 96))
            self.stack.setCurrentWidget(self.audio)
            return
        self._set_rows(rows)
        if regular:
            try:
                with open(path, "rb") as fh:
                    data = fh.read(300_000)
            except OSError:
                data = b""
            txt = decode_text(data)
            if txt is not None:
                if self._highlighter is not None:
                    self._highlighter.setDocument(None)
                    self._highlighter = None
                self.text.setPlainText(txt)
                lang = language_of(path, txt[:200].split("\n", 1)[0])
                if lang and len(txt) < 200_000:
                    self._highlighter = CodeHighlighter(self.text.document(), lang)
                block = self.text.document().findBlockByNumber(self.find_line - 1) if self.find_line else None
                if block is not None and block.isValid():
                    # the chosen matching line: the searched text on it selected, in view
                    self.text.setTextCursor(QTextCursor(block))
                    if not (self.find_text and self.text.find(self.find_text)
                            and self.text.textCursor().blockNumber() == block.blockNumber()):
                        c = QTextCursor(block)
                        c.select(QTextCursor.LineUnderCursor)
                        self.text.setTextCursor(c)
                    self.text.centerCursor()
                    self._scroll_left_if_visible()
                elif self.find_text and self.text.find(self.find_text):
                    self.text.centerCursor()   # found text selected and in view
                    self._scroll_left_if_visible()
                else:
                    self.text.moveCursor(QTextCursor.Start)
                self.stack.setCurrentWidget(self.text)
                return
        if ext_of(path) in VIDEO_EXTS and services()["thumbs"].can_preview(path):
            pm = services()["thumbs"].get(path)
            if pm is None:
                self._waiting = path
                self.big.setText(tr("Création de l'aperçu…"))
                self.stack.setCurrentWidget(self.big)
                return
            if not pm.isNull():
                pass  # QPainter, QPixmap importés en tête
                avail = max(160, min(self.stack.width() - 16, 720))
                ratio = pm.height() / max(1, pm.width())
                # largeur totale = image + 2 bandes de pellicule (≈ 11 % de la hauteur chacune)
                w = int(avail / (1 + 0.22 * ratio))
                h = max(60, int(w * ratio))
                canvas = QPixmap(w + 2 * max(5, int(h * 0.11)), h)
                canvas.fill(Qt.transparent)
                p = QPainter(canvas)
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                draw_preview(p, canvas.rect(), pm, True, T["border"])
                p.end()
                self.big.setPixmap(canvas)
                self.stack.setCurrentWidget(self.big)
                return
        self.big.setPixmap(icon_for(path, False).pixmap(112, 112))
        self.stack.setCurrentWidget(self.big)
