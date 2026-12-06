import os, sys, shutil, subprocess
home = "/tmp/prevhome"; shutil.rmtree(home, ignore_errors=True)
os.environ["HOME"] = home; os.environ["XDG_CONFIG_HOME"] = home + "/.config"; os.environ["XDG_CACHE_HOME"] = home + "/.cache"
d = home + "/FILMS"; os.makedirs(d)
srcs = [("testsrc2", "A.Ghost.Story.2017.MULTi.1080p.WEB.H265-FW.mkv"), ("mandelbrot", "A.History.of.Violence.2005.MULTI.1080p.mkv"),
        ("life=s=320x180:mold=10:ratio=0.5:death_color=#C83232:life_color=#00ff00", "A.l.abordage.2020.FRENCH.1080p.HDTV.AVC.AC3.mkv"),
        ("cellauto=s=320x180", "After.Hours.1985.MULTI.VFI.1080p.mkv"), ("smptehdbars", "Aftersun (2022) VOSTFR 1080p.mp4")]
for src, name in srcs:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", src if "=" in src else src + "=size=640x360:rate=25",
                    "-t", "3", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", os.path.join(d, name)])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon, QImage, QPainter, QColor, QLinearGradient, QRadialGradient
from PySide6.QtCore import QTimer, QSettings, Qt, QRectF
app = QApplication(sys.argv); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
for i, (a, b) in enumerate([("#0f2027", "#f9d423"), ("#ff5f6d", "#ffc371"), ("#1d976c", "#93f9b9")]):
    img = QImage(900, 600, QImage.Format_RGB32); p = QPainter(img)
    g = QLinearGradient(0, 0, 900, 600); g.setColorAt(0, QColor(a)); g.setColorAt(1, QColor(b)); p.fillRect(img.rect(), g)
    p.setBrush(QColor(255, 255, 255, 120)); p.setPen(Qt.NoPen); p.drawEllipse(QRectF(200 + i * 100, 150, 260, 260)); p.end()
    img.save(os.path.join(d, f"PXL_2025090{i + 5}_14011585{i}.jpg"))
import kestrel.app as K
from kestrel import look
app.setWindowIcon(QIcon(os.path.join(os.path.dirname(K.__file__), "kestrel.png")))
K.apply_theme(app, True); look.init_special_dirs(); look.services()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
w = K.MainWindow([d]); w.resize(1500, 860); w.move(0, 0); w.show()
out = sys.argv[1]
def shot(n): subprocess.run(["import", "-window", "root", f"{out}-{n}.png"])
def s1():
    v = w.view(); v.set_level(14); QTimer.singleShot(4500, s2)
def s2():
    shot(1); w.view().set_level(55); QTimer.singleShot(2500, s3)
def s3():
    shot(2)
    w.acts["preview"].setChecked(True); w.toggle_preview(True)
    w.view().select_names(["A.l.abordage.2020.FRENCH.1080p.HDTV.AVC.AC3.mkv"]); QTimer.singleShot(2500, s4)
def s4():
    shot(3)
    cache = os.path.join(home, ".cache/thumbnails/large")
    print("aperçus dans le cache freedesktop :", len(os.listdir(cache)) if os.path.isdir(cache) else 0)
    img = QImage(os.path.join(cache, sorted(os.listdir(cache))[0]))
    print("étiquettes :", img.text("Thumb::URI")[:60], img.text("Thumb::MTime"))
    app.quit()
QTimer.singleShot(1200, s1)
app.exec()
