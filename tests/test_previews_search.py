"""Inspector previews (highlighted code, PDF pages, audio player) and the search in file
contents (ripgrep, and the Python fallback without it).
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_previews_search.py"""
import os, shutil, sys, tempfile, time
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
tmp = tempfile.mkdtemp()
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp)
D = os.path.join(tmp, "Docs")
for d in ("notes/2026", "code", "node_modules/lib", ".cache"):
    os.makedirs(os.path.join(D, d))
def put(rel, text):
    with open(os.path.join(D, rel), "w") as fh:
        fh.write(text)
put("code/outil.py", "#!/usr/bin/env python3\nimport os\n\n\ndef taille(p):\n    # facture fournisseur\n    return 0\n")
put("notes/2026/janvier.md", "# Janvier\n" + "ligne\n" * 80 + "Payer la Facture Fournisseur avant le 15.\n")
put("notes/relances.txt", "relances\n" + "".join(("facture fournisseur n°%d\n" % i) if i % 10 == 0 else "autre\n"
                                                for i in range(1, 61)))
put("notes/courses.txt", "pain, lait\n")
put("node_modules/lib/x.js", "// facture fournisseur\n")
put(".cache/c.txt", "facture fournisseur\n")
with open(os.path.join(D, "binaire.bin"), "wb") as fh:
    fh.write(b"\0\1facture fournisseur")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
pw = QPdfWriter(os.path.join(D, "rapport.pdf")); pw.setPageSize(QPageSize(QPageSize.A4))
p = QPainter(pw)
for i in range(3):
    if i:
        pw.newPage()
    p.drawText(800, 2000, f"Page {i + 1}")
p.end()
import kestrel.app as K; from kestrel import core, look, previews
K.apply_theme(app, True); look.init_special_dirs()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
fails = []
def check(label, ok):
    print(("OK  " if ok else "FAIL"), label); ok or fails.append(label)
def wait(ms):
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        app.processEvents(); time.sleep(0.002)
def until(cond, ms=5000):
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end and not cond():
        app.processEvents(); time.sleep(0.005)
    return cond()

# --- langages reconnus
check("langage d'après l'extension", previews.language_of("a/b.rs") == "rust")
check("langage d'après le shebang", previews.language_of("script", "#!/bin/bash") == "sh")
check("pas de langage pour un .txt", previews.language_of("a.txt") is None)

w = K.MainWindow([D], no_session=True); w.resize(1300, 700); w.show()
w.acts["preview"].setChecked(True); w.toggle_preview(True); wait(600)
v, insp = w.view(), w.preview

# --- aperçus
v.navigate(os.path.join(D, "code")); wait(300)
v.select_names(["outil.py"]); wait(400)
check("code : texte coloré", insp.stack.currentWidget() is insp.text and insp._highlighter is not None)
v.navigate(D); wait(300)
from PySide6.QtGui import QImageReader
# PDF pages through QtPdf, else through Qt's PDF image plugin (which may fail to load)
if __import__("kestrel.previews", fromlist=["x"]).available("PySide6.QtPdf") \
        or b"pdf" in QImageReader.supportedImageFormats():
    v.select_names(["rapport.pdf"]); wait(500)
    check("PDF : pages affichées", insp.stack.currentWidget() is insp.pdf and insp.pdf.pages() == 3)
else:
    print("--   ni QtPdf ni module d'image PDF : aperçu PDF non testé")
# the PDF preview used without QtPdf (AppImage): pages from Qt's PDF image plugin
from kestrel.previews import _PdfPagesPreview
from PySide6.QtGui import QImageReader
if b"pdf" in QImageReader.supportedImageFormats():
    pp = _PdfPagesPreview(); pp.resize(320, 300); pp.show(); wait(100)
    check("PDF sans QtPdf : 3 pages", pp.load(os.path.join(D, "rapport.pdf")) and pp.pages() == 3)
    wait(300)
    check("PDF sans QtPdf : première page dessinée", pp.pages_[0].pixmap() is not None and not pp.pages_[0].pixmap().isNull())
    check("PDF sans QtPdf : page lointaine pas encore dessinée", 2 not in pp.rendered)
    pp.area.verticalScrollBar().setValue(pp.area.verticalScrollBar().maximum()); wait(300)
    check("PDF sans QtPdf : dernière page dessinée en bas", 2 in pp.rendered and pp.label.text().endswith("3 / 3"))
    check("PDF sans QtPdf : fichier non PDF refusé", not pp.load(os.path.join(D, "code", "outil.py")))
    pp.close()
else:
    print("--   module d'image PDF absent : aperçu PDF de secours non testé")

# --- lecteur audio (QtMultimedia : PySide6 du système, ou Addons dans l'AppImage)
import math, struct, wave
wav = os.path.join(D, "bip.wav")
with wave.open(wav, "wb") as wf:
    wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(8000)
    wf.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 8))) for i in range(16000)))
if __import__("kestrel.previews", fromlist=["x"]).available("PySide6.QtMultimedia"):
    v.navigate(D); wait(300)
    v.select_names(["bip.wav"])
    for _ in range(100):
        wait(50)
        if insp.audio is not None and insp.audio.player.duration() > 0:
            break
    check("audio : lecteur affiché", insp.stack.currentWidget() is insp.audio)
    check(f"audio : durée lue ({insp.audio.player.duration()} ms)", 1900 <= insp.audio.player.duration() <= 2100)
    check("audio : temps affiché", insp.audio.time.text().endswith("0:02"))
    insp.audio.stop()
else:
    print("--   QtMultimedia absent : lecteur audio non testé")

# --- recherche dans le contenu (ripgrep si présent)
def search(text):
    v.filter.setText(""); wait(50)
    v.filter.setText(text)
    until(lambda: v.toast_lbl.isVisible() and "contien" in v.toast_lbl.text(), 8000)
    return sorted(os.path.relpath(v.results.topLevelItem(i).data(0, 0x0100), D)
                  for i in range(v.results.topLevelItemCount()))
w.content_filter(); wait(100)
check("contenu : active aussi les sous-dossiers", v.b_rec.isChecked() and v.b_content.isChecked())
found = search("facture fournisseur")
check(f"contenu ({'ripgrep' if shutil.which('rg') else 'Python'}) : bons fichiers", found == ["code/outil.py", "notes/2026/janvier.md", "notes/relances.txt"])
row = next(v.results.topLevelItem(i) for i in range(v.results.topLevelItemCount())
           if v.results.topLevelItem(i).text(0) == "janvier.md")
check("nombre de lignes affiché", row.text(4) == "1 ligne" and row.child(0).data(0, 0x0101) == 82 and not v.results.isColumnHidden(4))
v.results.setCurrentItem(row); wait(400)
cur = insp.text.textCursor()
check("l'aperçu saute au texte trouvé", insp.text.toPlainText()[cur.selectionStart():cur.selectionEnd()].lower() == "facture fournisseur")
check("majuscule = respect de la casse", search("Facture Fournisseur") == ["notes/2026/janvier.md"])
# toutes les lignes trouvées d'un fichier, sous lui
def lines_check(label):
    search("facture fournisseur")
    rel = next(v.results.topLevelItem(i) for i in range(v.results.topLevelItemCount())
               if v.results.topLevelItem(i).text(0) == "relances.txt")
    nums = [rel.child(i).data(0, 0x0101) for i in range(rel.childCount())]
    check(f"{label} : chaque ligne trouvée listée ({nums})", nums == [11, 21, 31, 41, 51, 61] and rel.isExpanded()
          and rel.text(4) == "6 lignes" and rel.child(2).text(0) == "facture fournisseur n°30")
    return rel
rel = lines_check("contenu")
check(f"le bilan compte les lignes ({v.toast_lbl.text()})", "(8 lignes)" in v.toast_lbl.text())
v.results.setCurrentItem(rel.child(3)); wait(400)
cur = insp.text.textCursor()
check("ligne choisie : l'aperçu y saute", cur.blockNumber() == 40
      and insp.text.toPlainText()[cur.selectionStart():cur.selectionEnd()].lower() == "facture fournisseur")
v.results.clearSelection(); rel.setSelected(True); rel.child(0).setSelected(True)
check("fichier et ligne sélectionnés : chemin une seule fois", len(v.selected_paths()) == 1)
v.results.sortByColumn(0, Qt.DescendingOrder); wait(50)
check("tri décroissant : lignes toujours dans l'ordre", [rel.child(i).data(0, 0x0101) for i in range(rel.childCount())][:2] == [11, 21])
v.results.sortByColumn(1, Qt.AscendingOrder)

# --- même chose sans ripgrep
real_which = core.shutil.which
core.shutil.which = lambda name: None if name == "rg" else real_which(name)
check("contenu (Python) : bons fichiers", search("facture fournisseur") == ["code/outil.py", "notes/2026/janvier.md", "notes/relances.txt"])
check("contenu (Python) : casse", search("Facture Fournisseur") == ["notes/2026/janvier.md"])
lines_check("contenu (Python)")
core.shutil.which = real_which

w.content_filter(); wait(100)
check("désactiver rend le filtre par nom", not v.b_content.isChecked() and v.results.isColumnHidden(4) and v.b_rec.isChecked())
v.b_rec.setChecked(False); wait(100)
v.filter.setText(""); wait(100)

# --- aperçu en échec : jamais bloqué « en attente », réessayé quand le fichier change
from kestrel import look as _look
svc = _look.ThumbService()
bad = os.path.join(tmp, "pas_une_image.png"); open(bad, "wb").write(b"rien")
svc.get(bad)
t_end = time.time() + 5
while bad in svc.pending and time.time() < t_end:
    app.processEvents(); time.sleep(0.002)
check("aperçu en échec : plus en attente", bad not in svc.pending and svc.cache.get(bad, 1) is None)
orig_vf = svc._video_frame
boom = os.path.join(tmp, "plante.mp4"); open(boom, "wb").write(b"x")
svc._from_cache = lambda p, m: (_ for _ in ()).throw(RuntimeError("cache illisible"))
svc.get(boom)
t_end = time.time() + 5
while boom in svc.pending and time.time() < t_end:
    app.processEvents(); time.sleep(0.002)
check("erreur imprévue : résultat quand même rendu", boom not in svc.pending)
del svc._from_cache
from PySide6.QtGui import QImage as _QI
img = _QI(40, 30, _QI.Format_RGB32); img.fill(0x3366cc); img.save(bad, "PNG")
os.utime(bad, (time.time() + 10, time.time() + 10))
m, at, _c = svc.failed[bad]; svc.failed[bad] = (m, at, 0.0)   # pas d'attente de 3 s
svc.get(bad)
t_end = time.time() + 5
while (svc.cache.get(bad) is None) and time.time() < t_end:
    app.processEvents(); time.sleep(0.002)
check("fichier devenu valide : aperçu réessayé et obtenu", svc.cache.get(bad) is not None and bad not in svc.failed)

print("\nTOUS LES TESTS OK" if not fails else f"\nÉCHEC ({len(fails)})")
sys.stdout.flush(); os._exit(0 if not fails else 1)
