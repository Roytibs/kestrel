"""DirModel tests in the real window: live updates (create / rename / delete), hidden files,
drag and drop, rename errors, a huge folder loaded in the background, navigating away during a
load, and the current folder being deleted.

Run headless:  QT_QPA_PLATFORM=offscreen python3 tests/test_dirmodel.py
"""
import os, sys, tempfile
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache",
                  KESTREL_INDEX_ROOTS=tmp)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
A, B = os.path.join(tmp, "A"), os.path.join(tmp, "B")
os.makedirs(os.path.join(A, "sous-dossier")); os.makedirs(B)
for n in ("un.txt", "deux.txt", ".cache-local"): open(os.path.join(A, n), "w").write(n)
big = os.path.join(tmp, "gros"); os.makedirs(big)
for i in range(30000): open(os.path.join(big, f"f{i}.dat"), "w").close()
sys.path.insert(0, src)
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, Qt, QMimeData, QUrl, QElapsedTimer
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import time
# shared CI machines are slower: timing limits are multiplied there (KESTREL_TEST_SLOW=3)
SLOW = float(os.environ.get("KESTREL_TEST_SLOW", "1"))


class QTest:
    """Stand-in for QTest.qWait, which keeps the Python GIL while it waits and so starves the
    model's worker threads (about 100x slower than under the real event loop)."""

    @staticmethod
    def qWait(ms):
        end = time.perf_counter() + ms / 1000
        while time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.002)


import kestrel.app as K; from kestrel import look
K.apply_theme(app, True); look.init_special_dirs()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
w = K.MainWindow([A]); w.resize(1200, 700); w.show(); QTest.qWait(800)
v = w.view(); m = v.model; ok = True
def names():
    p = v.proxy; root = v.tree.rootIndex(); return sorted(p.data(p.index(r, 0, root)) for r in range(p.rowCount(root)))
def check(label, cond, extra=""):
    global ok; ok &= bool(cond); print(("OK  " if cond else "FAIL"), label, extra if not cond else "")

# ---- live updates: the order must always equal a fresh sort of the folder
from kestrel.core import natural_key
D = os.path.join(tmp, "dyn"); os.makedirs(D)
for n in ["b.txt", "d.txt", "f.txt", "photo2.txt", "photo10.txt"]: open(os.path.join(D, n), "w").write("x" * len(n))
os.makedirs(os.path.join(D, "dossier"))
v.navigate(D); QTest.qWait(800)
def ordered():
    p = v.proxy; root = v.tree.rootIndex(); return [p.data(p.index(r, 0, root)) for r in range(p.rowCount(root))]
def live_check(label):
    QTest.qWait(1200); n = ordered()
    e = sorted(n, key=lambda x: (not os.path.isdir(os.path.join(D, x)), natural_key(x)))
    check(label, n == e and len(n) == len(os.listdir(D)), n)
live_check("ordre initial")
open(os.path.join(D, "a.txt"), "w").write("new"); live_check("fichier créé")
os.rename(os.path.join(D, "f.txt"), os.path.join(D, "0-renommé.txt")); live_check("renommé hors Kestrel")
m.setData(m.index(os.path.join(D, "photo2.txt")), "zz.txt"); live_check("renommé dans Kestrel")
os.remove(os.path.join(D, "b.txt")); open(os.path.join(D, "c.txt"), "w").write("c"); live_check("supprimé + créé")
v.navigate(A); QTest.qWait(800)
check("dossier A, fichiers cachés masqués", names() == ["deux.txt", "sous-dossier", "un.txt"], names())
w.acts["hidden"].trigger(); QTest.qWait(300)
check("Ctrl+H montre .cache-local", ".cache-local" in names(), names())
w.acts["hidden"].trigger(); QTest.qWait(300)
check("Ctrl+H les masque à nouveau", ".cache-local" not in names())
# drop: déplacer un.txt dans sous-dossier (dépôt sur l'élément dossier)
md = QMimeData(); md.setUrls([QUrl.fromLocalFile(os.path.join(A, "un.txt"))])
target = m.index(os.path.join(A, "sous-dossier"))
check("dossier accepte le dépôt", bool(m.flags(target) & Qt.ItemIsDropEnabled))
res = m.dropMimeData(md, Qt.MoveAction, -1, -1, target); QTest.qWait(1500)
check("glisser-déposer → déplacé dans sous-dossier", res and os.path.exists(os.path.join(A, "sous-dossier", "un.txt")) and not os.path.exists(os.path.join(A, "un.txt")))
check("la vue s'est mise à jour", names() == ["deux.txt", "sous-dossier"], names())
md2 = QMimeData(); md2.setUrls([QUrl.fromLocalFile(os.path.join(A, "deux.txt"))])
check("dépôt dans le même dossier ignoré", m.dropMimeData(md2, Qt.CopyAction, 0, 0, v.proxy.mapToSource(v.tree.rootIndex())) is False)
md3 = QMimeData(); md3.setUrls([QUrl.fromLocalFile(os.path.join(A, "deux.txt"))])
m.dropMimeData(md3, Qt.CopyAction, -1, -1, m.index(os.path.join(A, "sous-dossier"))); QTest.qWait(1500)
check("copie par dépôt", os.path.exists(os.path.join(A, "sous-dossier", "deux.txt")) and os.path.exists(os.path.join(A, "deux.txt")))
mdd = QMimeData(); mdd.setUrls([QUrl.fromLocalFile(os.path.join(A, "sous-dossier"))])
check("dossier déposé dans lui-même refusé", m.dropMimeData(mdd, Qt.MoveAction, -1, -1, m.index(os.path.join(A, "sous-dossier"))) is False)
# renommage refusé : nom existant
idx = m.index(os.path.join(A, "deux.txt")); msgs = []
m.renameFailed.connect(msgs.append)
check("renommer vers un nom existant refusé", m.setData(idx, "sous-dossier") is False and msgs, msgs)
# boutons latéraux / molette maintenus : seul le clic gauche peut démarrer un glisser-déposer
from PySide6.QtTest import QTest as RealQTest
from PySide6.QtCore import QPoint
v.navigate(A); QTest.qWait(500)
vp = v.tree.viewport(); drags = []
for view in v.folder_views:
    view.startDrag = lambda actions: drags.append(1)
pt = v.tree.visualRect(v.proxy.index(0, 0, v.tree.rootIndex())).center() + QPoint(40, 0)
for button, label in ((Qt.BackButton, "Précédent"), (Qt.ForwardButton, "Suivant"), (Qt.MiddleButton, "molette"),
                      (Qt.LeftButton, "clic gauche")):
    drags.clear()
    v.history, v.hpos = [v.current], 0  # no previous/next folder: the case that used to drag
    v._update_buttons()
    RealQTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, pt); QTest.qWait(50)
    RealQTest.mousePress(vp, button, Qt.NoModifier, pt)
    for dx in range(0, 120, 10):
        RealQTest.mouseMove(vp, pt + QPoint(dx, dx // 2))
    RealQTest.mouseRelease(vp, button, Qt.NoModifier, pt + QPoint(110, 55)); QTest.qWait(100)
    want = button == Qt.LeftButton
    check(f"{label} maintenu + déplacement → glisser-déposer {'démarré' if want else 'ignoré'}", bool(drags) == want)
    w.active_pane.setCurrentIndex(0); v = w.view(); vp = v.tree.viewport()
for view in v.folder_views:
    view.__dict__.pop("startDrag", None)

# gros dossier : chargement asynchrone par lots
clock = QElapsedTimer(); loaded = []
m.directoryLoaded.connect(lambda p: loaded.append((p, clock.elapsed())))
clock.start(); v.navigate(big); t_nav = clock.elapsed(); first = m.rowCount()
while not loaded and clock.elapsed() < 20000: QTest.qWait(20)
QTest.qWait(200)
check(f"30 000 fichiers : navigate() rend la main en {t_nav} ms avec {first} lignes déjà là",
      t_nav < 200 * SLOW, "")
check(f"chargement complet signalé à {loaded[0][1] if loaded else '?'} ms", loaded and m.rowCount() == 30000, m.rowCount())
p = v.proxy; root = v.tree.rootIndex()
check("ordre naturel (f9 avant f10)", [p.data(p.index(r, 0, root)) for r in range(11)] == [f"f{i}.dat" for i in range(11)])
allnames = [p.data(p.index(r, 0, root)) for r in range(p.rowCount(root))]
check("ordre complet identique à un tri neuf", allnames == sorted(allnames, key=natural_key) and len(set(allnames)) == 30000)
# tri changé pendant le chargement : la fusion préparée est écartée, l'ordre reste juste
loaded.clear(); v.navigate(A); QTest.qWait(300); loaded.clear()
v.navigate(big); v.tree.sortByColumn(0, Qt.DescendingOrder)
t_end = time.perf_counter() + 20
while not loaded and time.perf_counter() < t_end: QTest.qWait(20)
QTest.qWait(200)
desc = [p.data(p.index(r, 0, root)) for r in range(p.rowCount(root))]
check("tri décroissant changé en plein chargement", desc == sorted(desc, key=natural_key, reverse=True) and len(desc) == 30000,
      desc[:3])
v.tree.sortByColumn(0, Qt.AscendingOrder); QTest.qWait(200)
# sélection faite pendant le chargement : conservée
loaded.clear(); v.navigate(A); QTest.qWait(300); loaded.clear()
v.navigate(big); r0 = v.proxy.index(3, 0, v.tree.rootIndex()); picked = v.proxy.data(r0)
from PySide6.QtCore import QItemSelectionModel as _ISM
v.tree.selectionModel().select(r0, _ISM.ClearAndSelect | _ISM.Rows)
t_end = time.perf_counter() + 20
while not loaded and time.perf_counter() < t_end: QTest.qWait(20)
QTest.qWait(200)
sel = [v.proxy.data(i) for i in v.tree.selectionModel().selectedRows()]
check(f"sélection gardée pendant le chargement ({picked})", sel == [picked], sel)
# pause maximale de l'interface pendant un chargement complet
loaded.clear(); v.navigate(A); QTest.qWait(300); loaded.clear()
v.tree.selectionModel().clear()
gap, last = 0, time.perf_counter(); v.navigate(big)
t_end = time.perf_counter() + 20
while not loaded and time.perf_counter() < t_end:
    app.processEvents(); now = time.perf_counter(); gap = max(gap, now - last); last = now; time.sleep(0.002)
check(f"pause max de l'interface pendant le chargement : {gap*1000:.0f} ms", gap < 0.25 * SLOW)
# partir pendant un chargement
v.navigate(big); QTest.qWait(5); v.navigate(A); QTest.qWait(1500)
check("navigation pendant un chargement : pas de mélange", names() == ["deux.txt", "sous-dossier"], names()[:5])
# dossier courant supprimé : l'onglet remonte au dossier parent, qui existe
import shutil
os.makedirs(os.path.join(tmp, "éphémère", "x")); v.navigate(os.path.join(tmp, "éphémère")); QTest.qWait(500)
shutil.rmtree(os.path.join(tmp, "éphémère")); QTest.qWait(1500)
check(f"dossier courant supprimé → dossier parent ({v.current})", v.current == tmp and "éphémère" not in names())
print("TOUS LES TESTS OK" if ok else "ÉCHEC")
sys.exit(0 if ok else 1)
