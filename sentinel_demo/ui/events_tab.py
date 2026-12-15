"""Onglet « Événements » : alertes et faits marquants, filtrables, à acquitter.

Chaque événement est décrit par une phrase lisible (qui, quoi, où, depuis combien de temps) et classé par gravité
(Critique / Attention / Info / Trace). Un bandeau résume les événements affichés ; l'aperçu montre la capture **et**
la description complète.
"""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QHeaderView, QLabel,
                               QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..utils.qt import pixmap, thumb_of
from .widgets import FlowLayout, GRAVITES, TYPES_EVT, describe_event, dot_icon, gravite, hms

COLS = ["Heure", "Gravité", "Type", "Source", "Description", "Acquitté"]
MAX_LIGNES = 1000


class EventsTab(QWidget):
    unread_changed = Signal(int)

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        self.events: list[dict] = []
        self.unread = 0
        self._a_remplir = QTimer(self)              # rafales d'événements : un seul rafraîchissement du tableau
        self._a_remplir.setSingleShot(True)
        self._a_remplir.setInterval(300)
        self._a_remplir.timeout.connect(self._fill)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        barre = QWidget()
        f = FlowLayout(barre)
        self.type = QComboBox()
        self.type.addItem("Tous les types", "")
        for k, v in TYPES_EVT.items():
            self.type.addItem(v, k)
        self.niveau = QComboBox()
        self.niveau.addItem("Toutes gravités", 0)
        self.niveau.addItem("Info et plus", 1)
        self.niveau.addItem("Attention et plus", 2)
        self.niveau.addItem("Critique seulement", 3)
        self.niveau.setCurrentIndex(1)                    # les franchissements (traces) sont masqués par défaut
        self.alertes = QCheckBox("Alertes seulement")
        self.non_acq = QCheckBox("Non acquittés")
        self.son = QCheckBox("Son")
        self.son.setChecked(core.settings.sound_alerts)
        self.son.toggled.connect(lambda on: setattr(core.settings, "sound_alerts", on))
        self.popup = QCheckBox("Fenêtre d'alerte")
        self.popup.setToolTip("Affiche quelques secondes une fenêtre bien visible sur la vidéo à chaque alerte")
        self.popup.setChecked(bool(getattr(core.settings, "popup_alerts", True)))
        self.popup.toggled.connect(lambda on: setattr(core.settings, "popup_alerts", on))
        self.b_ack = QPushButton("Acquitter")
        self.b_ack.setToolTip("Acquitter les événements sélectionnés")
        self.b_all = QPushButton("Tout acquitter")
        for w in (self.type, self.niveau, self.alertes, self.non_acq, self.son, self.popup, self.b_ack, self.b_all):
            f.addWidget(w)
        lay.addWidget(barre)

        self.resume = QLabel()
        self.resume.setObjectName("evtSummary")
        self.resume.setWordWrap(True)
        self.resume.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.resume)

        sp = QSplitter(Qt.Orientation.Vertical)           # tableau au-dessus, aperçu en dessous
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.itemSelectionChanged.connect(self._preview)
        sp.addWidget(self.table)

        bas = QWidget()
        vb = QVBoxLayout(bas)
        vb.setContentsMargins(0, 4, 0, 0)
        vb.setSpacing(4)
        self.ap_titre = QLabel("Sélectionnez un événement pour voir sa capture et sa description.")
        self.ap_titre.setWordWrap(True)
        self.ap_titre.setTextFormat(Qt.TextFormat.RichText)
        vb.addWidget(self.ap_titre)
        self.apercu = QLabel()
        self.apercu.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.apercu.setMinimumHeight(120)
        vb.addWidget(self.apercu, 1)
        sp.addWidget(bas)
        sp.setSizes([500, 280])
        lay.addWidget(sp, 1)

        self.type.currentIndexChanged.connect(self.reload)
        self.niveau.currentIndexChanged.connect(self._fill)
        self.alertes.toggled.connect(self._fill)
        self.non_acq.toggled.connect(self.reload)
        self.b_ack.clicked.connect(self._ack_sel)
        self.b_all.clicked.connect(self._ack_all)
        core.event_added.connect(self.add)
        self.reload()

    def reload(self) -> None:
        from ..core import ALERTES
        rows = self.core.db.events(500, self.type.currentData(), self.non_acq.isChecked())
        for r in rows:
            r["alerte"] = r["type"] in ALERTES
        self.events = rows
        self._fill()

    def add(self, e: dict) -> None:
        if e.get("alerte"):
            self.unread += 1
            self.unread_changed.emit(self.unread)
            son = e.get("son")
            if son is None:
                son = e["type"] != "retour_vehicule"
            if self.core.settings.sound_alerts and son:
                QApplication.beep()
        if self.type.currentData() and e["type"] != self.type.currentData():
            return
        self.events.insert(0, e)
        del self.events[MAX_LIGNES:]
        if not self._a_remplir.isActive():
            self._a_remplir.start()

    def mark_read(self) -> None:
        self.unread = 0
        self.unread_changed.emit(0)

    def _visibles(self) -> list[dict]:
        mini = int(self.niveau.currentData() or 0)
        return [e for e in self.events
                if (not self.alertes.isChecked() or e.get("alerte")) and (gravite(e) >= mini or e.get("alerte"))]

    def _fill(self) -> None:
        ev = self._visibles()
        sel = {id(e) for e in self._selected()}
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(ev))
        gras = QFont()
        gras.setBold(True)
        for i, e in enumerate(ev):
            g = gravite(e)
            nom_g, coul = GRAVITES[g]
            actif = e.get("alerte") and not e.get("acquitte")
            vals = [hms(e["horodatage"], True), nom_g, TYPES_EVT.get(e["type"], e["type"]), e.get("source_nom") or "",
                    describe_event(e), "oui" if e.get("acquitte") else ""]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, e)
                if c == 1:
                    it.setIcon(dot_icon(coul))
                    it.setForeground(QColor(coul))
                if c == 2:
                    if actif:
                        it.setForeground(QColor(coul))
                        it.setFont(gras)
                    if e.get("capture"):
                        pm = pixmap(thumb_of(e["capture"]), 24)
                        if pm:
                            it.setIcon(QIcon(pm))
                if c == 4:
                    it.setToolTip(str(v))
                self.table.setItem(i, c, it)
        self.table.setUpdatesEnabled(True)
        if sel:
            for i, e in enumerate(ev):
                if id(e) in sel:
                    self.table.selectRow(i)
                    break
        self._summary(ev)

    def _summary(self, ev: list[dict]) -> None:
        if not ev:
            self.resume.setText("<i>Aucun événement à afficher avec ces filtres.</i>")
            return
        par_type = Counter(e["type"] for e in ev)
        a_traiter = sum(1 for e in ev if e.get("alerte") and not e.get("acquitte"))
        crit = sum(1 for e in ev if gravite(e) >= 3 and not e.get("acquitte"))
        morceaux = [f"<b>{len(ev)}</b> événement(s)"]
        if a_traiter:
            morceaux.append(f"<b>{a_traiter}</b> alerte(s) à acquitter")
        if crit:
            morceaux.append(f"<span style='color:{GRAVITES[3][1]}'><b>{crit}</b> critique(s)</span>")
        detail = " · ".join(f"{n} {TYPES_EVT.get(t, t).lower()}" for t, n in par_type.most_common(5))
        self.resume.setText(" — ".join(morceaux) + (f"<br><span style='color:#8b949e'>{detail}</span>" if detail else ""))

    def _selected(self) -> list[dict]:
        rows = {i.row() for i in self.table.selectedIndexes()}
        out = []
        for r in sorted(rows):
            it = self.table.item(r, 0)
            if it is not None:
                out.append(it.data(Qt.ItemDataRole.UserRole))
        return out

    def _preview(self) -> None:
        sel = self._selected()
        if not sel:
            return
        e = sel[0]
        nom_g, coul = GRAVITES[gravite(e)]
        self.ap_titre.setText(
            f"<span style='color:{coul}'><b>{TYPES_EVT.get(e['type'], e['type'])}</b> · {nom_g}</span> — "
            f"{e.get('source_nom') or ''} — {hms(e['horodatage'], True)}<br>{describe_event(e)}")
        pm = pixmap(e.get("capture"), 0) if e.get("capture") else None
        if pm:
            self.apercu.setPixmap(pm.scaled(QSize(max(self.apercu.width(), 50), max(self.apercu.height(), 50)),
                                            Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))
        else:
            self.apercu.clear()
            self.apercu.setText("(pas de capture pour cet événement)")

    def select_event(self, e: dict) -> None:
        """Sélectionne l'événement (ouvert depuis une fenêtre d'alerte), en levant les filtres qui le masquent."""
        cle = e.get("id")
        if e not in self._visibles():
            self.alertes.setChecked(False)
            self.niveau.setCurrentIndex(0)
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            x = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
            if x is not None and (x is e or (cle and x.get("id") == cle)):
                self.table.selectRow(i)
                self.table.scrollToItem(it)
                return

    def _ack(self, evs: list[dict]) -> None:
        ids = [e["id"] for e in evs if e.get("id")]
        for e in evs:
            e["acquitte"] = 1
        if ids:
            self.core.ack_events(ids)
        if self.non_acq.isChecked():
            self.events = [e for e in self.events if not e.get("acquitte")]
        self._fill()
        self.mark_read()

    def _ack_sel(self) -> None:
        self._ack(self._selected())

    def _ack_all(self) -> None:
        self._ack(list(self.events))
