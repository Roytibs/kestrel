"""Kestrel — the transfer window of copies, moves, trash and delete: current file, progress,
amount done, speed, time left, file count and a small speed graph, with Pause and Cancel.

It is created hidden and shows itself only if the operation lasts more than 0.4 s, so quick
operations never flash a window (``finish()`` stops that timer: QProgressDialog's did not stop
when closed, and a quick copy left it open at 100 %).
"""
from __future__ import annotations

import time
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from .core import human_size
from .i18n import LANG, tr, tr_n
from .look import T, ui_icon

SHOW_AFTER_MS = 400
SPEED_WINDOW = 2.0      # seconds of samples the speed is averaged over
GRAPH_POINTS = 90       # speed samples kept for the graph (~ the last 9 s at 10 per second)


def _duration(s: float) -> str:
    """Rough French duration: "8 s", "2 min 05 s", "1 h 12 min"."""
    s = int(s + 0.5)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {s // 60 % 60:02d} min"


def _count(n: int) -> str:
    s = f"{n:,}"
    return s.replace(",", " ") if LANG == "fr" else s


class SpeedGraph(QWidget):
    """Area chart of the recent transfer speed, scaled to its peak."""

    def __init__(self):
        super().__init__()
        self.values: deque[float] = deque(maxlen=GRAPH_POINTS)
        self.setFixedHeight(46)

    def add(self, v: float):
        self.values.append(v)
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(T["border"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 6, 6)
        if len(self.values) < 2:
            return
        peak = (max(self.values) or 1.0) * 1.2   # headroom above the highest point
        inner = r.adjusted(2, 6, -2, -2)
        step = inner.width() / (GRAPH_POINTS - 1)
        x0 = inner.right() - step * (len(self.values) - 1)
        pts = [QPointF(x0 + i * step, inner.bottom() - inner.height() * v / peak)
               for i, v in enumerate(self.values)]
        line = QPainterPath(pts[0])
        for q in pts[1:]:
            line.lineTo(q)
        area = QPainterPath(line)
        area.lineTo(pts[-1].x(), inner.bottom())
        area.lineTo(pts[0].x(), inner.bottom())
        area.closeSubpath()
        fill = QColor(T["acc"])
        fill.setAlpha(55)
        p.fillPath(area, fill)
        p.setPen(QPen(QColor(T["acc"]), 1.5))
        p.drawPath(line)


class FileOpDialog(QDialog):
    """Transfer window fed by FileOpWorker.stats; emits cancelRequested / pauseToggled."""
    cancelRequested = Signal()
    pauseToggled = Signal(bool)

    def __init__(self, parent, title: str, heading: str, by_bytes: bool):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("fileop")
        self.setMinimumWidth(460)
        self.by_bytes = by_bytes
        self._samples: deque[tuple[float, int]] = deque()
        self._paused = False
        self._finished = False

        self.heading = QLabel(heading)
        self.heading.setObjectName("fileopHeading")
        self.heading.setWordWrap(True)
        self.percent = QLabel(tr("{pct} %", pct=0))
        self.percent.setObjectName("fileopPercent")
        self.percent.setAlignment(Qt.AlignRight | Qt.AlignTop)
        self._title = title
        self.current = QLabel(tr("Préparation…"))
        self.current.setObjectName("fileopCurrent")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.amount = QLabel()
        self.speed = QLabel()
        self.speed.setObjectName("fileopSpeed")
        self.speed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.files = QLabel()
        self.files.setObjectName("fileopDim")
        self.left = QLabel()
        self.left.setObjectName("fileopDim")
        self.left.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.graph = SpeedGraph()
        self.graph.setVisible(by_bytes)
        self.b_pause = QPushButton(ui_icon("pause"), tr("Pause"))
        self.b_pause.clicked.connect(self._toggle_pause)
        self.b_cancel = QPushButton(ui_icon("close"), tr("Annuler"))
        self.b_cancel.clicked.connect(self._cancel)
        for b in (self.b_pause, self.b_cancel):
            b.setAutoDefault(False)   # Enter must not pause or cancel by surprise

        row1 = QHBoxLayout()
        row1.addWidget(self.amount, 1)
        row1.addWidget(self.speed)
        row2 = QHBoxLayout()
        row2.addWidget(self.files, 1)
        row2.addWidget(self.left)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.b_pause)
        buttons.addWidget(self.b_cancel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(self.heading, 1)
        top.addWidget(self.percent)
        lay.addLayout(top)
        lay.addWidget(self.current)
        lay.addSpacing(4)
        lay.addWidget(self.bar)
        lay.addLayout(row1)
        lay.addLayout(row2)
        lay.addSpacing(4)
        lay.addWidget(self.graph)
        lay.addSpacing(6)
        lay.addLayout(buttons)

        self._show_timer = QTimer(self)
        self._show_timer.setSingleShot(True)
        self._show_timer.timeout.connect(self._show_now)
        self._show_timer.start(SHOW_AFTER_MS)

    def _show_now(self):
        if not self._finished:
            self.show()

    # ----- from the worker
    def update_stats(self, st):
        """Take a (bytes done, bytes total, files done, files total, name) sample."""
        done, total, fdone, ftotal, name = st
        now = time.monotonic()
        if name:
            elided = self.current.fontMetrics().elidedText(name, Qt.ElideMiddle, max(200, self.current.width()))
            self.current.setText(elided)
            self.current.setToolTip(name)
        if self.by_bytes and total:
            self.bar.setValue(int(1000 * done / total))
            self.amount.setText(tr("{done} sur {total}", done=human_size(done), total=human_size(total)))
        elif ftotal:
            self.bar.setValue(int(1000 * fdone / ftotal))
            self.amount.setText(tr_n(ftotal, "{done} sur {total} élément", "{done} sur {total} éléments",
                                     done=_count(fdone), total=_count(ftotal)))
        pct = self.bar.value() // 10
        pct_text = tr("{pct} %", pct=pct)
        if self.percent.text() != pct_text:
            self.percent.setText(pct_text)
            self.setWindowTitle(f"{pct_text} — {self._title}")   # also seen in the taskbar
        if self.by_bytes and ftotal:
            self.files.setText(tr("Fichier {i} sur {total}", i=_count(min(fdone + 1, ftotal)), total=_count(ftotal))
                               if fdone < ftotal else tr_n(ftotal, "{count} fichier", "{count} fichiers",
                                                          count=_count(ftotal)))
        if self._paused:
            self._samples.clear()
            return
        unit = done if self.by_bytes else fdone
        self._samples.append((now, unit))
        while len(self._samples) > 2 and now - self._samples[0][0] > SPEED_WINDOW:
            self._samples.popleft()
        t0, u0 = self._samples[0]
        rate = (unit - u0) / (now - t0) if now - t0 > 0.25 else None
        if rate is None:
            return
        remaining = ((total - done) if self.by_bytes else (ftotal - fdone))
        if self.by_bytes:
            self.speed.setText(f"{human_size(int(rate))}/s")
            self.graph.add(rate)
        else:
            self.speed.setText(tr_n(round(rate), "{rate} élément/s", "{rate} éléments/s", rate=_count(round(rate))))
        self.left.setText(tr("Reste environ {time}", time=_duration(remaining / rate)) if rate > 0 and remaining > 0 else "")

    def finish(self):
        """The operation ended: never show, close and go away."""
        self._finished = True
        self._show_timer.stop()
        self.hide()
        self.deleteLater()

    # ----- buttons
    def _toggle_pause(self):
        self._paused = not self._paused
        self.b_pause.setText(tr("Reprendre") if self._paused else tr("Pause"))
        self.b_pause.setIcon(ui_icon("play" if self._paused else "pause"))
        if self._paused:
            self.speed.setText(tr("En pause"))
            self.left.setText("")
        self.pauseToggled.emit(self._paused)

    def _cancel(self):
        self.b_cancel.setEnabled(False)
        self.b_pause.setEnabled(False)
        self.current.setText(tr("Annulation…"))
        self.cancelRequested.emit()

    def reject(self):
        """Escape or the window's close button cancel the operation."""
        if not self._finished:
            self._cancel()
