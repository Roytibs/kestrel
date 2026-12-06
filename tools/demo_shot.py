"""Lance Kestrel sur un HOME de démonstration et prend des captures (Xvfb)."""
import os, sys, shutil, subprocess, math
home = "/tmp/demohome"
shutil.rmtree(home, ignore_errors=True)
os.environ["HOME"] = home
os.environ["XDG_CONFIG_HOME"] = home + "/.config"
os.environ["XDG_CACHE_HOME"] = home + "/.cache"
for d in ["Bureau", "Documents/Factures", "Documents/Projets/Site web", "Téléchargements", "Musique",
          "Images/Vacances", "Vidéos", "Projets/kestrel/src", "Projets/notes", ".config", ".ssh", "Modèles"]:
    os.makedirs(os.path.join(home, d), exist_ok=True)
with open(home + "/.config/user-dirs.dirs", "w") as f:
    f.write('XDG_DESKTOP_DIR="$HOME/Bureau"\nXDG_DOCUMENTS_DIR="$HOME/Documents"\nXDG_DOWNLOAD_DIR="$HOME/Téléchargements"\n'
            'XDG_MUSIC_DIR="$HOME/Musique"\nXDG_PICTURES_DIR="$HOME/Images"\nXDG_VIDEOS_DIR="$HOME/Vidéos"\n')
for name, size in [("rapport-annuel.pdf", 2_400_000), ("budget-2026.xlsx", 84_000), ("notes.md", 3_200),
                   ("présentation.pptx", 5_100_000), ("archive-photos.zip", 48_000_000), ("script.py", 1_800),
                   ("lettre.docx", 22_000), ("chanson.mp3", 6_300_000), ("film.mkv", 120_000_000), ("todo.txt", 400)]:
    with open(os.path.join(home, "Documents", name), "wb") as f:
        f.write(b"x" * min(size, 300_000))
        if size > 300_000:
            f.truncate(size)
for n in ["Kestrel-1.1.0-x86_64.AppImage", "installateur.deb", "facture-novembre.pdf"]:
    open(os.path.join(home, "Téléchargements", n), "wb").write(b"0" * 5000)
open(home + "/.bashrc", "w").write("# bashrc\n")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QPainter, QColor, QLinearGradient, QRadialGradient, QIcon
from PySide6.QtCore import QTimer, QPoint, Qt, QRectF

app = QApplication(sys.argv)
app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
# images de démonstration (dégradés abstraits)
palettes = [("#0f2027", "#2c5364", "#f9d423"), ("#ff5f6d", "#ffc371", "#2b2d42"), ("#1d976c", "#93f9b9", "#0b3d2e"),
            ("#4568dc", "#b06ab3", "#fefefe"), ("#232526", "#414345", "#ff8c00"), ("#00c6ff", "#0072ff", "#ffffff"),
            ("#f7971e", "#ffd200", "#3a1c71"), ("#8e2de2", "#4a00e0", "#00f5d4")]
for i, (a, b, c) in enumerate(palettes):
    img = QImage(800, 560, QImage.Format_RGB32)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 800, 560); g.setColorAt(0, QColor(a)); g.setColorAt(1, QColor(b))
    p.fillRect(img.rect(), g)
    rg = QRadialGradient(200 + i * 60, 180 + (i % 3) * 80, 220); rg.setColorAt(0, QColor(c)); rg.setColorAt(1, QColor(0, 0, 0, 0))
    p.setBrush(rg); p.setPen(Qt.NoPen); p.drawEllipse(QRectF(0, 0, 800, 560))
    p.setBrush(QColor(0, 0, 0, 70))
    pts = [QPoint(int(x), int(420 + 60 * math.sin(x / 90 + i))) for x in range(0, 801, 40)]
    from PySide6.QtGui import QPolygon
    p.drawPolygon(QPolygon(pts + [QPoint(800, 560), QPoint(0, 560)]))
    p.end()
    img.save(os.path.join(home, "Images/Vacances", f"photo-{i + 1:02d}.jpg"), quality=85)

import kestrel.app as K
from kestrel import look
app.setWindowIcon(QIcon(os.path.join(os.path.dirname(K.__file__), "kestrel.png")))
dark = "--light" not in sys.argv
K.apply_theme(app, dark)
look.init_special_dirs(); look.services()
from PySide6.QtCore import QSettings
s = QSettings("Kestrel", "Kestrel")
s.setValue("noInstallPrompt", True)
s.setValue("bookmarks", [home + "/Projets", home + "/Documents/Projets/Site web"])
s.setValue("recent", [home + "/Documents", home + "/Images/Vacances", home + "/Téléchargements"])
w = K.MainWindow([home + "/Images/Vacances", home + "/Documents"])
w.resize(1600, 900); w.move(0, 0)
w.show()
out = sys.argv[1]

def shot(n):
    subprocess.run(["import", "-window", "root", f"{out}-{n}.png"])

def step1():
    w.panes[0].setCurrentIndex(0)
    w.set_active_pane(w.panes[0])
    v = w.view(); v.set_level(55)
    w.acts["preview"].setChecked(True); w.toggle_preview(True)
    v.select_names(["photo-04.jpg"]); v.view().setFocus()
    QTimer.singleShot(1500, step2)

def step2():
    shot(1)   # vignettes + inspecteur
    w.acts["preview"].setChecked(False); w.toggle_preview(False)
    v = w.view(); v.navigate(home); v.set_level(0)
    QTimer.singleShot(1500, step3)

def step3():
    v = w.view(); v.select_names(["Documents", "Images"])
    v._level_popup()
    QTimer.singleShot(800, step4)

def step4():
    shot(2)   # détails + colonnes + sélecteur d'affichage
    for wd in app.topLevelWidgets():
        if wd.objectName() == "popup" and wd.isVisible():
            wd.close()
    v = w.view(); v.b_rec.setChecked(True); v.filter.setText("photo")
    v.set_locked(True)
    QTimer.singleShot(1600, step5)

def step5():
    shot(3)   # filtre récursif + onglet verrouillé
    v = w.view(); v.filter.clear(); v.b_rec.setChecked(False)
    p = w.panes[0]
    p.new_tab(home + "/Téléchargements", focus=False)
    w.split_to(Qt.Vertical, move_from=(p, p.count() - 1))
    QTimer.singleShot(900, step6)

def step6():
    p = w.panes[0]
    r = p.bar.tabRect(0)
    p._tab_menu(r.center())  # bloquant jusqu'à fermeture : on la ferme via un minuteur
    QTimer.singleShot(100, step8)

def step6b():
    shot(4)
    for wd in app.topLevelWidgets():
        if isinstance(wd, __import__("PySide6.QtWidgets", fromlist=["QMenu"]).QMenu) and wd.isVisible():
            wd.close()

def step8():
    host = w.panes_host
    rr = host.rect()
    from PySide6.QtCore import QRect
    w.drop_overlay.show_zone(QRect(rr.width() // 2, 0, rr.width() - rr.width() // 2, rr.height()), "Scinder à droite")
    QTimer.singleShot(500, lambda: (shot(5), app.quit()))

QTimer.singleShot(1200, step1)
QTimer.singleShot(9200, step6b)
app.exec()
