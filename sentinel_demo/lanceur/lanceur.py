"""Lanceur Sentinel Vision : le SEUL exe à distribuer (quelques Mo).

Au lancement :
  1. crée C:\\SentinelVision (application\\, paquets\\, donnees\\, telechargements\\) ;
  2. lit l'index du serveur de fichiers (https://sentinnel.corextension.fr/index.json, image Docker de serveur_fichiers/) ;
  3. télécharge et installe l'application si elle manque ou si une version plus récente est publiée
     (C:\\SentinelVision\\application\\<version>\\SentinelVision.exe) ;
  4. démarre l'application, qui télécharge à son tour le paquet de modèles puis les vidéos de démo à la demande.
Sans réseau, la dernière version installée démarre directement.

Le lanceur se met lui-même à jour : si l'index annonce un lanceur plus récent (clé « lanceur », écrite par
serveur_fichiers/publier.py à partir de VERSION_LANCEUR), il le télécharge à côté de lui, prend sa place (un exe en
cours d'exécution peut être renommé sous Windows) et le relance. Plus besoin de redistribuer l'exe.

Options (transmises à l'application) : --pack, --url, --data, --reset ; variables SENTINEL_SERVEUR, SENTINEL_RACINE."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

from sentinel_demo.utils.distant import (TelechargementAnnule, lire_index, racine_defaut, serveur, telecharger,
                                         url_de)

TITRE = "Sentinel Vision"
NOM_EXE = "SentinelVision.exe"
VERSION_LANCEUR = "2"      # à augmenter à chaque modification du lanceur (lue par serveur_fichiers/publier.py)
ENV_DEJA_MAJ = "SENTINEL_LANCEUR_MAJ"     # posée sur le lanceur relancé après mise à jour : pas de 2e tentative


def _cle_version(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in v.replace("-", ".").split("."))


def versions_installees(dossier: Path) -> list[str]:
    if not dossier.is_dir():
        return []
    vs = [p.name for p in dossier.iterdir() if (p / ".complet").exists() and (p / NOM_EXE).is_file()]
    return sorted(vs, key=_cle_version)


# couleurs du thème sombre du logiciel (ui/style.py) : même apparence que l'écran de chargement
P = {"bg": "#12151a", "panel2": "#20252e", "border": "#2b313c", "text": "#e6edf3", "muted": "#8b949e",
     "accent": "#2f81f7", "accent2": "#1f6feb", "err": "#f85149"}
CLE = "#010203"                     # couleur rendue transparente : coins arrondis de la carte


def _mo(n: float) -> str:
    return f"{n / 1e9:.2f} Go" if n >= 1e9 else f"{n / 1e6:.0f} Mo"


def _melange(c1: str, c2: str, t: float) -> str:
    a = [int(c1[k:k + 2], 16) for k in (1, 3, 5)]
    b = [int(c2[k:k + 2], 16) for k in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


class Fenetre:
    """Carte centrée à l'écran, sans bordure, dessinée comme l'écran de chargement du logiciel (ui/splash.py) :
    logo, titre, barre arrondie qui se remplit en douceur avec un reflet qui glisse, étape et pourcentage.
    Le fil de téléchargement ne touche jamais tkinter : il écrit dans self.etat, l'animation le relit."""
    W, H, R = 600, 300, 18
    BAR_Y = 196

    def __init__(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.title(TITRE)
        self.root.overrideredirect(True)                  # pas de barre de titre
        self.root.attributes("-topmost", True)
        self.root.configure(bg=CLE)
        try:
            self.root.attributes("-transparentcolor", CLE)
        except tk.TclError:
            pass
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{self.W}x{self.H}+{(sw - self.W) // 2}+{(sh - self.H) // 2}")
        self.c = tk.Canvas(self.root, width=self.W, height=self.H, bg=CLE, highlightthickness=0, bd=0)
        self.c.pack()
        self.annule = False
        self.etat = {"msg": "Connexion au serveur…", "detail": "", "pct": None, "erreur": "", "fin": False,
                     "fermer": None}
        self._shown = 0.0
        self._phase = 0.0
        self._ferme_prevu = False
        self.root.bind("<Escape>", lambda _e: self._annuler())
        self.c.bind("<ButtonPress-1>", self._debut_glisser)
        self.c.bind("<B1-Motion>", self._glisser)
        self._dessiner_fond()
        self._tick()

    # ------------------------------------------------------------------ dessin
    def _rrect(self, x0, y0, x1, y1, r, **kw):
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
               x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return self.c.create_polygon(pts, smooth=True, splinesteps=24, **kw)

    def _dessiner_fond(self):
        c, W, H = self.c, self.W, self.H
        self._carte = self._rrect(1, 1, W - 2, H - 2, self.R, fill=P["bg"], outline=P["border"], width=1)
        x0, ly = 48, 52
        # logo du logiciel (dégradé approché : coin bas-droit plus foncé)
        self._rrect(x0, ly, x0 + 52, ly + 52, 13, fill=P["accent"], outline="")
        self._rrect(x0 + 26, ly + 26, x0 + 52, ly + 52, 13, fill=P["accent2"], outline="")
        c.create_rectangle(x0 + 26, ly + 26, x0 + 40, ly + 52, fill=P["accent2"], outline="")
        c.create_rectangle(x0 + 26, ly + 26, x0 + 52, ly + 40, fill=P["accent2"], outline="")
        c.create_oval(x0 + 11, ly + 16, x0 + 41, ly + 36, fill="white", outline="")
        c.create_oval(x0 + 20.5, ly + 20.5, x0 + 31.5, ly + 31.5, fill=P["accent2"], outline="")
        tx = x0 + 52 + 18
        c.create_text(tx, ly + 14, text="Sentinel Vision", anchor="w", fill=P["text"], font=("Segoe UI", 24, "bold"))
        c.create_text(tx, ly + 45, text="Démo de vidéosurveillance intelligente · installation", anchor="w",
                      fill=P["muted"], font=("Segoe UI", 10))
        # barre
        bx0, bx1, by = 48, W - 48, self.BAR_Y
        self._rrect(bx0, by, bx1, by + 10, 5, fill=P["panel2"], outline="")
        self._barre = None
        self._reflet = None
        self._t_msg = c.create_text(W / 2, by + 32, text="", fill=P["text"], font=("Segoe UI", 10, "bold"))
        self._t_det = c.create_text(W / 2, by + 54, text="", fill=P["muted"], font=("Segoe UI", 9))
        self._t_pied = c.create_text(W / 2, H - 24, text="ECE Paris · ING4 · Échap pour annuler",
                                     fill=P["muted"], font=("Segoe UI", 8))
        self._bouton = None

    def _tick(self):
        e = self.etat
        c, W = self.c, self.W
        bx0, bx1, by = 48, W - 48, self.BAR_Y
        bw = bx1 - bx0
        err = bool(e["erreur"])
        cible = 100.0 if e["fin"] else (e["pct"] if e["pct"] is not None else self._shown)
        self._shown += (cible - self._shown) * 0.12              # la barre glisse vers la valeur annoncée
        self._phase = (self._phase + 0.012) % 1.6
        if self._barre is not None:
            c.delete(self._barre)
        if self._reflet is not None:
            c.delete(self._reflet)
            self._reflet = None
        frac = max(0.0, min(1.0, self._shown / 100.0))
        if err:
            frac = max(frac, 0.02)
        largeur = max(10, bw * frac)
        self._barre = self._rrect(bx0, by, bx0 + largeur, by + 10, 5, outline="",
                                  fill=P["err"] if err else _melange(P["accent2"], P["accent"], frac))
        if not err and not e["fin"]:
            # reflet qui glisse : sur toute la largeur quand l'avancement est inconnu (connexion, installation)
            zone = bw if e["pct"] is None else largeur
            cx = bx0 + (self._phase - 0.3) * zone
            if bx0 + 6 < cx < bx0 + zone - 6:
                self._reflet = self._rrect(max(bx0, cx - 40), by + 1, min(bx0 + zone, cx + 40), by + 9, 4,
                                           outline="", fill=_melange(P["accent"], "#ffffff", 0.35))
        pct = "" if e["pct"] is None or err else f"   {self._shown:.0f} %"
        c.itemconfigure(self._t_msg, text=(e["erreur"].splitlines()[0] if err else e["msg"]) + pct,
                        fill=P["err"] if err else P["text"])
        c.itemconfigure(self._t_det, text="\n".join(e["erreur"].splitlines()[1:]).strip() if err else e["detail"])
        if err:
            c.itemconfigure(self._carte, outline=P["err"])
            c.itemconfigure(self._t_det, width=W - 96)
            if self._bouton is None:
                self._afficher_fermer()
        if e.get("fermer") is not None and not self._ferme_prevu:
            self._ferme_prevu = True
            self.root.after(e["fermer"], self.root.destroy)
        self.root.after(16, self._tick)

    def _afficher_fermer(self):
        c, W, H = self.c, self.W, self.H
        c.itemconfigure(self._t_pied, text="")
        x1, y1 = W - 48, H - 22
        fond = self._rrect(x1 - 96, y1 - 30, x1, y1, 7, fill=P["err"], outline="")
        txt = c.create_text(x1 - 48, y1 - 15, text="Fermer", fill="white", font=("Segoe UI", 10, "bold"))
        for item in (fond, txt):
            c.tag_bind(item, "<Button-1>", lambda _e: self.root.destroy())
            c.tag_bind(item, "<Enter>", lambda _e: c.configure(cursor="hand2"))
            c.tag_bind(item, "<Leave>", lambda _e: c.configure(cursor=""))
        self._bouton = fond
        self.root.bind("<Return>", lambda _e: self.root.destroy())

    # ------------------------------------------------------------------ fenêtre déplaçable
    def _debut_glisser(self, ev):
        self._dx, self._dy = ev.x, ev.y

    def _glisser(self, ev):
        self.root.geometry(f"+{self.root.winfo_x() + ev.x - self._dx}+{self.root.winfo_y() + ev.y - self._dy}")

    # ------------------------------------------------------------------ appelé depuis le fil de téléchargement
    def _annuler(self):
        if self.etat["erreur"]:
            self.root.destroy()
            return
        self.annule = True
        self.etat["msg"], self.etat["detail"] = "Annulation…", ""

    def texte(self, t: str, detail: str = ""):
        self.etat.update(msg=t, detail=detail, pct=None)

    def avance(self, fait: int, total: int):
        if not hasattr(self, "_t0"):
            import time
            self._t0, self._time = time.monotonic(), time
        if total:
            ecoule = max(self._time.monotonic() - self._t0, 0.5)
            vitesse = fait / ecoule
            det = f"{_mo(fait)} sur {_mo(total)}"
            if vitesse > 0 and fait < total:
                reste = (total - fait) / vitesse
                det += f"  ·  {_mo(vitesse)}/s  ·  encore {int(reste // 60)} min {int(reste % 60):02d} s"
            self.etat.update(pct=100.0 * fait / total, detail=det)

    def erreur(self, t: str):
        self.etat["erreur"] = t

    def terminer(self, t: str):
        self.etat.update(msg=t, detail="", fin=True)


def _exe_lanceur() -> Path | None:
    """Chemin du lanceur en cours d'exécution (exe PyInstaller seulement ; None depuis les sources)."""
    return Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None


def nettoyer_anciens_lanceurs() -> None:
    """Anciennes versions laissées par une mise à jour (SentinelVision.exe.ancien) : supprimées dès que possible."""
    exe = _exe_lanceur()
    if exe is None:
        return
    for p in exe.parent.glob(exe.name + ".*"):
        if p.suffix in (".ancien", ".part") or p.name.endswith(".nouveau.exe"):
            try:
                p.unlink()
            except OSError:
                pass                                   # encore utilisé (l'ancien processus se ferme) : au prochain lancement


def mettre_a_jour_lanceur(index: dict | None, base: str, fen: Fenetre | None) -> bool:
    """True si un nouveau lanceur a été installé et démarré (ce processus doit alors se fermer).
    Toute erreur (hors ligne, dossier en lecture seule, antivirus…) laisse simplement tourner la version actuelle."""
    exe = _exe_lanceur()
    info = (index or {}).get("lanceur") or {}
    voulue = str(info.get("version") or "")
    if exe is None or not voulue or os.environ.get(ENV_DEJA_MAJ):
        return False
    try:
        if _cle_version(voulue) <= _cle_version(VERSION_LANCEUR):
            return False
    except TypeError:                                  # numéros de version incomparables
        return False
    nouveau = exe.with_name(exe.name + ".nouveau.exe")
    ancien = exe.with_name(exe.name + ".ancien")
    try:
        if fen:
            fen.texte("Mise à jour du lanceur…", f"version {voulue}")
        telecharger(url_de(base, info["fichier"]), nouveau, info.get("sha256", ""), int(info.get("taille") or 0),
                    fen.avance if fen else None, (lambda: fen.annule) if fen else None)
        if ancien.exists():
            ancien.unlink()
        os.replace(exe, ancien)                        # l'exe en cours d'exécution peut être renommé…
        try:
            os.replace(nouveau, exe)                   # …et le nouveau prend son nom
        except OSError:
            os.replace(ancien, exe)                    # échec : on remet l'ancien en place
            raise
        subprocess.Popen([str(exe), *sys.argv[1:]], cwd=str(exe.parent), env=dict(os.environ, **{ENV_DEJA_MAJ: "1"}),
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return True
    except TelechargementAnnule:
        return False
    except Exception:                                  # noqa: BLE001 - la version actuelle continue
        try:
            nouveau.unlink(missing_ok=True)
        except OSError:
            pass
        return False


_PAS_LU = object()


def installer(racine: Path, fen: Fenetre | None, index=_PAS_LU) -> tuple[Path | None, str]:
    """Renvoie (exe de l'application à lancer, message d'erreur). index : index.json déjà lu (sinon lu ici)."""
    dossier_app = racine / "application"
    for d in ("application", "paquets", "donnees", "telechargements"):
        (racine / d).mkdir(parents=True, exist_ok=True)
    installees = versions_installees(dossier_app)
    base = serveur()
    if index is _PAS_LU:
        index = lire_index(base)
    info = (index or {}).get("application") or {}
    voulue = str(info.get("version") or "")
    if not voulue or voulue in installees:            # hors ligne, ou déjà à jour
        if installees:
            v = voulue if voulue in installees else installees[-1]
            return dossier_app / v / NOM_EXE, ""
        return None, (f"Le logiciel n'est pas encore installé et le serveur de fichiers est injoignable :\n{base}\n\n"
                      "Vérifiez la connexion à Internet, puis relancez.")
    zip_local = racine / "telechargements" / Path(info["fichier"]).name
    try:
        if fen:
            fen.texte(f"Téléchargement de Sentinel Vision {voulue}…", "première installation : une seule fois")
        telecharger(url_de(base, info["fichier"]), zip_local, info.get("sha256", ""), int(info.get("taille") or 0),
                    fen.avance if fen else None, (lambda: fen.annule) if fen else None)
        if fen:
            fen.texte("Installation…", f"dans {dossier_app / voulue}")
        dest = dossier_app / voulue
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        with zipfile.ZipFile(zip_local) as z:
            z.extractall(dest)
        exe = next(dest.rglob(NOM_EXE), None)         # le zip peut contenir un dossier SentinelVision\
        if exe is None:
            raise OSError(f"{NOM_EXE} absent de l'archive {zip_local.name}")
        if exe.parent != dest:                         # remonte le contenu d'un niveau
            for p in list(exe.parent.iterdir()):
                shutil.move(str(p), str(dest / p.name))
        (dest / ".complet").touch()
        zip_local.unlink(missing_ok=True)
        for ancienne in installees:                    # anciennes versions : place disque (plusieurs Go chacune)
            shutil.rmtree(dossier_app / ancienne, ignore_errors=True)
        return dest / NOM_EXE, ""
    except TelechargementAnnule:
        return None, ""
    except Exception as e:                             # noqa: BLE001 - affiché à l'utilisateur
        if installees:                                 # mise à jour ratée : on garde la version installée
            return dossier_app / installees[-1] / NOM_EXE, ""
        return None, f"Installation impossible :\n{type(e).__name__} : {e}"


def lancer(exe: Path, racine: Path) -> None:
    env = dict(os.environ, SENTINEL_RACINE=str(racine), SENTINEL_SERVEUR=serveur())
    subprocess.Popen([str(exe), *sys.argv[1:]], cwd=str(exe.parent), env=env,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))


def main() -> int:
    racine = racine_defaut()
    fen = Fenetre()
    resultat: dict = {}

    def travail():
        nettoyer_anciens_lanceurs()
        index = lire_index(serveur())
        if mettre_a_jour_lanceur(index, serveur(), fen):
            resultat["exe"] = "lanceur mis à jour"
            fen.terminer("Lanceur mis à jour : redémarrage…")
            fen.etat["fermer"] = 600
            return
        exe, err = installer(racine, fen, index)
        resultat.update(exe=exe, err=err)
        if exe is not None:
            fen.terminer("Démarrage de Sentinel Vision…")
            lancer(exe, racine)
            fen.etat["fermer"] = 900                    # laisse voir la barre pleine, puis ferme
        elif err:
            fen.erreur(err)                             # la carte passe en rouge, bouton Fermer
        else:
            fen.etat["fermer"] = 0                      # annulé

    threading.Thread(target=travail, daemon=True).start()
    fen.root.mainloop()
    return 0 if resultat.get("exe") else 1


if __name__ == "__main__":
    sys.exit(main())
