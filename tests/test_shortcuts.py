"""Customisable keyboard shortcuts: the editor dialog, conflicts, storage and reset.
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_shortcuts.py"""
import os, sys, tempfile, time
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp)
os.makedirs(os.path.join(tmp, "A"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K; from kestrel import look, shortcuts
K.apply_theme(app, True); look.init_special_dirs()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
fails = []
def check(label, ok):
    print(("OK  " if ok else "FAIL"), label); ok or fails.append(label)
def wait(ms):
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        app.processEvents(); time.sleep(0.002)
A = os.path.join(tmp, "A")
w = K.MainWindow([A], no_session=True); w.resize(1000, 600); w.show(); wait(600)
w.activateWindow(); wait(100)

d = shortcuts.ShortcutsDialog(w, w.acts, w.default_shortcuts, w.settings)
check("toutes les actions listées", d.table.rowCount() == len(w.acts))
d.edits["sidebar"].setKeySequence(QKeySequence("Ctrl+F"))   # déjà « Filtrer le dossier »
check("conflit signalé, enregistrement bloqué", not d.ok.isEnabled() and "Ctrl+F" in d.status.text())
d.edits["sidebar"].setKeySequence(QKeySequence("Ctrl+K"))
check("plus de conflit", d.ok.isEnabled())
r = d.keys.index("up")
d._drop_extra(r, 2)
d._save()
check("raccourci appliqué", w.acts["sidebar"].shortcut() == QKeySequence("Ctrl+K"))
check("raccourci secondaire retiré", w.acts["up"].shortcuts() == [QKeySequence("Alt+Up")])
vis = w.sidebar.isVisible()
QTest.keyClick(w.view().view(), Qt.Key_K, Qt.ControlModifier); wait(200)
check("le nouveau raccourci agit", w.sidebar.isVisible() != vis)
check("seules les actions changées sont enregistrées", sorted(shortcuts.stored(w.settings)) == ["sidebar", "up"])

w2 = K.MainWindow([A], no_session=True); wait(300)
check("retrouvé dans une nouvelle fenêtre", w2.acts["sidebar"].shortcut() == QKeySequence("Ctrl+K"))
w2.close()

d = shortcuts.ShortcutsDialog(w, w.acts, w.default_shortcuts, w.settings)
d._reset(); d._save()
check("valeurs par défaut rétablies", w.acts["sidebar"].shortcut() == QKeySequence("Ctrl+B")
      and len(w.acts["up"].shortcuts()) == 2 and shortcuts.stored(w.settings) == {})

# --- infobulles : elles citent le raccourci actuel, pas celui par défaut
from PySide6.QtCore import QEvent as _QE, QPoint as _QP
from PySide6.QtGui import QHelpEvent as _HE, QKeySequence as _KS
def tip_of(btn):
    QApplication.sendEvent(btn, _HE(_QE.ToolTip, _QP(2, 2), btn.mapToGlobal(_QP(2, 2))))
    return btn.toolTip()
b = w.view().b_back
before = tip_of(b)
w.acts["back"].setShortcuts([_KS("Ctrl+Alt+B")])
after = tip_of(b)
check(f"infobulle mise à jour ({before!r} → {after!r})", before != after and "B" in after.split("(")[-1])
w.acts["back"].setShortcuts([])
check("sans raccourci : pas de parenthèses", tip_of(b) == "Précédent")

print("\nTOUS LES TESTS OK" if not fails else f"\nÉCHEC ({len(fails)})")
sys.stdout.flush(); os._exit(0 if not fails else 1)
