"""Interface language: French (the language of the source code) or English.

Every text the user sees goes through tr(), written in French; in English it is looked up in
lang_en.CATALOG. Texts with values are templates: tr("{n} fichiers copiés", n=3). A count
picks its form with tr_n(n, "{n} fichier", "{n} fichiers"): French uses the singular for 0
and 1, English only for 1.

The language is chosen once, at the first import, before any window exists: the
KESTREL_LANG environment variable (fr or en), else the "language" setting (auto, fr, en),
else the system's language (French when it is French, English otherwise). Changing the
setting applies at the next start.
"""
from __future__ import annotations

import os

LANGUAGES = (("auto", None), ("fr", "Français"), ("en", "English"))


def _detect() -> str:
    choice = os.environ.get("KESTREL_LANG", "").strip().lower()
    if choice not in ("fr", "en"):
        try:
            from PySide6.QtCore import QSettings
            choice = str(QSettings("Kestrel", "Kestrel").value("language", "auto") or "auto")
        except Exception:
            choice = "auto"
    return resolve_language(choice)


def resolve_language(choice: str) -> str:
    """The language a setting value (auto, fr, en) stands for on this system."""
    if choice in ("fr", "en"):
        return choice
    try:
        from PySide6.QtCore import QLocale
        name = QLocale.system().name()
    except Exception:
        name = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
    return "fr" if name.lower().startswith("fr") else "en"


LANG = _detect()


def _qt_locale():
    """Make Qt's own texts (file type names, dialogs) follow the chosen language when it is
    not the system's."""
    try:
        from PySide6.QtCore import QLocale
    except Exception:
        return
    if QLocale.system().name().lower().startswith(LANG):
        return
    QLocale.setDefault(QLocale(QLocale.French, QLocale.France) if LANG == "fr"
                       else QLocale(QLocale.English, QLocale.UnitedStates))


_qt_locale()
_CATALOG: dict = {}
if LANG == "en":
    from .lang_en import CATALOG as _CATALOG


def tr(text: str, /, **values) -> str:
    """The text in the interface language, with its {placeholders} filled from values."""
    s = _CATALOG.get(text, text) if _CATALOG else text
    return s.format(**values) if values else s


def tr_n(n: int, singular: str, plural: str, /, **values) -> str:
    """The singular or plural form for the count n ({n} in the texts is the count)."""
    one = (n == 1) if LANG == "en" else (abs(n) < 2)
    return tr(singular if one else plural, n=n, **values)


def date_format(seconds: bool = False) -> str:
    """Qt date-time format used in lists and the inspector."""
    f = "dd/MM/yyyy HH:mm" if LANG == "fr" else "yyyy-MM-dd HH:mm"
    return f + ":ss" if seconds else f


def date_strftime() -> str:
    """The same format for datetime.strftime."""
    return "%d/%m/%Y %H:%M" if LANG == "fr" else "%Y-%m-%d %H:%M"
