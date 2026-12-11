"""Fiche d'un véhicule : photos, informations, trajectoire, autres passages du même véhicule, véhicules ressemblants."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..utils.qt import pixmap, thumb_of
from .widgets import duree, hms


class TrajectoryView(QLabel):
    """Trajectoire dessinée sur l'image de fond de la caméra (ou fond neutre)."""

    def __init__(self, background: Path | None, traj: list, size: tuple[int, int], parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 240)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        W, H = size if size and size[0] else (1280, 720)
        img = QImage(str(background)) if background and Path(background).is_file() else QImage()
        if img.isNull():
            img = QImage(W, H, QImage.Format.Format_RGB32)
            img.fill(QColor("#1b1f26"))
        else:
            W, H = img.width(), img.height()
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if len(traj) >= 2:
            path = QPainterPath(QPointF(traj[0][1], traj[0][2]))
            for t in traj[1:]:
                path.lineTo(QPointF(t[1], t[2]))
            p.setPen(QPen(QColor(0, 0, 0, 160), max(6, W // 160)))
            p.drawPath(path)
            p.setPen(QPen(QColor("#2f81f7"), max(3, W // 300)))
            p.drawPath(path)
            r = max(6, W // 150)
            p.setBrush(QColor("#3fb950"))
            p.drawEllipse(QPointF(traj[0][1], traj[0][2]), r, r)
            p.setBrush(QColor("#f85149"))
            p.drawEllipse(QPointF(traj[-1][1], traj[-1][2]), r, r)
        else:
            p.setPen(QColor("#8b949e"))
            p.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, "Trajectoire non disponible")
        p.end()
        self._pm = QPixmap.fromImage(img)
        self._fit()

    def _fit(self):
        self.setPixmap(self._pm.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e):
        self._fit()
        super().resizeEvent(e)


class VehicleDialog(QDialog):
    def __init__(self, core, passage_id: str, parent=None):
        super().__init__(parent)
        self.core = core
        self.setWindowTitle("Fiche du véhicule")
        self.resize(1100, 760)
        r = core.db.passage(passage_id)
        lay = QVBoxLayout(self)
        if r is None:
            lay.addWidget(QLabel("Ce passage n'existe plus (purgé ?)."))
            return
        self.r = r
        gid = r.get("id_global")
        titre = QLabel(f"Véhicule #{gid}" if gid else f"Véhicule {r.get('piste_id')} (identité en cours d'attribution)")
        titre.setObjectName("h1")
        lay.addWidget(titre)

        haut = QHBoxLayout()
        # --- photo principale
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo.setMinimumSize(420, 300)
        self._show(r.get("photo_principale"))
        haut.addWidget(self.photo, 3)
        # --- informations
        g = QGroupBox("Informations")
        f = QFormLayout(g)
        lignes = []
        try:
            lignes = json.loads(r.get("lignes_json") or "[]")
        except ValueError:
            pass
        vit = f"{r['vitesse_kmh']:.0f} km/h (calibrée)" if r.get("vitesse_kmh") else (
            f"{r['vitesse_px_s']:.0f} px/s à l'écran" if r.get("vitesse_px_s") else "—")
        infos = [("Source", r.get("source_nom")), ("Piste", r.get("piste_id")), ("Entrée", hms(r.get("entree"), True)),
                 ("Sortie", hms(r.get("sortie"), True) if r.get("sortie") else "encore présent"),
                 ("Durée", duree(r.get("duree_s"))), ("Sens", r.get("sens") or "—"), ("Vitesse moyenne", vit),
                 ("Couleur dominante", r.get("couleur") or "—"), ("Confiance max", f"{r.get('conf_max') or 0:.2f}"),
                 ("Images observées", str(r.get("nb_images") or 0)),
                 ("Lignes franchies", ", ".join(f"{n} ({s}) à {hms(w)}" for n, s, w in lignes) or "aucune")]
        for k, v in infos:
            lab = QLabel(str(v))
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            f.addRow(k + " :", lab)
        dv = None
        try:
            dv = json.loads(r.get("deja_vu_json") or "null")
        except ValueError:
            pass
        if dv:
            prec = dv.get("precedents") or []
            txt = (f"<b style='color:#d29922'>Déjà vu</b> — {dv.get('nb', len(prec) + 1)} passages, similarité "
                   f"{dv.get('sim', 0):.2f}<br>" + "<br>".join(f"{p['source']} : {hms(p['debut'], True)}" for p in prec[-6:]))
            lab = QLabel(txt)
            lab.setWordWrap(True)
            f.addRow("Ré-identification :", lab)
        f.addRow(QLabel("<i>La ré-identification compare l'apparence (pas de lecture de plaque). Deux véhicules "
                        "identiques de même modèle et couleur peuvent être confondus.</i>"))
        haut.addWidget(g, 2)
        lay.addLayout(haut, 3)

        # --- galerie des photos
        photos = []
        try:
            photos = json.loads(r.get("photos_json") or "[]")
        except ValueError:
            pass
        if not photos and r.get("photo_principale"):
            photos = [r["photo_principale"]]
        gal = QListWidget()
        gal.setViewMode(QListWidget.ViewMode.IconMode)
        gal.setIconSize(QSize(150, 100))
        gal.setFlow(QListWidget.Flow.LeftToRight)
        gal.setWrapping(False)
        gal.setMaximumHeight(130)
        for p in photos:
            pm = pixmap(thumb_of(p), 100) or pixmap(p, 100)
            it = QListWidgetItem(QIcon(pm) if pm else QIcon(), "")
            it.setData(Qt.ItemDataRole.UserRole, p)
            gal.addItem(it)
        gal.currentItemChanged.connect(lambda it, _: it and self._show(it.data(Qt.ItemDataRole.UserRole)))
        lay.addWidget(gal)

        onglets = QTabWidget()
        try:
            traj = json.loads(r.get("trajectoire_json") or "[]")
        except ValueError:
            traj = []
        onglets.addTab(TrajectoryView(core.background_path(r["source_id"]), traj,
                                      (r.get("largeur_image") or 0, r.get("hauteur_image") or 0)), "Trajectoire")
        if gid:
            onglets.addTab(self._passages(gid), "Tous les passages de ce véhicule")
            onglets.addTab(self._similaires(gid), "Véhicules ressemblants")
        lay.addWidget(onglets, 3)

        b = QHBoxLayout()
        if parent is not None and hasattr(parent, "open_object"):
            suivi = QPushButton("★  Suivre ce véhicule (fiche, mise en relief, extraits)")
            suivi.setToolTip("Où il est maintenant, depuis quand on ne l'a plus vu, relecture des moments où il était "
                             "visible, mise en relief permanente")
            suivi.clicked.connect(lambda: parent.open_object(core.ref_from_passage(passage_id)))
            b.addWidget(suivi)
        b.addStretch(1)
        ouvrir = QPushButton("Ouvrir le dossier des photos")
        ouvrir.clicked.connect(self._open_folder)
        fermer = QPushButton("Fermer")
        fermer.setObjectName("primary")
        fermer.clicked.connect(self.accept)
        b.addWidget(ouvrir)
        b.addWidget(fermer)
        lay.addLayout(b)

    def _show(self, path) -> None:
        pm = QPixmap(str(path)) if path else QPixmap()
        if pm.isNull():
            self.photo.setText("Pas de photo (stockage des images désactivé ?)")
            return
        self.photo.setPixmap(pm.scaled(QSize(560, 380), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation))

    def _passages(self, gid: int) -> QWidget:
        rows = self.core.db.passages_of(gid)
        t = QTableWidget(len(rows), 6)
        t.setHorizontalHeaderLabels(["Photo", "Source", "Entrée", "Durée", "Sens", "Couleur"])
        t.verticalHeader().setDefaultSectionSize(60)
        t.setIconSize(QSize(90, 56))
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for i, r in enumerate(rows):
            pm = pixmap(r.get("vignette"), 56)
            it = QTableWidgetItem(QIcon(pm) if pm else QIcon(), "")
            t.setItem(i, 0, it)
            for c, v in enumerate((r.get("source_nom"), hms(r.get("entree"), True), duree(r.get("duree_s")),
                                   r.get("sens") or "—", r.get("couleur") or "—"), start=1):
                x = QTableWidgetItem(str(v))
                if r["id"] == self.r["id"]:
                    x.setForeground(QColor("#2f81f7"))
                t.setItem(i, c, x)
        return t

    def _similaires(self, gid: int) -> QWidget:
        w = QListWidget()
        w.setViewMode(QListWidget.ViewMode.IconMode)
        w.setIconSize(QSize(150, 100))
        w.setResizeMode(QListWidget.ResizeMode.Adjust)
        try:
            sims = self.core.similar_vehicles(gid, 16)
        except Exception:
            sims = []
        if not sims:
            w.addItem("Aucun vecteur d'apparence disponible pour ce véhicule.")
        for ident, s in sims:
            pm = pixmap(thumb_of(ident.photo), 100) if ident.photo else None
            it = QListWidgetItem(QIcon(pm) if pm else QIcon(),
                                 f"#{ident.gid}  sim {s:.2f}\n{ident.couleur} · {ident.nb_passages} passage(s)\n{hms(ident.last_seen, True)}")
            it.setToolTip("Similarité cosinus des vecteurs d'apparence ; au-dessus de "
                          f"{self.core.reid_threshold:.2f} le logiciel les considère comme le même véhicule.")
            w.addItem(it)
        return w

    def _open_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        p = self.r.get("photo_principale")
        if p:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(p).parent)))
