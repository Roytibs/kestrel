"""Capture d'un dossier Téléchargements varié (icônes de fichiers)."""
import os, sys, shutil
home = "/tmp/dlhome"
shutil.rmtree(home, ignore_errors=True)
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
dl = home + "/Téléchargements"
for d in [dl + "/Logiciels", home + "/Documents", home + "/.config", home + "/.local/share/Trash/files"]:
    os.makedirs(d, exist_ok=True)
open(home + "/.config/user-dirs.dirs", "w").write('XDG_DOWNLOAD_DIR="$HOME/Téléchargements"\nXDG_DOCUMENTS_DIR="$HOME/Documents"\n')
open(home + "/.local/share/Trash/files/vieux.txt", "w").write("x")
names = ["Kestrel-1.5.11-x86_64.AppImage", "Krita-5.2.6-x86_64.AppImage", "photos-vacances.zip", "sources.tar.gz",
         "sauvegarde.7z", "discord-0.0.76.deb", "steam.rpm", "install.sh", "debian-12.8-amd64.iso", "setup.exe",
         "facture-novembre.pdf", "roman.epub", "lettre.docx", "budget.xlsx", "présentation.pptx", "capture.png",
         "bande-annonce.mkv", "podcast.mp3", "notes.txt", "config.json", "page.html", "Inter.ttf", "cle.pem",
         "ubuntu.torrent", "support.stl", "inconnu.dat"]
for i, n in enumerate(names):
    with open(os.path.join(dl, n), "wb") as f:
        f.truncate(10_000 * (i + 3) ** 2)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, QSettings
app = QApplication(sys.argv)
app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K
from kestrel import look
look.PREVIEWS["on"] = False
K.apply_theme(app, os.environ.get("DL_LIGHT") is None); look.init_special_dirs(); look.services()
s = QSettings("Kestrel", "Kestrel"); s.setValue("noInstallPrompt", True)
w = K.MainWindow([dl]); w.resize(1500, 920); w.show()
out = sys.argv[1]

def step1():
    w.view().set_level(0)
    QTimer.singleShot(1200, step2)

def step2():
    w.grab().save(out + "-details.png")
    w.view().set_level(60)
    QTimer.singleShot(1200, step3)

def step3():
    w.grab().save(out + "-grid.png")
    app.quit()

QTimer.singleShot(800, step1)
app.exec()
