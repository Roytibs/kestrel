"""Kestrel — popups: the "Go to" picker and the command palette."""
from __future__ import annotations

from typing import TYPE_CHECKING

import os
import threading

from PySide6.QtCore import QByteArray, QEvent, QPoint, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QApplication, QFrame, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QVBoxLayout)

from .core import fuzzy_score, natural_key, pretty_path
from .i18n import LANG, tr
from .look import T, ActionDelegate, icon_for, smooth, ui_icon

if TYPE_CHECKING:
    from .app import MainWindow


# --------------------------------------------------------------------------
# Fenêtres surgissantes : « Aller à », palette, menu contextuel
# --------------------------------------------------------------------------
class QuickPicker(QFrame):
    """Base popup with a search field and a result list (used by "Go to").
    Subclasses implement update_items(text), on_choose(data) and on_enter_text(text)."""
    def __init__(self, parent, placeholder: str):
        """Build the search field, list and hint, with a short debounce on typing."""
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("popup")
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.edit = QLineEdit()
        self.edit.setObjectName("popupEdit")
        self.edit.setPlaceholderText(placeholder)
        self.edit.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.setIconSize(QSize(18, 18))
        self.list.setMouseTracking(True)
        smooth(self.list, "card")
        self.list.itemEntered.connect(self.list.setCurrentItem)
        self.hint = QLabel()
        self.hint.setObjectName("popupHint")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        lay.setSpacing(6)
        lay.addWidget(self.edit)
        lay.addWidget(self.list)
        lay.addWidget(self.hint)
        self.edit.textChanged.connect(lambda: self._t.start())
        self.edit.installEventFilter(self)
        self.list.itemClicked.connect(self._choose)
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.setInterval(40)
        self._t.timeout.connect(lambda: self.update_items(self.edit.text()))

    def popup(self):
        """Show the picker centred near the top of the parent window."""
        p = self.parent()
        w = min(760, int(p.width() * 0.6))
        self.resize(w, 460)
        g = p.geometry()
        self.move(g.x() + (g.width() - w) // 2, g.y() + 60)
        self.edit.clear()
        self.update_items("")
        self.show()
        self.edit.setFocus()

    def eventFilter(self, obj, ev):
        """Route arrow keys to the list; Enter chooses, Escape closes."""
        if ev.type() == QEvent.KeyPress:
            k = ev.key()
            if k in (Qt.Key_Down, Qt.Key_Up, Qt.Key_PageDown, Qt.Key_PageUp):
                QApplication.sendEvent(self.list, ev)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self.flush()
                it = self.list.currentItem()
                if it:
                    self._choose(it)
                else:
                    self.on_enter_text(self.edit.text())
                return True
            if k == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)

    def _choose(self, item):
        """Close and pass the chosen item's data to on_choose."""
        data = item.data(Qt.UserRole)
        self.close()
        self.on_choose(data)

    def flush(self):
        """Bring the results up to date with the typed text now (before Enter acts on them)."""
        if self._t.isActive():
            self._t.stop()
            self.update_items(self.edit.text())

    def update_items(self, text): ...
    def on_choose(self, data): ...
    def on_enter_text(self, text): ...



class GoToPicker(QuickPicker):
    """Instant "Go to" popup: searches the file index, completes typed paths,
    and lists recent folders and bookmarks when empty. The index search runs in a thread
    (a short query over 400,000 paths can take ~0.1 s): typing never waits for it, and only
    the answer to the latest text is shown."""
    _found = Signal(int, str, list)
    def __init__(self, win: "MainWindow"):
        """Create the picker and follow the file index progress."""
        super().__init__(win, tr("Aller à… (nom de fichier ou de dossier, ou chemin)"))
        self.win = win
        self._search_gen = 0
        self._searching = ""   # query of the search running in the background, if any
        self._found.connect(self._show_found)
        win.index.progress.connect(self._progress)
        win.index.finished.connect(self._index_done)

    @Slot(int)
    def _index_done(self, n):
        """Refresh results when indexing finishes."""
        self._progress(n)
        if self.isVisible():
            self.update_items(self.edit.text())

    @Slot(int)
    def _progress(self, n):
        """Show the indexed item count and key hints."""
        state = tr("prêt") if self.win.index.ready and not self.win.index.running else tr("indexation…")
        count = f"{n:,}".replace(",", " ") if LANG == "fr" else f"{n:,}"
        self.hint.setText(tr("{n} éléments indexés ({state})   ·   Entrée : ouvrir   ·   Ctrl+Entrée : nouvel onglet",
                             n=count, state=state))

    def flush(self):
        """Also wait for a background search still running for the current text."""
        super().flush()
        if self._searching:
            text, self._searching = self._searching, ""
            self._search_gen += 1
            self._fill(self.win.index.search(text))

    def update_items(self, text):
        """List path completions, recent folders/bookmarks, or index matches for text."""
        text = text.strip()
        self._search_gen += 1
        self._searching = ""
        if text and not text.startswith(("/", "~")):
            gen = self._search_gen
            self._searching = text
            index = self.win.index

            def run():
                rows = index.search(text, stale=lambda: gen != self._search_gen)
                # entries deleted since the index was built are left out (checked here, in the
                # thread: a slow network mount never holds the window)
                rows = [r for r in rows if gen == self._search_gen and os.path.lexists(r[0])]
                try:
                    self._found.emit(gen, text, rows)
                except RuntimeError:   # picker deleted meanwhile
                    pass
            threading.Thread(target=run, daemon=True).start()
            return
        self.list.clear()
        rows: list[tuple[str, bool]] = []
        if text.startswith(("/", "~")):
            p = os.path.expanduser(text)
            base, part = os.path.split(p)
            if os.path.isdir(p):
                rows.append((p, True))
            try:
                for e in sorted(os.scandir(base or "/"), key=lambda e: natural_key(e.name)):
                    if e.name.lower().startswith(part.lower()) and e.path != p:
                        rows.append((e.path, e.is_dir()))
                        if len(rows) > 100:
                            break
            except OSError:
                pass
        elif not text:
            seen = set()
            for p in self.win.recent_dirs + self.win.bookmarks:
                if p not in seen and os.path.isdir(p):
                    seen.add(p)
                    rows.append((p, True))
        self._fill(rows, clear=False)

    @Slot(int, str, list)
    def _show_found(self, gen, text, rows):
        """Show a background search result, if it answers the latest text."""
        if gen == self._search_gen:
            self._searching = ""
            self._fill(rows)

    def _fill(self, rows, clear=True):
        """Show rows of (path, is_dir)."""
        if clear:
            self.list.clear()
        for path, is_dir in rows:
            name = os.path.basename(path.rstrip("/")) or path
            it = QListWidgetItem(icon_for(path, is_dir), f"{name}     {pretty_path(os.path.dirname(path))}")
            # as bytes: a name that is not UTF-8 would not survive a Qt string
            it.setData(Qt.UserRole, QByteArray(os.fsencode(path)))
            it.setToolTip(path)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._progress(len(self.win.index.paths))

    def on_choose(self, path):
        """Go to the chosen path (new tab with Ctrl)."""
        if isinstance(path, (QByteArray, bytes)):
            path = os.fsdecode(bytes(path))
        self.win.go_to(path, bool(QApplication.keyboardModifiers() & Qt.ControlModifier))

    def on_enter_text(self, text):
        """Go to a typed path if it exists."""
        p = os.path.expanduser(text.strip())
        if os.path.exists(p):
            self.win.go_to(p, False)
            self.close()



class ActionPopup(QFrame):
    """Searchable action list with shortcut chips (context menu and palette)."""

    def __init__(self, parent, placeholder=tr("Rechercher une commande…")):
        """Build the search field, action list and submenu hover timers."""
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("popup")
        self.edit = QLineEdit()
        self.edit.setObjectName("popupEdit")
        self.edit.setPlaceholderText(placeholder)
        self.edit.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.edit.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setItemDelegate(ActionDelegate(self.list))
        self.list.setMouseTracking(True)
        smooth(self.list, "card")
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.list.itemEntered.connect(self._entered)
        self.list.itemClicked.connect(self._choose)
        self._sub_timer = QTimer(self)
        self._sub_timer.setSingleShot(True)
        self._sub_timer.setInterval(220)
        self._sub_timer.timeout.connect(self._hover_sub)
        self._sub_item = None
        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(160)
        self._leave_timer.timeout.connect(self._leave_check)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        lay.addWidget(self.edit)
        lay.addWidget(self.list)
        self.edit.textChanged.connect(self._filter)
        self.edit.installEventFilter(self)
        self.sorted_mode = False

    def set_actions(self, actions: list):
        """Set the actions to show (None for separators)."""
        self._actions = list(actions)
        self._populate(self._actions)

    def _populate(self, actions):
        """Fill the list with actions and separators."""
        self.list.clear()
        for a in actions:
            it = QListWidgetItem()
            if a is None:
                it.setFlags(Qt.NoItemFlags)
                it.setData(ActionDelegate.ROLE, None)
            else:
                it.setData(ActionDelegate.ROLE, a)
                it.setText(a.text().replace("&", ""))
                if not a.isEnabled():
                    it.setFlags(Qt.ItemIsEnabled)
            self.list.addItem(it)
        self._select_first()

    def _select_first(self):
        """Make the first selectable row current."""
        for i in range(self.list.count()):
            it = self.list.item(i)
            if not it.isHidden() and it.flags() & Qt.ItemIsSelectable:
                self.list.setCurrentItem(it)
                return

    def _filter(self, text):
        """Show actions matching text, best fuzzy score first."""
        q = text.strip()
        if not q:
            self._populate(self._actions)
            return
        scored = []
        for n, a in enumerate(self._actions):
            if a is None:
                continue
            sc = fuzzy_score(q, a.text().replace("&", ""))
            if sc >= 0:
                scored.append((-sc, n, a))
        scored.sort(key=lambda t: (t[0], t[1]))
        self._populate([a for _, _, a in scored])

    def show_at(self, pos: QPoint, width=320):
        """Show the popup at pos, kept on screen and sized to its content."""
        sync = getattr(self.parent(), "sync_action_states", None)
        if sync is not None:
            sync()   # ticks shown by the switches match the current state
        rows = sum(9 if self.list.item(i).data(ActionDelegate.ROLE) is None else 32 for i in range(self.list.count()))
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        h = min(rows + 64, avail.height() - 40)
        self.resize(width, h)
        x = min(pos.x(), avail.right() - width - 4)
        y = pos.y() if pos.y() + h < avail.bottom() else max(avail.top(), pos.y() - h)
        self.move(x, y)
        self.edit.clear()
        self.show()
        self.edit.setFocus()

    def _menu_mouse(self, menu, gp):
        """Mouse left the submenu: it closes, unless it stays on the row that opened it.
        A short delay leaves time to reach the submenu diagonally."""
        if menu.rect().contains(menu.mapFromGlobal(gp)) or self._on_owner(gp):
            self._leave_timer.stop()
            return
        self._leave_menu = menu
        if not self._leave_timer.isActive():
            self._leave_timer.start()

    def _on_owner(self, gp) -> bool:
        """Tell whether a global position is on the row that owns the open submenu."""
        owner = getattr(self, "_sub_owner", None)
        if owner is None:
            return False
        vp = self.list.viewport()
        return self.list.visualItemRect(owner).contains(vp.mapFromGlobal(gp))

    def _leave_check(self):
        """Close the submenu if the mouse is still outside it after the delay."""
        menu = getattr(self, "_leave_menu", None)
        if menu is None or not menu.isVisible():
            return
        gp = QCursor.pos()
        if menu.rect().contains(menu.mapFromGlobal(gp)) or self._on_owner(gp):
            return
        menu.close()
        self._sub_owner = None
        vp = self.list.viewport()
        lp = vp.mapFromGlobal(gp)
        it = self.list.itemAt(lp) if vp.rect().contains(lp) else None
        if it is not None:
            self._entered(it)

    def _menu_click(self, menu, gp) -> bool:
        """Click outside the submenu: one click is enough (menu row chosen, or everything closed)."""
        if menu.rect().contains(menu.mapFromGlobal(gp)):
            return False
        menu.close()
        self._sub_owner = None
        vp = self.list.viewport()
        lp = vp.mapFromGlobal(gp)
        if vp.rect().contains(lp):
            it = self.list.itemAt(lp)
            if it is not None:
                self._choose(it)
        elif not self.rect().contains(self.mapFromGlobal(gp)):
            self.close()
        return True

    def eventFilter(self, obj, ev):
        """Handle submenu mouse events and keyboard navigation (arrows, Enter, Right, Escape)."""
        if isinstance(obj, QMenu):
            t = ev.type()
            if t == QEvent.MouseMove:
                self._menu_mouse(obj, ev.globalPosition().toPoint())
            elif t == QEvent.MouseButtonPress:
                return self._menu_click(obj, ev.globalPosition().toPoint())
            return False
        if ev.type() == QEvent.KeyPress:
            k = ev.key()
            if k in (Qt.Key_Down, Qt.Key_Up):
                self._step(1 if k == Qt.Key_Down else -1)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                it = self.list.currentItem()
                if it:
                    self._choose(it)
                return True
            if k == Qt.Key_Right and not self.edit.text():
                it = self.list.currentItem()
                a = it.data(ActionDelegate.ROLE) if it else None
                if a is not None and a.menu() is not None:
                    self._open_sub(it)
                    m = a.menu()
                    if m.actions():
                        m.setActiveAction(next((x for x in m.actions() if not x.isSeparator()), None))
                    return True
            if k == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, ev)

    def _step(self, d):
        """Move the current row by d, skipping separators and hidden rows."""
        n = self.list.count()
        i = self.list.currentRow()
        for _ in range(n):
            i = (i + d) % n
            it = self.list.item(i)
            if not it.isHidden() and it.flags() & Qt.ItemIsSelectable:
                self.list.setCurrentItem(it)
                return

    def _entered(self, it):
        """Track the hovered row and arm the submenu timer if it has one."""
        if it.flags() & Qt.ItemIsSelectable:
            self.list.setCurrentItem(it)
        a = it.data(ActionDelegate.ROLE)
        self._sub_item = it if a is not None and a.menu() is not None and a.isEnabled() else None
        if self._sub_item is not None:
            self._sub_timer.start()
        else:
            self._sub_timer.stop()

    def _hover_sub(self):
        """Open the submenu of the row still hovered."""
        if self._sub_item is not None and self.list.currentItem() is self._sub_item:
            self._open_sub(self._sub_item)

    def _open_sub(self, it):
        """Pop up a row's submenu next to it (or on the left if out of screen)."""
        a = it.data(ActionDelegate.ROLE)
        menu = a.menu()
        if menu is None or menu.isVisible():
            return
        r = self.list.visualItemRect(it)
        gp = self.list.viewport().mapToGlobal(QPoint(r.right() - 4, r.top() - 6))
        if not getattr(menu, "_kestrel_hooked", False):
            menu._kestrel_hooked = True
            menu.triggered.connect(lambda _a: self.close())
            # un sous-menu ouvert capte la souris : il surveille lui-même le retour sur la liste
            menu.installEventFilter(self)
        self._sub_owner = it
        scr = QApplication.screenAt(gp) or QApplication.primaryScreen()
        if gp.x() + menu.sizeHint().width() > scr.availableGeometry().right():
            gp = self.list.viewport().mapToGlobal(QPoint(r.left(), r.top())) - QPoint(menu.sizeHint().width(), 6)
        menu.popup(gp)

    def _choose(self, it):
        """Trigger the chosen action, or open its submenu."""
        a = it.data(ActionDelegate.ROLE)
        if a is None or not a.isEnabled():
            return
        if a.menu() is not None:
            self._open_sub(it)
            return
        self.close()
        QTimer.singleShot(0, a.trigger)



class CommandPalette(ActionPopup):
    """Command palette: every window action, searchable by name."""
    def __init__(self, win):
        """Create the palette for a main window."""
        super().__init__(win, tr("Commande…"))
        self.win = win

    def popup(self):
        """Show all actions, sorted by name, centred near the top of the window."""
        acts = sorted(self.win.acts.values(), key=lambda a: a.text().replace("&", "").lower())
        self.set_actions(acts)
        g = self.win.geometry()
        w = min(620, int(g.width() * 0.55))
        self.show_at(QPoint(g.x() + (g.width() - w) // 2, g.y() + 60), w)
        self.resize(w, min(self.height(), 480))
