"""Kestrel: a fast PySide6 (Qt) file manager for Linux.

Re-exports the ``main`` entry point and the application version as ``__version__``.
"""
from .app import main, APP_VERSION as __version__
