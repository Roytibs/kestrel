"""The Options window and the short main menu: each setting applies at once, through the same
code as its action. Run: QT_QPA_PLATFORM=offscreen python3 tests/test_options.py"""
import os, sys, tempfile, time
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
os.environ["KESTREL_NO_PORTAL_RESTART"] = "1"   # runs in the user's session: leave its portal alone
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp,
                  XDG_DATA_HOME=tmp + "/share", KESTREL_FM1_SERVICE=f"org.kestrel.Test.FM{os.getpid()}",
                  KESTREL_SERVICE=f"org.kestrel.Test.K{os.getpid()}")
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
w2._start_kestrel = lambda args, keep_language=True: launched.append((args, keep_language)) or True
w2.restart(); wait(100)
check("redémarrage : fenêtre fermée", not w2.isVisible())
check(f"redémarrage : relancée avec ses dossiers {launched}",
      launched == [(["--no-session", os.path.join(tmp, "A")], False)])
# the window's mixins must not define the same method: one would silently replace the other
# (1.5.25–1.5.28: MainWindow._launch, the relaunch, took the place of the file menu's "Open with")
own = {}
for base in K.MainWindow.__mro__[1:]:
    if base.__module__.startswith("kestrel."):
        for name, val in vars(base).items():
            if callable(val) and not name.startswith("__"):
                own.setdefault(name, []).append(base.__name__)
for name, val in vars(K.MainWindow).items():
    if callable(val) and not name.startswith("__") and name in own:
        own[name].append("MainWindow")
clash = {n: c for n, c in own.items() if len(c) > 1}
check(f"pas de méthode définie deux fois dans la fenêtre et ses mixins {clash or ''}", not clash)
# "Open with": the application gets the files
class _App:
    name = "Appli"; got = []
    def launch(self, paths):
        self.got.append(paths); return True
w2.show(); wait(100)
w2._launch_app(_App(), [os.path.join(tmp, "A")])
check("Ouvrir avec : l'application reçoit les fichiers", _App.got == [[os.path.join(tmp, "A")]])
# "Open in new window": a Kestrel process starts on the folder
import kestrel.desktop as _desk
popened = []
_real_popen = _desk.subprocess.Popen
_desk.subprocess.Popen = lambda cmd, **kw: popened.append(cmd)
del w2._start_kestrel   # the restart check above stubbed it
try:
    w2.open_in_window(os.path.join(tmp, "A"))
finally:
    _desk.subprocess.Popen = _real_popen
check(f"nouvelle fenêtre : Kestrel lancé sur le dossier {popened}",
      len(popened) == 1 and popened[0][-2:] == ["--no-session", os.path.join(tmp, "A")] and "kestrel" in " ".join(popened[0]))
# tabs: a missing folder never gives a tab on no folder; only closed tabs are reopened
gone = os.path.join(tmp, "gone", "deeper"); os.makedirs(gone)
nv = w2.active_pane.new_tab(gone); wait(100)
import shutil as _sh; _sh.rmtree(os.path.join(tmp, "gone"))
nv2 = w2.active_pane.new_tab(gone); wait(100)
check(f"onglet sur un dossier disparu : son parent existant ({nv2.current})", nv2.current == tmp)
w2.closed_tabs.clear() if hasattr(w2, "closed_tabs") else None
X = os.path.join(tmp, "X"); os.makedirs(X, exist_ok=True)
vx = w2.active_pane.new_tab(X); wait(100)
w2.active_pane.user_close_tab(w2.active_pane.indexOf(vx)); wait(100)
w2.move_tab_to_pane(w2.panes[0], 0, None); wait(200)
w2.reopen_tab(); wait(200)
check(f"Rouvrir l'onglet fermé après un déplacement d'onglet : celui fermé ({w2.view().current})", w2.view().current == X)
# properties: the default app changes only its lines of mimeapps.list
from kestrel import properties as _P
mal = os.path.join(tmp, ".config", "mimeapps.list")
open(mal, "w", encoding="utf-8").write("\ufeff# mes réglages\n[Default Applications]\nx-scheme-handler/http=firefox.desktop\n"
                                        "ligne sans égal\n[Added Associations]\napplication/pdf=okular.desktop;\n")
app_ = _P.DesktopApp("editor.desktop", "", "Editor", "", "editor %f", ["text/plain"], False)
ok = _P.set_default_app(app_, "text/plain")
txt = open(mal, encoding="utf-8").read()
check("application par défaut : le reste de mimeapps.list est gardé (commentaire, ligne inconnue, BOM)",
      ok and "firefox.desktop" in txt and "okular.desktop" in txt and "# mes réglages" in txt and "ligne sans égal" in txt
      and txt.count("[Default Applications]") == 1 and "text/plain=editor.desktop" in txt)
check("Exec : code dans un argument, échappements",
      _P.DesktopApp("x", "/a.desktop", "X", "", 'foo --file=%f sh -c "echo \\\\$HOME"', [], False).command(["/t/a b"])
      == ["foo", "--file=/t/a b", "sh", "-c", "echo $HOME"])
# inspector: a pipe is never opened (it would freeze the window)
fifo = os.path.join(tmp, "A", "tube"); os.mkfifo(fifo)
import faulthandler; faulthandler.dump_traceback_later(30, exit=True)   # a hang fails the suite
t0 = time.perf_counter(); w2.preview._path = fifo; w2.preview._render(); wait(50)
faulthandler.cancel_dump_traceback_later()
check(f"inspecteur sur un tube nommé : pas de blocage ({time.perf_counter() - t0:.2f} s)", time.perf_counter() - t0 < 2)
os.remove(fifo)
# session: locked tabs and each tab's back/forward history come back after a restart
S1, S2 = os.path.join(tmp, "S1"), os.path.join(tmp, "S2")
os.makedirs(S1, exist_ok=True); os.makedirs(S2, exist_ok=True)
QSettings("Kestrel", "Kestrel").setValue("tabs0", [os.path.join(tmp, "A")])
QSettings("Kestrel", "Kestrel").remove("tabState0")
w4 = K.MainWindow([], no_session=False); w4.show(); wait(200)   # a normal start saves its tabs
v4 = w4.view(); v4.navigate(S1); wait(150); v4.navigate(S2); wait(150); v4.set_locked(True)
w4.close(); wait(200)
w5 = K.MainWindow([], no_session=False); w5.show(); wait(300)
v5 = w5.panes[0].views()[0]
check(f"session : onglet verrouillé et son historique retrouvés ({[os.path.basename(h) for h in v5.history]})",
      v5.locked and v5.current == S2 and v5.history[-3:] == [os.path.join(tmp, "A"), S1, S2] and v5.hpos == len(v5.history) - 1)
w5.close(); wait(100)
# F7 when both panes show the same folder: nothing copied, a destination is asked for
SF = os.path.join(tmp, "same"); os.makedirs(SF); open(os.path.join(SF, "f.txt"), "w").close()
w6 = K.MainWindow([SF], no_session=True); w6.show(); wait(300)
w6.view().select_names(["f.txt"]); wait(50)
toasts = []; w6.toast = lambda m: toasts.append(m)
w6.to_other(False); wait(500)
check("F7 vue scindée fermée : elle s'ouvre, rien n'est copié",
      w6.panes[1].isVisible() and os.listdir(SF) == ["f.txt"] and len(toasts) == 1)
w6.to_other(False); wait(500)
check("F7 vers le même dossier : rien copié, destination demandée", os.listdir(SF) == ["f.txt"] and len(toasts) == 2)
DST = os.path.join(tmp, "dest"); os.makedirs(DST)
w6.panes[1].current_view().navigate(DST); wait(300)
w6.set_active_pane(w6.panes[0]); w6.view().select_names(["f.txt"]); wait(50)
w6.to_other(False)
for _ in range(100):
    wait(30)
    if os.path.exists(os.path.join(DST, "f.txt")):
        break
check("F7 avec la destination visible : copié", os.path.exists(os.path.join(DST, "f.txt")) and os.path.exists(os.path.join(SF, "f.txt")))
w6.close(); wait(100)
# copies: "archive.tar.gz" gets "archive (2).tar.gz"; a copy never replaces an existing file
from kestrel.core import unique_dest, split_ext
open(os.path.join(SF, "a.tar.gz"), "w").close()
check("nom libre pour une archive .tar.gz", unique_dest(SF, "a.tar.gz") == os.path.join(SF, "a (2).tar.gz")
      and split_ext(".bashrc") == (".bashrc", "") and split_ext("x.TAR.GZ") == ("x", ".TAR.GZ"))
from kestrel.core import FileOpWorker
open(os.path.join(SF, "keep.txt"), "w").write("garder")
wk = FileOpWorker("copy", [os.path.join(SF, "f.txt")], SF)
try:
    wk._copy_file(os.path.join(SF, "f.txt"), os.path.join(SF, "keep.txt"))
    replaced = True
except FileExistsError:
    replaced = False
check("une copie ne remplace jamais un fichier existant", not replaced and open(os.path.join(SF, "keep.txt")).read() == "garder")
# text previews in Latin-1 / Windows-1252 and UTF-16
from kestrel.inspector import decode_text
check("aperçu texte : Latin-1, UTF-16, binaire refusé",
      decode_text("Café à l'été\n".encode("cp1252") * 40) == "Café à l'été\n" * 40
      and decode_text("Bonjour à tous".encode("utf-16")) == "Bonjour à tous"
      and decode_text(bytes(range(256)) * 10) is None)
# mimeapps.list: a repeated key or section is changed everywhere; a symlinked file written through
real = os.path.join(tmp, "dotfiles-mimeapps.list")
open(real, "w").write("[Default Applications]\ntext/plain=old.desktop\ntext/plain=old2.desktop\n\n"
                      "[Added Associations]\n[Default Applications]\ntext/plain=old3.desktop\n")
os.remove(mal); os.symlink(real, mal)
_P.set_default_app(app_, "text/plain")
txt = open(real).read()
check("application par défaut : clé et section répétées remplacées partout, lien suivi",
      os.path.islink(mal) and "old" not in txt and txt.count("text/plain=editor.desktop\n") == 3
      and _P._list_value(mal, "Default Applications", "text/plain") == "editor.desktop")
# shortcuts: keys that look like separators survive a restart
from kestrel import shortcuts as _sc
from PySide6.QtGui import QKeySequence as _KS
for keys in (["Ctrl++", "F5"], ["Ctrl+;"], ["+", "F6"]):
    back = [s.toString() for s in _sc._seqs(_sc._store([_KS(k) for k in keys]))]
    check(f"raccourcis {keys} gardés", back == keys)
check("raccourcis : ancien format encore lu", [s.toString() for s in _sc._seqs("Ctrl+;;F5")] == ["Ctrl+;", "F5"])
# recursive rights that open a locked tree reach its contents
LT = os.path.join(tmp, "locked"); os.makedirs(LT + "/S"); open(LT + "/S/f", "w").close()
os.chmod(LT + "/S/f", 0o400); os.chmod(LT + "/S", 0)
pd = _P.PropertiesDialog(w2, [LT]); wait(100)
for cb, _shift in pd.perm_boxes[:1]:
    cb.setCurrentIndex(cb.count() - 1)   # owner: can show and modify
pd.recursive_cb.setChecked(True)
QMessageBox_warn = K.QMessageBox.warning
K.QMessageBox.warning = staticmethod(lambda *a, **k: None)
import kestrel.properties as _Pm; _Pm.QMessageBox.warning = staticmethod(lambda *a, **k: None)
pd._apply(); wait(100)
os.chmod(LT + "/S", 0o755)
check(f"droits récursifs : un dossier verrouillé est rouvert avant son contenu ({oct(os.stat(LT + '/S/f').st_mode & 0o777)})",
      os.stat(LT + "/S/f").st_mode & 0o200)
# opened on a folder by another application: the saved tabs stay for the next normal start
S0 = K.QSettings(K.APP_NAME, K.APP_NAME)
S0.setValue("tabs0", [tmp]); S0.sync()
OTHER = os.path.join(tmp, "autre-appli"); os.makedirs(OTHER, exist_ok=True)
w9 = K.MainWindow([OTHER]); w9.show(); wait(200); w9.close(); S0.sync()
check("dossier ouvert par une autre application : onglets enregistrés gardés", S0.value("tabs0", [], list) == [tmp])
# the hidden second pane: its tabs are built on first use, and saved unchanged meanwhile
import json as _json
PA, PB = os.path.join(tmp, "pa"), os.path.join(tmp, "pb")
os.makedirs(PA, exist_ok=True); os.makedirs(PB, exist_ok=True)
S0.setValue("tabs1", [PA, PB]); S0.setValue("cur1", 1); S0.setValue("split", False)
S0.setValue("tabState1", _json.dumps([{"locked": False, "history": [PB, PA], "hpos": 1},
                                      {"locked": True, "history": [PB], "hpos": 0}]))
S0.setValue("tabState0", _json.dumps([{}])); S0.sync()
w10 = K.MainWindow([]); w10.show(); wait(200)
check("second panneau masqué : aucun onglet construit au démarrage", w10.panes[1].stack.count() == 0)
w10.close(); S0.sync()
check("second panneau jamais ouvert : onglets, verrou, historique et onglet courant gardés",
      S0.value("tabs1", [], list) == [PA, PB] and S0.value("cur1", 0, int) == 1
      and [t.get("locked") for t in _json.loads(S0.value("tabState1", "[]", str))] == [False, True]
      and _json.loads(S0.value("tabState1", "[]", str))[0]["history"] == [PB, PA])
w11 = K.MainWindow([]); w11.show(); wait(200)
w11.toggle_split(True); wait(200)
p1 = w11.panes[1]
check("second panneau ouvert : onglets restaurés à la demande",
      [v.current for v in p1.views()] == [PA, PB] and p1.currentIndex() == 1
      and p1.widget(1).locked and p1.widget(0).history == [PB, PA] and p1.widget(0).hpos == 1)
w11.close()
# the inspector: built only when first shown, placed as set, its state saved
S0.setValue("preview", False); S0.setValue("inspectorPos", "right"); S0.sync()
w12 = K.MainWindow([]); w12.resize(1200, 700); w12.show(); wait(200)
check("aperçu masqué : panneau non construit au démarrage", w12._preview is None and not w12.preview_shown())
w12.toggle_preview(True); wait(200)
sizes = w12.main_split.sizes()
check(f"aperçu affiché à la demande, à droite ({sizes})",
      w12.preview_shown() and w12.preview.parent() is w12.main_split and len(sizes) == 3 and sizes[2] > 100)
w12.close(); S0.sync()
check("aperçu : état enregistré", S0.value("preview", False, bool) is True)
S0.setValue("inspectorPos", "bottom"); S0.sync()
w13 = K.MainWindow([]); w13.show(); wait(200)
check("aperçu enregistré : construit au démarrage, en bas",
      w13.preview_shown() and w13.preview.parent() is w13.center_split)
w13.toggle_preview(False); w13.close(); S0.setValue("inspectorPos", "right"); S0.sync()
# the Qt copy outside the AppImage (qtcache): filled once, every mismatch means a normal start
from kestrel import qtcache as _qc
QA = os.path.join(tmp, "qtc"); QS = os.path.join(QA, ".mount_x", "site")
for rel in ("PySide6/Qt/lib/libQt6Core.so.6", "PySide6/Qt/lib/libicudata.so.73", "shiboken6/libshiboken6.abi3.so.6.12",
            "PySide6/libpyside6.abi3.so.6.12", *_qc.MODULES.values()):
    os.makedirs(os.path.dirname(os.path.join(QS, rel)), exist_ok=True)
    open(os.path.join(QS, rel), "w").write("fake " + rel)
open(os.path.join(QA, "K.AppImage"), "w").write("appimage")
os.environ["APPIMAGE"] = os.path.join(QA, "K.AppImage")
_qsite = _qc.appimage_site; _qc.appimage_site = lambda: QS
root = _qc.cache_root(); os.makedirs(os.path.join(root, "old-appimage"), exist_ok=True)
check("cache Qt : rempli", _qc.fill() and os.path.isfile(os.path.join(root, _qc.cache_key(), _qc.MANIFEST)))
folder = os.path.join(root, _qc.cache_key())
check("cache Qt : copies, Kestrel et modules standard chargés inclus, ancien cache retiré",
      os.path.isfile(os.path.join(folder, "libQt6Core.so.6")) and os.path.isfile(os.path.join(folder, "QtCore.abi3.so"))
      and os.path.isfile(os.path.join(folder, "python", "kestrel", "app.py"))
      and os.path.isdir(os.path.join(folder, "python", "stdlib", "json"))
      and not os.path.exists(os.path.join(root, "old-appimage")))
check("cache Qt : Qt déjà chargé, pas de préchargement", _qc.preload() is None)
import subprocess as _sp2
def _preload_result():
    """preload() in a fresh Python without PySide6, on the fake AppImage tree."""
    out = _sp2.run([sys.executable, "-I", "-c", "import importlib.util, sys; sys.modules['kestrel'] = type(sys)('kestrel'); "
                    "sys.modules['kestrel'].__path__ = [" + repr(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "kestrel")) + "]; "
                    "from kestrel import qtcache as q; q.appimage_site = lambda: " + repr(QS) + "; print('R', q.preload())"],
                   capture_output=True, text=True, env=dict(os.environ))
    return out.stdout.strip() + out.stderr.strip()[-200:]
check(f"cache Qt : bibliothèque illisible, démarrage normal ({_preload_result()})", _preload_result() == "R None")
open(os.path.join(QS, "PySide6/Qt/lib/libQt6Core.so.6"), "w").write("another build")
check("cache Qt : AppImage différente, cache ignoré", _preload_result() == "R None")
os.utime(os.environ["APPIMAGE"], (1, 1))
check("cache Qt : nouvelle AppImage, nouvelle clé", _qc.cache_key() != os.path.basename(folder))
_qc.appimage_site = _qsite; del os.environ["APPIMAGE"]
check("cache Qt : hors d'une AppImage montée, inactif", _qc.appimage_site() is None and _qc.preload() is None)
# the desktop roles follow the file manager chosen in the desktop's settings (roles.py): no
# switch in Kestrel; FileManager1 and the file chooser go together
from kestrel import roles as _roles
class _Settings(dict):
    def value(self, key, default=None, typ=None):
        return self.get(key, default)
    def setValue(self, key, value):
        self[key] = value
_calls, _pstate, _choice = [], {"on": False}, {"v": "", "did": "kestrel.desktop"}
_saved = (K.fm1.register, K.fm1.unregister, K.fm1.write_service_file, K.fm1.drop_stale_service, K.fm1.background_owner,
          K.fm1.folder_choice, K.fm1.desktop_id, K.portal.resume, K.portal.enabled, K.portal.set_enabled,
          K.portal.restart_portal, K.portal.restart_portal_later, _roles.ensure_watch)
K.fm1.register = lambda cb: _calls.append("fm1") or True
K.fm1.unregister = lambda: _calls.append("fm1-off")
K.fm1.write_service_file = lambda *a: _calls.append("fm1-file")
K.fm1.drop_stale_service = lambda: _calls.append("fm1-file-off")
K.fm1.background_owner = lambda: None
K.fm1.folder_choice = lambda: _choice["v"]
K.fm1.desktop_id = lambda: _choice["did"]
K.portal.resume = lambda *a: False
K.portal.enabled = lambda: _pstate["on"]
def _pset(on, *a):
    changed = _pstate["on"] != on; _pstate["on"] = on; _calls.append(f"portal:{on}"); return changed
K.portal.set_enabled = _pset
K.portal.restart_portal = lambda: _calls.append("restart")
K.portal.restart_portal_later = lambda: _calls.append("restart-later")
_roles.ensure_watch = lambda *a: _calls.append("watch")
_app = K.QApplication.instance()
# at start: (desktop's choice, old setting, portal on) -> roles taken
for choice, old, portal_on, want in (("kestrel", False, False, True), ("kestrel", True, True, True),
                                     ("other", True, True, False), ("", True, True, True), ("", False, False, False)):
    _calls.clear(); _pstate["on"] = portal_on; _choice["v"] = choice
    st = _Settings({K.fm1.SETTING: old, K.portal.SETTING: portal_on})
    K.desktop_roles(_app, w, st)
    _app._roles_watch.stop()
    import time as _t; _t.sleep(0.05)
    check(f"démarrage, choix du bureau {choice or 'aucun'!r} (avant : {old}) -> {want} : {_calls}",
          st[K.fm1.SETTING] is want and st[K.portal.SETTING] is want and _pstate["on"] is want
          and ("fm1" in _calls) is want and "watch" in _calls)
# no menu entry (uninstalled, run from sources): no roles
_calls.clear(); _choice.update(v="kestrel", did=None); _pstate["on"] = True
st = _Settings({K.fm1.SETTING: True})
check("sans entrée de menu : aucun rôle", _roles.apply(st, ["k"], {}) is False and not _pstate["on"])
_choice["did"] = "kestrel.desktop"
# while Kestrel runs: the choice changes in the desktop's settings
K.fm1._seen.clear(); _choice["v"] = "kestrel"; K.fm1.note_choice()
st = _Settings({K.fm1.SETTING: True, K.portal.SETTING: True}); _pstate["on"] = True
_choice["v"] = "other"; _calls.clear()
K._watch_roles(_app, w, st, False)
check(f"Dolphin choisi dans les paramètres : tout rendu au bureau ({_calls})",
      st[K.fm1.SETTING] is False and not _pstate["on"] and "fm1-off" in _calls and "restart" in _calls)
_choice["v"] = "kestrel"; _calls.clear()
K._watch_roles(_app, w, st, False)
check(f"Kestrel choisi dans les paramètres : il prend tout ({_calls})",
      st[K.fm1.SETTING] is True and _pstate["on"] and "fm1" in _calls)
_calls.clear()
for _ in range(3):
    K._watch_roles(_app, w, st, False)
check(f"sans changement de choix : rien de refait ({_calls})", _calls == [])
(K.fm1.register, K.fm1.unregister, K.fm1.write_service_file, K.fm1.drop_stale_service, K.fm1.background_owner,
 K.fm1.folder_choice, K.fm1.desktop_id, K.portal.resume, K.portal.enabled, K.portal.set_enabled,
 K.portal.restart_portal, K.portal.restart_portal_later, _roles.ensure_watch) = _saved
K.fm1._chosen.clear(); K.fm1._seen.clear()
# the watch's files: the script starts --sync-roles, or once Kestrel is gone gives everything
# back and removes itself; the path unit watches mimeapps.list and the menu entries
_fakek = os.path.join(tmp, "Kestrel test.AppImage"); _out = os.path.join(tmp, "sync.txt")
open(_fakek, "w").write(f'#!/bin/sh\necho "$@" > "{_out}"\n'); os.chmod(_fakek, 0o755)
_texts = _roles._texts([_fakek], {"APPIMAGE": _fakek})
_script = _texts[_roles.script_file()]
_pathu = [t for f, t in _texts.items() if f.endswith(".path")][0]
_svcu = [t for f, t in _texts.items() if f.endswith(".service")][0]
_sp.run(["/bin/sh", "-c", _script, "x"])
check("surveillance : lance --sync-roles", open(_out).read().strip() == "--sync-roles")
check("surveillance : mimeapps.list et entrées de menu suivis",
      "PathChanged=" + os.path.join(os.environ["XDG_CONFIG_HOME"], "mimeapps.list") in _pathu
      and "/applications\n" in _pathu and "ExecStart=/bin/sh" in _svcu)
# updated by an AppImage manager under another file name: the menu entry's program runs
_newk = os.path.join(tmp, "Kestrel-new.AppImage"); _out2 = os.path.join(tmp, "sync2.txt")
open(_newk, "w").write(f'#!/bin/sh\necho "$@" > "{_out2}"\n'); os.chmod(_newk, 0o755)
_entry = os.path.join(os.environ["XDG_DATA_HOME"], "applications", "kestrel.desktop")
os.makedirs(os.path.dirname(_entry), exist_ok=True)
open(_entry, "w").write(f'[Desktop Entry]\nType=Application\nName=Kestrel\nExec="{_newk}" %U\n')
_texts_r = _roles._texts([os.path.join(tmp, "old-gone.AppImage")], {"APPIMAGE": os.path.join(tmp, "old-gone.AppImage")})
_sp.run(["/bin/sh", "-c", _texts_r[_roles.script_file()], "x"])
check("surveillance : AppImage renommée par une mise à jour, la nouvelle est lancée",
      os.path.exists(_out2) and open(_out2).read().strip() == "--sync-roles")
os.remove(_entry); os.remove(_newk)
os.makedirs(os.path.dirname(_roles.script_file()), exist_ok=True)
for f, t in _texts.items():
    os.makedirs(os.path.dirname(f), exist_ok=True); open(f, "w").write(t)
os.makedirs(os.path.dirname(K.fm1.service_file()), exist_ok=True); open(K.fm1.service_file(), "w").write("x --dbus-service\n")
os.remove(_fakek)
_bin = os.path.join(tmp, "fakebin"); os.makedirs(_bin, exist_ok=True)
open(os.path.join(_bin, "systemctl"), "w").write("#!/bin/sh\nexit 0\n"); os.chmod(os.path.join(_bin, "systemctl"), 0o755)
_sp.run(["/bin/sh", _roles.script_file()], env=dict(os.environ, PATH=_bin + ":" + os.environ["PATH"]))
check("surveillance, Kestrel disparu : fichiers retirés",
      not any(os.path.exists(f) for f in _texts) and not os.path.exists(K.fm1.service_file()))
# file: URIs in their three forms, another machine's refused
from kestrel.fm1 import to_path as _tp
check("adresses file:", [_tp("file:///a%20b"), _tp("file://localhost/a%20b"), _tp("file:/a%20b"),
                         _tp("file://autre/etc"), _tp("file:rel")] == ["/a b"] * 3 + [None, None])
# shortcut names in the interface language, sizes with a decimal comma in French
from kestrel.widgets import seq_text
from PySide6.QtGui import QKeySequence as _KS2
from kestrel.core import human_size
check("raccourcis en toutes lettres", [seq_text(_KS2(k)) for k in ("Shift+Del", "Ctrl++")] == ["Maj+Suppr", "Ctrl++"])
check("taille avec une virgule", human_size(1536) == "1,5 Ko")

# ===== file chooser for other applications (portal)
from kestrel import portal as _portal
from kestrel import chooser as _ch
CH = os.path.join(tmp, "chooser"); os.makedirs(CH + "/sous", exist_ok=True)
for _n in ("a.txt", "b.png", "c.png", "d.jpg"):
    open(os.path.join(CH, _n), "w").write("x")
_img = _ch.filter_matcher([(0, "*.png"), (1, "image/jpeg")])
check("sélecteur : filtre par motif et par type MIME",
      _img("B.PNG") and _img("d.jpg") and not _img("a.txt") and _ch.filter_matcher([(0, "*")]) is None)
def _req(method, **opts):
    return _portal.Request(method, "/h", "test.app", "", "", {k: ("v", v) for k, v in opts.items()})
_answers = []
_ch.QMessageBox.question = staticmethod(lambda *a, **k: _answers.pop(0) if _answers else K.QMessageBox.Cancel)
d = _ch.FileChooserDialog(_req("OpenFile", multiple=True, current_folder=os.fsencode(CH) + b"\0",
                              filters=[("Images", [(0, "*.png"), (1, "image/jpeg")])]))
d.show(); wait(300)
_vis = sorted(d.view.proxy.data(d.view.proxy.index(i, 0)) for i in range(d.view.proxy.rowCount(d.view.view().rootIndex())))
d.view.select_names(["b.png", "c.png"]); wait(50); d._accept()
check(f"sélecteur : ouvrir plusieurs images ({_vis})", _vis == ["b.png", "c.png", "d.jpg", "sous"]
      and [os.path.basename(p) for p in d.chosen] == ["b.png", "c.png"] and d.result() == _ch.QDialog.Accepted)
d = _ch.FileChooserDialog(_req("OpenFile", current_folder=os.fsencode(CH) + b"\0"))
d.show(); wait(300)
d.view.select_names(["b.png"]); wait(50)
_shown = d.name.text()
d.view.tree.clearSelection(); d.name.setText("c.png"); d._update_ok()
_ok = d.ok.isEnabled(); d._accept()
_lit = d.places.currentItem().data(0, _ch.SidebarDelegate.PATH) if d.places.currentItem() else None
check(f"sélecteur : nom affiché ({_shown}), nom tapé ouvert, emplacement en surbrillance ({_lit})",
      _shown == "b.png" and _ok and d.chosen == [os.path.join(CH, "c.png")] and _lit and CH.startswith(_lit))
d = _ch.FileChooserDialog(_req("SaveFile", current_name="a.txt", current_folder=os.fsencode(CH) + b"\0"))
d.show(); wait(200)
d._accept()
check("sélecteur : enregistrer sur un fichier existant demande confirmation (refus)", not d.chosen and d.isVisible())
_answers.append(K.QMessageBox.Yes); d._accept()
check("sélecteur : remplacement confirmé", d.chosen == [os.path.join(CH, "a.txt")])
d = _ch.FileChooserDialog(_req("SaveFile", current_name="photo.png", current_folder=os.fsencode(CH) + b"\0",
                              filters=[("PNG", [(0, "*.png")]), ("JPEG", [(1, "image/jpeg")])]))
d.show(); wait(100); d.filters.setCurrentIndex(1)
check(f"sélecteur : l'extension suit le type choisi ({d.name.text()})", d.name.text() in ("photo.jpg", "photo.jpeg"))
d.reject()
d = _ch.FileChooserDialog(_req("SaveFiles", files=[b"un.txt\0", b"a.txt\0"], current_folder=os.fsencode(CH) + b"\0"))
d.show(); wait(200); d._accept()
check("sélecteur : plusieurs fichiers dont un existe déjà, refus", not d.chosen)
_answers.append(K.QMessageBox.Yes); d._accept()
check("sélecteur : plusieurs fichiers, dossier choisi", d.chosen == [CH])
d = _ch.FileChooserDialog(_req("OpenFile", directory=True, current_folder=os.fsencode(CH) + b"\0"))
d.show(); wait(200)
_vis = [d.view.proxy.data(d.view.proxy.index(i, 0)) for i in range(d.view.proxy.rowCount(d.view.view().rootIndex()))]
d._accept()
check(f"sélecteur : choisir un dossier, seuls les dossiers visibles ({_vis})", _vis == ["sous"] and d.chosen == [CH])
_res = _portal.Request.results([os.path.join(CH, "a b.txt")])
check("sélecteur : adresse renvoyée encodée", _res["uris"][1][0].endswith("/a%20b.txt"))
# the option: the portal configuration is changed, then restored exactly
os.environ["XDG_CURRENT_DESKTOP"] = "KDE"
_conf = _portal.conf_file()
_cmd = (["/usr/bin/python3", "-m", "kestrel"], {})
_portal.set_enabled(True, *_cmd)
check("option sélecteur : configuration du portail créée", _portal.enabled() and os.path.exists(_portal.service_file())
      and "--portal" in open(_portal.service_file()).read())
_portal.set_enabled(False, *_cmd)
check("option sélecteur : désactivée, fichiers retirés", not os.path.exists(_conf) and not os.path.exists(_portal.portal_file())
      and not os.path.exists(_portal.service_file()))
os.makedirs(os.path.dirname(_conf), exist_ok=True)
_mine = "[preferred]\ndefault=kde\norg.freedesktop.impl.portal.FileChooser=gtk\n"
open(_conf, "w").write(_mine)
_portal.set_enabled(True, *_cmd); _portal.set_enabled(True, *_cmd)
_on = open(_conf).read()
_portal.set_enabled(False, *_cmd)
check("option sélecteur : la configuration de l'utilisateur retrouvée telle quelle",
      "FileChooser=kestrel;" in _on and open(_conf).read() == _mine)
os.remove(_conf)
# Kestrel could not start (AppImage replaced): the role was handed back; the next Kestrel takes it again
_portal.set_enabled(True, *_cmd)
import subprocess as _sp
_sp.run(["/bin/sh", "-c", _portal._heal_script().replace("systemctl", "true")], check=True)
_healed = not _portal.enabled() and os.path.exists(_portal.healed_marker())
_back = _portal.resume(["/nouvel/AppImage"], {"APPIMAGE": "/nouvel/AppImage"})
check("sélecteur : rendu au bureau quand Kestrel manque, repris au lancement suivant",
      _healed and _back and _portal.enabled() and not os.path.exists(_portal.healed_marker())
      and "/nouvel/AppImage" in open(_portal.service_file()).read())
_svc = open(_portal.service_file()).read()
check("sélecteur : fichier d'activation sans barre oblique inverse (le bus l'ignorerait)", "\\" not in _svc)
_portal.set_enabled(False, *_cmd)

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
os.makedirs(tmp + "/share/applications", exist_ok=True)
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

# uninstalled by another tool (AppImage deleted): the file chooser process answers no more in
# its name (the request is cancelled, the role given back) and leaves
from PySide6.QtCore import QObject as _QO, Signal as _Sig
class _FakeServer(_QO):
    requested = _Sig(object); closed = _Sig(str)
    replies = []
    def start(self): return True
    def reply(self, req, code, results=None): _FakeServer.replies.append(code)
class _Req:
    handle = "/r/1"; closed = False; parent_window = ""
_saved_srv, _saved_heal = _portal.PortalServer, _portal.heal
_healed_calls = []
_portal.PortalServer = _FakeServer; _portal.heal = lambda: _healed_calls.append(1)
os.environ["APPIMAGE"] = os.path.join(tmp, "uninstalled.AppImage")   # never created
_srv_holder = []
_orig_init = _FakeServer.__init__
def _keep(self, *a):
    _orig_init(self, *a); _srv_holder.append(self)
    QTimer.singleShot(50, lambda: self.requested.emit(_Req()))
_FakeServer.__init__ = _keep
from PySide6.QtCore import QTimer
_t0 = time.time()
QTimer.singleShot(8000, K.QApplication.instance().quit)   # safety net
_ch.run_portal(K.QApplication.instance())
K.QApplication.instance().setQuitOnLastWindowClosed(True)
check(f"AppImage supprimée : demande annulée, rôle rendu, processus arrêté ({_FakeServer.replies}, {time.time() - _t0:.1f} s)",
      _FakeServer.replies == [_portal.CANCELLED] and _healed_calls and time.time() - _t0 < 5)
_portal.PortalServer, _portal.heal = _saved_srv, _saved_heal
# FileManager1's activation file for an AppImage removes itself once the AppImage is gone
_svc = fm1._service_text([os.environ["APPIMAGE"]], {"APPIMAGE": os.environ["APPIMAGE"]})
_exec = _svc.split("Exec=", 1)[1].strip()
os.makedirs(os.path.dirname(fm1.service_file()), exist_ok=True)
open(fm1.service_file(), "w").write(_svc)
_r = _sp.run(["/bin/sh", "-c", _exec], capture_output=True)
check("explorateur par défaut : fichier d'activation retiré quand l'AppImage a disparu",
      "\\" not in _svc and _r.returncode == 1 and not os.path.exists(fm1.service_file()))
_fake = os.path.join(tmp, "present.AppImage"); _argsf = os.path.join(tmp, "args.txt")
open(_fake, "w").write(f"#!/bin/sh\necho \"$@\" > {_argsf}\n"); os.chmod(_fake, 0o755)
_exec2 = fm1._service_text([_fake], {"APPIMAGE": _fake}).split("Exec=", 1)[1].strip()
_sp.run(["/bin/sh", "-c", _exec2])
check("explorateur par défaut : AppImage présente, lancée avec --dbus-service",
      open(_argsf).read().strip() == "--dbus-service")
del os.environ["APPIMAGE"]

# the choice made in KDE's default applications, read from mimeapps.list: an Exec path in
# quotes (as Shelly writes it) made xdg-mime skip Kestrel and answer Dolphin
_apps = os.path.join(os.environ["XDG_DATA_HOME"], "applications"); os.makedirs(_apps, exist_ok=True)
_had = os.path.exists(os.path.join(_apps, "kestrel.desktop"))
with open(os.path.join(_apps, "kestrel.desktop"), "w") as f:
    f.write('[Desktop Entry]\nType=Application\nName=Kestrel\nExec="/no/such dir/Kestrel.AppImage" %U\n')
_ml = os.path.join(os.environ["XDG_CONFIG_HOME"], "mimeapps.list")
_ml_old = open(_ml).read() if os.path.exists(_ml) else None
for _line, _want in (("kestrel.desktop;org.kde.dolphin.desktop;", "kestrel"), ("kestrel-absent.desktop;", "")):
    with open(_ml, "w") as f:
        f.write(f"[Added Associations]\ninode/directory=other.desktop;\n\n[Default Applications]\ninode/directory={_line}\n")
    os.utime(_ml, ns=(time.time_ns(), time.time_ns() + len(_line)))
    _got = fm1.folder_choice()
    check(f"choix du bureau lu dans mimeapps.list ({_line} -> {_got!r})",
          _got == _want or (_want == "" and _got in ("", "other")))
if _ml_old is None:
    os.remove(_ml)
else:
    open(_ml, "w").write(_ml_old)
if not _had:
    os.remove(os.path.join(_apps, "kestrel.desktop"))
os.makedirs(os.path.join(_qc.cache_root(), "some-appimage"), exist_ok=True)
K.uninstall()
check("désinstallation : copie de Qt retirée", not os.path.exists(_qc.cache_root()))
# kestrel FOLDER while Kestrel runs: a new tab in its window, the second launch quits
from kestrel import instance as _inst
if _inst.QDBusConnection.sessionBus().isConnected():
    check("instance : service servi", _inst.serve(lambda f, fi, t: K._open_from_outside(w, f, fi, t)))
    OUT = os.path.join(tmp, "dehors"); os.makedirs(OUT, exist_ok=True); open(os.path.join(OUT, "x.txt"), "w").close()
    _n0 = w.active_pane.bar.count()
    _src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
    _flags = ["-P"] if sys.version_info >= (3, 11) else []   # no -P before Python 3.11
    _p = _sp.Popen([sys.executable, *_flags, "-m", "kestrel", OUT], env=dict(os.environ, PYTHONPATH=_src),
                   stdout=_sp.DEVNULL, stderr=_sp.PIPE)
    _t0 = time.time()
    while _p.poll() is None and time.time() - _t0 < 20:
        wait(50)
    wait(300)
    if _p.poll() is None:   # opened a window of its own: stop it (this test's own process)
        _p.kill()
    _err = _p.stderr.read().decode(errors="replace").strip().splitlines()[-3:]
    check(f"instance : second lancement terminé ({_p.returncode}, {time.time() - _t0:.1f} s) {_err if _p.returncode else ''}",
          _p.returncode == 0)
    check("instance : dossier ouvert dans un nouvel onglet de la fenêtre",
          w.active_pane.bar.count() == _n0 + 1 and w.view().current == OUT)
    check("instance : fichier transmis inexistant ignoré",
          not _inst.KestrelService(lambda *a: None).Open([os.path.join(tmp, "absent")], ""))
else:
    print("--   pas de bus de session : ouverture dans la fenêtre existante non testée")
print("\nTOUS LES TESTS OK" if not fails else f"\nÉCHEC ({len(fails)})")
sys.stdout.flush(); os._exit(0 if not fails else 1)
