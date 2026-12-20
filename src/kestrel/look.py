"""Kestrel — look and feel: palette, vector icons, stylesheet, thumbnails and custom rendering."""
from __future__ import annotations

import os
import time
from collections import OrderedDict

from PySide6.QtCore import (QObject, QRect, QRectF, QRunnable, QSize,
                            QStandardPaths, Qt, QThreadPool, QTimer, Signal, Slot)
from PySide6.QtGui import (QIconEngine, QColor, QFont, QFontMetrics, QIcon, QImage, QImageReader,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .core import HOME
from .i18n import tr

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------
DARK = dict(dark=True, head="#141517", side="#1a1b1e", base="#1e2023", hover="#2a2d32",
            sel="#1d5e93", selb="#3b8fdc", seltext="#ffffff", text="#d7dadf", dim="#8b9099",
            border="#2b2e33", chip="#2e3238", input="#17181b", acc="#3b8fdc", icon="#c4c8ce",  # i18n: no
            danger="#e5484d", card="#25282c")
LIGHT = dict(dark=False, head="#e4e6ea", side="#eff1f3", base="#ffffff", hover="#e8eef6",
             sel="#cde2fb", selb="#2f7ad9", seltext="#10243d", text="#1f2328", dim="#6b7280",
             border="#d9dce1", chip="#eceef1", input="#ffffff", acc="#2f7ad9", icon="#3b4048",
             danger="#d93036", card="#f4f6f8")
T: dict = dict(DARK)


def set_palette(dark: bool):
    """Switch the global theme palette T to dark or light and drop cached icons."""
    T.clear()
    T.update(DARK if dark else LIGHT)
    _ITEM_CACHE.clear()
    _SCALED.clear()


# --------------------------------------------------------------------------
# Icônes
# --------------------------------------------------------------------------
_ICON_DIR = os.path.join(QStandardPaths.writableLocation(QStandardPaths.CacheLocation) or "/tmp/kestrel",
                         "icons")
_ICONS: dict = {}

# Pictogrammes au trait (couleur du thème) — tracés originaux, grille 24 px
LINE = {
    "back": '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    "forward": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "chev-down": '<path d="M7 10l5 5 5-5"/>',
    "chev-right": '<path d="M10 7l5 5-5 5"/>',
    "bookmark": '<path d="M7 3.5h10v17l-5-3.6-5 3.6z"/>',
    "bookmark-on": '<path d="M7 3.5h10v17l-5-3.6-5 3.6z" fill="@c"/>',
    "more": '<circle cx="12" cy="5.5" r="1.2" fill="@c"/><circle cx="12" cy="12" r="1.2" fill="@c"/>'
            '<circle cx="12" cy="18.5" r="1.2" fill="@c"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "close": '<path d="M7 7l10 10M17 7L7 17"/>',
    "tab-close": '<path d="M7.5 7.5l9 9M16.5 7.5l-9 9" stroke-width="2"/>',
    "min": '<path d="M6 12h12"/>',
    "max": '<rect x="6" y="6" width="12" height="12" rx="1.2"/>',
    "restore": '<rect x="5.5" y="8.5" width="10" height="10" rx="1.2"/><path d="M8.5 8.5V5.5h10v10h-3"/>',
    "sidebar": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M9.5 4.5v15"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "drive": '<rect x="3.5" y="13" width="17" height="6.5" rx="1.5"/><path d="M5.5 13l2.3-7.5h8.4L18.5 13"/>'
             '<path d="M16.5 16.2h.01"/>',
    "places": '<path d="M3.5 7.5a2 2 0 0 1 2-2h3.8l2 2h7.2a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "grid": '<rect x="4.5" y="4.5" width="6" height="6" rx="1"/><rect x="13.5" y="4.5" width="6" height="6" rx="1"/>'
            '<rect x="4.5" y="13.5" width="6" height="6" rx="1"/><rect x="13.5" y="13.5" width="6" height="6" rx="1"/>',
    "list": '<path d="M9 6.5h11M9 12h11M9 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01"/>',
    "split": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M12 4.5v15"/>',
    "eye": '<path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "terminal": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M7.5 9.5l3 2.5-3 2.5M13 15h3.5"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6.5a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2"/>',
    "cut": '<circle cx="6.5" cy="17" r="2.6"/><circle cx="17.5" cy="17" r="2.6"/><path d="M8.6 15.4L18 4.5M15.4 15.4L6 4.5"/>',
    "paste": '<rect x="5.5" y="5" width="13" height="15.5" rx="2"/><path d="M9 5V3.5h6V5"/>',
    "rename": '<path d="M4.5 19.5h3.8L18.8 9l-3.8-3.8L4.5 15.7z"/>',
    "batch": '<path d="M4 6h9M4 11h7M4 16h5"/><path d="M13 20h2.5l5-5-2.5-2.5-5 5z"/>',
    "trash": '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 12.5h9l1-12.5"/>',
    "eject": '<path d="M12 5.5l6.5 7.5h-13z"/><path d="M5.5 17.5h13"/>',
    "archive": '<rect x="3.5" y="4" width="17" height="4.5" rx="1"/><path d="M5 8.5V19a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8.5M10 12h4"/>',
    "extract": '<path d="M5 8.5V19a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8.5M3.5 4h17v4.5h-17z"/><path d="M12 11v6M9.5 14.5L12 17l2.5-2.5"/>',
    "tag": '<path d="M3.5 12.2V4.5a1 1 0 0 1 1-1h7.7l8.3 8.3a1.4 1.4 0 0 1 0 2l-6.6 6.6a1.4 1.4 0 0 1-2 0z"/><circle cx="8" cy="8" r="1.3"/>',
    "share": '<circle cx="18" cy="5.5" r="2.5"/><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="18.5" r="2.5"/><path d="M8.2 10.8l7.6-4M8.2 13.2l7.6 4"/>',
    "folder-move": '<path d="M3 7.5a1.5 1.5 0 0 1 1.5-1.5H9l2 2h8.5A1.5 1.5 0 0 1 21 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/><path d="M9 13.5h6M12.8 11.2l2.3 2.3-2.3 2.3"/>',
    "format": '<rect x="3.5" y="13" width="17" height="6.5" rx="1.5"/><path d="M7 16.2h4"/><path d="M9 3.5l6 6M15 3.5l-6 6" />',
    "eye-off": '<path d="M3 3l18 18M10.6 6.2A9.8 9.8 0 0 1 12 6c5 0 8.5 4.5 9.5 6-.5.8-1.6 2.2-3.1 3.5M6.4 7.9C4.7 9.2 3.4 10.9 2.5 12c1 1.5 4.5 6 9.5 6 1.6 0 3-.4 4.3-1.1"/><path d="M9.9 10a3 3 0 0 0 4.1 4.1"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3.5 6.5l8.5 6.5 8.5-6.5"/>',
    "phone": '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/>',
    "app": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/>',
    "info": '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.8v.01"/>',
    "star": '<path d="M12 3.8l2.5 5.1 5.6.8-4 3.9 1 5.6-5.1-2.7-5.1 2.7 1-5.6-4-3.9 5.6-.8z"/>',
    "open": '<path d="M14 4.5h5.5V10M19.5 4.5l-8.5 8.5M17.5 14v4.5a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-11a1 1 0 0 1 1-1H10"/>',
    "tab": '<rect x="3.5" y="6" width="17" height="13.5" rx="2"/><path d="M3.5 10h17M9.5 6v4"/>',
    "folder-plus": '<path d="M3.5 7.5a2 2 0 0 1 2-2h3.8l2 2h7.2a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>'
                   '<path d="M12 10.5v5M9.5 13h5"/>',
    "file-plus": '<path d="M6.5 3.5h7l4 4v13h-11z"/><path d="M13.5 3.5v4h4M12 11v5.5M9.3 13.8h5.4"/>',
    "refresh": '<path d="M19.5 11.5a7.5 7.5 0 1 0-2.2 5.3M19.5 4.5v7h-7"/>',
    "home": '<path d="M4.5 11l7.5-6.5 7.5 6.5v8.5h-5v-5.5h-5v5.5h-5z"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "palette": '<path d="M4.5 6.5h15M4.5 12h10M4.5 17.5h6"/>',
    "folder": '<path d="M3.5 7.5a2 2 0 0 1 2-2h3.8l2 2h7.2a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "file": '<path d="M6.5 3.5h7l4 4v13h-11z"/><path d="M13.5 3.5v4h4"/>',
    "theme": '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 0 0 17z" fill="@c"/>',
    "download": '<path d="M12 4v11M7 10.5l5 5 5-5M5 19.5h14"/>',
    "power": '<path d="M12 3.5v8M7.2 6.3a7.5 7.5 0 1 0 9.6 0"/>',
    "check": '<path d="M5.5 12.5l4.2 4.2 8.8-9.2"/>',
    "lock": '<rect x="5.5" y="10.5" width="13" height="9.5" rx="2"/><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5"/>',
    "lock-open": '<rect x="5.5" y="10.5" width="13" height="9.5" rx="2"/><path d="M8.5 10.5V8a3.5 3.5 0 0 1 6.8-1.2"/>',
    "subfolders": '<path d="M4.5 4v11.5a2 2 0 0 0 2 2H10M4.5 8.5H10"/><rect x="11" y="5.5" width="9" height="6" rx="1.2"/>'
                  '<rect x="11" y="14.5" width="9" height="6" rx="1.2"/>',
    "text-search": '<path d="M4 6h12M4 10h8M4 14h5"/><circle cx="15.5" cy="15.5" r="3.5"/><path d="M18.2 18.2L21 21"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"/><circle cx="12" cy="12" r="6.2"/>',
    "scroll": '<rect x="7" y="3" width="10" height="18" rx="5"/><path d="M12 7v3"/><path d="M9.5 15.5L12 18l2.5-2.5"/>',
    "keyboard": '<rect x="3" y="6.5" width="18" height="11" rx="2"/><path d="M7 10h.01M10 10h.01M13 10h.01M16 10h.01M8 14h8"/>',
    "play": '<path d="M8 5.5v13l10.5-6.5z" fill="@c"/>',
    "pause": '<rect x="7" y="5.5" width="3.5" height="13" rx="1" fill="@c"/><rect x="13.5" y="5.5" width="3.5" height="13" rx="1" fill="@c"/>',
    "fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "one": '<path d="M6.5 9l2-1.5V17M15.5 9l2-1.5V17M12 10.5v.01M12 14.5v.01"/>',
    "fullscreen": '<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>',
    "panel-right": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M14.5 4.5v15"/>',
    "panel-bottom": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 14.5h17"/>',
    "window": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9h17"/>',
    "arrow-left": '<path d="M14.5 6.5L9 12l5.5 5.5"/>',
    "arrow-right": '<path d="M9.5 6.5L15 12l-5.5 5.5"/>',
    "image": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M20.5 16l-5-5-8.5 8.5"/>',
    "columns": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M9.5 4.5v15M14.5 4.5v15"/>',
}

# Icônes colorées (dossiers, emplacements, types de fichiers)
_FOLDER = ('<path d="M2 6.5A1.5 1.5 0 0 1 3.5 5H9l2 2h9.5A1.5 1.5 0 0 1 22 8.5V18a1.5 1.5 0 0 1-1.5 1.5h-17'
           'A1.5 1.5 0 0 1 2 18z" fill="#d99a2b"/><path d="M2 9.6A1.6 1.6 0 0 1 3.6 8h16.8A1.6 1.6 0 0 1 22 9.6V18'
           'a1.5 1.5 0 0 1-1.5 1.5h-17A1.5 1.5 0 0 1 2 18z" fill="#f5c24f"/>')
COLOR = {
    "folder": _FOLDER,
    "folder-link": _FOLDER + '<path d="M10 16.5c0-2.5 1.6-4 4.5-4M12.8 10.8l1.8 1.7-1.8 1.7" stroke="#8a5a0d" '
                             'stroke-width="1.4" fill="none" stroke-linecap="round"/>',
    "home": ('<path d="M3 11.2L12 3.5l9 7.7v9.3a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 20.5z" fill="#f5c24f"/>'
             '<path d="M12 3.5l9 7.7v1.6L12 5.1l-9 7.7v-1.6z" fill="#d99a2b"/><rect x="10" y="15" width="4" height="7" fill="#c88618"/>'),
    "desktop": ('<rect x="2" y="4" width="20" height="13" rx="2" fill="#3b9be6"/><rect x="3.8" y="5.8" width="16.4" height="9.4" '
                'rx="1" fill="#8fcbff"/><path d="M8 20.5h8M12 17v3.5" stroke="#3b9be6" stroke-width="2" stroke-linecap="round"/>'),
    "downloads": ('<path d="M12 3v12M6.5 10l5.5 5.5 5.5-5.5" stroke="#3fbf7f" stroke-width="2.4" fill="none" '
                  'stroke-linecap="round" stroke-linejoin="round"/><path d="M4.5 20h15" stroke="#3fbf7f" stroke-width="2.4" '
                  'stroke-linecap="round"/>'),
    "documents": ('<path d="M6 2h8.5L19 6.5V22H6z" fill="#7d93b8"/><path d="M14.5 2v4.5H19" fill="#b9c8e2"/>'
                  '<path d="M9 11.5h7M9 14.5h7M9 17.5h4.5" stroke="#eef2f9" stroke-width="1.4" stroke-linecap="round"/>'),
    "music": ('<circle cx="12" cy="12" r="10" fill="#e8734a"/><path d="M10 16.5V8l6-1.5v8" stroke="#fff" stroke-width="1.6" '
              'fill="none"/><circle cx="8.8" cy="16.5" r="1.8" fill="#fff"/><circle cx="14.8" cy="14.5" r="1.8" fill="#fff"/>'),
    "pictures": ('<rect x="2" y="4" width="20" height="16" rx="2.5" fill="#2f8fe0"/><path d="M2 17l6-6 4 4 3-3 7 7v.5A2.5 2.5 0 0 1 '
                 '19.5 20h-15A2.5 2.5 0 0 1 2 17.5z" fill="#a6d8ff"/><circle cx="16" cy="9" r="2" fill="#ffe27a"/>'),
    "videos": ('<rect x="2" y="4" width="20" height="16" rx="2.5" fill="#8a5cf0"/><path d="M10 8.8l6 3.2-6 3.2z" fill="#fff"/>'),
    "trash": ('<defs><linearGradient id="tb" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#3aa0ff"/><stop offset=".55" stop-color="#5fc0ff"/><stop offset="1" stop-color="#2479e8"/></linearGradient><linearGradient id="tl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4a8dff"/><stop offset="1" stop-color="#1d5fd6"/></linearGradient></defs><path d="M5 8h14l-1.3 12.4A1.8 1.8 0 0 1 15.9 22H8.1a1.8 1.8 0 0 1-1.8-1.6z" fill="url(#tb)"/><path d="M9.2 10.6l.4 8.6M12 10.6v8.6M14.8 10.6l-.4 8.6" stroke="#fff" stroke-width="1.3" stroke-linecap="round" opacity=".8"/><path d="M6.2 9.2h1.6l-.9 10.6" stroke="#fff" stroke-width=".8" opacity=".35" fill="none"/><rect x="3.2" y="5.4" width="17.6" height="3.2" rx="1.4" fill="url(#tl)"/><path d="M9.6 5.4V4.2A1.2 1.2 0 0 1 10.8 3h2.4a1.2 1.2 0 0 1 1.2 1.2v1.2" stroke="#1d5fd6" stroke-width="1.4" fill="none"/>'),
    "trash-full": ('<defs><linearGradient id="tb" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#3aa0ff"/><stop offset=".55" stop-color="#5fc0ff"/><stop offset="1" stop-color="#2479e8"/></linearGradient><linearGradient id="tl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4a8dff"/><stop offset="1" stop-color="#1d5fd6"/></linearGradient></defs><path d="M5 8h14l-1.3 12.4A1.8 1.8 0 0 1 15.9 22H8.1a1.8 1.8 0 0 1-1.8-1.6z" fill="url(#tb)"/><path d="M9.2 10.6l.4 8.6M12 10.6v8.6M14.8 10.6l-.4 8.6" stroke="#fff" stroke-width="1.3" stroke-linecap="round" opacity=".8"/><path d="M6.2 9.2h1.6l-.9 10.6" stroke="#fff" stroke-width=".8" opacity=".35" fill="none"/><path d="M7.4 8.2l1.6-4.6 3.8 1.3-1 3.3z" fill="#fff4c2" stroke="#d9b64a" stroke-width=".5"/><path d="M12.2 8.2l2.4-4.8 3.4 1.7-1.6 3.1z" fill="#ffffff" stroke="#9fb0c6" stroke-width=".5"/><rect x="3.2" y="7.2" width="17.6" height="2.4" rx="1.1" fill="url(#tl)"/>'),
    "drive": ('<defs><linearGradient id="ts" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f1f4f9"/><stop offset="1" stop-color="#b9c3d3"/></linearGradient><linearGradient id="fs" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3d8bff"/><stop offset="1" stop-color="#7b4dff"/></linearGradient></defs>'
             '<path d="M5.6 4h12.8a1.6 1.6 0 0 1 1.5 1.1L22.5 13h-21l2.6-7.9A1.6 1.6 0 0 1 5.6 4z" fill="url(#ts)"/>'
             '<rect x="1.5" y="12.2" width="21" height="8.6" rx="2.2" fill="url(#fs)"/>'
             '<rect x="1.5" y="12.2" width="21" height="1.2" fill="#ffffff" opacity=".35"/>'
             '<rect x="4" y="15.6" width="8.5" height="1.9" rx=".95" fill="#ffffff" opacity=".6"/>'
             '<circle cx="18.6" cy="16.5" r="2.1" fill="#5dff9e" opacity=".35"/><circle cx="18.6" cy="16.5" r="1.25" fill="#5dff9e"/>'),
    "usb": ('<defs><linearGradient id="tu" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f6f1ea"/><stop offset="1" stop-color="#d6c7b4"/></linearGradient><linearGradient id="fu" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffb020"/><stop offset="1" stop-color="#ff5a36"/></linearGradient></defs>'
             '<path d="M5.6 4h12.8a1.6 1.6 0 0 1 1.5 1.1L22.5 13h-21l2.6-7.9A1.6 1.6 0 0 1 5.6 4z" fill="url(#tu)"/>'
             '<rect x="1.5" y="12.2" width="21" height="8.6" rx="2.2" fill="url(#fu)"/>'
             '<rect x="1.5" y="12.2" width="21" height="1.2" fill="#ffffff" opacity=".35"/>'
             '<rect x="4" y="15.6" width="8.5" height="1.9" rx=".95" fill="#ffffff" opacity=".6"/>'
             '<circle cx="18.6" cy="16.5" r="2.1" fill="#fff27a" opacity=".35"/><circle cx="18.6" cy="16.5" r="1.25" fill="#fff27a"/>'
             '<path d="M9 6.6h6v3.2H9z" fill="#5b6472"/><path d="M10.4 7.4h1v1h-1zM12.6 7.4h1v1h-1z" fill="#e5e9f0"/>'),
    "hdd": ('<defs><linearGradient id="th" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#eef6f3"/><stop offset="1" stop-color="#b7cfc6"/></linearGradient><linearGradient id="fh" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1fc78f"/><stop offset="1" stop-color="#0a8f8a"/></linearGradient></defs>'
             '<path d="M5.6 4h12.8a1.6 1.6 0 0 1 1.5 1.1L22.5 13h-21l2.6-7.9A1.6 1.6 0 0 1 5.6 4z" fill="url(#th)"/>'
             '<rect x="1.5" y="12.2" width="21" height="8.6" rx="2.2" fill="url(#fh)"/>'
             '<rect x="1.5" y="12.2" width="21" height="1.2" fill="#ffffff" opacity=".35"/>'
             '<rect x="4" y="15.6" width="8.5" height="1.9" rx=".95" fill="#ffffff" opacity=".6"/>'
             '<circle cx="18.6" cy="16.5" r="2.1" fill="#c8ffea" opacity=".35"/><circle cx="18.6" cy="16.5" r="1.25" fill="#c8ffea"/>'),
    "templates": _FOLDER, "public": _FOLDER,
}
# Catégories de fichiers : (couleur claire, couleur foncée) du dégradé
FILE_COLORS = {
    "image": ("#5cb8ff", "#1f7fe0"), "video": ("#b48cff", "#7443e8"), "audio": ("#ffa36b", "#ec5f2c"),
    "archive": ("#ffd25e", "#e09a12"), "pdf": ("#ff7a7a", "#d92d3a"), "book": ("#5fd6c4", "#139b8c"),
    "doc": ("#6f9dff", "#2457d6"), "sheet": ("#5fd38a", "#1d9a4f"), "slides": ("#ff9b5e", "#e0561d"),
    "code": ("#6b7a90", "#38455a"), "text": None, "font": ("#ff8fc3", "#d0479a"), "key": ("#ffe066", "#e0a800"),
    "torrent": ("#7ee081", "#2e9d4a"), "web": ("#64c8ff", "#1b8fd1"), "model": ("#9aa7ff", "#5865d8"),
    # formes propres (pas une page)
    "appimage": ("#2fd3ff", "#1366f0"), "package": ("#c08bff", "#7b3fe4"), "script": ("#3a4250", "#1c2129"),
    "exe": ("#8fa6c4", "#4d6587"), "disc": ("#f2f5f9", "#aab4c3"),
    "file": None,
}
EXT_CAT = {}
for _cat, _exts in {
    "image": "png jpg jpeg gif webp bmp svg tif tiff ico heic heif avif xcf psd kra raw cr2 nef jxl",
    "video": "mp4 mkv avi mov webm wmv flv m4v mpg mpeg 3gp ogv ts m2ts",
    "audio": "mp3 flac wav ogg oga m4a aac opus wma aiff mid midi",
    "archive": "zip tar gz tgz xz txz bz2 tbz2 zst 7z rar cab lz lzma lz4 z cpio",
    "disc": "iso img dmg vhd vhdx qcow2 vmdk vdi",
    "pdf": "pdf",
    "book": "epub djvu mobi azw3 cbz cbr",
    "doc": "doc docx odt rtf pages",  # i18n: no
    "sheet": "xls xlsx ods csv tsv numbers",
    "slides": "ppt pptx odp key",
    "code": "py js mjs ts tsx jsx c h cpp hpp cc rs go java kt swift rb php css scss sass less "
            "json xml yml yaml toml lua pl r sql vue svelte dart cs ini cfg conf qml",
    "web": "html htm xhtml url webloc",
    "script": "sh bash zsh fish run bin ps1 bat cmd command",
    "appimage": "appimage",
    "package": "deb rpm flatpak flatpakref snap apk jar pkg xbps zst-pkg",
    "exe": "exe msi",
    "text": "txt log nfo me diff patch srt md rst",
    "font": "ttf otf woff woff2",
    "key": "pem crt cer key gpg asc pub p12 pfx kdbx",
    "torrent": "torrent",
    "model": "stl obj 3mf blend fbx gltf glb step stp",
}.items():
    for _e in _exts.split():
        EXT_CAT[_e] = _cat
IMAGE_EXTS = {e for e, c in EXT_CAT.items() if c == "image"} - {"xcf", "psd", "kra", "raw", "cr2", "nef", "heic", "heif"}


def _write_svg(key: str, svg: str) -> str:
    """Write an SVG to the on-disk icon cache (only if changed) and return its path."""
    os.makedirs(_ICON_DIR, exist_ok=True)
    path = os.path.join(_ICON_DIR, key + ".svg")
    try:
        if not os.path.exists(path) or open(path).read() != svg:
            with open(path, "w") as fh:
                fh.write(svg)
    except OSError:
        pass
    return path


def svg_path(name: str, color: str | None = None) -> str:
    """Return the path of a cached SVG file for a line pictogram in the given color."""
    c = color or T["icon"]
    body = LINE[name].replace("@c", c)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" fill="none" '
           f'stroke="{c}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
    return _write_svg(f"l-{name}-{c.strip('#')}", svg)


def switch_svg(on: bool, track: str, knob: str) -> str:
    """Path of a cached SVG on/off switch (28 x 16), for QMenu indicators."""
    cx = 20 if on else 8
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 28 16" width="28" height="16">'
           f'<rect x="0" y="0" width="28" height="16" rx="8" fill="{track}"/>'
           f'<circle cx="{cx}" cy="8" r="6" fill="{knob}"/></svg>')
    return _write_svg(f"switch-{int(on)}-{track.strip('#')}-{knob.strip('#')}", svg)


def radio_svg(on: bool, acc: str, ring: str) -> str:
    """Path of a cached SVG radio button (16 x 16), for exclusive QMenu choices."""
    dot = f'<circle cx="8" cy="8" r="3.5" fill="{acc}"/>' if on else ""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
           f'<circle cx="8" cy="8" r="6.5" fill="none" stroke="{acc if on else ring}" stroke-width="1.5"/>{dot}</svg>')
    return _write_svg(f"radio-{int(on)}-{acc.strip('#')}-{ring.strip('#')}", svg)


class _ThemedEngine(QIconEngine):
    """Icon engine that draws, at each paint, the icon of the current theme: icons set on
    buttons, actions and tabs follow a theme change made while Kestrel runs."""

    def __init__(self, make):
        super().__init__()
        self.make = make   # () -> QIcon for the current theme (memoized by the caller)

    def paint(self, painter, rect, mode, state):
        self.make().paint(painter, rect, Qt.AlignCenter, mode, state)

    def pixmap(self, size, mode, state):
        return self.make().pixmap(size, mode, state)

    def scaledPixmap(self, size, mode, state, scale):
        return self.make().pixmap(size, scale, mode, state)

    def actualSize(self, size, mode, state):
        return self.make().actualSize(size, mode, state)

    def availableSizes(self, mode, state):
        return self.make().availableSizes(mode, state)

    def isNull(self):
        return False

    def key(self):
        return "kestrel-themed"

    def clone(self):
        return _ThemedEngine(self.make)


_LIVE_KEYS = ("icon", "dim", "acc", "seltext", "text", "border")
_FIXED: dict = {}


def _fixed_ui_icon(name: str, color: str) -> QIcon:
    key = (name, color)
    if key not in _FIXED:
        _FIXED[key] = QIcon(svg_path(name, color))
    return _FIXED[key]


def ui_icon(name: str, color: str | None = None) -> QIcon:
    """Return a (memoized) QIcon for a line pictogram, tinted with the theme icon color by default.
    A color equal to a theme color (T["dim"], T["acc"]…) stays that theme color after a theme
    change; another color is fixed."""
    live = "icon" if color is None else next((k for k in _LIVE_KEYS if T.get(k) == color), None)
    key = ("l", name, live or color)
    if key not in _ICONS:
        if live:
            _ICONS[key] = QIcon(_ThemedEngine(lambda n=name, k=live: _fixed_ui_icon(n, T[k])))
        else:
            _ICONS[key] = _fixed_ui_icon(name, color)
    return _ICONS[key]


def color_icon(name: str) -> QIcon:
    """Return a (memoized) QIcon for a colored icon (folders, places, devices)."""
    key = ("c", name)
    if key not in _ICONS:
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">{COLOR[name]}</svg>'
        _ICONS[key] = QIcon(_write_svg(f"c-{name}", svg))
    return _ICONS[key]


_PAGE = ('M5.5 2h9l5 5v13.5a1.5 1.5 0 0 1-1.5 1.5H5.5A1.5 1.5 0 0 1 4 20.5v-17A1.5 1.5 0 0 1 5.5 2z')
_W = 'fill="#fff"'
def _ws(w: float = 1.5) -> str:
    """Return SVG attributes for a white stroke of width w."""
    return f'fill="none" stroke="#fff" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"'


_WS = _ws()
_FONT = 'font-family="DejaVu Sans, Noto Sans, Arial, sans-serif" font-weight="bold" text-anchor="middle"'
# pictogrammes blancs posés sur la page (centrés vers x=11.75, y=14.5)
_GLYPH = {
    "image": f'<circle cx="9.2" cy="11" r="1.5" {_W}/><path d="M6 18.6l3.6-4.2 2.4 2.5 2.2-2.3 3.6 4z" {_W}/>',
    "video": f'<path d="M9.4 10.6v7.6l6.4-3.8z" {_W}/>',
    "audio": (f'<path d="M14.2 9.6v6.6" {_WS}/><path d="M14.2 9.4l3 1v2.1l-3-1z" {_W}/>'
              f'<ellipse cx="12.3" cy="16.4" rx="2.1" ry="1.7" {_W}/>'),
    "archive": ('<rect x="10.4" y="2" width="2.7" height="11" fill="#7a4f00" opacity=".35"/>'
                + "".join(f'<rect x="{10.4 if i % 2 == 0 else 11.75}" y="{2.6 + i * 1.3:.1f}" width="1.35" height="1" {_W}/>'
                          for i in range(8))
                + f'<rect x="9.6" y="13" width="4.3" height="6" rx="1.2" {_W}/>'
                  '<rect x="10.9" y="15.4" width="1.7" height="2.2" rx=".5" fill="#c98a0c"/>'),
    "pdf": f'<text x="11.75" y="17.6" font-size="5.6" {_FONT} {_W}>PDF</text>',
    "book": (f'<path d="M6.8 11.2c1.8-.6 3.5-.4 4.95.6v6.9c-1.45-1-3.15-1.2-4.95-.6zM16.7 11.2c-1.8-.6-3.5-.4-4.95.6v6.9'
             f'c1.45-1 3.15-1.2 4.95-.6z" {_W}/>'),
    "doc": f'<path d="M7.5 10.8h8.5M7.5 13.4h8.5M7.5 16h8.5M7.5 18.6h5" {_WS}/>',
    "sheet": (f'<rect x="7" y="10.3" width="9.5" height="8.6" rx="1" {_ws(1.3)}/>'
              f'<path d="M7 13.2h9.5M7 16h9.5M10.2 10.3v8.6" {_ws(1.1)}/>'),
    "slides": (f'<rect x="6.8" y="10.2" width="9.9" height="6.6" rx=".8" {_ws(1.3)}/>'
               f'<path d="M11.75 16.8v2.4M9.6 19.4h4.3" {_ws(1.3)}/>'
               f'<path d="M9 15v-1.6M11.75 15v-3M14.5 15v-2.1" {_ws(1.3)}/>'),
    "code": f'<path d="M9.6 11.4L7 14.4l2.6 3M13.9 11.4l2.6 3-2.6 3M12.6 10.6l-1.7 7.6" {_WS}/>',
    "web": (f'<circle cx="11.75" cy="14.6" r="4.6" {_ws(1.3)}/>'
            f'<path d="M7.2 14.6h9.1M11.75 10c-2.4 2.6-2.4 6.6 0 9.2M11.75 10c2.4 2.6 2.4 6.6 0 9.2" {_ws(1.1)}/>'),
    "font": f'<text x="11.75" y="18" font-size="7" {_FONT} {_W}>Aa</text>',
    "key": (f'<circle cx="9.3" cy="14.6" r="2.4" {_ws(1.6)}/>'
            f'<path d="M11.6 14.6h5.2M15.2 14.6v2M16.8 14.6v1.4" {_ws(1.6)}/>'),
    "torrent": f'<path d="M11.75 9.8v6.8M8.8 13.8l2.95 2.9 2.95-2.9M8 19h7.5" {_ws(1.7)}/>',
    "model": (f'<path d="M11.75 9.8l4.4 2.4v4.9l-4.4 2.4-4.4-2.4v-4.9z" {_ws(1.3)}/>'
              f'<path d="M7.35 12.2l4.4 2.4 4.4-2.4M11.75 14.6v4.9" {_ws(1.1)}/>'),
}


def _grad(gid, c1, c2, vertical=True):
    """Return an SVG linear gradient definition from c1 to c2."""
    x2, y2 = ("0", "1") if vertical else ("1", "1")
    return (f'<linearGradient id="{gid}" x1="0" y1="0" x2="{x2}" y2="{y2}"><stop offset="0" stop-color="{c1}"/>'
            f'<stop offset="1" stop-color="{c2}"/></linearGradient>')


def _file_svg(cat: str) -> str:
    """Build the SVG document of the file icon for a file category."""
    cols = FILE_COLORS.get(cat)
    if cat == "appimage":       # tuile d'application avec un cube
        body = (f'<defs>{_grad("g", *cols, False)}</defs><rect x="2.5" y="2.5" width="19" height="19" rx="5" fill="url(#g)"/>'
                '<rect x="2.5" y="2.5" width="19" height="9" rx="5" fill="#fff" opacity=".14"/>'
                '<path d="M12 5.6l5.6 3.1v6.6L12 18.4l-5.6-3.1V8.7z" fill="#fff"/>'
                '<path d="M12 12l5.6-3.3M12 12L6.4 8.7M12 12v6.4" stroke="#1d7cf2" stroke-width="1.1" fill="none"/>'
                '<path d="M12 12l5.6-3.3v6.6L12 18.4z" fill="#d6ecff"/>')
    elif cat == "package":      # carton fermé, scotch
        body = (f'<defs>{_grad("g", *cols, False)}</defs>'
                '<path d="M12 2.6l9 4.4v10L12 21.4 3 17V7z" fill="url(#g)"/>'
                '<path d="M12 2.6l9 4.4-9 4.4L3 7z" fill="#fff" opacity=".35"/>'
                '<path d="M12 11.4v10l9-4.4V7z" fill="#000" opacity=".16"/>'
                '<path d="M7.5 4.8l9 4.4v3.4l-2 1v-3.4l-9-4.4z" fill="#fff" opacity=".85"/>')
    elif cat == "script":       # terminal
        body = (f'<defs>{_grad("g", *cols)}</defs><rect x="2" y="3.5" width="20" height="17" rx="3" fill="url(#g)"/>'
                '<rect x="2" y="3.5" width="20" height="4" rx="2" fill="#5a6474"/><rect x="2" y="5.5" width="20" height="2" fill="#5a6474"/>'
                '<circle cx="5" cy="5.6" r=".8" fill="#ff5f57"/><circle cx="7.4" cy="5.6" r=".8" fill="#febc2e"/>'
                '<circle cx="9.8" cy="5.6" r=".8" fill="#28c840"/>'
                '<path d="M5.6 11l3 2.6-3 2.6" stroke="#4ef08a" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
                '<path d="M10.6 16.6h5.6" stroke="#4ef08a" stroke-width="1.8" stroke-linecap="round"/>')
    elif cat == "exe":          # fenêtre d'application
        body = (f'<defs>{_grad("g", *cols)}</defs><rect x="2" y="3.5" width="20" height="17" rx="2.6" fill="url(#g)"/>'
                '<rect x="3.6" y="7.6" width="16.8" height="11.3" rx="1" fill="#eef3f9"/>'
                '<path d="M15.5 5.5h1.6M18 5.5h1" stroke="#fff" stroke-width="1.2" stroke-linecap="round"/>'
                '<path d="M8.2 11.2h7.6M8.2 13.6h7.6M8.2 16h4.5" stroke="#8fa6c4" stroke-width="1.3" stroke-linecap="round"/>')
    elif cat == "disc":         # disque optique / image disque
        body = (f'<defs>{_grad("g", *cols, False)}<linearGradient id="r" x1="0" y1="0" x2="1" y2="1">'
                '<stop offset="0" stop-color="#ff9ad5" stop-opacity=".55"/><stop offset=".5" stop-color="#8fd8ff" '
                'stop-opacity=".55"/><stop offset="1" stop-color="#b6ff9a" stop-opacity=".55"/></linearGradient></defs>'
                '<circle cx="12" cy="12" r="9.6" fill="url(#g)" stroke="#8994a6" stroke-width=".6"/>'
                '<circle cx="12" cy="12" r="9.6" fill="url(#r)"/>'
                '<circle cx="12" cy="12" r="3.2" fill="#dfe5ee" stroke="#8994a6" stroke-width=".6"/>'
                '<circle cx="12" cy="12" r="1.3" fill="#5d6778"/>')
    elif cols is None:          # texte ou inconnu : page claire
        page = "#eef1f5" if T["dark"] else "#ffffff"
        body = (f'<path d="{_PAGE}" fill="{page}" stroke="#9aa4b3" stroke-width=".7"/>'
                '<path d="M14.5 2v3.8a1.2 1.2 0 0 0 1.2 1.2h3.8" fill="#cfd5de"/>')
        if cat == "text":
            body += ('<path d="M7.5 10.8h8.5M7.5 13.4h8.5M7.5 16h8.5M7.5 18.6h5" stroke="#7d8898" '
                     'stroke-width="1.3" stroke-linecap="round"/>')
    else:                       # page colorée + pictogramme
        body = (f'<defs>{_grad("g", *cols)}</defs><path d="{_PAGE}" fill="url(#g)"/>'
                '<path d="M14.5 2v3.8a1.2 1.2 0 0 0 1.2 1.2h3.8z" fill="#fff" opacity=".55"/>'
                + _GLYPH.get(cat, ""))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">{body}</svg>'


def file_icon(ext: str) -> QIcon:
    """Return the (memoized) file-type icon for an extension."""
    cat = EXT_CAT.get(ext.lower(), "file")
    key = ("f", cat)
    if key not in _ICONS:
        _ICONS[key] = QIcon(_ThemedEngine(lambda c=cat: _file_icon_now(c)))
    return _ICONS[key]


def _file_icon_now(cat: str) -> QIcon:
    """The file-type icon for the current theme (plain pages are lighter in the dark theme)."""
    key = (cat, bool(T["dark"]))
    if key not in _FIXED:
        _FIXED[key] = QIcon(_write_svg(f"f2-{cat}-{'d' if T['dark'] else 'l'}", _file_svg(cat)))
    return _FIXED[key]


def trash_full() -> bool:
    """Return True if the user's trash contains at least one item."""
    try:
        with os.scandir(os.path.join(HOME, ".local/share/Trash/files")) as it:
            return next(it, None) is not None
    except OSError:
        return False


def trash_icon() -> QIcon:
    """Return the empty or full trash icon depending on the trash state."""
    return color_icon("trash-full" if trash_full() else "trash")


_SPECIAL: dict[str, str] = {}


def init_special_dirs():
    """Map XDG user directories, home, trash and root to their special icon names."""
    _SPECIAL.clear()
    loc = QStandardPaths.writableLocation
    for kind, name in ((QStandardPaths.DesktopLocation, "desktop"), (QStandardPaths.DocumentsLocation, "documents"),
                       (QStandardPaths.DownloadLocation, "downloads"), (QStandardPaths.MusicLocation, "music"),
                       (QStandardPaths.PicturesLocation, "pictures"), (QStandardPaths.MoviesLocation, "videos")):
        p = loc(kind)
        if p and p != HOME:
            _SPECIAL[p] = name
    _SPECIAL[HOME] = "home"
    _SPECIAL[os.path.join(HOME, ".local/share/Trash/files")] = "trash"
    _SPECIAL["/"] = "drive"


def special_name(path: str) -> str | None:
    """Return the special icon name for a path, or None."""
    return _SPECIAL.get(path.rstrip("/") or "/")


def icon_for(path: str, is_dir: bool, is_link: bool = False) -> QIcon:
    """Return the icon for a file or folder (special folders, symlinked folders, file types)."""
    if is_dir:
        sp = special_name(path)
        if sp == "trash":
            return trash_icon()
        if sp:
            return color_icon(sp)
        return color_icon("folder-link" if is_link else "folder")
    name = os.path.basename(path)
    ext = name.rsplit(".", 1)[-1] if "." in name[1:] else ""
    return file_icon(ext)


def ext_of(path: str) -> str:
    """Return the lowercase extension of a path (empty for none or dotfiles)."""
    name = os.path.basename(path)
    return name.rsplit(".", 1)[-1].lower() if "." in name[1:] else ""


# --------------------------------------------------------------------------
# Services asynchrones : vignettes et statistiques de dossiers
# --------------------------------------------------------------------------
class _Job(QRunnable):
    """Thread-pool job running a callable and silently swallowing its exceptions."""
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.setAutoDelete(True)

    def run(self):
        """Run the wrapped callable."""
        try:
            self.fn()
        except Exception:  # noqa: BLE001
            pass


VIDEO_EXTS = {e for e, c in EXT_CAT.items() if c == "video"}
PREVIEWS = {"on": True}   # option « Afficher les aperçus »
PREVIEW_EXTS = IMAGE_EXTS | VIDEO_EXTS


def thumb_dirs():
    """Return the base freedesktop thumbnail cache directory."""
    base = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "thumbnails")
    return base


def _uri_md5(path: str) -> tuple[str, str]:
    """Return the file URI of a path and its MD5, as used for freedesktop thumbnail names."""
    import hashlib
    from PySide6.QtCore import QUrl
    uri = QUrl.fromLocalFile(path).toString(QUrl.FullyEncoded)
    return uri, hashlib.md5(uri.encode()).hexdigest()


class ThumbService(QObject):
    """Image and video previews, compatible with the freedesktop cache (~/.cache/thumbnails)
    shared with Dolphin, Nautilus, etc. Videos go through ffmpegthumbnailer or ffmpeg,
    in separate processes."""
    ready = Signal(str)
    _loaded = Signal(str, QImage)

    def __init__(self, limit: int = 2000):
        super().__init__()
        self.cache: OrderedDict[str, QPixmap | None] = OrderedDict()
        self.pending: set[str] = set()
        # failed previews: path -> (file mtime when it failed, when it failed, last check); retried
        # when the file changes (a photo still being copied) or after RETRY_AFTER seconds
        self.failed: dict[str, tuple[float, float, float]] = {}
        self.limit = limit
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(max(2, min(4, (os.cpu_count() or 2) // 2)))
        self._loaded.connect(self._on_loaded)
        import shutil as _sh
        self.ffmpegthumbnailer = _sh.which("ffmpegthumbnailer")
        self.ffmpeg = _sh.which("ffmpeg")
        self.ffprobe = _sh.which("ffprobe")

    def can_preview(self, path: str) -> bool:
        """Return True if a preview can be generated for this path."""
        ext = ext_of(path)
        return ext in IMAGE_EXTS or (ext in VIDEO_EXTS and bool(self.ffmpegthumbnailer or self.ffmpeg))

    def get(self, path: str):
        """Return the cached preview pixmap (None if failed), or None after queueing a background load."""
        if path in self.cache:
            self.cache.move_to_end(path)
            pm = self.cache[path]
            if pm is not None or not self._should_retry(path):
                return pm
            del self.cache[path]
        if path not in self.pending:
            self.pending.add(path)
            self.pool.start(_Job(lambda p=path: self._load(p)))
        return None

    # --- cache freedesktop
    def _from_cache(self, path, mtime):
        """Load an up-to-date thumbnail from the freedesktop cache, or return None."""
        uri, md5 = _uri_md5(path)
        base = thumb_dirs()
        for sub in ("x-large", "large", "normal"):
            f = os.path.join(base, sub, md5 + ".png")
            if os.path.exists(f):
                img = QImage(f)
                if img.isNull():
                    continue
                mt = img.text("Thumb::MTime")
                if mt and mt.isdigit() and int(mt) != int(mtime):
                    continue   # aperçu périmé
                return img
        return None

    def _to_cache(self, path, mtime, size, img: QImage):
        """Save a thumbnail (max 256 px) to the freedesktop "large" cache, atomically."""
        try:
            uri, md5 = _uri_md5(path)
            d = os.path.join(thumb_dirs(), "large")
            os.makedirs(d, mode=0o700, exist_ok=True)
            out = img
            if max(img.width(), img.height()) > 256:
                out = img.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            out = out.copy()
            out.setText("Thumb::URI", uri)
            out.setText("Thumb::MTime", str(int(mtime)))
            out.setText("Thumb::Size", str(size))
            out.setText("Software", "Kestrel")
            tmp = os.path.join(d, f".{md5}.{os.getpid()}.tmp.png")
            if out.save(tmp, "PNG"):
                os.chmod(tmp, 0o600)
                os.replace(tmp, os.path.join(d, md5 + ".png"))
        except OSError:
            pass

    # --- génération
    def _video_frame(self, path) -> QImage:
        """Extract a video frame with ffmpegthumbnailer, falling back to ffmpeg/ffprobe."""
        import subprocess
        import tempfile
        img = QImage()
        try:
            if self.ffmpegthumbnailer:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    out = tf.name
                subprocess.run([self.ffmpegthumbnailer, "-i", path, "-o", out, "-s", "320", "-t", "15%", "-c", "png"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
                img = QImage(out)
                os.unlink(out)
            if img.isNull() and self.ffmpeg:
                pos = 30.0
                if self.ffprobe:
                    try:
                        r = subprocess.run([self.ffprobe, "-v", "error", "-show_entries", "format=duration",
                                            "-of", "default=nw=1:nk=1", path], capture_output=True, text=True,
                                           timeout=10)
                        dur = float(r.stdout.strip() or 0)
                        if dur > 0:
                            pos = dur * 0.15
                    except (ValueError, subprocess.TimeoutExpired):
                        pass
                for seek in (pos, 1.0, 0.0):
                    r = subprocess.run([self.ffmpeg, "-v", "error", "-ss", f"{seek:.2f}", "-i", path, "-frames:v", "1",
                                        "-vf", "scale=320:320:force_original_aspect_ratio=decrease",
                                        "-f", "image2pipe", "-vcodec", "png", "-"],
                                       capture_output=True, timeout=25)
                    if r.stdout:
                        img.loadFromData(r.stdout, "PNG")
                        if not img.isNull():
                            break
        except (OSError, Exception):  # noqa: BLE001
            pass
        return img

    RETRY_AFTER = 120.0

    def _should_retry(self, path: str) -> bool:
        """A failed preview is retried if its file changed, or some time later (checked at most
        every 3 s, as get() runs while painting)."""
        info = self.failed.get(path)
        if info is None:
            return False
        mtime, at, checked = info
        now = time.monotonic()
        if now - checked < 3.0:
            return False
        self.failed[path] = (mtime, at, now)
        if now - at > self.RETRY_AFTER:
            return True
        try:
            return os.stat(path).st_mtime != mtime
        except OSError:
            return False

    def _load(self, path):
        """Load or generate a thumbnail (worker thread) and always emit a result to the GUI
        thread, even on an unexpected error (else the path stayed "pending" for good)."""
        img = QImage()
        try:
            st = os.stat(path)
            img = self._from_cache(path, st.st_mtime) or QImage()
            if img.isNull():
                ext = ext_of(path)
                if ext in VIDEO_EXTS:
                    img = self._video_frame(path)
                elif st.st_size < 120 * 1024 * 1024:
                    r = QImageReader(path)
                    r.setAutoTransform(True)
                    sz = r.size()
                    if sz.isValid() and (sz.width() > 512 or sz.height() > 512):
                        r.setScaledSize(sz.scaled(512, 512, Qt.KeepAspectRatio))
                    img = r.read()
                if not img.isNull() and not path.startswith(thumb_dirs()):
                    try:
                        self._to_cache(path, st.st_mtime, st.st_size, img)
                    except Exception:  # noqa: BLE001  (a cache write failure keeps the preview)
                        pass
        except Exception:  # noqa: BLE001
            img = QImage()
        finally:
            self._loaded.emit(path, img)

    @Slot(str, QImage)
    def _on_loaded(self, path, img):
        """Store a loaded thumbnail in the LRU cache and notify listeners (GUI thread)."""
        self.pending.discard(path)
        self.cache[path] = QPixmap.fromImage(img) if not img.isNull() else None
        if img.isNull():
            try:
                mtime = os.stat(path).st_mtime
            except OSError:
                mtime = 0.0
            now = time.monotonic()
            self.failed[path] = (mtime, now, now)
            if len(self.failed) > self.limit:
                del self.failed[next(iter(self.failed))]
        else:
            self.failed.pop(path, None)
        while len(self.cache) > self.limit:
            self.cache.popitem(last=False)
        self.ready.emit(path)

    def forget_under(self, folder: str):
        """Drop cached previews of files inside folder."""
        prefix = folder.rstrip("/") + "/"
        for k in [k for k in self.cache if k.startswith(prefix)]:
            del self.cache[k]
        for k in [k for k in self.failed if k.startswith(prefix)]:
            del self.failed[k]


_SCALED: OrderedDict = OrderedDict()


def _scaled(pm: QPixmap, size: QSize) -> QPixmap:
    """Return a resized preview, kept in memory so scrolling does not redo smoothing on every frame."""
    key = (pm.cacheKey(), size.width(), size.height())
    s = _SCALED.get(key)
    if s is None:
        s = pm.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        _SCALED[key] = s
        if len(_SCALED) > 1500:
            _SCALED.popitem(last=False)
    else:
        _SCALED.move_to_end(key)
    return s


def draw_preview(p: QPainter, target: QRect, pm: QPixmap, video: bool, border_color: str):
    """Draw a preview centered in target, with a film-strip frame for videos (like Dolphin); return the drawn rect."""
    if video:
        strip = max(5, int(target.height() * 0.11))
        inner = target.adjusted(strip, 0, -strip, 0)
        sp = _scaled(pm, inner.size())
        r = QRect(0, 0, sp.width(), sp.height())
        r.moveCenter(inner.center())
        frame = r.adjusted(-strip, 0, strip, 0)
        p.fillRect(frame, QColor("#0b0b0c"))
        p.drawPixmap(r.topLeft(), sp)
        hole_w, hole_h = max(2, int(strip * 0.5)), max(2, int(strip * 0.42))
        gap = max(hole_h * 2, 4)
        y = frame.top() + gap // 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(235, 235, 235, 230))
        while y + hole_h < frame.bottom():
            for x in (frame.left() + (strip - hole_w) // 2, frame.right() - strip + (strip - hole_w) // 2 + 1):
                p.drawRoundedRect(QRectF(x, y, hole_w, hole_h), 1.0, 1.0)
            y += gap
        return frame
    sp = _scaled(pm, target.size())
    r = QRect(0, 0, sp.width(), sp.height())
    r.moveCenter(target.center())
    p.drawPixmap(r.topLeft(), sp)
    p.setPen(QPen(QColor(border_color), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRect(r.adjusted(0, 0, -1, -1))
    return r


class StatsService(QObject):
    """Compute folders' direct item counts and (capped) recursive size in a background thread."""
    ready = Signal(str)
    _done = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.cache: dict[str, tuple] = {}
        self.pending: set[str] = set()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self._done.connect(self._on_done)

    def get(self, path: str):
        """Return cached (dirs, files, size, partial, ok) stats, or None after queueing a computation."""
        if path in self.cache:
            return self.cache[path]
        if path not in self.pending:
            self.pending.add(path)
            self.pool.start(_Job(lambda p=path: self._compute(p)))
        return None

    def _compute(self, path):
        """Count direct children and sum recursive size within a time/entry budget (worker thread)."""
        dirs = files = 0
        size = 0
        partial = False
        try:
            with os.scandir(path) as it:
                entries = list(it)
        except OSError:
            self._done.emit(path, (0, 0, 0, False, False))
            return
        stack = []
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    dirs += 1
                    stack.append(e.path)
                else:
                    files += 1
                    size += e.stat(follow_symlinks=False).st_size
            except OSError:
                pass
        budget, deadline = 40_000, time.monotonic() + 2.0
        while stack:
            time.sleep(0)   # laisse l'interface dessiner (GIL)
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        budget -= 1
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            else:
                                size += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
            except OSError:
                continue
            if budget <= 0 or time.monotonic() > deadline:
                partial = True
                break
        self._done.emit(path, (dirs, files, size, partial, True))

    @Slot(str, object)
    def _on_done(self, path, res):
        """Store computed folder stats and notify listeners (GUI thread)."""
        self.pending.discard(path)
        self.cache[path] = res
        self.ready.emit(path)

    def forget_under(self, folder: str):
        """Drop cached stats for folder, its descendants and its ancestors."""
        f = folder.rstrip("/")
        for k in [k for k in self.cache if k == f or k.startswith(f + "/") or f.startswith(k + "/")]:
            del self.cache[k]


SERVICES: dict = {}


def services():
    """Return the lazily created shared services ("thumbs" and "stats")."""
    if not SERVICES:
        SERVICES["thumbs"] = ThumbService()
        SERVICES["stats"] = StatsService()
    return SERVICES


# --------------------------------------------------------------------------
# Défilement fluide (molette) : animation de la barre de défilement
# --------------------------------------------------------------------------
SCROLL_DEBUG = {"on": False, "hook": None}   # diagnostic de cadence (Ctrl+Shift+F12)
# réglages du défilement : pixels par cran de molette, raideur du ressort (plus bas = plus doux,
# vitesse de pointe plus faible donc moins de flou), animation activée
SCROLL = {"step": 120, "omega": 24.0, "smooth": True}
SCROLL_SPEEDS = {"slow": 72, "normal": 120, "fast": 180}
SCROLL_ANIMS = {"short": 34.0, "normal": 24.0, "long": 15.0}


class SmoothScroller(QObject):
    """Smooth mouse-wheel scrolling.

    - opaque background + small offsets: Qt shifts the already-drawn image and only repaints the
      newly exposed strip (QTreeView repaints everything if an offset exceeds its row count);
    - critically damped spring motion, with continuous velocity from one notch to the next;
    - frame rate: precise timer at TWICE the refresh rate of the screen the window is on
      (re-read at each gesture). The compositor takes the most recent frame at each refresh,
      so the displayed position is always up to date, regardless of phase.
      (QWindow.requestUpdate() is not used: under Wayland it repaints the whole window
      on every frame.)
    - touchpads are followed directly.
    """

    def __init__(self, area):
        super().__init__(area)
        from PySide6.QtCore import QElapsedTimer, QTimer
        self.area = area
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._tick)
        self.state = {}            # barre -> [position, vitesse, cible]
        self._last = 0
        self._phase0 = 0
        self._period = 1e9 / 120   # ns entre deux calculs
        self._stats = []
        self.hz, self.mult, self._late, self._deadline = 60.0, 2, 0.0, None
        self._blit = None
        try:
            from PySide6.QtWidgets import QAbstractItemView
            if isinstance(area, QAbstractItemView):
                area.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
                area.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        except Exception:  # noqa: BLE001
            pass
        vp = area.viewport()
        vp.setAutoFillBackground(True)
        vp.installEventFilter(self)
        self._guard = False
        for b in (area.verticalScrollBar(), area.horizontalScrollBar()):
            b.actionTriggered.connect(lambda action, b=b: self._bar_action(b, action))

    def _bar_action(self, bar, action):
        """Handle clicks and drags on the scrollbar: Qt has already computed the new position but not
        applied it yet; cancel it and animate there smoothly."""
        from PySide6.QtWidgets import QAbstractSlider as S
        # Qt transmet l'action comme un entier : PySide6 ne l'égale pas à l'énumération
        action = action.value if hasattr(action, "value") else int(action)
        if self._guard or action == S.SliderNoAction.value:
            return
        pos = bar.sliderPosition()
        if pos == bar.value() and bar not in self.state:
            return
        if action == S.SliderMove.value:
            # poignée tirée : suivi direct. Animer ici ferait sauter la poignée entre la souris
            # et la position animée (setValue replace la poignée à chaque image).
            self.state.pop(bar, None)
            if not self.state:
                self.timer.stop()
            if self._blit is None:
                self._refresh_period()
            self._move(bar, pos)                     # par tranches : décalage rapide de la vue
            return
        elif not SCROLL["smooth"]:
            return
        else:
            # pas ou page : on ajoute au but déjà en cours (clics répétés, gouttière maintenue)
            base = self.state[bar][2] if bar in self.state else float(bar.value())
            target = base + (pos - bar.value())
            omega = SCROLL["omega"]
        bar.setSliderPosition(bar.value())          # annule le saut immédiat
        self._animate_to(bar, target, omega)

    def _animate_to(self, bar, target: float, omega: float):
        """Set the animation target for a scrollbar and start ticking if idle."""
        idle = not self.state
        st = self.state.get(bar)
        if st is None:
            st = self.state[bar] = [float(bar.value()), 0.0, float(bar.value()), omega]
        st[2] = max(float(bar.minimum()), min(float(bar.maximum()), target))
        st[3] = omega
        if idle:
            self._refresh_period()
            now = self.clock.nsecsElapsed()
            self._last = now
            self._phase0 = now
            self._stats = []
            self._tick()

    def _refresh_period(self):
        """Re-read the screen refresh rate and compute the tick period and fast-scroll step."""
        scr = None
        try:
            w = self.area.window()
            h = w.windowHandle() if w is not None else None
            scr = h.screen() if h is not None else self.area.screen()
        except Exception:  # noqa: BLE001
            pass
        hz = scr.refreshRate() if scr is not None else 60.0
        if not hz or hz < 30:
            hz = 60.0
        self.hz = hz
        # double cadence seulement si la vue est petite (une image coûte peu) ;
        # en plein écran sur un grand écran, une image par rafraîchissement
        vp = self.area.viewport()
        big = vp.width() * vp.height() > 1_600_000
        self.mult = 1 if big else 2
        self._period = 1e9 / min(self.mult * hz, 480.0)
        self._late = 0.0
        self._deadline = None
        # seuil de décalage rapide (calculé une fois par geste, pas à chaque image)
        self._blit = None
        try:
            from PySide6.QtWidgets import QTreeView
            if isinstance(self.area, QTreeView):
                d = self.area.itemDelegateForColumn(0)
                rh = getattr(d, "row_h", 0) or max(1, self.area.sizeHintForRow(0))
                self._blit = max(4, self.area.viewport().height() // rh - 1)
        except Exception:  # noqa: BLE001
            pass
        return hz

    def _bar(self, vertical_wheel: bool):
        """Return the scrollbar a wheel event should drive, or None."""
        vb, hb = self.area.verticalScrollBar(), self.area.horizontalScrollBar()
        if vertical_wheel:
            return vb if vb.maximum() > 0 else (hb if hb.maximum() > 0 else None)
        return hb if hb.maximum() > 0 else None

    def eventFilter(self, obj, ev):
        """Intercept viewport wheel events and turn them into animated or direct scrolling."""
        t = ev.type()
        if t in (ev.Type.Polish, ev.Type.Show, ev.Type.StyleChange):
            obj.setAutoFillBackground(True)   # une feuille de style peut le désactiver
            return False
        if t == ev.Type.Resize:
            self._blit = None
            return False
        if t != ev.Type.Wheel or ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            return False
        pd, ad = ev.pixelDelta(), ev.angleDelta()
        vertical = abs(ad.y()) >= abs(ad.x()) if ad.manhattanLength() else abs(pd.y()) >= abs(pd.x())
        bar = self._bar(vertical)
        if bar is None:
            return False
        delta = ad.y() if vertical else ad.x()
        notch = delta != 0 and abs(delta) % 120 == 0
        if not notch and not pd.isNull():
            d = pd.y() if vertical else pd.x()       # pavé tactile : suivi direct
            self.state.pop(bar, None)
            if self._blit is None:
                self._refresh_period()
            self._move(bar, max(bar.minimum(), min(bar.maximum(), bar.value() - d)))
            return True
        if not delta:
            return False
        st = self.state.get(bar)
        base = st[2] if st is not None else float(bar.value())
        target = base - delta / 120 * SCROLL["step"]
        if not SCROLL["smooth"]:
            self.state.pop(bar, None)
            if self._blit is None:
                self._refresh_period()
            self._move(bar, int(max(bar.minimum(), min(bar.maximum(), round(target)))))
            return True
        self._animate_to(bar, target, SCROLL["omega"])
        return True

    def _tick(self):
        """Advance the animation one frame and schedule the next timer deadline."""
        t_start = self.clock.nsecsElapsed()
        if self._deadline is not None:
            # retard moyen de l'horloge : s'il grandit, l'interface ne suit pas la double cadence
            self._late = 0.8 * self._late + 0.2 * max(0.0, t_start - self._deadline)
            if self.mult == 2 and self._late > 0.25 * (1e9 / self.hz):
                self.mult = 1
                self._period = 1e9 / self.hz
                self._phase0 = t_start
        # l'animation avance par pas exacts de la cadence : l'arrondi du minuteur à la
        # milliseconde (5 ou 6 ms à 180 Hz) ne rend plus les pas inégaux d'une image à l'autre
        k = max(0, round((t_start - self._phase0) / self._period))
        self._frame(self._phase0 + k * self._period)
        if SCROLL_DEBUG["on"]:
            self._stats.append((t_start, self.clock.nsecsElapsed() - t_start))
        if not self.state:
            self._deadline = None
            if SCROLL_DEBUG["on"] and SCROLL_DEBUG["hook"] and len(self._stats) > 3:
                QTimer.singleShot(0, self._report)
            return
        now = self.clock.nsecsElapsed()
        k = int((now - self._phase0) / self._period) + 1
        nxt = self._phase0 + k * self._period
        if nxt - now < self._period * 0.5:       # en retard : échéance suivante
            nxt += self._period
        ms = max(1, int(round((nxt - now) / 1e6)))
        self._deadline = now + ms * 1e6
        self.timer.start(ms)

    def _report(self):
        """Send scrolling cadence statistics to the debug hook."""
        st = self._stats
        span = (st[-1][0] - st[0][0]) / 1e9
        fps = (len(st) - 1) / span if span > 0 else 0
        gaps = [(b[0] - a[0]) / 1e6 for a, b in zip(st, st[1:])]
        costs = [c / 1e6 for _, c in st]
        msg = tr("Défilement : {fps} i/s · calcul moyen {avg} ms, max {cmax} ms · intervalle max {gmax} ms · "
                 "cadence ×{mult} · écran {hz} Hz · vue {w}×{h}",
                 fps=f"{fps:.0f}", avg=f"{sum(costs) / len(costs):.1f}", cmax=f"{max(costs):.1f}",
                 gmax=f"{max(gaps):.1f}", mult=self.mult, hz=f"{self.hz:.0f}",
                 w=self.area.viewport().width(), h=self.area.viewport().height())
        SCROLL_DEBUG["hook"](msg)

    def _move(self, bar, target: int):
        """Set a scrollbar value in steps small enough for Qt to scroll by blitting."""
        lim = self._blit or (1 << 30)
        cur = bar.value()
        self._guard = True
        try:
            while abs(target - cur) > lim:
                cur += lim if target > cur else -lim
                bar.setValue(cur)
            bar.setValue(target)
        finally:
            self._guard = False

    def _frame(self, now=None):
        """Integrate the spring motion up to time now and apply the new positions."""
        if not self.state:
            return
        if now is None:
            now = self.clock.nsecsElapsed()
        dt = min(0.05, max(0.0, (now - self._last) / 1e9))
        self._last = max(self._last, now)
        for bar, st in list(self.state.items()):
            x, v, target, w = st
            n = max(1, int(dt / 0.0005))
            h = dt / n
            for _ in range(n):
                a = w * w * (target - x) - 2 * w * v
                v += a * h
                x += v * h
            st[0], st[1] = x, v
            iv = int(round(x))
            if iv != bar.value():
                self._move(bar, iv)
            done = abs(target - x) < 0.8 and abs(v) < 40
            if done or (iv <= bar.minimum() and v < 0) or (iv >= bar.maximum() and v > 0):
                self._move(bar, int(round(target)) if done else iv)
                del self.state[bar]
        if not self.state:
            self.timer.stop()


def smooth(area, bg: str | None = None):
    """Enable smooth scrolling on a scroll area (view, list, editor…).
    bg: theme color key for the background (default "base")."""
    if getattr(area, "_smooth", None) is None:
        area._smooth = SmoothScroller(area)
    if bg:
        from PySide6.QtGui import QPalette
        vp = area.viewport()
        pal = vp.palette()
        for role in (QPalette.Base, QPalette.Window):
            pal.setColor(role, QColor(T[bg]))
        vp.setPalette(pal)
    return area


# --------------------------------------------------------------------------
# Rendus personnalisés
# --------------------------------------------------------------------------
def _rounded(p: QPainter, r, radius, fill=None, pen=None):
    """Fill and/or stroke a rounded rectangle."""
    path = QPainterPath()
    path.addRoundedRect(QRectF(r), radius, radius)
    if fill is not None:
        p.fillPath(path, QColor(fill))
    if pen is not None:
        p.strokePath(path, pen)


def draw_name(p: QPainter, rect: QRect, name: str, fm, align, color: QColor, query: str = "",
              selected: bool = False):
    """Draw name elided in the middle, with the characters matching the filter query in the
    accent colour (underlined in the selection colour on a selected row)."""
    shown = fm.elidedText(name, Qt.ElideMiddle, rect.width())
    from .core import fuzzy_positions
    pos = fuzzy_positions(query, name) if query else []
    if not pos:
        p.setPen(color)
        p.drawText(rect, align | Qt.AlignVCenter, shown)
        return
    if shown != name:   # map positions through the middle ellipsis
        k = shown.find("\u2026")
        hit = set()
        if k >= 0:
            tail = len(shown) - k - 1
            for i in pos:
                if i < k:
                    hit.add(i)
                elif i >= len(name) - tail:
                    hit.add(k + 1 + i - (len(name) - tail))
    else:
        hit = set(pos)
    width = fm.horizontalAdvance(shown)
    x = float(rect.x()) if not align & Qt.AlignHCenter else rect.x() + (rect.width() - width) / 2
    hl = QColor(T["seltext"] if selected else T["acc"])
    base_font = p.font()
    runs, cur, on = [], "", None
    for i, ch in enumerate(shown):
        h = i in hit
        if on is None or h == on:
            cur += ch
        else:
            runs.append((cur, on))
            cur = ch
        on = h
    runs.append((cur, on))
    for text, h in runs:
        adv = fm.horizontalAdvance(text)
        if h:
            f = QFont(base_font)
            f.setUnderline(selected)
            p.setFont(f)
            p.setPen(hl)
        else:
            p.setFont(base_font)
            p.setPen(color)
        p.drawText(QRectF(x, rect.y(), adv + 1, rect.height()), Qt.AlignLeft | Qt.AlignVCenter, text)
        x += adv
    p.setFont(base_font)


class NameDelegate(QStyledItemDelegate):
    """Delegate for the "Name" column of the details view: checkbox + icon + name.

    In tree mode (``tree`` True) each row is indented by its depth and folders get an
    expand arrow in front; ``node_of(index)`` returns the row's model Entry (depth, is_dir,
    expanded)."""
    CB, ICON_X, TEXT_X = 10, 34, 60
    ARROW_W, STEP = 22, 18   # tree mode: width of the arrow column, indentation per level

    def __init__(self, view, path_of, node_of=None):
        super().__init__(view)
        self.view = view
        self.path_of = path_of
        self.node_of = node_of
        self.row_h = 30
        self.tree = False
        self.query = lambda: ""   # current filter text, set by the view (matching letters in blue)

    def sizeHint(self, option, index):
        """Return the row size."""
        return QSize(200, self.row_h)

    def text_x(self):
        """Return the x offset of the name text (before tree indentation)."""
        return self.TEXT_X

    def indent(self, index) -> int:
        """Horizontal shift of the checkbox, icon and name (tree mode: arrow column + depth)."""
        if not self.tree:
            return 0
        e = self.node_of(index) if self.node_of else None
        return self.ARROW_W + self.STEP * (e.depth if e is not None else 0)

    def arrow_rect(self, index, row_rect: QRect) -> QRect | None:
        """Clickable area of the expand arrow of a folder row (tree mode), else None."""
        if not self.tree or self.node_of is None:
            return None
        e = self.node_of(index)
        if e is None or not e.is_dir:
            return None
        x = row_rect.x() + self.STEP * e.depth + 4
        return QRect(x, row_rect.y(), self.ARROW_W, row_rect.height())

    def paint(self, p, option, index):
        """Paint the expand arrow (tree mode), checkbox, icon or thumbnail, and the elided name."""
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else None
        if style:
            style.drawPrimitive(QStyle.PE_PanelItemViewItem, opt, p, opt.widget)
        selected = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        full = opt.rect
        ind = self.indent(index)
        r = QRect(full.x() + ind, full.y(), max(0, full.width() - ind), full.height())
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        ar = self.arrow_rect(index, full)
        if ar is not None:
            e = self.node_of(index)
            c = QColor(T["seltext"] if selected else T["dim"])
            cx, cy = ar.x() + 7.5, ar.center().y() + 0.5
            path = QPainterPath()
            if e.expanded:
                path.moveTo(cx - 4, cy - 2); path.lineTo(cx, cy + 2); path.lineTo(cx + 4, cy - 2)
            else:
                path.moveTo(cx - 2, cy - 4); path.lineTo(cx + 2, cy); path.lineTo(cx - 2, cy + 4)
            p.strokePath(path, QPen(c, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        cb = QRectF(r.x() + self.CB, r.center().y() - 7.5, 15, 15)
        if selected:
            _rounded(p, cb, 3.5, pen=QPen(QColor(T["seltext"]), 1.5))
            path = QPainterPath()
            path.moveTo(cb.x() + 3.5, cb.y() + 7.8)
            path.lineTo(cb.x() + 6.3, cb.y() + 10.6)
            path.lineTo(cb.x() + 11.6, cb.y() + 4.6)
            p.strokePath(path, QPen(QColor(T["seltext"]), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        else:
            c = QColor(T["dim"])
            c.setAlpha(150 if hover else 70)
            _rounded(p, cb, 3.5, pen=QPen(c, 1.2))
        icon = index.data(Qt.DecorationRole)
        tx = self.text_x()
        # petite miniature à la place de l'icône (comme Dolphin)
        path = self.path_of(index) if PREVIEWS["on"] else None
        thumbs = services()["thumbs"]
        pm = thumbs.get(path) if path and thumbs.can_preview(path) else None
        if pm is not None and not pm.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            box = QRect(r.x() + self.ICON_X - 4, r.y() + 4, 26, r.height() - 8)
            draw_preview(p, box, pm, False, T["border"])
        elif isinstance(icon, QIcon):
            icon.paint(p, QRect(r.x() + self.ICON_X, r.center().y() - 9, 18, 18))
        tr = QRect(r.x() + tx, r.y(), r.width() - tx - 6, r.height())
        draw_name(p, tr, index.data(Qt.DisplayRole) or "", opt.fontMetrics, Qt.AlignLeft,
                  QColor(T["seltext"] if selected else T["text"]), self.query(), selected)
        p.restore()

    def updateEditorGeometry(self, editor, option, index):
        """Place the rename editor over the name text."""
        r = option.rect
        tx = self.text_x() + self.indent(index)
        h = min(r.height() - 4, 28)
        editor.setGeometry(QRect(r.x() + tx - 4, r.center().y() - h // 2, r.width() - tx, h))


_ITEM_CACHE: OrderedDict = OrderedDict()


def cached_item_paint(p: QPainter, option, index, impl, extra=()):
    """At fractional scale factors, Qt repaints the whole view on every scroll frame:
    render each item once into a pixmap and blit it afterwards."""
    dev = p.device()
    dpr = dev.devicePixelRatioF() if dev is not None else 1.0
    if abs(dpr - round(dpr)) < 0.01:
        return impl(p, option, index)
    r = option.rect
    st = option.state
    key = (id(impl.__self__), index.row(), index.internalId(), r.width(), r.height(),
           bool(st & QStyle.State_Selected), bool(st & QStyle.State_MouseOver), dpr) + tuple(extra)
    pm = _ITEM_CACHE.get(key)
    if pm is None:
        from math import ceil
        pm = QPixmap(ceil(r.width() * dpr), ceil(r.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(T["base"]))
        p2 = QPainter(pm)
        p2.setFont(p.font())
        opt = QStyleOptionViewItem(option)
        opt.rect = QRect(0, 0, r.width(), r.height())
        impl(p2, opt, index)
        p2.end()
        _ITEM_CACHE[key] = pm
        if len(_ITEM_CACHE) > 400:
            _ITEM_CACHE.popitem(last=False)
    else:
        _ITEM_CACHE.move_to_end(key)
    p.drawPixmap(r.topLeft(), pm)


def clear_item_cache():
    """Clear the rendered item pixmap cache."""
    _ITEM_CACHE.clear()


class ListDelegate(QStyledItemDelegate):
    """Delegate for the list view: thumbnail (or icon) + name, with a rounded selection."""

    def __init__(self, view, path_of):
        super().__init__(view)
        self.view = view
        self.path_of = path_of
        self.query = lambda: ""   # current filter text (matching letters in blue)

    def sizeHint(self, option, index):
        return QSize(240, 28)

    def paint(self, p, option, index):
        """Paint through the pixmap cache, keyed on path and thumbnail state."""
        path = self.path_of(index)
        thumbs = services()["thumbs"]
        pm = thumbs.cache.get(path) if path in thumbs.cache else None
        cached_item_paint(p, option, index, self._paint,
                          (path, pm.cacheKey() if pm is not None else 0, PREVIEWS["on"], self.query()))

    def _paint(self, p, option, index):
        """Paint the row background, thumbnail or icon, and name."""
        r = option.rect.adjusted(2, 1, -4, -1)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if selected:
            _rounded(p, r, 5, fill=T["sel"])
        elif hover:
            _rounded(p, r, 5, fill=T["hover"])
        path = self.path_of(index) if PREVIEWS["on"] else None
        thumbs = services()["thumbs"]
        pm = thumbs.get(path) if path and thumbs.can_preview(path) else None
        if pm is not None and not pm.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            draw_preview(p, QRect(r.x() + 4, r.y() + 3, 26, r.height() - 6), pm, False, T["border"])
        else:
            icon = index.data(Qt.DecorationRole)
            if isinstance(icon, QIcon):
                icon.paint(p, QRect(r.x() + 8, r.center().y() - 9, 18, 18))
        tr = QRect(r.x() + 36, r.y(), r.width() - 40, r.height())
        draw_name(p, tr, index.data(Qt.DisplayRole) or "", option.fontMetrics, Qt.AlignLeft,
                  QColor(T["seltext"] if selected else T["text"]), self.query(), selected)
        p.restore()

    def updateEditorGeometry(self, editor, option, index):
        """Place the rename editor over the name text."""
        r = option.rect
        editor.setGeometry(QRect(r.x() + 34, r.y() + 1, r.width() - 38, r.height() - 2))


class GridDelegate(QStyledItemDelegate):
    """Delegate for the icon view: a card with thumbnail, name and size."""

    def __init__(self, view, path_of, size_text):
        super().__init__(view)
        self.view = view
        self.path_of = path_of
        self.size_text = size_text
        self.thumb = 150
        self.query = lambda: ""   # current filter text (matching letters in blue)

    def cell(self) -> QSize:
        """Return the grid cell size for the current thumbnail size."""
        s = self.thumb
        return QSize(s + 40, int(s * 0.75) + 72)

    def sizeHint(self, option, index):
        return self.cell()

    def paint(self, p, option, index):
        """Paint through the pixmap cache, keyed on path, thumbnail state and size text."""
        path = self.path_of(index)
        thumbs = services()["thumbs"]
        pm = thumbs.cache.get(path) if path in thumbs.cache else None
        cached_item_paint(p, option, index, self._paint,
                          (path, pm.cacheKey() if pm is not None else 0, PREVIEWS["on"], self.thumb,
                           self.size_text(index), self.query()))

    def _paint(self, p, option, index):
        """Paint the card background, thumbnail or icon, name and size."""
        r = option.rect.adjusted(5, 5, -5, -5)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if selected:
            c = QColor(T["selb"])
            c.setAlpha(40)
            _rounded(p, r, 6, fill=c, pen=QPen(QColor(T["selb"]), 1.4))
        elif hover:
            _rounded(p, r, 6, fill=T["hover"])
        s = self.thumb
        th = QRect(r.x() + (r.width() - s) // 2, r.y() + 10, s, int(s * 0.75))
        path = self.path_of(index)
        pm = None
        thumbs = services()["thumbs"]
        if path and PREVIEWS["on"] and thumbs.can_preview(path):
            pm = thumbs.get(path)
        if pm is not None and not pm.isNull():
            draw_preview(p, th, pm, ext_of(path) in VIDEO_EXTS, T["border"])
        else:
            icon = index.data(Qt.DecorationRole)
            if isinstance(icon, QIcon):
                isz = min(th.height(), int(s * 0.62))
                ir = QRect(0, 0, isz, isz)
                ir.moveCenter(th.center())
                icon.paint(p, ir)
        fm = option.fontMetrics
        name = index.data(Qt.DisplayRole) or ""
        nr = QRect(r.x() + 6, th.bottom() + 8, r.width() - 12, fm.height())
        draw_name(p, nr, name, fm, Qt.AlignHCenter, QColor(T["text"]), self.query())
        sz = self.size_text(index)
        if sz:
            sr = QRect(nr.x(), nr.bottom() + 3, nr.width(), fm.height())
            p.setPen(QColor(T["dim"]))
            f = p.font()
            f.setPointSizeF(max(7.0, f.pointSizeF() * 0.9))
            p.setFont(f)
            p.drawText(sr, Qt.AlignHCenter | Qt.AlignVCenter, sz)
        p.restore()

    def updateEditorGeometry(self, editor, option, index):
        """Place the rename editor over the name below the thumbnail."""
        r = option.rect
        fm = option.fontMetrics
        y = r.y() + 15 + int(self.thumb * 0.75) + 6
        editor.setGeometry(QRect(r.x() + 8, y, r.width() - 16, fm.height() + 8))


class SidebarDelegate(QStyledItemDelegate):
    """Delegate for the sidebar: section headers, places and devices with usage bar and eject button."""
    KIND, PATH, FRACTION = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2
    EJECT, UNMOUNTED, DEVICE = Qt.UserRole + 3, Qt.UserRole + 4, Qt.UserRole + 5

    @staticmethod
    def eject_rect(r: QRect) -> QRect:
        """Return the eject button rectangle within a row rectangle."""
        return QRect(r.right() - 32, r.center().y() - 11, 22, 22)

    def sizeHint(self, option, index):
        """Return a taller row for devices showing a usage bar."""
        kind = index.data(self.KIND)
        if kind == "section":
            return QSize(150, 32)
        return QSize(150, 36 if index.data(self.FRACTION) is not None else 30)

    def paint(self, p, option, index):
        """Paint a section header (with chevron) or a place/device row (usage bar, eject button)."""
        kind = index.data(self.KIND)
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        fm = option.fontMetrics
        icon = index.data(Qt.DecorationRole)
        text = index.data(Qt.DisplayRole) or ""
        if kind == "section":
            hover = bool(option.state & QStyle.State_MouseOver)
            if hover:
                _rounded(p, r.adjusted(4, 1, -4, -1), 5, fill=T["hover"])
            if isinstance(icon, QIcon):
                icon.paint(p, QRect(r.x() + 12, r.center().y() - 8, 16, 16))
            p.setPen(QColor(T["text"] if hover else T["dim"]))
            p.drawText(QRect(r.x() + 38, r.y(), r.width() - 70, r.height()), Qt.AlignVCenter, text)
            expanded = bool(option.state & QStyle.State_Open)
            chev = ui_icon("chev-down" if expanded else "chev-right", T["dim"])
            chev.paint(p, QRect(r.right() - 26, r.center().y() - 8, 16, 16))
        else:
            sel = bool(option.state & QStyle.State_Selected)
            hover = bool(option.state & QStyle.State_MouseOver)
            box = r.adjusted(6, 1, -6, -1)
            if sel:
                _rounded(p, box, 5, fill=T["sel"])
            elif hover:
                _rounded(p, box, 5, fill=T["hover"])
            frac = index.data(self.FRACTION)
            ty = r.y() if frac is None else r.y() - 4
            off = bool(index.data(self.UNMOUNTED))
            if isinstance(icon, QIcon):
                ir = QRect(r.x() + 30, ty + (r.height() - 18) // 2, 18, 18)
                if off:
                    p.setOpacity(0.5)
                icon.paint(p, ir)
                p.setOpacity(1.0)
            p.setPen(QColor(T["seltext"] if sel else (T["dim"] if off else T["text"])))
            eject = bool(index.data(self.EJECT))
            tr = QRect(r.x() + 58, ty, r.width() - (100 if eject else 70), r.height())
            if eject:
                er = self.eject_rect(r)
                if hover:
                    _rounded(p, er, 4, fill=T["chip"])
                ui_icon("eject", T["seltext"] if sel else T["dim"]).paint(p, er.adjusted(3, 3, -3, -3))
            p.drawText(tr, Qt.AlignVCenter, fm.elidedText(text, Qt.ElideRight, tr.width()))
            if frac is not None:
                bw = min(tr.width() - 4, 130)
                bar = QRectF(r.x() + 58, r.bottom() - 9, bw, 3)
                _rounded(p, bar, 1.5, fill=T["border"])
                col = T["danger"] if frac > 0.9 else T["acc"]
                _rounded(p, QRectF(bar.x(), bar.y(), max(2.0, bw * frac), 3), 1.5, fill=col)
        p.restore()


class ActionDelegate(QStyledItemDelegate):
    """Delegate for rows of the searchable context menu: icon, label, shortcut chips."""
    ROLE = Qt.UserRole

    def sizeHint(self, option, index):
        """Return a thin height for separators and a normal one for actions."""
        return QSize(280, 9 if index.data(self.ROLE) is None else 32)

    def _has_switches(self, model) -> bool:
        """Whether any row of the menu has an on/off switch."""
        for row in range(model.rowCount()):
            a = model.index(row, 0).data(self.ROLE)
            if a is not None and a.isCheckable():
                return True
        return False

    def paint(self, p, option, index):
        """Paint a separator line or an action row with icon, label, shortcut chips, on/off
        switch (checkable actions) and submenu arrow."""
        act = index.data(self.ROLE)
        r = option.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if act is None:
            p.setPen(QPen(QColor(T["border"]), 1))
            p.drawLine(r.x() + 8, r.center().y(), r.right() - 8, r.center().y())
            p.restore()
            return
        sel = bool(option.state & QStyle.State_Selected)
        enabled = act.isEnabled()
        if sel:
            _rounded(p, r.adjusted(4, 1, -4, -1), 5, fill=T["sel"])
        icon = act.icon()
        if not icon.isNull():
            mode = QIcon.Normal if enabled else QIcon.Disabled
            icon.paint(p, QRect(r.x() + 14, r.center().y() - 8, 16, 16), Qt.AlignCenter, mode)
        fm = option.fontMetrics
        x_right = r.right() - 12
        f = p.font()
        small = QFontMetrics(f)
        if act.isCheckable():   # on / off switch, File Pilot style
            on = act.isChecked()
            sw = QRectF(x_right - 28, r.center().y() - 8, 28, 16)
            track = QColor(T["acc"]) if on else (QColor(255, 255, 255, 45) if sel and T["dark"] else QColor(T["border"]))
            _rounded(p, sw, 8, fill=track)
            knob = QColor("#ffffff") if on else QColor(T["seltext"] if sel else T["dim"])
            p.setPen(Qt.NoPen)
            p.setBrush(knob)
            p.drawEllipse(QRectF(sw.right() - 14 if on else sw.left() + 2, sw.top() + 2, 12, 12))
            x_right -= 28 + 10
        elif self._has_switches(index.model()):
            x_right -= 28 + 10   # keep the shortcut chips in one column
        chips = [s.toString() for s in act.shortcuts() if not s.isEmpty()]
        for sc in reversed(chips[:3]):
            w = small.horizontalAdvance(sc) + 14
            cr = QRectF(x_right - w, r.center().y() - 10, w, 20)
            fill = QColor(255, 255, 255, 40) if sel and T["dark"] else QColor(T["chip"])
            _rounded(p, cr, 4, fill=fill)
            p.setPen(QColor(T["seltext"] if sel else T["dim"]))
            p.drawText(cr, Qt.AlignCenter, sc)
            x_right -= w + 6
        label = act.text().replace("&", "")
        p.setPen(QColor(T["seltext"] if sel else (T["text"] if enabled else T["dim"])))
        tr = QRect(r.x() + 40, r.y(), x_right - r.x() - 44, r.height())
        p.drawText(tr, Qt.AlignVCenter, fm.elidedText(label, Qt.ElideRight, tr.width()))
        if act.menu() is not None:
            ui_icon("chev-right", T["dim"]).paint(p, QRect(r.right() - 24, r.center().y() - 8, 16, 16))
        p.restore()


# --------------------------------------------------------------------------
# Feuille de style
# --------------------------------------------------------------------------
def stylesheet() -> str:
    """Build the application Qt stylesheet from the current palette."""
    t = T
    close = svg_path("tab-close", t["dim"])
    close_h = svg_path("tab-close", t["text"])
    chev = svg_path("chev-down", t["dim"])
    sel_text = t["seltext"]
    return f"""
    * {{ outline: 0; }}
    QWidget {{ color: {t['text']}; }}
    QMainWindow, #root {{ background: {t['head']}; }}
    #root[frameless="true"] {{ border: 1px solid {t['border']}; }}
    QToolTip {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px 6px; }}

    /* --- en-têtes (barre de titre / onglets) --- */
    #paneHeader, #sideHeader, #previewHeader {{ background: {t['head']}; }}
    QTabBar#tabs {{ background: transparent; border: none; }}
    QTabBar#tabs::tab {{ background: transparent; color: {t['dim']}; height: 32px; margin: 0 1px;
        padding: 0 6px 0 12px; min-width: 120px; max-width: 220px; border: none;
        border-top-left-radius: 8px; border-top-right-radius: 8px; text-align: left; }}
    QTabBar#tabs::tab:selected {{ background: {t['base']}; color: {t['text']}; }}
    QTabBar#tabs::tab:hover:!selected {{ background: {t['side']}; color: {t['text']}; }}
    QTabBar#tabs[active="true"]::tab:selected {{ border-top: 2px solid {t['acc']}; }}
    QTabBar#tabs::close-button {{ image: url({close}); subcontrol-position: right; margin: 0; padding: 0;
        width: 20px; height: 20px; border-radius: 5px; }}
    QTabBar#tabs::close-button:hover {{ image: url({close_h}); background: {t['chip']}; }}
    QTabBar#tabs::close-button:pressed {{ image: url({close_h}); background: {t['hover']}; }}
    QTabBar QToolButton {{ background: {t['head']}; border: none; }}
    #winBtn, #winClose {{ border: none; border-radius: 0; padding: 0; margin: 0; min-width: 46px; max-width: 46px; min-height: 38px; max-height: 38px; }}
    #winBtn:hover {{ background: {t['hover']}; }}
    #winClose:hover {{ background: #c42b1c; }}

    /* --- barre latérale --- */
    #sidebarBox {{ background: {t['side']}; border-right: 1px solid {t['border']}; }}
    QTreeWidget#sidebar {{ background: {t['side']}; border: none; }}
    QTreeWidget#sidebar::item {{ border: none; }}

    /* --- vues --- */
    #toolBar, #bottomBar {{ background: {t['base']}; }}
    #toolBar {{ border-bottom: 1px solid {t['border']}; }}
    #bottomBar {{ border-top: 1px solid {t['border']}; }}
    #vsep {{ background: {t['border']}; }}
    QTreeView, QListView {{ background: {t['base']}; border: none; }}
    QTreeView {{ show-decoration-selected: 1; }}
    QTreeView::item {{ border: none; padding: 0 4px; }}
    QTreeView::item:selected {{ background: {t['sel']}; color: {sel_text}; }}
    QTreeView::item:hover:!selected {{ background: {t['hover']}; }}
    QHeaderView {{ background: {t['base']}; }}
    QHeaderView::section {{ background: {t['base']}; color: {t['dim']}; border: none; padding: 6px 8px; height: 22px; }}
    QHeaderView::section:first {{ padding-left: 60px; }}
    QHeaderView[tree="true"]::section:first {{ padding-left: 82px; }}
    QHeaderView::section:hover {{ color: {t['text']}; }}

    QToolButton {{ border: none; border-radius: 5px; padding: 4px; background: transparent; }}
    QToolButton:hover {{ background: {t['hover']}; }}
    QToolButton:pressed, QToolButton:checked {{ background: {t['chip']}; }}
    QToolButton::menu-indicator {{ image: none; width: 0; }}
    QToolButton#crumb {{ padding: 3px 6px; color: {t['dim']}; }}
    QToolButton#crumb:hover {{ color: {t['text']}; }}
    QToolButton#crumbLast {{ padding: 3px 6px; color: {t['text']}; }}
    QToolButton#crumbSep {{ padding: 2px 0; }}

    QLineEdit {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 6px; padding: 5px 8px;
        selection-background-color: {t['acc']}; selection-color: white; }}
    QLineEdit:focus {{ border: 1px solid {t['acc']}; }}
    QLineEdit#bottomFilter, QLineEdit#sideFilter {{ background: transparent; border: 1px solid transparent; }}
    QLineEdit#bottomFilter:hover, QLineEdit#sideFilter:hover {{ background: {t['input']}; }}
    QLineEdit#bottomFilter:focus, QLineEdit#sideFilter:focus {{ background: {t['input']}; border: 1px solid {t['acc']}; }}
    QLineEdit#pathEdit {{ padding: 4px 8px; }}
    QLabel#counter {{ color: {t['dim']}; padding: 0 4px; }}
    QLabel#pill {{ background: {t['chip']}; color: {t['text']}; border-radius: 4px; padding: 2px 8px; }}
    QToolButton#pill {{ background: {t['chip']}; color: {t['text']}; border-radius: 4px; padding: 3px 9px; min-width: 34px; }}
    QToolButton#pill:hover {{ background: {t['hover']}; border: 1px solid {t['acc']}; }}
    QToolButton#barToggle {{ color: {t['dim']}; padding: 3px 5px; }}
    QToolButton#barToggle:checked {{ background: {t['sel']}; color: {t['seltext']}; }}
    QToolButton#levelBtn {{ padding: 6px 10px; text-align: left; color: {t['text']}; }}
    QToolButton#levelBtn:checked {{ background: {t['sel']}; color: {t['seltext']}; }}
    QSlider::groove:vertical {{ background: {t['chip']}; width: 4px; border-radius: 2px; }}
    QSlider::handle:vertical {{ background: {t['acc']}; height: 14px; width: 14px; margin: 0 -5px; border-radius: 7px; }}
    QSlider::add-page:vertical {{ background: {t['acc']}; border-radius: 2px; }}
    QListView#listv::item {{ padding: 2px 4px; border-radius: 4px; }}
    QListView#listv::item:selected {{ background: {t['sel']}; color: {t['seltext']}; }}
    QListView#listv::item:hover:!selected {{ background: {t['hover']}; }}
    QTreeWidget#results {{ background: {t['base']}; border: none; }}
    QTreeWidget#results::item {{ height: 28px; border: none; }}
    QTreeWidget#results::item:selected {{ background: {t['sel']}; color: {t['seltext']}; }}
    QTreeWidget#results::item:hover:!selected {{ background: {t['hover']}; }}
    QGraphicsView#viewer {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 6px; }}
    QLabel#infoKey {{ color: {t['dim']}; }}
    QFrame#formSep {{ color: {t['border']}; }}
    QLabel#shortcutStatus {{ color: {t['dim']}; }}
    QLabel#shortcutStatus[clash="true"] {{ color: {t['danger']}; }}
    QLabel#infoVal {{ color: {t['text']}; }}
    QLabel#toast {{ color: {t['acc']}; padding: 0 8px; }}

    /* --- aperçu --- */
    QFrame#preview {{ background: {t['side']}; border-left: 1px solid {t['border']}; }}
    QFrame#preview[bottom="true"] {{ border-left: none; border-top: 1px solid {t['border']}; }}
    QLabel#previewTitle {{ font-size: 14px; font-weight: 600; }}
    QLabel#previewMeta {{ color: {t['dim']}; }}
    QFrame#preview QPlainTextEdit, QFrame#preview QListWidget {{ background: {t['base']}; border: 1px solid {t['border']};
        border-radius: 6px; }}

    /* --- fenêtres surgissantes --- */
    #popup {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 8px; }}
    #popup QListView, #popup QListWidget {{ background: transparent; border: none; }}
    #popup QListWidget::item {{ padding: 5px; border-radius: 5px; }}
    #popup QListWidget::item:selected {{ background: {t['sel']}; color: {sel_text}; }}
    QLineEdit#popupEdit {{ background: {t['input']}; font-size: 14px; padding: 7px 10px; }}
    QLabel#popupHint {{ color: {t['dim']}; font-size: 11px; padding: 2px 4px; }}

    QMenu {{ background: {t['card']}; border: 1px solid {t['border']}; padding: 5px; border-radius: 8px; }}
    QMenu::item {{ padding: 6px 28px 6px 12px; border-radius: 5px; }}
    QMenu::item:selected {{ background: {t['sel']}; color: {sel_text}; }}
    QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 8px; }}
    QMenu::icon {{ padding-left: 8px; }}
    QCheckBox#switch::indicator {{ width: 34px; height: 20px; border: none; background: transparent; }}
    QCheckBox#switch::indicator:checked {{ image: url({switch_svg(True, t['acc'], '#ffffff')});
        border: none; background: transparent; }}
    QCheckBox#switch::indicator:unchecked {{ image: url({switch_svg(False, t['border'], t['dim'])}); }}
    #options QRadioButton {{ spacing: 8px; }}
    #options QRadioButton::indicator {{ width: 16px; height: 16px; }}
    #options QRadioButton::indicator:checked {{ image: url({radio_svg(True, t['acc'], t['dim'])}); }}
    #options QRadioButton::indicator:unchecked {{ image: url({radio_svg(False, t['acc'], t['dim'])}); }}
    #optionsCats {{ background: {t['side']}; border: none; border-right: 1px solid {t['border']}; padding: 10px 6px; }}
    #optionsCats::item {{ padding: 0 10px; border-radius: 6px; }}
    #optionsCats::item:selected {{ background: {t['sel']}; color: {sel_text}; }}
    #fileopHeading {{ font-weight: 600; font-size: 11pt; }}
    #fileopCurrent, #fileopDim {{ color: {t['dim']}; }}
    #fileopPercent {{ color: {t['acc']}; font-weight: 600; font-size: 16pt; }}
    #fileopSpeed {{ color: {t['acc']}; font-weight: 600; }}
    #optionsTitle {{ font-size: 16pt; font-weight: 600; }}
    #optionsHeading {{ color: {t['dim']}; font-weight: 600; }}
    #optionsNote {{ color: {t['dim']}; }}
    QMenu::indicator {{ width: 28px; height: 16px; padding-left: 8px; }}
    QMenu::indicator:checked {{ image: url({switch_svg(True, t['acc'], '#ffffff')}); }}
    QMenu::indicator:unchecked {{ image: url({switch_svg(False, t['border'], t['dim'])}); }}
    QMenu::indicator:exclusive {{ width: 16px; height: 16px; padding-left: 10px; }}
    QMenu::indicator:exclusive:checked {{ image: url({radio_svg(True, t['acc'], t['dim'])}); }}
    QMenu::indicator:exclusive:unchecked {{ image: url({radio_svg(False, t['acc'], t['dim'])}); }}
    QMenu::right-arrow {{ image: url({svg_path('chev-right', t['dim'])}); width: 14px; height: 14px; }}

    QDialog, QMessageBox {{ background: {t['side']}; }}
    QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 6px; background: {t['base']}; top: -1px; }}
    QTabBar::tab {{ background: transparent; color: {t['dim']}; padding: 8px 16px; border: none;
        border-bottom: 2px solid transparent; }}
    QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['acc']}; }}
    QTabBar::tab:hover:!selected {{ color: {t['text']}; }}
    QTabBar::tab:disabled {{ color: {t['border']}; }}
    QPushButton {{ background: {t['chip']}; border: 1px solid {t['border']}; border-radius: 6px; padding: 6px 14px; }}
    QPushButton:hover {{ border-color: {t['acc']}; }}
    QPushButton:default {{ background: {t['acc']}; color: white; border-color: {t['acc']}; }}
    QComboBox, QSpinBox {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 6px; padding: 4px 8px; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox::down-arrow {{ image: url({chev}); width: 14px; height: 14px; }}
    QTableWidget {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 6px; gridline-color: {t['border']}; }}
    QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {t['dim']}; border-radius: 4px; }}
    QCheckBox::indicator:checked {{ background: {t['acc']}; border-color: {t['acc']};
        image: url({svg_path('check', '#ffffff')}); }}
    QProgressBar {{ background: {t['chip']}; border: none; border-radius: 4px; height: 8px; text-align: center; }}
    QProgressBar::chunk {{ background: {t['acc']}; border-radius: 4px; }}

    QSplitter::handle {{ background: {t['border']}; }}
    QSplitter::handle:horizontal {{ width: 1px; }}
    QScrollBar:vertical {{ background: transparent; width: 14px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {t['chip']}; border-radius: 4px; min-height: 36px;
        margin: 2px 3px 2px 4px; }}
    QScrollBar:vertical:hover {{ background: {t['side']}; }}
    QScrollBar::handle:vertical:hover {{ background: {t['dim']}; margin: 2px 2px 2px 2px; border-radius: 5px; }}
    QScrollBar::handle:vertical:pressed {{ background: {t['acc']}; margin: 2px 2px 2px 2px; border-radius: 5px; }}
    QScrollBar:horizontal {{ background: transparent; height: 14px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: {t['chip']}; border-radius: 4px; min-width: 36px;
        margin: 4px 2px 3px 2px; }}
    QScrollBar:horizontal:hover {{ background: {t['side']}; }}
    QScrollBar::handle:horizontal:hover {{ background: {t['dim']}; margin: 2px; border-radius: 5px; }}
    QScrollBar::handle:horizontal:pressed {{ background: {t['acc']}; margin: 2px; border-radius: 5px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; background: none; border: none; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
    """  # i18n: no
