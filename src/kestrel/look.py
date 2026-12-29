"""Kestrel — look and feel: the stylesheet and the theme switch.

The palette, icons, thumbnails, smooth scrolling and item delegates live in palette.py,
icons.py, thumbs.py, scrolling.py and delegates.py. Their names are re-exported here, so
``look.X`` keeps working in the other modules and the tests."""
from __future__ import annotations

from .palette import (  # noqa: F401
    DARK, LIGHT, T)
from .icons import (  # noqa: F401
    _file_icon_now, _file_svg, _FIXED, _fixed_ui_icon, _FOLDER, _FONT, _GLYPH, _grad,
    _ICON_DIR, _ICONS, _LIVE_KEYS, _PAGE, _SPECIAL, _ThemedEngine, _W, _write_svg, _ws, _WS,
    COLOR, color_icon, EXT_CAT, ext_of, FILE_COLORS, file_icon, icon_for, IMAGE_EXTS,
    init_special_dirs, LINE, radio_svg, special_name, svg_path, switch_svg, trash_full,
    trash_icon, ui_icon)
from .thumbs import (  # noqa: F401
    _Job, _scaled, _SCALED, _uri_md5, draw_preview, PREVIEW_EXTS, PREVIEWS, services,
    SERVICES, StatsService, thumb_dirs, ThumbService, VIDEO_EXTS)
from .scrolling import (  # noqa: F401
    SCROLL, SCROLL_ANIMS, SCROLL_DEBUG, SCROLL_SPEEDS, smooth, SmoothScroller)
from .delegates import (  # noqa: F401
    _ITEM_CACHE, _rounded, ActionDelegate, cached_item_paint, clear_item_cache, draw_name,
    GridDelegate, ListDelegate, NameDelegate, SidebarDelegate)


def set_palette(dark: bool):
    """Switch the global theme palette T to dark or light and drop cached icons."""
    T.clear()
    T.update(DARK if dark else LIGHT)
    _ITEM_CACHE.clear()
    _SCALED.clear()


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
    #chooserFoot {{ background: {t['side']}; border-top: 1px solid {t['border']}; }}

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
    QLabel#dimLabel {{ color: {t['dim']}; }}
    QLabel#dangerLabel {{ color: {t['danger']}; }}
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
    QPushButton:disabled {{ color: {t['dim']}; border-color: {t['border']}; }}
    QPushButton:default:disabled {{ background: {t['chip']}; color: {t['dim']}; border-color: {t['border']}; }}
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
