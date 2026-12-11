"""Lancement : python -m sentinel_demo [--pack CHEMIN] [--url ADRESSE] [--data DOSSIER] [--reset]"""
import argparse
import sys


def main() -> int:
    ap = argparse.ArgumentParser(prog="sentinel_demo", description="Sentinel Vision — démo de vidéosurveillance intelligente")
    ap.add_argument("--pack", help="paquet de modèles (zip ou dossier contenant manifest.json)")
    ap.add_argument("--url", help="source à lancer au démarrage (flux, fichier vidéo ou n° de webcam)")
    ap.add_argument("--data", help="dossier des données (base, photos, journaux)")
    ap.add_argument("--reset", action="store_true", help="revenir aux paramètres par défaut")
    a = ap.parse_args()
    from sentinel_demo.app import run
    return run(a.pack, a.data, a.url, a.reset)


if __name__ == "__main__":
    sys.exit(main())
