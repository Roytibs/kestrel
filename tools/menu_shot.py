"""Capture : menu contextuel (sous-menu Compresser) et périphériques dans la barre latérale."""
import os, sys, shutil, json, subprocess
home = "/tmp/menuhome"
shutil.rmtree(home, ignore_errors=True)
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache")
dl = home + "/Téléchargements"
for d in [dl, home + "/.config", home + "/bin", home + "/media/COS_202611", home + "/media/HDD 2"]:
    os.makedirs(d, exist_ok=True)
open(home + "/.config/user-dirs.dirs", "w").write('XDG_DOWNLOAD_DIR="$HOME/Téléchargements"\n')
json.dump({"blockdevices": [
    {"name": "sda", "kname": "sda", "path": "/dev/sda", "type": "disk", "rm": False, "size": 2e12, "children": [
        {"name": "sda1", "kname": "sda1", "path": "/dev/sda1", "type": "part", "fstype": "ext4", "label": "HDD 2",
         "size": 2e12, "mountpoints": [home + "/media/HDD 2"]}]},
    {"name": "sdb", "kname": "sdb", "path": "/dev/sdb", "type": "disk", "rm": True, "tran": "usb", "size": 64e9, "children": [
        {"name": "sdb1", "kname": "sdb1", "path": "/dev/sdb1", "type": "part", "fstype": "exfat", "label": "COS_202611",
         "size": 64e9, "mountpoints": [home + "/media/COS_202611"]}]},
    {"name": "sdc", "kname": "sdc", "path": "/dev/sdc", "type": "disk", "hotplug": True, "tran": "usb", "size": 5e12, "children": [
        {"name": "sdc1", "kname": "sdc1", "path": "/dev/sdc1", "type": "part", "fstype": "ntfs", "label": "DISQUE EXTERNE 5TO",
         "size": 5e12, "mountpoints": [None]}]}]}, open(home + "/lsblk.json", "w"))
open(home + "/bin/lsblk", "w").write(f"#!/bin/sh\ncat '{home}/lsblk.json'\n"); os.chmod(home + "/bin/lsblk", 0o755)
os.environ["PATH"] = home + "/bin:" + os.environ["PATH"]
for i, n in enumerate(["GTA Vice City Quick Save.7z", "Framerate_Vigilante.zip", "Kestrel-1.5.12-x86_64.AppImage",
                       "hd-pack-textures.zip", "mpc-qt-linux-x64-26.07.AppImage", "remastered-hud.7z", "videoplayback.mp4"]):
    with open(os.path.join(dl, n), "wb") as f:
        f.truncate(100_000 * (i + 2) ** 2)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, QSettings, QPoint
app = QApplication(sys.argv)
app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K
from kestrel import look
K.apply_theme(app, True); look.PREVIEWS["on"] = False
look.init_special_dirs(); look.services()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
w = K.MainWindow([dl]); w.resize(1400, 860); w.move(0, 0); w.show()
out = sys.argv[1]

def step1():
    v = w.view(); v.set_level(0); v.select_names(["Framerate_Vigilante.zip"])
    r = v.tree.visualRect(v.proxy.mapFromSource(v.model.index(os.path.join(dl, "Framerate_Vigilante.zip"))))
    gp = v.tree.viewport().mapToGlobal(r.center() + QPoint(-150, 0))
    w.context_menu(v, v.tree, gp)
    QTimer.singleShot(500, step2)

def step2():
    pop = next(x for x in app.topLevelWidgets() if isinstance(x, K.ActionPopup) and x.isVisible())
    for i in range(pop.list.count()):
        a = pop.list.item(i).data(K.ActionDelegate.ROLE)
        if a is not None and a.text() == "Extraire":
            pop.list.setCurrentRow(i); pop._open_sub(pop.list.item(i))
    QTimer.singleShot(600, step3)

def step3():
    subprocess.run(["import", "-window", "root", out + "-menu.png"])
    for x in app.topLevelWidgets():
        if x.isVisible() and x is not w:
            x.close()
    # menu de la clé dans la barre latérale
    sb = w.sidebar
    stg = next(sb.tree.topLevelItem(i) for i in range(sb.tree.topLevelItemCount())
               if sb.tree.topLevelItem(i).data(0, K.SidebarDelegate.PATH) == "storage")
    stg.setExpanded(True)
    cle = next(stg.child(i) for i in range(stg.childCount()) if stg.child(i).text(0) == "COS_202611")
    pos = sb.tree.visualItemRect(cle).center()
    QTimer.singleShot(300, lambda: sb._menu(pos))   # bloquant : capture via minuteur
    QTimer.singleShot(1200, step4)

def step4():
    subprocess.run(["import", "-window", "root", out + "-drive.png"])
    for x in app.topLevelWidgets():
        if x.isVisible() and x is not w:
            x.close()
    QTimer.singleShot(300, app.quit)

QTimer.singleShot(1200, step1)
app.exec()
