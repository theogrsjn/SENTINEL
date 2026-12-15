"""Thèmes (feuilles de style Qt) sombre et clair."""
from __future__ import annotations

PALETTES = {
    "sombre": {"bg": "#12151a", "panel": "#191d24", "panel2": "#20252e", "border": "#2b313c", "text": "#e6edf3",
               "muted": "#8b949e", "accent": "#2f81f7", "accent2": "#1f6feb", "ok": "#3fb950", "warn": "#d29922",
               "err": "#f85149", "sel": "#1f3b63", "input": "#0f1216"},
    "clair": {"bg": "#f3f5f8", "panel": "#ffffff", "panel2": "#eef1f5", "border": "#d0d7de", "text": "#1f2328",
              "muted": "#59636e", "accent": "#0969da", "accent2": "#0550ae", "ok": "#1a7f37", "warn": "#9a6700",
              "err": "#cf222e", "sel": "#cfe2ff", "input": "#ffffff"},
}


ACTIF = {"theme": "sombre"}           # thème appliqué (pour les éléments dessinés à la main)


def current(key: str) -> str:
    return PALETTES.get(ACTIF["theme"], PALETTES["sombre"])[key]


def stylesheet(theme: str) -> str:
    ACTIF["theme"] = theme if theme in PALETTES else "sombre"
    p = PALETTES.get(theme, PALETTES["sombre"])
    return f"""
* {{ font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial; font-size: 10pt; color: {p['text']}; }}
QMainWindow, QDialog {{ background: {p['bg']}; }}
QWidget#central, QWidget#page {{ background: {p['bg']}; }}
QDockWidget::title {{ background: {p['panel2']}; padding: 6px 10px; border-bottom: 1px solid {p['border']};
    font-weight: 600; color: {p['muted']}; }}
QToolBar {{ background: {p['panel']}; border: none; border-bottom: 1px solid {p['border']}; spacing: 6px; padding: 6px; }}
QStatusBar {{ background: {p['panel']}; border-top: 1px solid {p['border']}; color: {p['muted']}; }}
QStatusBar QLabel {{ color: {p['muted']}; padding: 0 8px; }}
QGroupBox {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 8px; margin-top: 14px; padding: 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {p['muted']}; font-weight: 600; }}
QFrame#card {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 10px; }}
QLabel#cardValue {{ font-size: 22pt; font-weight: 700; }}
QLabel#cardTitle {{ color: {p['muted']}; font-size: 8.5pt; }}
QLabel#muted {{ color: {p['muted']}; }}
QLabel#h1 {{ font-size: 14pt; font-weight: 700; }}
QLabel#h2 {{ font-size: 11pt; font-weight: 600; }}
QLabel#banner {{ background: {p['panel2']}; color: {p['muted']}; border-radius: 4px; padding: 2px 8px; }}
QPushButton, QToolButton {{ background: {p['panel2']}; border: 1px solid {p['border']}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {p['accent']}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {p['sel']}; }}
QPushButton:checked, QToolButton:checked {{ background: {p['sel']}; border-color: {p['accent']}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {p['muted']}; }}
QPushButton#primary, QToolButton#primary {{ background: {p['accent2']}; border-color: {p['accent']}; color: white; font-weight: 600; }}
QPushButton#primary:hover, QToolButton#primary:hover {{ background: {p['accent']}; }}
QPushButton#danger {{ background: transparent; border-color: {p['err']}; color: {p['err']}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit, QPlainTextEdit, QTextEdit {{
    background: {p['input']}; border: 1px solid {p['border']}; border-radius: 6px; padding: 5px 8px;
    selection-background-color: {p['accent2']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {p['accent']}; }}
QComboBox QAbstractItemView {{ background: {p['panel']}; border: 1px solid {p['border']}; selection-background-color: {p['sel']}; }}
QTabWidget::pane {{ border: 1px solid {p['border']}; border-radius: 6px; background: {p['panel']}; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 8px 16px; color: {p['muted']}; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {p['text']}; border-bottom: 2px solid {p['accent']}; }}
QTabBar::tab:hover {{ color: {p['text']}; }}
QTableView, QTableWidget, QListWidget, QTreeWidget {{ background: {p['panel']}; alternate-background-color: {p['panel2']};
    border: 1px solid {p['border']}; border-radius: 6px; gridline-color: {p['border']};
    selection-background-color: {p['sel']}; selection-color: {p['text']}; }}
QHeaderView::section {{ background: {p['panel2']}; border: none; border-bottom: 1px solid {p['border']};
    padding: 6px; color: {p['muted']}; font-weight: 600; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {p['border']}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {p['border']}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
QToolTip {{ background: {p['panel2']}; color: {p['text']}; border: 1px solid {p['border']}; padding: 6px; }}
QSplitter::handle {{ background: {p['border']}; }}
QProgressBar {{ background: {p['input']}; border: 1px solid {p['border']}; border-radius: 4px; text-align: center; }}
QProgressBar::chunk {{ background: {p['accent']}; border-radius: 4px; }}
QMenuBar {{ background: {p['panel']}; border-bottom: 1px solid {p['border']}; padding: 2px 6px; }}
QMenuBar::item {{ background: transparent; padding: 6px 12px; border-radius: 6px; color: {p['text']}; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {p['panel2']}; }}
QMenu {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 8px; padding: 6px; }}
QMenu::item {{ padding: 6px 28px 6px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {p['sel']}; }}
QMenu::item:disabled {{ color: {p['muted']}; }}
QMenu::separator {{ height: 1px; background: {p['border']}; margin: 5px 8px; }}
QMenu::section {{ color: {p['muted']}; font-weight: 600; padding: 6px 14px 2px 14px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 6px; }}
QMainWindow::separator {{ background: {p['bg']}; width: 6px; height: 6px; }}
QMainWindow::separator:hover {{ background: {p['accent2']}; }}
QDockWidget {{ color: {p['text']}; }}
QWidget#blockTitle {{ background: {p['panel']}; border: 1px solid {p['border']}; border-bottom: none;
    border-top-left-radius: 10px; border-top-right-radius: 10px; }}
QLabel#blockTitleText {{ font-weight: 600; color: {p['text']}; }}
QToolButton#blockBtn {{ background: transparent; border: none; border-radius: 5px; padding: 2px 7px; color: {p['muted']}; }}
QToolButton#blockBtn:hover {{ background: {p['panel2']}; color: {p['text']}; }}
QWidget#blockBody {{ background: {p['panel']}; border: 1px solid {p['border']}; border-top: 1px solid {p['border']};
    border-bottom-left-radius: 10px; border-bottom-right-radius: 10px; }}
QWidget#blockBody QTableView, QWidget#blockBody QTableWidget, QWidget#blockBody QListWidget {{ background: {p['bg']}; }}
QListWidget#sourceList::item {{ border-bottom: 1px solid {p['border']}; }}
QListWidget#sourceList::item:selected {{ background: {p['sel']}; }}
QLabel#rowTitle {{ font-weight: 600; }}
QLabel#modelSummary {{ background: {p['bg']}; border: 1px solid {p['border']}; border-radius: 8px; }}
QLabel#cardValueSmall {{ font-size: 14pt; font-weight: 700; }}
QFrame#welcomeCard {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 16px; }}
QLabel#welcomeTitle {{ font-size: 17pt; font-weight: 700; }}
QPushButton#chip {{ text-align: left; background: {p['bg']}; border-radius: 8px; padding: 8px 12px; }}
QPushButton#chip:hover {{ border-color: {p['accent']}; background: {p['panel2']}; }}
QStackedWidget#central {{ background: {p['bg']}; }}
QLabel#optTitle {{ color: {p['muted']}; font-size: 8.5pt; font-weight: 700; }}
QLabel#optWarn {{ color: {p['warn']}; background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 8px;
    padding: 6px 10px; font-size: 9pt; }}
QPushButton#devBtn {{ text-align: left; padding: 10px 14px; border-radius: 10px; background: {p['panel']};
    border: 1px solid {p['border']}; font-size: 9.5pt; }}
QPushButton#devBtn:hover {{ border-color: {p['accent']}; }}
QPushButton#devBtn:checked {{ background: {p['sel']}; border: 2px solid {p['accent']}; font-weight: 600; }}
QPushButton#devBtn:disabled {{ color: {p['muted']}; background: {p['bg']}; }}
QPushButton#profBtn {{ text-align: left; padding: 8px 12px; border-radius: 10px; background: {p['panel']};
    border: 1px solid {p['border']}; font-size: 9pt; }}
QPushButton#profBtn:hover {{ border-color: {p['accent']}; }}
QPushButton#profBtn:checked {{ background: {p['sel']}; border: 2px solid {p['accent']}; }}
QToolButton#advToggle {{ background: transparent; border: none; color: {p['muted']}; font-weight: 600;
    padding: 2px 0; }}
QToolButton#advToggle:hover {{ color: {p['text']}; }}
QFrame#advPanel {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 10px; }}
QLabel#optSummary {{ color: {p['text']}; background: {p['bg']}; border-left: 3px solid {p['accent']};
    padding: 6px 10px; font-size: 9pt; }}
QFrame#playbar {{ background: {p['panel']}; border-top: 1px solid {p['border']}; }}
QFrame#infobar {{ background: {p['panel']}; border-bottom: 1px solid {p['border']}; }}
QLabel#infoName {{ font-weight: 700; }}
QLabel#infoState {{ font-size: 9pt; font-weight: 600; padding-left: 4px; }}
QLabel#infoChip {{ font-size: 9pt; }}
QLabel#infoSep {{ color: {p['border']}; padding: 0 2px; }}
QFrame#vsep {{ background: {p['border']}; }}
QPushButton#bigPause {{ background: #da3633; border: 1px solid #f85149; border-radius: 8px; color: white;
    font-weight: 700; font-size: 10pt; padding: 6px 16px; min-width: 96px; }}
QPushButton#bigPause:hover {{ background: #f85149; }}
QPushButton#bigPause:pressed {{ background: #b62324; }}
QPushButton#bigPause[active="true"] {{ background: #238636; border-color: #3fb950; }}
QPushButton#bigPause[active="true"]:hover {{ background: #2ea043; }}
QPushButton#bigPause:disabled {{ background: {p['panel2']}; border-color: {p['border']}; color: {p['muted']}; }}
QToolButton#playBtn {{ background: transparent; border: 1px solid transparent; border-radius: 16px; padding: 6px; }}
QToolButton#playBtn:hover {{ background: {p['panel2']}; border-color: {p['border']}; }}
QToolButton#playBtn:pressed {{ background: {p['sel']}; }}
QToolButton#playToggle {{ background: transparent; border: 1px solid {p['border']}; border-radius: 13px;
    padding: 4px 10px; color: {p['muted']}; font-size: 9pt; }}
QToolButton#playToggle:checked {{ background: {p['sel']}; border-color: {p['accent']}; color: {p['text']}; }}
QToolButton#playToggle:hover {{ border-color: {p['accent']}; }}
QFrame#sheetHeader {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 10px; }}
QLabel#sheetTitle {{ font-size: 15pt; font-weight: 700; }}
QLabel#sheetStatus {{ font-size: 10pt; font-weight: 600; padding: 4px 10px; border-radius: 12px; }}
QLabel#sheetPhoto {{ background: {p['bg']}; border: 1px solid {p['border']}; border-radius: 8px; }}
QLabel#clipView {{ background: #0b0d10; border-radius: 8px; }}
QToolButton#playMain {{ background: {p['accent2']}; border: 1px solid {p['accent']}; border-radius: 17px; padding: 8px; }}
QToolButton#playMain:hover {{ background: {p['accent']}; }}
QToolButton#playMain:disabled {{ background: {p['panel2']}; border-color: {p['border']}; }}
QPushButton#liveBtn {{ background: {p['panel2']}; border: 1px solid {p['border']}; border-radius: 13px; padding: 4px 12px;
    font-size: 9pt; font-weight: 600; color: {p['muted']}; }}
QPushButton#liveBtn[live="true"] {{ color: {p['err']}; border-color: {p['err']}; background: transparent; }}
QPushButton#liveBtn:hover {{ border-color: {p['accent']}; color: {p['text']}; }}
QLabel#playTime {{ color: {p['muted']}; font-size: 9pt; font-family: "Consolas", "Segoe UI"; }}
QSlider#playSlider::groove:horizontal {{ height: 4px; background: {p['panel2']}; border-radius: 2px; }}
QSlider#playSlider::sub-page:horizontal {{ background: {p['accent']}; border-radius: 2px; }}
QSlider#playSlider::handle:horizontal {{ background: white; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider#playSlider::handle:horizontal:hover {{ background: {p['accent']}; border: 2px solid white; }}
QSlider#playSlider::handle:horizontal:disabled {{ background: {p['border']}; }}
QPushButton#small {{ padding: 3px 10px; font-size: 9pt; }}
QScrollArea#blockScroll, QScrollArea#blockScroll > QWidget > QWidget {{ background: transparent; }}
QFrame#sourceRow {{ background: {p['bg']}; border: 1px solid {p['border']}; border-radius: 8px; }}
QFrame#sourceRow:hover {{ border-color: {p['accent']}; }}
QFrame#sourceRow[selected="true"] {{ background: {p['sel']}; border-color: {p['accent']}; }}
QLabel#rowState {{ font-size: 8.5pt; font-weight: 600; border-radius: 9px; padding: 1px 9px; }}
QLabel#rowInfo {{ color: {p['muted']}; font-size: 8.5pt; }}
QToolButton#rowBtn, QToolButton#rowBtnDanger {{ background: transparent; border: none; border-radius: 14px; padding: 0; }}
QToolButton#rowBtn:hover {{ background: {p['panel2']}; }}
QToolButton#rowBtn:pressed {{ background: {p['border']}; }}
QToolButton#rowBtnDanger:hover {{ background: rgba(248, 81, 73, 46); }}
QToolButton#rowBtnDanger:pressed {{ background: rgba(248, 81, 73, 82); }}
QFrame#mini {{ background: {p['bg']}; border: 1px solid {p['border']}; border-radius: 7px; }}
QLabel#miniTitle {{ color: {p['muted']}; font-size: 7.5pt; }}
QLabel#miniValue {{ font-size: 11pt; font-weight: 700; }}
QComboBox#compact {{ padding: 3px 8px; font-size: 9pt; }}
QLabel#modelSummary {{ font-size: 9pt; padding: 5px 8px; }}
QTableWidget#compactTable {{ font-size: 9pt; }}
QTableWidget#compactTable QHeaderView::section {{ padding: 2px 6px; font-size: 8.5pt; }}
QPushButton#segFirst, QPushButton#segMid, QPushButton#segLast {{ padding: 4px 10px; font-size: 9pt; border-radius: 0;
    background: {p['bg']}; }}
QPushButton#segFirst {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QPushButton#segLast {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton#segMid {{ border-left: none; border-right: none; }}
QPushButton#segFirst:checked, QPushButton#segMid:checked, QPushButton#segLast:checked {{ background: {p['sel']};
    border-color: {p['accent']}; color: {p['text']}; }}
QListWidget#liveList {{ background: {p['bg']}; font-size: 9pt; }}
QToolButton#statusBtn {{ background: transparent; border: none; padding: 0 8px; color: {p['muted']}; }}
QToolButton#statusBtn[alert="true"] {{ color: {p['warn']}; font-weight: 600; }}
"""


def color(theme: str, key: str) -> str:
    return PALETTES.get(theme, PALETTES["sombre"])[key]
