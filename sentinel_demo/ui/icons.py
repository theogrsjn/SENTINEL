"""Icônes vectorielles dessinées à la main (style de l'application, nettes sur écran haute densité)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF


def _tri(p: QPainter, pts, s: float) -> None:
    path = QPainterPath()
    poly = QPolygonF([QPointF(x * s, y * s) for x, y in pts])
    path.addPolygon(poly)
    path.closeSubpath()
    p.drawPath(path)


def icon(name: str, color: str, size: int = 20) -> QIcon:
    r = 3                                    # sur-échantillonnage pour les écrans haute densité
    s = size * r
    pm = QPixmap(s, s)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    if name == "play":
        _tri(p, [(0.30, 0.18), (0.84, 0.50), (0.30, 0.82)], s)
    elif name == "pause":
        p.drawRoundedRect(QRectF(0.24 * s, 0.18 * s, 0.17 * s, 0.64 * s), 0.05 * s, 0.05 * s)
        p.drawRoundedRect(QRectF(0.59 * s, 0.18 * s, 0.17 * s, 0.64 * s), 0.05 * s, 0.05 * s)
    elif name == "back":
        _tri(p, [(0.50, 0.24), (0.12, 0.50), (0.50, 0.76)], s)
        _tri(p, [(0.88, 0.24), (0.50, 0.50), (0.88, 0.76)], s)
    elif name == "forward":
        _tri(p, [(0.12, 0.24), (0.50, 0.50), (0.12, 0.76)], s)
        _tri(p, [(0.50, 0.24), (0.88, 0.50), (0.50, 0.76)], s)
    elif name == "stop":
        p.drawRoundedRect(QRectF(0.24 * s, 0.24 * s, 0.52 * s, 0.52 * s), 0.08 * s, 0.08 * s)
    elif name == "live":
        p.drawEllipse(QRectF(0.30 * s, 0.30 * s, 0.40 * s, 0.40 * s))
    elif name == "zones":                    # zone polygonale : contour + sommets
        pts = [(0.18, 0.30), (0.62, 0.16), (0.84, 0.56), (0.46, 0.84), (0.16, 0.66)]
        pen = QPen(QColor(color), 0.075 * s)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF([QPointF(x * s, y * s) for x, y in pts]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        for x, y in pts:
            p.drawEllipse(QPointF(x * s, y * s), 0.08 * s, 0.08 * s)
    elif name == "close":
        pen = QPen(QColor(color), 0.10 * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(0.27 * s, 0.27 * s), QPointF(0.73 * s, 0.73 * s))
        p.drawLine(QPointF(0.73 * s, 0.27 * s), QPointF(0.27 * s, 0.73 * s))
    p.end()
    pm.setDevicePixelRatio(r)
    return QIcon(pm)
