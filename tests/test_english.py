"""The interface in English: the main window, its menus and actions, the Options window, the
Properties window and the command palette show no French text (accents or common French
words) apart from the name of the French language itself.
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_english.py"""
import os, re, sys, tempfile, time
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache",
                  KESTREL_INDEX_ROOTS=tmp, KESTREL_LANG="en")
for d in ("Docs", "Pics"):
    os.makedirs(os.path.join(tmp, d))
open(os.path.join(tmp, "Docs", "notes.txt"), "w").write("hello\nworld\n")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QAbstractButton, QAbstractItemView, QApplication, QLabel, QLineEdit, QMenu, QWidget
from PySide6.QtCore import QSettings, Qt
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K
from kestrel import i18n, look
from kestrel.properties import PropertiesDialog
K.apply_theme(app, True); look.init_special_dirs()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
assert i18n.LANG == "en"

FRENCH = re.compile(r"[àâçéèêëîïôûùüÿœÀÂÇÉÈÊÎÔÛ«»]|\b(le|la|les|des|du|une|et|pour|avec|sans|dans|sur|vous|"
                    r"fichiers?|dossiers?|ouvrir|fermer|copier|coller|supprimer|renommer|annuler|afficher|"
                    r"onglets?|corbeille|aucune?|chemin|droits|contenu)\b", re.I)
ALLOWED = {"Français"}
found = []

def wait(ms):
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        app.processEvents(); time.sleep(0.002)

def scan(where):
    for top in QApplication.topLevelWidgets():
        if not top.isVisible() and not isinstance(top, QMenu):
            continue
        for o in [top] + top.findChildren(QWidget):
            texts = [o.toolTip(), o.windowTitle(), o.statusTip()]
            if isinstance(o, (QAbstractButton, QLabel, QLineEdit)):
                texts.append(o.text())
            if isinstance(o, QLineEdit):
                texts.append(o.placeholderText())
            if isinstance(o, QAbstractItemView) and o.model() is not None:
                m = o.model()
                for c in range(o.header().count() if hasattr(o, "header") else 1):
                    texts.append(str(m.headerData(c, Qt.Horizontal) or ""))
                for r in range(min(m.rowCount(), 60)):
                    ix = m.index(r, 0)
                    texts += [str(ix.data() or ""), str(ix.data(Qt.ToolTipRole) or "")]
            for a in o.actions():
                texts += [a.text(), a.toolTip()]
            for t in texts:
                t = re.sub(r"<[^>]+>", " ", t or "").strip()
                if t and t not in ALLOWED and FRENCH.search(t) and (where, t) not in found:
                    found.append((where, t)); print(f"FAIL [{where}] {type(o).__name__}: {t[:90]!r}")

w = K.MainWindow([os.path.join(tmp, "Docs")], no_session=True); w.resize(1200, 760); w.show(); wait(800)
scan("main window")
w.show_options(); wait(400); scan("Options")
for t in QApplication.topLevelWidgets():
    if t.isVisible() and t is not w:
        t.close()
pd = PropertiesDialog(w, [os.path.join(tmp, "Docs", "notes.txt")]); pd.show(); wait(600); scan("Properties"); pd.close()
w.palette_.popup(); wait(300); scan("command palette")
print("view level label:", w.view().b_level.text())
assert "%" in w.view().b_level.text() and " %" not in w.view().b_level.text()
if found:
    print(f"{len(found)} French text(s) in the English interface"); sys.exit(1)
print("TOUS LES TESTS OK")
