"""Tree view (10 %) and view levels: expand/collapse by mouse and keyboard, children paths,
rename, live updates in expanded folders, sort order, and an animation on every level step.
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_tree.py"""
import os, sys, tempfile, time
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp)
D = os.path.join(tmp, "Documents")
for d in ("Factures/2025", "Factures/2026", "Photos", "Projets/kestrel/src"): os.makedirs(os.path.join(D, d))
for f in ("Factures/f1.pdf", "Factures/f2.pdf", "Factures/2026/janvier.pdf", "notes.md", "budget.xlsx", "Photos/a.jpg"):
    open(os.path.join(D, f), "w").write("x")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, Qt, QPoint
from PySide6.QtTest import QTest
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K; from kestrel import look
K.apply_theme(app, True); look.init_special_dirs()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
w = K.MainWindow([D]); w.resize(1100, 650); w.show()
def wait(ms):
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        app.processEvents(); time.sleep(0.002)
fails = []
def check(label, ok):
    print(("OK  " if ok else "FAIL"), label); ok or fails.append(label)
wait(1000)
v = w.view()
def names():
    m = v.proxy; out = []
    for r in range(m.rowCount()):
        e = v.model.entry(m.mapToSource(m.index(r, 0)))
        out.append("  " * e.depth + e.name)
    return out
v.set_level(10); wait(400)
check("10 % = Arbre (vue détails, flèches)", v.view() is v.tree and v.name_delegate.tree)
vp = v.tree.viewport()
row = names().index("Factures")
idx = v.proxy.index(row, 0)
ar = v.name_delegate.arrow_rect(idx, v.tree.visualRect(idx))
QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, ar.center()); wait(400)
check("clic sur la flèche déplie Factures", names()[row + 1:row + 5] == ["  2025", "  2026", "  f1.pdf", "  f2.pdf"])
check("le dossier courant n'a pas changé", v.current == D)
r26 = names().index("  2026")
i26 = v.proxy.index(r26, 0)
v.tree.setCurrentIndex(i26); v.tree.setFocus()
QTest.keyClick(v.tree, Qt.Key_Right); wait(300)
check("flèche droite déplie 2026", "    janvier.pdf" in names())
QTest.keyClick(v.tree, Qt.Key_Left); wait(300)
check("flèche gauche replie 2026", "    janvier.pdf" not in names())
QTest.keyClick(v.tree, Qt.Key_Left); wait(300)
cur = v.model.entry(v.proxy.mapToSource(v.tree.currentIndex()))
check("flèche gauche sur un enfant replié remonte au parent", cur is not None and cur.name == "Factures")
# chemins, sélection
i = v.proxy.index(names().index("  f1.pdf"), 0)
check("chemin d'un enfant", v.proxy.path_of(i) == os.path.join(D, "Factures", "f1.pdf"))
v.tree.selectionModel().select(i, v.tree.selectionModel().SelectionFlag.ClearAndSelect | v.tree.selectionModel().SelectionFlag.Rows)
check("sélection d'un enfant", v.selected_paths() == [os.path.join(D, "Factures", "f1.pdf")])
# renommage d'un enfant
ok = v.proxy.setData(i, "facture-1.pdf")
wait(300)
check("renommer un enfant", ok and os.path.exists(os.path.join(D, "Factures", "facture-1.pdf")) and "  facture-1.pdf" in names())
# création externe dans un dossier déplié
open(os.path.join(D, "Factures", "nouveau.txt"), "w").close(); wait(1200)
check("fichier créé dans un dossier déplié apparaît", "  nouveau.txt" in names())
os.remove(os.path.join(D, "Factures", "nouveau.txt")); wait(1200)
check("fichier supprimé dans un dossier déplié disparaît", "  nouveau.txt" not in names())
# tri descendant garde la hiérarchie
v.tree.sortByColumn(0, Qt.DescendingOrder); wait(300)
n = names(); fi = n.index("Factures")
check("tri inverse : enfants toujours sous leur parent", n[fi + 1].startswith("  "))
v.tree.sortByColumn(0, Qt.AscendingOrder); wait(300)
# quitter l'arbre replie tout
v.set_level(20); wait(400)
check("20 % = Liste, plus d'enfants", v.view() is v.listv and not any(x.startswith(" ") for x in names()))
v.set_level(0); wait(400)
check("0 % = Détails sans flèches", v.view() is v.tree and not v.name_delegate.tree)
for lvl, want in ((30, 64), (65, 160), (100, 256)):
    v.set_level(lvl); wait(400)
    check(f"{lvl} % = icônes {want} px", v.view() is v.grid and v.grid_delegate.thumb == want)
# chaque palier visible est animé
res = []
v.set_level(0); wait(500)
for lvl in (10, 20, 30, 65, 100, 65, 30, 20, 10, 0):
    v.set_level(lvl); res.append((lvl, v._transition.isVisible())); wait(450)
check("animation à chaque palier " + str(res), all(a for _, a in res))
# Ctrl+molette : 0 → 10 → 20 → 30 par paliers de 10, puis 30 → 100 par pas de 5
v.set_level(0); seq = [0]
for _ in range(17):
    v.step_level(1); seq.append(v.level)
check("Ctrl+molette vers le haut : 0, 10, 20, 30, 35 … 100", seq == [0, 10, 20] + list(range(30, 101, 5)))
for _ in range(17):
    v.step_level(-1)
check("Ctrl+molette vers le bas revient à 0", v.level == 0)
# taper une lettre de plus sans changer les fichiers affichés redessine quand même (lettres en bleu)
from PySide6.QtCore import QObject, QEvent
class _PaintSpy(QObject):
    n = 0
    def eventFilter(self, o, e):
        if e.type() == QEvent.Paint:
            _PaintSpy.n += 1
        return False
v.navigate(os.path.join(D, "Factures")); v.set_level(0); wait(400)
v.filter.setText("f"); wait(300)          # f1.pdf, f2.pdf (renommé en facture-1.pdf plus haut)
_spy = _PaintSpy(); v.tree.viewport().installEventFilter(_spy); _PaintSpy.n = 0
v.filter.setText("f."); wait(300)
shown = v.proxy.rowCount()
v.filter.setText("f"); wait(300)
check("filtre : vue redessinée quand seules les lettres en bleu changent", _PaintSpy.n > 0 and v.proxy.rowCount() >= shown)
v.tree.viewport().removeEventFilter(_spy); v.filter.setText(""); wait(200)
# compteurs, dossiers dépliés mémorisés, dépôt sur un sous-dossier déplié
v.navigate(D); v.set_level(10); wait(400)
def row_named(name):
    for r in range(v.proxy.rowCount()):
        i = v.proxy.index(r, 0)
        if v.model.entry(v.proxy.mapToSource(i)).name == name:
            return i
v._expanded_memory.clear(); v.model.collapse_all(); wait(200)
before = sum(v._totals)
v.toggle_expand(row_named("Factures")); wait(200)
check("compteurs mis à jour en dépliant", sum(v._totals) > before)
v.toggle_expand(row_named("2026")); wait(200)
v.navigate(os.path.join(D, "Photos")); wait(300)
v.back(); wait(400)
check("dossiers dépliés retrouvés en revenant", "    janvier.pdf" in names())
v.set_level(0); wait(300); v.set_level(10); wait(400)
check("dossiers dépliés retrouvés en revenant à l'Arbre", "    janvier.pdf" in names())
from PySide6.QtCore import QMimeData, QUrl
loose = os.path.join(tmp, "à-ranger.pdf"); open(loose, "w").write("x")
md = QMimeData(); md.setUrls([QUrl.fromLocalFile(loose)])
dst_i = v.proxy.mapToSource(row_named("2025"))
ok = v.model.dropMimeData(md, Qt.MoveAction, -1, -1, dst_i)
end = time.perf_counter() + 5
while time.perf_counter() < end and (w._workers or not os.path.exists(os.path.join(D, "Factures", "2025", "à-ranger.pdf"))):
    app.processEvents(); time.sleep(0.01)   # the operation finished too (its thread stopped)
check("dépôt sur un sous-dossier déplié", ok and os.path.exists(os.path.join(D, "Factures", "2025", "à-ranger.pdf")))
# lettres du filtre à surligner
from kestrel.core import fuzzy_positions
check("surlignage : sous-chaîne", fuzzy_positions("fac", "Factures") == [0, 1, 2])
check("surlignage : lettres dispersées", fuzzy_positions("fpd", "facture.pdf") == [0, 8, 9])
check("surlignage : pas de correspondance", fuzzy_positions("zz", "Factures") == [])
print("TOUS LES TESTS OK" if not fails else "ÉCHEC")
sys.exit(1 if fails else 0)
