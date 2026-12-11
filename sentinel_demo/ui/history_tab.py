"""Onglet « Historique des véhicules » : tableau filtrable avec vignettes, exports CSV / HTML."""
from __future__ import annotations

import csv
import html
import json
import time
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QDateTime, QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateTimeEdit, QFileDialog,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableView, QVBoxLayout, QWidget)

from ..analytics.colors import SWATCH
from ..utils.qt import pixmap
from .widgets import FlowLayout, duree, hms

COLS = [("vignette", "Photo"), ("id_global", "Véhicule"), ("source_nom", "Source"), ("entree", "Entrée"),
        ("sortie", "Sortie"), ("duree_s", "Durée"), ("sens", "Sens"), ("couleur", "Couleur"), ("vitesse", "Vitesse"),
        ("nb_passages", "Passages"), ("etat", "État")]
THUMB_H = 56


def _vitesse(r: dict) -> str:
    if r.get("vitesse_kmh"):
        return f"{r['vitesse_kmh']:.0f} km/h"
    if r.get("vitesse_px_s"):
        return f"{r['vitesse_px_s']:.0f} px/s"
    return "—"


def cell_text(r: dict, key: str) -> str:
    v = r.get(key)
    if key == "id_global":
        return f"#{v}" if v else f"({r.get('piste_id', '?')})"
    if key in ("entree", "sortie"):
        return hms(v, date=True)
    if key == "duree_s":
        return duree(v)
    if key == "vitesse":
        return _vitesse(r)
    if key == "nb_passages":
        return str(v or 1)
    if key == "etat":
        return "Présent" if v == "present" else "Terminé"
    return "—" if v in (None, "") else str(v)


class PassagesModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows: list[dict] = []
        self.version = str(time.time())

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[section][1]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        r = self.rows[index.row()]
        key = COLS[index.column()][0]
        if role == Qt.ItemDataRole.DisplayRole and key != "vignette":
            return cell_text(r, key)
        if role == Qt.ItemDataRole.DecorationRole:
            if key == "vignette":
                return pixmap(r.get("vignette"), THUMB_H, self.version if r.get("etat") == "present" else "")
            if key == "couleur" and r.get("couleur") in SWATCH:
                b, g, rr = SWATCH[r["couleur"]]
                return QColor(rr, g, b)
        if role == Qt.ItemDataRole.ToolTipRole:
            dv = r.get("deja_vu_json")
            if dv:
                try:
                    d = json.loads(dv)
                    prec = d.get("precedents") or []
                    lignes = [f"{p['source']} — {hms(p['debut'], True)}" for p in prec[-5:]]
                    return f"Déjà vu (similarité {d.get('sim', 0):.2f}) :\n" + "\n".join(lignes) if lignes else \
                        f"Ressemble au véhicule #{d.get('gid')} (similarité {d.get('sim', 0):.2f})"
                except ValueError:
                    pass
        if role == Qt.ItemDataRole.ForegroundRole:
            if key == "etat" and r.get("etat") == "present":
                return QColor("#3fb950")
            if key == "nb_passages" and (r.get("nb_passages") or 1) > 1:
                return QColor("#d29922")
        if role == Qt.ItemDataRole.TextAlignmentRole and key not in ("source_nom",):
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.UserRole:
            return r
        return None

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.version = str(time.time())
        self.endResetModel()


class HistoryTab(QWidget):
    open_passage = Signal(str)

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        barre = QWidget()
        f = FlowLayout(barre)
        self.q = QLineEdit()
        self.q.setMinimumWidth(260)
        self.q.setPlaceholderText("Rechercher : n° de véhicule, source, couleur, sens…  (Ctrl+F)")
        self.q.setClearButtonEnabled(True)
        self.couleur = QComboBox()
        self.couleur.addItem("Toutes couleurs", "")
        for c in SWATCH:
            self.couleur.addItem(c, c)
        self.source = QComboBox()
        self.source.addItem("Toutes sources", "")
        self.debut = QDateTimeEdit(QDateTime.currentDateTime().addDays(-1))
        self.debut.setCalendarPopup(True)
        self.debut.setDisplayFormat("dd/MM/yyyy HH:mm")
        self.fin = QDateTimeEdit(QDateTime.currentDateTime().addDays(1))
        self.fin.setCalendarPopup(True)
        self.fin.setDisplayFormat("dd/MM/yyyy HH:mm")
        self.periode = QCheckBox("Période")
        self.plusieurs = QCheckBox("Vus plusieurs fois")
        self.presents = QCheckBox("Présents")
        for w in (self.q, self.couleur, self.source, self.periode, self.debut, self.fin, self.plusieurs, self.presents):
            f.addWidget(w)
        lay.addWidget(barre)

        self.model = PassagesModel()
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setAlternatingRowColors(True)
        self.view.verticalHeader().hide()
        self.view.verticalHeader().setDefaultSectionSize(THUMB_H + 6)
        self.view.setIconSize(QSize(int(THUMB_H * 1.6), THUMB_H))
        self.view.setShowGrid(False)
        h = self.view.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        h.resizeSection(0, int(THUMB_H * 1.7))
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.view.doubleClicked.connect(self._open)
        lay.addWidget(self.view, 1)

        self.info = QLabel("")
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        bas = QWidget()
        b = FlowLayout(bas)
        self.b_fiche = QPushButton("Ouvrir la fiche")
        self.b_csv = QPushButton("Exporter CSV…")
        self.b_html = QPushButton("Rapport HTML…")
        self.b_pdf = QPushButton("Rapport PDF…")
        for x in (self.b_fiche, self.b_csv, self.b_html, self.b_pdf):
            b.addWidget(x)
        lay.addWidget(bas)
        self.b_fiche.clicked.connect(lambda: self._open(self.view.currentIndex()))
        self.b_csv.clicked.connect(self.export_csv)
        self.b_html.clicked.connect(lambda: self.export_html(pdf=False))
        self.b_pdf.clicked.connect(lambda: self.export_html(pdf=True))

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(700)
        self._debounce.timeout.connect(self.refresh)
        self.q.textChanged.connect(lambda: self._debounce.start(300))
        for w in (self.couleur, self.source):
            w.currentIndexChanged.connect(lambda: self._debounce.start(50))
        for w in (self.periode, self.plusieurs, self.presents):
            w.toggled.connect(lambda: self._debounce.start(50))
        for w in (self.debut, self.fin):
            w.dateTimeChanged.connect(lambda: self.periode.isChecked() and self._debounce.start(300))
        core.passage_changed.connect(self._on_change)
        self._dirty = False
        self.refresh()

    def _on_change(self, _pid: str) -> None:
        """Bloc masqué : pas de requête (jusqu'à 2000 lignes) à chaque passage ; rafraîchi quand il réapparaît."""
        if not self.isVisible():
            self._dirty = True
        elif not self._debounce.isActive():
            self._debounce.start()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._dirty:
            self._dirty = False
            self._debounce.start(50)

    def focus_search(self) -> None:
        self.q.setFocus()
        self.q.selectAll()

    def _filters(self) -> dict:
        d = dict(texte=self.q.text().strip().lstrip("#"), couleur=self.couleur.currentData(), source=self.source.currentData(),
                 plusieurs=self.plusieurs.isChecked(), presents=self.presents.isChecked(), limite=2000)
        if self.periode.isChecked():
            d["debut"] = self.debut.dateTime().toSecsSinceEpoch()
            d["fin"] = self.fin.dateTime().toSecsSinceEpoch()
        return d

    def refresh(self) -> None:
        sel = self.view.currentIndex().data(Qt.ItemDataRole.UserRole)
        rows = self.core.db.query_passages(**self._filters())
        self.model.set_rows(rows)
        if sel:
            for i, r in enumerate(rows):
                if r["id"] == sel["id"]:
                    self.view.selectRow(i)
                    break
        srcs = self.core.db.distinct("source_nom")
        if [self.source.itemData(i) for i in range(1, self.source.count())] != srcs:
            cur = self.source.currentData()
            self.source.blockSignals(True)
            self.source.clear()
            self.source.addItem("Toutes sources", "")
            for s in srcs:
                self.source.addItem(s, s)
            self.source.setCurrentIndex(max(0, self.source.findData(cur)))
            self.source.blockSignals(False)
        n_ids = len({r["id_global"] for r in rows if r["id_global"]})
        self.info.setText(f"{len(rows)} passages · {n_ids} véhicules différents"
                          + (" (limite d'affichage atteinte)" if len(rows) >= 2000 else ""))

    def _open(self, index) -> None:
        if index.isValid():
            r = index.data(Qt.ItemDataRole.UserRole)
            if r:
                self.open_passage.emit(r["id"])

    # ------------------------------------------------------------- exports
    def export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter l'historique", f"historique_{time.strftime('%Y%m%d_%H%M')}.csv",
                                              "CSV (*.csv)")
        if not path:
            return
        champs = ["id", "id_global", "source_nom", "piste_id", "entree", "sortie", "duree_s", "sens", "couleur",
                  "vitesse_px_s", "vitesse_kmh", "conf_max", "nb_images", "nb_passages", "similarite", "etat", "photo_principale"]
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(champs + ["entree_lisible", "sortie_lisible"])
            for r in self.model.rows:
                w.writerow([r.get(c) for c in champs] + [hms(r.get("entree"), True), hms(r.get("sortie"), True)])
        QMessageBox.information(self, "Export", f"{len(self.model.rows)} lignes exportées :\n{path}")

    def report_html(self, rows: list[dict]) -> str:
        p = self.core.pack
        det = self.core.det_info
        lignes = []
        for r in rows:
            img = Path(r["vignette"]).as_uri() if r.get("vignette") and Path(r["vignette"]).is_file() else ""
            cells = "".join(f"<td>{html.escape(cell_text(r, k))}</td>" for k, _ in COLS[1:])
            lignes.append(f"<tr><td>{f'<img src={chr(34)}{img}{chr(34)} height=48>' if img else ''}</td>{cells}</tr>")
        entetes = "".join(f"<th>{t}</th>" for _, t in COLS)
        filtres = ", ".join(f"{k} = {v}" for k, v in self._filters().items() if v and k != "limite") or "aucun"
        return f"""<html><head><meta charset="utf-8"><style>
body {{ font-family: Segoe UI, Arial; font-size: 10pt; }} h1 {{ font-size: 16pt; }}
table {{ border-collapse: collapse; width: 100%; }} td, th {{ border-bottom: 1px solid #ccc; padding: 4px 6px; text-align: center; }}
th {{ background: #eef1f5; }}</style></head><body>
<h1>Sentinel Vision — historique des véhicules</h1>
<p>Édité le {time.strftime('%d/%m/%Y %H:%M')} · paquet {html.escape(p.version)} · détecteur {html.escape(det.label if det else '?')}
 · filtres : {html.escape(filtres)}</p>
<p><b>{len(rows)}</b> passages, <b>{len({r['id_global'] for r in rows if r['id_global']})}</b> véhicules différents.</p>
<table><tr>{entetes}</tr>{''.join(lignes)}</table></body></html>"""

    def export_html(self, pdf: bool = False) -> None:
        ext = "pdf" if pdf else "html"
        path, _ = QFileDialog.getSaveFileName(self, "Rapport", f"rapport_vehicules_{time.strftime('%Y%m%d_%H%M')}.{ext}",
                                              f"{ext.upper()} (*.{ext})")
        if not path:
            return
        doc = self.report_html(self.model.rows[:1000])
        if not pdf:
            Path(path).write_text(doc, encoding="utf-8")
        else:
            from PySide6.QtGui import QPageLayout, QPageSize, QTextDocument
            from PySide6.QtPrintSupport import QPrinter
            pr = QPrinter(QPrinter.PrinterMode.HighResolution)
            pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            pr.setOutputFileName(path)
            pr.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            pr.setPageOrientation(QPageLayout.Orientation.Landscape)
            td = QTextDocument()
            td.setHtml(doc)
            td.print_(pr)
        QMessageBox.information(self, "Rapport", f"Rapport enregistré :\n{path}")
