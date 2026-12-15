"""Démarrage : thème, recherche du paquet de modèles, écran de chargement (modèles, puis choix de démarrage :
GPU / CPU, profil, affichage, disposition), fenêtre principale."""
from __future__ import annotations

import logging
import os
import sys
import threading
import traceback
from pathlib import Path

# sans console (pythonw, exe) : sys.stdout / sys.stderr valent None et le moindre print planterait
for _nom in ("stdout", "stderr"):
    if getattr(sys, _nom) is None:
        setattr(sys, _nom, open(os.devnull, "w", encoding="utf-8"))

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|max_delay;500000")
# Ultralytics : pas de test de connexion (requêtes DNS) à l'import, pas de statistiques d'usage envoyées pendant
# l'analyse, pas d'installation automatique de paquets : démarrage plus rapide, fonctionne hors ligne.
os.environ.setdefault("YOLO_OFFLINE", "True")
os.environ.setdefault("YOLO_AUTOINSTALL", "False")
os.environ.setdefault("YOLO_VERBOSE", "False")
# même numérotation des cartes graphiques pour PyTorch (cuda:N) et pour les mesures NVML
os.environ.setdefault("CUDA_DEVICE_ORDER", "PCI_BUS_ID")
os.environ.setdefault("CUDA_MODULE_LOADING", "LAZY")

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from . import APP_NAME, __version__
from .config import RACINE, Settings, default_data_dir, packs_dir
from .pack import PackError, find_pack, open_pack
from .ui.splash import SplashScreen
from .ui.style import stylesheet
from .utils.logging_setup import setup_logging

LOG = logging.getLogger("sentinel.app")


def _precharger() -> threading.Thread:
    """Importe torch / ultralytics / cv2 (plusieurs secondes) pendant que Qt, le paquet et l'écran de chargement
    s'initialisent."""
    def imp():
        try:
            import cv2  # noqa: F401
            import torch  # noqa: F401
            import ultralytics  # noqa: F401
            torch.cuda.is_available()                  # initialise le pilote CUDA au passage
        except Exception:                              # noqa: BLE001 - l'erreur réapparaîtra (et sera affichée) plus loin
            pass
    t = threading.Thread(target=imp, name="prechargement", daemon=True)
    t.start()
    return t


def _icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#1f6feb"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 14, 14)
    p.setBrush(QColor("white"))
    p.drawEllipse(16, 22, 32, 20)
    p.setBrush(QColor("#1f6feb"))
    p.drawEllipse(26, 26, 12, 12)
    p.end()
    return QIcon(pm)


# exe : dossier de SentinelVision.exe ; sources : dossier sentinel_demo (un paquet posé là reste utilisable)
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def _paquet_du_serveur(settings: Settings) -> str:
    """Dernier paquet publié sur le serveur de fichiers : téléchargé s'il n'est pas déjà dans C:\\SentinelVision\\paquets.
    Renvoie son chemin local, ou "" (serveur injoignable, téléchargement refusé ou en échec : on continue hors ligne)."""
    from .utils.distant import lire_index, serveur, url_de
    if not settings.telechargement_auto:
        return ""
    base = serveur(settings.serveur_url)
    index = lire_index(base)
    info = (index or {}).get("paquet") or {}
    if not info.get("fichier"):
        LOG.info("Serveur de fichiers %s : %s", base, "injoignable" if index is None else "aucun paquet publié")
        return ""
    nom = info.get("nom") or Path(info["fichier"]).stem
    deja = packs_dir() / nom
    sha = str(info.get("sha256") or "")
    marque = packs_dir() / f"{nom}.sha256"            # empreinte du zip dont vient le dossier décompressé
    zip_local = packs_dir() / f"{nom}.zip"
    if (deja / ".complet").exists():
        recu = marque.read_text(encoding="utf-8").strip() if marque.is_file() else ""
        if not sha or recu == sha:
            return str(deja)
        # même nom mais contenu publié différent (paquet refait le même jour) : retéléchargé et redécompressé
        LOG.info("Paquet %s republié (empreinte différente) : mise à jour", nom)
        (deja / ".complet").unlink(missing_ok=True)
        zip_local.unlink(missing_ok=True)
    if not zip_local.is_file():
        from .ui.telechargement import telecharger_fichiers
        ok, err = telecharger_fichiers(None, f"Paquet de modèles {nom} (serveur {base})",
                                       [{"url": url_de(base, info["fichier"]), "dest": zip_local, "nom": f"{nom}.zip",
                                         "sha256": info.get("sha256", ""), "taille": info.get("taille", 0)}])
        if not ok:
            LOG.warning("Téléchargement du paquet impossible : %s", err)
            if not find_pack(packs_dir(), APP_DIR):
                QMessageBox.warning(None, APP_NAME, f"Téléchargement du paquet de modèles impossible :\n{err}")
            return ""
    if sha:
        try:
            marque.write_text(sha, encoding="utf-8")
        except OSError:
            pass
    return str(zip_local)


def _choose_pack(settings: Settings, forced: str | None):
    """Ordre : --pack, puis le dernier paquet du serveur de fichiers (téléchargé au besoin), puis le plus récent
    paquet local (C:\\SentinelVision\\paquets, dossier du logiciel), puis le dernier choisi à la main."""
    chemin = forced or _paquet_du_serveur(settings)
    if not chemin:
        trouve = find_pack(packs_dir(), APP_DIR)
        chemin = str(trouve) if trouve else ""
    if not chemin and settings.pack_path and Path(settings.pack_path).exists():
        chemin = settings.pack_path
    while True:
        if not chemin:
            QMessageBox.information(None, APP_NAME,
                                    "Aucun paquet de modèles : serveur de fichiers injoignable et rien dans\n"
                                    f"{packs_dir()}\n\n"
                                    "Sélectionnez le fichier sentinel_demo_pack_….zip produit par le notebook Colab 07.")
            chemin, _ = QFileDialog.getOpenFileName(None, "Paquet de modèles", str(packs_dir()),
                                                    "Paquet Sentinel (*.zip manifest.json);;Tous (*)")
            if not chemin:
                return None
            if Path(chemin).name == "manifest.json":
                chemin = str(Path(chemin).parent)
        try:
            pack = open_pack(chemin, packs_dir())
            settings.pack_path = chemin
            p = Path(chemin)
            if p.suffix.lower() == ".zip" and p.parent == packs_dir():
                p.unlink(missing_ok=True)          # décompressé : le zip téléchargé ne sert plus (place disque)
                settings.pack_path = str(pack.root)
            return pack
        except PackError as e:
            QMessageBox.warning(None, APP_NAME, f"Paquet inutilisable :\n{e}")
            chemin = ""


def _conseil(e: Exception) -> str:
    """Piste de solution pour les erreurs de démarrage les plus courantes."""
    txt = str(e).lower()
    if isinstance(e, ModuleNotFoundError):
        mod = (getattr(e, "name", "") or "").split(".")[0]
        paquet = {"yaml": "pyyaml", "cv2": "opencv-python", "PySide6": "PySide6"}.get(mod, mod)
        return f"\n\nModule manquant : installez-le avec « pip install {paquet} »."
    if "out of memory" in txt:
        return "\n\nMémoire graphique insuffisante : choisissez le modèle léger ou une résolution plus faible."
    if "cuda" in txt and ("not available" in txt or "no kernel" in txt or "driver" in txt):
        return "\n\nProblème de carte graphique : relancez avec l'appareil « Processeur (CPU) » (Paramètres → Modèle)."
    if "unexpected keyword" in txt or "has no attribute" in txt:
        return "\n\nVersion d'une bibliothèque incompatible : installez la version d'Ultralytics indiquée par le paquet."
    return ""


def _excepthook(t, v, tb):
    LOG.critical("Erreur non gérée :\n%s", "".join(traceback.format_exception(t, v, tb)))
    try:
        QMessageBox.critical(None, APP_NAME, f"Erreur inattendue :\n{v}\n\nDétails dans le journal.")
    except Exception:
        pass


def run(pack_path: str | None = None, data_dir: str | None = None, url: str | None = None, reset: bool = False) -> int:
    prechargement = _precharger()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("SentinelVision")
    app.setWindowIcon(_icon())
    settings = Settings.load()
    if reset:
        settings.reset_defaults()
    if data_dir:
        settings.data_dir = data_dir
    ddir = settings.resolved_data_dir() if settings.data_dir else default_data_dir()
    ddir.mkdir(parents=True, exist_ok=True)
    log_file = setup_logging(ddir)
    sys.excepthook = _excepthook
    LOG.info("%s %s — données : %s", APP_NAME, __version__, ddir)
    app.setStyle("Fusion")
    app.setStyleSheet(stylesheet(settings.theme))

    LOG.info("Dossier du logiciel : %s", RACINE)
    pack = _choose_pack(settings, pack_path)
    if pack is None:
        return 1
    LOG.info("Paquet %s : %s", pack.version, pack.root)
    settings.save()

    splash = SplashScreen(settings.theme, __version__)
    splash.show()
    progress = splash.set_progress

    core = None
    try:                                   # toute erreur de démarrage s'affiche dans l'écran de chargement
        progress("Chargement des modules…", 2)
        splash.work(prechargement.join, 8)

        def modules():
            from . import core as _c  # noqa: F401
            from .ui import main_window as _m  # noqa: F401
        splash.work(modules, 9)
        from .core import SentinelCore
        from .ui.main_window import MainWindow
        from .utils.gpu import gpu_status, list_devices
        progress("Détection des cartes graphiques…", 9)
        gpu_ok, gpu_desc, gpu_hint = splash.work(gpu_status, 11)
        devices = splash.work(list_devices, 12)
        if not gpu_ok:                     # plus de fenêtre d'alerte : l'explication est dans les choix de démarrage
            settings.device, settings.fp16 = "cpu", False
        elif settings.device.startswith("cuda") and settings.device not in {d["id"] for d in devices}:
            settings.device = "auto"       # carte retirée depuis le dernier lancement
        LOG.info("Appareils : %s", " | ".join(f"{d['id']} {d['name']}" for d in devices))
        if not gpu_ok:
            LOG.info("GPU : %s", gpu_hint)
        core = SentinelCore(settings, pack, ddir)
        core.prepare(progress, splash.work)

        disposition, choisi = "derniere", False
        if settings.ask_at_startup:
            avert = list(core.pack_problems) + ([core.pack_warning] if core.pack_warning else [])
            choix = splash.ask_options(core, devices, gpu_hint, avert)
            if choix is None:              # « Quitter »
                splash.close()
                core.shutdown()
                return 0
            choisi = True
            disposition = choix.pop("layout", "derniere")
            new = settings.copy()
            for k, v in choix.items():
                setattr(new, k, v)
            if new.detector_run == pack.detector("").run:
                new.detector_run = ""      # garder « détecteur par défaut du paquet »
            for k in choix:                # appliqués AVANT le chargement : le détecteur n'est chargé qu'une fois
                setattr(settings, k, getattr(new, k))
            settings.save()
            core.det_info = pack.detector(settings.detector_run)
            core.gallery.threshold = core.reid_threshold
            core.renderer.set_threads(settings.render_threads)
            splash.resume_progress("Chargement des modèles…", 25)
        core.load_models(progress, splash.work)
        progress("Ouverture de la fenêtre…", 98)
        win = MainWindow(core, log_file, layout=disposition, pack_warned=choisi)
    except Exception as e:
        LOG.exception("Démarrage impossible")
        splash.show_error(f"{type(e).__name__} : {e}{_conseil(e)}", traceback.format_exc(), log_file)
        if core is not None:
            try:
                core.shutdown()
            except Exception:
                LOG.exception("Arrêt après erreur")
        return 2
    win.show()
    splash.finish(win)
    if url:
        QTimer.singleShot(300, lambda: win.start_url(url))
    return app.exec()
