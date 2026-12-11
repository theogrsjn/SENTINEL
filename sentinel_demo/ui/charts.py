"""Petit graphique en courbes dessiné avec QPainter.

Remplace pyqtgraph, qui coûtait plusieurs secondes au démarrage (et ~50 Mo dans l'exe) pour quelques courbes de
suivi. Même usage que l'ancien code : `set(clé, nom, xs, ys)`, `prune(clés gardées)`, `clear()`.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .style import current

COULEURS = ["#2f81f7", "#3fb950", "#d29922", "#f85149", "#a371f7", "#39c5cf"]


def _arrondi(v: float) -> float:
    """Borne haute « ronde » de l'axe (1, 2, 2.5, 5 × 10^n)."""
    if v <= 0:
        return 1.0
    import math
    e = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if v <= m * e:
            return m * e
    return 10 * e


def _court(v: float) -> str:
    if v >= 1000:
        return f"{v / 1000:.1f}k".replace(".0k", "k")
    return f"{v:.0f}" if v >= 10 or v == int(v) else f"{v:.1f}"


class LineChart(QWidget):
    def __init__(self, parent=None, min_h: int = 110, max_h: int = 170):
        super().__init__(parent)
        self.series: dict = {}                      # clé -> [nom, couleur, xs, ys]
        self.setMinimumHeight(min_h)
        self.setMaximumHeight(max_h)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    # ------------------------------------------------------------------ données
    def set(self, key, name: str, xs, ys) -> None:
        s = self.series.get(key)
        if s is None:
            s = self.series[key] = [name, COULEURS[len(self.series) % len(COULEURS)], [], []]
        s[0], s[2], s[3] = name, list(xs), list(ys)
        if self.isVisible():
            self.update()

    def prune(self, keep) -> None:
        for k in [k for k in self.series if k not in keep]:
            del self.series[k]

    def clear(self) -> None:
        self.series.clear()
        self.update()

    # ------------------------------------------------------------------ dessin
    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        muted, grille = QColor(current("muted")), QColor(current("border"))
        f = QFont(self.font())
        f.setPointSizeF(7.5)
        p.setFont(f)
        fm = p.fontMetrics()
        donnees = [s for s in self.series.values() if s[2]]
        # légende sur une ligne (retour à la ligne si besoin)
        x_l, y_l, h_l = 34.0, 2.0, fm.height()
        for nom, coul, _, _ in donnees:
            w = fm.horizontalAdvance(nom) + 18
            if x_l + w > self.width() - 4 and x_l > 34:
                x_l, y_l = 34.0, y_l + h_l
            p.fillRect(QRectF(x_l, y_l + h_l / 2 - 1, 10, 3), QColor(coul))
            p.setPen(muted)
            p.drawText(QPointF(x_l + 13, y_l + fm.ascent()), nom)
            x_l += w
        zone = QRectF(34, y_l + h_l + 4, max(10, self.width() - 40), max(10, self.height() - (y_l + h_l + 4) - 16))
        if not donnees:
            p.setPen(muted)
            p.drawText(zone, Qt.AlignmentFlag.AlignCenter, "en attente de mesures…")
            return
        x0 = min(min(s[2]) for s in donnees)
        x1 = max(max(s[2]) for s in donnees)
        haut = _arrondi(max((max(s[3]) for s in donnees if s[3]), default=1.0) * 1.05)
        x1 = x0 + 1 if x1 <= x0 else x1
        # grille horizontale + graduations
        p.setPen(QPen(grille, 1))
        for i in range(5):
            y = zone.bottom() - zone.height() * i / 4
            p.drawLine(QPointF(zone.left(), y), QPointF(zone.right(), y))
            p.setPen(muted)
            p.drawText(QRectF(0, y - h_l / 2, 30, h_l), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       _court(haut * i / 4))
            p.setPen(QPen(grille, 1))
        p.setPen(muted)
        duree = x1 - x0
        p.drawText(QRectF(zone.left(), zone.bottom() + 2, zone.width(), h_l), Qt.AlignmentFlag.AlignRight,
                   f"{duree / 60:.0f} min" if duree >= 120 else f"{duree:.0f} s")
        # courbes
        sx, sy = zone.width() / (x1 - x0), zone.height() / haut
        for _, coul, xs, ys in donnees:
            chemin = QPainterPath()
            for i, (x, y) in enumerate(zip(xs, ys)):
                pt = QPointF(zone.left() + (x - x0) * sx, zone.bottom() - min(max(y, 0.0), haut) * sy)
                chemin.lineTo(pt) if i else chemin.moveTo(pt)
            p.setPen(QPen(QColor(coul), 1.8))
            p.drawPath(chemin)
