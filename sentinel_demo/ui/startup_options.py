"""Choix de démarrage, affichés dans l'écran de chargement avant le chargement du détecteur.

Trois étapes, de haut en bas :
1. **Matériel** : une carte par appareil détecté (chaque carte graphique, puis le processeur) ; la ré-identification
   peut tourner sur la même carte ou sur le processeur ;
2. **Modèle** : Rapide / Équilibré / Précis / Maximal = YOLO26s / m / l / x à 1280 px (rôles du manifest.json ;
   Maximal seulement si le paquet le contient), avec leur score ;
   un ancien paquet (principal + léger) garde les profils modèle + résolution ;
3. **Réglages avancés** (repliés) : détecteur, résolution, FP16, lots GPU, chevauchement, affichage, décodage.

Un résumé en bas dit en une ligne ce qui va être chargé. Les avertissements (pas de GPU utilisable, paquet incomplet,
version d'Ultralytics) sont affichés en tête.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSpinBox, QToolButton, QVBoxLayout, QWidget)

RESOLUTIONS = [(0, "Celle du modèle"), (480, "480 px (très rapide)"), (640, "640 px (rapide)"), (960, "960 px"),
               (1280, "1280 px (petits objets)")]
MODES = [("synchro", "Fluide synchronisé (recommandé)"), ("fluide", "Fluide en direct"),
         ("analysee", "Images analysées seulement")]
FPS_AFFICHAGE = [(15, "15 images/s (économe)"), (30, "30 images/s (recommandé)"), (60, "60 images/s (écran rapide)")]
LARGEURS = [(0, "jamais"), (1280, "au-delà de 1280 px"), (1920, "au-delà de 1920 px (recommandé)"),
            (2560, "au-delà de 2560 px")]
DISPOSITIONS = [("derniere", "Dernière utilisée"), ("base", "Vue de base"), ("surveillance", "Surveillance"),
                ("analyse", "Analyse"), ("video", "Vidéo seule"), ("perso", "Ma disposition")]
PROFILS = [("rapide", "Rapide", "le plus fluide · conseillé sur processeur"),
           ("equilibre", "Équilibré", "bon compromis vitesse / précision"),
           ("precis", "Précis", "plus précis · carte graphique conseillée"),
           ("maximal", "Maximal", "meilleur score · carte graphique puissante")]
# Paquet récent : chaque profil est un modèle (YOLO26s / m / l / x à 1280 px), décrit dans manifest.json par son rôle ;
# un profil dont le paquet n'a pas le modèle (Maximal dans un paquet à 3 modèles) n'est pas affiché.


def _map(d) -> float | None:
    m = d.metrics or {}
    v = m.get("mAP50-95", m.get("map50_95", m.get("map")))
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _titre(txt: str) -> QLabel:
    t = QLabel(txt)
    t.setObjectName("optTitle")
    return t


class StartupOptions(QWidget):
    accepted = Signal(dict)
    rejected = Signal()
    size_changed = Signal()

    def __init__(self, core, devices: list[dict], gpu_hint: str, warnings: list[str], parent=None):
        super().__init__(parent)
        self.core = core
        self.devices = devices
        s, pack = core.settings, core.pack
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        for w in warnings:
            n = QLabel(w)
            n.setObjectName("optWarn")
            n.setWordWrap(True)
            lay.addWidget(n)

        # ================================================================ 1. matériel
        lay.addWidget(_titre("1 · OÙ CALCULER"))
        h = QHBoxLayout()
        h.setSpacing(8)
        self.dev = QButtonGroup(self)
        self.dev_btn: dict[str, QPushButton] = {}
        for d in devices:
            if d["kind"] == "gpu":
                txt = f"{d['name']}\n{d['detail']}"
                tip = "Carte graphique : la détection y tourne en demi-précision (FP16), en lots d'images."
            else:
                txt = f"Processeur\n{d['name']} · {d['detail']}"
                tip = "Toujours disponible, mais nettement plus lent : préférer le profil Rapide."
            b = QPushButton(txt)
            b.setObjectName("devBtn")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(52)
            self.dev.addButton(b)
            self.dev_btn[d["id"]] = b
            h.addWidget(b, 1)
        lay.addLayout(h)
        if gpu_hint:
            n = QLabel(gpu_hint)
            n.setObjectName("optWarn")
            n.setWordWrap(True)
            lay.addWidget(n)
        h = QHBoxLayout()
        h.addWidget(QLabel("Ré-identification des véhicules :"))
        self.reid = QComboBox()
        self.reid.setToolTip("La détection (YOLO) reste sur l'appareil choisi ci-dessus. La ré-identification peut "
                             "tourner sur le processeur pour laisser toute la carte graphique à la détection.")
        h.addWidget(self.reid, 1)
        lay.addLayout(h)

        # ================================================================ 2. profil
        lay.addWidget(_titre("2 · MODÈLE"))
        trio = pack.profile_detectors()           # paquet récent : Rapide = s, Équilibré = m, Précis = l, Maximal = x
        dets = list(trio.values()) if trio else list(pack.detectors)
        self._natif = {d.run: int(d.imgsz or 0) for d in dets}
        self._noms = {d.run: d.architecture for d in dets}
        self._scores = {d.run: _map(d) for d in dets}
        if trio:
            # un profil = un modèle, à sa résolution d'entraînement (aucune autre combinaison proposée)
            self.profils = {k: (d.run, 0) for k, d in trio.items()}
        else:
            # ancien paquet (principal + léger) : profils construits du moins bon au meilleur score
            tri = sorted(dets, key=lambda d: (_map(d) or 0, d.size_mb))
            bas, haut = tri[0], tri[-1]
            if len(tri) >= 3:
                milieu, res_milieu = tri[len(tri) // 2], 0
            elif len(tri) == 2:
                milieu, res_milieu = bas, 0
            else:
                milieu, res_milieu = haut, 960 if (haut.imgsz or 0) > 960 else 0
            self.profils = {"rapide": (bas.run, 640), "equilibre": (milieu.run, res_milieu), "precis": (haut.run, 0)}
            if self.profils["equilibre"][0] == self.profils["rapide"][0] and \
                    self._eff(*self.profils["equilibre"]) == self._eff(*self.profils["rapide"]):
                self.profils["rapide"] = (bas.run, 480)
        h = QHBoxLayout()
        h.setSpacing(8)
        self.prof = QButtonGroup(self)
        self.prof_btn: dict[str, QPushButton] = {}
        for k, titre, aide in PROFILS:
            if k not in self.profils:
                continue
            b = QPushButton(f"{titre}\n{self._decrit(k)}\n{aide}")
            b.setObjectName("profBtn")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(64)
            b.clicked.connect(lambda _=False, k=k: self._apply_profile(k))
            self.prof.addButton(b)
            self.prof_btn[k] = b
            h.addWidget(b, 1)
        lay.addLayout(h)

        # ================================================================ 3. avancé
        self.b_adv = QToolButton()
        self.b_adv.setObjectName("advToggle")
        self.b_adv.setCheckable(True)
        self.b_adv.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.b_adv.setArrowType(Qt.ArrowType.RightArrow)
        self.b_adv.setText("Réglages avancés")
        self.b_adv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_adv.toggled.connect(self._toggle_adv)
        lay.addWidget(self.b_adv)
        self.adv = QFrame()
        self.adv.setObjectName("advPanel")
        f = QFormLayout(self.adv)
        f.setContentsMargins(12, 8, 12, 8)
        f.setHorizontalSpacing(12)
        f.setVerticalSpacing(5)
        self.det = QComboBox()
        for d in dets:
            m = _map(d)
            self.det.addItem(f"{d.label}" + (f" — mAP50-95 {m:.3f}" if m is not None else ""), d.run)
        i = self.det.findData(core.det_info.run)
        if i < 0:                                  # réglage d'un ancien paquet : profil Équilibré par défaut
            i = self.det.findData(self.profils["equilibre"][0])
        self.det.setCurrentIndex(max(0, i))
        if trio and int(s.imgsz or 0) not in (0, *self._natif.values()):
            s.imgsz = 0                            # ancienne résolution forcée (ex. 640) : on revient à celle du modèle
        self.trk = QComboBox()                     # tous les trackers évalués au notebook 04, le meilleur d'abord
        for n in core.pack.tracker_names():
            self.trk.addItem(core.pack.tracker_label(n), n)
        i = self.trk.findData(s.tracker)
        self.trk.setCurrentIndex(i if i >= 0 else max(0, self.trk.findData(core.pack.default_tracker)))
        self.trk.setToolTip("Suivi des objets d'une image à l'autre. Présélection : le meilleur sur la validation "
                            "(notebook 04).")
        self.res = QComboBox()
        for v, txt in RESOLUTIONS:
            self.res.addItem(txt, v)
        self.res.setCurrentIndex(max(0, self.res.findData(int(s.imgsz or 0))))
        self.fp16 = QCheckBox("Demi-précision FP16 (≈ 2× plus rapide sur carte graphique)")
        self.fp16.setChecked(bool(s.fp16))
        self.batch = QSpinBox()
        self.batch.setRange(1, 16)
        self.batch.setValue(max(1, int(s.batch_max or 1)))
        self.batch.setSuffix(" image(s) par passage")
        self.batch.setToolTip("Avec plusieurs caméras, leurs images sont détectées ensemble en un seul passage du "
                              "modèle. 1 = une image à la fois.")
        self.overlap = QCheckBox("Détecter l'image suivante pendant le suivi de l'image courante")
        self.overlap.setChecked(bool(s.pipeline_overlap))
        self.overlap.setToolTip("La carte graphique et le processeur travaillent en même temps : plus d'images "
                                "analysées par seconde, pour une image de latence en plus au plus.")
        self.mode = QComboBox()
        for v, txt in MODES:
            self.mode.addItem(txt, v)
        self.mode.setCurrentIndex(max(0, self.mode.findData(s.display_mode)))
        self.fps = QComboBox()
        for v, txt in FPS_AFFICHAGE:
            self.fps.addItem(txt, v)
        self.fps.setCurrentIndex(max(0, self.fps.findData(int(s.display_fps or 30))))
        self.largeur = QComboBox()
        for v, txt in LARGEURS:
            self.largeur.addItem(txt, v)
        self.largeur.setCurrentIndex(max(0, self.largeur.findData(int(s.max_frame_width or 0))))
        self.largeur.setToolTip("Les vidéos 4K sont réduites dès leur réception : tout le reste va plus vite.")
        self.hw = QCheckBox("Décodage vidéo par la carte graphique (si disponible)")
        self.hw.setChecked(bool(s.hw_decode))
        f.addRow("Détecteur :", self.det)
        f.addRow("Tracker :", self.trk)
        f.addRow("Résolution :", self.res)
        f.addRow("", self.fp16)
        f.addRow("Lots GPU :", self.batch)
        f.addRow("", self.overlap)
        f.addRow("Affichage :", self.mode)
        f.addRow("Rafraîchissement :", self.fps)
        f.addRow("Réduire les images :", self.largeur)
        f.addRow("", self.hw)
        self.adv.setVisible(False)
        lay.addWidget(self.adv)

        # ================================================================ disposition + résumé
        h = QHBoxLayout()
        h.addWidget(QLabel("Disposition des blocs :"))
        self.disp = QComboBox()
        for v, txt in DISPOSITIONS:
            self.disp.addItem(txt, v)
        h.addWidget(self.disp, 1)
        lay.addLayout(h)
        self.resume = QLabel()
        self.resume.setObjectName("optSummary")
        self.resume.setWordWrap(True)
        lay.addWidget(self.resume)
        lay.addStretch(1)

        # ================================================================ bas
        h = QHBoxLayout()
        self.ask = QCheckBox("Ne plus afficher ces choix au démarrage")
        self.ask.setToolTip("Réactivable dans Paramètres → Matériel et performances")
        h.addWidget(self.ask, 1)
        b_quit = QPushButton("Quitter")
        b_quit.clicked.connect(self.rejected.emit)
        self.b_ok = QPushButton("Ouvrir Sentinel Vision")
        self.b_ok.setObjectName("primary")
        self.b_ok.setDefault(True)
        self.b_ok.clicked.connect(self._ok)
        h.addWidget(b_quit)
        h.addWidget(self.b_ok)
        lay.addLayout(h)

        # ================================================================ état initial
        gpus = [d["id"] for d in devices if d["kind"] == "gpu"]
        voulu = s.device if s.device in self.dev_btn else (gpus[0] if gpus and s.device != "cpu" else "cpu")
        self.dev_btn.get(voulu, self.dev_btn["cpu"]).setChecked(True)
        self._fill_reid(s.reid_device)
        self.dev.buttonToggled.connect(lambda _b, on: on and self._device_changed())
        for w in (self.det, self.res):
            w.currentIndexChanged.connect(self._sync_profile)
        for w in (self.reid, self.trk, self.mode, self.fps, self.largeur):
            w.currentIndexChanged.connect(self._update_summary)
        for w in (self.fp16, self.overlap, self.hw):
            w.toggled.connect(self._update_summary)
        self.batch.valueChanged.connect(self._update_summary)
        self._device_changed(initial=True)
        self._sync_profile()

    # ------------------------------------------------------------------ outils
    def _eff(self, run: str, res: int) -> int:
        """Résolution réellement utilisée (0 = celle du modèle)."""
        return int(res or self._natif.get(run, 0))

    def _decrit(self, k: str) -> str:
        run, res = self.profils[k]
        m = self._scores.get(run)
        return f"{self._noms.get(run, run)} · {self._eff(run, res)} px" + (f" · mAP {m:.3f}" if m is not None else "")

    def _device(self) -> str:
        return next((k for k, b in self.dev_btn.items() if b.isChecked()), "cpu")

    def _fill_reid(self, voulu: str) -> None:
        self.reid.blockSignals(True)
        self.reid.clear()
        dev = self._device()
        if dev == "cpu":
            self.reid.addItem("Sur le processeur (comme la détection)", "auto")
        else:
            self.reid.addItem("Sur la même carte graphique (le plus rapide)", "auto")
            self.reid.addItem("Sur le processeur (laisse la carte graphique à la détection)", "cpu")
            for d in self.devices:
                if d["kind"] == "gpu" and d["id"] != dev and d["id"].startswith("cuda"):
                    self.reid.addItem(f"Sur l'autre carte : {d['name']} ({d['id']})", d["id"])
        self.reid.setCurrentIndex(max(0, self.reid.findData(voulu)))
        self.reid.setEnabled(self.reid.count() > 1)
        self.reid.blockSignals(False)

    # ------------------------------------------------------------------ logique
    def _device_changed(self, initial: bool = False) -> None:
        gpu = self._device() != "cpu"
        self._fill_reid(self.reid.currentData() or "auto")
        self.fp16.setEnabled(gpu)
        if not gpu:
            self.fp16.setChecked(False)
        elif not initial:
            self.fp16.setChecked(True)
        if not gpu and not initial and self._current_profile() in ("equilibre", "precis", "maximal"):
            self._apply_profile("rapide")                 # sur processeur, le profil Rapide est conseillé
        self._update_summary()

    def _apply_profile(self, k: str) -> None:
        run, imgsz = self.profils[k]
        for w in (self.det, self.res):
            w.blockSignals(True)
        self.det.setCurrentIndex(max(0, self.det.findData(run)))
        self.res.setCurrentIndex(max(0, self.res.findData(imgsz)))
        for w in (self.det, self.res):
            w.blockSignals(False)
        self._sync_profile(prefer=k)

    def _current_profile(self, prefer: str | None = None) -> str | None:
        run = self.det.currentData()
        cur = (run, self._eff(run, int(self.res.currentData() or 0)))
        ok = [k for k, (r, res) in self.profils.items() if (r, self._eff(r, res)) == cur]
        return prefer if prefer in ok else (ok[0] if ok else None)

    def _sync_profile(self, *_args, prefer: str | None = None) -> None:
        k = self._current_profile(prefer)
        self.prof.setExclusive(False)
        for kk, b in self.prof_btn.items():
            b.setChecked(kk == k)
        self.prof.setExclusive(True)
        self._update_summary()

    def _toggle_adv(self, on: bool) -> None:
        self.adv.setVisible(on)
        self.b_adv.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.size_changed.emit()

    def _update_summary(self, *_args) -> None:
        dev = self._device()
        nom = next((d["name"] for d in self.devices if d["id"] == dev), dev)
        run = self.det.currentData()
        prof = self._current_profile()
        txt = (f"<b>{dict((k, t) for k, t, _ in PROFILS).get(prof, 'Personnalisé').split()[-1]}</b> · "
               f"{self._noms.get(run, run)} {self._eff(run, int(self.res.currentData() or 0))} px"
               f"{' FP16' if self.fp16.isChecked() and dev != 'cpu' else ''} sur <b>{nom}</b>"
               f" · suivi {self.trk.currentText().split(' — ')[0].split(' (')[0]}")
        if dev != "cpu":
            r = self.reid.currentData()
            txt += " · Re-ID sur " + ("la même carte" if r == "auto" else ("le processeur" if r == "cpu" else r))
            txt += f" · lots de {self.batch.value()} image(s) max"
        self.resume.setText(txt)

    def _ok(self) -> None:
        dev = self._device()
        prof = self._current_profile() or "perso"
        self.accepted.emit({
            "device": dev,
            "reid_device": self.reid.currentData() or "auto",
            "detector_run": self.det.currentData(),
            "tracker": self.trk.currentData() or "retenu",
            "imgsz": int(self.res.currentData() or 0),
            "fp16": self.fp16.isChecked() and dev != "cpu",
            "batch_max": int(self.batch.value()),
            "pipeline_overlap": self.overlap.isChecked(),
            "display_mode": self.mode.currentData(),
            "display_fps": int(self.fps.currentData() or 30),
            "max_frame_width": int(self.largeur.currentData() or 0),
            "hw_decode": self.hw.isChecked(),
            "profile": prof,
            "layout": self.disp.currentData(),
            "ask_at_startup": not self.ask.isChecked(),
        })

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._ok()
        elif e.key() == Qt.Key.Key_Escape:
            self.rejected.emit()
        else:
            super().keyPressEvent(e)
