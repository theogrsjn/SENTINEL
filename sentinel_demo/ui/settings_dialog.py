"""Fenêtre « Paramètres » : un onglet par thème, appliqués à chaud (le détecteur est rechargé si nécessaire)."""
from __future__ import annotations

from dataclasses import fields

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTabWidget, QWidget)

from ..config import RELOAD_DETECTOR, Settings
from ..utils.gpu import cpu_threads, list_devices


class SettingsDialog(QDialog):
    def __init__(self, core, parent=None, page: str | None = None):
        super().__init__(parent)
        self.core = core
        self.setWindowTitle("Paramètres")
        self.resize(680, 620)
        self.s = core.settings.copy()
        self.w: dict[str, QWidget] = {}
        lay = QFormLayout(self)
        self.tabs = QTabWidget()
        lay.addRow(self.tabs)
        p = core.pack

        # ---------------------------------------------------------------- modèle
        f = self._page("Modèle")
        det = QComboBox()
        for d in p.detectors:
            det.addItem(f"{d.label} — {d.run}", d.run)
        det.setCurrentIndex(max(0, det.findData(core.det_info.run)))
        self.w["detector_run"] = det
        f.addRow("Détecteur :", det)
        self._spin(f, "imgsz", "Résolution d'analyse (0 = celle du modèle) :", 0, 1920, step=32,
                   tip="Plus grand = petits objets mieux vus mais plus lent. Multiple de 32.")
        c = core.det_info.conf
        self._dspin(f, "conf_personne", f"Seuil personne (-1 = paquet : {c.get('personne', 0.3):.2f}) :", -1, 1, 0.01)
        self._dspin(f, "conf_vehicule", f"Seuil véhicule (-1 = paquet : {c.get('vehicule', 0.4):.2f}) :", -1, 1, 0.01)
        self._dspin(f, "iou", "Seuil NMS (IoU) :", 0.1, 0.95, 0.05)
        self._spin(f, "max_det", "Détections max par image :", 10, 3000)
        self._check(f, "detect_personnes", "Détecter les personnes")
        self._check(f, "detect_vehicules", "Détecter les véhicules")
        self._check(f, "shared_model", "Un seul modèle pour toutes les sources (moins de mémoire)")
        f.addRow(QLabel("<b>Un modèle par caméra</b>"))
        self._check(f, "per_source_models", "Choisir un modèle de détection pour chaque caméra")
        self.w["per_source_models"].setToolTip(
            "Désactivé : le détecteur ci-dessus analyse toutes les caméras. Activé : chaque caméra peut utiliser un "
            "autre détecteur du paquet (ex. Maximal sur l'entrée, Rapide ailleurs). Chaque modèle différent occupe sa "
            "propre mémoire sur la carte graphique ; les images des caméras qui partagent un modèle restent "
            "regroupées en lots.")
        self.cam_models: dict[str, QComboBox] = {}
        urls = {}
        for rt in core.sources.values():
            urls.setdefault(rt.spec.url, rt.spec.name)
        for u in (self.s.source_detectors or {}):
            urls.setdefault(u, u)
        if not urls:
            n = QLabel("<i>Aucune caméra ouverte : ouvrez une source, puis choisissez son modèle ici ou par un clic "
                       "droit dans le bloc « Sources ».</i>")
            n.setWordWrap(True)
            f.addRow(n)
        for u, nom in urls.items():
            cb = QComboBox()
            cb.addItem("Modèle général", "")
            for d in p.detectors:
                cb.addItem(d.label, d.run)
            cb.setCurrentIndex(max(0, cb.findData((self.s.source_detectors or {}).get(u, ""))))
            cb.setToolTip(u)
            self.cam_models[u] = cb
            f.addRow(f"  {nom[:40]} :", cb)
        self.w["per_source_models"].toggled.connect(lambda on: [c.setEnabled(on) for c in self.cam_models.values()])
        for c in self.cam_models.values():
            c.setEnabled(self.s.per_source_models)

        # ---------------------------------------------------------------- matériel et performances
        f = self._page("Matériel et performances")
        devices = list_devices()
        dev = QComboBox()
        dev.addItem("Automatique (première carte graphique, sinon processeur)", "auto")
        for d in devices:
            dev.addItem(f"{'Carte graphique' if d['kind'] == 'gpu' else 'Processeur'} : {d['name']} "
                        f"({d['id']}, {d['detail']})", d["id"])
        dev.setCurrentIndex(max(0, dev.findData(self.s.device)))
        self.w["device"] = dev
        f.addRow("Détection (YOLO) sur :", dev)
        rd = QComboBox()
        rd.addItem("Même appareil que la détection", "auto")
        rd.addItem("Processeur (laisse la carte graphique à la détection)", "cpu")
        for d in devices:
            if d["kind"] == "gpu" and d["id"].startswith("cuda"):
                rd.addItem(f"{d['name']} ({d['id']})", d["id"])
        rd.setCurrentIndex(max(0, rd.findData(self.s.reid_device)))
        self.w["reid_device"] = rd
        f.addRow("Ré-identification sur :", rd)
        self._check(f, "fp16", "Demi-précision FP16 sur carte graphique (≈ 2× plus rapide, même précision)")
        self._spin(f, "batch_max", "Lots GPU : images détectées ensemble (max) :", 1, 16,
                   tip="Les images de plusieurs caméras sont regroupées en un seul passage du modèle. "
                       "1 = une image à la fois (moins de mémoire).")
        self._check(f, "pipeline_overlap", "Chevauchement : détecter l'image suivante pendant le suivi de la courante")
        etat = getattr(core.detector, "direct_state", "—") if core.detector else "—"
        self._check(f, "direct_inference", f"Inférence directe, sans la surcouche Ultralytics (état : {etat})")
        self.w["direct_inference"].setToolTip(
            "Prépare les images et lit la sortie du modèle YOLO26 directement (quelques ms de moins par image). "
            "Comparée au chemin Ultralytics sur les premières images : abandonnée automatiquement au moindre écart.")
        self._check(f, "cudnn_benchmark", "Optimisation cuDNN (choisit les noyaux les plus rapides au démarrage)")
        self._spin(f, "cpu_threads", f"Threads processeur pour PyTorch (0 = auto, {cpu_threads()} dispo) :", 0,
                   max(1, cpu_threads()),
                   tip="Utilisés par la détection sur processeur et la ré-identification sur processeur.")
        self._dspin(f, "max_fps_analyse", "Analyses par seconde max par source (0 = sans limite) :", 0, 120, 1,
                    tip="Limiter laisse de la marge aux autres sources et au reste de l'ordinateur.")
        f.addRow(QLabel("<b>Vidéo et affichage</b>"))
        self._spin(f, "max_frame_width", "Réduire les images plus larges que (px, 0 = jamais) :", 0, 7680, step=320,
                   tip="Les vidéos 4K sont réduites dès leur réception : décodage, dessin et mémoire plus légers.")
        self._check(f, "hw_decode", "Décodage vidéo par la carte graphique (si le pilote le permet)")
        self._spin(f, "replay_fps", "Images/s gardées pour la relecture (0 = toutes) :", 0, 60,
                   tip="La relecture et les extraits des fiches n'ont pas besoin de plus de 15 images/s : "
                       "moins de compression JPEG et de mémoire par source.")
        self._spin(f, "display_fps", "Rafraîchissement de l'affichage (images/s) :", 5, 120)
        self._spin(f, "render_threads", "Threads de dessin des vidéos :", 1, 8,
                   tip="Les vidéos affichées sont dessinées hors de l'interface ; augmenter avec beaucoup de sources.")
        self._check(f, "ask_at_startup", "Afficher les choix de démarrage (matériel, profil, disposition…)")
        f.addRow(QLabel(f"<i>Appareil actuel : {core.device_label}</i>"))

        # ---------------------------------------------------------------- suivi
        f = self._page("Suivi")
        tr = QComboBox()
        for n in p.tracker_names():
            tr.addItem(p.tracker_label(n), n)
        tr.setToolTip("Toutes les variantes évaluées au notebook 04 ; la première est la meilleure sur la validation.")
        i = tr.findData(self.s.tracker)
        tr.setCurrentIndex(i if i >= 0 else max(0, tr.findData(p.default_tracker)))
        self.w["tracker"] = tr
        f.addRow("Tracker :", tr)
        self._dspin(f, "track_buffer_s", "Mémoire d'une piste perdue (s, -1 = paquet) :", -1, 30, 0.5,
                    tip="Durée pendant laquelle un objet masqué peut réapparaître avec le même numéro. "
                        "-1 = valeur réglée au notebook 04.")
        self._check(f, "gmc", "Compensation du mouvement de la caméra (caméras mobiles seulement)")
        self._spin(f, "min_track_frames", "Images avant confirmation d'un objet :", 1, 60)

        # ---------------------------------------------------------------- Re-ID
        f = self._page("Ré-identification")
        self._check(f, "reid_enabled", "Activer la ré-identification (« déjà vu »)")
        self._dspin(f, "reid_threshold", f"Seuil de similarité (-1 = paquet : {p.reid_threshold:.3f}) :", -1, 1, 0.01,
                    tip="Plus haut = moins de fausses reconnaissances mais plus de véhicules non reconnus.")
        self._spin(f, "reid_crops", "Photos utilisées par passage :", 1, 20)
        self._spin(f, "reid_min_crop", "Taille minimale d'une photo (px) :", 16, 256)
        self._dspin(f, "reid_retention_h", "Mémoire du catalogue (heures) :", 0.5, 24 * 30, 1)
        self._check(f, "reid_cross_source", "Reconnaître un objet d'une caméra à l'autre")
        self._check(f, "reid_persons", "Ré-identifier aussi les personnes (P#n stable d'un passage à l'autre)")
        a = self.w["reid_persons"]
        if p.reid_person_path is None:
            a.setEnabled(False)
            a.setToolTip("Le paquet ne contient pas de modèle Re-ID des personnes (notebook 05b, puis 07).")
        else:
            a.setToolTip(f"Seuil du paquet : {p.reid_person_threshold:.3f}. Coûte un peu de calcul par personne "
                         "(utile surtout avec une carte graphique).")

        # ---------------------------------------------------------------- sources
        f = self._page("Sources")
        self._dspin(f, "timeout_s", "Délai de connexion (s) :", 1, 120, 1)
        self._check(f, "reconnect", "Reconnexion automatique")
        self._check(f, "file_realtime", "Fichiers lus en temps réel (sinon chaque image est analysée)")
        self._check(f, "file_loop", "Fichiers lus en boucle")

        # ---------------------------------------------------------------- affichage
        f = self._page("Affichage")
        mode = QComboBox()
        mode.addItem("Fluide synchronisé (léger retard, boîtes collées aux objets) — recommandé", "synchro")
        mode.addItem("Fluide en direct (aucun retard, boîtes anticipées)", "fluide")
        mode.addItem("Images analysées seulement (boîtes exactes, saccadé)", "analysee")
        mode.setCurrentIndex(max(0, mode.findData(self.s.display_mode)))
        self.w["display_mode"] = mode
        f.addRow("Affichage :", mode)
        for k, t in (("show_boxes", "Boîtes"), ("show_ids", "Numéros"), ("show_conf", "Confiances"),
                     ("show_trails", "Traînées"), ("show_zones", "Zones et lignes"), ("show_hud", "Bandeau d'infos dans les vidéos enregistrées")):
            self._check(f, k, t)
        self._check(f, "labels_persons", "Texte au-dessus des boîtes de personnes")
        self._check(f, "labels_vehicles", "Texte au-dessus des boîtes de véhicules")
        self._check(f, "show_colors", "Couleur des véhicules (blanc, gris…) dans ce texte")
        self._dspin(f, "trail_s", "Longueur des traînées (s) :", 0.5, 20, 0.5)
        self._spin(f, "thickness", "Épaisseur des traits :", 1, 8)
        self._spin(f, "min_info_px", "Objets plus petits que (px à l'écran) : contour seul :", 0, 200,
                   tip="Sans numéro, confiance ni trajectoire, quels que soient les réglages ci-dessus. En zoomant "
                       "(molette sur la vidéo), l'objet grossit et retrouve son affichage complet. 0 = toujours tout.")
        self._dspin(f, "timeshift_s", "Retour arrière gardé en mémoire (s, 0 = désactivé) :", 0, 1800, 30,
                    tip="Images analysées conservées pour revenir en arrière avec la barre de lecture sous la vidéo.")
        th = QComboBox()
        th.addItem("Sombre", "sombre")
        th.addItem("Clair", "clair")
        th.setCurrentIndex(max(0, th.findData(self.s.theme)))
        self.w["theme"] = th
        f.addRow("Thème :", th)

        # ---------------------------------------------------------------- alertes
        f = self._page("Alertes")
        ed = QPushButton("Gérer les alertes (par défaut et personnalisées)…")
        ed.setObjectName("primary")
        ed.setToolTip("Seuils, gravité, fenêtre et son de chaque alerte par défaut ; alertes personnalisées (zone, "
                      "plage horaire, jours…) ; en général ou pour une caméra. Aussi : menu Outils → Alertes.")
        ed.clicked.connect(self._open_alerts)
        f.addRow(ed)
        self._check(f, "snapshot_on_event", "Capture d'image à chaque alerte")
        self._check(f, "sound_alerts", "Son à chaque alerte")
        self._check(f, "popup_alerts", "Fenêtre d'alerte bien visible à chaque anomalie")
        self._dspin(f, "popup_s", "Durée d'affichage de la fenêtre (s) :", 2, 30, 1)
        self._spin(f, "record_split_min", "Enregistrements découpés toutes les (min) :", 1, 120)

        # ---------------------------------------------------------------- données
        f = self._page("Données")
        self._check(f, "store_images", "Enregistrer les photos des véhicules")
        self._check(f, "keep_person_photos", "Garder les vignettes des personnes")
        self._check(f, "blur_persons", "Flouter les personnes à l'écran et dans les enregistrements")
        self._spin(f, "retention_days", "Durée de conservation (jours) :", 1, 365)
        dd = QLineEdit(self.s.data_dir)
        dd.setPlaceholderText(str(core.data_dir))
        b = QPushButton("…")
        b.clicked.connect(lambda: (d := QFileDialog.getExistingDirectory(self, "Dossier de données")) and dd.setText(d))
        self.w["data_dir"] = dd
        h = QHBoxLayout()
        h.addWidget(dd)
        h.addWidget(b)
        f.addRow("Dossier des données (au prochain lancement) :", h)
        pk = QLineEdit(self.s.pack_path)
        b2 = QPushButton("…")
        b2.clicked.connect(lambda: (x := QFileDialog.getOpenFileName(self, "Paquet de modèles", "", "Paquet (*.zip manifest.json)")[0])
                           and pk.setText(x))
        self.w["pack_path"] = pk
        h2 = QHBoxLayout()
        h2.addWidget(pk)
        h2.addWidget(b2)
        f.addRow("Paquet de modèles (au prochain lancement) :", h2)
        from ..utils.distant import SERVEUR_DEFAUT
        sv = QLineEdit(self.s.serveur_url)
        sv.setPlaceholderText(SERVEUR_DEFAUT)
        sv.setToolTip("Serveur de fichiers (Docker) qui met à disposition le paquet de modèles et les vidéos de démo")
        self.w["serveur_url"] = sv
        f.addRow("Serveur de fichiers :", sv)
        self._check(f, "telechargement_auto", "Au démarrage, télécharger le dernier paquet publié sur le serveur")
        purge = QPushButton("Effacer les données…")
        purge.setToolTip("Historique, mise en relief, mémoire de relecture, fichiers : au choix. Les paramètres "
                         "sont conservés et les sources continuent de tourner.")
        purge.setObjectName("danger")
        purge.clicked.connect(self._purge)
        f.addRow(purge)
        usine = QPushButton("Réinitialisation d'usine…")
        usine.setObjectName("danger")
        usine.setToolTip("Efface toutes les données et tous les réglages, puis ferme le logiciel")
        usine.clicked.connect(self._factory_reset)
        f.addRow(usine)
        f.addRow(QLabel(f"Données actuelles : {core.data_dir}"))

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
                              | QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.RestoreDefaults)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        bb.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(self._defaults)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        lay.addRow(self.note)
        lay.addRow(bb)
        if page:
            for i in range(self.tabs.count()):
                if self.tabs.tabText(i) == page:
                    self.tabs.setCurrentIndex(i)

    # ---------------------------------------------------------------- aides
    def _page(self, titre: str) -> QFormLayout:
        w = QWidget()
        f = QFormLayout(w)
        self.tabs.addTab(w, titre)
        return f

    def _check(self, f: QFormLayout, key: str, text: str) -> None:
        c = QCheckBox(text)
        c.setChecked(bool(getattr(self.s, key)))
        self.w[key] = c
        f.addRow(c)

    def _spin(self, f, key, text, lo, hi, step=1, tip="") -> None:
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setValue(int(getattr(self.s, key)))
        if tip:
            s.setToolTip(tip)
        self.w[key] = s
        f.addRow(text, s)

    def _dspin(self, f, key, text, lo, hi, step, tip="") -> None:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(2 if step < 0.1 else 1)
        s.setValue(float(getattr(self.s, key)))
        if tip:
            s.setToolTip(tip)
        self.w[key] = s
        f.addRow(text, s)

    def _collect(self) -> Settings:
        s = self.core.settings.copy()
        for k, w in self.w.items():
            if isinstance(w, QCheckBox):
                v = w.isChecked()
            elif isinstance(w, QSpinBox):
                v = w.value()
            elif isinstance(w, QDoubleSpinBox):
                v = round(w.value(), 3)
            elif isinstance(w, QComboBox):
                v = w.currentData()
            else:
                v = w.text().strip()
            setattr(s, k, v)
        if hasattr(self, "cam_models"):
            d = dict(s.source_detectors or {})
            for u, cb in self.cam_models.items():
                run = cb.currentData() or ""
                if run and run != (s.detector_run or self.core.det_info.run):
                    d[u] = run
                else:
                    d.pop(u, None)
            s.source_detectors = d
        if not self.core.settings.detector_run and s.detector_run == self.core.det_info.run:
            s.detector_run = ""                     # garder « détecteur par défaut du paquet »
        return s

    def _set_widgets(self, s: Settings) -> None:
        for k, w in self.w.items():
            v = getattr(s, k)
            if isinstance(w, QCheckBox):
                w.setChecked(bool(v))
            elif isinstance(w, QSpinBox):
                w.setValue(int(v))
            elif isinstance(w, QDoubleSpinBox):
                w.setValue(float(v))
            elif isinstance(w, QComboBox):
                i = w.findData(v if v or k != "detector_run" else self.core.pack.detector("").run)
                w.setCurrentIndex(max(0, i))
            else:
                w.setText(str(v))

    def apply(self) -> set[str]:
        new = self._collect()
        modifs = {f.name for f in fields(Settings) if getattr(new, f.name) != getattr(self.core.settings, f.name)}
        if modifs & RELOAD_DETECTOR:
            self.note.setText("Rechargement du détecteur…")
            self.repaint()
        try:
            ch = self.core.apply_settings(new)
        except Exception as e:
            QMessageBox.critical(self, "Paramètres", f"Impossible d'appliquer ces paramètres :\n{e}")
            return set()
        self.note.setText(f"{len(ch)} paramètre(s) appliqué(s)." if ch else "Aucun changement.")
        if ch & {"data_dir", "pack_path", "serveur_url", "telechargement_auto"}:
            QMessageBox.information(self, "Paramètres", "Le dossier de données / le paquet changera au prochain lancement.")
        return ch

    def _ok(self) -> None:
        self.apply()
        self.accept()

    def _defaults(self) -> None:
        s = self.core.settings.copy()
        s.reset_defaults()
        self._set_widgets(s)
        self.note.setText("Valeurs par défaut chargées : cliquez sur Appliquer ou OK.")

    def _open_alerts(self) -> None:
        """Les paramètres sont modaux : l'éditeur s'ouvre par-dessus eux, modal lui aussi (sinon il reste bloqué
        derrière). Une fenêtre d'éditeur déjà ouverte depuis la fenêtre principale est fermée d'abord."""
        from .alerts_editor import AlertsEditor
        win = self.parent()
        ancien = getattr(win, "_editeur_alertes", None) if win is not None else None
        if ancien is not None:
            try:
                if ancien.isVisible() and not ancien.close():
                    return                           # modifications non enregistrées : l'utilisateur a annulé
            except RuntimeError:
                pass
        ed = AlertsEditor(self.core, self)
        ed.setModal(True)
        ed.exec()

    def _factory_reset(self) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Réinitialisation d'usine")
        box.setText("<b>Remettre Sentinel Vision à neuf ?</b>")
        box.setInformativeText(
            "Seront supprimés définitivement :<br>"
            "• tout l'historique (passages, événements, mesures, catalogue des véhicules) ;<br>"
            "• toutes les photos, captures d'écran, extraits exportés et vidéos enregistrées ;<br>"
            "• la liste des objets mis en relief et la mémoire de relecture ;<br>"
            "• les zones et lignes de chaque source ;<br>"
            "• tous les paramètres, la disposition des blocs et les journaux.<br><br>"
            "Le paquet de modèles est conservé. Les sources ouvertes sont arrêtées, puis le logiciel se ferme. "
            "<b>Cette action est irréversible.</b>")
        oui = box.addButton("Tout effacer et fermer", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(box.buttons()[-1])
        box.exec()
        if box.clickedButton() is not oui:
            return
        win = self.parent()
        self.reject()
        if win is not None and hasattr(win, "factory_reset"):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, win.factory_reset)

    def _purge(self) -> None:
        """Effacement des données au choix ; les sources continuent de tourner, les réglages sont conservés."""
        from PySide6.QtWidgets import QDialog as _D, QVBoxLayout as _V
        d = _D(self)
        d.setWindowTitle("Effacer les données")
        v = _V(d)
        t = QLabel("<b>Que faut-il effacer ?</b> Les sources ouvertes continuent d'être analysées ; les paramètres, "
                   "les zones et le paquet de modèles sont conservés.")
        t.setWordWrap(True)
        v.addWidget(t)
        cases = {
            "history": QCheckBox("Historique : passages, photos, événements, mesures, catalogue des véhicules, "
                                 "compteurs et cartes de densité"),
            "watch": QCheckBox(f"Mise en relief : la liste des objets suivis ({len(self.core.watch)})"),
            "replay": QCheckBox("Mémoire de relecture : images gardées pour revenir en arrière et pour les extraits"),
            "files": QCheckBox("Fichiers : captures d'écran, extraits exportés et vidéos enregistrées "
                               "(les enregistrements en cours sont arrêtés)"),
        }
        for k, c in cases.items():
            c.setChecked(k != "files")
            v.addWidget(c)
        v.addWidget(QLabel("<i>Cette action est irréversible.</i>"))
        bb = QDialogButtonBox()
        ok = bb.addButton("Effacer", QDialogButtonBox.ButtonRole.DestructiveRole)
        bb.addButton("Annuler", QDialogButtonBox.ButtonRole.RejectRole)
        ok.clicked.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if not d.exec():
            return
        choix = {k: c.isChecked() for k, c in cases.items()}
        if not any(choix.values()):
            return
        win = self.parent()
        if win is not None and hasattr(win, "purge_data"):
            win.purge_data(**choix)
        else:
            self.core.purge(history=choix["history"], watch=choix["watch"], files=choix["files"])
        QMessageBox.information(self, "Effacer les données", "Données effacées.")
