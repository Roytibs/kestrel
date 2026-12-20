"""Test fumée de Kestrel en mode hors écran."""
import os, sys, shutil, tempfile, time, faulthandler
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
faulthandler.dump_traceback_later(280, exit=True)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["HOME"] = tmp
os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, ".config")
os.environ["KESTREL_INDEX_ROOTS"] = tmp  # don't index the host's /media, /mnt, /run/media
for d in ("Documents/Projets/alpha", "Documents/Factures", "Images", "Téléchargements"):
    os.makedirs(os.path.join(tmp, d))
for i in range(1, 13):
    open(os.path.join(tmp, "Documents", f"photo{i}.txt"), "w").write(f"contenu {i}\n" * 20)
open(os.path.join(tmp, "Documents/Projets/alpha/rapport_final.md"), "w").write("# Rapport\nBonjour")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
# faux outils système (lsblk, udisksctl, gdbus, mkfs) pour tester les périphériques
import json as _json, stat as _stat
fake_bin = os.path.join(tmp, "bin"); os.makedirs(fake_bin)
os.makedirs(os.path.join(tmp, "media/CLE_USB"))
_json.dump({"blockdevices": [
    {"name": "vda", "kname": "vda", "path": "/dev/vda", "type": "disk", "rm": False, "hotplug": False, "size": 1e11,
     "children": [{"name": "vda1", "kname": "vda1", "path": "/dev/vda1", "type": "part", "fstype": "ext4",
                   "label": "root", "size": 1e11, "mountpoints": ["/"]}]},
    {"name": "sdb", "kname": "sdb", "path": "/dev/sdb", "type": "disk", "rm": True, "hotplug": True, "tran": "usb",
     "model": "SanDisk", "size": 32e9,
     "children": [{"name": "sdb1", "kname": "sdb1", "path": "/dev/sdb1", "type": "part", "fstype": "exfat",
                   "label": "CLE_USB", "uuid": "AAAA-1111", "size": 32e9, "mountpoints": [os.path.join(tmp, "media/CLE_USB")]}]},
    {"name": "sdc", "kname": "sdc", "path": "/dev/sdc", "type": "disk", "rm": False, "hotplug": True, "tran": "usb",
     "size": 5e12, "children": [{"name": "sdc1", "kname": "sdc1", "path": "/dev/sdc1", "type": "part",
                                 "fstype": "ntfs", "label": "DISQUE EXTERNE", "uuid": "BBBB", "size": 5e12,
                                 "mountpoints": [None]}]}]}, open(os.path.join(tmp, "lsblk.json"), "w"))
_tools = {
    "lsblk": f"#!/bin/sh\ncat '{tmp}/lsblk.json'\n",
    "udisksctl": (f"#!/bin/sh\necho \"$@\" >> '{tmp}/udisks.log'\n"
                  f"if [ \"$1\" = mount ]; then mkdir -p '{tmp}/media/DISQUE EXTERNE'; "
                  f"echo \"Mounted $3 at {tmp}/media/DISQUE EXTERNE.\"; fi\nexit 0\n"),
    "gdbus": f"#!/bin/sh\necho \"gdbus $@\" >> '{tmp}/udisks.log'\necho '()'\n",
    "mkfs.exfat": "#!/bin/sh\nexit 0\n",
}
for _n, _c in _tools.items():
    _f = os.path.join(fake_bin, _n); open(_f, "w").write(_c); os.chmod(_f, 0o755)
os.environ["PATH"] = fake_bin + os.pathsep + os.environ.get("PATH", "")

import kestrel.app as K
from kestrel import look
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, Qt, QPoint

app = QApplication(sys.argv)
K.apply_theme(app, True)
look.init_special_dirs(); look.services()
w = K.MainWindow([os.path.join(tmp, "Documents")])
w.resize(1300, 760)
w.show()

def pump(sec=0.5):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)

pump(1.5)
v = w.view()
assert v.current.endswith("Documents"), v.current
print("lignes visibles :", v.visible_count())
assert v.visible_count() == 14

# tri naturel : photo2 avant photo10
names = [v.proxy.index(r, 0, v.tree.rootIndex()).data() for r in range(v.visible_count())]
print("ordre :", names)
assert names[:2] == ["Factures", "Projets"] and names.index("photo2.txt") < names.index("photo10.txt")

# filtre approximatif
v.filter.setText("ph1"); pump(0.3)
print("filtre ph1 ->", v.visible_count())
assert v.visible_count() >= 4
v.filter.clear(); pump(0.2)

# index Aller à
for _ in range(100):
    if w.index.ready: break
    pump(0.1)
res = w.index.search("rapport")
print("Aller à 'rapport' :", res[:2])
assert res and res[0][0].endswith("rapport_final.md")

# renommage par lot
paths = [os.path.join(v.current, f"photo{i}.txt") for i in (1, 2, 10)]
from kestrel.core import BatchRenameDialog
dlg = BatchRenameDialog(w, paths)
dlg.template.setText("vacances_{n:3}"); dlg.refresh()
print("lot :", dlg._new)
assert dlg._new == ["vacances_001.txt", "vacances_002.txt", "vacances_003.txt"]
dlg.apply()
assert os.path.exists(os.path.join(v.current, "vacances_003.txt"))

# copie en arrière-plan
w.run_op("copy", [os.path.join(v.current, "Projets")], os.path.join(tmp, "Images"))
pump(1.0)
assert os.path.exists(os.path.join(tmp, "Images/Projets/alpha/rapport_final.md"))
w.run_op("copy", [os.path.join(v.current, "vacances_001.txt")], v.current)
pump(0.8)
assert os.path.exists(os.path.join(v.current, "vacances_001 (2).txt"))

# vue scindée + aperçu
w.acts["split"].setChecked(True); w.toggle_split(True)
w.panes[1].current_view().navigate(os.path.join(tmp, "Documents/Projets/alpha"))
pump(0.8)
v.navigate(os.path.join(tmp, "Documents")); pump(0.6)
v.select_names(["vacances_002.txt"]); pump(0.5)
w.set_active_pane(w.panes[0]); w.on_selection(v); pump(0.4)
w.grab().save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "screenshots", "screenshot.png"))

# Aller à (capture)
w.goto.popup(); w.goto.edit.setText("rap"); pump(0.5)
assert w.goto.list.count() > 0 and "rapport" in w.goto.list.item(0).text().lower(), "Aller à : résultats en arrière-plan"
# Entrée tout de suite après la frappe : les résultats sont d'abord mis à jour
from PySide6.QtGui import QKeyEvent as _KE
w.goto.edit.setText("zzz-introuvable"); w.goto.flush()
assert w.goto.list.count() == 0, "Aller à : Entrée agit sur la recherche à jour"
w.goto.edit.setText("rap"); pump(0.5)
print("Aller à en arrière-plan OK")
w.goto.grab().save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "screenshots", "screenshot_goto.png"))
w.goto.close()
w.palette_.popup(); w.palette_.edit.setText("ren"); pump(0.3)
vis=[w.palette_.list.item(i).text() for i in range(w.palette_.list.count()) if not w.palette_.list.item(i).isHidden()]; print("palette ren ->", vis[:4]); assert vis and "Renommer" in vis[0]
w.palette_.close()

# corbeille
v.select_names(["vacances_001 (2).txt"]); pump(0.2)
from PySide6.QtWidgets import QMessageBox
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w.trash(); pump(0.3)
print("corbeille ok :", not os.path.exists(os.path.join(v.current, "vacances_001 (2).txt")))

# clic du milieu
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt as _Qt
pane = w.active_pane; n0 = pane.count()
v = w.view(); v.navigate(os.path.join(tmp, "Documents")); pump(0.6)
idx = v.proxy.mapFromSource(v.model.index(os.path.join(tmp, "Documents/Projets")))
rect = v.tree.visualRect(idx)
QTest.mouseClick(v.tree.viewport(), _Qt.MiddleButton, _Qt.NoModifier, rect.center()); pump(0.4)
print("onglets :", n0, "->", pane.count(), "| nouvel onglet :", pane.widget(pane.count()-1).current.rsplit("/",1)[-1])
assert pane.count() == n0 + 1 and pane.widget(pane.count()-1).current.endswith("Projets")
assert w.view() is v  # ouvert en arrière-plan
tb = pane.tabBar()
QTest.mouseClick(tb, _Qt.MiddleButton, _Qt.NoModifier, tb.tabRect(pane.count()-1).center()); pump(0.3)
assert pane.count() == n0, "fermeture par clic du milieu"
st = w.sidebar.tree
sec = [st.topLevelItem(i) for i in range(st.topLevelItemCount()) if st.topLevelItem(i).isExpanded()][0]
it = sec.child(0)
QTest.mouseClick(st.viewport(), _Qt.MiddleButton, _Qt.NoModifier, st.visualItemRect(it).center()); pump(0.4)
assert pane.count() == n0 + 1
print("clic du milieu OK")
# ===== 1.2 : colonnes
v = w.view(); v.navigate(os.path.join(tmp, "Documents")); pump(0.8)
hdr = v.tree.header()
print("colonnes :", [v.proxy.headerData(hdr.logicalIndex(i), _Qt.Horizontal) for i in range(hdr.count())])
idx = v.proxy.mapFromSource(v.model.index(os.path.join(tmp, "Documents/Projets")))
v.proxy.data(idx.siblingAtColumn(5)); pump(1.0)
print("Projets : dossiers =", v.proxy.data(idx.siblingAtColumn(5)), "fichiers =", v.proxy.data(idx.siblingAtColumn(6)))
assert v.proxy.data(idx.siblingAtColumn(5)) == "1"

# ===== sélecteur d'affichage
v.set_level(10); pump(0.2); assert v.stack.currentWidget() is v.tree and v.name_delegate.tree, "arbre"
v.set_level(20); pump(0.2); assert v.stack.currentWidget() is v.listv and not v.name_delegate.tree, "liste"
v.set_level(80); pump(0.2); assert v.stack.currentWidget() is v.grid and v.grid_delegate.thumb > 200
v.set_level(0); pump(0.2); assert v.stack.currentWidget() is v.tree
print("niveaux d'affichage OK")

# ===== filtre récursif
v.b_rec.setChecked(True); v.filter.setText("rapport"); pump(1.5)
names = [v.results.topLevelItem(i).text(0) for i in range(v.results.topLevelItemCount())]
print("récursif 'rapport' ->", names, "| dossier :", v.results.topLevelItem(0).text(1) if names else None)
assert "rapport_final.md" in names and v.stack.currentWidget() is v.results
assert v.selected_paths() == [] and v.current_path().endswith("rapport_final.md")
v.filter.clear(); v.b_rec.setChecked(False); pump(0.3); assert v.stack.currentWidget() is v.tree

# ===== verrouillage
pane = w.active_pane; n0 = pane.count()
v.set_locked(True); v.navigate(os.path.join(tmp, "Documents/Factures")); pump(0.5)
assert v.current.endswith("Documents") and pane.count() == n0 + 1 and w.view().current.endswith("Factures")
assert not pane.close_tab(pane.indexOf(v)), "onglet verrouillé non fermable"
v.set_locked(False)
print("verrouillage OK")

# ===== menu d'onglet
pane.setCurrentIndex(pane.count() - 1); before = [x.current for x in pane.views()]
pane.move_tab(-1); after = [x.current for x in pane.views()]
assert after[-1] == before[-2] and after[-2] == before[-1], (before, after)
pane.close_all(); pump(0.3); assert pane.count() == 1
print("menu d'onglet OK")

# ===== scission en bas + déplacement d'onglet
w.acts['split'].setChecked(False); w.toggle_split(False); pump(0.2)
pane.new_tab(os.path.join(tmp, "Images")); pump(0.4)
w.split_to(_Qt.Vertical, move_from=(pane, pane.count() - 1)); pump(0.5)
assert w.panes[1].isVisible() and w.panes_split.orientation() == _Qt.Vertical
assert [x.current.rsplit("/", 1)[-1] for x in w.panes[1].views()] == ["Images"], [x.current for x in w.panes[1].views()]
print("scission en bas + onglet déplacé OK")
w.acts["split"].setChecked(False); w.toggle_split(False); w.split_to(_Qt.Horizontal); w.toggle_split(False); pump(0.2)

# ===== inspecteur
from PySide6.QtGui import QImage, QColor as _C
img = QImage(320, 200, QImage.Format_RGB32); img.fill(_C("#3b8fdc")); img.save(os.path.join(tmp, "Images", "bleu.png"))
w.set_active_pane(w.panes[0]); w.view().navigate(os.path.join(tmp, "Images")); pump(0.6)
w.acts["preview"].setChecked(True); w.toggle_preview(True)
w.view().select_names(["bleu.png"]); pump(0.5)
assert w.preview.stack.currentWidget() is w.preview.viewer, "visionneur d'image"
w.toggle_inspector_pos(); pump(0.3); assert w.preview.parent() is w.center_split
w.toggle_inspector_pos(); pump(0.3); assert w.preview.parent() is w.main_split
print("inspecteur OK")

# ===== dépôt d'onglet simulé (zone « à droite »)
from PySide6.QtGui import QDropEvent, QDragEnterEvent, QCursor as _Cur
from PySide6.QtCore import QMimeData as _MD, QPointF as _PF, QEvent as _E, QPoint as _P
w.acts['split'].setChecked(False); w.toggle_split(False); pump(0.2)
p0 = w.panes[0]; p0.new_tab(os.path.join(tmp, "Documents")); pump(0.3)
host = w.panes_host
_Cur.setPos(host.mapToGlobal(_P(host.width() - 20, host.height() // 3)))
from kestrel.tabs import tab_payload, TAB_DROP
md = _MD(); md.setData(K.TAB_MIME, tab_payload(w, 0, p0.count() - 1, p0.widget(p0.count() - 1).current))
ev = QDragEnterEvent(_P(host.width() - 20, 50), Qt.MoveAction, md, Qt.LeftButton, Qt.NoModifier)
w.eventFilter(host, ev)
zone_ok = w._drop_zone == "right"
ev2 = QDropEvent(_PF(host.width() - 20, 50), Qt.MoveAction, md, Qt.LeftButton, Qt.NoModifier)
w.eventFilter(host, ev2); pump(0.4)
print("dépôt à droite :", zone_ok, w.panes[1].isVisible(), [x.current.rsplit('/',1)[-1] for x in w.panes[1].views()])
assert zone_ok and w.panes[1].isVisible() and w.panes_split.orientation() == Qt.Horizontal
# onglet venu d'une autre fenêtre Kestrel (autre processus) : son dossier s'ouvre ici
import json as _json
n1 = w.panes[1].count()
fmd = _MD(); fmd.setData(K.TAB_MIME, _json.dumps({"pid": os.getpid() + 1, "win": 1, "pane": 0, "tab": 5,
                                                  "path": os.path.join(tmp, "Images")}).encode())
_Cur.setPos(w.panes[1].mapToGlobal(_P(w.panes[1].width() // 2, w.panes[1].height() // 2)))
hp = host.mapFromGlobal(_Cur.pos())
w.eventFilter(host, QDragEnterEvent(hp, Qt.MoveAction, fmd, Qt.LeftButton, Qt.NoModifier))
fev = QDropEvent(_PF(hp), Qt.MoveAction, fmd, Qt.LeftButton, Qt.NoModifier)
TAB_DROP["local"] = False
w.eventFilter(host, fev); pump(0.3)
print("onglet d'une autre fenêtre :", [x.current.rsplit('/',1)[-1] for x in w.panes[1].views()])
assert w.panes[1].count() == n1 + 1 and w.panes[1].views()[-1].current.endswith("Images")
assert fev.dropAction() == Qt.MoveAction and not TAB_DROP["local"], "la source doit fermer son onglet"
# ===== Propriétés
from kestrel.properties import PropertiesDialog
import hashlib, stat as _st
f = os.path.join(tmp, "Documents", "vacances_002.txt")
d = PropertiesDialog(w, [f])
d.perm_boxes[2][0].setCurrentIndex(0)        # Autres : Interdit
d.exec_cb.setChecked(True)
d.name_edit.setText("renomme.txt")
d._start_hash("md5")
for _ in range(50):
    pump(0.05)
    if d.hash_rows["md5"][0].text() not in ("", "Calcul en cours…"):
        break
assert d.hash_rows["md5"][0].text() == hashlib.md5(open(f, "rb").read()).hexdigest()
d._apply(); pump(0.2)
nf = os.path.join(tmp, "Documents", "renomme.txt")
mode = _st.S_IMODE(os.stat(nf).st_mode)
print("propriétés : renommé =", os.path.exists(nf), "mode =", oct(mode))
assert os.path.exists(nf) and mode & 0o007 == 0 and mode & 0o100
dd = PropertiesDialog(w, [os.path.join(tmp, "Documents")]); pump(0.8)
print("dossier :", dd.content_lbl.text(), "|", dd.size_lbl.text()); dd.close()
assert "fichiers, " in dd.content_lbl.text()
# ===== associations (mimeapps.list) avec alias video/matroska ⇄ video/x-matroska
from kestrel import properties as P
appdir = os.path.join(tmp, ".local/share/applications"); os.makedirs(appdir, exist_ok=True)
os.environ["XDG_DATA_HOME"] = os.path.join(tmp, ".local/share")
for did, name in (("mpc-qt.desktop", "MPC-QT"), ("vlc.desktop", "VLC")):
    open(os.path.join(appdir, did), "w").write(f"[Desktop Entry]\nType=Application\nName={name}\nExec=true %U\n"
                                               "MimeType=video/x-matroska;\n")
P._APPS = None
# association préexistante écrite par KDE sous l'ancien nom
os.makedirs(os.path.join(tmp, ".config"), exist_ok=True)
open(os.path.join(tmp, ".config/mimeapps.list"), "w").write("[Default Applications]\nvideo/x-matroska=mpc-qt.desktop;\n"
                                                        "text/plain=kate.desktop;\n")
print("par défaut (video/matroska) :", P.default_app("video/matroska").name)
assert P.default_app("video/matroska").id == "mpc-qt.desktop"
rec, _ = P.apps_for("video/matroska"); assert {a.id for a in rec} >= {"mpc-qt.desktop", "vlc.desktop"}
assert P.set_default_app(P.all_apps()["vlc.desktop"], "video/matroska")
txt = open(os.path.join(tmp, ".config/mimeapps.list")).read()
print(txt.strip().replace("\n", " | "))
assert "video/matroska=vlc.desktop\n" in txt and "video/x-matroska=vlc.desktop\n" in txt and "text/plain=kate.desktop;" in txt
assert P.default_app("video/x-matroska").id == "vlc.desktop"
# ouverture par Kestrel lui-même avec l'application par défaut
marker = os.path.join(tmp, "lance.txt")
launcher = os.path.join(tmp, "faux-vlc.sh")
open(launcher, "w").write("#!/bin/sh\necho \"$1\" > " + marker + "\n"); os.chmod(launcher, 0o755)
open(os.path.join(appdir, "vlc.desktop"), "w").write(
    "[Desktop Entry]\nType=Application\nName=VLC\nExec=" + launcher + " %f\nMimeType=video/x-matroska;\n")
P._APPS = None
mkv = os.path.join(tmp, "film.mkv"); open(mkv, "wb").write(b"\x1aE\xdf\xa3" + b"0" * 100)
called = []
P.open_files([mkv], lambda p: called.append(p))
import time as _t; _t.sleep(0.5)
print("lancé par Kestrel :", open(marker).read().strip() if os.path.exists(marker) else None, "| repli système :", called)
assert os.path.exists(marker) and open(marker).read().strip() == mkv and not called
print("associations OK")

# ===== défilement fluide
from PySide6.QtGui import QWheelEvent
from PySide6.QtCore import QPointF as _QPF, QPoint as _QP
big = os.path.join(tmp, "beaucoup"); os.makedirs(big)
for i in range(300): open(os.path.join(big, f"f{i:03d}.txt"), "w").close()
w.set_active_pane(w.panes[0]); v = w.view(); v.navigate(big); v.set_level(0); pump(0.8)
bar = v.tree.verticalScrollBar(); v0 = bar.value()
ev = QWheelEvent(_QPF(50, 50), _QPF(v.tree.viewport().mapToGlobal(_QP(50, 50))), _QP(0, 0), _QP(0, -120),
                 Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
QApplication.sendEvent(v.tree.viewport(), ev); pump(0.05); mid = bar.value(); pump(0.4)
print("défilement :", v0, "->", mid, "->", bar.value(), "(animé)")
assert bar.value() == v0 + 120 and v0 <= mid <= bar.value()
# ===== section « Récents » mise à jour à la navigation
st = w.sidebar.tree
w.set_active_pane(w.panes[0]); v = w.view()
for sub in ("Documents", "Images", "Documents/Projets"):
    v.navigate(os.path.join(tmp, sub)); pump(0.25)
rec = w.sidebar.sec_recent
names = [rec.child(i).text(0) for i in range(rec.childCount())]
print("Récents :", names[:4])
assert names[:3] == ["Projets", "Images", "Documents"], names
# ===== aperçus vidéo + cache freedesktop (ffmpeg needed to make the clip)
import shutil as _shutil
if _shutil.which("ffmpeg") is None:
    print("--   ffmpeg absent : aperçus vidéo non testés")
else:
    import subprocess as _sp
    vid = os.path.join(tmp, "Images", "clip.mkv")
    _sp.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10", "-t", "2", "-pix_fmt", "yuv420p",
             "-c:v", "libx264", "-preset", "ultrafast", vid])
    th = look.services()["thumbs"]
    assert th.can_preview(vid)
    th.get(vid)
    for _ in range(80):
        pump(0.1)
        if th.cache.get(vid) is not None:
            break
    pm = th.cache.get(vid)
    print("aperçu vidéo :", None if pm is None else (pm.width(), pm.height()))
    assert pm is not None and pm.width() > 100
    import hashlib as _h
    from PySide6.QtCore import QUrl as _U
    md5 = _h.md5(_U.fromLocalFile(vid).toString(_U.FullyEncoded).encode()).hexdigest()
    cached = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.join(tmp, ".cache")), "thumbnails", "large", md5 + ".png")
    print("cache freedesktop :", os.path.exists(cached))
    assert os.path.exists(cached)
v = w.view(); v.navigate(os.path.join(tmp, "Images")); v.set_level(0); pump(0.5)
# ===== barre de défilement attrapée près du bord droit (fenêtre sans cadre)
from PySide6.QtTest import QTest as _QT
w.showNormal(); w.resize(900, 600); pump(0.3)
w.acts["preview"].setChecked(False); w.toggle_preview(False)
w.acts["split"].setChecked(False); w.toggle_split(False)
v = w.view(); v.navigate(big); v.set_level(0); pump(0.6)
sb = v.tree.verticalScrollBar(); sb.setValue(0); pump(0.2)
right_gap = w.width() - sb.mapTo(w, QPoint(sb.width(), 0)).x()
from PySide6.QtWidgets import QStyle as _S, QStyleOptionSlider as _O
opt = _O(); sb.initStyleOption(opt)
handle = sb.style().subControlRect(_S.CC_ScrollBar, opt, _S.SC_ScrollBarSlider, sb)
px = sb.width() - 3
_QT.mousePress(sb, Qt.LeftButton, Qt.NoModifier, QPoint(px, handle.center().y())); pump(0.05)
_QT.mouseMove(sb, QPoint(px, handle.center().y() + 120)); pump(0.05)
_QT.mouseRelease(sb, Qt.LeftButton, Qt.NoModifier, QPoint(px, handle.center().y() + 120)); pump(0.1)
pump(0.3)
print(f"barre de défilement (écart au bord {right_gap}px, clic à {sb.width() - px}px du bord) : valeur {sb.value()}")
# glisser fluide : positions intermédiaires puis arrivée sous la souris
vals = []; sb.valueChanged.connect(vals.append)
sb.setValue(0); pump(0.2); vals.clear()
opt = _O(); sb.initStyleOption(opt)
handle = sb.style().subControlRect(_S.CC_ScrollBar, opt, _S.SC_ScrollBarSlider, sb)
y0 = handle.center().y()
_QT.mousePress(sb, Qt.LeftButton, Qt.NoModifier, QPoint(7, y0)); pump(0.02)
path = [y0 + 4 * i for i in range(1, 41)] + [y0 + 160 - 4 * i for i in range(1, 21)]
worst = 0; prev_dir_errors = 0; last = sb.value()
for k, y in enumerate(path):
    _QT.mouseMove(sb, QPoint(7, y)); pump(0.008)
    opt = _O(); sb.initStyleOption(opt)
    hc = sb.style().subControlRect(_S.CC_ScrollBar, opt, _S.SC_ScrollBarSlider, sb).center().y()
    worst = max(worst, abs(hc - y))                       # poignée sous la souris
    assert sb.sliderPosition() == sb.value(), "la liste doit suivre la poignée"
    going_down = k < 40
    if (going_down and sb.value() < last) or (not going_down and sb.value() > last):
        prev_dir_errors += 1                              # aller-retour parasite
    last = sb.value()
held = sb.value(); pump(0.3)
assert sb.value() == held, "souris immobile : la liste ne doit plus bouger"
_QT.mouseRelease(sb, Qt.LeftButton, Qt.NoModifier, QPoint(7, path[-1])); pump(0.3)
print(f"glisser de la poignée : écart max poignée/souris {worst}px, retours en arrière {prev_dir_errors}, arrivée {sb.value()}")
assert worst <= 2 and prev_dir_errors == 0 and sb.value() > 300
# clic dans la gouttière : défilement d'une page, animé
sb.setValue(0); pump(0.3); vals.clear()
opt = _O(); sb.initStyleOption(opt)
handle = sb.style().subControlRect(_S.CC_ScrollBar, opt, _S.SC_ScrollBarSlider, sb)
_QT.mouseClick(sb, Qt.LeftButton, Qt.NoModifier, QPoint(7, handle.bottom() + 40)); pump(0.5)
print(f"clic dans la gouttière : {len(vals)} positions, arrivée {sb.value()} (une page = {sb.pageStep()})")
assert len(vals) >= 4 and abs(sb.value() - sb.pageStep()) <= 2
# trois clics rapides dans la gouttière : trois pages
sb.setValue(0); pump(0.3)
for _ in range(3):
    opt = _O(); sb.initStyleOption(opt)
    handle = sb.style().subControlRect(_S.CC_ScrollBar, opt, _S.SC_ScrollBarSlider, sb)
    _QT.mouseClick(sb, Qt.LeftButton, Qt.NoModifier, QPoint(7, min(sb.height() - 3, handle.bottom() + 40))); pump(0.03)
pump(0.6)
print(f"trois clics rapides : arrivée {sb.value()} (attendu {3 * sb.pageStep()})")
assert abs(sb.value() - 3 * sb.pageStep()) <= 3
assert sb.value() > 0, "la poignée doit suivre la souris même tout près du bord droit"
# ===== redimensionner une colonne : le bord suit la souris, vers la droite = plus large
w.resize(1500, 700); v.set_level(0); pump(0.5)
hdr = v.tree.header()
col = 3  # Modifié le
assert not hdr.isSectionHidden(col)
x_edge = hdr.sectionViewportPosition(col) + hdr.sectionSize(col) - 1
w0, name0 = hdr.sectionSize(col), hdr.sectionSize(0)
yh = hdr.height() // 2
_QT.mousePress(hdr.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(x_edge, yh)); pump(0.02)
for dx in range(5, 65, 5):
    _QT.mouseMove(hdr.viewport(), QPoint(x_edge + dx, yh)); pump(0.01)
right_edge = hdr.sectionViewportPosition(col) + hdr.sectionSize(col) - 1
during = hdr.sectionSize(col)
_QT.mouseRelease(hdr.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(x_edge + 60, yh)); pump(0.2)
total = sum(hdr.sectionSize(i) for i in range(hdr.count()) if not hdr.isSectionHidden(i))
print(f"colonne « Modifié le » : {w0} -> {hdr.sectionSize(col)} px, bord à {right_edge - x_edge:+d} px de son départ "
      f"(souris +60), Nom {name0} -> {hdr.sectionSize(0)}, total {total} / vue {v.tree.viewport().width()}")
assert during >= w0 + 55, "tirer vers la droite doit agrandir la colonne"
assert abs((right_edge - x_edge) - 60) <= 2, "le bord doit suivre la souris"
assert hdr.sectionSize(col) >= w0 + 55 and abs(total - v.tree.viewport().width()) <= 1
# réglages du défilement
w.set_scroll("scrollSpeed", "slow", save=False); assert look.SCROLL["step"] == 72
w.set_scroll("scrollAnim", "long", save=False); assert look.SCROLL["omega"] == 15.0
w.set_scroll("scrollSpeed", "normal", save=False); w.set_scroll("scrollAnim", "normal", save=False)
# icônes : chaque famille a la sienne
cats = {look.EXT_CAT[e] for e in ("zip", "appimage", "deb", "sh", "iso", "exe", "pdf", "txt")}
assert len(cats) == 8, cats
for c in set(look.EXT_CAT.values()) | {"file"}:
    from PySide6.QtSvg import QSvgRenderer
    assert QSvgRenderer(look._file_svg(c).encode()).isValid(), c
ic = {look.file_icon(e).cacheKey() for e in ("zip", "appimage")}
assert len(ic) == 2
print("icônes de fichiers OK :", len(set(look.EXT_CAT.values())) + 1, "familles")
# ===== menu contextuel des fichiers : compresser, extraire, étiquettes, nouveau dossier
from kestrel import archive as _A, tags as _TG, devices as _D
from PySide6.QtCore import QObject as _QO
from PySide6.QtWidgets import QInputDialog as _QID, QDialog as _QD
arch_dir = os.path.join(tmp, "Documents", "Lot")
os.makedirs(arch_dir)
for n in ("photo1.txt", "photo2.txt", "photo3.txt", "photo4.txt"):
    open(os.path.join(arch_dir, n), "w").write(n)
v = w.view(); v.navigate(arch_dir); pump(0.6)
v.select_names(["photo1.txt", "photo2.txt"]); pump(0.2)
labels = [x.text() for x in w._file_menu_items(v, _QO(w)) if x is not None]
print("menu fichiers :", labels)
for need in ("Ouvrir avec", "Compresser", "Déplacer vers un nouveau dossier…", "Ouvrir un terminal ici", "Propriétés"):
    assert need in labels, need
assert "Renommage par lot…" in labels
w.compress([os.path.join(arch_dir, n) for n in ("photo1.txt", "photo2.txt")], "zip")
zp = os.path.join(arch_dir, "Lot.zip")
for _ in range(60):
    pump(0.1)
    if os.path.exists(zp):
        break
pump(0.4)
assert os.path.exists(zp)
v.select_names(["Documents.zip"]); pump(0.2)
labels = [x.text() for x in w._file_menu_items(v, _QO(w)) if x is not None]
assert "Extraire" in labels, labels
w.extract([zp], arch_dir, "always")
for _ in range(60):
    pump(0.1)
    if os.path.isdir(os.path.join(arch_dir, "Lot")):
        break
pump(0.3)
assert sorted(os.listdir(os.path.join(arch_dir, "Lot"))) == ["photo1.txt", "photo2.txt"]
print("compression / extraction OK")
_orig_get = _QID.getText
_QID.getText = staticmethod(lambda *a, **k: ("Rangement", True))
w.move_to_new_folder([os.path.join(arch_dir, "photo3.txt")]); pump(0.8)
_QID.getText = _orig_get
assert os.path.exists(os.path.join(arch_dir, "Rangement", "photo3.txt"))
print("déplacer vers un nouveau dossier OK")
# sous-menu : la souris qui repart sur une autre ligne le ferme et déplace la sélection
from PySide6.QtGui import QMouseEvent as _QME
from PySide6.QtCore import QEvent as _QE, QPointF as _QPF
v.select_names(["photo1.txt"]); pump(0.2)
pop = K.ActionPopup(w); hold = _QO(w)
pop.set_actions(w._file_menu_items(v, hold)); pop.show_at(w.mapToGlobal(QPoint(300, 120)), 340); pump(0.3)
rows = {pop.list.item(i).data(K.ActionDelegate.ROLE).text(): i for i in range(pop.list.count())
        if pop.list.item(i).data(K.ActionDelegate.ROLE) is not None}
from PySide6.QtGui import QCursor as _QC
def _move_to(menu, gp):
    _QC.setPos(gp)
    QApplication.sendEvent(menu, _QME(_QE.MouseMove, _QPF(menu.mapFromGlobal(gp)), _QPF(gp), Qt.NoButton,
                                      Qt.NoButton, Qt.NoModifier))
def _open(name):
    it = pop.list.item(rows[name]); pop.list.setCurrentItem(it); pop._open_sub(it); pump(0.3)
    m = it.data(K.ActionDelegate.ROLE).menu(); assert m.isVisible(); return it, m
# 1) vers une autre ligne
comp, menu = _open("Compresser")
target = pop.list.item(rows["Ouvrir un terminal ici"])
_move_to(menu, pop.list.viewport().mapToGlobal(pop.list.visualItemRect(target).center())); pump(0.4)
print("vers une autre ligne :", "ouvert" if menu.isVisible() else "fermé", "· ligne active :",
      pop.list.currentItem().data(K.ActionDelegate.ROLE).text())
assert not menu.isVisible() and pop.list.currentItem() is target
# 2) rester sur la ligne « Compresser » : le sous-menu reste ouvert
comp, menu = _open("Compresser")
_move_to(menu, pop.list.viewport().mapToGlobal(pop.list.visualItemRect(comp).center())); pump(0.4)
assert menu.isVisible(), "sur sa propre ligne, le sous-menu reste ouvert"
# 3) vers le champ de recherche (hors des lignes) : fermé
_move_to(menu, pop.edit.mapToGlobal(pop.edit.rect().center())); pump(0.4)
print("vers le champ de recherche :", "ouvert" if menu.isVisible() else "fermé")
assert not menu.isVisible()
# 4) survol d'un autre sous-menu : il s'ouvre après un court délai
ext = pop.list.item(rows["Attribuer des étiquettes"])
pop._entered(ext); pump(0.5)
emenu = ext.data(K.ActionDelegate.ROLE).menu()
assert emenu.isVisible()
# 5) un seul clic à côté ferme tout
outside = w.mapToGlobal(QPoint(w.width() - 40, w.height() - 40))
QApplication.sendEvent(emenu, _QME(_QE.MouseButtonPress, _QPF(emenu.mapFromGlobal(outside)), _QPF(outside),
                                   Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)); pump(0.3)
print("un clic à côté :", "menu fermé" if not pop.isVisible() else "menu encore ouvert")
assert not emenu.isVisible() and not pop.isVisible()
print("sous-menus OK")
if _TG.supported(os.path.join(arch_dir, "photo4.txt")):
    try:
        _TG.toggle_tag([os.path.join(arch_dir, "photo4.txt")], "Important", True)
        print("étiquettes :", _TG.get_tags(os.path.join(arch_dir, "photo4.txt")))
    except OSError as e:
        print("étiquettes non prises en charge ici :", e)
# ===== périphériques : liste, montage au clic, éjection, formatage
w.sidebar.refresh(); pump(0.3)
stg = next(w.sidebar.tree.topLevelItem(i) for i in range(w.sidebar.tree.topLevelItemCount())
           if w.sidebar.tree.topLevelItem(i).data(0, K.SidebarDelegate.PATH) == "storage")
kids = {stg.child(i).text(0): stg.child(i) for i in range(stg.childCount())}
print("stockage :", list(kids))
assert "CLE_USB" in kids and "DISQUE EXTERNE" in kids and "root" not in kids
assert kids["CLE_USB"].data(0, K.SidebarDelegate.EJECT) and kids["DISQUE EXTERNE"].data(0, K.SidebarDelegate.UNMOUNTED)
stg.setExpanded(True); w.sidebar.show(); pump(0.2)
w.sidebar._clicked(kids["DISQUE EXTERNE"], 0)
for _ in range(40):
    pump(0.1)
    if w.view().current.endswith("DISQUE EXTERNE"):
        break
print("après clic sur le disque non monté :", w.view().current)
assert w.view().current == os.path.join(tmp, "media/DISQUE EXTERNE")
# éjection par le bouton ⏏ : l'onglet ouvert sur la clé repart au dossier personnel
w.view().navigate(os.path.join(tmp, "media/CLE_USB")); pump(0.3)
w.sidebar.refresh(); pump(0.2)
stg = next(w.sidebar.tree.topLevelItem(i) for i in range(w.sidebar.tree.topLevelItemCount())
           if w.sidebar.tree.topLevelItem(i).data(0, K.SidebarDelegate.PATH) == "storage")
cle = next(stg.child(i) for i in range(stg.childCount()) if stg.child(i).text(0) == "CLE_USB")
w.sidebar.tree.scrollToItem(cle); pump(0.2)
er = K.SidebarDelegate.eject_rect(w.sidebar.tree.visualItemRect(cle))
_QT.mouseClick(w.sidebar.tree.viewport(), Qt.LeftButton, Qt.NoModifier, er.center())
for _ in range(40):
    pump(0.1)
    if "power-off" in open(os.path.join(tmp, "udisks.log")).read():
        break
log = open(os.path.join(tmp, "udisks.log")).read()
print("commandes :", log.strip().splitlines())
assert "unmount -b /dev/sdb1" in log and "power-off -b /dev/sdb" in log
assert w.view().current == tmp, w.view().current
# formatage (dialogue confirmé automatiquement)
_D.FormatDialog.exec = lambda self: (self.confirm.setChecked(True), self.name.setText("NOUVELLE"), _QD.Accepted)[2]
w.format_device(w.sidebar.device("/dev/sdb1"))
for _ in range(40):
    pump(0.1)
    if "Block.Format" in open(os.path.join(tmp, "udisks.log")).read():
        break
pump(0.5)
log = open(os.path.join(tmp, "udisks.log")).read()
fmt_line = next(l for l in log.splitlines() if "Block.Format" in l)
print("formatage :", fmt_line)
assert "/org/freedesktop/UDisks2/block_devices/sdb1" in fmt_line and "exfat" in fmt_line and "NOUVELLE" in fmt_line
assert not _D.can_format(_D.Device({"mountpoints": ["/"], "path": "/dev/vda1"}, {}))[0]
# éjecter une partition de données d'une carte SD / eMMC qui porte aussi le système :
# seulement elle, jamais /boot ni / , et pas de mise hors tension
_sd = _D.list_devices({"blockdevices": [{"name": "mmcblk0", "path": "/dev/mmcblk0", "type": "disk", "rm": True,
    "children": [{"name": "mmcblk0p1", "path": "/dev/mmcblk0p1", "type": "part", "fstype": "vfat", "mountpoints": ["/boot"]},
                 {"name": "mmcblk0p2", "path": "/dev/mmcblk0p2", "type": "part", "fstype": "ext4", "mountpoints": ["/"]},
                 {"name": "mmcblk0p3", "path": "/dev/mmcblk0p3", "type": "part", "fstype": "exfat", "label": "DATA",
                  "mountpoints": ["/run/media/u/DATA"]}]}]})
_data = next(d for d in _sd if d.label == "DATA")
_cmds = _D.eject_cmds(_data, _sd)
assert all("/dev/mmcblk0p3" in c for c in _cmds) and not any("power-off" in c for c in _cmds), _cmds
print("périphériques OK")
w.close()
print("TOUS LES TESTS OK")
shutil.rmtree(tmp, ignore_errors=True)
