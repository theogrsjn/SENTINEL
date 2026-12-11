"""Bloc « Objets et mise en relief ».

- **Visibles maintenant** : toutes les personnes et tous les véhicules présents sur les caméras ouvertes ;
  double-clic (ou « Fiche ») pour ouvrir la fiche de l'objet, d'où on peut le mettre en relief ;
- **Mis en relief** : les objets suivis, où ils sont en ce moment, depuis quand on ne les a plus vus.
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .widgets import duree

MAX_LIGNES = 300


def entry_ref(e) -> dict:
    uids = set(e.uids)
    return {"cls": e.cls, "uid": next(iter(uids), None), "uids": uids, "gid": e.gid, "sid": None,
            "label": e.label, "source": e.source}


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().hide()
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.verticalHeader().setDefaultSectionSize(24)
    return t


class WatchPanel(QWidget):
    open_ref = Signal(dict)

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        aide = QLabel("Pour voir les informations d'une personne ou d'un véhicule : <b>cliquez dessus dans la "
                      "vidéo</b>, ou double-cliquez sur sa ligne ci-dessous. Dans sa fiche, « ☆ Mettre en relief » "
                      "l'encadre en permanence.")
        aide.setObjectName("muted")
        aide.setWordWrap(True)
        lay.addWidget(aide)
        split = QSplitter(Qt.Orientation.Vertical)

        # ------------------------------------------------------------ visibles maintenant
        haut = QWidget()
        hl = QVBoxLayout(haut)
        hl.setContentsMargins(0, 0, 0, 0)
        h = QHBoxLayout()
        self.t_vis = QLabel("<b>Visibles maintenant</b>")
        h.addWidget(self.t_vis, 1)
        self.filtre = QComboBox()
        self.filtre.setObjectName("compact")
        for v, t in ((None, "Tout"), (0, "🚶 Personnes"), (1, "🚗 Véhicules")):
            self.filtre.addItem(t, v)
        self.filtre.currentIndexChanged.connect(lambda _i: self._refresh_live(force=True))
        h.addWidget(self.filtre)
        b_fiche = QPushButton("Fiche")
        b_fiche.setToolTip("Ouvrir la fiche de l'objet sélectionné")
        b_fiche.clicked.connect(lambda: self._open_live(self.live.currentRow()))
        h.addWidget(b_fiche)
        hl.addLayout(h)
        self.live = _table(["Objet", "Caméra", "Présent depuis"])
        self.live.cellDoubleClicked.connect(lambda r, _c: self._open_live(r))
        self.live.itemSelectionChanged.connect(self._hold)
        hl.addWidget(self.live, 1)
        split.addWidget(haut)

        # ------------------------------------------------------------ mis en relief
        bas = QWidget()
        bl = QVBoxLayout(bas)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(QLabel("<b>Mis en relief</b>"))
        self.table = _table(["Nom", "Type", "En ce moment", "Dernière vue"])
        self.table.cellDoubleClicked.connect(lambda r, _c: self._open(r))
        bl.addWidget(self.table, 1)
        h = QHBoxLayout()
        b_open = QPushButton("Ouvrir la fiche")
        b_open.clicked.connect(lambda: self._open(self.table.currentRow()))
        b_del = QPushButton("Retirer")
        b_del.clicked.connect(self._remove)
        b_all = QPushButton("Tout retirer")
        b_all.clicked.connect(self._clear)
        h.addWidget(b_open)
        h.addWidget(b_del)
        h.addStretch(1)
        h.addWidget(b_all)
        bl.addLayout(h)
        split.addWidget(bas)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay.addWidget(split, 1)

        self._keys: list[str] = []
        self._live_refs: list[dict] = []
        self._hold_until = 0.0
        self.t = QTimer(self)
        self.t.setInterval(1000)
        self.t.timeout.connect(self.refresh)
        self.t.start()

    # ------------------------------------------------------------------ mise à jour
    def refresh(self) -> None:
        if not self.isVisible():                          # bloc masqué : aucun calcul
            return
        self._refresh_live()
        self._refresh_watch()

    def _hold(self) -> None:
        """Une ligne vient d'être sélectionnée : la liste ne bouge pas pendant 4 s (le temps de cliquer « Fiche »)."""
        self._hold_until = time.monotonic() + 4.0

    def _refresh_live(self, force: bool = False) -> None:
        if not force and time.monotonic() < self._hold_until:
            return
        voulu = self.filtre.currentData()
        now_m, now = time.monotonic(), time.time()
        lignes = []
        for sid, rt in list(self.core.sources.items()):
            for st in list(rt.manager.states.values()):
                if not st.confirmed or now_m - st.last_mono > 1.0 or (voulu is not None and st.cls != voulu):
                    continue
                lignes.append((rt.spec.name, st.cls, st.label, st.gid, st.first_wall, st.uid, sid))
        lignes.sort(key=lambda x: (x[0], x[1], x[4]))
        self.t_vis.setText(f"<b>Visibles maintenant</b> ({len(lignes)})")
        lignes = lignes[:MAX_LIGNES]
        sel = self._live_refs[self.live.currentRow()]["uid"] if 0 <= self.live.currentRow() < len(self._live_refs) else None
        self._live_refs = []
        self.live.setRowCount(len(lignes))
        for r, (src, cls, label, gid, debut, uid, sid) in enumerate(lignes):
            e = self.core.watch.lookup({"uid": uid, "gid": gid, "cls": cls})
            nom = ("🚗 Véhicule " if cls == 1 else "🚶 Personne ") + label + (f"  #{gid}" if gid is not None else "")
            it = QTableWidgetItem(nom + (f"  ★ {e.name}" if e else ""))
            if e is not None:
                it.setForeground(QColor(int(e.color[2]), int(e.color[1]), int(e.color[0])))
            for c, x in enumerate((it, QTableWidgetItem(src), QTableWidgetItem(duree(now - debut)))):
                self.live.setItem(r, c, x)
            self._live_refs.append({"cls": cls, "uid": uid, "uids": {uid}, "gid": gid, "sid": sid, "label": label,
                                    "source": src})
            if uid == sel:
                self.live.blockSignals(True)
                self.live.selectRow(r)
                self.live.blockSignals(False)

    def _refresh_watch(self) -> None:
        entries = sorted(self.core.watch.entries.values(), key=lambda e: -e.added)
        self._keys = [e.key for e in entries]
        self.table.setRowCount(len(entries))
        now_m = time.monotonic()
        for r, e in enumerate(entries):
            ref = entry_ref(e)
            vis = sorted({rt.spec.name for rt, st in self.core.tracks_of(ref)
                          if st.confirmed and now_m - st.last_mono < 1.0})
            pm = QPixmap(12, 12)
            pm.fill(QColor(int(e.color[2]), int(e.color[1]), int(e.color[0])))
            nom = QTableWidgetItem(QIcon(pm), e.name)
            nom.setToolTip(f"Ajouté le {time.strftime('%d/%m %H:%M', time.localtime(e.added))}")
            typ = QTableWidgetItem(("Véhicule" if e.cls == 1 else "Personne")
                                   + (f" #{e.gid}" if e.gid is not None else ""))
            ici = QTableWidgetItem("● " + ", ".join(vis) if vis else "—")
            if vis:
                ici.setForeground(QColor("#3fb950"))
            if vis:
                der = "maintenant"
            elif e.last_seen:
                der = f"il y a {duree(time.time() - e.last_seen)} ({e.last_source})"
            else:
                der = "pas revu depuis l'ajout"
            for c, it in enumerate((nom, typ, ici, QTableWidgetItem(der))):
                self.table.setItem(r, c, it)

    # ------------------------------------------------------------------ actions
    def _open_live(self, row: int) -> None:
        if 0 <= row < len(self._live_refs):
            ref = dict(self._live_refs[row])
            ref["uids"] = set(ref["uids"])
            self.open_ref.emit(self.core.refresh_ref(ref))

    def _open(self, row: int) -> None:
        if 0 <= row < len(self._keys):
            e = self.core.watch.entries.get(self._keys[row])
            if e is not None:
                self.open_ref.emit(self.core.refresh_ref(entry_ref(e)))

    def _remove(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self._keys):
            self.core.watch.remove(self._keys[r])
            self._refresh_watch()

    def _clear(self) -> None:
        if self._keys and QMessageBox.question(self, "Mise en relief", "Retirer tous les objets de la mise en relief ?") \
                == QMessageBox.StandardButton.Yes:
            for k in list(self._keys):
                self.core.watch.remove(k)
            self._refresh_watch()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._refresh_live(force=True)
        self._refresh_watch()
