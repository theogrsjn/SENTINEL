"""Éditeur de zones et de lignes de comptage d'une source.

Fenêtre non bloquante : la vidéo continue d'être analysée pendant l'édition, et l'image de fond peut rester en
direct (avec les détections) ou être figée. Coordonnées enregistrées normalisées (0-1) : indépendantes de la
résolution.

Outils : Sélection (V), Ligne (L), Polygone (P), Rectangle (R).
- Sélection : clic pour choisir, glisser un élément pour le déplacer, glisser une poignée pour déplacer un sommet,
  « + » au milieu d'un côté pour ajouter un sommet, double-clic sur un sommet pour le retirer, clic droit = menu.
- Ligne : glisser de A vers B (ou deux clics). Polygone : un clic par sommet, Entrée / double-clic / clic sur le
  premier point pour fermer. Rectangle : glisser.
Suppr efface la sélection, Échap annule le tracé en cours, Ctrl+Z / Ctrl+Y annulent / rétablissent.
« Appliquer » met les changements en service sans fermer ; « Enregistrer » applique et ferme.
"""
from __future__ import annotations

import math
from copy import deepcopy

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QSizePolicy, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from ..analytics.render import ZONE_COUL
from ..analytics.zones import SENS_LIGNE, ZONE_INFOS, ZONE_KINDS, Line, SourceZones, Zone
from ..utils.qt import to_qimage
from .style import current

OUTILS = [("select", "Sélection", "V"), ("line", "Ligne", "L"), ("poly", "Polygone", "P"), ("rect", "Rectangle", "R")]
CONSIGNES = {
    "select": "Clic : sélectionner · glisser : déplacer · « + » : ajouter un sommet · double-clic sur un sommet : "
              "le retirer · Suppr : effacer",
    "line": "Glissez de A vers B (ou cliquez A puis B) · Échap : annuler",
    "poly": "Clic : ajouter un sommet · Entrée, double-clic ou clic sur le 1er point : terminer · "
            "Retour arrière : retirer le dernier · Échap : annuler",
    "rect": "Glissez pour tracer le rectangle · Échap : annuler",
}
POIGNEE = 6          # rayon des poignées (px écran)
TOLERANCE = 9        # distance de sélection (px écran)


def _qc_bgr(bgr, alpha: int = 255) -> QColor:
    c = QColor(int(bgr[2]), int(bgr[1]), int(bgr[0]))
    c.setAlpha(alpha)
    return c


def couleur_zone(kind: str, alpha: int = 255) -> QColor:
    return _qc_bgr(ZONE_COUL.get(kind, (200, 200, 200)), alpha)


def couleur_ligne(l: Line, alpha: int = 255) -> QColor:
    return _qc_bgr(l.color, alpha)


def _seg_dist(p, a, b) -> float:
    ax, ay, bx, by = a.x(), a.y(), b.x(), b.y()
    L2 = (bx - ax) ** 2 + (by - ay) ** 2 or 1e-9
    t = max(0.0, min(1.0, ((p.x() - ax) * (bx - ax) + (p.y() - ay) * (by - ay)) / L2))
    return math.hypot(p.x() - (ax + t * (bx - ax)), p.y() - (ay + t * (by - ay)))


def nom_unique(base: str, pris: set[str]) -> str:
    if base not in pris:
        return base
    k = 2
    while f"{base} {k}" in pris:
        k += 1
    return f"{base} {k}"


# ====================================================================================================== canevas
class Canvas(QWidget):
    edited = Signal()              # géométrie modifiée (une étape d'annulation)
    selection_changed = Signal()
    created = Signal(str, int)     # ("ligne" | "zone", index)
    context = Signal(object)       # position globale du clic droit (menu de l'élément sélectionné)

    def __init__(self, img: QImage, zones: SourceZones, parent=None):
        super().__init__(parent)
        self.img = img
        self.z = zones
        self.tool = "select"
        self.kind = "interdite"                    # type des nouvelles zones
        self.draft: list[tuple[float, float]] = []
        self.mouse: tuple[float, float] | None = None
        self.selected: tuple[str, int] | None = None
        self.items: list[dict] = []                # détections affichées (mode direct)
        self.frame_size = (img.width(), img.height())
        self._drag = None                          # ("vertex", i) | ("move", origine, copie des points) | ("rect", p0)
        self._press = None
        self._moved = False
        self.setMinimumSize(640, 360)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    # ------------------------------------------------------------------ repères
    def set_image(self, img: QImage, items: list[dict] | None = None) -> None:
        self.img = img
        self.frame_size = (img.width(), img.height())
        self.items = items or []
        self.update()

    def _rect(self) -> QRectF:
        iw, ih = max(1, self.img.width()), max(1, self.img.height())
        s = min(self.width() / iw, self.height() / ih)
        return QRectF((self.width() - iw * s) / 2, (self.height() - ih * s) / 2, iw * s, ih * s)

    def _norm(self, pos) -> tuple[float, float]:
        r = self._rect()
        return (min(max((pos.x() - r.x()) / r.width(), 0.0), 1.0), min(max((pos.y() - r.y()) / r.height(), 0.0), 1.0))

    def _px(self, q) -> QPointF:
        r = self._rect()
        return QPointF(r.x() + q[0] * r.width(), r.y() + q[1] * r.height())

    def _points(self, sel) -> list:
        if sel is None:
            return []
        if sel[0] == "ligne":
            l = self.z.lines[sel[1]]
            return [l.p1, l.p2]
        return self.z.zones[sel[1]].points

    def _set_points(self, sel, pts) -> None:
        if sel[0] == "ligne":
            l = self.z.lines[sel[1]]
            l.p1, l.p2 = tuple(pts[0]), tuple(pts[1])
        else:
            self.z.zones[sel[1]].points = [tuple(p) for p in pts]

    def _milieux(self, sel) -> list[tuple[int, tuple[float, float]]]:
        """Poignées « + » au milieu de chaque côté d'un polygone sélectionné : (index d'insertion, point)."""
        if sel is None or sel[0] != "zone":
            return []
        pts = self.z.zones[sel[1]].points
        return [(i + 1, ((pts[i][0] + pts[(i + 1) % len(pts)][0]) / 2, (pts[i][1] + pts[(i + 1) % len(pts)][1]) / 2))
                for i in range(len(pts))]

    def hit(self, pos) -> tuple[str, int] | None:
        for i in range(len(self.z.lines) - 1, -1, -1):
            l = self.z.lines[i]
            if _seg_dist(pos, self._px(l.p1), self._px(l.p2)) <= TOLERANCE:
                return ("ligne", i)
        for i in range(len(self.z.zones) - 1, -1, -1):
            z = self.z.zones[i]
            if len(z.points) < 3:
                continue
            poly = QPolygonF([self._px(q) for q in z.points])
            if poly.containsPoint(pos, Qt.FillRule.OddEvenFill):
                return ("zone", i)
            if any(_seg_dist(pos, poly[k], poly[(k + 1) % len(poly)]) <= TOLERANCE for k in range(len(poly))):
                return ("zone", i)
        return None

    def _vertex_at(self, pos) -> int | None:
        for k, q in enumerate(self._points(self.selected)):
            if math.hypot(pos.x() - self._px(q).x(), pos.y() - self._px(q).y()) <= POIGNEE + 4:
                return k
        return None

    def _milieu_at(self, pos):
        for idx, q in self._milieux(self.selected):
            if math.hypot(pos.x() - self._px(q).x(), pos.y() - self._px(q).y()) <= POIGNEE + 3:
                return idx, q
        return None

    def select(self, sel) -> None:
        if sel != self.selected:
            self.selected = sel
            self.selection_changed.emit()
        self.update()

    def set_tool(self, tool: str) -> None:
        self.tool, self.draft, self._drag = tool, [], None
        self.setCursor(Qt.CursorShape.ArrowCursor if tool == "select" else Qt.CursorShape.CrossCursor)
        self.update()

    def cancel_draft(self) -> bool:
        if self.draft or self._drag:
            self.draft, self._drag = [], None
            self.update()
            return True
        return False

    # ------------------------------------------------------------------ dessin
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#0b0d10"))
        r = self._rect()
        p.drawImage(r, self.img)
        self._paint_detections(p, r)
        for i, z in enumerate(self.z.zones):
            self._paint_zone(p, i, z)
        for i, l in enumerate(self.z.lines):
            self._paint_line(p, i, l)
        self._paint_selection(p)
        self._paint_draft(p)
        p.end()

    def _paint_detections(self, p: QPainter, r: QRectF) -> None:
        if not self.items:
            return
        fw, fh = self.frame_size
        sx, sy = r.width() / max(fw, 1), r.height() / max(fh, 1)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for it in self.items:
            x1, y1, x2, y2 = it["box"]
            c = QColor("#58a6ff") if it.get("cls") == 1 else QColor("#3fb950")
            c.setAlpha(200)
            p.setPen(QPen(c, 1.5))
            p.drawRect(QRectF(r.x() + x1 * sx, r.y() + y1 * sy, (x2 - x1) * sx, (y2 - y1) * sy))

    def _etiquette(self, p: QPainter, pos: QPointF, txt: str, c: QColor, inactive: bool = False) -> None:
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        w, h = fm.horizontalAdvance(txt) + 14, fm.height() + 6
        rr = QRectF(pos.x(), pos.y() - h, w, h)
        fond = QColor(13, 17, 23, 200)
        p.setPen(QPen(c if not inactive else QColor("#6e7681"), 1))
        p.setBrush(fond)
        p.drawRoundedRect(rr, h / 2, h / 2)
        p.setPen(QColor("#e6edf3") if not inactive else QColor("#8b949e"))
        p.drawText(rr, Qt.AlignmentFlag.AlignCenter, txt)

    def _paint_zone(self, p: QPainter, i: int, z: Zone) -> None:
        if len(z.points) < 2:
            return
        sel = self.selected == ("zone", i)
        c = couleur_zone(z.kind) if z.active else QColor("#6e7681")
        style = Qt.PenStyle.DashLine if (z.kind == "roi" or not z.active) else Qt.PenStyle.SolidLine
        p.setPen(QPen(c, 2.5 if sel else 1.8, style))
        fill = QColor(c)
        fill.setAlpha(0 if z.kind == "roi" else (75 if sel else 38) if z.active else 18)
        p.setBrush(fill)
        p.drawPolygon(QPolygonF([self._px(q) for q in z.points]))
        haut = min(z.points, key=lambda q: (q[1], q[0]))
        infos = ZONE_INFOS.get(z.kind, (z.kind, None, 0, []))
        txt = f"{z.name} · {infos[0]}" + ("" if z.active else " (désactivée)")
        self._etiquette(p, self._px(haut) + QPointF(-4, -6), txt, c, not z.active)

    def _paint_line(self, p: QPainter, i: int, l: Line) -> None:
        sel = self.selected == ("ligne", i)
        c = couleur_ligne(l) if l.active else QColor("#6e7681")
        a, b = self._px(l.p1), self._px(l.p2)
        p.setPen(QPen(QColor(0, 0, 0, 140), 6 if sel else 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(a, b)
        p.setPen(QPen(c, 3.5 if sel else 2.5, Qt.PenStyle.SolidLine if l.active else Qt.PenStyle.DashLine,
                      Qt.PenCapStyle.RoundCap))
        p.drawLine(a, b)
        # flèches des sens comptés (perpendiculaires à la ligne, au milieu)
        m = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
        dx, dy = b.x() - a.x(), b.y() - a.y()
        n = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / n, dx / n                 # côté où va un objet qui passe de A vers B (convention du comptage)
        sens = [1] if l.sens == "AB" else [-1] if l.sens == "BA" else [1, -1]
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        for s in sens:
            tip = QPointF(m.x() + s * nx * 26, m.y() + s * ny * 26)
            base = QPointF(m.x() + s * nx * 10, m.y() + s * ny * 10)
            p.setPen(QPen(c, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(m.x() + s * nx * 4, m.y() + s * ny * 4), base)
            p.setPen(Qt.PenStyle.NoPen)
            ux, uy = dx / n, dy / n
            path = QPainterPath(tip)
            path.lineTo(QPointF(base.x() + ux * 7, base.y() + uy * 7))
            path.lineTo(QPointF(base.x() - ux * 7, base.y() - uy * 7))
            path.closeSubpath()
            p.drawPath(path)
        # extrémités A et B
        for q, lettre in ((a, "A"), (b, "B")):
            p.setPen(QPen(QColor("#0d1117"), 1.5))
            p.setBrush(c)
            p.drawEllipse(q, 8, 8)
            f = QFont(self.font())
            f.setPointSizeF(7.5)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#0d1117"))
            p.drawText(QRectF(q.x() - 8, q.y() - 8, 16, 16), Qt.AlignmentFlag.AlignCenter, lettre)
        txt = l.name + ("" if l.active else " (désactivée)")
        self._etiquette(p, a + QPointF(10, -10), txt, c, not l.active)

    def _paint_selection(self, p: QPainter) -> None:
        pts = self._points(self.selected)
        if not pts:
            return
        c = QColor(current("accent"))
        for idx, q in self._milieux(self.selected):
            pp = self._px(q)
            p.setPen(QPen(QColor("white"), 1.2))
            p.setBrush(QColor(13, 17, 23, 210))
            p.drawEllipse(pp, POIGNEE - 1, POIGNEE - 1)
            p.drawLine(QPointF(pp.x() - 3, pp.y()), QPointF(pp.x() + 3, pp.y()))
            p.drawLine(QPointF(pp.x(), pp.y() - 3), QPointF(pp.x(), pp.y() + 3))
        if self.selected[0] == "ligne":
            return                                   # les extrémités A / B servent de poignées
        for q in pts:
            p.setPen(QPen(c, 2))
            p.setBrush(QColor("white"))
            p.drawEllipse(self._px(q), POIGNEE, POIGNEE)

    def _paint_draft(self, p: QPainter) -> None:
        c = QColor(current("accent"))
        if self._drag and self._drag[0] == "rect" and self.mouse:
            a, b = self._px(self._drag[1]), self._px(self.mouse)
            fill = couleur_zone(self.kind, 50)
            p.setPen(QPen(couleur_zone(self.kind), 2, Qt.PenStyle.DashLine))
            p.setBrush(fill)
            p.drawRect(QRectF(a, b).normalized())
            return
        if self._drag and self._drag[0] == "newline" and self.mouse:
            p.setPen(QPen(QColor("#00c8ff"), 2.5, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(self._px(self._drag[1]), self._px(self.mouse))
            return
        pts = self.draft + ([self.mouse] if self.mouse and self.draft else [])
        if not pts:
            return
        col = couleur_zone(self.kind) if self.tool == "poly" else QColor("#00c8ff")
        if self.tool == "poly" and len(pts) >= 3:
            fill = QColor(col)
            fill.setAlpha(40)
            p.setBrush(fill)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(QPolygonF([self._px(q) for q in pts]))
        p.setPen(QPen(col, 2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(self._px(a), self._px(b))
        for k, q in enumerate(self.draft):
            proche = k == 0 and len(self.draft) >= 3 and self.mouse and self._proche_premier(self.mouse)
            p.setPen(QPen(c, 2))
            p.setBrush(c if proche else QColor("white"))
            p.drawEllipse(self._px(q), POIGNEE + (2 if proche else 0), POIGNEE + (2 if proche else 0))

    def _proche_premier(self, q) -> bool:
        a, b = self._px(self.draft[0]), self._px(q)
        return math.hypot(a.x() - b.x(), a.y() - b.y()) <= POIGNEE + 6

    # ------------------------------------------------------------------ souris
    def mousePressEvent(self, e):
        pos, q = e.position(), self._norm(e.position())
        self.setFocus()
        if e.button() == Qt.MouseButton.RightButton:
            if self.draft:
                if self.tool == "poly" and len(self.draft) >= 3:
                    self._finir_polygone()
                else:
                    self.cancel_draft()
                return
            h = self.hit(pos)
            if h is not None:
                self.select(h)
                self.context.emit(e.globalPosition().toPoint())
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._moved = False
        self._press = q
        if self.tool == "select":
            if self.selected is not None:
                k = self._vertex_at(pos)
                if k is not None:
                    self._drag = ("vertex", k)
                    return
                m = self._milieu_at(pos)
                if m is not None:
                    idx, pt = m
                    self.z.zones[self.selected[1]].points.insert(idx, pt)
                    self._drag = ("vertex", idx)
                    self._moved = True
                    self.update()
                    return
            h = self.hit(pos)
            self.select(h)
            if h is not None:
                self._drag = ("move", q, [tuple(pt) for pt in self._points(h)])
        elif self.tool == "line":
            if self.draft:                                   # deuxième clic (mode deux clics)
                self._creer_ligne(self.draft[0], q)
                return
            self._drag = ("newline", q)
        elif self.tool == "rect":
            self._drag = ("rect", q)
        elif self.tool == "poly":
            if len(self.draft) >= 3 and self._proche_premier(q):
                self._finir_polygone()
            else:
                self.draft.append(q)
        self.update()

    def mouseMoveEvent(self, e):
        q = self._norm(e.position())
        self.mouse = q
        d = self._drag
        if d and self._press is not None and math.dist(q, self._press) > 0.002:
            self._moved = True
        if d and d[0] == "vertex" and self.selected is not None:
            pts = list(self._points(self.selected))
            pts[d[1]] = q
            self._set_points(self.selected, pts)
        elif d and d[0] == "move" and self.selected is not None:
            ox, oy = q[0] - d[1][0], q[1] - d[1][1]
            orig = d[2]
            # le déplacement s'arrête au bord de l'image (aucun point ne sort)
            ox = min(max(ox, -min(p[0] for p in orig)), 1 - max(p[0] for p in orig))
            oy = min(max(oy, -min(p[1] for p in orig)), 1 - max(p[1] for p in orig))
            self._set_points(self.selected, [(p[0] + ox, p[1] + oy) for p in orig])
        elif self.tool == "select" and not d:
            pos = e.position()
            if self.selected is not None and (self._vertex_at(pos) is not None or self._milieu_at(pos) is not None):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            elif self.hit(pos) is not None:
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        d, self._drag = self._drag, None
        q = self._norm(e.position())
        if d and d[0] in ("vertex", "move") and self._moved:
            self.edited.emit()
        elif d and d[0] == "newline":
            if self._moved and math.dist(q, d[1]) > 0.01:
                self._creer_ligne(d[1], q)
            else:
                self.draft = [d[1]]                          # clic simple : on attend le point B
        elif d and d[0] == "rect":
            x0, y0 = d[1]
            if abs(q[0] - x0) > 0.01 and abs(q[1] - y0) > 0.01:
                self._creer_zone([(x0, y0), (q[0], y0), (q[0], q[1]), (x0, q[1])])
        self.update()

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if self.tool == "poly" and len(self.draft) >= 3:
            self._finir_polygone()
            return
        if self.tool == "select" and self.selected and self.selected[0] == "zone":
            k = self._vertex_at(pos)
            z = self.z.zones[self.selected[1]]
            if k is not None and len(z.points) > 3:
                z.points.pop(k)
                self.edited.emit()
                self.update()

    def leaveEvent(self, _):
        self.mouse = None
        self.update()

    # ------------------------------------------------------------------ création
    def _creer_ligne(self, a, b) -> None:
        self.draft = []
        pris = {l.name for l in self.z.lines}
        self.z.lines.append(Line(nom_unique(f"Ligne {len(self.z.lines) + 1}", pris), tuple(a), tuple(b)))
        self.created.emit("ligne", len(self.z.lines) - 1)

    def _creer_zone(self, pts) -> None:
        self.draft = []
        pris = {z.name for z in self.z.zones}
        nom, unite, seuil, classes = ZONE_INFOS.get(self.kind, ("Zone", None, 0.0, [0, 1]))
        self.z.zones.append(Zone(nom_unique(nom, pris), [tuple(p) for p in pts], self.kind, seuil, list(classes)))
        self.created.emit("zone", len(self.z.zones) - 1)

    def finish(self) -> bool:
        if self.tool == "poly" and len(self.draft) >= 3:
            self._finir_polygone()
            return True
        return False

    def _finir_polygone(self) -> None:
        self._creer_zone(list(self.draft))

    def undo_point(self) -> bool:
        if self.draft:
            self.draft.pop()
            self.update()
            return True
        return False


# ====================================================================================================== fenêtre
class ZoneEditor(QDialog):
    def __init__(self, core, sid: int, parent=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.core, self.sid = core, sid
        self.nom_source = core.sources[sid].spec.name
        self.resize(1400, 860)
        self.zones = deepcopy(core.get_zones(sid))
        self._applique = self._etat()
        self._histo = [deepcopy(self.zones)]
        self._futur: list[SourceZones] = []
        self._maj_props = False

        frame = core.latest_frame(sid)
        if frame is None:
            img = QImage(1280, 720, QImage.Format.Format_RGB32)
            img.fill(QColor("#1b1f26"))
        else:
            img = to_qimage(frame)
        self.canvas = Canvas(img, self.zones)

        racine = QVBoxLayout(self)
        racine.setContentsMargins(10, 10, 10, 10)
        racine.setSpacing(8)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._colonne_vue())
        split.addWidget(self._colonne_elements())
        split.setStretchFactor(0, 1)
        split.setSizes([1040, 340])
        racine.addWidget(split, 1)
        racine.addLayout(self._barre_bas())

        self.canvas.edited.connect(self._edited)
        self.canvas.created.connect(self._created)
        self.canvas.selection_changed.connect(self._sel_from_canvas)
        self.canvas.context.connect(self._menu)
        self._raccourcis()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self._n_tick = 0
        self._outil("select")
        self._refresh_list()
        self._refresh_props()
        self._titre()

    # ------------------------------------------------------------------ construction
    def _colonne_vue(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        barre = QHBoxLayout()
        barre.setSpacing(0)
        self.outils = QButtonGroup(self)
        self.b_outils: dict[str, QPushButton] = {}
        for k, (cle, txt, touche) in enumerate(OUTILS):
            b = QPushButton(txt)
            b.setCheckable(True)
            b.setObjectName("segFirst" if k == 0 else "segLast" if k == len(OUTILS) - 1 else "segMid")
            b.setToolTip(f"{txt} ({touche})")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=cle: self._outil(c))
            self.outils.addButton(b)
            self.b_outils[cle] = b
            barre.addWidget(b)
        barre.addSpacing(12)
        self.l_type = QLabel("Type :")
        self.type_nouveau = QComboBox()
        self.type_nouveau.setObjectName("compact")
        for k, (nom, *_r) in ZONE_INFOS.items():
            self.type_nouveau.addItem(nom, k)
            self.type_nouveau.setItemData(self.type_nouveau.count() - 1, ZONE_KINDS[k], Qt.ItemDataRole.ToolTipRole)
        self.type_nouveau.currentIndexChanged.connect(
            lambda: setattr(self.canvas, "kind", self.type_nouveau.currentData()) or self.canvas.update())
        barre.addWidget(self.l_type)
        barre.addSpacing(6)
        barre.addWidget(self.type_nouveau)
        barre.addStretch(1)
        self.b_direct = self._bascule("Vue en direct", True,
                                      "Image de la caméra en direct pendant l'édition (sinon : image figée)")
        self.b_dets = self._bascule("Détections", True, "Afficher les personnes et véhicules détectés")
        barre.addWidget(self.b_direct)
        barre.addSpacing(6)
        barre.addWidget(self.b_dets)
        v.addLayout(barre)
        cadre = QFrame()
        cadre.setObjectName("card")
        cv = QVBoxLayout(cadre)
        cv.setContentsMargins(1, 1, 1, 1)
        cv.addWidget(self.canvas)
        v.addWidget(cadre, 1)
        self.consigne = QLabel()
        self.consigne.setObjectName("muted")
        v.addWidget(self.consigne)
        return w

    def _bascule(self, txt: str, on: bool, tip: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("playToggle")
        b.setText(txt)
        b.setCheckable(True)
        b.setChecked(on)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.toggled.connect(lambda _on: self._tick(force=True))
        return b

    def _colonne_elements(self) -> QWidget:
        w = QWidget()
        w.setMinimumWidth(320)
        w.setMaximumWidth(460)
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        t = QLabel("Éléments")
        t.setObjectName("h2")
        v.addWidget(t)
        self.liste = QListWidget()
        self.liste.setObjectName("liveList")
        self.liste.setIconSize(QSize(12, 12))
        self.liste.currentRowChanged.connect(self._sel_from_list)
        self.liste.itemChanged.connect(self._item_coche)
        self.liste.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.liste.customContextMenuRequested.connect(
            lambda p: self.canvas.selected and self._menu(self.liste.mapToGlobal(p)))
        v.addWidget(self.liste, 2)
        h = QHBoxLayout()
        self.b_dup = QPushButton("Dupliquer")
        self.b_dup.setObjectName("small")
        self.b_dup.clicked.connect(self._dupliquer)
        self.b_sup = QPushButton("Supprimer")
        self.b_sup.setObjectName("small")
        self.b_sup.clicked.connect(self._supprimer)
        h.addWidget(self.b_dup)
        h.addWidget(self.b_sup)
        h.addStretch(1)
        v.addLayout(h)

        self.props = QStackedWidget()
        vide = QLabel("Aucun élément sélectionné")
        vide.setObjectName("muted")
        vide.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.props.addWidget(vide)
        self.props.addWidget(self._props_widget())
        cadre = QFrame()
        cadre.setObjectName("advPanel")
        cl = QVBoxLayout(cadre)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.addWidget(self.props)
        v.addWidget(cadre, 3)
        return w

    def _props_widget(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setHorizontalSpacing(12)
        f.setVerticalSpacing(8)
        self.p_titre = QLabel()
        self.p_titre.setObjectName("h2")
        f.addRow(self.p_titre)
        self.p_nom = QLineEdit()
        self.p_nom.editingFinished.connect(self._p_nom)
        f.addRow("Nom", self.p_nom)
        self.p_actif = QCheckBox("Active")
        self.p_actif.toggled.connect(self._p_actif)
        f.addRow("", self.p_actif)
        self.p_type = QComboBox()
        for k, (nom, *_r) in ZONE_INFOS.items():
            self.p_type.addItem(nom, k)
            self.p_type.setItemData(self.p_type.count() - 1, ZONE_KINDS[k], Qt.ItemDataRole.ToolTipRole)
        self.p_type.currentIndexChanged.connect(self._p_type)
        self.r_type = self._row(f, "Type", self.p_type)
        self.p_seuil = QDoubleSpinBox()
        self.p_seuil.setRange(1, 100000)
        self.p_seuil.setDecimals(0)
        self.p_seuil.valueChanged.connect(self._p_seuil)
        self.r_seuil = self._row(f, "Seuil", self.p_seuil)
        cls = QWidget()
        hc = QHBoxLayout(cls)
        hc.setContentsMargins(0, 0, 0, 0)
        self.p_pers = QCheckBox("Personnes")
        self.p_veh = QCheckBox("Véhicules")
        for c in (self.p_pers, self.p_veh):
            c.toggled.connect(self._p_classes)
            hc.addWidget(c)
        hc.addStretch(1)
        self.r_classes = self._row(f, "Concerne", cls)
        self.p_sens = QComboBox()
        for k, t in SENS_LIGNE.items():
            self.p_sens.addItem(t, k)
        self.p_sens.currentIndexChanged.connect(self._p_sens)
        self.r_sens = self._row(f, "Sens compté", self.p_sens)
        self.p_evt = QCheckBox("Événement à chaque passage")
        self.p_evt.toggled.connect(self._p_evt)
        self.r_evt = self._row(f, "", self.p_evt)
        self.p_inverser = QPushButton("Inverser A ↔ B")
        self.p_inverser.setObjectName("small")
        self.p_inverser.clicked.connect(self._inverser)
        self.r_inv = self._row(f, "", self.p_inverser)
        self.p_compte = QLabel()
        self.p_compte.setTextFormat(Qt.TextFormat.RichText)
        self.r_compte = self._row(f, "Compteurs", self.p_compte)
        return w

    @staticmethod
    def _row(f: QFormLayout, label: str, w: QWidget):
        f.addRow(label, w)
        return w

    def _barre_bas(self) -> QHBoxLayout:
        h = QHBoxLayout()
        self.b_vider = QPushButton("Tout effacer")
        self.b_vider.setObjectName("danger")
        self.b_vider.clicked.connect(self._clear)
        self.b_annuler_modif = QPushButton("↶")
        self.b_annuler_modif.setToolTip("Annuler (Ctrl+Z)")
        self.b_annuler_modif.clicked.connect(self._undo)
        self.b_retablir = QPushButton("↷")
        self.b_retablir.setToolTip("Rétablir (Ctrl+Y)")
        self.b_retablir.clicked.connect(self._redo)
        h.addWidget(self.b_vider)
        h.addSpacing(8)
        h.addWidget(self.b_annuler_modif)
        h.addWidget(self.b_retablir)
        h.addStretch(1)
        self.etat = QLabel()
        self.etat.setObjectName("muted")
        h.addWidget(self.etat)
        h.addSpacing(10)
        fermer = QPushButton("Fermer")
        fermer.clicked.connect(self.close)
        self.b_appliquer = QPushButton("Appliquer")
        self.b_appliquer.setToolTip("Mettre les changements en service sans fermer")
        self.b_appliquer.clicked.connect(self._appliquer)
        ok = QPushButton("Enregistrer")
        ok.setObjectName("primary")
        ok.clicked.connect(self._enregistrer)
        for b in (fermer, self.b_appliquer, ok):
            h.addWidget(b)
        return h

    def _raccourcis(self) -> None:
        for touche, fn in (("V", lambda: self._outil("select")), ("L", lambda: self._outil("line")),
                           ("P", lambda: self._outil("poly")), ("R", lambda: self._outil("rect")),
                           ("Delete", self._supprimer), ("Ctrl+Z", self._undo), ("Ctrl+Y", self._redo),
                           ("Ctrl+Shift+Z", self._redo), ("Ctrl+D", self._dupliquer), ("Ctrl+S", self._enregistrer),
                           ("Return", self._entree), ("Enter", self._entree), ("Backspace", self._retour)):
            s = QShortcut(QKeySequence(touche), self)
            s.setContext(Qt.ShortcutContext.WindowShortcut)
            s.activated.connect(fn)

    # ------------------------------------------------------------------ outils / clavier
    def _outil(self, t: str) -> None:
        if self.p_nom.hasFocus() and t != "select":
            return                                     # frappe dans le champ Nom : pas un raccourci
        self.canvas.set_tool(t)
        self.b_outils[t].setChecked(True)
        nouveau = t in ("poly", "rect")
        self.l_type.setVisible(nouveau)
        self.type_nouveau.setVisible(nouveau)
        self.consigne.setText(CONSIGNES[t])
        self.canvas.setFocus()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            if self.canvas.cancel_draft():
                return
            if self.canvas.selected is not None:
                self.canvas.select(None)
                return
            self.close()
            return
        super().keyPressEvent(e)

    def _entree(self) -> None:
        if not self.canvas.finish() and self.p_nom.hasFocus():
            self.p_nom.clearFocus()

    def _retour(self) -> None:
        if not self.p_nom.hasFocus():
            self.canvas.undo_point()

    # ------------------------------------------------------------------ direct
    def _tick(self, force: bool = False) -> None:
        self._n_tick += 1
        rt = self.core.sources.get(self.sid)
        if rt is None:
            self.b_direct.setEnabled(False)
            self.etat.setText("Source fermée : image figée")
            return
        if self.b_direct.isChecked() or force:
            frame = self.core.latest_frame(self.sid) if self.b_direct.isChecked() else None
            items = list(rt.last_overlay) if self.b_dets.isChecked() else []
            if frame is not None:
                self.canvas.set_image(to_qimage(frame), items)
            else:
                self.canvas.items = items if self.b_direct.isChecked() else []
                self.canvas.update()
        if self._n_tick % 5 == 0 or force:
            self._maj_compteurs()

    def _compteurs(self, nom: str) -> dict:
        rt = self.core.sources.get(self.sid)
        return (rt.manager.line_counts.get(nom) if rt else None) or {}

    def _maj_compteurs(self) -> None:
        sel = self.canvas.selected
        if sel and sel[0] == "ligne" and sel[1] < len(self.zones.lines):
            c = self._compteurs(self.zones.lines[sel[1]].name)
            if not c:
                self.p_compte.setText("<span style='color:#8b949e'>aucun passage</span>")
            else:
                def ligne(s):
                    p, v = c.get(s, [0, 0])
                    return f"<b>{s}</b> &nbsp;{p + v} &nbsp;<span style='color:#8b949e'>({p} pers. · {v} véh.)</span>"
                self.p_compte.setText("<br>".join(ligne(s) for s in ("A→B", "B→A")))
        for i in range(self.liste.count()):
            it = self.liste.item(i)
            kind, k = it.data(Qt.ItemDataRole.UserRole)
            if (kind == "ligne" and k < len(self.zones.lines)) or (kind == "zone" and k < len(self.zones.zones)):
                txt = self._texte_item(kind, k)
                if it.text() != txt:
                    self.liste.blockSignals(True)
                    it.setText(txt)
                    self.liste.blockSignals(False)

    # ------------------------------------------------------------------ liste
    def _items(self) -> list[tuple[str, int]]:
        return [("ligne", i) for i in range(len(self.zones.lines))] + [("zone", i) for i in range(len(self.zones.zones))]

    def _texte_item(self, kind: str, i: int) -> str:
        if kind == "ligne":
            l = self.zones.lines[i]
            c = self._compteurs(l.name)
            n = sum(sum(v) for v in c.values()) if c else 0
            return f"{l.name}  ·  Ligne  ·  {n} passage{'s' if n > 1 else ''}"
        z = self.zones.zones[i]
        txt = f"{z.name}  ·  {ZONE_INFOS.get(z.kind, (z.kind,))[0]}"
        rt = self.core.sources.get(self.sid)
        zc = rt.manager.zone_counts.get(z.name) if rt and z.kind not in ("roi",) else None
        if zc:
            txt += f"  ·  {sum(zc['ici'])} ici  ·  {sum(zc['entrees'])} entrée{'s' if sum(zc['entrees']) > 1 else ''}"
        return txt

    def _pastille(self, kind: str, i: int):
        from PySide6.QtGui import QIcon, QPixmap
        c = couleur_ligne(self.zones.lines[i]) if kind == "ligne" else couleur_zone(self.zones.zones[i].kind)
        pm = QPixmap(24, 24)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        if kind == "ligne":
            p.drawRoundedRect(QRectF(2, 9, 20, 6), 3, 3)
        else:
            p.drawRoundedRect(QRectF(3, 3, 18, 18), 5, 5)
        p.end()
        return QIcon(pm)

    def _refresh_list(self) -> None:
        self.liste.blockSignals(True)
        self.liste.clear()
        for kind, i in self._items():
            obj = self.zones.lines[i] if kind == "ligne" else self.zones.zones[i]
            it = QListWidgetItem(self._pastille(kind, i), self._texte_item(kind, i))
            it.setData(Qt.ItemDataRole.UserRole, (kind, i))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if obj.active else Qt.CheckState.Unchecked)
            it.setToolTip("Cocher / décocher pour activer ou désactiver")
            if not obj.active:
                it.setForeground(QBrush(QColor(current("muted"))))
            self.liste.addItem(it)
        sel = self.canvas.selected
        if sel in self._items():
            self.liste.setCurrentRow(self._items().index(sel))
        self.liste.blockSignals(False)
        vide = not self._items()
        self.b_vider.setEnabled(not vide)
        self.b_dup.setEnabled(sel is not None)
        self.b_sup.setEnabled(sel is not None)

    def _sel_from_list(self, row: int) -> None:
        it = self._items()
        self.canvas.select(it[row] if 0 <= row < len(it) else None)
        self._refresh_props()

    def _sel_from_canvas(self) -> None:
        sel = self.canvas.selected
        self.liste.blockSignals(True)
        self.liste.setCurrentRow(self._items().index(sel) if sel in self._items() else -1)
        self.liste.blockSignals(False)
        self.b_dup.setEnabled(sel is not None)
        self.b_sup.setEnabled(sel is not None)
        self._refresh_props()

    def _item_coche(self, it: QListWidgetItem) -> None:
        kind, i = it.data(Qt.ItemDataRole.UserRole)
        obj = self.zones.lines[i] if kind == "ligne" else self.zones.zones[i]
        on = it.checkState() == Qt.CheckState.Checked
        if obj.active != on:
            obj.active = on
            self._modif(liste=True)

    # ------------------------------------------------------------------ propriétés
    def _obj(self):
        sel = self.canvas.selected
        if sel is None:
            return None, None
        return sel[0], (self.zones.lines[sel[1]] if sel[0] == "ligne" else self.zones.zones[sel[1]])

    def _refresh_props(self) -> None:
        kind, obj = self._obj()
        if obj is None:
            self.props.setCurrentIndex(0)
            return
        self._maj_props = True
        self.props.setCurrentIndex(1)
        ligne = kind == "ligne"
        self.p_titre.setText("Ligne de comptage" if ligne else "Zone")
        self.p_nom.setText(obj.name)
        self.p_actif.setChecked(obj.active)
        self.p_pers.setChecked(0 in obj.classes)
        self.p_veh.setChecked(1 in obj.classes)
        f = self.props.widget(1).layout()
        for w, visible in ((self.r_type, not ligne), (self.r_sens, ligne), (self.r_evt, ligne), (self.r_inv, ligne),
                           (self.r_compte, ligne)):
            f.setRowVisible(w, visible)
        if ligne:
            self.p_sens.setCurrentIndex(max(0, self.p_sens.findData(obj.sens)))
            self.p_evt.setChecked(obj.evenement)
            self._maj_compteurs()
            f.setRowVisible(self.r_seuil, False)
            f.setRowVisible(self.r_classes, True)
        else:
            self.p_type.setCurrentIndex(max(0, self.p_type.findData(obj.kind)))
            unite = ZONE_INFOS.get(obj.kind, ("", None))[1]
            f.setRowVisible(self.r_seuil, unite is not None)
            if unite:
                self.p_seuil.setSuffix(f" {unite}")
                self.p_seuil.setValue(max(1.0, obj.seuil))
            f.setRowVisible(self.r_classes, obj.kind in ("interdite", "comptage"))
        self._maj_props = False

    def _p_nom(self) -> None:
        kind, obj = self._obj()
        nom = self.p_nom.text().strip()
        if obj is None or self._maj_props or not nom or nom == obj.name:
            return
        autres = {o.name for o in (self.zones.lines if kind == "ligne" else self.zones.zones) if o is not obj}
        obj.name = nom_unique(nom, autres)
        self.p_nom.setText(obj.name)
        self._modif(liste=True)

    def _p_actif(self, on: bool) -> None:
        kind, obj = self._obj()
        if obj is not None and not self._maj_props and obj.active != on:
            obj.active = on
            self._modif(liste=True)

    def _p_type(self) -> None:
        kind, obj = self._obj()
        k = self.p_type.currentData()
        if obj is None or self._maj_props or kind != "zone" or k == obj.kind:
            return
        _nom, unite, seuil, classes = ZONE_INFOS[k]
        obj.kind, obj.classes = k, list(classes)
        if unite:
            obj.seuil = seuil
        self._modif(liste=True, props=True)

    def _p_seuil(self, v: float) -> None:
        kind, obj = self._obj()
        if obj is not None and not self._maj_props and kind == "zone" and obj.seuil != v:
            obj.seuil = float(v)
            self._modif()

    def _p_classes(self) -> None:
        kind, obj = self._obj()
        if obj is None or self._maj_props:
            return
        cls = [c for c, b in ((0, self.p_pers), (1, self.p_veh)) if b.isChecked()]
        if not cls:                                  # au moins une classe
            self._refresh_props()
            return
        obj.classes = cls
        self._modif()

    def _p_sens(self) -> None:
        kind, obj = self._obj()
        if obj is not None and not self._maj_props and kind == "ligne":
            obj.sens = self.p_sens.currentData()
            self._modif()

    def _p_evt(self, on: bool) -> None:
        kind, obj = self._obj()
        if obj is not None and not self._maj_props and kind == "ligne":
            obj.evenement = on
            self._modif()

    def _inverser(self) -> None:
        kind, obj = self._obj()
        if kind == "ligne":
            obj.p1, obj.p2 = obj.p2, obj.p1
            obj.sens = {"AB": "BA", "BA": "AB"}.get(obj.sens, obj.sens)
            self._modif(props=True)

    # ------------------------------------------------------------------ actions
    def _menu(self, gpos) -> None:
        kind, obj = self._obj()
        if obj is None:
            return
        m = QMenu(self)
        m.addAction("Désactiver" if obj.active else "Activer", lambda: self._basculer_actif())
        if kind == "ligne":
            m.addAction("Inverser A ↔ B", self._inverser)
        else:
            sous = m.addMenu("Type")
            for k, (nom, *_r) in ZONE_INFOS.items():
                a = sous.addAction(nom, lambda k=k: self._changer_type(k))
                a.setCheckable(True)
                a.setChecked(k == obj.kind)
        m.addAction("Dupliquer", self._dupliquer)
        m.addSeparator()
        m.addAction("Supprimer", self._supprimer)
        m.exec(gpos)

    def _basculer_actif(self) -> None:
        kind, obj = self._obj()
        if obj is not None:
            obj.active = not obj.active
            self._modif(liste=True, props=True)

    def _changer_type(self, k: str) -> None:
        self.p_type.setCurrentIndex(self.p_type.findData(k))

    def _dupliquer(self) -> None:
        kind, obj = self._obj()
        if obj is None:
            return
        d = deepcopy(obj)
        decal = lambda p: (min(p[0] + 0.03, 1.0), min(p[1] + 0.03, 1.0))   # noqa: E731
        if kind == "ligne":
            d.p1, d.p2 = decal(d.p1), decal(d.p2)
            d.name = nom_unique(obj.name, {l.name for l in self.zones.lines})
            self.zones.lines.append(d)
            self.canvas.select(("ligne", len(self.zones.lines) - 1))
        else:
            d.points = [decal(p) for p in d.points]
            d.name = nom_unique(obj.name, {z.name for z in self.zones.zones})
            self.zones.zones.append(d)
            self.canvas.select(("zone", len(self.zones.zones) - 1))
        self._modif(liste=True, props=True)

    def _supprimer(self) -> None:
        if self.p_nom.hasFocus():
            return
        sel = self.canvas.selected
        if sel is None:
            return
        (self.zones.lines if sel[0] == "ligne" else self.zones.zones).pop(sel[1])
        self.canvas.select(None)
        self._modif(liste=True, props=True)

    def _clear(self) -> None:
        if QMessageBox.question(self, "Zones", "Effacer toutes les lignes et zones de cette source ?") \
                == QMessageBox.StandardButton.Yes:
            self.zones.lines.clear()
            self.zones.zones.clear()
            self.canvas.select(None)
            self._modif(liste=True, props=True)

    def _created(self, kind: str, i: int) -> None:
        self._outil("select")
        self.canvas.select((kind, i))
        self._modif(liste=True, props=True)
        self.p_nom.setFocus()
        self.p_nom.selectAll()

    def _edited(self) -> None:
        self._modif()

    # ------------------------------------------------------------------ historique
    def _modif(self, liste: bool = False, props: bool = False) -> None:
        self._histo.append(deepcopy(self.zones))
        self._histo = self._histo[-100:]
        self._futur.clear()
        if liste:
            self._refresh_list()
        if props:
            self._refresh_props()
        self.canvas.update()
        self._titre()

    def _restaurer(self, z: SourceZones) -> None:
        self.zones = deepcopy(z)
        self.canvas.z = self.zones
        if self.canvas.selected not in self._items():
            self.canvas.selected = None
        self._refresh_list()
        self._refresh_props()
        self.canvas.update()
        self._titre()

    def _undo(self) -> None:
        if self.p_nom.hasFocus() or self.canvas.cancel_draft() or len(self._histo) < 2:
            return
        self._futur.append(self._histo.pop())
        self._restaurer(self._histo[-1])

    def _redo(self) -> None:
        if self.p_nom.hasFocus() or not self._futur:
            return
        self._histo.append(self._futur.pop())
        self._restaurer(self._histo[-1])

    # ------------------------------------------------------------------ enregistrement
    def _etat(self) -> dict:
        return deepcopy(self.zones.to_dict())

    def _modifie(self) -> bool:
        return self._etat() != self._applique

    def _titre(self) -> None:
        m = self._modifie()
        self.setWindowTitle(f"Zones et lignes — {self.nom_source}" + ("  •  modifications non appliquées" if m else ""))
        self.b_appliquer.setEnabled(m)
        self.b_annuler_modif.setEnabled(len(self._histo) > 1)
        self.b_retablir.setEnabled(bool(self._futur))
        n_l, n_z = len(self.zones.lines), len(self.zones.zones)
        self.etat.setText(f"{n_l} ligne{'s' if n_l > 1 else ''} · {n_z} zone{'s' if n_z > 1 else ''}")

    def _appliquer(self) -> bool:
        self._p_nom()
        if self.sid not in self.core.sources:
            QMessageBox.warning(self, "Zones", "La source a été fermée : les changements ne peuvent plus être appliqués.")
            return False
        self.core.set_zones(self.sid, deepcopy(self.zones))
        self._applique = self._etat()
        self._titre()
        return True

    def _enregistrer(self) -> None:
        if self._appliquer():
            self._applique = self._etat()
            self.close()

    def closeEvent(self, e) -> None:
        if self._modifie() and self.sid in self.core.sources:
            r = QMessageBox.question(self, "Zones et lignes", "Appliquer les modifications avant de fermer ?",
                                     QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                     | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save)
            if r == QMessageBox.StandardButton.Cancel:
                e.ignore()
                return
            if r == QMessageBox.StandardButton.Save:
                self.core.set_zones(self.sid, deepcopy(self.zones))
        self.timer.stop()
        super().closeEvent(e)
