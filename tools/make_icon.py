"""OBSOLETE: generates the very first Kestrel icon (purple tile). The current icon is
src/kestrel/kestrel.svg; use tools/render_icon.py instead. Kept for history only."""
import sys
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage,
                           QLinearGradient, QPainter, QPainterPath, QPolygonF)

app = QGuiApplication(sys.argv)
S = 256
img = QImage(S, S, QImage.Format_ARGB32)
img.fill(Qt.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.Antialiasing)

bg = QLinearGradient(0, 0, S, S)
bg.setColorAt(0, QColor("#2b5cff"))
bg.setColorAt(1, QColor("#7a3cff"))
p.setBrush(QBrush(bg)); p.setPen(Qt.NoPen)
p.drawRoundedRect(QRectF(8, 8, S - 16, S - 16), 52, 52)

# dossier
back = QPainterPath()
back.addRoundedRect(QRectF(46, 70, 164, 124), 16, 16)
tab = QPainterPath()
tab.addRoundedRect(QRectF(46, 58, 74, 34), 12, 12)
p.setBrush(QColor(255, 255, 255, 120))
p.drawPath(back.united(tab))
front = QLinearGradient(0, 96, 0, 200)
front.setColorAt(0, QColor("#ffffff")); front.setColorAt(1, QColor("#dfe6ff"))
p.setBrush(QBrush(front))
p.drawRoundedRect(QRectF(46, 96, 164, 102), 16, 16)

# éclair
bolt = QPolygonF([QPointF(x, y) for x, y in
                  [(140, 106), (106, 154), (128, 154), (116, 190), (154, 138), (131, 138), (146, 106)]])
p.setBrush(QColor("#ffb020"))
p.drawPolygon(bolt)
p.end()
img.save(sys.argv[1] if len(sys.argv) > 1 else "kestrel.png")
