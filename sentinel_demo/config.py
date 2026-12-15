"""Paramètres de l'application (sauvegardés en JSON)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


from .utils.distant import racine_defaut

# Tout le logiciel vit dans un seul dossier, à la racine du disque : C:\SentinelVision
#   application\<version>\   le logiciel (installé et mis à jour par le lanceur SentinelVision.exe)
#   paquets\               paquets de modèles téléchargés (zip) et décompressés, vidéos de démo
#   donnees\               historique, photos, réglages, journaux (effacés par la réinitialisation d'usine)
RACINE = racine_defaut()


def default_data_dir() -> Path:
    return RACINE / "donnees"


def packs_dir() -> Path:
    return RACINE / "paquets"


SETTINGS_FILE = default_data_dir() / "settings.json"


def _reprendre_anciens_reglages() -> None:
    """Premier lancement dans C:\\SentinelVision : on reprend les réglages de l'ancien dossier (%LOCALAPPDATA%)."""
    ancien = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "SentinelDemo" / "settings.json"
    if SETTINGS_FILE.exists() or not ancien.is_file():
        return
    try:
        data = json.loads(ancien.read_text(encoding="utf-8"))
        for k in ("pack_path", "data_dir"):        # anciens chemins : le nouveau dossier les remplace
            data.pop(k, None)
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError):
        pass


_reprendre_anciens_reglages()


@dataclass
class Settings:
    # --- paquet / données
    pack_path: str = ""
    data_dir: str = ""
    serveur_url: str = ""             # serveur de fichiers (vide = https://sentinnel.corextension.fr)
    telechargement_auto: bool = True # télécharger au démarrage le dernier paquet publié sur le serveur
    # --- modèle
    detector_run: str = ""            # vide = détecteur par défaut du paquet
    imgsz: int = 0                    # 0 = résolution du modèle
    device: str = "auto"              # détection : auto / cuda:0 / cuda:1… / cpu / mps
    fp16: bool = True
    conf_personne: float = -1.0       # -1 = seuil du paquet
    conf_vehicule: float = -1.0
    iou: float = 0.7
    max_det: int = 1000
    detect_personnes: bool = True
    detect_vehicules: bool = True
    shared_model: bool = True         # un seul modèle pour toutes les sources
    per_source_models: bool = False   # mode « un modèle par caméra » : chaque source peut avoir son propre détecteur
    source_detectors: dict = field(default_factory=dict)   # adresse de la source -> run du détecteur (vide = général)
    # --- matériel et performances
    reid_device: str = "auto"         # ré-identification : auto (= appareil de la détection) / cpu / cuda:N
    cpu_threads: int = 0              # threads de calcul PyTorch sur processeur (0 = automatique)
    batch_max: int = 8                # images de sources différentes regroupées en un seul passage GPU (1 = non)
    pipeline_overlap: bool = True     # détection de l'image suivante pendant le suivi de l'image courante
    cudnn_benchmark: bool = True      # cuDNN choisit l'algorithme le plus rapide pour la taille d'image utilisée
    display_fps: int = 30             # rafraîchissement de l'affichage des vidéos
    render_threads: int = 2           # threads qui dessinent les vidéos (hors de l'interface)
    max_frame_width: int = 1920       # images plus larges réduites dès la capture (0 = jamais) : moins de calcul partout
    hw_decode: bool = False           # décodage vidéo par la carte graphique (FFmpeg / OpenCV), si disponible
    direct_inference: bool = True     # inférence sans la surcouche Ultralytics (vérifiée contre elle au démarrage)
    replay_fps: int = 15              # images/s gardées pour la relecture et les extraits (0 = toutes)
    profile: str = ""                 # dernier profil choisi au démarrage (rapide / equilibre / precis / maximal / perso)
    # --- tracker
    tracker: str = "retenu"
    track_buffer_s: float = -1.0      # durée pendant laquelle une piste perdue peut être retrouvée (s) ;
                                      # -1 = valeur réglée au notebook 04 (track_buffer du paquet, en images à 30 i/s)
    gmc: bool = False                 # compensation du mouvement de caméra (inutile pour une caméra fixe)
    min_track_frames: int = 5         # images avant qu'un objet soit confirmé
    # --- Re-ID
    reid_enabled: bool = True
    reid_threshold: float = -1.0      # -1 = seuil du paquet
    reid_crops: int = 5
    reid_min_crop: int = 40
    reid_retention_h: float = 24.0
    reid_cross_source: bool = True
    reid_persons: bool = True         # Re-ID des personnes (si le paquet contient le modèle du notebook 05b)
    # --- sources
    timeout_s: float = 10.0
    reconnect: bool = True
    file_realtime: bool = True
    file_loop: bool = True
    max_fps_analyse: float = 0.0      # 0 = sans limite
    # --- affichage
    timeshift_s: float = 300.0        # retour arrière : secondes d'images analysées gardées en mémoire (0 = non)
    display_mode: str = "synchro"     # "synchro" (fluide, léger retard, boîtes interpolées), "fluide" (direct,
    #                                   boîtes projetées) ou "analysee" (seulement les images analysées)
    show_boxes: bool = True
    show_ids: bool = True
    show_conf: bool = False
    show_trails: bool = False         # trajectoires derrière les objets (masquées par défaut)
    labels_persons: bool = True       # texte (n°, infos) au-dessus des boîtes de personnes
    show_colors: bool = False         # couleur (blanc, gris…) dans le texte des véhicules
    labels_vehicles: bool = True      # texte (n°, couleur, déjà vu) au-dessus des boîtes de véhicules
    show_zones: bool = True
    show_hud: bool = True
    trail_s: float = 3.0
    thickness: int = 2
    min_info_px: int = 40             # objet plus petit à l'écran (plus grand côté, px) : contour seul, sans texte ni
                                      # trajectoire ; en zoomant il grossit et retrouve son affichage (0 = jamais)
    theme: str = "sombre"
    # --- stockage / confidentialité
    retention_days: int = 7
    store_images: bool = True
    keep_person_photos: bool = True         # vignettes des personnes
    blur_persons: bool = False
    # --- enregistrement / alertes
    record_split_min: int = 10
    snapshot_on_event: bool = True
    sound_alerts: bool = True
    popup_alerts: bool = True                # fenêtre d'alerte quelques secondes sur la vidéo
    popup_s: float = 6.0
    stationary_s: float = 60.0
    loiter_s: float = 30.0
    crowd_n: int = 10
    # --- interface
    recent_urls: list = field(default_factory=list)
    layout: str = "1x1"                 # mosaïque : lignes x colonnes (1x1 à 4x4)
    ask_at_startup: bool = True         # choix de démarrage (GPU / CPU, profil…) dans l'écran de chargement
    config_version: int = 7             # migrations des anciens fichiers de paramètres

    def resolved_data_dir(self) -> Path:
        d = Path(self.data_dir) if self.data_dir else default_data_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d

    def copy(self) -> "Settings":
        return Settings(**json.loads(json.dumps(asdict(self))))

    def add_recent_url(self, url: str) -> None:
        if url in self.recent_urls:
            self.recent_urls.remove(url)
        self.recent_urls.insert(0, url)
        del self.recent_urls[15:]

    @classmethod
    def load(cls, path: Path = SETTINGS_FILE) -> "Settings":
        s = cls()
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            noms = {f.name for f in fields(cls)}
            for k, v in data.items():
                if k in noms:
                    setattr(s, k, v)
            ver = int(data.get("config_version", 1))
            if ver < 2:                    # v2 : vignettes des personnes activées par défaut
                s.keep_person_photos = True
            if ver < 3 and s.device == "cpu":   # v3 : l'ancien démarrage imposait le CPU ; le choix se fait au lancement
                s.device, s.fp16 = "auto", True
            if ver < 4:                    # v4 : plus de flou des personnes par défaut (vidéos déjà anonymisées)
                s.blur_persons = False
            if isinstance(s.layout, int):  # anciennes valeurs 1 / 4
                s.layout = "2x2" if s.layout == 4 else "1x1"
            if ver < 5:                    # v5 : le choix de démarrage montre les nouveaux réglages de matériel
                s.ask_at_startup = True
            if ver < 6:                    # v6 : trajectoires masquées par défaut
                s.show_trails = False
            if ver < 7 and s.track_buffer_s == 2.0:   # v7 : mémoire des pistes réglée au notebook 04 par défaut
                s.track_buffer_s = -1.0
            s.config_version = 7
        except (OSError, ValueError):
            pass
        return s

    def save(self, path: Path = SETTINGS_FILE) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")

    def reset_defaults(self) -> None:
        garder = {"pack_path": self.pack_path, "data_dir": self.data_dir, "recent_urls": list(self.recent_urls),
                  "serveur_url": self.serveur_url}
        for f in fields(self):
            setattr(self, f.name, getattr(Settings(), f.name))
        for k, v in garder.items():
            setattr(self, k, v)


# Paramètres dont la modification impose de recharger le détecteur / les trackers
RELOAD_DETECTOR = {"detector_run", "imgsz", "device", "fp16", "iou", "max_det", "shared_model", "direct_inference"}
# Paramètres dont la modification impose de recharger la Re-ID
RELOAD_REID = {"device", "reid_device"}
RESET_TRACKERS = {"tracker", "gmc", "detector_run"}
# Paramètres du mode « un modèle par caméra » : seules les sources concernées changent de détecteur
RELOAD_SOURCE_MODELS = {"per_source_models", "source_detectors"}
