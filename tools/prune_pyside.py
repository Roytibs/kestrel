#!/usr/bin/env python3
"""Remove the parts of PySide6-Essentials that Kestrel never loads from an AppImage tree.

    tools/prune_pyside.py SITE_PACKAGES

The Essentials wheel carries QML, Quick, Designer, Help, Lottie, the Qt tools… (about 300 MB
unpacked). Kept: the Python modules listed in KEEP_MODULES, the plugins outside DROP_PLUGINS,
Qt's own translations, and every library of Qt/lib that something kept needs (the NEEDED
entries, followed transitively). The run fails if a kept file needs a bundled library that is
missing, so a plugin cannot be left without its dependencies.
"""
import glob
import os
import shutil
import subprocess
import sys

# Python modules: the application's, plus QtTest and QtSvg for the test suites
KEEP_MODULES = {"QtCore", "QtGui", "QtWidgets", "QtDBus", "QtMultimedia", "QtNetwork", "QtSvg",
                "QtTest", "QtPdf", "QtPdfWidgets"}
# plugin folders and platform plugins that a desktop file manager does not use
DROP_PLUGINS = ["designer", "qmltooling", "sqldrivers", "printsupport", "vectorimageformats",
                "networkinformation", "wayland-graphics-integration-server",
                "egldeviceintegrations", "platforms/libqeglfs.so", "platforms/libqlinuxfb.so",
                "platforms/libqminimalegl.so", "platforms/libqvkkhrdisplay.so",
                "platforms/libqvnc.so",
                # shipped by the wheel without libQt6VirtualKeyboard: never loads anyway
                "platforminputcontexts/libqtvirtualkeyboardplugin.so"]
# PySide6's tools, headers and type descriptions: not needed to run
DROP_PACKAGE = ["assistant", "designer", "linguist", "lrelease", "lupdate", "qmlformat",
                "qmllint", "qmlls", "svgtoqml", "doc", "include", "glue", "typesystems",
                "scripts", "Qt/qml", "Qt/metatypes", "Qt/libexec"]
# libraries provided by the bundle (the others come from the system)
BUNDLED_PREFIXES = ("libQt6", "libicu", "libav", "libsw", "libpyside6", "libshiboken6")


def needed(path):
    """The NEEDED entries of an ELF file."""
    out = subprocess.run(["readelf", "-d", path], capture_output=True, text=True).stdout
    return [line.split("[", 1)[1].split("]", 1)[0] for line in out.splitlines() if "(NEEDED)" in line]


def is_elf(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def remove(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def main(site):
    pyside = os.path.join(site, "PySide6")
    qt = os.path.join(pyside, "Qt")
    before = du(pyside)
    for name in DROP_PACKAGE:
        remove(os.path.join(pyside, name))
    for name in DROP_PLUGINS:
        remove(os.path.join(qt, "plugins", name))
    for so in glob.glob(os.path.join(pyside, "Qt*.abi3.so")):
        module = os.path.basename(so).split(".")[0]
        if module not in KEEP_MODULES:
            remove(so)
            remove(os.path.join(pyside, module + ".pyi"))
    if "QtQml" not in KEEP_MODULES:
        for f in glob.glob(os.path.join(pyside, "libpyside6qml.abi3.so*")):
            remove(f)
    for f in glob.glob(os.path.join(qt, "translations", "*.qm")):
        if not os.path.basename(f).startswith(("qtbase_", "qt_")):
            remove(f)

    # the libraries of Qt/lib that the kept files need, transitively
    lib = os.path.join(qt, "lib")
    roots = [p for p in glob.glob(os.path.join(pyside, "**", "*"), recursive=True)
             if not p.startswith(lib + os.sep) and os.path.isfile(p) and not os.path.islink(p)
             and is_elf(p)]
    roots += [p for p in glob.glob(os.path.join(site, "shiboken6", "*")) if is_elf(p)]
    keep, todo, missing = set(), list(roots), []
    while todo:
        path = todo.pop()
        for name in needed(path):
            if not name.startswith(BUNDLED_PREFIXES):
                continue
            target = os.path.join(lib, name)
            if name.startswith(("libpyside6", "libshiboken6")):
                continue   # beside the modules, not in Qt/lib
            if not os.path.exists(target):
                missing.append(f"{os.path.relpath(path, site)} needs {name}")
                continue
            real = os.path.realpath(target)
            if real not in keep:
                keep.add(real)
                todo.append(real)
    if missing:
        sys.exit("prune_pyside: missing libraries:\n  " + "\n  ".join(sorted(set(missing))))
    for f in os.listdir(lib):
        path = os.path.join(lib, f)
        if os.path.realpath(path) not in keep:
            remove(path)
    print(f"prune: PySide6 {before // 2**20} MB -> {du(pyside) // 2**20} MB, "
          f"{len(keep)} libraries kept in Qt/lib")


def du(path):
    total = 0
    for dirpath, _, files in os.walk(path):
        for f in files:
            p = os.path.join(dirpath, f)
            if not os.path.islink(p):
                total += os.path.getsize(p)
    return total


if __name__ == "__main__":
    main(sys.argv[1])
