"""Page d'accueil de la zone vidéo (affichée tant qu'aucune source n'est ouverte)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)


class WelcomePage(QWidget):
    launch_url = Signal(str)
    open_file = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        card = QFrame()
        card.setObjectName("welcomeCard")
        card.setMaximumWidth(640)
        card.setMinimumWidth(420)
        row.addWidget(card, 3)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(32, 28, 32, 28)
        lay.setSpacing(10)
        t = QLabel("Ajoutez une source pour commencer")
        t.setObjectName("welcomeTitle")
        lay.addWidget(t)
        d = QLabel("Collez l'adresse d'un flux (MJPEG, RTSP, HTTP), choisissez une vidéo ou indiquez le numéro d'une "
                   "webcam. Personnes et véhicules sont détectés et suivis en direct.")
        d.setObjectName("muted")
        d.setWordWrap(True)
        lay.addWidget(d)

        h = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("http://…/video.mjpg  ·  rtsp://…  ·  0")
        self.edit.returnPressed.connect(self._go)
        b = QPushButton("Lancer")
        b.setObjectName("primary")
        b.clicked.connect(self._go)
        h.addWidget(self.edit, 1)
        h.addWidget(b)
        lay.addLayout(h)

        h = QHBoxLayout()
        bf = QPushButton("Ouvrir une vidéo…")
        bf.clicked.connect(self.open_file.emit)
        bw = QPushButton("Webcam")
        bw.setToolTip("Webcam n° 0")
        bw.clicked.connect(lambda: self.launch_url.emit("0"))
        h.addWidget(bf)
        h.addWidget(bw)
        h.addStretch(1)
        lay.addLayout(h)

        self.sub = QLabel("Récents et exemples")
        self.sub.setObjectName("h2")
        lay.addSpacing(8)
        lay.addWidget(self.sub)
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        lay.addLayout(self.grid)
        tip = QLabel("Astuce : les outils (sources, modèles, performances, historique…) sont des blocs. Glissez leur "
                     "titre pour les déplacer, rouvrez-les depuis le menu Outils.")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        lay.addSpacing(6)
        lay.addWidget(tip)

    def _go(self) -> None:
        u = self.edit.text().strip()
        if u:
            self.launch_url.emit(u)
            self.edit.clear()

    def set_items(self, items: list[tuple[str, str]]) -> None:
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, (label, url) in enumerate(items[:6]):
            b = QPushButton(label if len(label) < 60 else label[:57] + "…")
            b.setObjectName("chip")
            b.setToolTip(url)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, u=url: self.launch_url.emit(u))
            self.grid.addWidget(b, i // 2, i % 2)
        self.sub.setVisible(bool(items))

    def focus_edit(self) -> None:
        self.edit.setFocus()
