"""Bloc « Sources » : récapitulatif compact de chaque source, hauteur ajustée automatiquement à la liste."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from .icons import icon
from .style import current
from .widgets import ETATS


def _rgba(hexa: str, alpha: int) -> str:
    h = hexa.lstrip("#")
    return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {alpha})"


class _SourceRow(QFrame):
    """Une source : pastille, nom, état, actions ; deux lignes de mesures."""
    clicked = Signal(int)

    def __init__(self, sid: int, panel: "SourcesPanel"):
        super().__init__()
        self.sid, self.panel = sid, panel
        self.setObjectName("sourceRow")
        self.setProperty("selected", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 6, 6)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.dot = QLabel("●")
        self.name = QLabel()
        self.name.setObjectName("rowTitle")
        self.state = QLabel()
        self.state.setObjectName("rowState")
        top.addWidget(self.dot)
        top.addWidget(self.name, 1)
        top.addWidget(self.state)
        top.addSpacing(4)
        gris = current("muted")
        self._ic = {n: icon(n, gris, 16) for n in ("pause", "play", "zones", "close")}
        self._pause_affiche = None
        self.b_pause = self._btn("pause", "Mettre en pause l'analyse",
                                 lambda: panel.pause_requested.emit(sid, not panel._paused.get(sid, False)))
        self.b_zones = self._btn("zones", "Zones et lignes", lambda: panel.zones_requested.emit(sid))
        self.b_del = self._btn("close", "Retirer la source", lambda: panel.remove_requested.emit(sid))
        self.b_del.setObjectName("rowBtnDanger")
        actions = QHBoxLayout()
        actions.setSpacing(2)
        for b in (self.b_pause, self.b_zones, self.b_del):
            actions.addWidget(b)
        top.addLayout(actions)
        lay.addLayout(top)
        self.l1 = QLabel()
        self.l2 = QLabel()
        for l in (self.l1, self.l2):
            l.setObjectName("rowInfo")
            lay.addWidget(l)
        for w in (self.dot, self.name, self.state, self.l1, self.l2):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def _btn(self, nom: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setObjectName("rowBtn")
        b.setIcon(self._ic[nom])
        b.setIconSize(QSize(16, 16))
        b.setFixedSize(28, 28)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    def set(self, m: dict) -> None:
        etat = "pause" if m["pause"] else m["etat"]
        txt, col = ETATS.get(etat, (etat, "#8b949e"))
        self.dot.setStyleSheet(f"color: {col};")
        self.state.setText(txt + ("  ·  ⏺ REC" if m.get("enregistrement") else ""))
        self.state.setStyleSheet(f"color: {col}; background: {_rgba(col, 38)};")   # pastille teintée
        self.name.setText(m["nom"])
        if self._pause_affiche != bool(m["pause"]):
            self._pause_affiche = bool(m["pause"])
            self.b_pause.setIcon(self._ic["play" if m["pause"] else "pause"])
            self.b_pause.setToolTip("Reprendre l'analyse" if m["pause"] else "Mettre en pause l'analyse")
        w, h = m["resolution"]
        lat = (m.get("latences") or {}).get("bout_en_bout", (None, None))[0]
        p1 = [m["type"]] + ([f"{w}×{h}"] if w else []) + ([f"{lat:.0f} ms"] if lat else [])
        if m.get("modele_propre"):                  # mode « un modèle par caméra » : détecteur propre à la source
            p1.append(str(m.get("modele", "")).split("(")[-1].rstrip(")") or "modèle propre")
        self.l1.setText(" · ".join(p1))
        drop = 100 * m["drop"]
        dcol = "#d29922" if drop > 50 else None
        dtxt = f"<span style='color:{dcol}'>éj. {drop:.0f} %</span>" if dcol else f"éj. {drop:.0f} %"
        self.l2.setText(f"{m['fps_analyse']:.1f} / {m['fps_source']:.0f} i/s · {dtxt} · "
                        f"🚗 {m['vehicules']} · 🚶 {m['personnes']}")
        self.setToolTip(f"{m['url']}\n{m.get('message', '')}".strip())

    def set_selected(self, on: bool) -> None:
        if self.property("selected") != on:
            self.setProperty("selected", on)
            self.style().unpolish(self)
            self.style().polish(self)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.sid)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        self.panel._rename(self.sid)

    def contextMenuEvent(self, e) -> None:
        self.clicked.emit(self.sid)
        self.panel._menu(self.sid, e.globalPos())


class SourcesPanel(QWidget):
    remove_requested = Signal(int)
    pause_requested = Signal(int, bool)
    zones_requested = Signal(int)
    alerts_requested = Signal(int)
    model_requested = Signal(int)
    rename_requested = Signal(int, str)
    selected = Signal(int)
    add_requested = Signal()
    snapshot_requested = Signal(int)
    record_requested = Signal(int)
    height_changed = Signal(int)          # hauteur utile du contenu (le bloc s'y ajuste)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(8, 8, 8, 8)
        self.lay.setSpacing(6)
        top = QHBoxLayout()
        self.count = QLabel("Aucune source")
        self.count.setObjectName("muted")
        add = QPushButton("+  Ajouter")
        add.setObjectName("primary")
        add.setToolTip("Ajouter une source (Ctrl+L)")
        add.clicked.connect(self.add_requested.emit)
        top.addWidget(self.count, 1)
        top.addWidget(add)
        self.lay.addLayout(top)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(4)
        self.lay.addLayout(self.rows_box)
        self._rows: dict[int, _SourceRow] = {}
        self._names: dict[int, str] = {}
        self._paused: dict[int, bool] = {}
        self._cur: int | None = None
        self._fit()

    # ------------------------------------------------------------------ API
    def current(self) -> int | None:
        return self._cur if self._cur in self._rows else None

    def select_sid(self, sid: int) -> None:
        self._cur = sid
        for s, r in self._rows.items():
            r.set_selected(s == sid)

    def refresh(self, metrics: dict) -> None:
        """metrics = {sid: {...}} (voir SentinelCore._tick)."""
        changed = set(metrics) != set(self._rows)
        if changed:
            for r in self._rows.values():
                self.rows_box.removeWidget(r)
                r.deleteLater()
            self._rows = {}
            for sid in sorted(metrics):
                r = _SourceRow(sid, self)
                r.clicked.connect(self._click)
                self.rows_box.addWidget(r)
                self._rows[sid] = r
            if self._cur not in self._rows:
                self._cur = next(iter(sorted(self._rows)), None)
            self.select_sid(self._cur)
        for sid, m in metrics.items():
            self._rows[sid].set(m)
            self._names[sid] = m["nom"]
            self._paused[sid] = m["pause"]
        if changed:
            self._fit()
        n = len(metrics)
        self.count.setText(f"{n} source{'s' if n > 1 else ''} sur 4" if n else "Aucune source")

    # ------------------------------------------------------------- interne
    def _fit(self) -> None:
        """Hauteur du bloc = hauteur de la liste (pas d'espace vide, pas de défilement).

        Calculée après la mise en forme (styles appliqués), sinon les lignes seraient écrasées."""
        QTimer.singleShot(0, self._do_fit)

    def _do_fit(self) -> None:
        m = self.lay.contentsMargins()
        h = m.top() + m.bottom()
        top = self.lay.itemAt(0)
        h += top.sizeHint().height() if top else 30
        for r in self._rows.values():
            r.ensurePolished()
            for c in r.findChildren(QWidget):
                c.ensurePolished()
            r.layout().activate()
            rh = max(r.sizeHint().height(), r.minimumSizeHint().height())
            r.setFixedHeight(rh)
            h += rh + self.rows_box.spacing()
        if self._rows:
            h += self.lay.spacing()
        self.setFixedHeight(h)
        self.height_changed.emit(h)

    def _click(self, sid: int) -> None:
        self.select_sid(sid)
        self.selected.emit(sid)

    def _rename(self, sid: int | None = None) -> None:
        sid = self.current() if sid is None else sid
        if sid is None:
            return
        nom, ok = QInputDialog.getText(self, "Renommer la source", "Nouveau nom :", text=self._names.get(sid, ""))
        if ok and nom.strip():
            self.rename_requested.emit(sid, nom.strip())

    def _menu(self, sid: int, gpos) -> None:
        paused = self._paused.get(sid, False)
        m = QMenu(self)
        m.addAction("Reprendre l'analyse" if paused else "Mettre en pause", lambda: self.pause_requested.emit(sid, not paused))
        m.addAction("Zones et lignes…", lambda: self.zones_requested.emit(sid))
        m.addAction("Alertes de cette caméra…", lambda: self.alerts_requested.emit(sid))
        m.addAction("Modèle de détection…", lambda: self.model_requested.emit(sid))
        m.addSeparator()
        m.addAction("Capture d'écran", lambda: self.snapshot_requested.emit(sid))
        m.addAction("Démarrer / arrêter l'enregistrement", lambda: self.record_requested.emit(sid))
        m.addSeparator()
        m.addAction("Renommer…", lambda: self._rename(sid))
        m.addAction("Retirer la source", lambda: self.remove_requested.emit(sid))
        m.exec(gpos)
