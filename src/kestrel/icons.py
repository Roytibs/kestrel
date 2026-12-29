"""Kestrel — vector icons: line pictograms, colored place icons, file-type icons, icons for
paths."""
from __future__ import annotations

import os

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QIcon, QIconEngine

from .core import HOME
from .palette import T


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
    "undo": '<path d="M9 14 4.5 9.5 9 5"/><path d="M4.5 9.5h9.5a5 5 0 0 1 0 10H10"/>',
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
    "nas": ('<defs><linearGradient id="fn" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4fb6ff"/><stop offset="1" stop-color="#2f62e0"/></linearGradient></defs>'
            '<rect x="4" y="2.5" width="16" height="19" rx="2.4" fill="url(#fn)"/>'
            '<rect x="4" y="2.5" width="16" height="1.3" rx=".6" fill="#ffffff" opacity=".35"/>'
            '<rect x="6.5" y="6" width="11" height="4.2" rx="1" fill="#e9f3ff" opacity=".92"/>'
            '<rect x="6.5" y="11.8" width="11" height="4.2" rx="1" fill="#e9f3ff" opacity=".92"/>'
            '<rect x="8" y="7.6" width="5" height="1" rx=".5" fill="#2f62e0" opacity=".5"/>'
            '<rect x="8" y="13.4" width="5" height="1" rx=".5" fill="#2f62e0" opacity=".5"/>'
            '<circle cx="8" cy="18.8" r=".9" fill="#7dffb2"/><circle cx="10.8" cy="18.8" r=".9" fill="#c8e4ff"/>'),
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
    """Return True if a trash (the user's, another drive's) contains at least one item."""
    from . import trash
    return not trash.is_empty()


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
    from . import trash
    _SPECIAL[os.path.join(trash.home_trash(), "files")] = "trash"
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
