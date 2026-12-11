"""Fiche d'un objet (personne ou véhicule), ouverte en cliquant dessus dans la vidéo.

- où il est en ce moment (caméras), depuis quand on ne l'a plus vu, temps filmé au total, apparitions ;
- mise en relief : l'ajouter à la liste des objets toujours encadrés (nom et couleur au choix) ;
- extraits : relecture des moments où il était visible, tirés de la mémoire de relecture de chaque caméra,
  avec au choix toutes les boîtes, seulement la sienne ou aucune, avec ou sans mise en relief ; export en MP4.

Les personnes ne sont jamais ré-identifiées : leur fiche couvre la piste en cours (une caméra). Un véhicule est
suivi d'une caméra à l'autre et d'un passage au suivant grâce à son identité globale (Re-ID).
"""
from __future__ import annotations

import bisect
import time

import cv2
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QProgressDialog,
                               QPushButton, QSizePolicy, QSlider, QSplitter, QTableWidget, QTableWidgetItem, QToolButton,
                               QVBoxLayout, QWidget)

from ..analytics.watch import NOMS_COULEURS, PALETTE, ref_key
from ..utils.qt import pixmap, to_qimage
from .widgets import MiniStat, duree, hms

ECART = 1.5          # s : deux apparitions séparées de moins que ça forment un seul extrait
MARGE = 1.0          # s : contexte avant / après chaque extrait
VITESSES = [0.5, 1.0, 2.0, 4.0]
MODES = [("objet", "Seulement cet objet"), ("toutes", "Toutes les boîtes"), ("aucune", "Aucune (vidéo brute)")]
DEFAUT = (255, 0, 255)


def _depuis(t: float) -> str:
    return duree(max(0.0, time.time() - t)) if t else "—"


def _swatch(bgr, size: int = 14) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(QColor(int(bgr[2]), int(bgr[1]), int(bgr[0])))
    return QIcon(pm)


class ClipView(QLabel):
    """Image de l'extrait, redimensionnée sans déformation."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("clipView")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._img = None

    def set_image(self, img) -> None:
        self._img = img
        self._fit()

    def set_message(self, txt: str) -> None:
        self._img = None
        self.setPixmap(QPixmap())
        self.setText(txt)

    def _fit(self) -> None:
        if self._img is None:
            return
        self.setPixmap(QPixmap.fromImage(self._img).scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                           Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e):
        self._fit()
        super().resizeEvent(e)


class ObjectSheet(QDialog):
    def __init__(self, core, ref: dict, playback, win=None, parent=None):
        super().__init__(parent)
        self.core, self.ref, self.pb, self.win = core, ref, playback, win
        self.vehicule = ref["cls"] == 1
        self.key = ref_key(ref)
        self.setWindowTitle("Fiche du véhicule" if self.vehicule else "Fiche de la personne")
        self.resize(1220, 800)
        self.info: dict = {}
        self.segments: list[list] = []                  # [sid, debut, fin, nom_source]
        self._scan: dict[int, float] = {}               # sid -> dernier instant parcouru dans la mémoire
        self._ref_sig = None
        self._n = 0
        # lecteur
        self.seg_i = -1
        self.frames: list[tuple[float, object]] = []
        self.times: list[float] = []
        self.pos = 0.0
        self.playing = False
        self.speed = 1.0
        self._shown = None
        self._last = time.monotonic()
        self._cur = None                                # extrait lu (segment) et sa caméra
        self._cur_sid = None
        self._attente = False                           # fin atteinte : enchaîner si l'objet réapparaît
        self._grow_t = 0.0
        self.live_edge = False                          # lecture calée sur le direct (l'objet est encore filmé)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        # ============================================================ en-tête
        head = QFrame()
        head.setObjectName("sheetHeader")
        h = QHBoxLayout(head)
        h.setContentsMargins(12, 12, 12, 12)
        h.setSpacing(14)
        self.photo = QLabel("…")
        self.photo.setObjectName("sheetPhoto")
        self.photo.setFixedSize(170, 170)
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.photo)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.title = QLabel()
        self.title.setObjectName("sheetTitle")
        self.sub = QLabel()
        self.sub.setObjectName("muted")
        self.sub.setWordWrap(True)
        self.status = QLabel()
        self.status.setObjectName("sheetStatus")
        self.status.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        col.addWidget(self.title)
        col.addWidget(self.sub)
        col.addWidget(self.status)
        # mise en relief
        r = QHBoxLayout()
        r.setSpacing(6)
        self.b_watch = QPushButton()
        self.b_watch.setCheckable(True)
        self.b_watch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_watch.setToolTip("Toujours encadrer cet objet (nom et couleur ci-contre), quels que soient les réglages "
                                "d'affichage, en direct comme en relecture"
                                + (" ; le véhicule est retrouvé d'une caméra à l'autre" if self.vehicule else ""))
        self.b_watch.toggled.connect(self._toggle_watch)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Nom affiché (ex. « Suspect 1 »)")
        self.name.setMaximumWidth(220)
        self.name.editingFinished.connect(self._rename)
        self.color = QComboBox()
        for c, n in zip(PALETTE, NOMS_COULEURS):
            self.color.addItem(_swatch(c), n)
        self.color.currentIndexChanged.connect(self._recolor)
        r.addWidget(self.b_watch)
        r.addWidget(self.name)
        r.addWidget(self.color)
        r.addSpacing(12)
        self.b_goto = QPushButton("Aller à la caméra")
        self.b_goto.setToolTip("Sélectionne et agrandit la vue où l'objet est visible")
        self.b_goto.clicked.connect(self._goto)
        r.addWidget(self.b_goto)
        if self.vehicule:
            self.b_passage = QPushButton("Fiche du passage…")
            self.b_passage.setToolTip("Photos, trajectoire, véhicules ressemblants")
            self.b_passage.clicked.connect(self._open_passage)
            r.addWidget(self.b_passage)
        r.addStretch(1)
        col.addLayout(r)
        col.addStretch(1)
        h.addLayout(col, 1)
        lay.addWidget(head)

        # ============================================================ chiffres
        g = QGridLayout()
        g.setSpacing(6)
        self.s_last = MiniStat("Dernière vue", tooltip="Temps écoulé depuis la dernière fois où l'objet était visible")
        self.s_total = MiniStat("Temps filmé au total", tooltip="Somme des durées de toutes ses apparitions")
        self.s_first = MiniStat("Première vue")
        self.s_app = MiniStat("Apparitions", tooltip="Passages devant une caméra")
        self.s_cams = MiniStat("Caméras")
        stats = [self.s_last, self.s_total, self.s_first, self.s_app, self.s_cams]
        if self.vehicule:
            self.s_col = MiniStat("Couleur / sens")
            self.s_speed = MiniStat("Vitesse")
            stats += [self.s_col, self.s_speed]
        for i, w in enumerate(stats):
            g.addWidget(w, 0, i)
        lay.addLayout(g)

        # ============================================================ apparitions | extraits
        split = QSplitter(Qt.Orientation.Horizontal)
        gauche = QWidget()
        gl = QVBoxLayout(gauche)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.addWidget(QLabel("<b>Apparitions</b>"))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Caméra", "Début", "Fin", "Durée", "Vidéo"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setToolTip("Double-clic : relire cette apparition (si elle est encore en mémoire)")
        self.table.cellDoubleClicked.connect(self._play_row)
        gl.addWidget(self.table, 1)
        self.note = QLabel()
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        gl.addWidget(self.note)
        split.addWidget(gauche)

        droite = QWidget()
        dl = QVBoxLayout(droite)
        dl.setContentsMargins(0, 0, 0, 0)
        self.clip_title = QLabel("<b>Extraits</b>")
        dl.addWidget(self.clip_title)
        self.view = ClipView()
        dl.addWidget(self.view, 1)
        c1 = QHBoxLayout()
        self.b_prev = self._tool("⏮", "Extrait précédent", lambda: self._load(self.seg_i - 1, True))
        self.b_play = self._tool("▶", "Lecture / pause", self._toggle_play)
        self.b_next = self._tool("⏭", "Extrait suivant", lambda: self._load(self.seg_i + 1, True))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderMoved.connect(self._seek)
        self.slider.sliderPressed.connect(lambda: setattr(self, "_drag", True))
        self.slider.sliderReleased.connect(lambda: setattr(self, "_drag", False))
        self._drag = False
        self.time = QLabel("—")
        self.time.setMinimumWidth(230)
        self.b_live = QPushButton("● Direct")
        self.b_live.setObjectName("liveBtn")
        self.b_live.setToolTip("Rejoindre le direct : l'objet tel qu'il est filmé en ce moment. La lecture suit "
                               "ensuite l'analyse en continu (l'extrait s'allonge tant qu'il reste visible).")
        self.b_live.clicked.connect(self._go_live)
        for w in (self.b_prev, self.b_play, self.b_next):
            c1.addWidget(w)
        c1.addWidget(self.slider, 1)
        c1.addWidget(self.time)
        c1.addWidget(self.b_live)
        dl.addLayout(c1)
        c2 = QHBoxLayout()
        c2.addWidget(QLabel("Boîtes :"))
        self.mode = QComboBox()
        for v, t in MODES:
            self.mode.addItem(t, v)
        self.mode.setToolTip("La vidéo en mémoire est brute : les boîtes sont ajoutées à la lecture")
        self.mode.currentIndexChanged.connect(lambda _i: self._render(True))
        c2.addWidget(self.mode)
        self.relief = QCheckBox("Mise en relief")
        self.relief.setChecked(True)
        self.relief.setToolTip("Encadre cet objet avec sa couleur de mise en relief et son nom")
        self.relief.toggled.connect(lambda _on: self._render(True))
        c2.addWidget(self.relief)
        self.auto = QCheckBox("Enchaîner")
        self.auto.setChecked(True)
        self.auto.setToolTip("Passer automatiquement à l'extrait suivant")
        c2.addWidget(self.auto)
        self.vit = QComboBox()
        for v in VITESSES:
            self.vit.addItem(f"×{v:g}", v)
        self.vit.setCurrentIndex(VITESSES.index(1.0))
        self.vit.currentIndexChanged.connect(lambda _i: setattr(self, "speed", float(self.vit.currentData())))
        c2.addWidget(self.vit)
        c2.addStretch(1)
        self.b_export = QToolButton()
        self.b_export.setText("Exporter en MP4  ▾")
        self.b_export.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(self.b_export)
        m.addAction("L'extrait affiché…", lambda: self._export(False))
        m.addAction("Tous les extraits à la suite…", lambda: self._export(True))
        self.b_export.setMenu(m)
        c2.addWidget(self.b_export)
        dl.addLayout(c2)
        split.addWidget(droite)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        lay.addWidget(split, 1)

        bas = QHBoxLayout()
        bas.addStretch(1)
        fermer = QPushButton("Fermer")
        fermer.clicked.connect(self.close)
        bas.addWidget(fermer)
        lay.addLayout(bas)

        self._sync_watch_controls()
        self.refresh(full=True)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.play_timer = QTimer(self)
        self.play_timer.setInterval(33)
        self.play_timer.timeout.connect(self._tick)
        self.play_timer.start()
        if self.segments:
            self._load(len(self.segments) - 1, False)       # dernier extrait prêt à être lu
        else:
            self.view.set_message("Aucun extrait en mémoire pour l'instant.\nLa vidéo de l'objet apparaîtra ici "
                                  "au fur et à mesure.")

    # ================================================================ outils
    @staticmethod
    def _tool(txt: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setText(txt)
        b.setToolTip(tip)
        b.setMinimumWidth(34)
        b.clicked.connect(slot)
        return b

    def match(self, it: dict) -> bool:
        gid = self.ref.get("gid")
        return it.get("uid") in self.ref["uids"] or (gid is not None and it.get("gid") == gid
                                                     and it.get("cls") == self.ref["cls"])

    def _entry(self):
        return self.core.watch.find(self.ref)

    def _style(self):
        e = self._entry()
        if e is not None:
            return e.color, f"* {e.name}"
        return DEFAUT, f"* {self._nom()}"

    def _nom(self) -> str:
        if self.vehicule:
            return f"Véhicule #{self.ref['gid']}" if self.ref.get("gid") is not None else f"Véhicule {self.ref['label']}"
        return f"Personne #{self.ref['gid']}" if self.ref.get("gid") is not None else f"Personne {self.ref['label']}"

    # ================================================================ mise à jour
    def refresh(self, full: bool = False) -> None:
        self._n += 1
        if full or self._n % 3 == 0:
            self.core.refresh_ref(self.ref)
        try:
            self.info = self.core.object_info(self.ref)
        except Exception:                                   # base occupée : on réessaie à la seconde suivante
            return
        i = self.info
        e = self._entry()
        self.title.setText(("🚗  " if self.vehicule else "🚶  ") + (f"{e.name}  ·  " if e else "") + self._nom())
        morceaux = [f"piste {self.ref['label']}", f"vue d'abord sur {self.ref.get('source') or '—'}"]
        if self.vehicule and i.get("couleur"):
            morceaux.append(f"couleur {i['couleur']}")
        if not self.vehicule:
            morceaux.append("les personnes ne sont pas ré-identifiées : fiche limitée à cette piste")
        self.sub.setText(" · ".join(morceaux))
        if i["visibles"]:
            noms = ", ".join(sorted({v["source"] for v in i["visibles"]}))
            self._set_status(f"●  Visible maintenant sur : {noms}", "#3fb950")
        elif i["dernier"]:
            src = next((a["source"] for a in reversed(i["apparitions"]) if a["dernier"] == i["dernier"]), "")
            self._set_status(f"○  Plus vu depuis {_depuis(i['dernier'])} — dernière fois sur {src} à "
                             f"{hms(i['dernier'])}", "#8b949e")
        else:
            self._set_status("○  Aucune apparition enregistrée", "#8b949e")
        self.s_last.set("maintenant" if i["visibles"] else (f"il y a {_depuis(i['dernier'])}" if i["dernier"] else "—"),
                        "#3fb950" if i["visibles"] else None)
        self.s_total.set(duree(i["total_s"]))
        self.s_first.set(hms(i["premier"], True) if i["premier"] else "—")
        self.s_app.set(str(len(i["apparitions"])))
        self.s_cams.set(", ".join(i["sources"]) or "—")
        if self.vehicule:
            self.s_col.set(f"{i.get('couleur') or '—'} · {i.get('sens') or '—'}")
            v = i.get("vitesse_kmh")
            self.s_speed.set(f"{v:.0f} km/h" if v else (f"{i['vitesse_px_s']:.0f} px/s" if i.get("vitesse_px_s") else "—"))
            self.b_passage.setEnabled(bool(i.get("passage_id")))
        self.b_goto.setEnabled(bool(i["visibles"]) or any(a["sid"] in self.core.sources for a in i["apparitions"]))
        self._update_photo()
        # l'analyse continue pendant la lecture : extraits mis à jour et extrait en cours allongé chaque seconde
        if self._cur is not None:
            self._grow()
        else:
            self._scan_memory()
        if self._cur is None and self.segments and not self.frames and hasattr(self, "play_timer"):
            self._load(len(self.segments) - 1, False)       # premier extrait disponible : prêt à être lu
        elif self._attente and 0 <= self.seg_i < len(self.segments) - 1:
            self._load(self.seg_i + 1, True)               # l'objet est réapparu : on enchaîne
        elif self.frames and not self.playing:
            self._render()                                 # curseur et durée à jour, même en pause
        self.b_live.setEnabled(any(s[0] in self.core.sources for s in self.segments))
        self._fill_table()
        mem = int(self.core.settings.timeshift_s)
        self.note.setText(f"Les extraits viennent de la mémoire de relecture de chaque caméra ({duree(mem)} "
                          "par caméra, réglable dans Paramètres → Affichage). Les apparitions plus anciennes restent "
                          "listées, sans vidéo." if mem > 0 else
                          "La mémoire de relecture est désactivée (Paramètres → Affichage) : pas d'extraits vidéo.")

    def _set_status(self, txt: str, col: str) -> None:
        self.status.setText(txt)
        self.status.setStyleSheet(f"color: {col}; border: 1px solid {col};")

    def _update_photo(self) -> None:
        img = None
        if self.info.get("visibles") and self._n % 2 == 1:
            crop = self.core.live_crop(self.ref)
            if crop is not None:
                img = to_qimage(crop)
        pm = QPixmap.fromImage(img) if img is not None else None
        if pm is None and self.photo.pixmap() is not None and not self.photo.pixmap().isNull():
            return                                         # garder la dernière image de l'objet
        if pm is None and self.info.get("photo"):
            pm = pixmap(self.info["photo"])
        if pm is None:
            pm = self._memory_photo()
        if pm is not None and not pm.isNull():
            self.photo.setPixmap(pm.scaled(self.photo.size() - QSize(6, 6), Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))

    def _memory_photo(self) -> QPixmap | None:
        """Photo de secours : l'objet découpé dans la dernière image en mémoire où il apparaît."""
        for sid, t0, t1, _n in reversed(self.segments):
            st = self.pb.state(sid)
            if st is None:
                continue
            for _t, fr in reversed(st.buf.range(t0, t1)):
                it = next((x for x in fr.items if self.match(x)), None)
                if it is None:
                    continue
                img = fr.decode()
                if img is None:
                    return None
                H, W = img.shape[:2]
                x1, y1, x2, y2 = (int(v) for v in it["box"])
                x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
                if x2 - x1 > 4 and y2 - y1 > 4:
                    return QPixmap.fromImage(to_qimage(img[y1:y2, x1:x2]))
                return None
        return None

    # ================================================================ mémoire -> extraits
    def _scan_memory(self) -> None:
        """Repère dans la mémoire de relecture les moments où l'objet est visible (parcours incrémental)."""
        sig = (frozenset(self.ref["uids"]), self.ref.get("gid"))
        if sig != self._ref_sig:                            # nouvelle piste ou identité connue : tout reparcourir
            self._ref_sig = sig
            self._scan.clear()
            self.segments = []
        for sid, st in list(self.pb.st.items()):
            buf = st.buf
            if not buf.t:
                continue
            nom = self.core.sources[sid].spec.name if sid in self.core.sources else f"source {sid}"
            depuis = self._scan.get(sid, -1.0)
            i0 = bisect.bisect_right(buf.t, depuis)
            mine = [s for s in self.segments if s[0] == sid]
            cur = mine[-1] if mine else None
            for t, fr in zip(buf.t[i0:], buf.data[i0:]):
                if any(self.match(it) for it in fr.items):
                    if cur is not None and t - cur[2] <= ECART:
                        cur[2] = t
                    else:
                        cur = [sid, t, t, nom]
                        self.segments.append(cur)
            self._scan[sid] = buf.t[-1]
        # extraits sortis de la mémoire (ou de sources fermées) : retirés
        garder = []
        for s in self.segments:
            st = self.pb.state(s[0])
            if st is not None and st.buf.t and s[2] >= st.buf.start:
                s[1] = max(s[1], st.buf.start)
                garder.append(s)
        self.segments = sorted(garder, key=lambda s: s[1])
        # extrait en cours de lecture retrouvé (par identité, ou par recouvrement après un nouveau parcours)
        cur = self._cur
        if cur is not None and not any(s is cur for s in self.segments) and self.times:
            cur = next((s for s in self.segments if s[0] == self._cur_sid and s[1] <= self.times[-1] + ECART
                        and s[2] >= self.times[0] - ECART), None)
            self._cur = cur
        self.seg_i = next((k for k, s in enumerate(self.segments) if s is cur), -1) if cur is not None else -1
        self._update_clip_title()

    def _ongoing(self) -> bool:
        """L'objet est-il encore visible à la fin de l'extrait en cours ? (dernière apparition ≈ dernière image
        reçue de cette caméra, et la caméra est toujours ouverte)"""
        if self._cur is None or self._cur_sid not in self.core.sources:
            return False
        st = self.pb.state(self._cur_sid)
        return st is not None and bool(st.buf.t) and st.buf.end - self._cur[2] <= ECART + 0.5

    def _grow(self) -> None:
        """Allonge l'extrait en cours avec les images analysées depuis : l'analyse continue pendant la lecture, la
        vidéo de l'objet s'étend au fur et à mesure qu'il continue d'être filmé."""
        if self._cur is None or not self.times:
            return
        self._scan_memory()
        if self._cur is None:
            return
        st = self.pb.state(self._cur_sid)
        if st is None:
            return
        nouvelles = st.buf.range(self.times[-1] + 1e-6, self._cur[2] + MARGE)
        if nouvelles:
            self.frames.extend(nouvelles)
            self.times.extend(t for t, _ in nouvelles)

    def _fill_table(self) -> None:
        apps = self.info.get("apparitions", [])
        self.table.setRowCount(len(apps))
        for r, a in enumerate(reversed(apps)):
            seg = self._segment_for(a)
            vals = [a["source"], hms(a["debut"], True), "en cours" if a["fin"] is None else hms(a["fin"]),
                    duree((a["fin"] or time.time()) - a["debut"]),
                    "▶ en mémoire" if seg is not None else "hors mémoire"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 4:
                    it.setForeground(QColor("#3fb950" if seg is not None else "#8b949e"))
                if a["fin"] is None:
                    it.setForeground(QColor("#3fb950"))
                it.setData(Qt.ItemDataRole.UserRole, r)
                self.table.setItem(r, c, it)

    def _segment_for(self, a: dict) -> int | None:
        fin = a["fin"] or time.time()
        for k, s in enumerate(self.segments):
            if s[0] == a["sid"] and s[1] <= fin + ECART and s[2] >= a["debut"] - ECART:
                return k
        return None

    def _play_row(self, row: int, _col: int) -> None:
        apps = list(reversed(self.info.get("apparitions", [])))
        if 0 <= row < len(apps):
            k = self._segment_for(apps[row])
            if k is None:
                QMessageBox.information(self, "Extrait", "Cette apparition n'est plus dans la mémoire de relecture.")
                return
            self._load(k, True)

    # ================================================================ lecteur
    def _update_clip_title(self) -> None:
        n = len(self.segments)
        if not n:
            self.clip_title.setText("<b>Extraits</b> — aucun en mémoire")
        elif 0 <= self.seg_i < n:
            s = self.segments[self.seg_i]
            self.clip_title.setText(f"<b>Extrait {self.seg_i + 1} / {n}</b> — {s[3]} · {hms(s[1])} → {hms(s[2])} "
                                    f"({duree(s[2] - s[1])})")
        else:
            self.clip_title.setText(f"<b>Extraits</b> — {n} en mémoire")
        self.b_prev.setEnabled(self.seg_i > 0)
        self.b_next.setEnabled(0 <= self.seg_i < n - 1 or (self.seg_i < 0 and n > 0))

    def _load(self, k: int, play: bool) -> None:
        if not (0 <= k < len(self.segments)):
            return
        sid, t0, t1, _nom = self.segments[k]
        st = self.pb.state(sid)
        if st is None:
            return
        self.seg_i = k
        self._cur, self._cur_sid = self.segments[k], sid
        self._attente = False
        self.frames = st.buf.range(t0 - MARGE, t1 + MARGE)
        self.times = [t for t, _ in self.frames]
        self.pos = self.times[0] if self.times else 0.0
        self._shown = None
        self.playing = play and bool(self.frames)
        self.b_play.setText("⏸" if self.playing else "▶")
        self._update_clip_title()
        self._render(True)

    def _toggle_play(self) -> None:
        if not self.frames:
            self._load(max(0, self.seg_i), True)
            return
        if not self.playing and self.times and self.pos >= self.times[-1] and not self._ongoing():
            self.pos = self.times[0]                       # relancer depuis le début de l'extrait
        self.playing = not self.playing
        self._attente = False
        self.b_play.setText("⏸" if self.playing else "▶")

    def _go_live(self) -> None:
        """Rejoindre le direct : fin de l'extrait où l'objet est encore visible (le plus récent)."""
        self._scan_memory()
        k = next((k for k in range(len(self.segments) - 1, -1, -1)
                  if self.segments[k][0] in self.core.sources), None)
        if k is None:
            return
        if k != self.seg_i:
            self._load(k, True)
        self._grow()
        if self.times:
            self.pos = self.times[-1]
            self.playing = True
            self.b_play.setText("⏸")
            self._render(True)

    def _seek(self, v: int) -> None:
        if self.times:
            self.pos = self.times[0] + (self.times[-1] - self.times[0]) * v / 1000
            self._render()

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = now - self._last, now
        if not self.playing or not self.times or self._drag:
            return
        self.pos += dt * self.speed
        # près de la fin : on va chercher les images analysées depuis (4 fois/s), l'extrait s'allonge
        if self.pos >= self.times[-1] - 1.0 and now - self._grow_t > 0.25:
            self._grow_t = now
            self._grow()
        self.live_edge = False
        if self.pos >= self.times[-1]:
            if self._ongoing():                            # l'objet est toujours filmé : on attend la suite
                self.pos = self.times[-1]
                self.live_edge = True
            elif self.auto.isChecked() and self.seg_i < len(self.segments) - 1:
                self._load(self.seg_i + 1, True)
                return
            else:
                self.pos = self.times[-1]
                self.playing = False
                self._attente = self.auto.isChecked()     # il réapparaîtra peut-être : on enchaînera alors
                self.b_play.setText("▶")
        self._render()

    def _options(self):
        """(overlays, focus, keep, zones) selon le choix « Boîtes » et la case « Mise en relief »."""
        mode = self.mode.currentData()
        style = self._style()
        relief = self.relief.isChecked()
        if mode == "objet":
            return True, ((lambda it: style if self.match(it) else None) if relief else None), self.match, False
        if mode == "toutes":
            watch = self.core.watch.style
            return True, ((lambda it: style if self.match(it) else watch(it)) if relief else None), None, True
        return False, ((lambda it: style if self.match(it) else None) if relief else None), None, False

    def _frame_image(self, fr):
        overlays, focus, keep, zones = self._options()
        return self.core.render_replay(fr, overlays, focus is not None, focus=focus, keep=keep, zones=zones)

    def _render(self, force: bool = False) -> None:
        if not self.frames:
            return
        i = max(0, bisect.bisect_right(self.times, self.pos) - 1)
        fr = self.frames[i][1]
        if fr is not self._shown or force:
            self._shown = fr
            img = self._frame_image(fr)
            if img is not None:
                self.view.set_image(to_qimage(img))
        span = max(self.times[-1] - self.times[0], 1e-3)
        if not self._drag:
            self.slider.blockSignals(True)
            self.slider.setValue(int(1000 * (self.pos - self.times[0]) / span))
            self.slider.blockSignals(False)
        en_cours = self._ongoing()
        self.time.setText(f"{hms(self.frames[i][0])}  ·  {duree(self.pos - self.times[0])} / {duree(span)}"
                          + ("  ·  ● direct" if self.live_edge else ("  ·  ● s'allonge" if en_cours else "")))
        self.time.setStyleSheet("color: #3fb950;" if self.live_edge or en_cours else "")

    # ================================================================ export
    def _export(self, tous: bool) -> None:
        if not self.segments:
            QMessageBox.information(self, "Export", "Aucun extrait en mémoire.")
            return
        idx = range(len(self.segments)) if tous else [max(0, self.seg_i)]
        fps = 15.0
        plan = []                                          # (image de relecture) à 15 i/s, en temps réel
        for k in idx:
            sid, t0, t1, _n = self.segments[k]
            st = self.pb.state(sid)
            if st is None:
                continue
            frames = st.buf.range(t0 - MARGE, t1 + MARGE)
            if not frames:
                continue
            ts = [t for t, _ in frames]
            t = ts[0]
            while t <= ts[-1]:
                plan.append(frames[max(0, bisect.bisect_right(ts, t) - 1)][1])
                t += 1 / fps
        if not plan:
            QMessageBox.information(self, "Export", "Ces extraits ne sont plus en mémoire.")
            return
        nom = "".join(c if c.isalnum() else "_" for c in self._style()[1].lstrip("* "))
        path = self.core.captures_dir / f"extrait_{nom}_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
        prog = QProgressDialog("Export de l'extrait…", "Annuler", 0, len(plan), self)
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setMinimumDuration(300)
        writer, taille, cache = None, None, (None, None)
        try:
            for n, fr in enumerate(plan):
                if prog.wasCanceled():
                    break
                if fr is not cache[0]:                     # même image répétée : dessinée une seule fois
                    cache = (fr, self._frame_image(fr))
                img = cache[1]
                if img is None:
                    continue
                if writer is None:
                    taille = (img.shape[1], img.shape[0])
                    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, taille)
                if (img.shape[1], img.shape[0]) != taille:
                    img = cv2.resize(img, taille)
                writer.write(img)
                if n % 10 == 0:
                    prog.setValue(n)
                    QApplication.processEvents()
        finally:
            if writer is not None:
                writer.release()
            prog.close()
        if writer is None:
            return
        r = QMessageBox.information(self, "Export", f"Extrait enregistré :\n{path}", QMessageBox.StandardButton.Open
                                    | QMessageBox.StandardButton.Ok)
        if r == QMessageBox.StandardButton.Open:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    # ================================================================ mise en relief
    def _sync_watch_controls(self) -> None:
        e = self._entry()
        for w in (self.b_watch, self.name, self.color):
            w.blockSignals(True)
        self.b_watch.setChecked(e is not None)
        self.b_watch.setText("★  En relief (retirer)" if e else "☆  Mettre en relief")
        self.name.setText(e.name if e else "")
        c = tuple(e.color) if e else self.core.watch.next_color()
        self.color.setCurrentIndex(PALETTE.index(c) if c in PALETTE else 0)
        for w in (self.b_watch, self.name, self.color):
            w.blockSignals(False)

    def _toggle_watch(self, on: bool) -> None:
        e = self._entry()
        if on and e is None:
            self.core.watch_add(self.ref, self.name.text().strip(), PALETTE[self.color.currentIndex()])
        elif not on and e is not None:
            self.core.watch.remove(e.key)
        self._after_watch()

    def _rename(self) -> None:
        e = self._entry()
        if e is not None and self.name.text().strip() and self.name.text().strip() != e.name:
            self.core.watch.update(e.key, name=self.name.text())
            self._after_watch()

    def _recolor(self, _i: int) -> None:
        e = self._entry()
        if e is not None:
            self.core.watch.update(e.key, color=PALETTE[self.color.currentIndex()])
            self._after_watch()

    def _after_watch(self) -> None:
        self._sync_watch_controls()
        self.pb.refresh_frames()                           # relecture en cours redessinée avec la mise en relief
        self._render(True)
        self.refresh()

    # ================================================================ navigation
    def _goto(self) -> None:
        if self.win is None:
            return
        vis = self.info.get("visibles") or []
        sid = vis[0]["sid"] if vis else next((a["sid"] for a in reversed(self.info.get("apparitions", []))
                                              if a["sid"] in self.core.sources), None)
        if sid is not None:
            self.win.goto_source(sid)

    def _open_passage(self) -> None:
        pid = self.info.get("passage_id")
        if pid and self.win is not None:
            self.win.open_passage(pid)

    def closeEvent(self, e) -> None:
        self.timer.stop()
        self.play_timer.stop()
        super().closeEvent(e)
