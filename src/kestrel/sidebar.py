"""Kestrel — the sidebar: places, bookmarks, drives, devices and tags."""
from __future__ import annotations

from typing import TYPE_CHECKING

import os

from PySide6.QtCore import (QEvent, QFileSystemWatcher, QStandardPaths, QStorageInfo, Qt, QTimer,
                            Signal)
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QMenu, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .core import HOME, fuzzy_score, human_size, natural_key, open_terminal, pretty_path
from . import look
from .i18n import tr
from . import devices
from .look import T, SidebarDelegate, color_icon, icon_for, smooth, ui_icon
from .widgets import tool_button

if TYPE_CHECKING:
    from .app import MainWindow


def properties_dialog(win, path):
    """The Properties window of path (properties.py loads on first use, not at start)."""
    from .properties import PropertiesDialog
    PropertiesDialog(win, [path]).show()


# --------------------------------------------------------------------------
# Barre latérale
# --------------------------------------------------------------------------

class Sidebar(QWidget):
    """Left sidebar: Recents, Bookmarks, Storage (drives with mount/eject/format) and Places,
    with a filter field; also acts as a title-bar drag area."""
    navigate = Signal(str, bool)  # chemin, nouvel onglet

    def __init__(self, win: "MainWindow"):
        """Build the header, filter and tree, and start polling for mount changes."""
        super().__init__()
        self.win = win
        self.setObjectName("sidebarBox")
        head = QWidget()
        head.setObjectName("sideHeader")
        head.setFixedHeight(38)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(12, 0, 4, 0)
        logo = QLabel()
        logo.setPixmap(QApplication.windowIcon().pixmap(20, 20))
        hl.addWidget(logo)
        hl.addStretch(1)
        self.b_collapse = tool_button("sidebar", tr("Masquer la barre latérale"), size=17, action="sidebar")
        hl.addWidget(self.b_collapse)
        head.installEventFilter(self)
        self.head = head
        self.filter = QLineEdit()
        self.filter.setObjectName("sideFilter")
        self.filter.setPlaceholderText(tr("Filtrer…"))
        self.filter.addAction(ui_icon("search", T["dim"]), QLineEdit.LeadingPosition)
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.tree = QTreeWidget()
        self.tree.setObjectName("sidebar")
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setMouseTracking(True)
        self.tree.setItemDelegate(SidebarDelegate(self.tree))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setFocusPolicy(Qt.NoFocus)
        smooth(self.tree, "side")
        self.tree.itemClicked.connect(self._clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.viewport().installEventFilter(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(head)
        fl = QHBoxLayout()
        fl.setContentsMargins(6, 0, 6, 0)
        fl.addWidget(self.filter)
        lay.addLayout(fl)
        lay.addWidget(self.tree, 1)
        self.setMinimumWidth(180)
        self.show_hidden = False
        self._mount_sig = self._mounts_signature()
        self._mount_timer = QTimer(self)
        self._mount_timer.setInterval(1500)
        self._mount_timer.timeout.connect(self._poll_mounts)
        self._mount_timer.start()

    def _section(self, key, label, icon):
        """Add a collapsible section header item."""
        it = QTreeWidgetItem([label])
        it.setData(0, SidebarDelegate.KIND, "section")
        it.setData(0, SidebarDelegate.PATH, key)
        it.setIcon(0, ui_icon(icon, T["dim"]))
        it.setFlags(Qt.ItemIsEnabled)
        self.tree.addTopLevelItem(it)
        return it

    def _entry(self, parent, label, path, icon, frac=None):
        """Add a place entry under a section (optionally with a usage bar)."""
        it = QTreeWidgetItem([label])
        it.setData(0, SidebarDelegate.KIND, "place")
        it.setData(0, SidebarDelegate.PATH, path)
        it.setToolTip(0, path)
        it.setIcon(0, icon)
        if frac is not None:
            it.setData(0, SidebarDelegate.FRACTION, frac)
        parent.addChild(it)
        return it

    def refresh(self):
        """Rebuild all sections, restoring expanded and hidden state."""
        expanded = self.win.settings.value("sideExpanded", ["bookmarks", "storage", "places"], list) or []
        self.tree.clear()
        rec = self._section("recents", tr("Récents"), "clock")
        self.sec_recent = rec
        self._fill_recents()
        bm = self._section("bookmarks", tr("Favoris"), "bookmark")
        for p in self.win.bookmarks:
            self._entry(bm, os.path.basename(p.rstrip("/")) or p, p, icon_for(p, True))
        stg = self._section("storage", tr("Stockage"), "drive")
        self._fill_storage(stg)
        pl = self._section("places", tr("Emplacements"), "places")
        loc = QStandardPaths.writableLocation
        # display labels only: the folders themselves come from the XDG user dirs
        for label, kind in ((tr("Bureau"), QStandardPaths.DesktopLocation),
                            (tr("Téléchargements"), QStandardPaths.DownloadLocation),
                            (tr("Documents"), QStandardPaths.DocumentsLocation), (tr("Musique"), QStandardPaths.MusicLocation),
                            (tr("Images"), QStandardPaths.PicturesLocation), (tr("Vidéos"), QStandardPaths.MoviesLocation)):
            p = loc(kind)
            if p and p != HOME and os.path.isdir(p):
                self._entry(pl, label, p, icon_for(p, True))
        self._entry(pl, os.path.basename(HOME) or tr("Dossier personnel"), HOME, color_icon("home"))
        from . import trash as _trash
        trash = _trash.home_files()
        if os.path.isdir(trash):
            self._trash_item = self._entry(pl, tr("Corbeille"), trash, look.trash_icon())
            # empty / full icon kept up to date, the other drives' trashes included
            folders = [trash] + _trash.extra_folders(trash)
            if getattr(self, "_trash_watch", None) is None:
                self._trash_watch = QFileSystemWatcher(self)
                self._trash_watch.directoryChanged.connect(self._update_trash_icon)
            missing = [f for f in folders if f not in self._trash_watch.directories()]
            if missing:
                self._trash_watch.addPaths(missing)
        # ordre d'affichage : Récents, Favoris, Stockage, Emplacements
        hidden_secs = set(self.win.settings.value("hiddenSections", [], list) or [])
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            it.setExpanded(it.data(0, SidebarDelegate.PATH) in expanded)
            it.setData(0, Qt.UserRole + 9, it.data(0, SidebarDelegate.PATH) in hidden_secs)
        self._apply_filter(self.filter.text())

    # ----- stockage
    def _fill_storage(self, stg):
        """List the system volume, block devices (mounted or not) and other mounts."""
        D = SidebarDelegate
        self.devices = devices.list_devices()
        hidden = set(self.win.settings.value("hiddenDrives", [], list) or [])
        show_hidden = getattr(self, "show_hidden", False)
        seen = set()

        def add_volume(name, mp, icon, dev=None):
            vol = QStorageInfo(mp)
            total = vol.bytesTotal()
            frac = 1 - vol.bytesAvailable() / total if total else 0
            it = self._entry(stg, name, mp, icon, frac)
            tip = mp + "\n" + tr("{free} libres sur {total}", free=human_size(vol.bytesAvailable()), total=human_size(total))
            if dev is not None:
                tip += f"\n{dev.path} · {dev.fstype}{' · ' + dev.model if dev.model else ''}"
            it.setToolTip(0, tip)
            return it
        root = QStorageInfo.root()
        if root.isValid():
            rdev = devices.device_for_mount("/", self.devices)
            it = add_volume(tr("Système"), "/", color_icon("drive"), rdev)
            if rdev is not None:
                it.setData(0, D.DEVICE, rdev.path)
            seen.add("/")
        # ordre par nom (lsblk suit sda, sdb… qui ne reflète pas les étiquettes) ;
        # espaces ignorés pour que « HDD 2 » passe avant « HDD3 »
        for d in sorted(self.devices, key=lambda d: natural_key("".join(d.display_name().split()))):
            if d.system or (d.key in hidden and not show_hidden):
                continue
            kind = "usb" if d.removable else "hdd"
            if d.mountpoints:
                if d.mountpoint in seen:
                    continue
                seen.add(d.mountpoint)
                it = add_volume(d.display_name(), d.mountpoint, color_icon(kind), d)
                it.setData(0, D.EJECT, d.removable)
            else:
                it = self._entry(stg, d.display_name(), "device:" + d.path, color_icon(kind))
                it.setData(0, D.UNMOUNTED, True)
                it.setToolTip(0, f"{d.path} · {d.fstype} · {human_size(d.size)}"
                                 f"{' · ' + d.model if d.model else ''}\n" + tr("Non monté : cliquer pour l'ouvrir"))
            it.setData(0, D.DEVICE, d.path)
        known = {d.path for d in self.devices}
        # autres volumes montés (partages réseau, montages sans lsblk…)
        for vol in QStorageInfo.mountedVolumes():
            r = vol.rootPath()
            if r in seen or not vol.isValid() or not vol.isReady():
                continue
            if bytes(vol.device()).decode(errors="replace") in known:
                continue
            if not r.startswith(("/media", "/mnt", "/run/media", HOME)):
                continue
            seen.add(r)
            add_volume(vol.displayName() or os.path.basename(r), r,
                       color_icon("usb" if r.startswith(("/run/media", "/media")) else "hdd"))
        # network places (network.py): mounted through kio-fuse when clicked
        from . import network
        for place in network.load(self.win.settings):
            it = self._entry(stg, place["name"], "net:" + place["url"], color_icon("nas"))
            it.setToolTip(0, place["url"] + "\n" + tr("Emplacement réseau : cliquer pour l'ouvrir"))

    def device(self, path: str):
        """Return the device with the given /dev path, or None."""
        return next((d for d in getattr(self, "devices", []) if d.path == path), None)

    def _mounts_signature(self):
        """Return a hash of the mount table and disk UUIDs, to detect changes."""
        try:
            with open("/proc/self/mounts", "rb") as fh:
                m = fh.read()
        except OSError:
            m = b""
        try:
            ids = tuple(sorted(os.listdir("/dev/disk/by-uuid")))
        except OSError:
            ids = ()
        return hash((m, ids))

    def _poll_mounts(self):
        """Refresh the sidebar when mounts or disks changed."""
        sig = self._mounts_signature()
        if sig != self._mount_sig:
            self._mount_sig = sig
            self.refresh()

    def _fill_recents(self):
        """Fill the Recents section with recently visited folders."""
        rec = self.sec_recent
        rec.takeChildren()
        for p in [p for p in self.win.recent_dirs if os.path.isdir(p)][:12]:
            label = os.path.basename(p.rstrip("/")) or p
            if p == HOME:
                label = os.path.basename(HOME) or tr("Dossier personnel")
            it = self._entry(rec, label, p, icon_for(p, True))
            it.setToolTip(0, pretty_path(p))

    def refresh_trash(self):
        """The trash changed (restored, emptied): its icon again."""
        self._update_trash_icon()

    def _update_trash_icon(self, *_):
        """Update the trash icon (empty / full)."""
        it = getattr(self, "_trash_item", None)
        try:
            if it is not None:
                it.setIcon(0, look.trash_icon())
        except RuntimeError:
            pass

    def refresh_recents(self):
        """Update only the “Recents” section (called on every navigation)."""
        if getattr(self, "sec_recent", None) is None:
            return
        self._fill_recents()
        self._apply_filter(self.filter.text())

    def expanded_keys(self):
        """Return the keys of the expanded sections."""
        return [self.tree.topLevelItem(i).data(0, SidebarDelegate.PATH)
                for i in range(self.tree.topLevelItemCount()) if self.tree.topLevelItem(i).isExpanded()]

    def _apply_filter(self, text):
        """Show only entries matching the filter, and honour hidden sections."""
        q = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            sec = self.tree.topLevelItem(i)
            any_vis = False
            for j in range(sec.childCount()):
                ch = sec.child(j)
                vis = not q or fuzzy_score(q, ch.text(0)) >= 0
                ch.setHidden(not vis)
                any_vis |= vis
            sec_hidden = bool(sec.data(0, Qt.UserRole + 9)) and not self.show_hidden
            sec.setHidden((bool(q) and not any_vis) or sec_hidden)
            if q and any_vis:
                sec.setExpanded(True)
        if not q:   # filter cleared: the sections the user had opened or closed, as they were
            keep = self.win.settings.value("sideExpanded", ["bookmarks", "storage", "places"], list) or []
            for i in range(self.tree.topLevelItemCount()):
                sec = self.tree.topLevelItem(i)
                sec.setExpanded(sec.data(0, SidebarDelegate.PATH) in keep)

    def _clicked(self, it, _col):
        """Toggle a section, or navigate to (or mount) the clicked entry."""
        if it.data(0, SidebarDelegate.KIND) == "section":
            it.setExpanded(not it.isExpanded())
            self.win.settings.setValue("sideExpanded", self.expanded_keys())
            return
        p = it.data(0, SidebarDelegate.PATH)
        new_tab = bool(QApplication.keyboardModifiers() & Qt.ControlModifier)
        self.tree.clearSelection()
        if p.startswith("device:"):
            dev = self.device(p[7:])
            if dev is not None:
                self.win.mount_device(dev, lambda mp: self.navigate.emit(mp, new_tab))
            return
        if p.startswith("net:"):
            self.win.open_network(p[4:], new_tab=new_tab)
            return
        self.navigate.emit(p, new_tab)

    def _menu(self, pos):
        """Show the context menu for a section, place or drive."""
        it = self.tree.itemAt(pos)
        m = QMenu(self)
        if it is not None and it.data(0, SidebarDelegate.KIND) == "section":
            key = it.data(0, SidebarDelegate.PATH)
            act = m.addAction(ui_icon("eye-off"), tr("Masquer la section « {name} »", name=it.text(0)))
            act.setCheckable(True)
            act.setChecked(bool(it.data(0, Qt.UserRole + 9)))
            act.toggled.connect(lambda on, k=key: self._hide_section(k, on))
            if key == "storage":
                m.addAction(ui_icon("plus"), tr("Ajouter un NAS ou un partage réseau…"), self.win.add_network_place)
        elif it is not None and (it.data(0, SidebarDelegate.PATH) or "").startswith("net:"):
            p = it.data(0, SidebarDelegate.PATH)
            w = self.win
            url, name = p[4:], it.text(0)
            m.addAction(ui_icon("open"), tr("Ouvrir"), lambda: w.open_network(url))
            m.addAction(ui_icon("tab"), tr("Ouvrir dans un nouvel onglet"), lambda: w.open_network(url, new_tab=True))
            m.addSeparator()
            m.addAction(ui_icon("rename"), tr("Modifier…"), lambda: w.add_network_place(name, url))
            m.addAction(ui_icon("trash"), tr("Retirer de la liste"), lambda: w.remove_network_place(url))
            m.addSeparator()
            m.addAction(ui_icon("plus"), tr("Ajouter un NAS ou un partage réseau…"), w.add_network_place)
        elif it is not None:
            p = it.data(0, SidebarDelegate.PATH)
            dev = self.device(it.data(0, SidebarDelegate.DEVICE) or "")
            mounted = not p.startswith("device:")
            w = self.win
            if dev is not None and not dev.system:
                if mounted:
                    if dev.removable:   # démonter + mettre hors tension : on peut débrancher
                        m.addAction(ui_icon("eject"), tr("Enlever en toute sécurité"), lambda: w.eject_device(dev))
                    else:               # disque interne : il reste branché
                        m.addAction(ui_icon("eject"), tr("Démonter"), lambda: w.unmount_device(dev))
                else:
                    m.addAction(ui_icon("drive"), tr("Monter"), lambda: w.mount_device(dev, None))
                m.addSeparator()
                ok, why = devices.can_format(dev)
                fa = m.addAction(ui_icon("format"), tr("Formater…"), lambda: w.format_device(dev))
                fa.setEnabled(ok)
                if not ok:
                    fa.setText(tr("Formater… ({why})", why=why))
                pm = devices.partition_manager_cmd(dev)
                pa = m.addAction(ui_icon("drive"), tr("Re-formater ou modifier avec le gestionnaire de partitions"),
                                 lambda: w.launch_detached(pm))
                pa.setEnabled(bool(pm))
                if not pm:
                    pa.setText(tr("Gestionnaire de partitions (non installé : partitionmanager)"))
                m.addSeparator()
            from . import trash as _trash
            if _trash.is_trash_view(p):
                ea = m.addAction(ui_icon("trash"), tr("Vider la corbeille"), w.empty_trash)
                ea.setEnabled(not _trash.is_empty())
                m.addSeparator()
            if mounted:
                m.addAction(ui_icon("tab"), tr("Ouvrir dans un nouvel onglet"), lambda: self.navigate.emit(p, True))
                m.addAction(ui_icon("window"), tr("Ouvrir dans une nouvelle fenêtre"), lambda: w.open_in_window(p))
                m.addAction(ui_icon("columns"), tr("Ouvrir dans le panneau scindé"), lambda: w.open_in_split(p))
                m.addAction(ui_icon("terminal"), tr("Ouvrir un terminal ici"), lambda: open_terminal(p))
                if p in w.bookmarks:
                    m.addAction(ui_icon("bookmark"), tr("Retirer des favoris"), lambda: w.toggle_bookmark(p))
                else:
                    m.addAction(ui_icon("bookmark"), tr("Ajouter aux favoris"), lambda: w.toggle_bookmark(p))
                m.addAction(ui_icon("info"), tr("Propriétés"), lambda: properties_dialog(w, p))
            if dev is not None and not dev.system:
                m.addSeparator()
                hidden = list(w.settings.value("hiddenDrives", [], list) or [])
                act = m.addAction(ui_icon("eye-off"), tr("Cacher"))
                act.setCheckable(True)
                act.setChecked(dev.key in hidden)
                act.toggled.connect(lambda on, k=dev.key: self._hide_drive(k, on))
            sec = it.parent()
            if sec is not None and sec.data(0, SidebarDelegate.PATH) == "storage":
                m.addSeparator()
                m.addAction(ui_icon("plus"), tr("Ajouter un NAS ou un partage réseau…"), w.add_network_place)
            if sec is not None:
                act = m.addAction(ui_icon("eye-off"), tr("Masquer la section « {name} »", name=sec.text(0)))
                act.setCheckable(True)
                act.setChecked(bool(sec.data(0, Qt.UserRole + 9)))
                act.toggled.connect(lambda on, k=sec.data(0, SidebarDelegate.PATH): self._hide_section(k, on))
        m.addSeparator()
        sh = m.addAction(ui_icon("eye"), tr("Afficher les éléments cachés"))
        sh.setCheckable(True)
        sh.setChecked(self.show_hidden)
        sh.toggled.connect(self._set_show_hidden)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _hide_drive(self, key, on):
        """Hide or show a drive and persist the choice."""
        hidden = [k for k in (self.win.settings.value("hiddenDrives", [], list) or []) if k != key]
        if on:
            hidden.append(key)
        self.win.settings.setValue("hiddenDrives", hidden)
        self.refresh()

    def _hide_section(self, key, on):
        """Hide or show a section and persist the choice."""
        hidden = [k for k in (self.win.settings.value("hiddenSections", [], list) or []) if k != key]
        if on:
            hidden.append(key)
        self.win.settings.setValue("hiddenSections", hidden)
        self.refresh()

    def _set_show_hidden(self, on):
        """Temporarily show hidden drives and sections."""
        self.show_hidden = on
        self.refresh()

    def _eject_hit(self, pos):
        """Return the item whose eject button is at pos, or None."""
        it = self.tree.itemAt(pos)
        if it is None or not it.data(0, SidebarDelegate.EJECT):
            return None
        if SidebarDelegate.eject_rect(self.tree.visualItemRect(it)).contains(pos):
            return it
        return None

    def eventFilter(self, obj, ev):
        """Handle eject clicks, middle-click to open in a new tab, and window drag on the header."""
        if (obj is self.tree.viewport() and ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                                                          QEvent.MouseButtonDblClick)
                and ev.button() == Qt.LeftButton):
            it = self._eject_hit(ev.position().toPoint())
            if it is not None:
                if ev.type() == QEvent.MouseButtonRelease:
                    dev = self.device(it.data(0, SidebarDelegate.DEVICE) or "")
                    if dev is not None:
                        self.win.eject_device(dev)
                return True
        if obj is self.tree.viewport() and ev.type() == QEvent.MouseButtonRelease and ev.button() == Qt.MiddleButton:
            it = self.tree.itemAt(ev.position().toPoint())
            if it and it.data(0, SidebarDelegate.KIND) == "place":
                path = it.data(0, SidebarDelegate.PATH) or ""
                if path.startswith("device:"):   # not mounted yet: mount, then open the tab
                    dev = self.device(it.data(0, SidebarDelegate.DEVICE) or "")
                    if dev is not None:
                        self.win.mount_device(dev, lambda mp: self.win.active_pane.new_tab(mp, focus=False))
                elif path.startswith("net:"):
                    self.win.open_network(path[4:], new_tab=True)
                else:
                    self.win.active_pane.new_tab(path, focus=False)
            return True
        if obj is self.head and ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self.win.start_move()
            return True
        if obj is self.head and ev.type() == QEvent.MouseButtonDblClick:
            self.win.controls.toggle_max()
            return True
        return super().eventFilter(obj, ev)
