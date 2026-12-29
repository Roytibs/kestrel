"""Network places (network.py): addresses, Avahi results, the sidebar entries, opening a place
through kio-fuse (a fake service on the session bus: no real server), breadcrumbs and tab
title inside a place, a typed address, errors.
Run: QT_QPA_PLATFORM=offscreen python3 tests/test_network.py"""
import os, sys, tempfile, time
os.environ.setdefault("KESTREL_LANG", "fr")   # the checks read French texts
os.environ["KESTREL_NO_PORTAL_RESTART"] = "1"
tmp = tempfile.mkdtemp()
RUN = os.path.join(tmp, "run")
os.makedirs(RUN, mode=0o700)
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_CACHE_HOME=tmp + "/.cache", KESTREL_INDEX_ROOTS=tmp,
                  XDG_DATA_HOME=tmp + "/share", XDG_RUNTIME_DIR=RUN,
                  KESTREL_FM1_SERVICE=f"org.kestrel.Test.FM{os.getpid()}",
                  KESTREL_SERVICE=f"org.kestrel.Test.K{os.getpid()}",
                  KESTREL_KIOFUSE_SERVICE=f"org.kestrel.Test.KF{os.getpid()}")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox
from PySide6.QtCore import ClassInfo, QObject, QSettings, Slot
from PySide6.QtDBus import QDBusConnection, QDBusConnectionInterface
app = QApplication([]); app.setApplicationName("Kestrel"); app.setOrganizationName("Kestrel")
import kestrel.app as K; from kestrel import look, network as N
K.apply_theme(app, True); look.init_special_dirs()
settings = QSettings("Kestrel", "Kestrel")
settings.setValue("noInstallPrompt", True)
fails = []
def check(label, ok):
    print(("OK  " if ok else "FAIL"), label); ok or fails.append(label)
def wait(ms):
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        app.processEvents(); time.sleep(0.002)
def run_until(cond, timeout=5.0):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end and not cond():
        app.processEvents(); time.sleep(0.005)
    return cond()

# 1. addresses
check("adresse : smb, chemin Windows, //, dav, cifs",
      [N.normalize(t) for t in ("smb://nas/films/", "\\\\NAS\\Films", "//nas/x", "dav://h/d", "cifs://h/s")]
      == ["smb://nas/films", "smb://NAS/Films", "smb://nas/x", "webdav://h/d", "smb://h/s"])
check("adresse : refusées (http, smb:// vide, chemin local)",
      [N.normalize(t) for t in ("http://x", "smb://", "/home/x", "nas/x")] == ["", "", "", ""])
check("adresse : hôte sans protocole dans la fenêtre d'ajout",
      N.normalize("truenas.local/partage", bare_host=True) == "smb://truenas.local/partage"
      and N.normalize("/home/x", bare_host=True) == "")
check("adresse : reconnue dans la barre de chemin, pas un chemin",
      N.is_address("smb://nas/x") and N.is_address("\\\\nas\\x") and not N.is_address("/tmp/x")
      and not N.is_address("dossier") and not N.is_address("http://x"))
check("nom par défaut : dernier dossier, sinon serveur sans .local",
      N.default_name("smb://truenas.local/Films%20HD") == "Films HD" and N.default_name("smb://truenas.local") == "truenas")
out = ("+;enp3;IPv4;truenas;_smb._tcp;local\n"
       "=;enp3;IPv6;truenas;_smb._tcp;local;truenas.local;fe80::1;445;\n"
       "=;enp3;IPv4;truenas;_smb._tcp;local;truenas.local;192.168.1.92;445;\n"
       "=;enp3;IPv4;Mon\\032serveur\\046maison;_sftp-ssh._tcp;local;box.local;192.168.1.5;22;\n"
       "=;enp3;IPv4;imprimante;_ipp._tcp;local;printer.local;192.168.1.9;631;\n")
check("avahi : un serveur par protocole, noms décodés, imprimantes ignorées",
      N.parse_avahi(out) == [("Mon serveur.maison (SFTP)", "sftp://box.local"), ("truenas (SMB)", "smb://truenas.local")])
check("message d'erreur : conseil pour un accès refusé",
      "mot de passe" in N.friendly_error("Access denied to smb://nas/x"))

# 2. saved places
check("emplacements : ajout, renommage par adresse, suppression",
      N.add(settings, "Films", "smb://nas/films/") and N.add(settings, "", "\\\\nas\\photos")
      and N.add(settings, "Mes films", "smb://nas/films") and not N.add(settings, "x", "http://x")
      and N.add(settings, "Docs", "smb://ana@nas/docs")
      and N.load(settings) == [{"name": "photos", "url": "smb://nas/photos", "user": ""},
                               {"name": "Mes films", "url": "smb://nas/films", "user": ""},
                               {"name": "Docs", "url": "smb://nas/docs", "user": "ana"}])
N.remove(settings, "smb://nas/docs")
N.remove(settings, "smb://nas/photos")
settings.setValue(N.SETTING, settings.value(N.SETTING)[:-1] + ', {"name": "cassé"}, 7]')
check("emplacements : entrées invalides ignorées", N.load(settings) == [{"name": "Mes films", "url": "smb://nas/films", "user": ""}])
settings.setValue(N.SETTING, "pas du json")
check("emplacements : réglage illisible = aucun", N.load(settings) == [])
N.save(settings, [{"name": "Mon NAS", "url": "smb://nas/share"}])

# 3. where a place is mounted
FUSE = os.path.join(RUN, "kio-fuse-T3st")
places = N.load(settings)
check("chemin kio-fuse : adresse retrouvée", N.mounted_url(FUSE + "/smb/nas/share/a b") == "smb://nas/share/a b"
      and N.mounted_url(tmp) == "")
check("fil d'Ariane : nom de l'emplacement et sa racine",
      N.crumb_root(FUSE + "/smb/nas/share/sub", places) == ("Mon NAS", FUSE + "/smb/nas/share"))
check("fil d'Ariane : serveur sans emplacement enregistré",
      N.crumb_root(FUSE + "/sftp/box.local/home", places) == ("box", FUSE + "/sftp/box.local")
      and N.crumb_root(tmp, places) is None)

# 4. the window, with a fake kio-fuse on the session bus
bus = QDBusConnection.sessionBus()
if not bus.isConnected():
    print("--   pas de bus de session : ouverture par kio-fuse non testée")
else:
    calls = []

    @ClassInfo({"D-Bus Interface": "org.kde.KIOFuse.VFS"})
    class FakeKioFuse(QObject):
        @Slot(str, result=str)
        def mountUrl(self, url):  # noqa: N802
            calls.append(url)
            scheme, rest = url.split("://", 1)
            password = None
            if "@" in rest.split("/", 1)[0]:   # user[:password]@host: the password stays out of the path
                cred, host = rest.split("@", 1)
                user, _, password = cred.partition(":")
                rest = user + "@" + host
                password = password or None
            path = os.path.join(FUSE, scheme, rest)
            readable = not os.path.isdir(path) or os.access(path, os.R_OK)
            if os.path.isdir(path):
                os.chmod(path, 0o755)
            if not rest.endswith("missing"):
                os.makedirs(os.path.join(path, "sub"), exist_ok=True)
                if not os.path.exists(os.path.join(path, "film.mkv")):
                    open(os.path.join(path, "film.mkv"), "w").close()
            if "secret" in rest:   # a share that needs ana / bon
                if password is not None:
                    os.chmod(path, 0o755 if password == "bon" else 0)
                elif not readable or "@" not in rest:   # kio-fuse keeps what it was given
                    os.chmod(path, 0)
            return path
    fake = FakeKioFuse()
    check("faux kio-fuse en place", bus.registerObject(N.KIOFUSE_PATH, fake, QDBusConnection.ExportAllSlots)
          and bus.registerService(N.KIOFUSE))
    check("kio-fuse disponible", N.available())
    warned = []
    QMessageBox.warning = staticmethod(lambda *a, **k: (warned.append(a[2]), QMessageBox.Ok)[1])
    w = K.MainWindow([tmp], no_session=True); w.resize(1000, 600); w.show(); wait(400)
    v = w.view()
    sb = w.sidebar
    def entry(text):
        stg = next(sb.tree.topLevelItem(i) for i in range(sb.tree.topLevelItemCount())
                   if sb.tree.topLevelItem(i).data(0, K.SidebarDelegate.PATH) == "storage")
        return next((stg.child(i) for i in range(stg.childCount()) if stg.child(i).text(0) == text), None)
    nas = entry("Mon NAS")
    check("barre latérale : l'emplacement dans Stockage, sans ligne d'ajout",
          nas is not None and entry("Ajouter un NAS…") is None)
    import kestrel.sidebar as SBM
    menus = []

    class RecMenu(SBM.QMenu):
        def exec(self, *a):
            menus.append([x.text() for x in self.actions()])
    _menu_cls, SBM.QMenu = SBM.QMenu, RecMenu
    stg = nas.parent()
    for item in (stg, nas, stg.child(0)):   # the section, a network place, a drive
        sb._menu(sb.tree.visualItemRect(item).center())
    SBM.QMenu = _menu_cls
    check(f"clic droit dans Stockage : ajouter un partage ({len(menus)} menus)",
          len(menus) == 3 and all("Ajouter un NAS ou un partage réseau…" in m for m in menus))
    ROOT = os.path.join(FUSE, "smb", "nas", "share")
    sb._clicked(nas, 0)
    check("clic : monté par kio-fuse et ouvert", run_until(lambda: v.current == ROOT) and calls == ["smb://nas/share"])
    check("fil d'Ariane : commence au nom de l'emplacement", [b[0] for b in v.pathbar._buttons] == ["Mon NAS"])
    check("onglet : nom de l'emplacement", w.active_pane.bar.tabText(w.active_pane.bar.currentIndex()) == "Mon NAS")
    check("contenu du partage listé", run_until(lambda: v.proxy.rowCount() == 2))
    v.navigate(os.path.join(ROOT, "sub")); wait(100)
    check("fil d'Ariane dans un sous-dossier", [b[0] for b in v.pathbar._buttons] == ["Mon NAS", "sub"])
    check("dossier parent possible dans le partage", v.b_up.isEnabled())
    # a typed address, the server's top folder: no going up into kio-fuse's own folders
    v.pathbar.start_edit(); v.pathbar.edit.setText("smb://nas"); v.pathbar._entered()
    TOP = os.path.join(FUSE, "smb", "nas")
    check("adresse tapée dans la barre de chemin : ouverte", run_until(lambda: v.current == TOP))
    check("sommet du serveur : pas de dossier parent", not v.b_up.isEnabled())
    v.up(); wait(50)
    check("sommet du serveur : Alt+Haut sans effet", v.current == TOP)
    # errors: a share kio-fuse cannot give
    w.open_network("smb://nas/missing")
    check(f"partage inaccessible : message ({warned[-1][:40] if warned else ''})",
          run_until(lambda: bool(warned)) and "« missing »" in warned[-1] and v.current == TOP)
    # new tab, removal
    n0 = w.active_pane.bar.count()
    w.open_network("smb://nas/share", new_tab=True)
    check("ouvrir dans un nouvel onglet", run_until(lambda: w.active_pane.bar.count() == n0 + 1))
    w.remove_network_place("smb://nas/share")
    check("retirer : plus dans la barre latérale", entry("Mon NAS") is None and N.load(settings) == [])
    # credentials: kio-fuse cannot ask, Kestrel does, and the wallet keeps the password
    from kestrel import keyring as KR
    wallet, asked = {}, []
    KR.lookup = lambda u, user: wallet.get((u, user))
    KR.store = lambda u, user, pw, label: wallet.__setitem__((u, user), pw) or True
    KR.forget = lambda u, user: wallet.pop((u, user), None)
    answers = []

    class FakeLogin:
        def __init__(self, parent, name, url, user="", error=""):
            asked.append((name, url, user, error))
        def exec(self):
            return 1 if answers else 0
        def values(self):
            return answers.pop(0)
    N.LoginDialog = FakeLogin
    N.add(settings, "Secret", "smb://nas/secret"); sb.refresh()
    v = w.view()   # the tab opened just above
    answers[:] = [("ana", "mauvais", True), ("ana", "bon", True)]
    SEC = os.path.join(FUSE, "smb", "ana@nas", "secret")
    w.open_network("smb://nas/secret")
    check("identifiant : demandé quand le serveur refuse, redemandé après un mauvais mot de passe",
          run_until(lambda: v.current == SEC) and len(asked) == 2 and asked[0][3] == ""
          and "refusé" in asked[1][3] and asked[1][2] == "ana")
    check("identifiant : mot de passe gardé dans le portefeuille, utilisateur retenu",
          wallet == {("smb://nas/secret", "ana"): "bon"} and N.load(settings)[-1]["user"] == "ana")
    check("identifiant : le fil d'Ariane garde le nom de l'emplacement", [b[0] for b in v.pathbar._buttons] == ["Secret"])
    os.chmod(SEC, 0); asked.clear(); v.navigate(tmp); wait(50)   # kio-fuse restarted: credentials lost
    w.open_network("smb://nas/secret")
    check("identifiant : mot de passe du portefeuille utilisé sans rien demander",
          run_until(lambda: v.current == SEC) and asked == [])
    os.chmod(SEC, 0); wallet[("smb://nas/secret", "ana")] = "vieux"; v.navigate(tmp); wait(50)
    answers[:] = [("ana", "bon", False)]
    w.open_network("smb://nas/secret")
    check("identifiant : mot de passe périmé du portefeuille oublié, puis demandé",
          run_until(lambda: v.current == SEC) and len(asked) == 1 and wallet == {})
    os.chmod(SEC, 0); v.navigate(tmp); wait(50); asked.clear(); answers[:] = []
    w.open_network("smb://nas/secret"); run_until(lambda: len(asked) == 1); wait(100)
    check("identifiant : annuler laisse la vue où elle était", v.current == tmp)
    wallet[("smb://nas/secret", "ana")] = "bon"
    w.remove_network_place("smb://nas/secret")
    check("retirer : le mot de passe quitte le portefeuille", run_until(lambda: wallet == {}))
    check("adresse avec utilisateur : gardé à part", N.strip_user("smb://ana@nas/x") == "smb://nas/x"
          and N.user_of("smb://ana:pw@nas/x") == "ana" and N.with_user("smb://nas/x", "a b", "p@ss/:") == "smb://a%20b:p%40ss%2F%3A@nas/x"
          and N.mounted_url(SEC) == "smb://nas/secret")
    # the add dialog: a bare host is a Windows share, the name follows the address
    d = N.PlaceDialog(w)
    ok = d.buttons.button(QDialogButtonBox.Ok)
    check("fenêtre d'ajout : rien à ajouter tant que l'adresse est vide", not ok.isEnabled())
    d.address.setText("truenas.local/Films")
    check("fenêtre d'ajout : adresse et nom proposés", ok.isEnabled() and d.values() == ("Films", "smb://truenas.local/Films"))
    d._found([("truenas (SMB)", "smb://truenas.local")])
    d._pick(d.servers.item(0))
    check("fenêtre d'ajout : clic sur un serveur trouvé", d.address.text() == "smb://truenas.local/")
    d.reject()
    w.close()
    bus.unregisterService(N.KIOFUSE)
    bus.unregisterObject(N.KIOFUSE_PATH)

import shutil
shutil.rmtree(tmp, ignore_errors=True)
print("\nTOUS LES TESTS OK" if not fails else f"\nÉCHEC ({len(fails)})")
sys.exit(1 if fails else 0)
