"""Fenêtre principale.

Organisation :
- barre de menus (Fichier, Source, Affichage, Outils, Paramètres, Aide) ;
- zone centrale : page d'accueil tant qu'aucune source n'est ouverte, puis mosaïque vidéo avec, en dessous,
  la barre de lecture (retour arrière dans les images analysées, pause, vitesse, direct) ;
- outils sous forme de blocs déplaçables (colonnes gauche / droite / bas, onglets, fenêtres détachées).
  Vue de base : une colonne à gauche avec Sources, Modèles en cours et Performances.
  Colonne droite (onglets) : Temps réel, Historique, Événements, Personnes, Véhicules, Détails des modèles, Journal.
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox, QStackedWidget,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from .add_source import AddSourceDialog
from .blocks import ZONES, Block
from .events_tab import EventsTab
from .history_tab import HistoryTab
from .infobar import InfoBar
from .live_panel import LivePanel
from .log_tab import LogTab
from .models_live import ModelsLivePanel
from .models_tab import ModelsTab
from .object_sheet import ObjectSheet
from .perf_tab import PerfTab
from .persons_tab import PersonsTab, VehiclesTab
from .playback import PlaybackBar, PlaybackController
from .settings_dialog import SettingsDialog
from .sources_panel import SourcesPanel
from .style import stylesheet
from .vehicle_dialog import VehicleDialog
from .video_view import MATRICES, MAX_VUES, VideoGrid, matrice_pour, parse_matrice
from .watch_panel import WatchPanel
from .welcome import WelcomePage
from .zone_editor import ZoneEditor
from .zones_tab import ZonesTab

LOG = logging.getLogger("sentinel.ui")
EXEMPLE_URL = "http://109.236.111.203:80/mjpg/video.mjpg"
# caméras publiques en direct du menu Démo (titre, adresse, description)
CAMERAS_DIRECT = [
    ("Parking Russie", "http://109.236.111.203:80/mjpg/video.mjpg", "Caméra publique MJPEG : parking, véhicules"),
    ("Carrefour USA", "http://76.190.79.50:80/mjpg/video.mjpg", "Caméra publique MJPEG : carrefour, véhicules et piétons"),
]
ETAT_VERSION = 5                     # version de la disposition enregistrée (les anciennes sont ignorées)
QS = ("SentinelVision", "Demo")
DROITE = ["temps_reel", "suivis", "historique", "evenements", "personnes", "vehicules", "zones", "modeles", "journal"]  # onglets à droite

RACCOURCIS = [("Ctrl+L", "Ajouter une source"),
              ("Ctrl+O", "Ouvrir une vidéo"), ("Espace", "Pause / reprise de la source sélectionnée"),
              ("Ctrl+S", "Capture d'écran"), ("Ctrl+R", "Enregistrer la vidéo"), ("Ctrl+F", "Rechercher dans l'historique"),
              ("Clic sur un objet", "Fiche de la personne / du véhicule (mise en relief, extraits)"),
              ("Molette / + / −", "Zoom dans la vidéo (vers le pointeur) ; glisser pour se déplacer"),
              ("0 / double-clic mini-carte", "Revenir à la vue entière"), ("Ctrl+M", "Mosaïque : une vue / matrice choisie"), ("Ctrl+1…9", "Sélectionner / agrandir une vue"),
              ("Alt+1…9, Alt+0", "Afficher un bloc (voir menu Outils)"), ("Ctrl+,", "Paramètres"), ("F11", "Plein écran"),
              ("Échap", "Sortir du plein écran / de la vue agrandie"), ("Ctrl+Q", "Quitter")]


class MainWindow(QMainWindow):
    def __init__(self, core, log_file: Path | None = None, layout: str = "derniere", pack_warned: bool = False):
        super().__init__()
        self.core = core
        self._pack_warned = pack_warned           # avertissements du paquet déjà montrés au démarrage
        self.log_file = log_file
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1600, 950)
        self.setDockNestingEnabled(True)
        self.setDockOptions(QMainWindow.DockOption.AllowNestedDocks | QMainWindow.DockOption.AllowTabbedDocks
                            | QMainWindow.DockOption.AnimatedDocks | QMainWindow.DockOption.GroupedDragging)
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        for coin, zone in ((Qt.Corner.TopLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea),
                           (Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea),
                           (Qt.Corner.TopRightCorner, Qt.DockWidgetArea.RightDockWidgetArea),
                           (Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)):
            self.setCorner(coin, zone)
        self._pre_fs: QByteArray | None = None
        self._resetting = False                    # réinitialisation d'usine en cours : fermeture sans sauvegarde
        self._frozen = False                       # pause générale : analyse et vidéo arrêtées
        self._paused_by_global: list[int] = []
        self._locked = False
        self._build_actions()
        self._build_central()
        self._build_blocks()
        self._build_menus()
        self._build_status()
        self._shortcuts()
        self._connect()
        self.live_timer = QTimer(self)                 # modes fluides : colle les images dessinées par le cœur
        self.live_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.live_timer.setInterval(max(8, int(1000 / max(5, self.core.settings.display_fps or 30))))
        self.live_timer.timeout.connect(self._render_live)
        self._apply_display_mode()
        r, c = parse_matrice(core.settings.layout)
        self._last_multi = (r, c) if r * c > 1 else (2, 2)
        self._set_matrix(r, c, save=False)
        self.default_layout()
        self._restore()
        self._start_layout(layout)
        self._fill_urls()
        self._update_central()

    # ================================================================= actions (partagées menus / barre)
    def _act(self, text: str, slot, shortcut: str = "", tip: str = "", checkable: bool = False) -> QAction:
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setStatusTip(tip or text)
        a.setToolTip(f"{tip or text} ({shortcut})" if shortcut else (tip or text))
        a.setCheckable(checkable)
        a.triggered.connect(slot)
        return a

    def _build_actions(self) -> None:
        A = self._act
        self.a_add = A("Ajouter une source…", self.add_source, "Ctrl+L", "Adresse de flux, vidéo ou webcam")
        self.a_open = A("Ouvrir une vidéo…", self.open_file, "Ctrl+O", "Analyser une vidéo enregistrée sur le disque")
        self.a_webcam = A("Webcam", lambda: self.start_url("0"), tip="Ouvrir la webcam n° 0")
        self.a_pause = A("❚❚  Pause", self.pause_current, "Space", "Suspendre / reprendre l'analyse de la source sélectionnée", True)
        self.a_stop = A("■  Arrêter", self.stop_current, tip="Arrêter la source sélectionnée")
        self.a_stop_all = A("Arrêter toutes les sources", self.stop_all)
        self.a_snap = A("📷  Capture", self.snapshot, "Ctrl+S", "Enregistrer l'image affichée")
        self.a_rec = A("⏺  Enregistrer", self.record, "Ctrl+R", "Enregistrer la vidéo annotée", True)
        self.a_zones = A("Zones et lignes…", self.edit_zones, tip="Lignes de comptage, zones d'alerte, zone utile")
        self.a_rename = A("Renommer la source…", self.rename_current)
        self.a_alerts = A("Alertes…", lambda: self.edit_alerts(""), "Ctrl+Shift+A",
                          "Alertes par défaut et personnalisées, en général et par caméra")
        self.a_alerts_cam = A("Alertes de cette caméra…", self.edit_alerts_current,
                              tip="Réglages d'alertes propres à la source sélectionnée")
        self.a_model_cam = A("Modèle de détection de cette caméra…", self.choose_model_current,
                             tip="Mode « un modèle par caméra » : choisir le détecteur YOLO de la source sélectionnée")
        self.a_grid = A("⊞  Basculer une vue / mosaïque", self.toggle_grid, "Ctrl+M",
                        "Passe d'une seule vue à la dernière matrice choisie", True)
        self.a_full = A("Plein écran", self.toggle_fullscreen, "F11", checkable=True)
        self.a_settings = A("&Paramètres", lambda: self.open_settings(), "Ctrl+,", "Tous les réglages (Ctrl+,)")
        self.a_data = A("Ouvrir le dossier des données", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.core.data_dir))),
                        tip="Photos, captures, enregistrements, base de données, journaux")
        self.a_quit = A("Quitter", self.close, "Ctrl+Q")
        self.source_actions = [self.a_pause, self.a_stop, self.a_snap, self.a_rec, self.a_zones, self.a_rename]

    def _fill_urls(self) -> None:
        items: list[tuple[str, str]] = []
        vus = set()
        for u in self.core.settings.recent_urls:
            if u not in vus:
                items.append((u, u))
                vus.add(u)
        for s in self.core.pack.samples:
            u = str(s["path"])
            if u not in vus:
                items.append((f"Exemple du paquet : {s['description']}", u))
                vus.add(u)
        for titre, url, _desc in CAMERAS_DIRECT:
            if url not in vus:
                items.append((f"Caméra en direct : {titre}", url))
        self.url_items = items
        self.welcome.set_items(items)
        if hasattr(self, "m_recent"):
            self.m_recent.clear()
            for label, u in items[:10]:
                self.m_recent.addAction(label, lambda u=u: self.start_url(u))
            self.m_recent.setEnabled(bool(items))

    # ================================================================= zone centrale
    def _build_central(self) -> None:
        self.stack = QStackedWidget()
        self.stack.setObjectName("central")
        self.welcome = WelcomePage()
        self.welcome.launch_url.connect(self.start_url)
        self.welcome.open_file.connect(self.open_file)
        self.grid = VideoGrid()
        for v in self.grid.views:
            v.double_clicked.connect(self.grid.toggle_focus)
            v.clicked.connect(lambda i: self._view_selected(i))
            v.object_clicked.connect(self._object_clicked)
            v.hit_fn = self._hit
        self.playback = PlaybackController(self.core.settings, self, render=self.core.render_replay_qimage)
        self.playbar = PlaybackBar(self.playback)
        self.video_page = QWidget()
        vl = QVBoxLayout(self.video_page)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        self.infobar = InfoBar()                   # bandeau d'infos, toujours affiché au-dessus de la vidéo
        self._last_metrics: dict | None = None
        self._popups = None                        # fenêtres d'alerte (créées à la première alerte)
        vl.addWidget(self.infobar)
        vl.addWidget(self.grid, 1)
        vl.addWidget(self.playbar)
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.video_page)
        self.setCentralWidget(self.stack)

    def _update_central(self) -> None:
        self.stack.setCurrentWidget(self.video_page if self.core.sources else self.welcome)
        self.playbar.set_sid(self.current_sid())
        if hasattr(self, "live_timer"):
            self._apply_display_mode()
        on = bool(self.core.sources)
        for a in self.source_actions + [self.a_stop_all]:
            a.setEnabled(on)

    # ================================================================= blocs
    def _build_blocks(self) -> None:
        c = self.core
        self.sources = SourcesPanel()
        self.models_live = ModelsLivePanel(c)
        self.perf = PerfTab()
        self.live = LivePanel()
        self.history = HistoryTab(c)
        self.events = EventsTab(c)
        self.persons = PersonsTab(c)
        self.vehicles = VehiclesTab(c)
        self.zones_tab = ZonesTab(c)
        self.models = ModelsTab(c)
        self.log = LogTab(self.log_file)
        self.watch = WatchPanel(c)
        spec = [  # clé, titre, widget, zone par défaut, visible au démarrage, aide
            ("sources", "Sources", self.sources, "gauche", True, "Sources affichées et leur état"),
            ("modeles_live", "Modèles en cours", self.models_live, "gauche", True,
             "Modèles chargés et historique de leurs mesures"),
            ("perf", "Performances", self.perf, "gauche", True, "Images/s, latence, éjection, GPU, CPU"),
            ("temps_reel", "Temps réel", self.live, "droite", False, "Véhicules et personnes vus, en liste ou en grandes vignettes"),
            ("suivis", "Objets et mise en relief", self.watch, "droite", False,
             "Personnes et véhicules visibles maintenant (fiche au double-clic) et objets mis en relief"),
            ("historique", "Historique", self.history, "droite", False, "Historique des véhicules : passages, recherche, exports"),
            ("evenements", "Événements", self.events, "droite", False, "Alertes et faits marquants"),
            ("personnes", "Personnes", self.persons, "droite", False, "Comptages anonymes, carte de densité, dernières personnes"),
            ("vehicules", "Véhicules", self.vehicles, "droite", False, "Comptages, carte de densité, derniers véhicules"),
            ("zones", "Zones et lignes", self.zones_tab, "droite", False,
             "Zones et lignes de comptage placées : décomptes, passages par minute, aperçu, export"),
            ("modeles", "Détails des modèles", self.models, "droite", False,
             "Résultats d'évaluation, latences, rapports du paquet, glossaire"),
            ("journal", "Journal", self.log, "droite", False, "Messages du logiciel"),
        ]
        self.blocks: dict[str, Block] = {}
        for i, (k, t, w, z, vis, tip) in enumerate(spec):
            b = Block(k, t, w, z, vis, self, shortcut=f"Alt+{(i + 1) % 10}" if i < 10 else "", tip=tip,
                      scroll=k not in ("sources", "modeles"))   # « Modèles » a son propre défilement
            self.blocks[k] = b
            self.addDockWidget(ZONES[z], b)
        self.sources.height_changed.connect(self.blocks["sources"].fit_height)
        self.sources._fit()
        self.blocks["evenements"].visibilityChanged.connect(lambda on: on and self.events.mark_read())
        self.blocks["historique"].visibilityChanged.connect(lambda on: on and self.history.refresh())

    def _place(self, groups: dict[str, list[list[str]]], visible: set[str], sizes: dict[str, int] | None = None) -> None:
        """groups = {zone: [[bloc, bloc en onglet…], [bloc suivant empilé…]]} ; les blocs absents sont masqués."""
        for b in self.blocks.values():
            b.setFloating(False)
            self.removeDockWidget(b)
        placed = set()
        for zone, piles in groups.items():
            area = ZONES[zone]
            orient = Qt.Orientation.Horizontal if zone in ("bas", "haut") else Qt.Orientation.Vertical
            prev = None
            for pile in piles:
                first = self.blocks[pile[0]]
                if prev is None:
                    self.addDockWidget(area, first)
                else:
                    self.splitDockWidget(prev, first, orient)
                for k in pile[1:]:
                    self.tabifyDockWidget(first, self.blocks[k])
                placed.update(pile)
                prev = first
        for k, b in self.blocks.items():                 # blocs non placés : à leur zone par défaut, masqués
            if k not in placed:
                self.addDockWidget(ZONES[b.zone], b)
        for k, b in self.blocks.items():
            b.setVisible(k in visible)
        for zone, piles in groups.items():               # le premier onglet de chaque pile au premier plan
            for pile in piles:
                vis = [k for k in pile if k in visible]
                if vis:
                    self.blocks[vis[0]].raise_()
        sizes = sizes or {}
        cols = [(self.blocks[k], w) for k, w in sizes.items() if k in self.blocks]
        if cols:
            QTimer.singleShot(0, lambda: self.resizeDocks([b for b, _ in cols], [w for _, w in cols],
                                                          Qt.Orientation.Horizontal))

    def default_layout(self) -> None:
        """Vue de base : colonne moyenne à gauche (sources, modèles en cours, performances) ; le reste au menu Outils."""
        self._place({"gauche": [["sources"], ["modeles_live"], ["perf"]],
                     "droite": [DROITE]},
                    {"sources", "modeles_live", "perf"}, {"sources": 380, "temps_reel": 440})
        QTimer.singleShot(0, lambda: self.resizeDocks(
            [self.blocks["sources"], self.blocks["modeles_live"], self.blocks["perf"]], [220, 415, 265],
            Qt.Orientation.Vertical))

    def layout_surveillance(self) -> None:
        self._place({"gauche": [["sources"], ["perf", "modeles_live"]],
                     "droite": [DROITE]},
                    {"sources", "perf", "modeles_live", "temps_reel", "evenements"}, {"sources": 340, "temps_reel": 440})

    def layout_analyse(self) -> None:
        self._place({"gauche": [["sources"], ["modeles_live", "perf"]],
                     "droite": [["historique", "evenements", "vehicules", "personnes", "temps_reel", "modeles", "journal"]]},
                    {"sources", "modeles_live", "perf", "historique", "evenements", "temps_reel", "vehicules", "personnes",
                     "journal", "modeles"},
                    {"sources": 340, "historique": 620})

    def layout_video(self) -> None:
        for b in self.blocks.values():
            b.hide()

    def _start_layout(self, key: str) -> None:
        """Disposition choisie au démarrage (« derniere » = celle restaurée)."""
        f = {"base": self.default_layout, "surveillance": self.layout_surveillance, "analyse": self.layout_analyse,
             "video": self.layout_video, "perso": self.load_user_layout}.get(key)
        if f is not None:
            f()

    def save_user_layout(self) -> None:
        q = QSettings(*QS)
        q.setValue("disposition_perso", self.saveState(ETAT_VERSION))
        self.statusBar().showMessage("Disposition enregistrée : menu Outils → Disposition → Ma disposition", 5000)
        self.a_user_layout.setEnabled(True)

    def load_user_layout(self) -> None:
        s = QSettings(*QS).value("disposition_perso")
        if isinstance(s, QByteArray):
            self.restoreState(s, ETAT_VERSION)

    def toggle_lock(self, on: bool) -> None:
        self._locked = on
        for b in self.blocks.values():
            b.lock(on)

    # ================================================================= menus
    def _build_menus(self) -> None:
        mb = self.menuBar()
        # ---- Fichier
        m = mb.addMenu("&Fichier")
        m.addAction(self.a_add)
        m.addAction(self.a_open)
        m.addAction(self.a_webcam)
        self.m_recent = m.addMenu("Sources récentes et exemples")
        m.addSeparator()
        m.addAction(self.a_snap)
        m.addAction(self.a_rec)
        ex = m.addMenu("Exporter l'historique")
        ex.addAction("Tableau CSV…", lambda: self._history_do("export_csv"))
        ex.addAction("Rapport HTML…", lambda: self._history_do("export_html"))
        ex.addAction("Rapport PDF…", lambda: self._history_do("export_html", True))
        m.addSeparator()
        m.addAction(self.a_data)
        m.addAction("Changer de paquet de modèles…", self.change_pack)
        m.addSeparator()
        m.addAction(self.a_quit)
        # ---- Source
        m = mb.addMenu("&Source")
        m.addAction(self.a_add)
        m.addSeparator()
        for a in (self.a_pause, self.a_stop, self.a_zones, self.a_alerts_cam, self.a_model_cam, self.a_rename):
            m.addAction(a)
        m.addSeparator()
        m.addAction("Personnes et véhicules visibles / mise en relief…", self.show_objects)
        det = m.addMenu("Objets détectés")
        self.a_detect: dict[str, QAction] = {}
        for key, txt in (("detect_personnes", "🚶  Personnes"), ("detect_vehicules", "🚗  Véhicules")):
            a = det.addAction(txt)
            a.setCheckable(True)
            a.setChecked(bool(getattr(self.core.settings, key)))
            a.toggled.connect(lambda on, k=key: self._set_setting(k, on))
            self.a_detect[key] = a
        m.addSeparator()
        m.addAction(self.a_stop_all)
        # ---- Démo
        self._build_demo_menu(mb)
        # ---- Affichage
        m = mb.addMenu("&Affichage")
        mos = m.addMenu("⊞  Mosaïque")
        self.g_matrix = QActionGroup(self)
        self.a_matrix: dict[tuple[int, int], QAction] = {}
        for r, c in MATRICES:
            a = QAction(f"{r} × {c}" + ("   (une vue)" if r * c == 1 else f"   ({r * c} vues)"), self, checkable=True)
            a.triggered.connect(lambda _=False, r=r, c=c: self._set_matrix(r, c))
            self.g_matrix.addAction(a)
            mos.addAction(a)
            self.a_matrix[(r, c)] = a
        mos.addSeparator()
        mos.addAction("Ajuster au nombre de sources", self.fit_matrix)
        mos.addAction(self.a_grid)
        m.addAction("Agrandir / réduire la vue sélectionnée", lambda: self.grid.toggle_focus(self.grid.current))
        m.addSeparator()
        mode = m.addMenu("Mode d'affichage")
        g = QActionGroup(self)
        for val, txt, tip in (("synchro", "Fluide synchronisé (recommandé)",
                               "Vidéo fluide retardée de la durée de l'analyse : boîtes interpolées, collées aux objets"),
                              ("fluide", "Fluide en direct",
                               "Vidéo en direct sans retard : boîtes projetées selon la vitesse de chaque objet"),
                              ("analysee", "Images analysées seulement",
                               "Seules les images analysées sont affichées : boîtes exactes mais vidéo saccadée")):
            a = mode.addAction(txt, lambda v=val: self._set_setting("display_mode", v))
            a.setCheckable(True)
            a.setChecked(self.core.settings.display_mode == val)
            a.setStatusTip(tip)
            g.addAction(a)
        sup = m.addMenu("Superpositions")
        for key, txt in (("show_boxes", "Boîtes"), ("labels_persons", "Texte des boîtes : personnes"),
                         ("labels_vehicles", "Texte des boîtes : véhicules"),
                         ("show_colors", "Couleur des véhicules dans le texte"),
                         ("show_ids", "Identifiants"), ("show_conf", "Confiances"),
                         ("show_trails", "Trajectoires"), ("show_zones", "Zones et lignes"),
                         ("blur_persons", "Flouter les personnes")):
            a = sup.addAction(txt)
            a.setCheckable(True)
            a.setChecked(bool(getattr(self.core.settings, key)))
            a.toggled.connect(lambda on, k=key: self._set_setting(k, on))
        th = m.addMenu("Thème")
        g = QActionGroup(self)
        for val, txt in (("sombre", "Sombre"), ("clair", "Clair")):
            a = th.addAction(txt, lambda v=val: self._set_theme(v))
            a.setCheckable(True)
            a.setChecked(self.core.settings.theme == val)
            g.addAction(a)
        m.addSeparator()
        self.a_status = a = m.addAction("Barre d'état")
        a.setCheckable(True)
        a.setChecked(True)
        a.toggled.connect(self._toggle_status)
        m.addAction(self.a_full)
        # ---- Outils (blocs)
        m = mb.addMenu("&Outils")
        self._menu_header(m, "Blocs")
        for k in ("sources", "modeles_live", "perf", "temps_reel", "suivis"):
            m.addAction(self.blocks[k].toggleViewAction())
        m.addSeparator()
        for k in ("historique", "evenements", "personnes", "vehicules", "zones", "modeles", "journal"):
            m.addAction(self.blocks[k].toggleViewAction())
        m.addSeparator()
        disp = m.addMenu("Disposition")
        disp.addAction("Vue de base", self.default_layout)
        disp.addAction("Surveillance (temps réel + événements)", self.layout_surveillance)
        disp.addAction("Analyse (historique + détails)", self.layout_analyse)
        disp.addAction("Vidéo seule", self.layout_video)
        disp.addSeparator()
        self.a_user_layout = disp.addAction("Ma disposition", self.load_user_layout)
        self.a_user_layout.setEnabled(isinstance(QSettings(*QS).value("disposition_perso"), QByteArray))
        disp.addAction("Enregistrer comme « Ma disposition »", self.save_user_layout)
        a = disp.addAction("Verrouiller la disposition")
        a.setCheckable(True)
        a.toggled.connect(self.toggle_lock)
        m.addSeparator()
        m.addAction(self._act("Rechercher dans l'historique", self.focus_search, "Ctrl+F"))
        m.addAction(self.a_zones)
        m.addAction(self.a_alerts)
        # ---- Paramètres : entrée directe (la fenêtre contient tous les onglets)
        mb.addAction(self.a_settings)
        # ---- Aide
        m = mb.addMenu("Aid&e")
        m.addAction("Raccourcis clavier", self.show_shortcuts)
        m.addAction("Glossaire des mesures", self.show_glossary)
        m.addAction("Journal du logiciel", lambda: self.blocks["journal"].reveal())
        m.addSeparator()
        m.addAction(f"À propos de {APP_NAME}", self.about)

    @staticmethod
    def _menu_header(m, titre: str) -> None:
        """Titre de groupe dans un menu. addSection() est dessiné comme un simple trait sous Windows
        (le texte est ignoré) : d'où la barre en tête de menu. Ici : séparateur seulement entre deux
        groupes, puis un intitulé grisé en gras."""
        if not m.isEmpty():
            m.addSeparator()
        a = m.addAction(titre)
        a.setEnabled(False)
        f = a.font()
        f.setBold(True)
        a.setFont(f)

    def _build_demo_menu(self, mb) -> None:
        """Menu « Démo » : scènes multi-caméras et vidéos seules fournies par le paquet (dossier demos/)."""
        m = mb.addMenu("&Démo")
        self._menu_header(m, "Caméras en direct (Internet)")
        for titre, url, desc in CAMERAS_DIRECT:
            a = m.addAction(titre, lambda _=False, u=url, t=titre: self.start_url(u, t))
            a.setStatusTip(f"{desc}  [{url}]")
            a.setToolTip(a.statusTip())
        demos = self.core.pack.demos
        if not demos:
            m.addSeparator()
            a = m.addAction("Aucune vidéo de démo dans ce paquet")
            a.setEnabled(False)
            m.addAction("Ouvrir une vidéo…", self.open_file)
            return
        groupes = (("Scènes multi-caméras (le même véhicule d'une caméra à l'autre)", "multicam"),
                   ("Vidéos seules", "seule"))
        for titre, cat in groupes:
            liste = [d for d in demos if d.get("categorie") == cat]
            if not liste:
                continue
            self._menu_header(m, titre)
            for d in liste:
                n = len(d["videos"])
                texte = d.get("titre", d["id"]) + ("  ⤓ à télécharger" if d.get("a_telecharger") else "")
                a = m.addAction(texte, lambda _=False, i=d["id"]: self.start_demo(i))
                classes = " et ".join(d.get("classes", []))
                a.setStatusTip(f"{d.get('description', '')}  [{d.get('dataset', '')} · {n} vue(s) · {classes}]")
                a.setToolTip(a.statusTip())
        m.addSeparator()
        m.addAction("Arrêter la démo (toutes les sources)", self.stop_all)

    def start_demo(self, demo_id: str) -> None:
        """Ouvre toutes les vidéos d'une démo ensemble dans une mosaïque adaptée (elles démarrent au même instant)."""
        d = next((x for x in self.core.pack.demos if x["id"] == demo_id), None)
        if d is None:
            return
        if d.get("a_telecharger") and not self._telecharger_demo(d):
            return
        n_ouvertes = len(self.core.sources)
        if n_ouvertes and QMessageBox.question(
                self, "Démo", f"Arrêter les {n_ouvertes} source(s) ouverte(s) pour lancer « {d.get('titre', demo_id)} » ?"
        ) != QMessageBox.StandardButton.Yes:
            return
        for sid in list(self.core.sources):
            self.stop_source(sid)
        # une démo de foule avec la détection des personnes désactivée n'afficherait aucune boîte : on la réactive
        reactive = []
        for cls, key, nom in (("personne", "detect_personnes", "personnes"), ("vehicule", "detect_vehicules", "véhicules")):
            if cls in d.get("classes", []) and not getattr(self.core.settings, key):
                self._set_setting(key, True)
                reactive.append(nom)
        vids = d["videos"][:MAX_VUES]
        self._demo_presets(d, vids)
        self._set_matrix(*matrice_pour(len(vids)))
        court = d.get("titre", demo_id).split(" (")[0]
        ok = 0
        for v in vids:
            nom = f"{court} · {v['camera']}" if v.get("camera") else court
            ok += bool(self.start_url(str(v["path"]), nom))
        msg = f"Démo « {d.get('titre', demo_id)} » : {ok} vue(s) ouverte(s)."
        if reactive:
            msg += f"  Détection des {' et '.join(reactive)} réactivée."
        if d.get("categorie") == "multicam" and not self.core.settings.reid_cross_source:
            msg += "  La reconnaissance d'une caméra à l'autre est désactivée (Paramètres)."
        self.statusBar().showMessage(msg, 10000)

    def _demo_presets(self, d: dict, vids: list) -> None:
        """Zones, lignes et alertes fournies avec la démo : posées au premier lancement seulement (ce que l'opérateur
        modifie ensuite est conservé)."""
        zones, alertes = d.get("zones") or {}, d.get("alertes") or {}
        if not zones and not alertes:
            return
        from ..analytics.zones import SourceZones
        data, change = self.core.alert_store.data(), False
        for v in vids:
            url = str(v["path"])
            z = zones.get(v.get("chemin", ""))
            if z:
                actuelles = self.core.zone_store.get(url)
                if not actuelles.lines and not actuelles.zones:
                    try:
                        self.core.zone_store.set(url, SourceZones.from_dict(z))
                    except Exception:
                        LOG.exception("Zones de la démo %s", d.get("id"))
            a = alertes.get(v.get("chemin", ""))
            if a and url not in data.get("cameras", {}):
                data.setdefault("cameras", {})[url] = {"nom": a.get("nom", ""), "defauts": dict(a.get("defauts", {})),
                                                        "regles": list(a.get("regles", []))}
                change = True
        if change:
            self.core.alert_store.save(data)

    def _telecharger_demo(self, d: dict) -> bool:
        """Vidéos d'une démo absentes du disque : téléchargées depuis le serveur de fichiers (même chemin relatif que
        dans le paquet), avec taille et empreinte sha256 lues dans l'index du serveur."""
        from ..utils.distant import lire_index, serveur, url_de
        from .telechargement import telecharger_fichiers
        base = serveur(self.core.settings.serveur_url)
        index = lire_index(base)
        if index is None:
            QMessageBox.warning(self, "Démo", f"Les vidéos de « {d.get('titre', d['id'])} » ne sont pas encore sur ce PC "
                                f"et le serveur de fichiers est injoignable :\n{base}")
            return False
        fichiers = index.get("fichiers", {})
        taches = []
        for v in d["a_telecharger"]:
            info = fichiers.get(v["chemin"], {})
            taches.append({"url": url_de(base, v["chemin"]), "dest": v["path"], "nom": v["chemin"],
                           "sha256": info.get("sha256", ""), "taille": info.get("taille", 0)})
        total = sum(int(t["taille"] or 0) for t in taches)
        ok, err = telecharger_fichiers(self, f"Démo « {d.get('titre', d['id'])} » : {len(taches)} vidéo(s)"
                                       + (f", {total / 1e6:.0f} Mo" if total else ""), taches)
        if not ok:
            QMessageBox.warning(self, "Démo", f"Téléchargement impossible :\n{err}")
            return False
        for v in d["videos"]:
            v["present"] = Path(v["path"]).is_file()
        d["a_telecharger"] = []
        self._rebuild_demo_menu()
        return True

    def _rebuild_demo_menu(self) -> None:
        """Retire la mention « à télécharger » des démos désormais présentes."""
        for a in self.menuBar().actions():
            if a.menu() is not None and a.text().replace("&", "") == "Démo":
                menu = a.menu()
                demos = {d.get("titre", d["id"]): d for d in self.core.pack.demos}
                for act in menu.actions():
                    titre = act.text().replace("  ⤓ à télécharger", "")
                    if titre in demos and not demos[titre].get("a_telecharger"):
                        act.setText(titre)

    # ================================================================= barre d'état
    def _build_status(self) -> None:
        sb = self.statusBar()
        c = self.core
        self.st_model = QLabel()
        self.st_dev = QLabel(c.device_label)
        self.st_fps = QLabel("aucune source")
        self.st_drop = QLabel("")
        self.st_gpu = QLabel("")
        self.st_evt = QToolButton()
        self.st_evt.setObjectName("statusBtn")
        self.st_evt.setText("Alertes : 0")
        self.st_evt.setToolTip("Événements non lus : cliquer pour les afficher")
        self.st_evt.clicked.connect(lambda: self.blocks["evenements"].reveal())
        for w in (self.st_model, self.st_dev, self.st_fps, self.st_drop, self.st_gpu):
            sb.addWidget(w)
        sb.addPermanentWidget(self.st_evt)
        self._update_model_label()
        if (c.pack_problems or c.pack_warning) and not self._pack_warned:
            QTimer.singleShot(800, self._pack_warning)

    def _update_model_label(self) -> None:
        c = self.core
        prec = c.detector.precision_label if c.detector else "?"
        reid = "Re-ID active" if c.reid_model is not None and c.settings.reid_enabled else "Re-ID inactive"
        off = [n for k, n in (("detect_personnes", "personnes"), ("detect_vehicules", "véhicules"))
               if not getattr(c.settings, k)]
        txt = f"{c.det_info.label} · {prec} · {c.tracker_label()} · {reid}"
        if off:
            txt += f"  ·  ⚠ {' et '.join(off)} non détecté(e)s"
        self.st_model.setText(txt)
        self.st_model.setStyleSheet("color: #e0a030;" if off else "")
        self.st_model.setToolTip(f"Paquet de modèles {c.pack.version}"
                                 + ("\nRéactiver : Source → Objets détectés" if off else ""))
        for k, a in getattr(self, "a_detect", {}).items():
            a.blockSignals(True)
            a.setChecked(bool(getattr(c.settings, k)))
            a.blockSignals(False)

    def _toggle_status(self, on: bool) -> None:
        """Masquer / réafficher la barre d'état sans casser la mise en page des blocs."""
        sb = self.statusBar()
        sb.clearMessage()
        sb.setVisible(on)
        for w in (self.st_model, self.st_dev, self.st_fps, self.st_drop, self.st_gpu, self.st_evt):
            w.setVisible(on)
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        self.updateGeometry()
        QTimer.singleShot(0, lambda: (self.layout().invalidate(), self.layout().activate()))

    def _pack_warning(self) -> None:
        txt = "\n".join(self.core.pack_problems + ([self.core.pack_warning] if self.core.pack_warning else []))
        QMessageBox.warning(self, "Paquet de modèles", txt)

    def _shortcuts(self) -> None:
        s = QShortcut(QKeySequence("Escape"), self)
        s.activated.connect(self._escape)
        for i in range(9):
            s = QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self)
            s.activated.connect(lambda i=i: self._view_selected(i, focus=True))

    def _connect(self) -> None:
        c = self.core
        c.frame_ready.connect(self._on_frame)
        c.source_state.connect(self._on_state)
        c.sources_changed.connect(self._on_sources_changed)
        c.metrics_ready.connect(self._on_metrics)
        c.vehicle_opened.connect(self.live.add_vehicle)
        c.vehicle_closed.connect(self.live.add_vehicle)
        c.person_photo.connect(self.live.add_person)
        c.replay_frame.connect(self.playback.push)
        self.playback.show_frame.connect(self._on_replay_frame)
        self.playback.changed.connect(self._replay_badge)
        self.playbar.global_pause.connect(self.set_global_pause)
        self.vehicles.passage_clicked.connect(self.open_passage)
        c.models_changed.connect(self._update_model_label)
        c.event_added.connect(self._on_event)
        self.sources.remove_requested.connect(self.stop_source)
        self.sources.pause_requested.connect(lambda sid, on: c.set_paused(sid, on))
        self.sources.zones_requested.connect(self._zones_for)
        self.sources.alerts_requested.connect(self._alerts_for_sid)
        self.sources.model_requested.connect(self.choose_model)
        self.zones_tab.edit_requested.connect(self._zones_for)
        self.sources.rename_requested.connect(c.rename_source)
        self.sources.selected.connect(self._select_sid)
        self.sources.add_requested.connect(self.add_source)
        self.sources.snapshot_requested.connect(self._snapshot_sid)
        self.sources.record_requested.connect(self._record_sid)
        self.live.passage_clicked.connect(self.open_passage)
        self.history.open_passage.connect(self.open_passage)
        self.watch.open_ref.connect(self.open_object)
        self.live.person_clicked.connect(self.open_person)
        self.persons.person_clicked.connect(self.open_person)
        self.live.vehicle_clicked.connect(self.open_vehicle)
        self.vehicles.vehicle_clicked.connect(self.open_vehicle)
        self.events.unread_changed.connect(self._unread)

    # ================================================================= sources
    def current_sid(self) -> int | None:
        sid = self.grid.views[self.grid.current].sid
        if sid is None:
            sid = self.sources.current()
        return sid if sid in self.core.sources else None

    def add_source(self) -> None:
        if len(self.core.sources) >= MAX_VUES:
            QMessageBox.information(self, "Sources", f"{MAX_VUES} sources sont déjà ouvertes : arrêtez-en une d'abord.")
            return
        d = AddSourceDialog(self.url_items, self)
        if d.exec() and d.url:
            self.start_url(d.url)

    def start_url(self, url: str, name: str = "") -> bool:
        url = url.strip()
        if not url:
            return False
        if any(rt.spec.url == url for rt in self.core.sources.values()):
            QMessageBox.information(self, "Source", "Cette source est déjà ouverte.")
            return False
        n = len(self.core.sources)
        if n >= MAX_VUES:
            QMessageBox.warning(self, "Sources", f"{MAX_VUES} sources sont déjà ouvertes : arrêtez-en une d'abord.")
            return False
        view = self.grid.free_view()
        if view is None:                                  # matrice pleine : on l'agrandit juste ce qu'il faut
            r, c = matrice_pour(self.grid.used() + 1)
            self._set_matrix(r, c)
            view = self.grid.free_view()
        if view is None:
            QMessageBox.warning(self, "Sources", "Plus de place dans la mosaïque : arrêtez une source d'abord.")
            return False
        try:
            sid = self.core.start_source(url, name)
        except Exception as e:
            LOG.exception("Démarrage impossible")
            QMessageBox.critical(self, "Source", f"Impossible d'ouvrir cette source :\n{e}")
            return False
        view.assign(sid, self.core.sources[sid].spec.name)
        view.set_state("connexion")
        self.grid.select(view.index)
        if self.grid.layout_n == 1:
            self.grid.current = view.index
            self.grid.apply()
        self._update_central()
        self.playbar.set_sid(sid)
        self._fill_urls()
        if not getattr(self, "_astuce", False):        # une fois par lancement
            self._astuce = True
            self.statusBar().showMessage("Astuce : cliquez sur une personne ou un véhicule dans la vidéo pour ouvrir "
                                         "sa fiche (informations, extraits, mise en relief)", 12000)
        return True

    def open_file(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Ouvrir une vidéo", "", "Vidéos (*.mp4 *.avi *.mkv *.mov *.m4v *.webm *.ts);;Tous (*)")
        if p:
            self.start_url(p)

    def stop_source(self, sid: int) -> None:
        v = self.grid.view_for(sid)
        self.core.stop_source(sid)
        self.playback.drop(sid)
        if v:
            v.assign(None)
            v.recording = False
            v.replay = ""
        self._update_central()

    def stop_current(self) -> None:
        sid = self.current_sid()
        if sid is not None:
            self.stop_source(sid)

    def stop_all(self) -> None:
        if self.core.sources and QMessageBox.question(
                self, "Sources", f"Arrêter les {len(self.core.sources)} source(s) ?") == QMessageBox.StandardButton.Yes:
            for sid in list(self.core.sources):
                self.stop_source(sid)

    def rename_current(self) -> None:
        sid = self.current_sid()
        if sid is not None:
            self.sources.select_sid(sid)
            self.sources._rename()

    def pause_current(self) -> None:
        sid = self.current_sid()
        if sid is None:
            self.a_pause.setChecked(False)
            return
        rt = self.core.sources[sid]
        self.core.set_paused(sid, not rt.paused)
        self.a_pause.setChecked(rt.paused)

    def snapshot(self) -> None:
        sid = self.current_sid()
        if sid is not None:
            self._snapshot_sid(sid)

    def _snapshot_sid(self, sid: int) -> None:
        p = self.core.snapshot(sid)
        if p:
            self.statusBar().showMessage(f"Capture enregistrée : {p}", 6000)

    def record(self) -> None:
        sid = self.current_sid()
        if sid is None:
            self.a_rec.setChecked(False)
            return
        self._record_sid(sid)

    def _record_sid(self, sid: int) -> None:
        on = self.core.toggle_record(sid)
        if sid == self.current_sid():
            self.a_rec.setChecked(on)
        v = self.grid.view_for(sid)
        if v:
            v.recording = on
            v.update()
        self.statusBar().showMessage("Enregistrement démarré dans " + str(self.core.records_dir) if on else "Enregistrement arrêté", 5000)

    def _set_matrix(self, r: int, c: int, save: bool = True) -> None:
        self.grid.set_layout(r, c)
        if r * c > 1:
            self._last_multi = (r, c)
        self.a_grid.setChecked(r * c > 1)
        a = self.a_matrix.get((r, c))
        if a is not None:
            a.setChecked(True)
        if not save:                               # construction de la fenêtre : rien d'autre à mettre à jour
            return
        self.core.settings.layout = f"{r}x{c}"
        cachees = self.grid.hidden_sources()
        if cachees:
            self.statusBar().showMessage(f"{cachees} source(s) hors de la mosaïque {r} × {c} : toujours analysées, "
                                         "mais non affichées (agrandissez la matrice pour les voir)", 6000)
        v = self.grid.views[self.grid.current]
        self.playbar.set_sid(v.sid if v.sid in self.core.sources else None)
        self._update_infobar()

    def fit_matrix(self) -> None:
        self._set_matrix(*matrice_pour(max(1, self.grid.used())))

    def toggle_grid(self) -> None:
        if self.grid.capacity > 1:
            self._set_matrix(1, 1)
        else:
            self._set_matrix(*matrice_pour(max(self._last_multi[0] * self._last_multi[1], self.grid.used()))
                             if self.grid.used() > self._last_multi[0] * self._last_multi[1] else self._last_multi)

    def edit_zones(self) -> None:
        sid = self.current_sid()
        if sid is None:
            QMessageBox.information(self, "Zones", "Lancez d'abord une source.")
            return
        self._zones_for(sid)

    def _zones_for(self, sid: int) -> None:
        """Éditeur non bloquant (la vidéo reste visible et analysée) ; un seul par source."""
        if sid not in self.core.sources:
            return
        ouverts = self.__dict__.setdefault("_editeurs_zones", {})
        ed = ouverts.get(sid)
        try:
            if ed is not None and ed.isVisible():
                ed.raise_()
                ed.activateWindow()
                return
        except RuntimeError:                       # fenêtre déjà détruite
            pass
        ed = ZoneEditor(self.core, sid, self)
        ed.destroyed.connect(lambda *_a, s=sid: ouverts.pop(s, None))
        ouverts[sid] = ed
        ed.show()

    # ================================================================= alertes
    def edit_alerts(self, url: str = "") -> None:
        """Éditeur des alertes (non bloquant, un seul ouvert) ; url = portée affichée (vide = général)."""
        from .alerts_editor import AlertsEditor
        ed = getattr(self, "_editeur_alertes", None)
        try:
            if ed is not None and ed.isVisible():
                i = ed.scope.findData(url)
                if i >= 0:
                    ed.scope.setCurrentIndex(i)
                ed.raise_()
                ed.activateWindow()
                return
        except RuntimeError:                       # fenêtre déjà détruite
            pass
        ed = AlertsEditor(self.core, self, url)
        self._editeur_alertes = ed
        ed.show()

    def edit_alerts_current(self) -> None:
        sid = self.current_sid()
        self._alerts_for_sid(sid) if sid is not None else self.edit_alerts("")

    def _alerts_for_sid(self, sid: int) -> None:
        rt = self.core.sources.get(sid)
        self.edit_alerts(rt.spec.url if rt is not None else "")

    # ================================================================= modèle par caméra
    def choose_model_current(self) -> None:
        sid = self.current_sid()
        if sid is None:
            QMessageBox.information(self, "Modèle de détection", "Lancez d'abord une source.")
            return
        self.choose_model(sid)

    def choose_model(self, sid: int) -> None:
        """Choix du détecteur YOLO d'une caméra (active le mode « un modèle par caméra » si besoin)."""
        from PySide6.QtWidgets import QInputDialog
        rt = self.core.sources.get(sid)
        if rt is None:
            return
        g = self.core.det_info
        choix = [(f"Modèle général : {g.label}", "")]
        for d in self.core.pack.detectors:
            m = d.metrics or {}
            perf = m.get("mAP50-95") or m.get("map50_95") or m.get("map")
            lat = (d.latency or {}).get(str(d.imgsz), (d.latency or {}).get(d.imgsz))
            lat = lat.get("p50") if isinstance(lat, dict) else lat
            extra = " · ".join(x for x in ((f"mAP50-95 {float(perf):.3f}" if perf else ""),
                                            (f"{float(lat):.1f} ms" if lat else "")) if x)
            choix.append((f"{d.label}" + (f" — {extra}" if extra else ""), d.run))
        actuel = rt.det_run if (self.core.settings.per_source_models and rt.det_run != g.run) else ""
        i = next((k for k, (_t, r) in enumerate(choix) if r == actuel), 0)
        txt, ok = QInputDialog.getItem(
            self, "Modèle de détection", f"Détecteur pour « {rt.spec.name} » :\n(chaque modèle différent occupe sa "
            "propre mémoire sur la carte graphique)", [t for t, _r in choix], i, False)
        if not ok:
            return
        run = next(r for t, r in choix if t == txt)
        try:
            self.core.set_source_detector(rt.spec.url, run)
        except Exception as e:                     # noqa: BLE001
            QMessageBox.critical(self, "Modèle de détection", f"Impossible de changer de modèle :\n{e}")
            return
        self._update_model_label()
        self.statusBar().showMessage(f"{rt.spec.name} : {self.core.source_model_label(rt.spec.url)}", 6000)

    # ================================================================= réglages
    def open_settings(self, page: str | None = None) -> None:
        theme = self.core.settings.theme
        mode = self.core.settings.display_mode
        SettingsDialog(self.core, self, page=page).exec()
        self._after_settings(theme, mode)

    def _after_settings(self, theme: str, mode: str) -> None:
        if self.core.settings.theme != theme:
            QApplication.instance().setStyleSheet(stylesheet(self.core.settings.theme))
        self._apply_display_mode()                  # mode d'affichage et rafraîchissement
        self._update_model_label()
        self.st_dev.setText(self.core.device_label)

    def _set_setting(self, key: str, value) -> None:
        if getattr(self.core.settings, key) == value:
            return
        theme, mode = self.core.settings.theme, self.core.settings.display_mode
        new = self.core.settings.copy()
        setattr(new, key, value)
        try:
            self.core.apply_settings(new)
        except Exception as e:
            QMessageBox.critical(self, "Paramètres", f"Impossible d'appliquer ce réglage :\n{e}")
            return
        self.core.settings.save()
        self._after_settings(theme, mode)

    def _set_theme(self, theme: str) -> None:
        self._set_setting("theme", theme)

    def change_pack(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Paquet de modèles", str(Path.home()),
                                           "Paquet Sentinel (*.zip manifest.json);;Tous (*)")
        if not p:
            return
        if Path(p).name == "manifest.json":
            p = str(Path(p).parent)
        self.core.settings.pack_path = p
        self.core.settings.save()
        QMessageBox.information(self, "Paquet de modèles", "Le nouveau paquet sera chargé au prochain lancement.")

    def _history_do(self, method: str, *args) -> None:
        getattr(self.history, method)(*args)

    # ================================================================= aide
    def show_shortcuts(self) -> None:
        rows = "".join(f"<tr><td style='padding:3px 16px 3px 0'><b>{k}</b></td><td>{v}</td></tr>" for k, v in RACCOURCIS)
        QMessageBox.information(self, "Raccourcis clavier", f"<table>{rows}</table>")

    def show_glossary(self) -> None:
        self.blocks["modeles"].reveal()
        self.models.tabs.setCurrentIndex(self.models.tabs.count() - 1)

    def about(self) -> None:
        c = self.core
        QMessageBox.about(self, f"À propos de {APP_NAME}",
                          f"<h3>{APP_NAME} {__version__}</h3>"
                          "<p>Démo de vidéosurveillance intelligente<br>ECE Paris · ING4 · PPE Groupe 5</p>"
                          f"<p>Paquet de modèles {c.pack.version}<br>Détecteur {c.det_info.label}<br>"
                          f"Appareil {c.device_label}<br>Données : {c.data_dir}</p>")

    # ================================================================= vue
    def open_passage(self, pid: str) -> None:
        d = VehicleDialog(self.core, pid, self)
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        d.show()

    # ---------------------------------------------------------------- clic sur un objet : fiche
    def _items_under(self, sid: int):
        """Superpositions de l'image affichée dans la vue de cette source (relecture ou direct) et sa taille."""
        fr = self.playback.shown_frame(sid)
        if fr is not None:
            return fr.items, fr.size[0], fr.size[1]
        return self.core.displayed_items(sid)

    def _hit(self, sid: int, nx: float, ny: float) -> bool:
        if sid not in self.core.sources:
            return False
        items, W, H = self._items_under(sid)
        return self.core.hit_test(items, W, H, nx, ny) is not None

    def _object_clicked(self, index: int, nx: float, ny: float) -> None:
        sid = self.grid.views[index].sid
        if sid is None or sid not in self.core.sources:
            return
        items, W, H = self._items_under(sid)
        it = self.core.hit_test(items, W, H, nx, ny)
        if it is None or not it.get("uid"):
            return
        self.open_object(self.core.object_ref(sid, it))

    def open_object(self, ref: dict | None) -> None:
        """Fiche d'une personne ou d'un véhicule (une seule fenêtre par objet)."""
        if not ref:
            return
        from ..analytics.watch import ref_key
        if not hasattr(self, "_sheets"):
            self._sheets: dict[str, ObjectSheet] = {}
        k = ref_key(ref)
        d = self._sheets.get(k)
        if d is None:
            for x in self._sheets.values():            # même objet déjà ouvert sous une autre clé (piste / identité)
                if x.ref["uids"] & ref["uids"]:
                    d = x
                    break
        if d is None:
            d = ObjectSheet(self.core, ref, self.playback, self, self)
            d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            d.destroyed.connect(lambda _=None, k=k: self._sheets.pop(k, None))
            self._sheets[k] = d
        d.show()
        d.raise_()
        d.activateWindow()

    def open_person(self, info: dict) -> None:
        """Fiche d'une personne depuis les listes (Temps réel, Personnes)."""
        if not info.get("uid"):
            return
        self.open_object({"cls": 0, "uid": info["uid"], "uids": {info["uid"]}, "gid": None,
                          "sid": info.get("source_id"), "label": info.get("label", ""), "source": info.get("source", "")})

    def open_vehicle(self, info: dict) -> None:
        """Fiche d'un véhicule depuis les listes (Temps réel, Véhicules) : même fiche qu'au clic dans la vidéo."""
        pid = info.get("passage_id")
        if not pid:
            return
        ref = self.core.ref_from_passage(pid)
        if ref is None:                              # passage pas encore écrit en base (il vient d'apparaître)
            ref = self.core.refresh_ref({"cls": 1, "uid": pid, "uids": {pid}, "gid": info.get("gid"),
                                         "sid": info.get("source_id"), "label": info.get("label", ""),
                                         "source": info.get("source", "")})
        self.open_object(ref)

    def close_sheets(self) -> None:
        for d in list(getattr(self, "_sheets", {}).values()):
            try:
                d.close()
            except RuntimeError:                       # fenêtre déjà détruite
                pass

    def purge_data(self, history: bool = True, watch: bool = True, replay: bool = True, files: bool = False) -> None:
        """Effacement des données (Paramètres → Données) : le cœur efface, l'interface vide ce qu'elle affiche."""
        self.close_sheets()                            # fiches ouvertes : elles montrent des données effacées
        if history:                                    # listes vidées AVANT : les véhicules présents y sont remis
            for f in (self.live.veh, self.live.pers, self.persons.feed, self.vehicles.feed):
                f.clear()
        self.core.purge(history=history, watch=watch, files=files)
        if replay:
            self.playback.clear()
        if history:
            QTimer.singleShot(1500, self.history.refresh)  # après le passage de la file d'écriture
            QTimer.singleShot(1500, self.events.reload)
            self.events.mark_read()
        if files:
            for v in self.grid.views:
                v.recording = False
                v.update()
            self.a_rec.setChecked(False)
        self.statusBar().showMessage("Données effacées", 6000)

    def show_objects(self) -> None:
        self.blocks["suivis"].reveal()

    def goto_source(self, sid: int) -> None:
        """Affiche la vue d'une source (agrandie si la mosaïque en contient plusieurs)."""
        v = self.grid.view_for(sid)
        if v is None:
            return
        self._select_sid(sid)
        if self.grid.capacity > 1 and self.grid.focus != v.index:
            self.grid.toggle_focus(v.index)
        self.raise_()
        self.activateWindow()

    def focus_search(self) -> None:
        self.blocks["historique"].reveal()
        self.history.focus_search()

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.menuBar().show()
            if self._pre_fs is not None:
                self.restoreState(self._pre_fs, ETAT_VERSION)
            self.a_full.setChecked(False)
        else:
            self._pre_fs = self.saveState(ETAT_VERSION)
            for b in self.blocks.values():
                b.hide()
            self.menuBar().hide()
            self.showFullScreen()
            self.a_full.setChecked(True)

    def _escape(self) -> None:
        if self.isFullScreen():
            self.toggle_fullscreen()
        elif self.grid.focus is not None:
            self.grid.toggle_focus(self.grid.focus)

    def _view_selected(self, i: int, focus: bool = False) -> None:
        if self.grid.capacity > 1 and i >= self.grid.capacity:
            return
        self.grid.select(i)
        if focus and self.grid.capacity > 1:
            self.grid.toggle_focus(i)
        sid = self.grid.views[i].sid
        self.playbar.set_sid(sid if sid in self.core.sources else None)
        self._update_infobar()
        if sid is not None and sid in self.core.sources:
            self.sources.select_sid(sid)
            self.a_pause.setChecked(self.core.sources[sid].paused)
            self.a_rec.setChecked(self.core.sources[sid].recorder is not None)

    def _select_sid(self, sid: int) -> None:
        self.playbar.set_sid(sid)
        QTimer.singleShot(0, self._update_infobar)
        v = self.grid.view_for(sid)
        if v is not None and v.index != self.grid.current:
            self.grid.current = v.index
            if self.grid.layout_n == 1:
                self.grid.apply()
            else:
                self.grid.select(v.index)

    # ================================================================= signaux du cœur
    def _apply_display_mode(self) -> None:
        """Minuterie d'affichage : arrêtée sans source ; ~30 i/s dans les modes fluides ; 5 fois/s en mode « images
        analysées » (elle ne sert alors qu'à dire au cœur quelles vues sont à l'écran et à quelle taille)."""
        if not self.core.sources:
            self.live_timer.stop()
            self.core.renderer.set_targets({})
            self.core.view_sizes = {}
            return
        if self.core.settings.display_mode == "analysee":
            self.live_timer.setInterval(200)
        else:
            self.live_timer.setInterval(max(8, int(1000 / max(5, self.core.settings.display_fps or 30))))
        if not self.live_timer.isActive():
            self.live_timer.start()

    def _video_shown(self) -> bool:
        return self.stack.currentWidget() is self.video_page

    def _on_frame(self, sid: int, img) -> None:
        if (self._frozen or self.core.settings.display_mode != "analysee" or not self._video_shown()
                or not self.playback.is_live(sid)):
            return
        v = self.grid.view_for(sid)
        if v is not None and v.isVisible():
            v.set_image(img)

    def _render_live(self) -> None:
        """Le dessin se fait dans les threads de rendu du cœur ; ici on indique seulement ce qui est visible (et à
        quelle taille) et on affiche les images déjà prêtes."""
        if self._frozen or not self._video_shown() or self.isMinimized():
            self.core.renderer.set_targets({})      # fenêtre réduite / page d'accueil : on ne dessine rien
            self.core.view_sizes = {}
            return
        cibles, vues = {}, []
        for v in self.grid.views:
            if v.sid is not None and v.isVisible() and self.playback.is_live(v.sid):
                cibles[v.sid] = v.render_target()   # taille à l'écran + partie zoomée (dessinée nette)
                vues.append(v)
        self.core.view_sizes = cibles                # mode « images analysées » : dessin à la taille de la vue
        if self.core.settings.display_mode == "analysee":
            self.core.renderer.set_targets({})
            return
        self.core.renderer.set_targets(cibles)
        for v in vues:
            img = self.core.renderer.take(v.sid)
            if img is not None:
                v.set_image(img)

    def set_global_pause(self, on: bool) -> None:
        """Gros bouton PAUSE : arrête l'analyse des modèles et fige la vidéo de toutes les sources."""
        self._frozen = on
        if on:
            self._paused_by_global = [sid for sid, rt in self.core.sources.items() if not rt.paused]
            for sid in self._paused_by_global:
                self.core.set_paused(sid, True)
            self.statusBar().showMessage("Pause générale : analyse et vidéo arrêtées (REPRENDRE pour relancer)")
        else:
            for sid in self._paused_by_global:
                if sid in self.core.sources:
                    self.core.set_paused(sid, False)
            self._paused_by_global = []
            self.statusBar().showMessage("Analyse et vidéo relancées", 4000)
        if self.playbar._global != on:
            self.playbar.set_global(on)
        for v in self.grid.views:
            if v.sid is not None:
                self._replay_badge(v.sid)

    def _on_replay_frame(self, sid: int, img) -> None:
        if self._frozen:
            return
        v = self.grid.view_for(sid)
        if v is not None and v.isVisible():
            v.set_image(img)

    def _replay_badge(self, sid: int) -> None:
        v = self.grid.view_for(sid)
        st = self.playback.state(sid)
        if v is None:
            return
        if self._frozen:
            v.replay = "⏸ PAUSE"
        elif st is None or st.live:
            v.replay = ""
            rt = self.core.sources.get(sid)
            if rt is not None:
                rt._render_sig = None              # retour au direct : forcer un nouveau rendu immédiat
            if st is not None and self.core.settings.display_mode == "analysee":
                last = getattr(self.core.sources.get(sid), "last_annotated", None)
                if last is not None:
                    v.set_image(last)
        else:
            v.replay = ("⏸ " if not st.playing else "⏪ ") + f"Relecture ×{self.playback.speed:g}"
        v.update()

    def _on_state(self, sid: int, state: str, msg: str) -> None:
        v = self.grid.view_for(sid)
        if v:
            v.set_state(state, msg)
        if state == "erreur":
            self.statusBar().showMessage(f"{self.core.sources[sid].spec.name if sid in self.core.sources else sid} : {msg}", 10000)

    def _on_sources_changed(self) -> None:
        noms = {sid: rt.spec.name for sid, rt in self.core.sources.items()}
        self.live.set_sources(noms)
        self.persons.set_sources(noms)
        self.vehicles.set_sources(noms)
        self.zones_tab.set_sources(noms)
        for v in self.grid.views:
            if v.sid is not None:
                if v.sid in noms:
                    v.title = noms[v.sid]
                    v.update()
                else:
                    v.assign(None)
        self._update_central()

    def _on_metrics(self, data: dict) -> None:
        srcs = data["sources"]
        self.sources.refresh(srcs)
        self.models_live.update_metrics(data)
        self.perf.update_metrics(data)
        self.live.update_metrics(data)
        self.persons.update_metrics(data)
        self.vehicles.update_metrics(data)
        self.zones_tab.update_metrics(data)
        self.models.update_metrics(data)
        for sid, m in srcs.items():
            v = self.grid.view_for(sid)
            if v:
                st = "pause" if m["pause"] else m["etat"]
                if st != v.state:
                    v.set_state(st, m.get("message", ""))
                if v.recording != m["enregistrement"]:
                    v.recording = m["enregistrement"]
                    v.update()
        self._last_metrics = data
        self._update_infobar()
        fa = sum(m["fps_analyse"] for m in srcs.values())
        fs = sum(m["fps_source"] for m in srcs.values())
        self.st_fps.setText(f"{fa:.1f} analysées/s sur {fs:.1f} reçues/s" if srcs else "aucune source")
        drop = max((m["drop"] for m in srcs.values()), default=0)
        self.st_drop.setText(f"éjectées {100 * drop:.0f} %" if srcs else "")
        g = data["gpu"]
        txt = f"GPU CUDA {g['gpu_util']:.0f} %" if "gpu_util" in g else ""
        if "cpu_util" in g:
            txt += (" · " if txt else "") + f"CPU {g['cpu_util']:.0f} %"
        if data.get("lot_moyen", 0) > 1.05:
            txt += f" · lot GPU {data['lot_moyen']:.1f} images"
        self.st_gpu.setText(txt)
        sid = self.current_sid()
        if sid is not None and sid in srcs:
            self.a_pause.setChecked(srcs[sid]["pause"])
            self.a_rec.setChecked(srcs[sid]["enregistrement"])

    def _update_infobar(self) -> None:
        data = self._last_metrics
        sid = self.current_sid()
        m = data["sources"].get(sid) if data and sid is not None else None
        rt = self.core.sources.get(sid) if sid is not None else None
        delay = getattr(rt, "display_delay", 0.0) if (rt and self.core.settings.display_mode == "synchro") else 0.0
        self.infobar.update_source(m, delay)

    def _on_event(self, e: dict) -> None:
        if not e.get("alerte"):
            return
        from .widgets import TYPES_EVT, describe_event, gravite
        popup = e.get("popup")
        if popup is None:                          # anciens événements : fenêtre à partir de « Attention »
            popup = gravite(e) >= 2
        if not popup:                              # réglé dans l'éditeur des alertes (ex. véhicule déjà vu : info)
            return
        self.statusBar().showMessage(f"{TYPES_EVT.get(e['type'], e['type'])} — {e.get('source_nom', '')} : "
                                     f"{describe_event(e)}", 8000)
        if getattr(self.core.settings, "popup_alerts", True):
            if self._popups is None:
                from .alert_popup import AlertPopups
                self._popups = AlertPopups(self, self.grid, self._open_event)
            self._popups.show(e, float(getattr(self.core.settings, "popup_s", 6.0) or 6.0))

    def _open_event(self, e: dict) -> None:
        """Clic sur une fenêtre d'alerte : bloc « Événements » ouvert sur cet événement."""
        self.blocks["evenements"].reveal()
        self.events.select_event(e)

    def _unread(self, n: int) -> None:
        self.blocks["evenements"].set_badge(n)
        self.st_evt.setText(f"Alertes : {n}")
        self.st_evt.setProperty("alert", bool(n))
        self.st_evt.style().unpolish(self.st_evt)
        self.st_evt.style().polish(self.st_evt)

    # ================================================================= disposition / fermeture
    def _restore(self) -> None:
        q = QSettings(*QS)
        g = q.value("geometry")
        s = q.value("etat_blocs")
        if isinstance(g, QByteArray):
            self.restoreGeometry(g)
        if isinstance(s, QByteArray):
            self.restoreState(s, ETAT_VERSION)

    def factory_reset(self) -> None:
        """Réinitialisation d'usine : tout arrêter, tout effacer (données, réglages, disposition), puis quitter."""
        import gc
        import logging as _logging

        from ..config import default_data_dir
        from ..utils.reset import wipe
        self._resetting = True
        self.statusBar().showMessage("Réinitialisation d'usine en cours…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        dossiers = [Path(self.core.data_dir), default_data_dir()]
        self.live_timer.stop()
        self.close_sheets()                        # fiches d'objets (minuteries, lecture d'extraits)
        self.playback.timer.stop()
        self.playback.clear()                      # mémoire de relecture (images des personnes et véhicules)
        self.core.watch.entries.clear()            # mise en relief : plus rien ne doit être réécrit sur le disque
        self.log.detach()
        try:
            self.core.shutdown()                   # arrête les sources, la Re-ID, l'écriture disque
        except Exception:
            LOG.exception("Arrêt avant réinitialisation")
        try:
            self.core.db.close_all()
        except Exception:
            LOG.exception("Fermeture de la base")
        q = QSettings(*QS)                          # disposition des blocs, taille de la fenêtre
        q.clear()
        q.sync()
        racine = _logging.getLogger()               # libère le fichier journal pour pouvoir le supprimer
        for h in list(racine.handlers):
            if isinstance(h, _logging.FileHandler):
                h.close()
                racine.removeHandler(h)
        gc.collect()
        erreurs = wipe(dossiers)
        QApplication.restoreOverrideCursor()
        if erreurs:
            QMessageBox.warning(self, "Réinitialisation d'usine",
                                "La réinitialisation est faite, mais ces éléments n'ont pas pu être supprimés "
                                "(fichiers encore ouverts ?) :\n\n" + "\n".join(erreurs[:12]))
        self.close()
        QApplication.quit()

    def closeEvent(self, e) -> None:
        if self._resetting:                        # rien à enregistrer : tout vient d'être effacé
            e.accept()
            return
        if self.core.sources and QMessageBox.question(
                self, "Quitter", f"{len(self.core.sources)} source(s) en cours. Quitter quand même ?") != QMessageBox.StandardButton.Yes:
            e.ignore()
            return
        if self.isFullScreen():
            self.toggle_fullscreen()
        q = QSettings(*QS)
        q.setValue("geometry", self.saveGeometry())
        q.setValue("etat_blocs", self.saveState(ETAT_VERSION))
        self.statusBar().showMessage("Arrêt en cours (enregistrement des derniers passages)…")
        QApplication.processEvents()
        self.live_timer.stop()
        self.log.detach()
        try:
            self.core.settings.save()
            self.core.shutdown()
        except Exception:
            LOG.exception("Erreur à l'arrêt")
        e.accept()

