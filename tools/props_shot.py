import os, sys, shutil, subprocess
home = "/tmp/prophome"; shutil.rmtree(home, ignore_errors=True)
os.environ["HOME"] = home; os.environ["XDG_CONFIG_HOME"] = home + "/.config"; os.environ["XDG_CACHE_HOME"] = home + "/.cache"
os.environ["XDG_DATA_HOME"] = home + "/.local/share"
films = home + "/FILMS"; os.makedirs(films); os.makedirs(home + "/.local/share/applications")
vid = films + "/A.l.abordage.2020.FRENCH.1080p.HDTV.AVC.AC3.mkv"
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=25", "-f", "lavfi", "-i",
                "sine=frequency=440:sample_rate=48000", "-t", "4", "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "ac3", "-ac", "2", "-metadata:s:a:0", "language=fre", "-metadata", "title=À l'abordage", vid])
for i in range(6):
    open(films + f"/Film {i + 1}.mkv", "wb").write(b"0" * 1000)
for did, name, mimes in (("mpc-qt.desktop", "Media Player Classic Qute Theater", "video/x-matroska;video/mp4;"),
                         ("vlc.desktop", "VLC media player", "video/x-matroska;audio/mpeg;"),
                         ("gedit.desktop", "Éditeur de texte", "text/plain;")):
    open(home + "/.local/share/applications/" + did, "w").write(
        f"[Desktop Entry]\nType=Application\nName={name}\nExec=true %U\nIcon=video-x-generic\nMimeType={mimes}\n")
subprocess.run(["xdg-mime", "default", "mpc-qt.desktop", "video/x-matroska"], env=os.environ)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtCore import QTimer, QSettings
app = QApplication(sys.argv); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K
from kestrel import look
app.setWindowIcon(QIcon(os.path.join(os.path.dirname(K.__file__), "kestrel.png")))
K.apply_theme(app, True); look.init_special_dirs(); look.services()
QSettings("Kestrel", "Kestrel").setValue("noInstallPrompt", True)
w = K.MainWindow([films]); w.resize(1500, 860); w.move(0, 0); w.show()
out = sys.argv[1]
def shot(n): subprocess.run(["import", "-window", "root", f"{out}-{n}.png"])
state = {}
def s1():
    v = w.view(); v.select_names([os.path.basename(vid)])
    w.properties()
    QTimer.singleShot(1500, s2)
def s2():
    dlg = [d for d in app.topLevelWidgets() if isinstance(d, K.PropertiesDialog)][0]
    state["d"] = dlg; dlg.move(820, 120); dlg.grab().save(f"{out}-g1.png")
    dlg.tabs.setCurrentIndex(1); QTimer.singleShot(400, s3)
def s3():
    d = state["d"]; d.grab().save(f"{out}-g2.png"); d.tabs.setCurrentIndex(2); d._start_hash("sha256"); QTimer.singleShot(1500, s4)
def s4():
    d = state["d"]; d.compare.setText(d.hash_rows["sha256"][0].text()); QTimer.singleShot(400, s5)
def s5():
    d = state["d"]; d.grab().save(f"{out}-g3.png"); d.tabs.setCurrentIndex(3); QTimer.singleShot(1500, s6)
def s6():
    state["d"].grab().save(f"{out}-g4.png"); state["d"].close()
    w.view().navigate(home); QTimer.singleShot(600, s7)
def s7():
    w.view().select_names(["FILMS"]); w.properties(); QTimer.singleShot(1500, s8)
def s8():
    d = [d for d in app.topLevelWidgets() if isinstance(d, K.PropertiesDialog) and d.isVisible()][0]
    d.move(820, 120); shot(5); d.close(); app.quit()
QTimer.singleShot(1200, s1)
app.exec()
