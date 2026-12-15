"""Bloc « Détails des modèles » : ce qui tourne, d'où ça vient, avec quels résultats ; latences en direct ; rapports
d'évaluation du paquet ; glossaire.

Pensé pour une colonne étroite : une seule colonne de cartes, tableaux à hauteur exacte (jamais tronqués),
textes qui passent à la ligne, défilement vertical uniquement.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QAbstractScrollArea, QComboBox, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QScrollArea, QSizePolicy, QTableWidget,
                               QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from .style import current
from .widgets import MiniStat

ETAPES = [("pretraitement", "Prétraitement"), ("inference", "Inférence"), ("post_traitement", "Post-traitement (NMS)"),
          ("tracking", "Suivi (tracker)"), ("analytique", "Analyse (zones, lignes, photos)"), ("rendu", "Dessin"),
          ("traitement_total", "Traitement complet"), ("attente_capture", "Âge de l'image au début"),
          ("bout_en_bout", "Capture → affichage")]

NOMS_RAPPORTS = {"detection_test": "Détection : jeu de test", "latence": "Détection : latence (Colab)",
                 "tracking": "Suivi : trackers comparés", "reid": "Ré-identification", "mtmc": "Multi-caméras (MTMC)",
                 "reid_personnes": "Ré-identification des personnes"}

GLOSSAIRE = """
<h3>Glossaire</h3>
<p><b>mAP50-95</b> : précision moyenne de détection, moyennée sur des seuils de recouvrement de 50 % à 95 %.
1 = parfait. C'est la métrique principale du détecteur.</p>
<p><b>mAP50</b> : même chose avec un seul seuil, plus tolérant (50 % de recouvrement suffit).</p>
<p><b>Précision / rappel</b> : part des détections qui sont justes / part des objets réels qui sont détectés.</p>
<p><b>HOTA</b> : qualité du suivi : bonne détection <i>et</i> identifiant stable dans le temps (DetA × AssA).</p>
<p><b>IDF1</b> : part des observations attribuées au bon identifiant ; pénalise les changements d'identifiant.</p>
<p><b>MOTA</b> : précision globale du suivi (oublis, fausses détections, changements d'identifiant). Peut être
négatif quand les fausses détections dominent.</p>
<p><b>AssA / DetRe</b> : qualité de l'association des identifiants / rappel de détection, composantes de HOTA.</p>
<p><b>ID switches</b> : nombre de fois où un objet change d'identifiant.</p>
<p><b>Re-ID</b> : ré-identification ; un réseau transforme la photo d'un véhicule en un vecteur d'apparence. Deux vecteurs
proches (similarité cosinus élevée) = probablement le même véhicule.</p>
<p><b>Rank-1 / Rank-5 / mAP Re-ID</b> : part des requêtes dont la bonne réponse est la 1ʳᵉ / dans les 5 premières
photos proposées ; qualité du classement complet.</p>
<p><b>Images éjectées</b> : quand une image arrive pendant que la précédente est encore analysée, elle est remplacée par
la plus récente. Le logiciel analyse donc toujours l'image la plus fraîche et le retard ne s'accumule jamais.</p>
<p><b>p50 / p95</b> : médiane / 95ᵉ centile des durées mesurées (95 % des images sont traitées en moins que p95).</p>
<p><b>FP16</b> : calcul en demi-précision sur carte graphique : environ deux fois plus rapide, précision quasi identique.</p>
"""


# ================================================================= petits outils
def _num(v, nd: int = 3) -> str:
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "oui" if v else "non"
    if isinstance(v, str):
        try:
            v = float(v)
        except ValueError:
            return v
    if isinstance(v, int) or (float(v).is_integer() and abs(v) >= 10):
        return f"{int(v)}"
    return f"{v:.{nd}f}" if abs(v) < 10 else f"{v:.1f}"


def _coupable(txt: str) -> str:
    """Autorise le retour à la ligne dans les chemins et les noms de runs (sinon ils élargissent le bloc)."""
    s = str(txt)
    for c in ("\\", "/", "_"):
        s = s.replace(c, c + "​")
    return s


def _metric(d: dict, *cles):
    return next((d[k] for k in cles if k in d and d[k] not in (None, "")), None)


class _Table(QTableWidget):
    """Tableau en lecture seule, hauteur ajustée au contenu (pas de défilement vertical interne)."""

    def __init__(self, headers: list[str], rows: list[list], bold_row: int | None = None, first_stretch=True):
        super().__init__(len(rows), len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().hide()
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        gras = QFont()
        gras.setBold(True)
        for i, r in enumerate(rows):
            for j, x in enumerate(r):
                it = QTableWidgetItem(str(x))
                if j > 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if i == bold_row:
                    it.setFont(gras)
                    it.setForeground(QColor(current("accent")))
                it.setToolTip(str(x))
                self.setItem(i, j, it)
        h = self.horizontalHeader()
        h.setMinimumSectionSize(44)
        for j in range(len(headers)):
            h.setSectionResizeMode(j, QHeaderView.ResizeMode.ResizeToContents)
        if first_stretch and headers:
            h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.resizeRowsToContents()
        self._fit()

    def _fit(self) -> None:
        hauteur = self.horizontalHeader().height() + sum(self.rowHeight(i) for i in range(self.rowCount()))
        barre = self.horizontalScrollBar().sizeHint().height() if self.horizontalScrollBar().isVisible() else 0
        self.setFixedHeight(hauteur + 2 * self.frameWidth() + barre + 2)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()


def _form(pairs: list[tuple[str, str]]) -> QWidget:
    """Lignes « clé : valeur » ; la valeur passe à la ligne et se sélectionne à la souris.
    Les étiquettes de valeur restent accessibles par w.valeurs[clé] (mise à jour en direct)."""
    w = QWidget()
    w.valeurs = {}
    g = QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(10)
    g.setVerticalSpacing(3)
    for i, (k, v) in enumerate(pairs):
        kl = QLabel(k)
        kl.setObjectName("muted")
        kl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        vl = QLabel(v)
        vl.setWordWrap(True)
        vl.setTextFormat(Qt.TextFormat.RichText)
        vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        vl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        g.addWidget(kl, i, 0)
        g.addWidget(vl, i, 1)
        w.valeurs[k] = vl
    g.setColumnStretch(1, 1)
    return w


def _stats(items: list[tuple[str, str, str]], cols: int = 3) -> QWidget:
    """Petites cartes (titre, valeur, info-bulle) en grille."""
    w = QWidget()
    g = QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    g.setSpacing(4)
    for i, (t, v, tip) in enumerate(items):
        g.addWidget(MiniStat(t, v, tip), i // cols, i % cols)
    for c in range(cols):
        g.setColumnStretch(c, 1)
    return w


def _titre(txt: str) -> QLabel:
    lab = QLabel(txt)
    lab.setObjectName("rowTitle")
    lab.setWordWrap(True)
    return lab


def _note(txt: str) -> QLabel:
    lab = QLabel(txt)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    lab.setTextFormat(Qt.TextFormat.RichText)
    lab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return lab


def _carte(titre: str) -> tuple[QGroupBox, QVBoxLayout]:
    g = QGroupBox(titre)
    v = QVBoxLayout(g)
    v.setContentsMargins(10, 12, 10, 10)
    v.setSpacing(6)
    return g, v


def _defile(w: QWidget) -> QScrollArea:
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.Shape.NoFrame)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    s.setWidget(w)
    s.setMinimumWidth(0)
    return s


# ================================================================= bloc
class ModelsTab(QWidget):
    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        self._cat: QLabel | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        lay.addWidget(self.tabs)
        self.page_modeles = QWidget()
        self.tabs.addTab(_defile(self.page_modeles), "Modèles")
        self.tabs.addTab(self._latences(), "Latences")
        self.tabs.addTab(self._rapports(), "Rapports")
        g = QTextBrowser()
        g.setHtml(GLOSSAIRE)
        g.setFrameShape(QFrame.Shape.NoFrame)
        self.tabs.addTab(g, "Glossaire")
        self.tabs.setTabToolTip(0, "Modèles chargés et leurs résultats d'évaluation")
        self.tabs.setTabToolTip(1, "Durées mesurées en direct, étape par étape")
        self.tabs.setTabToolTip(2, "Journaux d'évaluation produits par les notebooks Colab")
        self.rebuild()
        core.models_changed.connect(self.rebuild)

    # ------------------------------------------------------------ page « Modèles »
    def rebuild(self) -> None:
        old = self.page_modeles.layout()
        if old is not None:
            while old.count():
                it = old.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            QWidget().setLayout(old)
        lay = QVBoxLayout(self.page_modeles)
        lay.setContentsMargins(6, 4, 6, 8)
        lay.setSpacing(8)
        for carte in (self._carte_detecteur(), self._carte_comparaison(), self._carte_suivi(), self._carte_reid(),
                      self._carte_reid_personnes(), self._carte_paquet()):
            lay.addWidget(carte)
        lay.addStretch(1)

    def _carte_detecteur(self) -> QGroupBox:
        core, pack = self.core, self.core.pack
        det = core.det_info
        g, v = _carte("Détecteur actif")
        if det is None:
            v.addWidget(_note("Aucun détecteur chargé."))
            return g
        v.addWidget(_titre(det.label))
        m = det.metrics
        v.addWidget(_stats([
            ("mAP50-95", _num(_metric(m, "mAP50-95", "map50_95", "map")), "Métrique principale (jeu de test)"),
            ("mAP50", _num(_metric(m, "mAP50", "map50")), "Recouvrement ≥ 50 %"),
            ("Précision", _num(_metric(m, "P", "precision")), "Part des détections justes"),
            ("Rappel", _num(_metric(m, "R", "recall")), "Part des objets réels détectés"),
            ("Personnes", _num(_metric(m, "personne_mAP50-95")), "mAP50-95 de la classe personne"),
            ("Véhicules", _num(_metric(m, "vehicule_mAP50-95")), "mAP50-95 de la classe véhicule"),
        ]))
        prec = core.detector.precision_label if core.detector else "?"
        thr = core.conf_thresholds()
        brut = next((d for d in pack.manifest.get("detecteurs", []) if d.get("run") == det.run), {})
        pairs = [
            ("Run", _coupable(det.run)),
            ("Fichier", f"{_coupable(det.path.name)} · {det.size_mb:.0f} Mo"),
            ("Appareil", f"{core.device_label} · {prec}"),
            ("Résolution", f"{core.settings.imgsz or det.imgsz} px (entraîné à {det.imgsz} px)"),
            ("Seuils", f"personne {thr[0]:.2f} · véhicule {thr[1]:.2f}"
                       + (f"<br><span style='color:{current('muted')}'>paquet : personne "
                          f"{det.conf.get('personne', 0):.2f} · véhicule {det.conf.get('vehicule', 0):.2f}</span>"
                          if det.conf else "")),
            ("Classes", ", ".join(pack.classes.values())),
        ]
        if brut.get("dataset"):
            pairs.append(("Données", f"{brut['dataset']} (labels {brut.get('empreinte_labels', '?')})"))
        if m.get("jeu"):
            pairs.append(("Test", str(m["jeu"])))
        v.addWidget(_form(pairs))
        if det.latency:
            lignes, gpu = [], ""
            for res, x in sorted(det.latency.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
                if isinstance(x, dict):
                    lignes.append([f"{res} px", _num(x.get("p50"), 2), _num(x.get("p95"), 2) if "p95" in x else "—"])
                    gpu = gpu or x.get("gpu", "")
                else:
                    lignes.append([f"{res} px", _num(x, 2), "—"])
            v.addWidget(_note("Latence mesurée sur Colab (ms par image)" + (f" · {gpu}" if gpu else "")))
            v.addWidget(_Table(["Résolution", "p50", "p95"], lignes))
        return g

    def _carte_comparaison(self) -> QGroupBox:
        core, pack = self.core, self.core.pack
        g, v = _carte("Détecteurs du paquet")
        actif = core.det_info.run if core.det_info else ""
        rows, gras = [], None
        dets = sorted(pack.detectors, key=lambda d: -(float(_metric(d.metrics, "mAP50-95", "map50_95", "map") or 0)))
        for i, d in enumerate(dets):
            m = d.metrics
            lat = d.latency.get(str(d.imgsz), d.latency.get(d.imgsz)) if d.latency else None
            lat = lat.get("p50") if isinstance(lat, dict) else lat
            if d.run == actif:
                gras = i
            rows.append([f"{'▶ ' if d.run == actif else ''}{d.architecture} {d.imgsz}",
                         _num(_metric(m, "mAP50-95", "map50_95", "map")), _num(_metric(m, "mAP50", "map50")),
                         _num(_metric(m, "P")), _num(_metric(m, "R")), f"{d.size_mb:.0f} Mo",
                         _num(lat, 2) if lat is not None else "—"])
        v.addWidget(_Table(["Modèle", "mAP50-95", "mAP50", "P", "R", "Taille", "ms"], rows, gras))
        v.addWidget(_note("▶ détecteur en cours. Latence : p50 sur Colab à la résolution d'entraînement. "
                          "Changer : Paramètres → Modèle."))
        return g

    def _carte_suivi(self) -> QGroupBox:
        core, pack = self.core, self.core.pack
        tr = pack.trackers
        s = core.settings
        g, v = _carte("Suivi (tracking)")
        v.addWidget(_titre(f"{s.tracker} → {core.tracker_label()}"))
        v.addWidget(_form([
            ("Retenu (nb 04)", str(tr.get("retenu", "?"))),
            ("Mémoire", (f"{s.track_buffer_s:.1f} s" if s.track_buffer_s >= 0 else "réglée au notebook 04")
             + " pour les pistes perdues"),
            ("Caméra", "compensation de mouvement " + ("activée" if s.gmc else "désactivée")),
            ("Confirmation", f"après {s.min_track_frames} images"),
            ("Seuil", f"détections ≥ {_num(core.conf_detection, 2)} transmises au tracker"),
        ]))
        res = tr.get("resultats_test")
        if isinstance(res, dict) and res:
            cles = []
            for x in res.values():
                if isinstance(x, dict):
                    cles += [k for k in x if k not in cles]
            if cles:
                noms = {"ms_image": "ms"}
                rows = [[jeu] + [_num(x.get(k), 2) if isinstance(x, dict) else "—" for k in cles]
                        for jeu, x in res.items()]
                v.addWidget(_note(f"Résultats de test du tracker retenu ({tr.get('retenu', '?')}) :"))
                v.addWidget(_Table(["Jeu"] + [noms.get(k, k) for k in cles], rows))
            else:
                v.addWidget(_form([(k, _num(x)) for k, x in res.items()]))
        return g

    def _carte_reid(self) -> QGroupBox:
        core, pack = self.core, self.core.pack
        r = pack.reid
        g, v = _carte("Ré-identification des véhicules")
        if not r:
            v.addWidget(_note("Le paquet ne contient pas de modèle de ré-identification."))
            return g
        etat = ("chargée" if core.reid_model is not None else "non chargée") + \
               (" · active" if core.settings.reid_enabled and core.reid_model is not None else " · inactive")
        couleur = current("ok") if core.reid_model is not None and core.settings.reid_enabled else current("warn")
        v.addWidget(_titre(f"ResNet50 · <span style='color:{couleur}'>{etat}</span>"))
        met = r.get("metriques") or {}

        def pct(x):
            return f"{float(x):.1f} %" if x not in (None, "") else "—"
        v.addWidget(_stats([
            ("mAP", pct(met.get("mAP")), "Qualité du classement complet"),
            ("Rank-1", pct(met.get("Rank-1")), "Bonne réponse en 1ʳᵉ position"),
            ("Rank-5", pct(met.get("Rank-5")), "Bonne réponse dans les 5 premières"),
            ("Rank-10", pct(met.get("Rank-10")), "Bonne réponse dans les 10 premières"),
            ("IDF1 multi-cam", pct(r.get("idf1_multicamera")), "Suivi multi-caméras (notebook 06)"),
            ("Requêtes", _num(met.get("requetes")), "Nombre de requêtes de l'évaluation"),
        ]))
        e, s = r.get("entree", {}), r.get("sortie", {})
        hw = e.get("taille_hw", ["?", "?"])
        pairs = [
            ("Fichier", _coupable(Path(r.get("fichier", {}).get("chemin", "?")).name)
             + (f" · {r['fichier']['taille_mo']:.0f} Mo" if r.get("fichier", {}).get("taille_mo") else "")),
            ("Entrée", f"{hw[0]} × {hw[1]} px, {e.get('ordre_canaux', 'RGB')}"),
            ("Sortie", f"vecteur de {s.get('dimension', '?')} valeurs, similarité {s.get('similarite', 'cosinus')}"
                       + (" · retournement horizontal" if s.get("tta_flip_horizontal") else "")),
            ("Seuil", f"<b>{core.reid_threshold:.3f}</b> (paquet : {pack.reid_threshold:.3f})"),
            ("Association", core.gallery.assoc.resume() + " (choisie au notebook 06)"),
            ("Catalogue", self._texte_catalogue()),
        ]
        if r.get("scenarios_train") or r.get("scenarios_eval"):
            pairs.append(("Scénarios", f"entraînement {', '.join(r.get('scenarios_train', []))} · "
                                       f"évaluation {', '.join(r.get('scenarios_eval', []))} (jamais vus)"))
        f = _form(pairs)
        self._cat = f.valeurs["Catalogue"]
        v.addWidget(f)
        return g

    def _carte_reid_personnes(self) -> QGroupBox:
        core, pack = self.core, self.core.pack
        r = pack.reid_person
        g, v = _carte("Ré-identification des personnes")
        if not r:
            v.addWidget(_note("Le paquet ne contient pas de modèle Re-ID des personnes (notebook 05b puis 07) : une "
                              "personne reçoit un nouveau numéro à chaque passage, et à chaque tour d'une vidéo en boucle."))
            return g
        actif = core.person_reid_active
        etat = ("chargée" if core.reid_person_model is not None else "non chargée") + (" · active" if actif else " · inactive")
        v.addWidget(_titre(f"ResNet50 · <span style='color:{current('ok') if actif else current('warn')}'>{etat}</span>"))
        met, sd = r.get("metriques") or {}, r.get("seuil_detail") or {}

        def pct(x):
            return f"{float(x):.1f} %" if x not in (None, "") else "—"
        v.addWidget(_stats([
            ("mAP", pct(met.get("mAP")), "Qualité du classement complet (caméras différentes)"),
            ("Rank-1", pct(met.get("Rank-1")), "Bonne réponse en 1ʳᵉ position"),
            ("Précision", pct(100 * sd["precision"]) if sd.get("precision") is not None else "—",
             "Reconnaissances justes au seuil retenu"),
            ("Rappel", pct(100 * sd["rappel"]) if sd.get("rappel") is not None else "—",
             "Personnes reconnues au seuil retenu"),
        ]))
        hw = (r.get("entree") or {}).get("taille_hw", ["?", "?"])
        v.addWidget(_form([
            ("Fichier", _coupable(Path(r.get("fichier", {}).get("chemin", "?")).name)),
            ("Entrée", f"{hw[0]} × {hw[1]} px"),
            ("Seuil", f"<b>{pack.reid_person_threshold:.3f}</b> (choisi au notebook 05b)"),
            ("Association", core.person_gallery.assoc.resume()),
            ("Évaluation", str(r.get("evaluation", "—"))),
            ("Catalogue", f"{len(core.person_gallery.ids)} personnes mémorisées (session en cours)"),
        ]))
        return g

    def _texte_catalogue(self) -> str:
        c = self.core
        return f"{len(c.gallery.ids)} véhicules mémorisés · rétention {c.settings.reid_retention_h:.0f} h"

    def _carte_paquet(self) -> QGroupBox:
        core, pack = self.core, self.core.pack
        mf = pack.manifest
        g, v = _carte("Paquet de modèles")
        v.addWidget(_titre(mf.get("nom", "Paquet Sentinel")))
        env = mf.get("environnement_creation", {})
        pairs = [("Version", str(pack.version)), ("Projet", str(mf.get("projet", "—")))]
        if env:
            pairs.append(("Créé avec", " · ".join(f"{k} {x}" for k, x in env.items() if k != "date")))
            if env.get("date"):
                pairs.append(("Date", str(env["date"]).replace("T", " ")))
        pairs.append(("Dossier", _coupable(pack.root)))
        if core.pack_problems:
            etat = "<br>".join(f"<span style='color:{current('err')}'>{p}</span>" for p in core.pack_problems)
        else:
            etat = f"<span style='color:{current('ok')}'>empreintes sha256 vérifiées</span>"
        if core.pack_warning:
            etat += f"<br><span style='color:{current('warn')}'>{core.pack_warning}</span>"
        pairs.append(("Intégrité", etat))
        v.addWidget(_form(pairs))
        ex = pack.samples
        if ex:
            v.addWidget(_note(f"Vidéos d'exemple ({len(ex)}) : page d'accueil ou Fichier → Sources récentes et exemples."))
            v.addWidget(_Table(["Vidéo", "i/s"], [[e["description"], _num(e.get("fps"))] for e in ex]))
        demos = pack.demos
        if demos:
            v.addWidget(_note(f"Démos ({len(demos)}) : menu Démo de la barre du haut."))
            v.addWidget(_Table(["Démo", "Vues", "Jeu de données", "Licence"],
                               [[d.get("titre", d["id"]), str(len(d["videos"])), d.get("dataset", "—"), d.get("licence", "—")]
                                for d in demos]))
        return g

    # ------------------------------------------------------------ latences
    def _latences(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 6, 6, 6)
        h = QHBoxLayout()
        h.addWidget(QLabel("Source :"))
        self.lat_src = QComboBox()
        self.lat_src.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.lat_src.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.lat_src.setMinimumContentsLength(8)
        self.lat_src.setPlaceholderText("aucune source")
        h.addWidget(self.lat_src, 1)
        v.addLayout(h)
        self.lat_stats = [MiniStat("Reçues", "—", "Images reçues de la source par seconde"),
                          MiniStat("Analysées", "—", "Images analysées par seconde"),
                          MiniStat("Éjectées", "—", "Images remplacées par une plus récente avant analyse")]
        sg = QGridLayout()
        sg.setSpacing(4)
        for i, c in enumerate(self.lat_stats):
            sg.addWidget(c, 0, i)
            sg.setColumnStretch(i, 1)
        v.addLayout(sg)
        self.lat = _Table(["Étape", "p50 (ms)", "p95 (ms)"], [[nom, "—", "—"] for _, nom in ETAPES])
        v.addWidget(self.lat)
        self.lat_info = _note("Lancez une source pour voir les durées mesurées en direct.")
        v.addWidget(self.lat_info)
        v.addStretch(1)
        return _defile(w)

    def update_metrics(self, data: dict) -> None:
        if not self.isVisible():                       # bloc masqué : rien à mettre à jour
            return
        if self._cat is not None:
            try:
                self._cat.setText(self._texte_catalogue())
            except RuntimeError:                       # carte reconstruite entre-temps
                self._cat = None
        srcs = data["sources"]
        ids = [self.lat_src.itemData(i) for i in range(self.lat_src.count())]
        if ids != list(srcs):
            cur = self.lat_src.currentData()
            self.lat_src.clear()
            for sid, m in srcs.items():
                self.lat_src.addItem(m["nom"], sid)
            self.lat_src.setCurrentIndex(max(0, self.lat_src.findData(cur)) if srcs else -1)
        m = srcs.get(self.lat_src.currentData())
        if not m:
            return
        for i, (k, _) in enumerate(ETAPES):
            p50, p95 = m["latences"].get(k, (None, None))
            self.lat.item(i, 1).setText(f"{p50:.1f}" if p50 is not None else "—")
            self.lat.item(i, 2).setText(f"{p95:.1f}" if p95 is not None else "—")
        drop = 100 * m["drop"]
        self.lat_stats[0].set(f"{m['fps_source']:.1f} i/s")
        self.lat_stats[1].set(f"{m['fps_analyse']:.1f} i/s")
        self.lat_stats[2].set(f"{drop:.0f} %", current("warn") if drop > 50 else None)
        self.lat_info.setText(f"{m['ejectees']} images éjectées sur {m['produites']} reçues. Elles arrivent pendant "
                              "l'analyse de la précédente : le logiciel analyse toujours la plus récente, "
                              "le retard ne s'accumule pas.")

    # ------------------------------------------------------------ rapports
    def _liste_rapports(self) -> list[tuple[str, Path]]:
        pack = self.core.pack
        out, vus = [], set()
        for k, p in pack.reports.items():
            out.append((NOMS_RAPPORTS.get(k, k.replace("_", " ").capitalize()), p))
            vus.add(p.resolve())
        dossier = pack.root / "reports"
        if dossier.is_dir():                           # autres journaux (validation détaillée, figures…)
            for p in sorted(dossier.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".csv", ".json", ".png", ".jpg", ".jpeg", ".txt", ".md") \
                        and p.resolve() not in vus:
                    rel = p.relative_to(dossier)
                    nom = p.stem.replace("_", " ")
                    out.append((f"{rel.parent.as_posix().replace('_', ' ').capitalize()} : {nom}"
                                if rel.parent.as_posix() != "." else nom.capitalize(), p))
        return out

    def _rapports(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 6, 6, 6)
        self.rap = QComboBox()
        self.rap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.rap.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.rap.setMinimumContentsLength(10)
        for nom, p in self._liste_rapports():
            self.rap.addItem(nom, str(p))
            self.rap.setItemData(self.rap.count() - 1, str(p), Qt.ItemDataRole.ToolTipRole)
        v.addWidget(self.rap)
        self.rap_info = _note("")
        v.addWidget(self.rap_info)
        self.rap_table = QTableWidget()
        self.rap_table.verticalHeader().hide()
        self.rap_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rap_table.setAlternatingRowColors(True)
        self.rap_table.setSortingEnabled(True)
        self.rap_table.setWordWrap(False)
        self.rap_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.rap_table.horizontalHeader().setStretchLastSection(False)
        self.rap_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.rap_text = QTextBrowser()
        self.rap_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.rap_img = QLabel()
        self.rap_img.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.rap_img.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self._pix: QPixmap | None = None
        for x in (self.rap_table, self.rap_text, self.rap_img):
            v.addWidget(x, 1)
            x.hide()
        self.rap.currentIndexChanged.connect(self._load_report)
        if self.rap.count():
            self._load_report()
        else:
            self._montrer(self.rap_text)
            self.rap_text.setPlainText("Le paquet ne contient pas de rapport.")
        return w

    def _montrer(self, w: QWidget) -> None:
        for x in (self.rap_table, self.rap_text, self.rap_img):
            x.setVisible(x is w)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._ajuster_image()

    def _ajuster_image(self) -> None:
        if self._pix is not None and self.rap_img.isVisible() and self.rap_img.width() > 10:
            self.rap_img.setPixmap(self._pix.scaledToWidth(self.rap_img.width(),
                                                            Qt.TransformationMode.SmoothTransformation))

    def _load_report(self) -> None:
        p = self.rap.currentData()
        if not p:
            return
        self._pix = None
        self.rap_text.clear()
        suf = Path(p).suffix.lower()
        try:
            if suf == ".csv":
                with open(p, encoding="utf-8-sig", newline="") as f:
                    rows = list(csv.reader(f))
                t = self.rap_table
                t.setSortingEnabled(False)
                t.clear()
                if rows:
                    t.setColumnCount(len(rows[0]))
                    t.setRowCount(len(rows) - 1)
                    t.setHorizontalHeaderLabels(rows[0])
                    for i, r in enumerate(rows[1:]):
                        for j, x in enumerate(r):
                            it = QTableWidgetItem()
                            try:
                                val = float(x)
                                it.setData(Qt.ItemDataRole.DisplayRole, round(val, 3) if not val.is_integer()
                                           else int(val))
                                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                            except ValueError:
                                it.setText(x)
                            it.setToolTip(x)
                            t.setItem(i, j, it)
                    t.resizeColumnsToContents()
                    for j in range(t.columnCount()):           # noms de runs très longs : coupés au milieu
                        t.setColumnWidth(j, min(t.columnWidth(j), 220))
                t.setSortingEnabled(True)
                self.rap_info.setText(f"{max(0, len(rows) - 1)} lignes · {len(rows[0]) if rows else 0} colonnes · "
                                      "clic sur un en-tête pour trier, survol pour la valeur complète")
                self._montrer(t)
            elif suf == ".json":
                with open(p, encoding="utf-8") as f:
                    self.rap_text.setPlainText(json.dumps(json.load(f), indent=2, ensure_ascii=False))
                self.rap_info.setText(Path(p).name)
                self._montrer(self.rap_text)
            elif suf in (".png", ".jpg", ".jpeg"):
                self._pix = QPixmap(p)
                self.rap_info.setText(f"{Path(p).name} · {self._pix.width()} × {self._pix.height()} px")
                self._montrer(self.rap_img)
                self._ajuster_image()
            else:
                with open(p, encoding="utf-8", errors="replace") as f:
                    txt = f.read()
                if suf == ".md":
                    self.rap_text.setMarkdown(txt)
                elif suf in (".html", ".htm"):
                    self.rap_text.setHtml(txt)
                else:
                    self.rap_text.setPlainText(txt)
                self.rap_info.setText(Path(p).name)
                self._montrer(self.rap_text)
        except (OSError, ValueError) as e:
            self.rap_text.setPlainText(f"Lecture impossible : {e}")
            self.rap_info.setText("")
            self._montrer(self.rap_text)
