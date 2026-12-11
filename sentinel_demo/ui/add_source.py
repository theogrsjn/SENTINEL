"""Fenêtre « Ajouter une source » : adresse (avec récents et exemples), vidéo du disque ou webcam."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout)


class AddSourceDialog(QDialog):
    def __init__(self, items: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ajouter une source")
        self.setMinimumWidth(620)
        self.url = ""
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        t = QLabel("Adresse du flux, chemin d'une vidéo ou numéro de webcam")
        t.setObjectName("h2")
        lay.addWidget(t)
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for label, u in items:
            self.combo.addItem(label, u)
        self.combo.setEditText("")
        self.combo.lineEdit().setPlaceholderText("http://…/video.mjpg  ·  rtsp://…  ·  0  (la liste contient les récents et exemples)")
        self.combo.lineEdit().returnPressed.connect(self._ok)
        lay.addWidget(self.combo)
        d = QLabel("MJPEG, RTSP, HTTP, fichier vidéo ou webcam (0, 1…). Seize sources au maximum.")
        d.setObjectName("muted")
        lay.addWidget(d)
        h = QHBoxLayout()
        bf = QPushButton("Ouvrir une vidéo…")
        bf.clicked.connect(self._file)
        bw = QPushButton("Webcam")
        bw.clicked.connect(lambda: self._done("0"))
        h.addWidget(bf)
        h.addWidget(bw)
        h.addStretch(1)
        bc = QPushButton("Annuler")
        bc.clicked.connect(self.reject)
        bo = QPushButton("▶  Lancer")
        bo.setObjectName("primary")
        bo.setDefault(True)
        bo.clicked.connect(self._ok)
        h.addWidget(bc)
        h.addWidget(bo)
        lay.addLayout(h)
        self.combo.setFocus()

    def _ok(self) -> None:
        txt = self.combo.currentText().strip()
        i = self.combo.findText(txt)
        self._done(self.combo.itemData(i) if i >= 0 and self.combo.itemData(i) else txt)

    def _file(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Ouvrir une vidéo", "",
                                           "Vidéos (*.mp4 *.avi *.mkv *.mov *.m4v *.webm *.ts);;Tous (*)")
        if p:
            self._done(p)

    def _done(self, url: str) -> None:
        if url:
            self.url = url
            self.accept()
