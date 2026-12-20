"""The Options window and the short main menu: each setting applies at once, through the same
code as its action. Run: QT_QPA_PLATFORM=offscreen python3 tests/test_options.py"""
import os, sys, tempfile, time
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp,
                  XDG_DATA_HOME=tmp + "/share", KESTREL_FM1_SERVICE=f"org.kestrel.Test.FM{os.getpid()}")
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
radio(g, "English").setChecked(True); wait(50)
check("anglais choisi : bouton Redémarrer proposé", d.restart_btn.isVisibleTo(d))
radio(g, "Français").setChecked(True); wait(50)
check("français (langue en cours) : pas de bouton Redémarrer", not d.restart_btn.isVisibleTo(d))
d.close(); wait(100)

# relaunch command: works outside the dev launcher's environment (no PYTHONPATH, other folder)
import subprocess as _sp
cmd, env = K.MainWindow.launch_command()
env.pop("QT_QPA_PLATFORM", None)
out = _sp.run(cmd + ["--version"], env=env, cwd="/", capture_output=True, text=True, timeout=60)
check(f"commande de relance : {out.stdout.strip() or out.stderr.strip()[-80:]}", out.returncode == 0 and "Kestrel" in out.stdout)
# restart: the window closes (session saved) and Kestrel starts again with the right arguments
launched = []
w2 = K.MainWindow([os.path.join(tmp, "A")], no_session=True); w2.show(); wait(200)
w2._launch = lambda args, keep_language=True: launched.append((args, keep_language)) or True
w2.restart(); wait(100)
check("redémarrage : fenêtre fermée", not w2.isVisible())
check(f"redémarrage : relancée avec ses dossiers {launched}",
      launched == [(["--no-session", os.path.join(tmp, "A")], False)])

# ===== dialogs left open across a theme change, and a theme changed by another process
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QFrame, QLabel
from kestrel import look as _look
from kestrel.properties import PropertiesDialog
from kestrel.shortcuts import ShortcutsDialog as ShortcutDialog
from kestrel.views import ResultItem
w.set_theme(True); wait(50)
open(os.path.join(tmp, "A", "f.txt"), "w").write("x")
pd = PropertiesDialog(w, [os.path.join(tmp, "A", "f.txt")]); pd.show(); wait(300)
sd = ShortcutDialog(w, w.acts, w.default_shortcuts, w.settings); sd.show(); wait(200)
ri = ResultItem(["a", "b"]); ri.dim_columns = (1,)
def fg(widget):
    widget.ensurePolished(); return widget.palette().color(QPalette.WindowText).name()
seps = [f for f in pd.findChildren(QFrame) if f.objectName() == "formSep"]
check("séparateurs des Propriétés stylés", bool(seps) and fg(seps[0]) == _look.T["border"].lower())
w.set_theme(False); wait(100)
check("séparateurs des Propriétés au thème clair", fg(seps[0]) == _look.T["border"].lower())
check("ligne d'état des raccourcis au thème clair", fg(sd.status) == _look.T["dim"].lower())
more = [sd.table.item(r, 2) for r in range(sd.table.rowCount()) if sd.table.item(r, 2) is not None]
check("raccourcis secondaires au thème clair", more and more[0].foreground().color().name() == _look.T["dim"].lower())
check("colonnes grisées des résultats au thème clair", ri.data(1, Qt.ForegroundRole).name() == _look.T["dim"].lower())
pd.close(); sd.close()
QSettings("Kestrel", "Kestrel").setValue("dark", True)   # what another Kestrel process writes
w.activateWindow(); wait(100)
w.changeEvent(QEvent(QEvent.ActivationChange)) if not w.isActiveWindow() else None
if w.isActiveWindow():
    wait(100)
    check("thème d'une autre fenêtre Kestrel repris à l'activation", bool(_look.T.get("dark")))
else:
    print("--   activation indisponible ici : reprise du thème non testée")

# explorateur par défaut : org.freedesktop.FileManager1 (« Afficher dans le dossier » de Firefox),
# sous un nom de service de test
from kestrel import fm1
check("URI file:// décodée", fm1.to_path("file:///a/b%20%C3%A9.pdf") == "/a/b é.pdf" and fm1.to_path("https://x/y") is None)
D = os.path.join(tmp, "dl"); os.makedirs(D); open(os.path.join(D, "f é.pdf"), "w").close()
n0 = w.active_pane.bar.count()
w.handle_fm1("items", [os.path.join(D, "f é.pdf")]); wait(1500)
check("ShowItems : nouvel onglet sur le dossier, fichier sélectionné",
      w.active_pane.bar.count() == n0 + 1 and w.view().current == D
      and [os.path.basename(p) for p in w.view().selected_paths()] == ["f é.pdf"])
w.handle_fm1("folders", [D, os.path.join(tmp, "absent")]); wait(300)
check("ShowFolders : le dossier s'ouvre, l'absent est ignoré", w.active_pane.bar.count() == n0 + 2)
os.makedirs(tmp + "/share/applications")
open(tmp + "/share/applications/kestrel.desktop", "w").write("[Desktop Entry]\nType=Application\nName=K\nExec=true\n")
os.makedirs(tmp + "/.config", exist_ok=True)
open(tmp + "/.config/mimeapps.list", "w").write("[Default Applications]\ninode/directory=kestrel.desktop\n"
                                                 "text/plain=a.desktop\n[Added Associations]\n"
                                                 "inode/directory=kestrel.desktop;b.desktop;\n")
w.set_default_file_manager(True, quiet=True)
svc = open(fm1.service_file()).read() if os.path.exists(fm1.service_file()) else ""
check("option activée : fichier d'activation D-Bus avec --dbus-service",
      f"Name={fm1.SERVICE}" in svc and "-m kestrel --dbus-service" in svc)
if fm1.QDBusConnection.sessionBus().isConnected():
    check("option activée : Kestrel tient le service", fm1.owner() == fm1.QDBusConnection.sessionBus().baseService())
w.set_default_file_manager(False, quiet=True)
check("option désactivée : fichier retiré, association des dossiers rendue",
      not os.path.exists(fm1.service_file())
      and open(tmp + "/.config/mimeapps.list").read() == "[Default Applications]\ntext/plain=a.desktop\n"
                                                         "[Added Associations]\ninode/directory=b.desktop;\n")
check("option désactivée : service libéré", fm1.owner() == "")

print("\nTOUS LES TESTS OK" if not fails else f"\nÉCHEC ({len(fails)})")
sys.stdout.flush(); os._exit(0 if not fails else 1)
