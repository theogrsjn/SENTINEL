"""Éditeur de zones : lignes de comptage et polygones (zones d'alerte, zone utile), dessinés sur la
dernière image de la source. Coordonnées enregistrées normalisées (0-1) : indépendantes de la résolution."""
from __future__ import annotations

import math
from copy import deepcopy

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from ..analytics.zones import ZONE_KINDS, Line, SourceZones, Zone
from ..utils.qt import to_qimage

COUL_ZONE = {"interdite": "#f85149", "stationnement": "#d29922", "maraudage": "#a371f7", "affluence": "#db61a2",
             "comptage": "#3fb950", "roi": "#58a6ff"}


class Canvas(QWidget):
    changed = Signal()

    def __init__(self, img: QImage, zones: SourceZones, parent=None):
        super().__init__(parent)
        self.img = img
        self.z = zones
        self.mode = "ligne"            # ligne / zone / selection
        self.kind = "interdite"
        self.pts: list[tuple[float, float]] = []
        self.mouse: tuple[float, float] | None = None
        self.selected: tuple[str, int] | None = None
        self.setMinimumSize(800, 450)
        self.setMouseTracking(True)

    def _rect(self) -> QRectF:
        iw, ih = self.img.width(), self.img.height()
        s = min(self.width() / iw, self.height() / ih)
        return QRectF((self.width() - iw * s) / 2, (self.height() - ih * s) / 2, iw * s, ih * s)

    def _norm(self, pos) -> tuple[float, float]:
        r = self._rect()
        return (min(max((pos.x() - r.x()) / r.width(), 0), 1), min(max((pos.y() - r.y()) / r.height(), 0), 1))

    def _px(self, p) -> QPointF:
        r = self._rect()
        return QPointF(r.x() + p[0] * r.width(), r.y() + p[1] * r.height())

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0b0d10"))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawImage(self._rect(), self.img)
        for i, z in enumerate(self.z.zones):
            c = QColor(COUL_ZONE.get(z.kind, "#ffffff"))
            sel = self.selected == ("zone", i)
            p.setPen(QPen(c, 3 if sel else 2, Qt.PenStyle.SolidLine if z.kind != "roi" else Qt.PenStyle.DashLine))
            fill = QColor(c)
            fill.setAlpha(70 if sel else 40)
            p.setBrush(fill)
            poly = QPolygonF([self._px(q) for q in z.points])
            p.drawPolygon(poly)
            if z.points:
                p.setPen(QColor("white"))
                p.drawText(self._px(z.points[0]) + QPointF(4, -4), f"{z.name} ({z.kind})")
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i, l in enumerate(self.z.lines):
            sel = self.selected == ("ligne", i)
            a, b = self._px(l.p1), self._px(l.p2)
            p.setPen(QPen(QColor("#00c8ff"), 4 if sel else 3))
            p.drawLine(a, b)
            p.setPen(QColor("white"))
            p.drawText(a + QPointF(4, -6), f"{l.name}  A")
            p.drawText(b + QPointF(4, -6), "B")
            # flèche du sens A→B (normale)
            mx, my = (a.x() + b.x()) / 2, (a.y() + b.y()) / 2
            dx, dy = b.x() - a.x(), b.y() - a.y()
            n = math.hypot(dx, dy) or 1
            p.setPen(QPen(QColor("#00c8ff"), 2))
            p.drawLine(QPointF(mx, my), QPointF(mx - dy / n * 25, my + dx / n * 25))
        # en cours de dessin
        pts = self.pts + ([self.mouse] if self.mouse and self.pts else [])
        if pts:
            p.setPen(QPen(QColor("#ffffff"), 2, Qt.PenStyle.DashLine))
            for a, b in zip(pts, pts[1:]):
                p.drawLine(self._px(a), self._px(b))
            for q in self.pts:
                p.setBrush(QColor("white"))
                p.drawEllipse(self._px(q), 4, 4)
        p.end()

    def mousePressEvent(self, e):
        q = self._norm(e.position())
        if e.button() == Qt.MouseButton.RightButton:
            if self.mode == "zone" and len(self.pts) >= 3:
                self._finish_zone()
            else:
                self.pts = []
            self.update()
            return
        if self.mode == "ligne":
            self.pts.append(q)
            if len(self.pts) == 2:
                nom, ok = QInputDialog.getText(self, "Ligne de comptage", "Nom de la ligne :",
                                               text=f"Ligne {len(self.z.lines) + 1}")
                if ok:
                    self.z.lines.append(Line(nom or f"Ligne {len(self.z.lines) + 1}", self.pts[0], self.pts[1]))
                    self.changed.emit()
                self.pts = []
        elif self.mode == "zone":
            if len(self.pts) >= 3 and math.dist(q, self.pts[0]) < 0.015:
                self._finish_zone()
            else:
                self.pts.append(q)
        elif self.mode == "selection":
            self.selected = self._hit(q)
            self.changed.emit()
        self.update()

    def _finish_zone(self) -> None:
        nom, ok = QInputDialog.getText(self, "Zone", "Nom de la zone :", text=f"Zone {len(self.z.zones) + 1}")
        if ok:
            seuil = {"stationnement": 60.0, "maraudage": 30.0, "affluence": 10.0}.get(self.kind, 0.0)
            self.z.zones.append(Zone(nom or f"Zone {len(self.z.zones) + 1}", list(self.pts), self.kind, seuil))
            self.changed.emit()
        self.pts = []

    def _hit(self, q):
        from ..analytics.zones import point_in_poly, to_px
        W, H = self.img.width(), self.img.height()
        pt = (q[0] * W, q[1] * H)
        for i, l in enumerate(self.z.lines):
            a, b = (l.p1[0] * W, l.p1[1] * H), (l.p2[0] * W, l.p2[1] * H)
            L2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 or 1
            t = max(0, min(1, ((pt[0] - a[0]) * (b[0] - a[0]) + (pt[1] - a[1]) * (b[1] - a[1])) / L2))
            if math.dist(pt, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))) < max(W, H) * 0.012:
                return ("ligne", i)
        for i in range(len(self.z.zones) - 1, -1, -1):
            z = self.z.zones[i]
            if len(z.points) >= 3 and point_in_poly(pt, to_px(z.points, W, H)):
                return ("zone", i)
        return None

    def mouseMoveEvent(self, e):
        self.mouse = self._norm(e.position())
        if self.pts:
            self.update()


class ZoneEditor(QDialog):
    def __init__(self, core, sid: int, parent=None):
        super().__init__(parent)
        self.core, self.sid = core, sid
        self.setWindowTitle(f"Zones — {core.sources[sid].spec.name}")
        self.resize(1280, 800)
        frame = core.latest_frame(sid)
        if frame is None:
            img = QImage(1280, 720, QImage.Format.Format_RGB32)
            img.fill(QColor("#1b1f26"))
        else:
            img = to_qimage(frame)
        self.zones = deepcopy(core.get_zones(sid))
        lay = QHBoxLayout(self)
        self.canvas = Canvas(img, self.zones)
        lay.addWidget(self.canvas, 4)

        side = QVBoxLayout()
        grp = QButtonGroup(self)
        for mode, txt, tip in (("ligne", "Ligne de comptage", "2 clics : point A puis point B. Les passages A→B et B→A sont comptés."),
                               ("zone", "Zone (polygone)", "Clic par sommet ; clic droit ou clic sur le 1er point pour fermer."),
                               ("selection", "Sélectionner", "Clic sur une ligne ou une zone pour la modifier / supprimer.")):
            b = QPushButton(txt)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setChecked(mode == "ligne")
            b.clicked.connect(lambda _=False, m=mode: self._mode(m))
            grp.addButton(b)
            side.addWidget(b)
        f = QFormLayout()
        self.kind = QComboBox()
        for k, t in ZONE_KINDS.items():
            self.kind.addItem(t, k)
        self.kind.currentIndexChanged.connect(lambda: setattr(self.canvas, "kind", self.kind.currentData()))
        f.addRow("Type de zone :", self.kind)
        side.addLayout(f)
        self.aide = QLabel("")
        self.aide.setWordWrap(True)
        self.aide.setObjectName("muted")
        side.addWidget(self.aide)

        side.addWidget(QLabel("Éléments :"))
        self.liste = QListWidget()
        self.liste.currentRowChanged.connect(self._list_sel)
        side.addWidget(self.liste, 1)
        f2 = QFormLayout()
        self.seuil = QDoubleSpinBox()
        self.seuil.setRange(0, 100000)
        self.seuil.setEnabled(False)
        self.seuil.valueChanged.connect(self._seuil)
        f2.addRow("Seuil (s ou nb) :", self.seuil)
        side.addLayout(f2)
        h = QHBoxLayout()
        ren = QPushButton("Renommer")
        sup = QPushButton("Supprimer")
        sup.setObjectName("danger")
        ren.clicked.connect(self._rename)
        sup.clicked.connect(self._delete)
        h.addWidget(ren)
        h.addWidget(sup)
        side.addLayout(h)
        vider = QPushButton("Tout effacer")
        vider.clicked.connect(self._clear)
        side.addWidget(vider)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        side.addWidget(bb)
        w = QWidget()
        w.setLayout(side)
        w.setMaximumWidth(340)
        lay.addWidget(w, 1)
        self.canvas.changed.connect(self._refresh)
        self._mode("ligne")
        self._refresh()

    def _mode(self, m: str) -> None:
        self.canvas.mode, self.canvas.pts = m, []
        self.aide.setText({"ligne": "Cliquez le point A puis le point B. La flèche indique le sens A→B.",
                           "zone": "Cliquez chaque sommet. Clic droit (ou clic sur le premier point) pour fermer.",
                           "selection": "Cliquez sur un élément pour le sélectionner."}[m])
        self.canvas.update()

    def _items(self) -> list[tuple[str, int]]:
        return [("ligne", i) for i in range(len(self.zones.lines))] + [("zone", i) for i in range(len(self.zones.zones))]

    def _refresh(self) -> None:
        self.liste.blockSignals(True)
        self.liste.clear()
        for kind, i in self._items():
            if kind == "ligne":
                self.liste.addItem(QListWidgetItem(f"— {self.zones.lines[i].name} (ligne)"))
            else:
                z = self.zones.zones[i]
                self.liste.addItem(QListWidgetItem(f"▢ {z.name} ({z.kind})"))
        if self.canvas.selected in self._items():
            self.liste.setCurrentRow(self._items().index(self.canvas.selected))
        self.liste.blockSignals(False)
        self._update_seuil()
        self.canvas.update()

    def _list_sel(self, row: int) -> None:
        it = self._items()
        self.canvas.selected = it[row] if 0 <= row < len(it) else None
        self._update_seuil()
        self.canvas.update()

    def _update_seuil(self) -> None:
        sel = self.canvas.selected
        ok = sel is not None and sel[0] == "zone" and self.zones.zones[sel[1]].kind in ("stationnement", "maraudage", "affluence")
        self.seuil.setEnabled(ok)
        if ok:
            self.seuil.blockSignals(True)
            self.seuil.setValue(self.zones.zones[sel[1]].seuil)
            self.seuil.blockSignals(False)

    def _seuil(self, v: float) -> None:
        sel = self.canvas.selected
        if sel and sel[0] == "zone":
            self.zones.zones[sel[1]].seuil = v

    def _rename(self) -> None:
        sel = self.canvas.selected
        if not sel:
            return
        obj = self.zones.lines[sel[1]] if sel[0] == "ligne" else self.zones.zones[sel[1]]
        nom, ok = QInputDialog.getText(self, "Renommer", "Nom :", text=obj.name)
        if ok and nom:
            obj.name = nom
            self._refresh()

    def _delete(self) -> None:
        sel = self.canvas.selected
        if not sel:
            return
        (self.zones.lines if sel[0] == "ligne" else self.zones.zones).pop(sel[1])
        self.canvas.selected = None
        self._refresh()

    def _clear(self) -> None:
        if QMessageBox.question(self, "Zones", "Effacer toutes les lignes et zones ?") == QMessageBox.StandardButton.Yes:
            self.zones.lines.clear()
            self.zones.zones.clear()
            self.zones.m_per_px = 0.0
            self.canvas.selected = None
            self._refresh()

    def _save(self) -> None:
        self.core.set_zones(self.sid, self.zones)
        self.accept()
