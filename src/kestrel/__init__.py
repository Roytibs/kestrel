"""Kestrel: a fast PySide6 (Qt) file manager for Linux.

Re-exports the ``main`` entry point and the application version as ``__version__``.
"""
from . import qtcache

_copy = qtcache.preload()   # from an AppImage: Qt from a copy outside it, before PySide6 loads
if _copy and qtcache.package_copy(_copy):
    __path__.insert(0, qtcache.package_copy(_copy))   # the other modules from the copy too
from .app import main, APP_VERSION as __version__  # noqa: E402
