"""Kestrel — a copy of the Qt libraries outside the AppImage, for a faster start.

An AppImage is mounted afresh (FUSE) at every launch, and its files are read and decompressed
again each time: Qt and PySide's modules alone cost ~70 ms of a ~370 ms start. Once per
AppImage, Kestrel copies the files every start loads into ~/.cache/Kestrel/qt/<key>/ (about
85 MB); later starts load them from there:

- the Qt libraries by absolute path through ctypes, before PySide6 is imported: the dynamic
  loader then reuses them, by soname, for everything that needs them;
- PySide's own modules (QtCore…) through an import finder pointing at the copies;
- Python files: Kestrel's package, and the standard library modules a session had loaded
  (whole packages), first on the import path.

Everything else (plugins, the audio and PDF parts, Python) still comes from the AppImage. The
key is the AppImage file (path, size, mtime), and each copy must have the size of its original:
any mismatch, missing file or error means a normal start. Only used inside a mounted AppImage
(APPDIR under /…/.mount_*); this module imports nothing from Qt.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
import zlib

MANIFEST = "manifest.json"
# libraries, dependencies first: loading one whose dependency is not loaded yet would read
# that dependency from the AppImage
LIBS = ["PySide6/Qt/lib/libicudata.so.*", "PySide6/Qt/lib/libicuuc.so.*",
        "PySide6/Qt/lib/libicui18n.so.*", "PySide6/Qt/lib/libQt6Core.so.6",
        "PySide6/Qt/lib/libQt6DBus.so.6", "PySide6/Qt/lib/libQt6Gui.so.6",
        "PySide6/Qt/lib/libQt6Widgets.so.6", "PySide6/Qt/lib/libQt6Svg.so.6",
        "PySide6/Qt/lib/libQt6WaylandClient.so.6", "PySide6/Qt/lib/libQt6XcbQpa.so.6",
        "shiboken6/libshiboken6.abi3.so.*", "PySide6/libpyside6.abi3.so.*"]
# the windowing library of the other session type is not loaded
PLATFORM_LIBS = {"wayland": "libQt6WaylandClient", "xcb": "libQt6XcbQpa"}
MODULES = {"shiboken6.Shiboken": "shiboken6/Shiboken.abi3.so",
           "PySide6.QtCore": "PySide6/QtCore.abi3.so", "PySide6.QtGui": "PySide6/QtGui.abi3.so",
           "PySide6.QtWidgets": "PySide6/QtWidgets.abi3.so",
           "PySide6.QtDBus": "PySide6/QtDBus.abi3.so"}


def appimage_site() -> str | None:
    """The AppImage's site-packages when running from a mounted AppImage, else None."""
    appdir = os.environ.get("APPDIR", "")
    if (os.environ.get("KESTREL_NO_QT_CACHE") or not os.environ.get("APPIMAGE")
            or "/.mount_" not in appdir or not sys.prefix.startswith(appdir.rstrip("/") + "/")):
        return None
    for p in sys.path:
        if p.endswith("site-packages") and os.path.isdir(os.path.join(p, "PySide6")):
            return p
    return None


def cache_root() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "Kestrel", "qt")


def cache_key() -> str:
    """Names the AppImage file: a new or rebuilt AppImage gets a new copy."""
    st = os.stat(os.environ["APPIMAGE"])
    path = os.path.realpath(os.environ["APPIMAGE"]).encode("utf-8", "surrogateescape")
    return f"{st.st_size}-{st.st_mtime_ns}-{zlib.crc32(path):08x}"


def _platform() -> str:
    qpa = os.environ.get("QT_QPA_PLATFORM", "")
    if qpa.startswith("xcb") or (not qpa and not os.environ.get("WAYLAND_DISPLAY")):
        return "xcb"
    return "wayland" if qpa.startswith("wayland") or not qpa else ""


def preload() -> str | None:
    """Load the cached copies, if this AppImage has a complete one; their folder, or None."""
    if "shiboken6" in sys.modules or "PySide6" in sys.modules:
        return None   # Qt already loaded from the AppImage: a second copy would crash
    try:
        site = appimage_site()
        if not site:
            return None
        folder = os.path.join(cache_root(), cache_key())
        with open(os.path.join(folder, MANIFEST)) as f:
            entries = json.load(f)
        # every copy must match its original: a different AppImage at the same place and
        # time, or a damaged copy, falls back to a normal start
        for e in entries:
            if (os.path.getsize(os.path.join(folder, e["file"])) != e["size"]
                    or os.path.getsize(os.path.join(site, e["src"])) != e["size"]):
                return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    import ctypes
    skip = [lib for plat, lib in PLATFORM_LIBS.items() if plat != _platform()]
    try:
        for e in entries:
            if e.get("module") is None and not any(e["file"].startswith(s) for s in skip):
                ctypes.CDLL(os.path.join(folder, e["file"]), mode=ctypes.RTLD_GLOBAL)
    except OSError:
        return None   # the libraries loaded so far are the same files: harmless
    modules = {e["module"]: os.path.join(folder, e["file"]) for e in entries if e.get("module")}
    sys.meta_path.insert(0, _Finder(modules))
    stdlib = os.path.join(folder, "python", "stdlib")
    if os.path.isdir(stdlib):
        sys.path.insert(0, stdlib)   # modules not copied are still found further on
    return folder


def package_copy(folder: str) -> str | None:
    """The copy of Kestrel's package in a cache folder from preload(), if there is one."""
    path = os.path.join(folder, "python", "kestrel")
    return path if os.path.isfile(os.path.join(path, "__init__.py")) else None


class _Finder:
    """Imports PySide's modules from the cached copies."""

    def __init__(self, modules):
        self.modules = modules

    def find_spec(self, name, path=None, target=None):
        f = self.modules.get(name)
        if f is None:
            return None
        import importlib.machinery
        import importlib.util
        return importlib.util.spec_from_file_location(
            name, f, loader=importlib.machinery.ExtensionFileLoader(name, f))


def fill() -> bool:
    """Copy this AppImage's files into the cache, if not done yet; remove the copies of other
    AppImages. Runs in a background thread; True when a complete copy is in place."""
    site = appimage_site()
    if not site:
        return False
    import glob
    root = cache_root()
    key = cache_key()
    folder = os.path.join(root, key)
    if os.path.exists(os.path.join(folder, MANIFEST)):
        return True
    tmp = f"{folder}.{os.getpid()}.part"
    try:
        os.makedirs(tmp, exist_ok=True)
        entries = []
        sources = [(p, None) for pattern in LIBS for p in sorted(glob.glob(os.path.join(site, pattern)))]
        sources += [(os.path.join(site, rel), name) for name, rel in MODULES.items()]
        _copy_python(os.path.join(tmp, "python"))
        for src, module in sources:
            if not os.path.isfile(src):
                if module is None:
                    continue   # a library this build has not got (no X11 support…)
                raise OSError(f"missing {src}")
            name = os.path.basename(src)
            shutil.copyfile(src, os.path.join(tmp, name))
            entries.append({"file": name, "src": os.path.relpath(src, site),
                            "size": os.path.getsize(src), "module": module})
        with open(os.path.join(tmp, MANIFEST), "w") as f:
            json.dump(entries, f)
        try:
            os.rename(tmp, folder)
        except OSError:   # another Kestrel finished first
            shutil.rmtree(tmp, ignore_errors=True)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    for other in os.listdir(root):
        path = os.path.join(root, other)
        # other AppImages' copies, and copies left unfinished (Kestrel closed meanwhile)
        if other != key and (not other.endswith(".part") or time.time() - os.path.getmtime(path) > 3600):
            shutil.rmtree(path, ignore_errors=True)
    return True


def _copy_python(dest: str):
    """Kestrel's package, and the standard library modules loaded by now (whole packages,
    so that their other modules are found too), with their bytecode: copy2 keeps the
    modification times the bytecode is checked against."""
    import sysconfig
    stdlib = os.path.realpath(sysconfig.get_paths()["stdlib"])
    done = set()
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        top = name.partition(".")[0]
        if not f or top in done or not os.path.realpath(f).startswith(stdlib + os.sep):
            continue
        rel = os.path.relpath(os.path.realpath(f), stdlib)
        if rel.startswith(("site-packages", "lib-dynload")):
            continue
        done.add(top)
        if os.path.isdir(os.path.join(stdlib, top)):
            shutil.copytree(os.path.join(stdlib, top), os.path.join(dest, "stdlib", top),
                            copy_function=shutil.copy2, dirs_exist_ok=True)
        elif os.path.isfile(os.path.join(stdlib, top + ".py")):
            os.makedirs(os.path.join(dest, "stdlib", "__pycache__"), exist_ok=True)
            shutil.copy2(os.path.join(stdlib, top + ".py"), os.path.join(dest, "stdlib", top + ".py"))
            pyc = os.path.join("__pycache__", f"{top}.{sys.implementation.cache_tag}.pyc")
            if os.path.isfile(os.path.join(stdlib, pyc)):
                shutil.copy2(os.path.join(stdlib, pyc), os.path.join(dest, "stdlib", pyc))
    here = os.path.dirname(os.path.abspath(__file__))
    shutil.copytree(here, os.path.join(dest, "kestrel"), copy_function=shutil.copy2)


def fill_later(delay: float = 20.0):
    """Fill the cache in a background thread after delay seconds (after the start, so the
    copy does not compete with it), once per AppImage."""
    if not appimage_site():
        return
    t = threading.Timer(delay, lambda: fill())
    t.daemon = True
    t.start()
