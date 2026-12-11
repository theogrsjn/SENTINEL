"""Blocs d'interface : panneaux déplaçables (colonnes gauche / droite / bas, onglets, fenêtres flottantes)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QFrame, QHBoxLayout, QLabel, QScrollArea, QToolButton, QVBoxLayout, QWidget

ZONES = {"gauche": Qt.DockWidgetArea.LeftDockWidgetArea, "droite": Qt.DockWidgetArea.RightDockWidgetArea,
         "bas": Qt.DockWidgetArea.BottomDockWidgetArea, "haut": Qt.DockWidgetArea.TopDockWidgetArea}


class _TitleBar(QWidget):
    """Barre de titre d'un bloc : titre, détacher / rattacher, fermer. Glisser la barre pour déplacer le bloc."""

    def __init__(self, dock: "Block"):
        super().__init__(dock)
        self.dock = dock
        self.setObjectName("blockTitle")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 6, 6)
        lay.setSpacing(2)
        self.label = QLabel(dock.windowTitle())
        self.label.setObjectName("blockTitleText")
        lay.addWidget(self.label, 1)
        self.b_float = QToolButton()
        self.b_float.setObjectName("blockBtn")
        self.b_float.setText("⧉")
        self.b_float.setToolTip("Détacher le bloc dans sa propre fenêtre / le rattacher")
        self.b_float.clicked.connect(lambda: dock.setFloating(not dock.isFloating()))
        self.b_close = QToolButton()
        self.b_close.setObjectName("blockBtn")
        self.b_close.setText("✕")
        self.b_close.setToolTip("Masquer le bloc (le rouvrir depuis le menu Outils)")
        self.b_close.clicked.connect(dock.close)
        lay.addWidget(self.b_float)
        lay.addWidget(self.b_close)
        dock.windowTitleChanged.connect(self.label.setText)
        dock.featuresChanged.connect(self._features)

    def _features(self, f) -> None:
        self.b_float.setVisible(bool(f & QDockWidget.DockWidgetFeature.DockWidgetFloatable))


class Block(QDockWidget):
    """Un outil de l'interface. `zone` = emplacement par défaut, `visible` = affiché dans la vue de base."""

    ALL = (QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable
           | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
    LOCKED = QDockWidget.DockWidgetFeature.DockWidgetClosable

    def __init__(self, key: str, title: str, widget: QWidget, zone: str, visible: bool, parent=None,
                 shortcut: str = "", tip: str = "", min_w: int = 260, scroll: bool = True):
        super().__init__(title, parent)
        self.key, self.base_title, self.zone, self.default_visible = key, title, zone, visible
        self.setObjectName(f"bloc_{key}")
        self.setFeatures(self.ALL)
        self.setMinimumWidth(min_w)
        body = QWidget()
        body.setObjectName("blockBody")
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        if scroll:                       # contenu plus haut que le bloc : barre de défilement au lieu d'un écrasement
            sa = QScrollArea()
            sa.setObjectName("blockScroll")
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.Shape.NoFrame)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            sa.setWidget(widget)
            sa.setMinimumWidth(0)
            lay.addWidget(sa)
        else:
            lay.addWidget(widget)
        self.setWidget(body)
        self.content = widget
        self.setTitleBarWidget(_TitleBar(self))
        a = self.toggleViewAction()
        a.setText(title)
        if shortcut:
            a.setShortcut(shortcut)
        a.setStatusTip(tip or title)
        a.setToolTip(tip or title)
        a.triggered.connect(lambda on: on and self.reveal())

    def reveal(self) -> None:
        """Affiche le bloc et le met au premier plan s'il est en onglet avec d'autres."""
        self.show()
        self.raise_()
        self.content.setFocus()

    def fit_height(self, h: int) -> None:
        """Le bloc prend exactement la hauteur de son contenu (bloc Sources)."""
        t = self.titleBarWidget()
        th = t.sizeHint().height() if t is not None else 30
        self.setMinimumHeight(h + th + 2)
        self.setMaximumHeight(h + th + 2)

    def lock(self, on: bool) -> None:
        self.setFeatures(self.LOCKED if on else self.ALL)

    def set_badge(self, n: int) -> None:
        self.setWindowTitle(f"{self.base_title} ({n})" if n else self.base_title)
