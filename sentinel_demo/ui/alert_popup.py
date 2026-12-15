"""Fenêtre d'alerte : un bandeau bien visible, posé en haut de la vidéo pendant quelques secondes à chaque anomalie.

Une fenêtre par alerte, au plus trois empilées (la plus ancienne part la première). Elle montre la gravité, le type,
la source, l'heure, la description complète et la capture. Un clic ouvre le bloc « Événements » sur cet événement ;
le survol suspend la disparition.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

from ..utils.qt import pixmap, thumb_of
from .widgets import GRAVITES, TYPES_EVT, describe_event, gravite, hms

LARGEUR = 520
MAX_FENETRES = 3


class AlertPopup(QFrame):
    clicked = Signal(dict)
    finished = Signal(object)

    def __init__(self, e: dict, duree_s: float, parent: QWidget):
        super().__init__(parent)
        self.e = e
        g = gravite(e)
        nom_g, coul = GRAVITES[g]
        self.setObjectName("alertPopup")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            QFrame#alertPopup {{ background: rgba(22, 27, 34, 245); border: 2px solid {coul};
                                 border-left: 8px solid {coul}; border-radius: 8px; }}
            QFrame#alertPopup QLabel {{ background: transparent; border: none; color: #e6edf3; }}
            QLabel#apTitre {{ font-size: 15px; font-weight: 700; color: {coul}; }}
            QLabel#apMeta {{ font-size: 11px; color: #8b949e; }}
            QLabel#apDesc {{ font-size: 13px; }}
            QPushButton#apFermer {{ background: transparent; border: none; color: #8b949e; font-size: 14px;
                                    padding: 0 4px; }}
            QPushButton#apFermer:hover {{ color: #e6edf3; }}
        """)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 10, 8, 10)
        h.setSpacing(12)
        cap = e.get("capture")
        pm = pixmap(thumb_of(cap), 96) if cap else None      # vignette d'abord (petite, rapide à lire)
        if pm is None and cap:
            pm = pixmap(cap, 96)                              # sinon la capture, décodée directement en petit
        if pm is not None and not pm.isNull():
            img = QLabel()
            img.setPixmap(pm.scaled(150, 96, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation))
            img.setFixedSize(150, 96)
            img.setAlignment(Qt.AlignmentFlag.AlignCenter)
            h.addWidget(img)
        v = QVBoxLayout()
        v.setSpacing(3)
        haut = QHBoxLayout()
        titre = QLabel(f"{nom_g.upper()} · {TYPES_EVT.get(e.get('type', ''), e.get('type', ''))}")
        titre.setObjectName("apTitre")
        haut.addWidget(titre, 1)
        fermer = QPushButton("✕")
        fermer.setObjectName("apFermer")
        fermer.setToolTip("Fermer")
        fermer.setCursor(Qt.CursorShape.ArrowCursor)
        fermer.clicked.connect(self.dismiss)
        haut.addWidget(fermer, 0, Qt.AlignmentFlag.AlignTop)
        v.addLayout(haut)
        desc = QLabel(describe_event(e))
        desc.setObjectName("apDesc")
        desc.setWordWrap(True)
        v.addWidget(desc)
        meta = QLabel(f"{e.get('source_nom') or ''}  ·  {hms(e.get('horodatage'), True)}  ·  cliquer pour ouvrir")
        meta.setObjectName("apMeta")
        v.addWidget(meta)
        v.addStretch(1)
        h.addLayout(v, 1)
        self.setFixedWidth(LARGEUR)
        self.adjustSize()

        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(0.0)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._duree_ms = int(max(1.0, duree_s) * 1000)
        self._fermeture = False

    # ------------------------------------------------------------------ cycle de vie
    def popup(self) -> None:
        self.show()
        self.raise_()
        self._fade(1.0, 180)
        self._timer.start(self._duree_ms)

    def dismiss(self) -> None:
        if self._fermeture:
            return
        self._fermeture = True
        self._timer.stop()
        self._fade(0.0, 350)
        self._anim.finished.connect(self._fin)

    def _fin(self) -> None:
        self.hide()
        self.finished.emit(self)
        self.deleteLater()

    def _fade(self, cible: float, ms: int) -> None:
        self._anim.stop()
        self._anim.setDuration(ms)
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(cible)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

    # ------------------------------------------------------------------ interaction
    def enterEvent(self, ev) -> None:              # survol : on laisse le temps de lire
        if not self._fermeture:
            self._timer.stop()
        super().enterEvent(ev)

    def leaveEvent(self, ev) -> None:
        if not self._fermeture:
            self._timer.start(2500)
        super().leaveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.e)
            self.dismiss()
        super().mouseReleaseEvent(ev)


class AlertPopups(QObject):
    """Pile de fenêtres d'alerte posée en haut, au centre de la zone vidéo ``area`` (suit ses déplacements)."""

    def __init__(self, host: QWidget, area: QWidget, on_click):
        super().__init__(host)
        self.host, self.area, self.on_click = host, area, on_click
        self.items: list[AlertPopup] = []
        area.installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.area and ev.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show) and self.items:
            QTimer.singleShot(0, self.place)
        return False

    def show(self, e: dict, duree_s: float) -> None:
        while len(self.items) >= MAX_FENETRES:
            vieux = self.items.pop(0)
            vieux.dismiss()
        p = AlertPopup(e, duree_s, self.host)
        p.clicked.connect(self.on_click)
        p.finished.connect(self._retire)
        self.items.append(p)
        self.place()
        p.popup()

    def _retire(self, p) -> None:
        if p in self.items:
            self.items.remove(p)
        self.place()

    def place(self) -> None:
        a = self.area if self.area.isVisible() else (self.host.centralWidget() if hasattr(self.host, "centralWidget")
                                                     else None)
        if a is None or a is self.host:
            zone = self.host.rect()
        else:
            zone = QRect(a.mapTo(self.host, QPoint(0, 0)), a.size())
        y = zone.top() + 14
        for p in reversed(self.items):              # la plus récente en haut
            x = zone.left() + max(8, (zone.width() - p.width()) // 2)
            p.move(x, y)
            p.raise_()
            y += p.height() + 8
