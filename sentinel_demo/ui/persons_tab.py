"""Blocs « Personnes » et « Véhicules » : chiffres clés, carte de densité (réinitialisable), liste compacte des derniers vus.

Personnes : seulement comptées (aucune ré-identification), vignettes non floutées (vidéos déjà anonymisées).
"""
from __future__ import annotations

import cv2
import numpy as np
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSplitter,
                               QVBoxLayout, QWidget)

from ..utils.qt import to_qimage
from .live_panel import FeedList
from .widgets import MiniStat, duree


class HeatView(QWidget):
    """Affiche la carte de densité en gardant les proportions, sans jamais forcer la taille du bloc."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pm: QPixmap | None = None
        self.text = "En attente d'images…"
        self.setMinimumSize(200, 120)

    def set_pixmap(self, pm: QPixmap | None, text: str = "") -> None:
        self.pm, self.text = pm, text
        self.update()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#0b0d10"))
        if self.pm is None or self.pm.isNull():
            p.setPen(QColor("#5c6370"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text)
            return
        s = min(self.width() / self.pm.width(), self.height() / self.pm.height())
        w, h = self.pm.width() * s, self.pm.height() * s
        p.drawPixmap(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), self.pm, QRectF(self.pm.rect()))


class PopulationTab(QWidget):
    passage_clicked = Signal(str)
    person_clicked = Signal(dict)
    vehicle_clicked = Signal(dict)

    def __init__(self, core, kind: str = "pers", parent=None):
        super().__init__(parent)
        self.core, self.kind = core, kind
        veh = kind == "veh"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        haut = QHBoxLayout()
        self.source = QComboBox()
        self.source.setObjectName("compact")
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(12)
        self.source.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.source.currentIndexChanged.connect(self._source_changed)
        haut.addWidget(self.source)
        note = QLabel(("Ré-identification par l'apparence, sans lecture de plaque." if veh else
                       "Pas de ré-identification des personnes.")
                      + " Fiche et mise en relief : cliquez sur l'objet dans la vidéo, ou double-cliquez dans la "
                        "liste ci-dessous.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        haut.addStretch(1)
        lay.addLayout(haut)
        lay.addWidget(note)

        g = QGridLayout()
        g.setSpacing(4)
        self.c_pres = MiniStat("Présents" if veh else "Présentes", tooltip="Présents maintenant")
        self.c_tot = MiniStat("Passages", tooltip="Passages depuis le lancement de la source")
        self.c_duree = MiniStat("Durée moy.", tooltip="Durée moyenne de présence")
        self.c_lignes = MiniStat("Lignes", tooltip="Franchissements des lignes de comptage")
        cartes = [self.c_pres, self.c_tot, self.c_duree, self.c_lignes]
        if veh:
            self.c_deja = MiniStat("Déjà vus", tooltip="Véhicules reconnus par la ré-identification (liste ci-contre)")
            cartes.append(self.c_deja)
        for i, c in enumerate(cartes):
            g.addWidget(c, i // 3, i % 3)
        lay.addLayout(g)

        sp = QSplitter(Qt.Orientation.Vertical)          # carte au-dessus, liste en dessous (colonne)
        gauche = QWidget()
        gl = QVBoxLayout(gauche)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(3)
        h = QHBoxLayout()
        t = QLabel("Carte de densité")
        t.setToolTip("Passages des véhicules" if veh else "Position des pieds des personnes")
        t.setObjectName("rowTitle")
        t.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.b_reset = QPushButton("Réinitialiser")
        self.b_reset.setObjectName("small")
        self.b_reset.setToolTip("Remettre la carte de densité de cette source à zéro")
        self.b_reset.clicked.connect(self._reset_heat)
        h.addWidget(t, 1)
        h.addWidget(self.b_reset)
        gl.addLayout(h)
        self.heat = HeatView()
        gl.addWidget(self.heat, 1)
        sp.addWidget(gauche)
        self.feed = FeedList(kind, "Derniers véhicules" if veh else "Dernières personnes")
        self.feed.expand.connect(lambda _k: self.feed.set_large(not self.feed.large))
        self.feed.passage_clicked.connect(self.passage_clicked.emit)
        self.feed.person_clicked.connect(self.person_clicked.emit)
        self.feed.vehicle_clicked.connect(self.vehicle_clicked.emit)
        sp.addWidget(self.feed)
        sp.setStretchFactor(0, 2)
        sp.setStretchFactor(1, 3)
        lay.addWidget(sp, 1)
        if veh:
            core.vehicle_opened.connect(self.feed.add)
            core.vehicle_closed.connect(self.feed.add)
        else:
            core.person_photo.connect(self.feed.add)
        self._n = 0

    # ------------------------------------------------------------------ API
    def set_sources(self, sources: dict[int, str]) -> None:
        cur = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        self.source.addItem("Toutes les sources", None)
        for sid, nom in sources.items():
            self.source.addItem(nom, sid)
        i = self.source.findData(cur)
        self.source.setCurrentIndex(max(i, 0) if cur is not None else (1 if len(sources) == 1 else 0))
        self.source.blockSignals(False)
        self._source_changed()

    def update_metrics(self, data: dict) -> None:
        if not self.isVisible():                       # bloc masqué : ni compteurs ni carte de densité
            return
        sid = self.source.currentData()
        ms = [m for s, m in data["sources"].items() if sid is None or s == sid]
        i = 1 if self.kind == "veh" else 0
        cle = "vehicules" if self.kind == "veh" else "personnes"
        self.c_pres.set(sum(m[cle] for m in ms) if ms else "—")
        self.c_tot.set(sum(m["uniques"][i] for m in ms) if ms else "—")
        durees = [m.get(f"duree_moy_{cle}", 0) for m in ms if m.get(f"duree_moy_{cle}")]
        self.c_duree.set(duree(sum(durees) / len(durees)) if durees else "—")
        self.c_lignes.set(sum(c["A→B"][i] + c["B→A"][i] for m in ms for c in m["lignes"].values()) if ms else "—")
        if self.kind == "veh":
            self.c_deja.set(self.feed.count_where("deja_vu"))
        self.feed.retry_thumbs()
        self._n += 1
        if self._n % 3 == 0 and self.isVisible():
            self._draw_heat()

    # ------------------------------------------------------------------ interne
    def _source_changed(self) -> None:
        sid = self.source.currentData()
        nom = self.source.currentText() if sid is not None else None
        self.feed.set_filter(nom)
        self.b_reset.setEnabled(sid is not None)
        self._draw_heat()

    def _reset_heat(self) -> None:
        sid = self.source.currentData()
        if sid is not None:
            self.core.reset_heatmap(sid, self.kind)
            self._draw_heat()

    def _draw_heat(self) -> None:
        sid = self.source.currentData()
        if sid is None:
            self.heat.set_pixmap(None, "Choisissez une source pour voir sa carte de densité")
            return
        h = self.core.heatmap(sid, self.kind)
        fond = self.core.latest_frame(sid)
        if h is None or fond is None:
            self.heat.set_pixmap(None, "En attente d'images…")
            return
        if fond.shape[1] > 640:                       # affichée en petit : inutile de la calculer en pleine résolution
            fond = cv2.resize(fond, (640, int(fond.shape[0] * 640 / fond.shape[1])), interpolation=cv2.INTER_AREA)
        H, W = fond.shape[:2]
        n = np.log1p(h) / np.log1p(h.max()) if h.max() > 0 else h
        n = cv2.GaussianBlur(cv2.resize(n, (W, H), interpolation=cv2.INTER_LINEAR), (0, 0), max(W, H) / 80)
        n = np.clip(n / max(float(n.max()), 1e-6), 0, 1)
        col = cv2.applyColorMap((n * 255).astype(np.uint8), cv2.COLORMAP_JET)
        alpha = (n * 0.6)[..., None]
        img = (fond * (1 - alpha) + col * alpha).astype(np.uint8)
        self.heat.set_pixmap(QPixmap.fromImage(to_qimage(img)))


class PersonsTab(PopulationTab):
    def __init__(self, core, parent=None):
        super().__init__(core, "pers", parent)


class VehiclesTab(PopulationTab):
    def __init__(self, core, parent=None):
        super().__init__(core, "veh", parent)
