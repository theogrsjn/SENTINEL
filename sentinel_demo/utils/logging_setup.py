"""Journalisation : fichier tournant + diffusion vers l'onglet Journal de l'interface."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG = logging.getLogger("sentinel")
FORMAT = "%(asctime)s  %(levelname)-7s  %(name)s : %(message)s"


def setup_logging(data_dir: Path, level: int = logging.INFO) -> Path:
    logs = data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    fichier = logs / "sentinel.log"
    racine = logging.getLogger()
    racine.setLevel(logging.DEBUG)
    if not any(isinstance(h, RotatingFileHandler) for h in racine.handlers):
        fh = RotatingFileHandler(fichier, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter(FORMAT))
        fh.setLevel(logging.DEBUG)
        racine.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter(FORMAT))
        sh.setLevel(level)
        racine.addHandler(sh)
    for bruyant in ("ultralytics", "PIL", "matplotlib", "urllib3"):
        logging.getLogger(bruyant).setLevel(logging.WARNING)
    return fichier
