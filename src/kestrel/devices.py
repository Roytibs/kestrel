"""Storage devices: listing (lsblk), mounting, ejecting (udisksctl / gio), formatting (UDisks2)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QVBoxLayout)

from .core import human_size, clean_env
from .i18n import tr

SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/efi", "/home", "/usr", "/var", "/opt", "/srv", "/nix", "/gnu",
                 "/root", "/tmp", "[SWAP]"}
HIDDEN_PARTTYPES = {
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",  # EFI
    "e3c9e316-0b5c-4db8-817d-f92df00215ae",  # Microsoft réservé
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac",  # récupération Windows
    "21686148-6449-6e6f-744e-656564454649",  # BIOS boot
    "0xef", "0x27",
}
SKIP_FS = {"swap", "LVM2_member", "crypto_LUKS", "linux_raid_member", "zfs_member", "squashfs", "iso9660_hidden"}


def _which(name: str) -> str | None:
    """Locate an executable on PATH or in the standard system bin directories."""
    return shutil.which(name) or next((os.path.join(d, name) for d in ("/usr/bin", "/usr/sbin", "/sbin", "/bin")
                                       if os.access(os.path.join(d, name), os.X_OK)), None)


class Device:
    """A volume with a filesystem, built from an lsblk JSON node and its parent disk."""
    def __init__(self, d: dict, disk: dict):
        self.path = d.get("path") or "/dev/" + d.get("kname", d.get("name", ""))
        self.kname = d.get("kname") or os.path.basename(self.path)
        self.label = d.get("label") or ""
        self.fstype = d.get("fstype") or ""
        self.size = int(d.get("size") or 0)
        mps = d.get("mountpoints")
        if mps is None:
            mps = [d.get("mountpoint")]
        self.mountpoints = [m for m in mps if m]
        self.uuid = d.get("uuid") or ""
        self.parttype = (d.get("parttype") or "").lower()
        self.disk = disk.get("path") or "/dev/" + disk.get("kname", disk.get("name", ""))
        self.model = (disk.get("model") or "").strip()
        tran = disk.get("tran") or ""
        self.removable = bool(_b(disk.get("rm")) or _b(disk.get("hotplug")) or _b(d.get("rm")) or tran in ("usb", "mmc")
                              or self.kname.startswith("mmcblk"))
        self.optical = (disk.get("type") == "rom")

    @property
    def mountpoint(self) -> str:
        """Return the first mount point, or an empty string if not mounted."""
        return self.mountpoints[0] if self.mountpoints else ""

    @property
    def system(self) -> bool:
        """Return True if the volume is mounted on a system location."""
        return any(m in SYSTEM_MOUNTS for m in self.mountpoints)

    @property
    def key(self) -> str:
        """Return a stable identifier (UUID, else device path)."""
        return self.uuid or self.path

    def display_name(self) -> str:
        """Return the label, or a size-based name as a fallback."""
        if self.label:
            return self.label
        return tr("Volume de {size}", size=human_size(self.size)) if self.size else os.path.basename(self.path)

    def __repr__(self):
        return f"<Device {self.path} {self.fstype} {self.label!r} {self.mountpoints} rm={self.removable}>"


def _b(v) -> bool:
    """Interpret an lsblk boolean field (bool, int or string)."""
    return v in (True, 1, "1", "true")


LSBLK_COLS = "NAME,KNAME,PATH,LABEL,FSTYPE,SIZE,MOUNTPOINTS,RM,HOTPLUG,TYPE,TRAN,MODEL,PARTTYPE,UUID"  # i18n: no
_early = None   # (process, start time): lsblk started at launch, see prefetch()


def prefetch():
    """Start lsblk now, at launch, so the sidebar's first listing finds it done (~5 ms)."""
    global _early
    exe = _which("lsblk")
    if exe:
        try:
            _early = (subprocess.Popen([exe, "-J", "-b", "-o", LSBLK_COLS], stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True), time.monotonic())
        except OSError:
            _early = None


def _lsblk() -> dict:
    """Run ``lsblk -J`` and return its parsed JSON (retrying with MOUNTPOINT for old versions)."""
    global _early
    if _early is not None:
        proc, started = _early
        _early = None
        try:
            out, _ = proc.communicate(timeout=4)
            if proc.returncode == 0 and time.monotonic() - started < 3:   # still current
                return json.loads(out)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            proc.kill()
    exe = _which("lsblk")
    if not exe:
        return {}
    cols = LSBLK_COLS
    for c in (cols, cols.replace("MOUNTPOINTS", "MOUNTPOINT")):
        try:
            out = subprocess.run([exe, "-J", "-b", "-o", c], capture_output=True, timeout=4, text=True)
        except (OSError, subprocess.TimeoutExpired):
            return {}
        if out.returncode == 0:
            try:
                return json.loads(out.stdout)
            except ValueError:
                return {}
    return {}


def list_devices(data: dict | None = None) -> list[Device]:
    """Usable volumes (with a filesystem), excluding technical partitions and virtual devices."""
    data = _lsblk() if data is None else data
    out: list[Device] = []

    def visit(node, disk):
        kind = node.get("type")
        name = node.get("kname") or node.get("name") or ""
        if kind == "loop" or name.startswith(("zram", "ram", "loop")):
            return
        if kind in ("disk", "rom"):
            disk = node
        fs = node.get("fstype") or ""
        dev = Device(node, disk)
        if fs and fs not in SKIP_FS and not (dev.parttype in HIDDEN_PARTTYPES and not dev.mountpoints):
            out.append(dev)
        for ch in node.get("children") or []:
            visit(ch, disk)
    for n in data.get("blockdevices") or []:
        visit(n, n)
    return out


def device_for_mount(mp: str, devices: list[Device]) -> Device | None:
    """Return the device mounted at mp, if any."""
    for d in devices:
        if mp in d.mountpoints:
            return d
    return None


def partitions_of(disk: str, devices: list[Device]) -> list[Device]:
    """Return the listed volumes that belong to the given disk."""
    return [d for d in devices if d.disk == disk]


# --------------------------------------------------------------------------
# Commandes (asynchrones)
# --------------------------------------------------------------------------
def _env() -> QProcessEnvironment:
    """Build a QProcessEnvironment from the cleaned environment (see core.clean_env)."""
    env = QProcessEnvironment()
    for k, v in clean_env().items():
        env.insert(k, v)
    return env


class CommandChain(QObject):
    """Run commands one after another; stop at the first error."""
    finished = Signal(bool, str, str)   # ok, message d'erreur, sortie de la dernière commande

    def __init__(self, cmds: list[list[str]], parent=None):
        super().__init__(parent)
        self.cmds = [c for c in cmds if c]
        self.proc = None
        self.out = ""

    def start(self):
        """Start running the chain."""
        self._next()

    def _next(self):
        """Start the next command, or emit success when none remain."""
        if not self.cmds:
            self.finished.emit(True, "", self.out)
            self.deleteLater()
            return
        cmd = self.cmds.pop(0)
        self.proc = QProcess(self)
        self.proc.setProcessEnvironment(_env())
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(self._error)
        self.proc.start(cmd[0], cmd[1:])

    def _error(self, err):
        """Report a command that failed to start."""
        if err == QProcess.FailedToStart:
            self.finished.emit(False, tr("impossible de lancer {program}", program=self.proc.program()), "")
            self.deleteLater()

    def _done(self, code, status):
        """Collect the command output; report failure or continue with the next command."""
        self.out = bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        err = bytes(self.proc.readAllStandardError()).decode(errors="replace").strip()
        if code != 0 or status != QProcess.NormalExit:
            msg = err.splitlines()[-1] if err else f"code {code}"
            self.finished.emit(False, _friendly(msg), self.out)
            self.deleteLater()
            return
        self._next()


def _friendly(msg: str) -> str:
    """Turn a udisks/gio/gdbus error message into a short French message for the user."""
    low = msg.lower()
    if "busy" in low or "occupé" in low:
        return tr("le périphérique est utilisé par une application (fermez les fichiers ouverts dessus)")
    if "not authorized" in low or "notauthorized" in low or "dismissed" in low:
        return tr("autorisation refusée")
    msg = re.sub(r"^Error \w+ [^:]*:\s*", "", msg)
    msg = re.sub(r"GDBus\.Error:[\w.]+:\s*", "", msg)
    return msg


def mount_cmd(dev: Device) -> list[str]:
    """Return the command that mounts dev (udisksctl, else gio)."""
    if _which("udisksctl"):
        return ["udisksctl", "mount", "-b", dev.path]
    if _which("gio"):
        return ["gio", "mount", "-d", dev.path]
    return []


def unmount_cmd(dev: Device) -> list[str]:
    """Return the command that unmounts dev (udisksctl, gio or umount)."""
    if _which("udisksctl"):
        return ["udisksctl", "unmount", "-b", dev.path]
    if _which("gio") and dev.mountpoint:
        return ["gio", "mount", "-u", dev.mountpoint]
    if _which("umount") and dev.mountpoint:
        return ["umount", dev.mountpoint]
    return []


def eject_cmds(dev: Device, devices: list[Device]) -> list[list[str]]:
    """Safely remove: unmount every partition of the disk, then power it off."""
    parts = partitions_of(dev.disk, devices)
    if any(p.system for p in parts):
        # the disk also holds the system (eMMC / SD card): only this volume, never power off
        return [unmount_cmd(dev)] if dev.mountpoints and not dev.system else []
    cmds = [unmount_cmd(p) for p in parts if p.mountpoints]
    if not cmds:
        cmds = [unmount_cmd(dev)] if dev.mountpoints else []
    if dev.removable:
        if dev.optical and _which("eject"):
            cmds.append(["eject", dev.disk])
        elif _which("udisksctl"):
            cmds.append(["udisksctl", "power-off", "-b", dev.disk])
    return cmds


def parse_mounted_path(out: str) -> str:
    """Extract the mount point from udisksctl/gio mount output."""
    m = re.search(r" at (/.+?)\.?\s*$", out.strip())
    return m.group(1) if m else ""


def partition_manager_cmd(dev: Device) -> list[str]:
    """Return the command that opens a partition manager on dev's disk, if one is installed."""
    if _which("partitionmanager"):
        return ["partitionmanager", dev.disk]
    if _which("gnome-disks"):
        return ["gnome-disks", "--block-device", dev.path]
    if _which("gparted"):
        return ["gparted", dev.disk]
    return []


# --------------------------------------------------------------------------
# Formatage (UDisks2 via gdbus)
# --------------------------------------------------------------------------
FS_CHOICES = [  # clé UDisks, libellé, outil requis, longueur max du nom
    ("exfat", tr("exFAT — clés USB et disques, compatible Windows / macOS / Linux"), "mkfs.exfat", 15),
    ("vfat", tr("FAT32 — compatibilité maximale (fichiers de 4 Go maximum)"), "mkfs.fat", 11),
    ("ntfs", tr("NTFS — disques pour Windows"), "mkfs.ntfs", 32),
    ("ext4", tr("ext4 — Linux uniquement"), "mkfs.ext4", 16),
    ("btrfs", tr("Btrfs — Linux uniquement"), "mkfs.btrfs", 255),
]


def available_fs() -> list[tuple]:
    """Return the FS_CHOICES entries whose mkfs tool is installed."""
    out = []
    for key, label, tool, maxlen in FS_CHOICES:
        alt = {"mkfs.fat": ("mkfs.fat", "mkfs.vfat"), "mkfs.exfat": ("mkfs.exfat",)}.get(tool, (tool,))
        if any(_which(t) for t in alt):
            out.append((key, label, tool, maxlen))
    return out


def udisks_object_path(kname: str) -> str:
    """Return the UDisks2 D-Bus object path of a block device."""
    esc = "".join(c if c.isalnum() else f"_{ord(c):02x}" for c in kname)
    return "/org/freedesktop/UDisks2/block_devices/" + esc


def _gvariant_str(s: str) -> str:
    """Quote a string as a GVariant string literal."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def format_cmd(dev: Device, fstype: str, label: str, erase: bool = False) -> list[str]:
    """Build the gdbus call to UDisks2 Block.Format for dev."""
    opts = [f"'label': <{_gvariant_str(label)}>", "'update-partition-type': <true>"]
    if erase:
        opts.append("'erase': <'zero'>")
    return ["gdbus", "call", "--system", "--timeout", "86400", "--dest", "org.freedesktop.UDisks2",
            "--object-path", udisks_object_path(dev.kname), "--method", "org.freedesktop.UDisks2.Block.Format",
            fstype, "{" + ", ".join(opts) + "}"]


def can_format(dev: Device) -> tuple[bool, str]:
    """Return whether dev can be formatted and, if not, the reason."""
    if dev.system:
        return False, tr("ce volume contient le système")
    if dev.optical:
        return False, tr("disque optique")
    if not _which("gdbus"):
        return False, tr("gdbus (GLib) est introuvable")
    if not available_fs():
        return False, tr("aucun outil mkfs n'est installé")
    return True, ""


class FormatDialog(QDialog):
    """Dialog to choose the filesystem and label before formatting a volume, with explicit confirmation."""
    def __init__(self, parent, dev: Device):
        super().__init__(parent)
        self.dev = dev
        self.setWindowTitle(tr("Formater le volume"))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>{dev.display_name()}</b> — {dev.path}"
                      f"{' · ' + dev.model if dev.model else ''} · {human_size(dev.size)}"
                      + (tr(" · actuellement {fstype}", fstype=dev.fstype) if dev.fstype else ""))
        head.setTextFormat(Qt.RichText)
        head.setWordWrap(True)
        lay.addWidget(head)
        form = QFormLayout()
        self.fs = QComboBox()
        self._fs = available_fs()
        for key, label, _tool, _n in self._fs:
            self.fs.addItem(label, key)
        if dev.fstype in [f[0] for f in self._fs]:
            self.fs.setCurrentIndex([f[0] for f in self._fs].index(dev.fstype))
        self.name = QLineEdit(dev.label)
        self.name.setPlaceholderText(tr("Nom du volume"))
        form.addRow(tr("Système de fichiers :"), self.fs)
        form.addRow(tr("Nom :"), self.name)
        lay.addLayout(form)
        self.erase = QCheckBox(tr("Écraser les données avec des zéros (lent, empêche leur récupération)"))
        lay.addWidget(self.erase)
        warn = QLabel(tr("⚠ Toutes les données de ce volume seront définitivement effacées."))
        warn.setStyleSheet("color: #ff6b6b; font-weight: bold;")
        lay.addWidget(warn)
        self.confirm = QCheckBox(tr("Je confirme vouloir effacer « {name} » ({path})", name=dev.display_name(), path=dev.path))
        lay.addWidget(self.confirm)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok = bb.addButton(tr("Formater"), QDialogButtonBox.AcceptRole)
        self.ok.setEnabled(False)
        self.ok.setStyleSheet("QPushButton:enabled { background: #d9363e; color: white; }")
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.confirm.toggled.connect(self.ok.setEnabled)
        self.fs.currentIndexChanged.connect(self._limit)
        self._limit()

    def _limit(self):
        """Apply the label length limit (and uppercase for FAT) of the chosen filesystem."""
        i = self.fs.currentIndex()
        if i < 0:
            return
        key, _l, _t, maxlen = self._fs[i]
        self.name.setMaxLength(maxlen)
        if key == "vfat":
            self.name.setText(self.name.text().upper()[:maxlen])

    def values(self) -> tuple[str, str, bool]:
        """Return (filesystem key, label, erase) as chosen by the user."""
        key = self.fs.currentData()
        label = self.name.text().strip()
        if key == "vfat":
            label = label.upper()
        return key, label, self.erase.isChecked()
