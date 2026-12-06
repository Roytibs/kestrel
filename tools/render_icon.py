"""Render src/kestrel/kestrel.svg to the 256 px PNG icons (package and AppImage recipe).

Usage: python3 tools/render_icon.py
"""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = QGuiApplication(sys.argv)
img = QImage(256, 256, QImage.Format_ARGB32)
img.fill(Qt.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.Antialiasing)
QSvgRenderer(os.path.join(ROOT, "src/kestrel/kestrel.svg")).render(p)
p.end()
for dst in ("src/kestrel/kestrel.png", "recipe/kestrel.png"):
    img.save(os.path.join(ROOT, dst))
    print("wrote", dst)
