"""Bloc « Zones et lignes » : pour une source, aperçu en direct des zones et lignes placées avec leurs compteurs,
tableau des décomptes (maintenant, passages / entrées, par sens, par classe, durée moyenne, dernier passage),
courbe des passages par minute, remise à zéro, export CSV et accès à l'éditeur."""
from __future__ import annotations

import csv
import time
from collections import defaultdict

import cv2
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..analytics import render
from ..analytics.zones import ZONE_INFOS
from ..utils.qt import to_qimage
from .charts import LineChart
from .persons_tab import HeatView
from .widgets import MiniStat, duree

COLONNES = ["Élément", "Type", "Maintenant", "Passages", "A→B", "B→A", "Personnes", "Véhicules", "Durée moy.",
            "Dernier"]
FENETRE_MIN = 30          # courbe : passages par minute sur les 30 dernières minutes


def _il_y_a(t: float | None) -> str:
    if not t:
        return "—"
    d = max(0, time.time() - t)
    if d < 60:
        return f"il y a {d:.0f} s"
    if d < 3600:
        return f"il y a {d // 60:.0f} min"
    return time.strftime("%H:%M", time.localtime(t))


class Apercu(HeatView):
    clicked = Signal()

    def mouseDoubleClickEvent(self, _e) -> None:
        self.clicked.emit()


class ZonesTab(QWidget):
    edit_requested = Signal(int)

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        self._n = 0
        self._lignes: list[tuple[str, str]] = []           # (« ligne » | « zone », nom) de chaque ligne du tableau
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
        haut.addWidget(self.source, 1)
        self.b_edit = QPushButton("Modifier…")
        self.b_edit.setObjectName("small")
        self.b_edit.setToolTip("Ouvrir l'éditeur des zones et lignes de cette source")
        self.b_edit.clicked.connect(self._edit)
        self.b_reset = QPushButton("Remise à zéro")
        self.b_reset.setObjectName("small")
        self.b_reset.setToolTip("Remettre à zéro les compteurs des lignes et zones de cette source")
        self.b_reset.clicked.connect(self._reset)
        self.b_csv = QPushButton("Exporter")
        self.b_csv.setObjectName("small")
        self.b_csv.setToolTip("Exporter tous les passages horodatés (CSV)")
        self.b_csv.clicked.connect(self._export)
        for b in (self.b_edit, self.b_reset, self.b_csv):
            haut.addWidget(b)
        lay.addLayout(haut)

        g = QGridLayout()
        g.setSpacing(4)
        self.c_lignes = MiniStat("Lignes", tooltip="Lignes de comptage actives")
        self.c_zones = MiniStat("Zones", tooltip="Zones actives")
        self.c_pass = MiniStat("Passages", tooltip="Franchissements de toutes les lignes")
        self.c_entrees = MiniStat("Entrées", tooltip="Entrées dans toutes les zones")
        self.c_ici = MiniStat("En zone", tooltip="Personnes et véhicules dans une zone maintenant")
        for i, c in enumerate((self.c_lignes, self.c_zones, self.c_pass, self.c_entrees, self.c_ici)):
            g.addWidget(c, 0, i)
        lay.addLayout(g)

        sp = QSplitter(Qt.Orientation.Vertical)
        self.apercu = Apercu()
        self.apercu.setToolTip("Double-clic : modifier les zones et lignes")
        self.apercu.clicked.connect(self._edit)
        sp.addWidget(self.apercu)

        self.table = QTableWidget(0, len(COLONNES))
        self.table.setObjectName("compactTable")
        self.table.setHorizontalHeaderLabels(COLONNES)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(lambda: self._courbe())
        self.table.doubleClicked.connect(lambda _i: self._edit())
        sp.addWidget(self.table)

        bas = QWidget()
        bl = QVBoxLayout(bas)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(2)
        self.t_courbe = QLabel()
        self.t_courbe.setObjectName("rowTitle")
        bl.addWidget(self.t_courbe)
        self.courbe = LineChart(min_h=110, max_h=220)
        bl.addWidget(self.courbe, 1)
        sp.addWidget(bas)
        sp.setStretchFactor(0, 3)
        sp.setStretchFactor(1, 2)
        sp.setStretchFactor(2, 2)
        lay.addWidget(sp, 1)
        self._vide("Aucune source ouverte")

    # ------------------------------------------------------------------ API
    def set_sources(self, sources: dict[int, str]) -> None:
        cur = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        for sid, nom in sources.items():
            self.source.addItem(nom, sid)
        i = self.source.findData(cur)
        self.source.setCurrentIndex(i if i >= 0 else 0)
        self.source.blockSignals(False)
        self._source_changed()

    def update_metrics(self, data: dict) -> None:
        if not self.isVisible():
            return
        self._n += 1
        sid = self.source.currentData()
        m = data["sources"].get(sid) if sid is not None else None
        if m is None:
            self._vide("Aucune source ouverte" if sid is None else "En attente de la source…")
            return
        self._remplir(sid, m)
        if self._n % 2 == 0:
            self._dessiner(sid)
        if self._n % 5 == 0:
            self._courbe()

    # ------------------------------------------------------------------ interne
    def _vide(self, txt: str) -> None:
        for c in (self.c_lignes, self.c_zones, self.c_pass, self.c_entrees, self.c_ici):
            c.set("—")
        self.table.setRowCount(0)
        self._lignes = []
        self.apercu.set_pixmap(None, txt)
        self.courbe.clear()
        self.t_courbe.setText("Passages par minute")
        for b in (self.b_edit, self.b_reset, self.b_csv):
            b.setEnabled(False)

    def _source_changed(self) -> None:
        sid = self.source.currentData()
        for b in (self.b_edit, self.b_reset, self.b_csv):
            b.setEnabled(sid is not None)
        self.table.setRowCount(0)
        self._lignes = []
        self.courbe.clear()
        if sid is None:
            self._vide("Aucune source ouverte")
        else:
            self._dessiner(sid)

    def _remplir(self, sid: int, m: dict) -> None:
        zones = self.core.get_zones(sid)
        lignes_c, zones_c = m.get("lignes", {}), m.get("zones", {})
        journal = self.core.journal_passages(sid)
        dernier: dict[tuple[str, str], float] = {}
        for w, typ, nom, _s, _c in journal:
            dernier[(typ, nom)] = w

        lignes = [l for l in zones.lines]
        zs = [z for z in zones.zones if z.kind != "roi"]
        self.c_lignes.set(sum(1 for l in lignes if l.active))
        self.c_zones.set(sum(1 for z in zs if z.active))
        self.c_pass.set(sum(sum(v) for c in lignes_c.values() for v in c.values()))
        self.c_entrees.set(sum(sum(c.get("entrees", [0, 0])) for c in zones_c.values()))
        self.c_ici.set(sum(sum(c.get("ici", [0, 0])) for c in zones_c.values()))

        rangs = []
        for l in lignes:
            c = lignes_c.get(l.name, {"A→B": [0, 0], "B→A": [0, 0]})
            ab, ba = c.get("A→B", [0, 0]), c.get("B→A", [0, 0])
            rangs.append((("ligne", l.name), [
                l.name + ("" if l.active else "  (désactivée)"), "Ligne", "—", str(sum(ab) + sum(ba)),
                str(sum(ab)) if l.sens != "BA" else "—", str(sum(ba)) if l.sens != "AB" else "—",
                str(ab[0] + ba[0]), str(ab[1] + ba[1]), "—", _il_y_a(dernier.get(("ligne", l.name)))]))
        for z in zs:
            c = zones_c.get(z.name, {})
            ici, ent = c.get("ici", [0, 0]), c.get("entrees", [0, 0])
            sorties, dur = sum(c.get("sorties", [0, 0])), sum(c.get("duree", [0.0, 0.0]))
            nom_type = ZONE_INFOS.get(z.kind, (z.kind,))[0]
            maintenant = str(sum(ici))
            if z.kind == "affluence":
                maintenant = f"{ici[0]} / {int(z.seuil)}"
            pic = c.get("pic", [0, 0])
            rangs.append((("zone", z.name), [
                z.name + ("" if z.active else "  (désactivée)"), nom_type, maintenant, str(sum(ent)), "—", "—",
                str(ent[0]), str(ent[1]), duree(dur / sorties) if sorties else "—",
                _il_y_a(dernier.get(("zone", z.name))) + (f" · pic {sum(pic)}" if sum(pic) else "")]))
        cles = [k for k, _ in rangs]
        if cles != self._lignes:                       # structure changée : on reconstruit en gardant la sélection
            sel = self._sel()
            self.table.blockSignals(True)
            self.table.setRowCount(len(rangs))
            self._lignes = cles
            self.table.blockSignals(False)
            if sel in cles:
                self.table.selectRow(cles.index(sel))
        for r, (_k, vals) in enumerate(rangs):
            for col, v in enumerate(vals):
                it = self.table.item(r, col)
                if it is None:
                    it = QTableWidgetItem(v)
                    if col >= 2:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.table.setItem(r, col, it)
                elif it.text() != v:
                    it.setText(v)
        if not rangs:
            self.t_courbe.setText("Aucune ligne ni zone : « Modifier… » pour en placer")

    def _sel(self) -> tuple[str, str] | None:
        r = self.table.currentRow()
        return self._lignes[r] if 0 <= r < len(self._lignes) and self.table.selectedItems() else None

    def _dessiner(self, sid: int) -> None:
        frame = self.core.latest_frame(sid)
        rt = self.core.sources.get(sid)
        if frame is None or rt is None:
            self.apercu.set_pixmap(None, "En attente d'images…")
            return
        if frame.shape[1] > 960:
            f = 960 / frame.shape[1]
            frame = cv2.resize(frame, (960, int(frame.shape[0] * f)), interpolation=cv2.INTER_AREA)
            items = [{**it, "box": tuple(float(v) * f for v in it["box"]), "trail": []} for it in rt.last_overlay]
        else:
            frame = frame.copy()
            items = [{**it, "trail": []} for it in rt.last_overlay]
        img = render.draw(frame, items, rt.zones, self.core.settings, None, rt.manager.compteurs())
        self.apercu.set_pixmap(QPixmap.fromImage(to_qimage(img)))

    def _courbe(self) -> None:
        sid = self.source.currentData()
        if sid is None:
            return
        sel = self._sel()
        maintenant = time.time()
        debut = (int(maintenant // 60) - FENETRE_MIN + 1) * 60
        compte: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0] * FENETRE_MIN)
        for w, typ, nom, _s, _c in self.core.journal_passages(sid):
            if w >= debut and (sel is None or sel == (typ, nom)):
                k = min(FENETRE_MIN - 1, int((w - debut) // 60))
                compte[(typ, nom)][k] += 1
        cles = [sel] if sel else [k for k in self._lignes][:6]
        xs = [debut + 60 * k for k in range(FENETRE_MIN)]
        garder = set()
        for k in cles:
            garder.add(k)
            self.courbe.set(k, k[1], xs, compte.get(k, [0] * FENETRE_MIN))
        self.courbe.prune(garder)
        self.courbe.update()
        quoi = f"« {sel[1]} »" if sel else "toutes les lignes et zones"
        self.t_courbe.setText(f"Passages par minute, {FENETRE_MIN} dernières minutes · {quoi}")

    def _edit(self) -> None:
        sid = self.source.currentData()
        if sid is not None:
            self.edit_requested.emit(sid)

    def _reset(self) -> None:
        sid = self.source.currentData()
        if sid is None:
            return
        if QMessageBox.question(self, "Zones et lignes", f"Remettre à zéro tous les compteurs de "
                                f"« {self.source.currentText()} » ?") == QMessageBox.StandardButton.Yes:
            self.core.reset_compteurs(sid)
            self.courbe.clear()

    def _export(self) -> None:
        sid = self.source.currentData()
        if sid is None:
            return
        journal = self.core.journal_passages(sid)
        if not journal:
            QMessageBox.information(self, "Zones et lignes", "Aucun passage à exporter pour cette source.")
            return
        nom = f"passages_{self.source.currentText()}_{time.strftime('%Y%m%d_%H%M')}.csv"
        nom = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in nom)
        chemin, _ = QFileDialog.getSaveFileName(self, "Exporter les passages", nom, "CSV (*.csv)")
        if not chemin:
            return
        with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["date", "heure", "type", "element", "sens", "objet"])
            for t, typ, el, sens, cls in journal:
                w.writerow([time.strftime("%Y-%m-%d", time.localtime(t)), time.strftime("%H:%M:%S", time.localtime(t)),
                            typ, el, sens, "vehicule" if cls == 1 else "personne"])
        QMessageBox.information(self, "Zones et lignes", f"{len(journal)} passages exportés :\n{chemin}")
