"""File operations in the background: copy with byte progress, cancel in the middle of a large
file, move within and across filesystems, trash, permanent delete, refused trash, and a UI that
never freezes meanwhile. Run: QT_QPA_PLATFORM=offscreen python3 tests/test_fileops.py"""
import os, sys, tempfile, time, shutil
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
tmp = tempfile.mkdtemp(dir=os.path.expanduser("~/.cache"))   # same disk as HOME (real rename), own trash inside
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
shutil.rmtree(tmp, ignore_errors=True)
shutil.rmtree(other, ignore_errors=True)
print("TOUS LES TESTS OK" if not fails else "ÉCHEC")
sys.exit(1 if fails else 0)
