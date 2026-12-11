"""Fenêtre de téléchargement (paquet de modèles, vidéos de démo) depuis le serveur de fichiers Sentinel.
Le téléchargement tourne dans un fil à part ; la fenêtre affiche l'avancement et permet d'annuler."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QProgressDialog

from ..utils.distant import TelechargementAnnule, telecharger


def _mo(n: float) -> str:
    return f"{n / 1e9:.2f} Go" if n >= 1e9 else f"{n / 1e6:.0f} Mo"


def telecharger_fichiers(parent, titre: str, taches: list[dict]) -> tuple[bool, str]:
    """taches : [{"url", "dest", "sha256", "taille", "nom"}]. Renvoie (réussi, message d'erreur)."""
    if not taches:
        return True, ""
    total = sum(int(t.get("taille") or 0) for t in taches)
    etat = {"fait_avant": 0, "fait": 0, "courant": "", "fin": False, "erreur": "", "annule": False}

    def travail():
        try:
            for t in taches:
                etat["courant"] = t.get("nom") or Path(t["dest"]).name
                if Path(t["dest"]).is_file():
                    etat["fait_avant"] += int(t.get("taille") or 0)
                    continue

                def prog(fait, _tot):
                    etat["fait"] = etat["fait_avant"] + fait
                telecharger(t["url"], Path(t["dest"]), t.get("sha256", ""), int(t.get("taille") or 0), prog,
                            lambda: etat["annule"])
                etat["fait_avant"] += int(t.get("taille") or 0) or Path(t["dest"]).stat().st_size
                etat["fait"] = etat["fait_avant"]
        except TelechargementAnnule:
            etat["erreur"] = "Téléchargement annulé."
        except Exception as e:                      # noqa: BLE001 - affiché à l'utilisateur
            etat["erreur"] = f"{type(e).__name__} : {e}"
        finally:
            etat["fin"] = True

    dlg = QProgressDialog(titre, "Annuler", 0, 1000, parent)
    dlg.setWindowTitle("Téléchargement")
    dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
    dlg.setMinimumDuration(0)
    dlg.setMinimumWidth(460)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.canceled.connect(lambda: etat.__setitem__("annule", True))
    debut = time.monotonic()
    boucle = QEventLoop()

    def maj():
        fait = etat["fait"]
        vitesse = fait / max(time.monotonic() - debut, 0.5)
        txt = f"{titre}\n{etat['courant']}\n{_mo(fait)}"
        if total:
            dlg.setValue(int(1000 * min(fait / total, 1)))
            txt += f" sur {_mo(total)}"
            if vitesse > 0 and fait < total:
                reste = (total - fait) / vitesse
                txt += f" · {_mo(vitesse)}/s · encore {int(reste // 60)} min {int(reste % 60):02d} s"
        dlg.setLabelText(txt)
        if etat["fin"]:
            minuterie.stop()
            boucle.quit()

    minuterie = QTimer()
    minuterie.timeout.connect(maj)
    minuterie.start(200)
    threading.Thread(target=travail, name="telechargement", daemon=True).start()
    dlg.show()
    boucle.exec()
    dlg.close()
    return not etat["erreur"], etat["erreur"]
