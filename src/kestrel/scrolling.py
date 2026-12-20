"""Kestrel — smooth scrolling for item views, and its diagnostics."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QColor

from .i18n import tr
from .palette import T


# --------------------------------------------------------------------------
# Défilement fluide (molette) : animation de la barre de défilement
# --------------------------------------------------------------------------
SCROLL_DEBUG = {"on": False, "hook": None}   # diagnostic de cadence (Ctrl+Shift+F12)
# réglages du défilement : pixels par cran de molette, raideur du ressort (plus bas = plus doux,
# vitesse de pointe plus faible donc moins de flou), animation activée
SCROLL = {"step": 120, "omega": 24.0, "smooth": True}
SCROLL_SPEEDS = {"slow": 72, "normal": 120, "fast": 180}
SCROLL_ANIMS = {"short": 34.0, "normal": 24.0, "long": 15.0}


class SmoothScroller(QObject):
    """Smooth mouse-wheel scrolling.

    - opaque background + small offsets: Qt shifts the already-drawn image and only repaints the
      newly exposed strip (QTreeView repaints everything if an offset exceeds its row count);
    - critically damped spring motion, with continuous velocity from one notch to the next;
    - frame rate: precise timer at TWICE the refresh rate of the screen the window is on
      (re-read at each gesture). The compositor takes the most recent frame at each refresh,
      so the displayed position is always up to date, regardless of phase.
      (QWindow.requestUpdate() is not used: under Wayland it repaints the whole window
      on every frame.)
    - touchpads are followed directly.
    """

    def __init__(self, area):
        super().__init__(area)
        from PySide6.QtCore import QElapsedTimer, QTimer
        self.area = area
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._tick)
        self.state = {}            # barre -> [position, vitesse, cible]
        self._last = 0
        self._phase0 = 0
        self._period = 1e9 / 120   # ns entre deux calculs
        self._stats = []
        self.hz, self.mult, self._late, self._deadline = 60.0, 2, 0.0, None
        self._blit = None
        try:
            from PySide6.QtWidgets import QAbstractItemView
            if isinstance(area, QAbstractItemView):
                area.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
                area.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        except Exception:  # noqa: BLE001
            pass
        vp = area.viewport()
        vp.setAutoFillBackground(True)
        vp.installEventFilter(self)
        self._guard = False
        for b in (area.verticalScrollBar(), area.horizontalScrollBar()):
            b.actionTriggered.connect(lambda action, b=b: self._bar_action(b, action))

    def _bar_action(self, bar, action):
        """Handle clicks and drags on the scrollbar: Qt has already computed the new position but not
        applied it yet; cancel it and animate there smoothly."""
        from PySide6.QtWidgets import QAbstractSlider as S
        # Qt transmet l'action comme un entier : PySide6 ne l'égale pas à l'énumération
        action = action.value if hasattr(action, "value") else int(action)
        if self._guard or action == S.SliderNoAction.value:
            return
        pos = bar.sliderPosition()
        if pos == bar.value() and bar not in self.state:
            return
        if action == S.SliderMove.value:
            # poignée tirée : suivi direct. Animer ici ferait sauter la poignée entre la souris
            # et la position animée (setValue replace la poignée à chaque image).
            self.state.pop(bar, None)
            if not self.state:
                self.timer.stop()
            if self._blit is None:
                self._refresh_period()
            self._move(bar, pos)                     # par tranches : décalage rapide de la vue
            return
        elif not SCROLL["smooth"]:
            return
        else:
            # pas ou page : on ajoute au but déjà en cours (clics répétés, gouttière maintenue)
            base = self.state[bar][2] if bar in self.state else float(bar.value())
            target = base + (pos - bar.value())
            omega = SCROLL["omega"]
        bar.setSliderPosition(bar.value())          # annule le saut immédiat
        self._animate_to(bar, target, omega)

    def _animate_to(self, bar, target: float, omega: float):
        """Set the animation target for a scrollbar and start ticking if idle."""
        idle = not self.state
        st = self.state.get(bar)
        if st is None:
            st = self.state[bar] = [float(bar.value()), 0.0, float(bar.value()), omega]
        st[2] = max(float(bar.minimum()), min(float(bar.maximum()), target))
        st[3] = omega
        if idle:
            self._refresh_period()
            now = self.clock.nsecsElapsed()
            self._last = now
            self._phase0 = now
            self._stats = []
            self._tick()

    def _refresh_period(self):
        """Re-read the screen refresh rate and compute the tick period and fast-scroll step."""
        scr = None
        try:
            w = self.area.window()
            h = w.windowHandle() if w is not None else None
            scr = h.screen() if h is not None else self.area.screen()
        except Exception:  # noqa: BLE001
            pass
        hz = scr.refreshRate() if scr is not None else 60.0
        if not hz or hz < 30:
            hz = 60.0
        self.hz = hz
        # double cadence seulement si la vue est petite (une image coûte peu) ;
        # en plein écran sur un grand écran, une image par rafraîchissement
        vp = self.area.viewport()
        big = vp.width() * vp.height() > 1_600_000
        self.mult = 1 if big else 2
        self._period = 1e9 / min(self.mult * hz, 480.0)
        self._late = 0.0
        self._deadline = None
        # seuil de décalage rapide (calculé une fois par geste, pas à chaque image)
        self._blit = None
        try:
            from PySide6.QtWidgets import QTreeView
            if isinstance(self.area, QTreeView):
                d = self.area.itemDelegateForColumn(0)
                rh = getattr(d, "row_h", 0) or max(1, self.area.sizeHintForRow(0))
                self._blit = max(4, self.area.viewport().height() // rh - 1)
        except Exception:  # noqa: BLE001
            pass
        return hz

    def _bar(self, vertical_wheel: bool):
        """Return the scrollbar a wheel event should drive, or None."""
        vb, hb = self.area.verticalScrollBar(), self.area.horizontalScrollBar()
        if vertical_wheel:
            return vb if vb.maximum() > 0 else (hb if hb.maximum() > 0 else None)
        return hb if hb.maximum() > 0 else None

    def eventFilter(self, obj, ev):
        """Intercept viewport wheel events and turn them into animated or direct scrolling."""
        t = ev.type()
        if t in (ev.Type.Polish, ev.Type.Show, ev.Type.StyleChange):
            obj.setAutoFillBackground(True)   # une feuille de style peut le désactiver
            return False
        if t == ev.Type.Resize:
            self._blit = None
            return False
        if t != ev.Type.Wheel or ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            return False
        pd, ad = ev.pixelDelta(), ev.angleDelta()
        vertical = abs(ad.y()) >= abs(ad.x()) if ad.manhattanLength() else abs(pd.y()) >= abs(pd.x())
        bar = self._bar(vertical)
        if bar is None:
            return False
        delta = ad.y() if vertical else ad.x()
        notch = delta != 0 and abs(delta) % 120 == 0
        if not notch and not pd.isNull():
            d = pd.y() if vertical else pd.x()       # pavé tactile : suivi direct
            self.state.pop(bar, None)
            if self._blit is None:
                self._refresh_period()
            self._move(bar, max(bar.minimum(), min(bar.maximum(), bar.value() - d)))
            return True
        if not delta:
            return False
        st = self.state.get(bar)
        base = st[2] if st is not None else float(bar.value())
        target = base - delta / 120 * SCROLL["step"]
        if not SCROLL["smooth"]:
            self.state.pop(bar, None)
            if self._blit is None:
                self._refresh_period()
            self._move(bar, int(max(bar.minimum(), min(bar.maximum(), round(target)))))
            return True
        self._animate_to(bar, target, SCROLL["omega"])
        return True

    def _tick(self):
        """Advance the animation one frame and schedule the next timer deadline."""
        t_start = self.clock.nsecsElapsed()
        if self._deadline is not None:
            # retard moyen de l'horloge : s'il grandit, l'interface ne suit pas la double cadence
            self._late = 0.8 * self._late + 0.2 * max(0.0, t_start - self._deadline)
            if self.mult == 2 and self._late > 0.25 * (1e9 / self.hz):
                self.mult = 1
                self._period = 1e9 / self.hz
                self._phase0 = t_start
        # l'animation avance par pas exacts de la cadence : l'arrondi du minuteur à la
        # milliseconde (5 ou 6 ms à 180 Hz) ne rend plus les pas inégaux d'une image à l'autre
        k = max(0, round((t_start - self._phase0) / self._period))
        self._frame(self._phase0 + k * self._period)
        if SCROLL_DEBUG["on"]:
            self._stats.append((t_start, self.clock.nsecsElapsed() - t_start))
        if not self.state:
            self._deadline = None
            if SCROLL_DEBUG["on"] and SCROLL_DEBUG["hook"] and len(self._stats) > 3:
                QTimer.singleShot(0, self._report)
            return
        now = self.clock.nsecsElapsed()
        k = int((now - self._phase0) / self._period) + 1
        nxt = self._phase0 + k * self._period
        if nxt - now < self._period * 0.5:       # en retard : échéance suivante
            nxt += self._period
        ms = max(1, int(round((nxt - now) / 1e6)))
        self._deadline = now + ms * 1e6
        self.timer.start(ms)

    def _report(self):
        """Send scrolling cadence statistics to the debug hook."""
        st = self._stats
        span = (st[-1][0] - st[0][0]) / 1e9
        fps = (len(st) - 1) / span if span > 0 else 0
        gaps = [(b[0] - a[0]) / 1e6 for a, b in zip(st, st[1:])]
        costs = [c / 1e6 for _, c in st]
        msg = tr("Défilement : {fps} i/s · calcul moyen {avg} ms, max {cmax} ms · intervalle max {gmax} ms · "
                 "cadence ×{mult} · écran {hz} Hz · vue {w}×{h}",
                 fps=f"{fps:.0f}", avg=f"{sum(costs) / len(costs):.1f}", cmax=f"{max(costs):.1f}",
                 gmax=f"{max(gaps):.1f}", mult=self.mult, hz=f"{self.hz:.0f}",
                 w=self.area.viewport().width(), h=self.area.viewport().height())
        SCROLL_DEBUG["hook"](msg)

    def _move(self, bar, target: int):
        """Set a scrollbar value in steps small enough for Qt to scroll by blitting."""
        lim = self._blit or (1 << 30)
        cur = bar.value()
        self._guard = True
        try:
            while abs(target - cur) > lim:
                cur += lim if target > cur else -lim
                bar.setValue(cur)
            bar.setValue(target)
        finally:
            self._guard = False

    def _frame(self, now=None):
        """Integrate the spring motion up to time now and apply the new positions."""
        if not self.state:
            return
        if now is None:
            now = self.clock.nsecsElapsed()
        dt = min(0.05, max(0.0, (now - self._last) / 1e9))
        self._last = max(self._last, now)
        for bar, st in list(self.state.items()):
            x, v, target, w = st
            n = max(1, int(dt / 0.0005))
            h = dt / n
            for _ in range(n):
                a = w * w * (target - x) - 2 * w * v
                v += a * h
                x += v * h
            st[0], st[1] = x, v
            iv = int(round(x))
            if iv != bar.value():
                self._move(bar, iv)
            done = abs(target - x) < 0.8 and abs(v) < 40
            if done or (iv <= bar.minimum() and v < 0) or (iv >= bar.maximum() and v > 0):
                self._move(bar, int(round(target)) if done else iv)
                del self.state[bar]
        if not self.state:
            self.timer.stop()


def smooth(area, bg: str | None = None):
    """Enable smooth scrolling on a scroll area (view, list, editor…).
    bg: theme color key for the background (default "base")."""
    if getattr(area, "_smooth", None) is None:
        area._smooth = SmoothScroller(area)
    if bg:
        from PySide6.QtGui import QPalette
        vp = area.viewport()
        pal = vp.palette()
        for role in (QPalette.Base, QPalette.Window):
            pal.setColor(role, QColor(T[bg]))
        vp.setPalette(pal)
    return area
