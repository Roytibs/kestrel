"""File tags compatible with KDE/Baloo (``user.xdg.tags`` extended attribute, comma-separated)."""
from __future__ import annotations

import os

ATTR = "user.xdg.tags"


def get_tags(path: str) -> list[str]:
    """Return the tags stored on path (empty list if none or unsupported)."""
    try:
        raw = os.getxattr(path, ATTR, follow_symlinks=False).decode(errors="replace")
    except (OSError, AttributeError):
        return []
    return [t.strip() for t in raw.split(",") if t.strip()]


def set_tags(path: str, tags: list[str]) -> None:
    """Write the tag set on path, sorted and de-duplicated; remove the attribute when empty."""
    tags = sorted({t.strip().replace(",", " ") for t in tags if t.strip()}, key=str.lower)
    if tags:
        os.setxattr(path, ATTR, ",".join(tags).encode(), follow_symlinks=False)
    else:
        try:
            os.removexattr(path, ATTR, follow_symlinks=False)
        except OSError:
            pass


def toggle_tag(paths: list[str], tag: str, on: bool) -> list[str]:
    """Add or remove a tag on each path; return the errors."""
    errors = []
    for p in paths:
        try:
            cur = get_tags(p)
            if on and tag not in cur:
                set_tags(p, cur + [tag])
            elif not on and tag in cur:
                set_tags(p, [t for t in cur if t != tag])
        except OSError as e:
            errors.append(f"{os.path.basename(p)} : {e.strerror or e}")
    return errors


def supported(path: str) -> bool:
    """Return True if the filesystem holding path supports extended attributes."""
    try:
        os.listxattr(path)
        return True
    except (OSError, AttributeError):
        return False
