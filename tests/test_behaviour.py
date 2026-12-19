"""Tab and rename behaviour: closing the last tab of the left pane in split view, Ctrl+Shift+T
restoring the back/forward history (and the closed-tab list's limit), batch rename of a whole
folder skipping hidden files, and the "Go to" index exclusion rules.
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_behaviour.py"""
import os, sys, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp)
for d in ("A/sous", "B", "C", "dev/projet", "run/x", ".local/share/Trash/files/jeté"):
    os.makedirs(os.path.join(tmp, d))
for f in ("a.txt", "b.txt", ".cache-perso"):
    open(os.path.join(tmp, "C", f), "w").close()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtCore import QSettings, Qt
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K; from kestrel import look
K.apply_theme(app, True); look.init_special_dirs()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
fails = []
def check(label, ok):
    print(("OK  " if ok else "FAIL"), label); ok or fails.append(label)
def wait(ms):
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        app.processEvents(); time.sleep(0.002)
A, B, C = (os.path.join(tmp, x) for x in "ABC")
w = K.MainWindow([A], no_session=True); w.resize(1000, 600); w.show(); wait(600)

# --- dernier onglet du panneau gauche en vue scindée
w.split_to(Qt.Horizontal); wait(200)
right = w.panes[1]
right.current_view().navigate(B); wait(200)
right.new_tab(C); wait(200)
right.views()[0].navigate(A); right.views()[0].navigate(B); wait(200)   # historique A → B
left = w.panes[0]
check("deux panneaux, un onglet à gauche", left.count() == 1 and right.isVisible() and right.count() == 2)
left.user_close_tab(0); wait(300)
check("fermer le dernier onglet de gauche ferme la scission", not right.isVisible())
check("les onglets de droite passent à gauche", [v.current for v in left.views()] == [B, C])
check("leur historique est gardé", left.views()[0].history[-2:] == [A, B])
check("Kestrel reste ouvert", w.isVisible())

# --- Ctrl+Maj+T rend l'historique
v = left.views()[1]
v.navigate(A); v.navigate(os.path.join(A, "sous")); wait(200)
hist = list(v.history)
left.user_close_tab(1); wait(200)
w.reopen_tab(); wait(300)
nv = w.view()
check("onglet rouvert sur le bon dossier", nv.current == os.path.join(A, "sous"))
check("historique Précédent / Suivant rendu", nv.history == hist and nv.b_back.isEnabled())
for i in range(40):
    w.remember_closed(nv)
check("liste des onglets fermés limitée à 25", len(w.closed_tabs) == 25)

# --- renommage par lot sans sélection : pas les fichiers cachés masqués
seen = {}
class FakeDialog:
    def __init__(self, parent, paths): seen["paths"] = paths; self.renamed = []
    def exec(self): return QDialog.Rejected
K.BatchRenameDialog = FakeDialog
nv.navigate(C); wait(300); nv.tree.clearSelection()
w.batch_rename()
check("renommage par lot : fichiers cachés exclus s'ils sont masqués",
      sorted(map(os.path.basename, seen["paths"])) == ["a.txt", "b.txt"])
w.acts["hidden"].setChecked(True); w.toggle_hidden(True); wait(200)
w.batch_rename()
check("…et inclus s'ils sont affichés", ".cache-perso" in map(os.path.basename, seen["paths"]))

# --- index « Aller à »
from kestrel.indexer import skip_dir
check("~/dev et ~/run sont indexés", not skip_dir(os.path.join(tmp, "dev"), "dev") and not skip_dir(os.path.join(tmp, "run"), "run"))
check("/dev, /proc et /run ne sont pas parcourus", skip_dir("/dev", "dev") and skip_dir("/proc", "proc") and skip_dir("/run", "run"))
check("/run/media est parcouru", not skip_dir("/run/media", "media"))
check("la corbeille n'est pas parcourue", skip_dir(os.path.join(tmp, ".local/share/Trash"), "Trash")
      and skip_dir("/media/disque/.Trash-1000", ".Trash-1000"))
# --- interrupteurs du menu : l'état affiché suit l'état réel
v = w.view()
v.set_level(10); wait(300); w.sync_action_states()
check("menu : mode arbre coché, détails non", w.acts["treemode"].isChecked() and not w.acts["details"].isChecked())
w.toggle_sidebar(False); v.set_locked(True); w.sync_action_states()
check("menu : barre latérale décochée, onglet verrouillé coché",
      not w.acts["sidebar"].isChecked() and w.acts["locktab"].isChecked())
w.toggle_sidebar(True); v.set_locked(False); v.set_level(0); wait(300)

print("TOUS LES TESTS OK" if not fails else "ÉCHEC")
sys.exit(1 if fails else 0)
