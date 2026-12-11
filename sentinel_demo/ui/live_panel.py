"""Listes de véhicules et de personnes vus (réutilisées par les blocs Temps réel, Véhicules et Personnes).

Bloc « Temps réel » :
- « Tout » : les deux listes l'une sous l'autre, en lignes compactes.
- « Véhicules » / « Personnes » (ou bouton ⤢ d'une liste) : une seule liste, en grandes vignettes.
- Double-clic sur un véhicule : fiche complète. Double-clic sur une personne : vignette agrandie.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QPushButton, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout,
                               QWidget)

from ..utils.qt import pixmap
from .style import current
from .widgets import duree, hms

R_ID, R_SRC, R_THUMB, R_INFO = (Qt.ItemDataRole.UserRole + i for i in range(4))
MAX_ITEMS = 150
# vignette en mode compact (l × h) ; carte en mode grandes vignettes (l × h) et hauteur de l'image dans la carte
COMPACT = {"veh": QSize(66, 42), "pers": QSize(32, 44)}
CARTE = {"veh": (QSize(224, 196), 146), "pers": (QSize(136, 228), 172)}
LIGNE_H = 52


def _titre(kind: str, info: dict) -> str:
    if kind == "veh":
        ident = f"#{info['gid']}" if info.get("gid") else info.get("label", "")
        return " ".join(x for x in (ident, info.get("couleur", "")) if x) or "Véhicule"
    if info.get("gid"):
        return f"P#{info['gid']}"
    return f"Personne {info.get('label', '')}".strip()


def _etat(kind: str, info: dict) -> tuple[str, bool]:
    """(texte, présent ?)"""
    if info.get("present"):
        return ("présent" if kind == "veh" else "présente"), True
    d = info.get("duree") or (((info.get("sortie") or 0) - (info.get("entree") or 0)) or None)
    return duree(d), False


class FeedDelegate(QStyledItemDelegate):
    """Dessine chaque élément : ligne compacte (vignette + 2 lignes) ou carte (grande vignette + 2 lignes)."""

    def __init__(self, feed: "FeedList"):
        super().__init__(feed)
        self.feed = feed

    def sizeHint(self, opt, idx) -> QSize:
        if self.feed.large:
            return CARTE[self.feed.kind][0]
        return QSize(max(opt.rect.width(), 160), LIGNE_H)

    def paint(self, p: QPainter, opt, idx) -> None:
        kind, large = self.feed.kind, self.feed.large
        info = idx.data(R_INFO) or {}
        icon = idx.data(Qt.ItemDataRole.DecorationRole)
        r = QRectF(opt.rect).adjusted(3, 2, -3, -2)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        sel = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        if sel or hover or large:
            p.setPen(QColor(current("accent")) if sel else QColor(current("border")))
            p.setBrush(QColor(current("sel")) if sel else QColor(current("panel2" if hover else "panel")))
            p.drawRoundedRect(r, 8, 8)
        if large:
            th = CARTE[kind][1]
            thumb = QRectF(r.left() + 6, r.top() + 6, r.width() - 12, th)
            txt = QRectF(r.left() + 8, thumb.bottom() + 4, r.width() - 16, r.bottom() - thumb.bottom() - 6)
        else:
            c = COMPACT[kind]
            thumb = QRectF(r.left() + 6, r.top() + (r.height() - c.height()) / 2, c.width(), c.height())
            txt = QRectF(thumb.right() + 10, r.top() + 4, r.right() - thumb.right() - 16, r.height() - 8)
        self._thumb(p, thumb, icon, kind)

        titre = _titre(kind, info)
        etat, present = _etat(kind, info)
        f1 = QFont(opt.font)
        f1.setPointSizeF(9.5)
        f1.setBold(True)
        f2 = QFont(opt.font)
        f2.setPointSizeF(8.5)
        m1, m2 = QFontMetrics(f1), QFontMetrics(f2)
        align = Qt.AlignmentFlag.AlignHCenter if large else Qt.AlignmentFlag.AlignLeft
        h1 = m1.height()
        # ligne 1 : titre (+ étoile « déjà vu »)
        etoile = "  ★" if info.get("deja_vu") else ""
        p.setFont(f1)
        p.setPen(QColor(current("text")))
        t1 = m1.elidedText(titre, Qt.TextElideMode.ElideRight, int(txt.width() - m1.horizontalAdvance(etoile)))
        l1 = QRectF(txt.left(), txt.top(), txt.width(), h1)
        if etoile:
            w = m1.horizontalAdvance(t1 + etoile)
            x0 = txt.left() + ((txt.width() - w) / 2 if large else 0)
            p.drawText(QRectF(x0, l1.top(), w, h1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t1)
            p.setPen(QColor(current("warn")))
            p.drawText(QRectF(x0 + m1.horizontalAdvance(t1), l1.top(), m1.horizontalAdvance(etoile) + 2, h1),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, etoile)
        else:
            p.drawText(l1, align | Qt.AlignmentFlag.AlignVCenter, t1)
        # ligne 2 : heure · état (vert si présent) · source
        p.setFont(f2)
        morceaux = [(hms(info.get("entree")), current("muted")),
                    (("● " if present else "") + etat, current("ok") if present else current("muted"))]
        if not large and info.get("source"):
            morceaux.append((info["source"], current("muted")))
        sep = "  ·  "
        total = m2.horizontalAdvance(sep.join(t for t, _ in morceaux))
        x = txt.left() + ((txt.width() - total) / 2 if large else 0)
        y = l1.bottom() + 2
        for i, (t, col) in enumerate(morceaux):
            if i:
                p.setPen(QColor(current("muted")))
                p.drawText(QRectF(x, y, m2.horizontalAdvance(sep) + 1, m2.height()), Qt.AlignmentFlag.AlignLeft, sep)
                x += m2.horizontalAdvance(sep)
            reste = txt.right() - x
            if reste <= 8:
                break
            t = m2.elidedText(t, Qt.TextElideMode.ElideRight, int(reste))
            p.setPen(QColor(col))
            p.drawText(QRectF(x, y, reste, m2.height()), Qt.AlignmentFlag.AlignLeft, t)
            x += m2.horizontalAdvance(t)
        p.restore()

    @staticmethod
    def _thumb(p: QPainter, rect: QRectF, icon, kind: str) -> None:
        path = QPainterPath()
        path.addRoundedRect(rect, 6, 6)
        p.save()
        p.setClipPath(path)
        p.fillRect(rect, QColor("#0b0d10"))
        pm = icon.pixmap(QSize(int(rect.width() * 2), int(rect.height() * 2))) if isinstance(icon, QIcon) and not icon.isNull() else None
        if pm is not None and not pm.isNull():
            s = max(rect.width() / pm.width(), rect.height() / pm.height())      # remplit la case (recadrage centré)
            w, h = pm.width() * s, pm.height() * s
            p.drawPixmap(QRectF(rect.center().x() - w / 2, rect.center().y() - h / 2, w, h), pm, QRectF(pm.rect()))
        else:
            p.setPen(QColor(current("muted")))
            f = QFont(p.font())
            f.setPointSizeF(max(9.0, rect.height() / 3))
            p.setFont(f)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "🚗" if kind == "veh" else "🚶")
        p.restore()


class PersonDialog(QDialog):
    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Personne")
        lay = QVBoxLayout(self)
        img = QLabel()
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = pixmap(info.get("photo") or info.get("vignette"), 360)
        if pm:
            img.setPixmap(pm)
        else:
            img.setText("Pas de vignette (option « Garder les photos des personnes » dans Paramètres → Données)")
            img.setWordWrap(True)
        lay.addWidget(img)
        t = QLabel(f"<b>{info.get('source', '')}</b> · piste {info.get('label', '')}<br>"
                   f"entrée {hms(info.get('entree'), date=True)} · présence {duree(info.get('duree'))}<br>"
                   "<span style='color:#8b949e'>Les personnes sont seulement comptées : aucune ré-identification.</span>")
        t.setWordWrap(True)
        lay.addWidget(t)
        b = QPushButton("Fermer")
        b.clicked.connect(self.accept)
        lay.addWidget(b)


class FeedList(QWidget):
    """Liste compacte (ou grandes vignettes) de véhicules (kind="veh") ou de personnes (kind="pers")."""
    expand = Signal(str)
    passage_clicked = Signal(str)
    person_clicked = Signal(dict)            # fiche de la personne (mise en relief, extraits)
    vehicle_clicked = Signal(dict)           # fiche du véhicule (mise en relief, extraits, toutes caméras)

    def __init__(self, kind: str, title: str, expand_tip: str = "Afficher en grandes vignettes"):
        super().__init__()
        self.kind = kind
        self.large = False
        self.filter_src: str | None = None
        self._items: dict[str, QListWidgetItem] = {}
        self._expand_tip = expand_tip
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        h = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("rowTitle")
        self.count = QLabel("")
        self.count.setObjectName("muted")
        self.b = QToolButton()
        self.b.setObjectName("rowBtn")
        self.b.clicked.connect(lambda: self.expand.emit(self.kind))
        h.addWidget(t)
        h.addWidget(self.count, 1)
        h.addWidget(self.b)
        lay.addLayout(h)
        self.list = QListWidget()
        self.list.setObjectName("liveList")
        self.list.setItemDelegate(FeedDelegate(self))
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumHeight(110)
        self.list.itemClicked.connect(self._open)     # un simple clic ouvre la fiche (personnes et véhicules)
        self.list.setToolTip("Clic : fiche du véhicule (informations, extraits en direct, mise en relief)" if kind == "veh"
                             else "Clic : fiche de la personne (informations, extraits en direct, mise en relief)")
        self.list.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(self.list, 1)
        self.set_large(False)

    # ------------------------------------------------------------------ affichage
    def set_large(self, on: bool) -> None:
        self.large = on
        if on:
            carte = CARTE[self.kind][0]
            self.list.setViewMode(QListView.ViewMode.IconMode)
            self.list.setFlow(QListView.Flow.LeftToRight)
            self.list.setWrapping(True)
            self.list.setSpacing(4)
            self.list.setGridSize(QSize(carte.width() + 6, carte.height() + 6))
        else:
            self.list.setViewMode(QListView.ViewMode.ListMode)
            self.list.setFlow(QListView.Flow.TopToBottom)
            self.list.setWrapping(False)
            self.list.setSpacing(0)
            self.list.setGridSize(QSize())
        self.list.setMovement(QListView.Movement.Static)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.b.setText("⤡" if on else "⤢")
        self.b.setToolTip("Revenir aux lignes compactes" if on else self._expand_tip)
        self.list.doItemsLayout()
        self.list.viewport().update()

    # ------------------------------------------------------------------ données
    def add(self, info: dict) -> None:
        """Mis à jour s'il est déjà listé : véhicule (ouverture puis clôture, clé = passage), personne (confirmation
        puis sortie, clé = piste)."""
        it = None
        data = dict(info)
        cle = info.get("passage_id") if self.kind == "veh" else info.get("uid")
        if cle:
            it = self._items.get(cle)
            old = it.data(R_INFO) if it else {}
            data = {**old, **{k: v for k, v in info.items() if v not in (None, "")}}
            if self.kind == "veh":
                data["present"] = "gid" not in info    # ouverture : sans gid ; clôture (après Re-ID) : avec gid
            else:
                data["present"] = bool(info.get("present"))
        if it is None:
            it = QListWidgetItem()
            self.list.insertItem(0, it)
            if cle:
                it.setData(R_ID, cle)
                self._items[cle] = it
            while self.list.count() > MAX_ITEMS:
                gone = self.list.takeItem(self.list.count() - 1)
                self._items.pop(gone.data(R_ID), None)
        it.setData(R_INFO, data)
        it.setData(R_SRC, data.get("source", ""))
        if data.get("vignette") and it.icon().isNull():
            it.setData(R_THUMB, data["vignette"])
        it.setToolTip(f"{data.get('source', '')} · {hms(data.get('entree'), date=True)}")
        self._load_thumb(it)
        self.list.viewport().update()
        it.setHidden(self.filter_src is not None and data.get("source") != self.filter_src)

    def clear(self) -> None:
        self.list.clear()
        self._items.clear()

    def set_filter(self, source: str | None) -> None:
        self.filter_src = source
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(source is not None and it.data(R_SRC) != source)

    def visible_count(self) -> int:
        return sum(1 for i in range(self.list.count()) if not self.list.item(i).isHidden())

    def count_where(self, key: str) -> int:
        return sum(1 for i in range(self.list.count())
                   if not self.list.item(i).isHidden() and (self.list.item(i).data(R_INFO) or {}).get(key))

    def retry_thumbs(self) -> None:
        for i in range(min(self.list.count(), 30)):
            it = self.list.item(i)
            if it.data(R_THUMB):
                self._load_thumb(it)

    @staticmethod
    def _load_thumb(it: QListWidgetItem) -> None:
        p = it.data(R_THUMB)
        if not p:
            return
        pm = pixmap(p, 180, version=str(int(time.time() // 5)))      # la vignette peut être écrite après l'annonce
        if pm is not None:
            it.setIcon(QIcon(pm))
            it.setData(R_THUMB, "")
            lw = it.listWidget()
            if lw is not None:
                lw.viewport().update()

    def _open(self, it: QListWidgetItem) -> None:
        if self.kind == "veh":
            self.vehicle_clicked.emit({**(it.data(R_INFO) or {}), "passage_id": it.data(R_ID)})
        elif (it.data(R_INFO) or {}).get("uid"):
            self.person_clicked.emit(it.data(R_INFO))
        else:
            PersonDialog(it.data(R_INFO), self).exec()


class LivePanel(QWidget):
    passage_clicked = Signal(str)
    person_clicked = Signal(dict)
    vehicle_clicked = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.seg = {}
        for i, (k, t) in enumerate((("tout", "Tout"), ("veh", "🚗 Véhicules"), ("pers", "🚶 Personnes"))):
            b = QPushButton(t)
            b.setCheckable(True)
            b.setObjectName("segFirst" if i == 0 else ("segLast" if i == 2 else "segMid"))
            self.group.addButton(b)
            self.seg[k] = b
            b.clicked.connect(lambda _=False, k=k: self.set_mode(k))
            top.addWidget(b)
        top.addSpacing(6)
        self.portee = QComboBox()
        self.portee.setObjectName("compact")
        self.portee.addItem("Toutes les sources", None)
        self.portee.setToolTip("Afficher une seule source")
        self.portee.currentIndexChanged.connect(self._filter)
        top.addWidget(self.portee, 1)
        lay.addLayout(top)
        self.veh = FeedList("veh", "Véhicules", "Afficher les véhicules seuls, en grandes vignettes")
        self.pers = FeedList("pers", "Personnes", "Afficher les personnes seules, en grandes vignettes")
        for s in (self.veh, self.pers):
            s.expand.connect(lambda k: self.set_mode("tout" if self.mode == k else k))
            lay.addWidget(s, 1)
        self.veh.passage_clicked.connect(self.passage_clicked.emit)
        self.pers.person_clicked.connect(self.person_clicked.emit)
        self.veh.vehicle_clicked.connect(self.vehicle_clicked.emit)
        self._present = {"veh": 0, "pers": 0}
        self.mode = "tout"
        self.set_mode("tout")

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.seg[mode].setChecked(True)
        self.veh.setVisible(mode in ("tout", "veh"))
        self.pers.setVisible(mode in ("tout", "pers"))
        self.veh.set_large(mode == "veh")
        self.pers.set_large(mode == "pers")
        self._counts()

    def set_sources(self, sources: dict[int, str]) -> None:
        cur = self.portee.currentData()
        self.portee.blockSignals(True)
        self.portee.clear()
        self.portee.addItem("Toutes les sources", None)
        for nom in sources.values():
            self.portee.addItem(nom, nom)
        self.portee.setCurrentIndex(max(self.portee.findData(cur), 0))
        self.portee.blockSignals(False)
        self._filter()

    def add_vehicle(self, info: dict) -> None:
        self.veh.add(info)
        self._counts()

    def add_person(self, info: dict) -> None:
        self.pers.add(info)
        self._counts()

    def update_metrics(self, data: dict) -> None:
        sel = self.portee.currentData()
        srcs = [m for m in data["sources"].values() if sel is None or m["nom"] == sel]
        self._present = {"veh": sum(m["vehicules"] for m in srcs), "pers": sum(m["personnes"] for m in srcs)}
        if not self.isVisible():                       # bloc masqué : compteurs et vignettes plus tard
            return
        self._counts()
        self.veh.retry_thumbs()
        self.pers.retry_thumbs()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._counts()

    def _filter(self) -> None:
        sel = self.portee.currentData()
        self.veh.set_filter(sel)
        self.pers.set_filter(sel)
        self._counts()

    def _counts(self) -> None:
        nv, np_ = self._present["veh"], self._present["pers"]
        self.veh.count.setText(f"  {nv} présent{'s' if nv > 1 else ''} · {self.veh.visible_count()} vus")
        self.pers.count.setText(f"  {np_} présente{'s' if np_ > 1 else ''} · {self.pers.visible_count()} vues")
