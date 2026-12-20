"""Kestrel — the theme palette: the dark and light colors, and T, the one in use."""
from __future__ import annotations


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
