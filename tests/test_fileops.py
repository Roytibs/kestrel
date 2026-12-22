"""File operations in the background: copy with byte progress, cancel in the middle of a large
file, move within and across filesystems, trash, permanent delete, refused trash, and a UI that
never freezes meanwhile. Run: QT_QPA_PLATFORM=offscreen python3 tests/test_fileops.py"""
import os, stat, sys, threading, tempfile, time, shutil
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
import atexit, glob, shutil
for old in glob.glob(os.path.expanduser("~/.cache/kestrel-test-*")):   # left by an interrupted run
    shutil.rmtree(old, ignore_errors=True)
tmp = tempfile.mkdtemp(prefix="kestrel-test-", dir=os.path.expanduser("~/.cache"))   # same disk as HOME (real rename), own trash inside
atexit.register(shutil.rmtree, tmp, True)
other = tempfile.mkdtemp()   # usually another filesystem (tmpfs): move = copy + delete
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache",
                  XDG_DATA_HOME=tmp + "/.local/share", KESTREL_INDEX_ROOTS=tmp)
os.makedirs(tmp + "/.local/share")
A = os.path.join(tmp, "A"); B = os.path.join(tmp, "B"); os.makedirs(A); os.makedirs(B)
with open(os.path.join(A, "gros.bin"), "wb") as f: f.truncate(0); f.write(os.urandom(1 << 20) * 600)   # 600 Mo
big = os.path.join(A, "arbre")
for i in range(40):
    d = os.path.join(big, f"d{i}"); os.makedirs(d)
    for j in range(250): open(os.path.join(d, f"f{j}"), "w").write("x" * 100)       # 10 000 fichiers
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import QSettings, QTimer, QElapsedTimer
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K; from kestrel import look
K.apply_theme(app, True); look.init_special_dirs()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = K.MainWindow([A]); w.resize(900, 500); w.show()
fails = []
def check(label, ok):
    print(("OK  " if ok else "FAIL"), label); ok or fails.append(label)
# horloge : la plus longue pause de la boucle d'événements (un minuteur de 5 ms qui note ses retards)
gap = [0.0]; last = [time.perf_counter()]
def beat():
    now = time.perf_counter(); gap[0] = max(gap[0], now - last[0]); last[0] = now
hb = QTimer(); hb.timeout.connect(beat); hb.start(5)
def run_until(cond, timeout=60):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end and not cond():
        app.processEvents(); time.sleep(0.002)
def busy(): return bool(w._workers)
run_until(lambda: False, 1.0)
v = w.view()
def op(label, fn, cond_done=lambda: not busy(), timeout=60):
    gap[0] = 0; last[0] = time.perf_counter()
    t0 = time.perf_counter(); fn(); call = time.perf_counter() - t0
    run_until(lambda: False, 0.05); run_until(cond_done, timeout)
    print(f"     {label} : appel {1000*call:.0f} ms, pause max de l'interface {1000*gap[0]:.0f} ms, durée {time.perf_counter()-t0:.1f} s")
    return gap[0]
# 1. copie annulée au milieu d'un gros fichier
def start_copy():
    w.run_op("copy", [os.path.join(A, "gros.bin")], B)
    worker = w._workers[-1][1]
    def cancel():
        if worker._done_bytes > 50 << 20: worker.cancelled = True
        else: QTimer.singleShot(5, cancel)
    QTimer.singleShot(5, cancel)
    start_copy.worker = worker
op("copie annulée", start_copy)
wk = start_copy.worker
check(f"annulation en plein fichier (arrêtée à {wk._done_bytes >> 20} Mo sur 600)", wk._done_bytes < 590 << 20)
check("pas de fichier partiel laissé", not os.listdir(B))
# 2. copie complète, progression par octets
prog = []
def full_copy():
    w.run_op("copy", [os.path.join(A, "gros.bin")], B); w._workers[-1][1].progress.connect(lambda i, n, s: prog.append(i))
g = op("copie 600 Mo", full_copy)
check("copie complète identique", os.path.getsize(os.path.join(B, "gros.bin")) == 600 << 20)
check(f"progression par octets ({len(set(prog))} valeurs distinctes)", len(set(prog)) > 20)
check("interface fluide pendant la copie (< 100 ms)", g < 0.1)
# 2b. fenêtre de transfert : débit, quantité, fichiers ; pause
from kestrel.opdialog import FileOpDialog
samples = []
def paused_copy():
    w.run_op("copy", [os.path.join(A, "gros.bin")], B)
    wk = w._workers[-1][1]; wk.stats.connect(lambda st: samples.append((time.perf_counter(), st[0])))
    paused_copy.wk = wk
    def pause():
        if wk._done_bytes > 100 << 20:
            d = [x for x in w.findChildren(FileOpDialog)][-1]; paused_copy.dlg = d
            d._toggle_pause(); paused_copy.at = wk._done_bytes
            QTimer.singleShot(600, lambda: (setattr(paused_copy, "after", wk._done_bytes), d._toggle_pause()))
        else:
            QTimer.singleShot(5, pause)
    QTimer.singleShot(5, pause)
os.remove(os.path.join(B, "gros.bin"))
op("copie avec pause", paused_copy)
d = paused_copy.dlg
check(f"pause : rien copié pendant 0,6 s ({(paused_copy.after - paused_copy.at) >> 20} Mo)",
      paused_copy.after - paused_copy.at <= paused_copy.wk.CHUNK)
check("fenêtre : quantité, débit et fichiers affichés", "sur 600" in d.amount.text() or "Mo sur" in d.amount.text())
check(f"pourcentage affiché ({d.percent.text()})", d.percent.text().endswith(" %") and d.windowTitle().startswith(d.percent.text()))
check(f"statistiques reçues en continu ({len(samples)})", len(samples) >= 3 and samples[-1][1] == 600 << 20)
# 3. déplacement vers un autre disque (copie + suppression)
g = op("déplacement entre disques", lambda: w.run_op("move", [os.path.join(B, "gros.bin")], other))
check("déplacé entre disques", os.path.exists(os.path.join(other, "gros.bin")) and not os.path.exists(os.path.join(B, "gros.bin")))
# 4. déplacement sur le même disque (renommage)
g = op("déplacement même disque", lambda: w.run_op("move", [big], B))
check("déplacé sur le même disque", os.path.isdir(os.path.join(B, "arbre")) and not os.path.exists(big))
# 5. corbeille d'un gros dossier
v.navigate(B); run_until(lambda: False, 0.5)
g = op("corbeille 10 000 fichiers", lambda: w.run_op("trash", [os.path.join(B, "arbre")]))
check("mis à la corbeille", not os.path.exists(os.path.join(B, "arbre"))
      and os.path.isdir(os.path.join(tmp, ".local/share/Trash/files/arbre")))
check("interface fluide pendant la mise à la corbeille (< 100 ms)", g < 0.1)
# 6. suppression définitive du même dossier
trashed = os.path.join(tmp, ".local/share/Trash/files/arbre")
g = op("suppression 10 000 fichiers", lambda: w.run_op("delete", [trashed]))
check("supprimé définitivement", not os.path.exists(trashed))
check("interface fluide pendant la suppression (< 100 ms)", g < 0.1)
# 7. ce qui ne peut pas aller à la corbeille est proposé en suppression définitive
os.remove(os.path.join(other, "gros.bin"))
ro = os.path.join(B, "refus.txt"); open(ro, "w").close()
from PySide6.QtCore import QFile
QFile.moveToTrash = staticmethod(lambda p: False)       # la corbeille refuse
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(1), QMessageBox.Yes)[1])
g = op("corbeille refusée", lambda: w.run_op("trash", [ro]), lambda: not busy() and not os.path.exists(ro), timeout=10)
check("corbeille refusée : question posée puis suppression définitive", bool(asked) and not os.path.exists(ro))
# 7b. petite copie (plus courte que le délai d'affichage) : aucune fenêtre ne doit rester
from kestrel.opdialog import FileOpDialog
with open(os.path.join(A, "photo.jpg"), "wb") as fh:
    fh.write(os.urandom(1 << 20))
op("petite copie", lambda: w.run_op("copy", [os.path.join(A, "photo.jpg")], B))
run_until(lambda: False, 1.0)   # au-delà des 0,4 s du minuteur d'affichage
stuck = [d for d in w.findChildren(FileOpDialog) if d.isVisible()]
check("petite copie : pas de fenêtre de progression restée ouverte", not stuck and os.path.exists(os.path.join(B, "photo.jpg")))
# 7c. fermer la fenêtre pendant une copie : question, puis annulation propre
for f in os.listdir(B):
    if f.startswith("gros"):
        os.remove(os.path.join(B, f))
w.run_op("copy", [os.path.join(A, "gros.bin")], B)
wk = w._workers[-1][1]
wk.paused = True   # held in the middle (from the page cache the copy takes a fraction of a second)
run_until(lambda: wk._done_bytes > 0, 10)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
w.close(); run_until(lambda: False, 0.1)
check("fermeture refusée : fenêtre et copie continuent", w.isVisible() and bool(w._workers))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w.close(); run_until(lambda: False, 0.3)
th = [t for t, _w, _b in w._workers]
check("fermeture acceptée : copie annulée, fil arrêté, pas de fichier partiel",
      not w.isVisible() and wk.cancelled and all(t.isFinished() for t in th)
      and not os.path.exists(os.path.join(B, "gros.bin")))
# 8. menu contextuel sans attendre kdeconnect-cli
t0 = time.perf_counter(); w._kdeconnect_devices(); dt = time.perf_counter() - t0
check(f"liste KDE Connect lue sans attendre ({1000*dt:.1f} ms)", dt < 0.05)
# 9. pièges des opérations (December 2026 bug hunt)
from kestrel.core import FileOpWorker, natural_key
R = os.path.join(tmp, "piege"); os.makedirs(R + "/real/sub")
for i in range(3):
    open(os.path.join(R, "real", f"p{i}.txt"), "w").write("précieux")
os.symlink("real", R + "/link"); os.symlink("real/sub", R + "/inner")
for op, dst in (("move", R + "/link"), ("copy", R + "/inner"), ("move", R + "/inner")):
    wk = FileOpWorker(op, [R + "/real"], dst); errs = []; wk.done.connect(errs.extend); wk.run()
    check(f"{op} d'un dossier dans un lien vers lui-même ({os.path.basename(dst)}) : refusé, rien perdu",
          errs and sorted(os.listdir(R + "/real")) == ["p0.txt", "p1.txt", "p2.txt", "sub"]
          and os.listdir(R + "/real/sub") == [])
os.mkfifo(R + "/pipe"); os.makedirs(R + "/out")
wk = FileOpWorker("copy", [R + "/pipe"], R + "/out"); done = []
th = threading.Thread(target=lambda: (wk.run(), done.append(1))); th.start(); th.join(5)
check("copie d'un tube nommé : ne bloque pas", done == [1] and stat.S_ISFIFO(os.lstat(R + "/out/pipe").st_mode))
os.remove(R + "/pipe")
check("tri : exposants et chiffres cerclés sans erreur, accents avec leur lettre",
      sorted(["zèbre", "École", "Eric", "orange", "Œuvre", "cm2²", "①"], key=natural_key)
      == ["①", "cm2²", "École", "Eric", "Œuvre", "orange", "zèbre"])
# renommage par lot interrompu sur une rotation a→b→c→a : chaque fichier retrouve son nom et son contenu
from kestrel.core import BatchRenameDialog
RB = os.path.join(tmp, "rotation"); os.makedirs(RB)
for n in "abc":
    open(os.path.join(RB, n), "w").write("contenu " + n)
dlg = BatchRenameDialog(w, [os.path.join(RB, n) for n in "abc"]); dlg._new = ["b", "c", "a"]
real_rename, calls = os.rename, []
def flaky(src, dst):
    calls.append(1)
    if ".kestrel-tmp" in src and len(calls) == 6:   # 3 to temporary names, then the 3rd final rename
        raise OSError(28, "No space left on device")
    real_rename(src, dst)
QMessageBox.critical = staticmethod(lambda *a, **k: None)
os.rename = flaky
try:
    dlg.apply()
finally:
    os.rename = real_rename
check("renommage par lot interrompu : noms et contenus d'origine",
      {n: open(os.path.join(RB, n)).read() for n in sorted(os.listdir(RB))} == {n: "contenu " + n for n in "abc"})
# zip : deux noms non UTF-8 restent deux fichiers
from kestrel import archive
ZD = os.path.join(tmp, "zipnoms"); os.makedirs(ZD)
for b, c in ((b"caf\xe9.txt", "1"), (b"caf\xe8.txt", "2")):
    open(os.path.join(os.fsencode(ZD), b), "w").write(c)
import zipfile
archive.compress([ZD], os.path.join(tmp, "noms.zip"), "zip")
names = zipfile.ZipFile(os.path.join(tmp, "noms.zip")).namelist()
check(f"zip : noms non UTF-8 distincts ({names})", len([n for n in names if n.endswith(".txt")]) == 2)
# renommer en changeant seulement la casse, sur un disque qui ignore la casse (clé USB FAT) :
# le nouveau nom y désigne le même fichier, ce n'est pas un conflit. Simulé par un lien physique.
from kestrel.core import name_taken
CI = os.path.join(tmp, "casse"); os.makedirs(CI); open(CI + "/Photo.JPG", "w").close()
os.link(CI + "/Photo.JPG", CI + "/photo.jpg"); open(CI + "/autre.jpg", "w").close()
check("casse seule sur le même fichier : pas un conflit ; un autre fichier : conflit",
      not name_taken(CI + "/Photo.JPG", CI + "/photo.jpg") and name_taken(CI + "/Photo.JPG", CI + "/autre.jpg")
      and not name_taken(CI + "/Photo.JPG", CI + "/neuf.jpg"))
# archives : deux fichiers de même nom venant d'une recherche restent deux fichiers ;
# un dossier illisible arrête la compression au lieu de manquer en silence ; fichier daté de 1970
AR = os.path.join(tmp, "arch"); os.makedirs(AR + "/a"); os.makedirs(AR + "/b")
open(AR + "/a/README.md", "w").write("a"); open(AR + "/b/README.md", "w").write("b")
archive.compress([AR + "/a/README.md", AR + "/b/README.md"], AR + "/r.zip", "zip")
check("zip : deux README.md de dossiers différents gardés",
      sorted(zipfile.ZipFile(AR + "/r.zip").namelist()) == ["a/README.md", "b/README.md"])
os.makedirs(AR + "/p/secret"); open(AR + "/p/secret/f", "w").write("x"); os.chmod(AR + "/p/secret", 0)
for fmt in ("zip", "tar.gz"):
    try:
        archive.compress([AR + "/p"], AR + "/p." + fmt, fmt); ok = False
    except OSError:
        ok = not os.path.exists(AR + "/p." + fmt)
    check(f"{fmt} : un dossier illisible arrête la compression", ok)
os.chmod(AR + "/p/secret", 0o755)
os.utime(AR + "/p/secret/f", (0, 0))
archive.compress([AR + "/p"], AR + "/vieux.zip", "zip")
check("zip : fichier daté d'avant 1980 accepté", "p/secret/f" in zipfile.ZipFile(AR + "/vieux.zip").namelist())
old = os.umask(0o022)
with zipfile.ZipFile(AR + "/multi.zip", "w") as zf:
    zf.writestr("x.txt", "x"); zf.writestr("y.txt", "y")
r = archive.extract(AR + "/multi.zip", AR + "/out")
os.umask(old)
check(f"extraction : dossier créé avec les droits habituels ({oct(os.stat(r).st_mode & 0o777)})", os.stat(r).st_mode & 0o777 == 0o755)
# Suppr dans la corbeille : suppression définitive, avec son .trashinfo
from kestrel.core import trash_info
TR = os.path.join(tmp, "Trash"); os.makedirs(TR + "/files"); os.makedirs(TR + "/info")
open(TR + "/files/z.txt", "w").close(); open(TR + "/info/z.txt.trashinfo", "w").write("[Trash Info]\nPath=/x/z.txt\n")
check("élément de la corbeille reconnu", trash_info(TR + "/files/z.txt") == TR + "/info/z.txt.trashinfo"
      and not trash_info(os.path.join(tmp, "z.txt")))
wk = FileOpWorker("delete", [TR + "/files/z.txt"]); wk.run()
check("supprimé de la corbeille avec son .trashinfo", not os.listdir(TR + "/files") and not os.listdir(TR + "/info"))
# 10. the trash: every drive's trash in one view, original names and folders, restore, empty
from kestrel import trash as _trash
from PySide6.QtCore import QModelIndex
from datetime import datetime as _dt
HT = _trash.home_trash(); shutil.rmtree(HT, ignore_errors=True)
DRIVE = os.path.join(other, "drive")   # another drive's top folder (its trash: .Trash-<uid>)
DT = os.path.join(DRIVE, ".Trash-" + str(os.getuid()))
_trash._mount_points = lambda: ["/", DRIVE]
def trashed(trash, stored, orig, when, data="x", is_dir=False):
    os.makedirs(trash + "/files", exist_ok=True); os.makedirs(trash + "/info", exist_ok=True)
    p = os.path.join(trash, "files", stored)
    if is_dir:
        os.makedirs(p); open(os.path.join(p, "inside.txt"), "w").write(data)
    else:
        open(p, "w").write(data)
    open(os.path.join(trash, "info", stored + ".trashinfo"), "w").write(
        f"[Trash Info]\nPath={_trash.encode_path(orig)}\nDeletionDate={when}\n")
    return p
R = os.path.join(tmp, "R"); os.makedirs(R)
t1 = trashed(HT, "rapport.txt", os.path.join(R, "rapport.txt"), "2026-12-20T10:00:00", "v1")
t2 = trashed(HT, "rapport.txt.2", os.path.join(R, "rapport.txt"), "2026-12-21T11:30:00", "v2")
t3 = trashed(HT, "photos", os.path.join(R, "gone", "photos"), "2026-12-19T09:00:00", is_dir=True)
t4 = trashed(DT, "vidéo é.mkv", "films/vidéo é.mkv", "2026-12-22T08:15:00", "v4")   # relative to the drive
open(os.path.join(R, "rapport.txt"), "w").write("present")   # the original name is taken again
check("corbeilles : celle de l'autre disque trouvée", [t for t, _ in _trash.other_trashes()] == [DT])
w2 = K.MainWindow([_trash.home_files()]); w2.resize(1100, 500); w2.show(); run_until(lambda: False, 0.5)
v = w2.view()
rows = {}
for r in range(v.proxy.rowCount()):
    ix = v.proxy.index(r, 0)
    rows[v.proxy.path_of(ix)] = [v.proxy.data(v.proxy.index(r, c)) for c in (0, 2, 4)]
check(f"vue corbeille : les deux corbeilles réunies ({len(rows)} éléments)", set(rows) == {t1, t2, t3, t4})
check("vue corbeille : noms d'origine", rows[t2][0] == "rapport.txt" and rows[t4][0] == "vidéo é.mkv")
check(f"vue corbeille : emplacement d'origine ({rows[t4][1]})",
      rows[t1][1].endswith("R") and rows[t4][1].endswith(os.path.join("drive", "films")))
check(f"vue corbeille : date de suppression ({rows[t2][2]})", rows[t2][2] == "21/12/2026 11:30")
check("vue corbeille : en-têtes", [v.proxy.headerData(c, K.Qt.Horizontal) for c in (2, 4)]
      == ["Emplacement d'origine", "Supprimé le"])
check("vue corbeille : colonnes Emplacement et Supprimé le visibles",
      not v.tree.isColumnHidden(2) and not v.tree.isColumnHidden(4))
check("vue corbeille : barre avec compte, pas de renommage ni de dépôt",
      v.trash_bar.isVisible() and "4 éléments" in v.trash_lbl.text() and not v.b_restore.isEnabled()
      and not (v.model.flags(v.model.index(0, 0)) & K.Qt.ItemIsEditable)
      and not (v.model.flags(QModelIndex()) & K.Qt.ItemIsDropEnabled))
check("chemin affiché : Corbeille", [b[0] for b in v.pathbar._buttons] == ["Corbeille"])
v.select_names([os.path.basename(t1)]); run_until(lambda: False, 0.1)
_menu = [a.text() for a in w2._file_menu_items(v, w2) if a is not None]
check(f"menu de la corbeille : Restaurer en premier ({_menu[:2]})", _menu[0] == "Restaurer" and "Couper" not in _menu)
# restore: back in place, a taken name gets another one, a missing folder is recreated
w2.restore_trash([t1, t2, t3, t4]); run_until(lambda: False, 0.5)
check("restauré : nom pris, renommé", open(os.path.join(R, "rapport (2).txt")).read() == "v1"
      and open(os.path.join(R, "rapport (3).txt")).read() == "v2"
      and open(os.path.join(R, "rapport.txt")).read() == "present")
check("restauré : dossier d'origine recréé", os.path.isfile(os.path.join(R, "gone", "photos", "inside.txt")))
check("restauré : élément de l'autre disque à sa place",
      open(os.path.join(DRIVE, "films", "vidéo é.mkv")).read() == "v4")
check("restauré : fiches .trashinfo retirées, vue vidée",
      not os.listdir(HT + "/info") and not os.listdir(DT + "/info") and v.proxy.rowCount() == 0)
# empty: every trash, after confirmation
t5 = trashed(HT, "a.txt", os.path.join(R, "a.txt"), "2026-12-22T09:00:00")
t6 = trashed(DT, "b", "b", "2026-12-22T09:00:00", is_dir=True)
open(os.path.join(HT, "info", "orphan.trashinfo"), "w").write("[Trash Info]\nPath=/x\n")
asked = []
QMessageBox.warning = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Yes)[1])
w2.empty_trash(); run_until(lambda: not w2._workers, 30); run_until(lambda: False, 0.3)
check("vider : confirmation demandée", asked and "2 éléments" in asked[0])
check("vider : toutes les corbeilles vidées, fiches orphelines comprises",
      not os.listdir(HT + "/files") and not os.listdir(DT + "/files")
      and not os.listdir(HT + "/info") and not os.listdir(DT + "/info") and _trash.is_empty())
w2.empty_trash()
check("vider une corbeille vide : rien à confirmer", len(asked) == 1)
w2.close()

shutil.rmtree(tmp, ignore_errors=True)
shutil.rmtree(other, ignore_errors=True)
print("TOUS LES TESTS OK" if not fails else "ÉCHEC")
sys.exit(1 if fails else 0)
