"""The Options window and the short main menu: each setting applies at once, through the same
code as its action. Run: QT_QPA_PLATFORM=offscreen python3 tests/test_options.py"""
import os, sys, tempfile, time
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp)
os.makedirs(os.path.join(tmp, "A"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication, QCheckBox, QRadioButton
from PySide6.QtCore import QSettings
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
w = K.MainWindow([os.path.join(tmp, "A")], no_session=True); w.resize(1000, 600); w.show(); wait(500)

# menu ⋮ : court
w.show_main_menu(w.view().pathbar); wait(200)
pop = [x for x in app.topLevelWidgets() if type(x).__name__ == "ActionPopup" and x.isVisible()][0]
acts = [pop.list.item(i).text() for i in range(pop.list.count()) if pop.list.item(i).text()]
check(f"menu ⋮ court ({len(acts)} commandes) avec Options…", len(acts) <= 12 and "Options…" in acts)
pop.close(); wait(100)

w.acts["options"].trigger(); wait(300)
d = w._options
check("fenêtre Options ouverte", d is not None and d.isVisible() and d.cats.count() == 5)
def page(name):
    d.open_page(name); wait(50); return d.pages.currentWidget()
def switch(pg, text):
    from PySide6.QtWidgets import QLabel
    labels = [l for l in pg.widget().findChildren(QLabel) if l.text() == text]
    lay = pg.widget().layout()
    for i in range(lay.count()):
        row = lay.itemAt(i).layout()
        if row and row.count() == 2 and row.itemAt(0).widget() in labels:
            return row.itemAt(1).widget()
def radio(pg, text):
    return next(r for r in pg.findChildren(QRadioButton) if r.text() == text)

g = page("Général")
switch(g, "Afficher les fichiers cachés").setChecked(True); wait(50)
check("fichiers cachés : réglage et action", w.settings.value("showHidden", False, bool) and w.acts["hidden"].isChecked())
w.split_to(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Horizontal); wait(200)
switch(g, "Mélanger dossiers et fichiers").setChecked(True); wait(50)
check("mélange : appliqué à tous les onglets", all(v.proxy.mixed for p in w.panes for v in p.views()))
a = page("Apparence")
radio(a, "En bas").setChecked(True); wait(100)
check("inspecteur en bas", w.inspector_pos == "bottom")
radio(a, "Clair").setChecked(True); wait(50)
from kestrel import look as _look
check("thème clair enregistré et appliqué tout de suite", w.settings.value("dark", True, bool) is False
      and not _look.T["dark"] and QApplication.instance().palette().base().color().name() == _look.T["base"])
w.set_theme(True)
check("retour au thème sombre", _look.T["dark"])
s = page("Défilement")
radio(s, "Rapide").setChecked(True); wait(50)
check("vitesse rapide : réglage, valeur et action", w.settings.value("scrollSpeed") == "fast"
      and look.SCROLL["step"] == look.SCROLL_SPEEDS["fast"] and w.acts["scrollSpeed_fast"].isChecked())
switch(s, "Défilement animé").setChecked(False); wait(50)
check("défilement animé coupé", not look.SCROLL["smooth"] and not w.settings.value("smoothScroll", True, bool))
w.show_options(); wait(100)
check("une seule fenêtre Options", w._options is d)
d.close(); wait(100)
check("refermée", w._options is None)

# --- langue de l'interface (page Général) : enregistrée pour le prochain démarrage
from kestrel.i18n import tr as _tr
w.show_options(); wait(200)
d = w._options
g = page("general")
radio(g, "English").setChecked(True); wait(50)
check("langue anglaise enregistrée", QSettings("Kestrel", "Kestrel").value("language") == "en")
radio(g, _tr("Automatique (langue du système)")).setChecked(True); wait(50)
check("langue automatique enregistrée", QSettings("Kestrel", "Kestrel").value("language") == "auto")
d.close(); wait(100)

print("\nTOUS LES TESTS OK" if not fails else f"\nÉCHEC ({len(fails)})")
sys.stdout.flush(); os._exit(0 if not fails else 1)
