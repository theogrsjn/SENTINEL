"""Affichage vidéo : image redimensionnée sans déformation, zoom à la molette, déplacement à la souris,
clic sur une personne ou un véhicule pour ouvrir sa fiche."""
from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QGridLayout, QSizePolicy, QWidget

from .widgets import ETATS

PLEIN = (0.0, 0.0, 1.0, 1.0)


class VideoView(QWidget):
    """Vue d'une source. Zoom à la molette (vers le pointeur), déplacement en glissant ; la partie zoomée est
    dessinée par le cœur à la taille de l'écran (textes nets, objets agrandis) et une mini-carte, en haut à droite,
    montre où l'on se trouve dans l'image (clic ou glisser dessus pour s'y déplacer ; double-clic ou touche 0 :
    vue entière ; + et - : zoom au clavier). Dans une mosaïque, un petit bouton en haut à droite agrandit la vidéo
    seule (1×1) ; le même bouton la réduit pour revenir à la mosaïque précédente."""
    double_clicked = Signal(int)
    expand_clicked = Signal(int)                   # bouton agrandir / réduire du coin
    clicked = Signal(int)
    object_clicked = Signal(int, float, float)     # vue, x et y du clic dans l'image (0..1)
    ZOOM_MAX = 10.0

    def __init__(self, index: int, parent=None):
        super().__init__(parent)
        self.index = index
        self.sid: int | None = None
        self.title = ""
        self.state = "arrete"
        self.msg = ""
        self.image: QImage | None = None
        self.image_region = PLEIN        # partie de l'image complète que montre self.image (0..1)
        self.full_size = (16, 9)         # taille de l'image complète (proportions)
        self.thumb: QImage | None = None  # vignette de l'image complète (mini-carte)
        self.zoom = 1.0
        self.center = QPointF(0.5, 0.5)
        self._drag = None
        self._map_drag = False
        self._press = None
        self._hover_t = 0.0
        self.hit_fn = None               # (sid, nx, ny) -> bool : un objet est-il sous la souris ?
        self.selected = False
        self.recording = False
        self.replay = ""                 # texte du badge de relecture (vide = direct)
        self.expand_mode = ""            # "" (pas de bouton), "agrandir" (en mosaïque) ou "reduire" (vue agrandie)
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)   # touches 0, + et - pour le zoom
        self._click = QTimer(self)       # clic simple différé : un double-clic (agrandir) ne doit pas ouvrir de fiche
        self._click.setSingleShot(True)
        self._click.timeout.connect(self._emit_click)
        self._click_pos: tuple[float, float] | None = None

    def assign(self, sid: int | None, title: str = "") -> None:
        self.sid, self.title, self.image, self.thumb = sid, title, None, None
        self.image_region = PLEIN
        self.zoom, self.center = 1.0, QPointF(0.5, 0.5)
        self.update()

    def set_image(self, img) -> None:
        """QImage de l'image complète (relecture) ou ViewImage du cœur (partie zoomée + vignette)."""
        if hasattr(img, "image"):
            self.image = img.image
            self.image_region = tuple(img.region) if img.region is not None else PLEIN
            self.full_size = img.full
            if img.thumb is not None:
                self.thumb = img.thumb
        else:
            self.image, self.image_region = img, PLEIN
            if img is not None and not img.isNull():
                self.full_size = (img.width(), img.height())
                self.thumb = None                # la mini-carte reprend l'image elle-même
        self.update()

    def set_state(self, state: str, msg: str = "") -> None:
        self.state, self.msg = state, msg
        self.update()

    # ------------------------------------------------------------------ géométrie
    def region(self) -> tuple[float, float, float, float]:
        """Partie visible de l'image complète, en coordonnées 0..1 (x0, y0, x1, y1)."""
        if self.zoom <= 1.0001:
            return PLEIN
        d = 0.5 / self.zoom
        cx = min(max(self.center.x(), d), 1 - d)
        cy = min(max(self.center.y(), d), 1 - d)
        return (round(cx - d, 4), round(cy - d, 4), round(cx + d, 4), round(cy + d, 4))

    def _dst(self) -> QRectF:
        """Rectangle de la vue occupé par l'image (proportions de l'image complète, sans déformation)."""
        iw, ih = max(self.full_size[0], 1), max(self.full_size[1], 1)
        W, H = self.width(), self.height()
        s = min(W / iw, H / ih)
        return QRectF((W - iw * s) / 2, (H - ih * s) / 2, iw * s, ih * s)

    def render_target(self) -> tuple[int, int, tuple]:
        """Ce que le cœur doit dessiner pour cette vue : taille à l'écran (pixels physiques) et partie zoomée."""
        dpr = self.devicePixelRatioF()
        d = self._dst() if self.image is not None else QRectF(self.rect())
        return max(16, int(d.width() * dpr)), max(16, int(d.height() * dpr)), self.region()

    def _clamp_center(self) -> None:
        d = 0.5 / self.zoom
        self.center = QPointF(min(max(self.center.x(), d), 1 - d), min(max(self.center.y(), d), 1 - d))

    def _btn_rect(self) -> QRectF | None:
        """Bouton agrandir / réduire, en haut à droite (seulement si une source est affichée)."""
        if not self.expand_mode or self.sid is None:
            return None
        return QRectF(self.width() - 36, 8, 28, 28)

    def _paint_btn(self, p: QPainter) -> None:
        r = self._btn_rect()
        if r is None:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.setBrush(QColor(0, 0, 0, 165))
        p.drawRoundedRect(r, 6, 6)
        p.setPen(QPen(QColor("#ffffff"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        c, a, b = r.center(), 8.0, 3.5          # quatre coins : vers l'extérieur (agrandir) ou l'intérieur (réduire)
        for sx in (-1, 1):
            for sy in (-1, 1):
                if self.expand_mode == "agrandir":
                    x, y = c.x() + sx * a, c.y() + sy * a
                    p.drawLine(QPointF(x, y), QPointF(x - sx * b, y))
                    p.drawLine(QPointF(x, y), QPointF(x, y - sy * b))
                else:
                    x, y = c.x() + sx * (a - b), c.y() + sy * (a - b)
                    p.drawLine(QPointF(x, y), QPointF(x + sx * b, y))
                    p.drawLine(QPointF(x, y), QPointF(x, y + sy * b))
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _map_rect(self) -> QRectF | None:
        """Emplacement de la mini-carte (en haut à droite, sous le badge de relecture s'il y en a un)."""
        if self.zoom <= 1.01 or self.image is None:
            return None
        iw, ih = max(self.full_size[0], 1), max(self.full_size[1], 1)
        w = min(220.0, max(110.0, self.width() * 0.22))
        h = w * ih / iw
        if h > self.height() * 0.4:
            h = self.height() * 0.4
            w = h * iw / ih
        y = 44.0 if (self.replay or self._btn_rect() is not None) else 10.0
        return QRectF(self.width() - w - 10, y, w, h)

    # ------------------------------------------------------------------ dessin
    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0b0d10"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.image is not None and not self.image.isNull():
            self._paint_image(p)
        else:
            p.setPen(QColor("#5c6370"))
            f = QFont(self.font())
            f.setPointSize(11)
            p.setFont(f)
            txt = "Aucune source" if self.sid is None else ETATS.get(self.state, (self.state, ""))[0]
            if self.msg and self.sid is not None:
                txt += f"\n{self.msg}"
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, txt)
        if self.sid is not None:
            etiquette, col = ETATS.get(self.state, (self.state, "#8b949e"))
            texte = f"  {self.title}   ●  {etiquette}" + ("   ⏺ REC" if self.recording else "") + (
                f"   zoom ×{self.zoom:.1f}  (touche 0 : vue entière)" if self.zoom > 1.01 else "")
            p.fillRect(QRectF(0, self.height() - 24, self.width(), 24), QColor(0, 0, 0, 150))
            p.setPen(QColor(col))
            p.drawText(QRectF(6, self.height() - 24, self.width() - 12, 24), Qt.AlignmentFlag.AlignVCenter, texte)
        if self.replay and self.sid is not None:
            f = QFont(self.font())
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(self.replay) + 20
            dx = 36 if self._btn_rect() is not None else 0        # à gauche du bouton agrandir / réduire
            r = QRectF(self.width() - w - 10 - dx, 10, w, 24)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(210, 153, 34, 220))
            p.drawRoundedRect(r, 12, 12)
            p.setPen(QColor("#12151a"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.replay)
            p.setBrush(Qt.BrushStyle.NoBrush)
        self._paint_map(p)
        self._paint_btn(p)
        if self.selected:
            p.setPen(QColor("#2f81f7"))
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()

    def _paint_image(self, p: QPainter) -> None:
        """Partie voulue (zoom actuel) prise dans l'image reçue, qui peut couvrir une autre région le temps que le
        cœur redessine (une image plus tard) : on montre ce qu'on a, sans attendre."""
        dst = self._dst()
        rx0, ry0, rx1, ry1 = self.region()
        ix0, iy0, ix1, iy1 = self.image_region
        ax0, ay0, ax1, ay1 = max(rx0, ix0), max(ry0, iy0), min(rx1, ix1), min(ry1, iy1)
        couvre = ax0 <= rx0 and ay0 <= ry0 and ax1 >= rx1 and ay1 >= ry1
        if not couvre and self.thumb is not None and not self.thumb.isNull():
            # dézoom avant la prochaine image (source en pause, mode « images analysées ») : la vignette comble
            tw, th = self.thumb.width(), self.thumb.height()
            p.drawImage(dst, self.thumb, QRectF(rx0 * tw, ry0 * th, (rx1 - rx0) * tw, (ry1 - ry0) * th))
        if ax1 <= ax0 or ay1 <= ay0:
            return
        iw, ih = self.image.width(), self.image.height()
        src = QRectF((ax0 - ix0) / (ix1 - ix0) * iw, (ay0 - iy0) / (iy1 - iy0) * ih,
                     (ax1 - ax0) / (ix1 - ix0) * iw, (ay1 - ay0) / (iy1 - iy0) * ih)
        cible = QRectF(dst.x() + (ax0 - rx0) / (rx1 - rx0) * dst.width(),
                       dst.y() + (ay0 - ry0) / (ry1 - ry0) * dst.height(),
                       (ax1 - ax0) / (rx1 - rx0) * dst.width(), (ay1 - ay0) / (ry1 - ry0) * dst.height())
        p.drawImage(cible, self.image, src)

    def _paint_map(self, p: QPainter) -> None:
        r = self._map_rect()
        if r is None:
            return
        vign = self.thumb if self.thumb is not None else (self.image if self.image_region == PLEIN else None)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(255, 255, 255, 160))
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRect(r.adjusted(-2, -2, 2, 2))
        if vign is not None and not vign.isNull():
            p.setOpacity(0.85)
            p.drawImage(r, vign)
            p.setOpacity(1.0)
        x0, y0, x1, y1 = self.region()
        vue = QRectF(r.x() + x0 * r.width(), r.y() + y0 * r.height(), (x1 - x0) * r.width(), (y1 - y0) * r.height())
        p.setBrush(QColor(255, 255, 255, 40))
        p.setPen(QPen(QColor("#f2cc60"), 2))
        p.drawRect(vue)
        p.setBrush(Qt.BrushStyle.NoBrush)

    # ----------------------------------------------------------- interactions
    def _set_zoom(self, z: float, pos: QPointF | None = None) -> None:
        """Nouveau zoom ; le point de l'image sous le pointeur reste sous le pointeur."""
        z = min(max(z, 1.0), self.ZOOM_MAX)
        n = self.norm_pos(pos) if pos is not None else None
        if n is not None and z > 1.0:
            dst = self._dst()
            fx, fy = (pos.x() - dst.x()) / dst.width(), (pos.y() - dst.y()) / dst.height()
            self.zoom = z
            self.center = QPointF(n[0] + (0.5 - fx) / z, n[1] + (0.5 - fy) / z)
        else:
            self.zoom = z
        if self.zoom <= 1.0001:
            self.zoom, self.center = 1.0, QPointF(0.5, 0.5)
        self._clamp_center()
        self.update()

    def wheelEvent(self, e):
        if self.image is None:
            return
        self._set_zoom(self.zoom * (1.25 if e.angleDelta().y() > 0 else 0.8), e.position())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_0 and self.zoom > 1.0:
            self._set_zoom(1.0)
        elif e.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self._set_zoom(self.zoom * 1.25)
        elif e.key() == Qt.Key.Key_Minus:
            self._set_zoom(self.zoom * 0.8)
        else:
            super().keyPressEvent(e)

    def norm_pos(self, pos: QPointF) -> tuple[float, float] | None:
        """Position du pointeur dans l'image complète, en coordonnées normalisées (0..1), zoom compris."""
        if self.image is None or self.image.isNull():
            return None
        dst = self._dst()
        if not dst.contains(pos) or dst.width() <= 0 or dst.height() <= 0:
            return None
        x0, y0, x1, y1 = self.region()
        return (x0 + (pos.x() - dst.x()) / dst.width() * (x1 - x0),
                y0 + (pos.y() - dst.y()) / dst.height() * (y1 - y0))

    def _center_on_map(self, pos: QPointF) -> None:
        r = self._map_rect()
        if r is not None and r.width() > 0:
            self.center = QPointF((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())
            self._clamp_center()
            self.update()

    def mousePressEvent(self, e):
        self.clicked.emit(self.index)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        b = self._btn_rect()
        if e.button() == Qt.MouseButton.LeftButton and b is not None and b.contains(e.position()):
            self._press = None
            self.expand_clicked.emit(self.index)
            return
        self._press = e.position()
        r = self._map_rect()
        if e.button() == Qt.MouseButton.LeftButton and r is not None and r.contains(e.position()):
            self._map_drag = True                  # clic sur la mini-carte : on s'y déplace
            self._press = None
            self._center_on_map(e.position())
            return
        if e.button() == Qt.MouseButton.LeftButton and self.zoom > 1.0:
            self._drag = (e.position(), QPointF(self.center))

    def mouseMoveEvent(self, e):
        if self._map_drag:
            self._center_on_map(e.position())
            return
        if self._drag and self.image is not None:
            (p0, c0) = self._drag
            d = e.position() - p0
            dst = self._dst()
            self.center = QPointF(c0.x() - d.x() / dst.width() / self.zoom, c0.y() - d.y() / dst.height() / self.zoom)
            self._clamp_center()
            self.update()
            return
        b = self._btn_rect()
        if b is not None and b.contains(e.position()):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip("Agrandir cette vidéo seule (1×1)" if self.expand_mode == "agrandir"
                            else "Réduire : revenir à la mosaïque")
            return
        now = time.monotonic()                     # curseur « main » au-dessus d'un objet (vérifié 15 fois/s)
        if self.hit_fn is not None and self.sid is not None and now - self._hover_t > 0.066:
            self._hover_t = now
            r = self._map_rect()
            if r is not None and r.contains(e.position()):
                self.setCursor(Qt.CursorShape.CrossCursor)
                self.setToolTip("Mini-carte : clic ou glisser pour se déplacer, double-clic pour revenir à ×1")
                return
            n = self.norm_pos(e.position())
            dessus = bool(n and self.hit_fn(self.sid, *n))
            self.setCursor(Qt.CursorShape.PointingHandCursor if dessus else
                           (Qt.CursorShape.OpenHandCursor if self.zoom > 1.0 else Qt.CursorShape.ArrowCursor))
            self.setToolTip("Clic : fiche de cet objet" if dessus else "")

    def mouseReleaseEvent(self, e):
        self._drag = None
        if self._map_drag:
            self._map_drag = False
            return
        if e.button() != Qt.MouseButton.LeftButton or self._press is None or self.sid is None:
            return
        if (e.position() - self._press).manhattanLength() > 6:      # c'était un déplacement de l'image zoomée
            return
        n = self.norm_pos(e.position())
        if n is not None:
            self._click_pos = n
            self._click.start(QApplication.doubleClickInterval())

    def _emit_click(self) -> None:
        if self._click_pos is not None:
            self.object_clicked.emit(self.index, *self._click_pos)
            self._click_pos = None

    def mouseDoubleClickEvent(self, e):
        self._click.stop()
        self._click_pos = None
        b = self._btn_rect()
        if b is not None and b.contains(e.position()):
            return                                 # double-clic sur le bouton : déjà traité au premier clic
        r = self._map_rect()
        if r is not None and r.contains(e.position()):
            self._set_zoom(1.0)                    # double-clic sur la mini-carte : vue entière
            return
        self.double_clicked.emit(self.index)


MATRICES = [(1, 1), (1, 2), (2, 2), (2, 3), (3, 3), (3, 4), (4, 4)]   # (lignes, colonnes)
MAX_VUES = 16


def parse_matrice(txt) -> tuple[int, int]:
    """« 3x4 » → (3, 4) ; accepte aussi les anciennes valeurs 1 / 4 des paramètres."""
    if isinstance(txt, int) or str(txt).isdigit():
        return (2, 2) if int(txt) == 4 else (1, 1)
    try:
        r, c = (int(x) for x in str(txt).lower().replace("×", "x").split("x"))
        if 1 <= r <= 4 and 1 <= c <= 4:
            return r, c
    except ValueError:
        pass
    return 1, 1


def matrice_pour(n: int) -> tuple[int, int]:
    """Plus petite matrice de la liste qui contient n vues."""
    return next((m for m in MATRICES if m[0] * m[1] >= n), MATRICES[-1])


class VideoGrid(QWidget):
    """Mosaïque de lignes × colonnes vues (1×1 à 4×4) ; une vue peut être agrandie seule (bouton du coin ou
    double-clic), puis réduite pour revenir à la même mosaïque."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.views = [VideoView(i) for i in range(MAX_VUES)]
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(4)
        self.rows, self.cols = 1, 1
        self.focus: int | None = None
        self.current = 0
        for v in self.views:
            v.setMinimumSize(160, 90)              # 4 colonnes doivent tenir sans élargir la fenêtre
            v.clicked.connect(self.select)
            v.expand_clicked.connect(self.toggle_focus)
        self.apply()

    @property
    def capacity(self) -> int:
        return self.rows * self.cols

    @property
    def layout_n(self) -> int:                     # compatibilité : nombre de vues affichées
        return self.capacity

    @property
    def matrice(self) -> str:
        return f"{self.rows}x{self.cols}"

    def select(self, i: int) -> None:
        self.current = i
        for v in self.views:
            v.selected = v.index == i and self.capacity > 1
            v.update()

    def set_layout(self, rows: int, cols: int | None = None) -> None:
        if cols is None:                           # ancien appel set_layout(1 | 4)
            rows, cols = parse_matrice(rows)
        cur = self.views[self.current]
        self.rows, self.cols, self.focus = rows, cols, None
        # les vues occupées passent devant : aucune source ne disparaît en réduisant la matrice (si elle tient)
        self.views.sort(key=lambda v: v.sid is None)
        for i, v in enumerate(self.views):
            v.index = i
        self.current = cur.index if cur.index < self.capacity else 0
        self.apply()

    def toggle_focus(self, i: int) -> None:
        self.focus = None if self.focus == i else i
        self.apply()

    def apply(self) -> None:
        for v in self.views:
            self.grid.removeWidget(v)
            v.hide()
        for k in range(4):
            self.grid.setRowStretch(k, 0)
            self.grid.setColumnStretch(k, 0)
        if self.focus is not None:
            self.grid.addWidget(self.views[self.focus], 0, 0)
            self.views[self.focus].show()
            self.grid.setRowStretch(0, 1)
            self.grid.setColumnStretch(0, 1)
        elif self.capacity == 1:
            self.grid.addWidget(self.views[self.current], 0, 0)
            self.views[self.current].show()
            self.grid.setRowStretch(0, 1)
            self.grid.setColumnStretch(0, 1)
        else:
            for i in range(self.capacity):
                v = self.views[i]
                self.grid.addWidget(v, i // self.cols, i % self.cols)
                v.show()
            for k in range(self.rows):
                self.grid.setRowStretch(k, 1)
            for k in range(self.cols):
                self.grid.setColumnStretch(k, 1)
        for v in self.views:
            v.expand_mode = ("reduire" if self.focus == v.index else
                             "agrandir" if self.focus is None and self.capacity > 1 else "")
            v.update()
        self.select(self.current)

    def view_for(self, sid: int) -> VideoView | None:
        return next((v for v in self.views if v.sid == sid), None)

    def used(self) -> int:
        return sum(v.sid is not None for v in self.views)

    def hidden_sources(self) -> int:
        """Sources ouvertes qui ne tiennent pas dans la matrice (toujours analysées, mais non affichées)."""
        if self.capacity == 1:
            return 0
        return sum(v.sid is not None for v in self.views[self.capacity:])

    def free_view(self) -> VideoView | None:
        """Vue libre parmi celles affichées (None si la matrice est pleine)."""
        if self.capacity == 1:
            return self.views[self.current] if self.views[self.current].sid is None else None
        return next((v for v in self.views[:self.capacity] if v.sid is None), None)
