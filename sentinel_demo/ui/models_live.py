"""Bloc « Modèles en cours » : résumé des modèles chargés et historique de leurs mesures pendant la session."""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHeaderView, QLabel, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from .charts import LineChart

FENETRE = 600                      # points gardés (1 par seconde → 10 min)
ETAPES = [("inference", "Inférence"), ("post_traitement", "NMS"), ("tracking", "Suivi"),
          ("traitement_total", "Total")]
COURBES = {
    "lat": ("Latences des modèles (ms, p50)", [("inference", "Inférence"), ("tracking", "Suivi"),
                                                ("traitement_total", "Total")]),
    "fps": ("Débit (images/s)", [("ana", "Analysées"), ("src", "Reçues")]),
    "reid": ("Ré-identification", [("file", "Demandes en attente"), ("cat", "Véhicules au catalogue")]),
    "obj": ("Objets suivis", [("pers", "Personnes"), ("veh", "Véhicules")]),
}


class ModelsLivePanel(QWidget):
    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.resume = QLabel()
        self.resume.setWordWrap(True)
        self.resume.setObjectName("modelSummary")
        lay.addWidget(self.resume)

        self.courbe = QComboBox()
        self.courbe.setObjectName("compact")
        for k, (t, _) in COURBES.items():
            self.courbe.addItem(t, k)
        self.courbe.setToolTip("Mesure à afficher sur les 10 dernières minutes")
        lay.addWidget(self.courbe)
        self.t0 = None
        self.h = {k: deque(maxlen=FENETRE) for k in ("t", "inference", "tracking", "traitement_total", "post_traitement",
                                                     "ana", "src", "file", "cat", "pers", "veh")}
        self.plot = LineChart()
        lay.addWidget(self.plot)
        self.courbe.currentIndexChanged.connect(self._reset_curves)

        self.table = QTableWidget(len(ETAPES), 4)
        self.table.setObjectName("compactTable")
        self.table.setHorizontalHeaderLabels(["Étape (ms)", "p50", "p95", "moy."])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.horizontalHeader().setFixedHeight(24)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, 4):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        for i, (_, nom) in enumerate(ETAPES):
            self.table.setItem(i, 0, QTableWidgetItem(nom))
            for c in range(1, 4):
                self.table.setItem(i, c, QTableWidgetItem("—"))
        self.table.setFixedHeight(24 + 22 * len(ETAPES) + 4)
        self.table.setToolTip("Durées en millisecondes, source la plus lente. p50 = médiane, p95 = 95ᵉ centile.")
        lay.addWidget(self.table)
        lay.addStretch(1)
        self.rebuild()
        core.models_changed.connect(self.rebuild)

    def rebuild(self) -> None:
        c = self.core
        prec = c.detector.precision_label if c.detector else "?"
        reid = c.reid_model is not None and c.settings.reid_enabled
        ok, off = "#3fb950", "#8b949e"
        row = "<tr><td style='color:{0};padding-right:8px'>{1}</td><td>{2}</td></tr>"
        etat = f"<span style='color:{ok if reid else off}'>{'active' if reid else 'inactive'}</span>"
        if reid:
            etat += (f" <span style='color:{off}'>· {c.reid_device} · seuil {c.reid_threshold:.2f} · "
                     f"{len(c.gallery.ids)} au catalogue</span>")
        self.resume.setText(
            "<table cellspacing=0 cellpadding=1>"
            + row.format(off, "Détecteur", c.det_info.label)
            + row.format(off, "", f"<span style='color:{off}'>{prec} · {c.settings.imgsz or c.det_info.imgsz} px · "
                                  f"{c.device} · lots de {max(1, c.settings.batch_max)} max</span>")
            + row.format(off, "Suivi", c.tracker_label())
            + row.format(off, "Re-ID", etat)
            + row.format(off, "", self._etat_personnes(c, ok, off))
            + "</table>")

    @staticmethod
    def _etat_personnes(c, ok: str, off: str) -> str:
        if c.reid_person_model is None:
            return f"<span style='color:{off}'>personnes : pas de modèle dans le paquet</span>"
        actif = c.person_reid_active
        txt = f"<span style='color:{ok if actif else off}'>personnes {'actives' if actif else 'inactives'}</span>"
        if actif:
            txt += f" <span style='color:{off}'>· seuil {c.person_gallery.threshold:.2f} · {len(c.person_gallery.ids)} vues</span>"
        return txt

    def _reset_curves(self) -> None:
        self.plot.clear()
        self._draw()

    def update_metrics(self, data: dict) -> None:
        t = data["t"]
        if self.t0 is None:
            self.t0 = t
        srcs = data["sources"].values()
        h = self.h
        h["t"].append(t - self.t0)
        for k in ("inference", "tracking", "traitement_total", "post_traitement"):
            h[k].append(max((m["latences"].get(k, (0, 0))[0] or 0 for m in srcs), default=0))
        h["ana"].append(sum(m["fps_analyse"] for m in srcs))
        h["src"].append(sum(m["fps_source"] for m in srcs))
        h["file"].append(data.get("reid_file", 0))
        h["cat"].append(len(self.core.gallery.ids))
        h["pers"].append(sum(m["personnes"] for m in srcs))
        h["veh"].append(sum(m["vehicules"] for m in srcs))
        if not self.isVisible():
            return
        for i, (k, _) in enumerate(ETAPES):
            vals = [m["latences"].get(k, (None, None)) for m in srcs]
            p50 = max((v[0] for v in vals if v[0] is not None), default=None)
            p95 = max((v[1] for v in vals if v[1] is not None), default=None)
            hist = [x for x in h[k] if x]
            self.table.item(i, 1).setText(f"{p50:.1f}" if p50 is not None else "—")
            self.table.item(i, 2).setText(f"{p95:.1f}" if p95 is not None else "—")
            self.table.item(i, 3).setText(f"{sum(hist) / len(hist):.1f}" if hist else "—")
        self._draw()

    def _draw(self) -> None:
        if not self.h["t"]:
            return
        _, series = COURBES[self.courbe.currentData()]
        xs = list(self.h["t"])
        for k, nom in series:
            self.plot.set(k, nom, xs, list(self.h[k]))
