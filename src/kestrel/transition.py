"""Kestrel — animated transitions between view levels (each item morphs to its new place)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtCore import QEasingCurve, QElapsedTimer, QPointF, QRect, QRectF
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion, QBitmap
from PySide6.QtWidgets import QAbstractItemView, QTreeView, QWidget

from . import look
from .i18n import tr


# --------------------------------------------------------------------------
# Boutons de fenêtre (barre de titre intégrée)
# --------------------------------------------------------------------------
class ViewTransition(QWidget):
    """Animated change of view mode (details, list, thumbnails), item by item.

    Before the switch, capture() grabs the folder view and the rectangle of every visible
    item; after it, the same is done for the new view. Each item present in both is then cut
    out of the two grabs and flies from its old rectangle to its new one, growing or shrinking
    as it goes, its old look dissolving into the new. Everything else (headers, columns, items
    that only one layout shows) cross-fades in the background. The overlay is opaque and covers
    only the view, so the real view underneath is not repainted during the animation."""
    DURATION = 300
    MAX_ITEMS = 600
    XFADE = (0.3, 0.7)   # part of the animation (eased time) where items swap old look for new

    def __init__(self, parent: QWidget):
        """Create the hidden, mouse-transparent overlay."""
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.NoFocus)
        self.hide()
        self._t = 1.0
        self._bg_old = self._bg_new = None
        self._items = []
        self._rows = []
        # Frame clock, like SmoothScroller: a precise timer at the refresh rate of the window's
        # screen, and the animation advanced by exact multiples of the refresh period (Qt's
        # animation timer runs at a coarse ~60 Hz, which judders on a 120-240 Hz screen).
        self._ease = QEasingCurve(QEasingCurve.InOutCubic)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._t0 = None
        self._period = 1e9 / 60
        self._refresh = 1e9 / 60
        self._cost = 0.0    # typical time to paint and show a frame (ns), median of _costs
        self._costs = []

    @classmethod
    def capture(cls, stack: QWidget, view: QAbstractItemView, key_of):
        """Grab stack and return (pixmap, {key_of(index): rect in stack coordinates}) for the
        visible items (key_of gives a stable key, the path, so items match across layouts)."""
        pm = stack.grab()
        vp = view.viewport()
        off = vp.mapTo(stack, QPoint(0, 0))
        area = vp.rect()
        model, root = view.model(), view.rootIndex()
        rects = {}
        seen = False
        tree = isinstance(view, QTreeView)
        name_delegate = view.itemDelegateForColumn(0) if tree else None
        indent = getattr(name_delegate, "indent", None)
        for row in range(model.rowCount(root)):
            idx = model.index(row, 0, root)
            r = view.visualRect(idx)
            if r.isValid() and r.intersects(area):
                if tree:
                    # the row's content (checkbox, icon, name), after the tree arrow and indentation:
                    # entering the tree view slides it right while the arrows fade in behind
                    if indent is not None:
                        r = r.adjusted(indent(idx), 0, 0, 0)
                    rects[key_of(idx)] = r.translated(off)
                else:
                    rects[key_of(idx)] = r.intersected(area).translated(off)
                seen = True
                if len(rects) >= cls.MAX_ITEMS:
                    break
            elif seen and isinstance(view, QTreeView):
                break   # rows are stacked: past the last visible one
        return pm, rects

    @staticmethod
    def _crop(pm: QPixmap, r: QRect) -> QPixmap:
        """Cut r (logical coordinates) out of pm, honouring its device pixel ratio."""
        d = pm.devicePixelRatio()
        sub = pm.copy(QRect(round(r.x() * d), round(r.y() * d), round(r.width() * d), round(r.height() * d)))
        sub.setDevicePixelRatio(d)
        return sub

    def start(self, old, new, base: QColor):
        """Animate from capture old to capture new (both from capture())."""
        self._timer.stop()
        (pm_old, rects_old), (pm_new, rects_new) = old, new
        common = [row for row in rects_old if row in rects_new]
        self._items = [(QRectF(rects_old[r]), QRectF(rects_new[r]),
                        self._trim(self._crop(pm_old, rects_old[r]), base),
                        self._trim(self._crop(pm_new, rects_new[r]), base)) for r in common]
        self._rows = common
        # backgrounds: the grabs with the flying items blanked out
        self._bg_old, self._bg_new = QPixmap(pm_old), QPixmap(pm_new)
        for pm, rects in ((self._bg_old, rects_old), (self._bg_new, rects_new)):
            p = QPainter(pm)
            for r in common:
                p.fillRect(rects[r], base)
            p.end()
        self._base = base
        self._t = 0.0
        stack = self.parentWidget().stack
        self.setGeometry(stack.geometry())
        self.raise_()
        self.show()
        # the real view is hidden under the overlay: freeze its painting meanwhile (a thumbnail
        # arriving would repaint it, and the overlay over it, off the frame cadence)
        stack.setUpdatesEnabled(False)
        scr = self.screen()
        hz = scr.refreshRate() if scr is not None else 60.0
        self._refresh = 1e9 / (hz if hz >= 30 else 60.0)
        self._period = self._refresh
        self._period = self._cadence(self._refresh, self._cost)
        self._t0 = None    # the clock starts at the first frame actually shown
        self._frames = []  # (time, cost) of each frame, for the diagnostic (Ctrl+Shift+F12)
        self._timer.start(0)

    def is_running(self) -> bool:
        """True while a transition is on screen."""
        return self.isVisible() and self._bg_old is not None

    def _cadence(self, refresh: float, cost: float) -> float:
        """Frame period: the screen's refresh period, or a multiple of it when a frame takes
        too long to paint (every 2nd refresh at 180 Hz = 90 steady frames per second looks
        smoother than 180 Hz with irregularly dropped frames). Hysteresis keeps it from
        flipping between two cadences."""
        n = max(1, round(self._period / refresh)) if refresh else 1
        while n < 3 and cost > 0.85 * n * refresh:
            n += 1
        while n > 1 and cost < 0.5 * (n - 1) * refresh:
            n -= 1
        return n * refresh

    def _tick(self):
        """Advance to the current frame of the refresh cadence and schedule the next one."""
        now = self._clock.nsecsElapsed()
        if self._t0 is None:
            self._t0 = now
        k = max(0, round((now - self._t0) / self._period))
        progress = min(1.0, k * self._period / (self.DURATION * 1e6))
        if progress >= 1.0:
            self._report()
            self._done()
            return
        self._t = self._ease.valueForProgress(progress)
        self.repaint()    # now, so the frame is timed (painting and flushing to the screen)
        dt = self._clock.nsecsElapsed() - now
        self._frames.append((now, dt))
        if k > 0:   # the first frame also pays for warming up: not representative
            # median of the last frames: one slow frame (another app, the compositor) must
            # not slow the whole animation down
            self._costs = (self._costs + [dt])[-7:]
            self._cost = sorted(self._costs)[len(self._costs) // 2]
        # within one animation the cadence may only slow down: switching back and forth is
        # exactly the irregular pacing this avoids
        period = max(self._period, self._cadence(self._refresh, self._cost))
        if period != self._period:   # switch cadence keeping the current time
            self._t0 = now - progress * self.DURATION * 1e6
            self._period = period
            k = int((now - self._t0) / period)
        now = self._clock.nsecsElapsed()      # after painting
        nxt = self._t0 + (int((now - self._t0) / self._period) + 1) * self._period
        if nxt - now < 1e6:    # under the timer's 1 ms resolution: take the following slot
            nxt += self._period
        self._timer.start(max(1, int(round((nxt - now) / 1e6))))

    def _report(self):
        """With the scroll diagnostic on (Ctrl+Shift+F12), show this animation's frame pacing."""
        fr = self._frames
        if not look.SCROLL_DEBUG["on"] or not look.SCROLL_DEBUG["hook"] or len(fr) < 4:
            return
        gaps = [(b[0] - a[0]) / 1e6 for a, b in zip(fr[1:], fr[2:])]
        costs = [c / 1e6 for _, c in fr[1:]]
        fps = 1000 * len(gaps) / sum(gaps) if sum(gaps) else 0
        look.SCROLL_DEBUG["hook"](
            tr("Animation : {fps} i/s · cadence ÷{div} · écran {hz} Hz · intervalle {gmin}–{gmax} ms · "
               "image {frame} ms (max {fmax}) · {items} éléments",
               fps=f"{fps:.0f}", div=round(self._period / self._refresh), hz=f"{1e9 / self._refresh:.0f}",
               gmin=f"{min(gaps):.1f}", gmax=f"{max(gaps):.1f}", frame=f"{sorted(costs)[len(costs) // 2]:.1f}",
               fmax=f"{max(costs):.1f}", items=len(self._items)))

    def seek(self, progress: float):
        """Show the frame at progress (0-1) and stop the clock there (tests, screenshots)."""
        self._timer.stop()
        self._t = self._ease.valueForProgress(max(0.0, min(1.0, progress)))
        self.repaint()

    def _rect_at(self, a: QRectF, b: QRectF) -> QRectF:
        """Interpolated rectangle of an item at the current time."""
        t = self._t
        return QRectF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t,
                      a.width() + (b.width() - a.width()) * t, a.height() + (b.height() - a.height()) * t)

    def current_capture(self):
        """While animating, a capture of what is on screen (to chain a new transition
        smoothly, e.g. Ctrl+wheel steps in quick succession); None otherwise."""
        if not self.is_running():
            return None
        pm = self.grab()
        rects = {row: self._rect_at(a, b).toAlignedRect() for row, (a, b, _o, _n) in zip(self._rows, self._items)}
        self._timer.stop()
        self._done()
        return pm, rects

    def _done(self):
        """Drop the pixmaps once the animation is over."""
        self._timer.stop()
        stack = self.parentWidget().stack
        if not stack.updatesEnabled():
            stack.setUpdatesEnabled(True)
        self.hide()
        self._items = []
        self._bg_old = self._bg_new = None

    @staticmethod
    def _trim(pm: QPixmap, base: QColor):
        """Cut an item image down to its content: (image, its rect inside the item, item size).

        The empty part of an item (most of an icon cell) is the plain background colour, which
        the background layer already shows; skipping it saves most of the scaled drawing."""
        d = pm.devicePixelRatio()
        w, h = pm.width() / d, pm.height() / d
        img = pm.toImage()
        mask = img.createMaskFromColor(base.rgb(), Qt.MaskOutColor)
        box = QRegion(QBitmap.fromImage(mask)).boundingRect()
        if box.isEmpty() or (box.width() >= pm.width() - 2 and box.height() >= pm.height() - 2):
            return pm, QRectF(0, 0, w, h), w, h
        box = box.adjusted(-1, -1, 1, 1).intersected(pm.rect())
        sub = pm.copy(box)
        sub.setDevicePixelRatio(d)
        return sub, QRectF(box.x() / d, box.y() / d, box.width() / d, box.height() / d), w, h

    @staticmethod
    def _draw_fit(p: QPainter, item, rect: QRectF):
        """Draw an item (from _trim) scaled uniformly to fit rect, anchored at its top-left."""
        pm, sub, w, h = item
        if w <= 0 or h <= 0 or pm.isNull():
            return
        if abs(rect.height() - h) < 0.5 and abs(rect.width() - w) < 0.25 * w:
            # same row, just shifted (details <-> tree): natural size, cut to the new width
            p.save()
            p.setClipRect(rect)
            p.drawPixmap(QPointF(rect.x() + sub.x(), rect.y() + sub.y()), pm)
            p.restore()
            return
        k = min(rect.width() / w, rect.height() / h)
        p.drawPixmap(QRectF(rect.x() + sub.x() * k, rect.y() + sub.y() * k, sub.width() * k, sub.height() * k),
                     pm, QRectF(pm.rect()))

    def paintEvent(self, ev):
        """Paint the current frame."""
        self._paint_frame()

    def _paint_frame(self):
        """Draw the background cross-fade, then every item at its interpolated place."""
        if self._bg_old is None:
            return
        t = self._t
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        # the new image is laid over the old one at rising opacity: where both look the same
        # (columns, unchanged rows) nothing flickers, unlike a fade-out + fade-in
        p.drawPixmap(0, 0, self._bg_old)
        p.setOpacity(t)
        p.drawPixmap(0, 0, self._bg_new)
        # Each item shows its old look, then its new one; both are drawn only while they
        # cross-fade, in the middle of the motion. Every item is a scaled, smoothed blit, the
        # costly part of a frame (two per item would halve the frame rate on a HiDPI screen).
        a0, a1 = self.XFADE
        x = min(1.0, max(0.0, (t - a0) / (a1 - a0)))
        if x <= 0.0:
            p.setOpacity(1.0)
            for a, b, pm_old, _pm_new in self._items:
                self._draw_fit(p, pm_old, self._rect_at(a, b))
        elif x >= 1.0:
            p.setOpacity(1.0)
            for a, b, _pm_old, pm_new in self._items:
                self._draw_fit(p, pm_new, self._rect_at(a, b))
        else:
            for a, b, pm_old, pm_new in self._items:
                r = self._rect_at(a, b)
                p.setOpacity(1.0 - x if x > 0.5 else 1.0)    # old fully under the new until halfway
                self._draw_fit(p, pm_old, r)
                p.setOpacity(min(1.0, 2.0 * x))
                self._draw_fit(p, pm_new, r)
