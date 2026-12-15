"""Alertes : alertes par défaut (réglables) et alertes personnalisées, en général et par caméra.

Tout est enregistré dans ``alertes.json`` (dossier des données) :

    {"general": {"defauts": {type: réglages}, "regles": [règle, ...]},
     "cameras": {adresse: {"nom": ..., "defauts": {type: réglages remplacés}, "regles": [règle, ...]}}}

- Alertes par défaut : intrusion, stationnement, maraudage, affluence, véhicule déjà vu, objet suivi, perte du flux.
  Chacune peut être désactivée, recevoir une gravité fixe, une fenêtre / un son, et un seuil (durées, nombre). Une
  caméra peut remplacer les réglages généraux d'un type ; sinon elle les hérite.
- Alertes personnalisées : une condition (entrée, présence prolongée, immobilité, nombre d'objets, franchissement de
  ligne, vitesse), des classes, une zone (ou toute l'image), une plage horaire et des jours. Les règles générales
  s'appliquent à toutes les caméras (la zone est retrouvée par son nom), les règles d'une caméra à elle seule.

Les règles sont évaluées dans le thread d'analyse de chaque source (`AlertEngine`, appelé par TrackManager.update).
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .zones import point_in_poly, to_px

# type : (nom, description, unité du seuil ou None, champ des paramètres qui donnait le seuil, gravité de base)
DEFAUTS = {
    "intrusion": ("Intrusion en zone interdite", "Un objet entre dans une zone de type « Interdite ».", None, None, 3),
    "stationnement": ("Stationnement prolongé", "Un véhicule reste immobile plus longtemps que le seuil (partout à "
                      "l'image ; les zones « Stationnement » gardent leur propre seuil).", "s", "stationary_s", 2),
    "maraudage": ("Maraudage", "Une personne reste immobile plus longtemps que le seuil (partout à l'image ; les "
                  "zones « Maraudage » gardent leur propre seuil).", "s", "loiter_s", 2),
    "affluence": ("Affluence", "Plus de N personnes à l'image (les zones « Affluence » gardent leur propre seuil).",
                  "personnes", "crowd_n", 2),
    "retour_vehicule": ("Véhicule déjà vu", "Un véhicule déjà passé est reconnu par la ré-identification.", None, None,
                        1),
    "objet_suivi": ("Objet suivi repéré", "Un objet mis en relief réapparaît.", None, None, 2),
    "flux_perdu": ("Perte du flux vidéo", "La caméra ne répond plus (reconnexion en cours ou erreur).", None, None, 3),
}

DECLENCHEURS = {
    # clé : (nom, description, unité du seuil ou None)
    "entree": ("Entrée / apparition", "Un objet apparaît à l'image ou entre dans la zone.", None),
    "duree": ("Présence prolongée", "Un objet reste plus de N secondes à l'image ou dans la zone.", "s"),
    "immobile": ("Objet immobile", "Un objet ne bouge plus depuis N secondes (dans la zone si elle est choisie).", "s"),
    "nombre": ("Nombre d'objets", "Plus de N objets des classes choisies en même temps (image ou zone).", "objets"),
    "ligne": ("Franchissement de ligne", "Un objet franchit la ligne choisie, dans le sens choisi.", None),
    "vitesse": ("Excès de vitesse", "Un objet dépasse N km/h (caméra calibrée dans l'éditeur des zones).", "km/h"),
    "bouchon": ("Embouteillage", "Au moins N véhicules dans la zone, dont 60 % ou plus sont arrêtés ou roulent au "
                "pas, pendant plus de 10 s. Rappel au plus toutes les « délai » secondes.", "véhicules"),
}
BOUCHON_PART_LENTS = 0.6        # part des véhicules arrêtés ou au pas
BOUCHON_DUREE_S = 10.0          # durée pendant laquelle la situation doit durer
BOUCHON_VITESSE = 0.5           # « au pas » : moins d'une demi-longueur de véhicule par seconde

SENS_REGLE = {"deux": "Les deux sens", "AB": "A → B", "BA": "B → A"}
JOURS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]
GRAVITES_NOMS = {0: "Automatique", 1: "Info", 2: "Attention", 3: "Critique"}


def defaut_reglages(kind: str, settings=None) -> dict:
    """Réglages d'usine d'une alerte par défaut (le seuil vient des anciens paramètres s'ils existent)."""
    _n, _d, unite, champ, base = DEFAUTS[kind]
    d = {"active": True, "popup": base >= 2, "son": base >= 2, "gravite": 0}
    if unite is not None:
        d["seuil"] = float(getattr(settings, champ, 0) or {"stationary_s": 60.0, "loiter_s": 30.0,
                                                             "crowd_n": 10.0}[champ])
    return d


@dataclass
class AlertRule:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    nom: str = "Nouvelle alerte"
    declencheur: str = "entree"
    active: bool = True
    classes: list = field(default_factory=lambda: [0, 1])        # 0 personnes, 1 véhicules
    zone: str = ""                                               # "" = toute l'image
    ligne: str = ""
    sens: str = "deux"
    seuil: float = 30.0
    gravite: int = 2                                             # 1 info, 2 attention, 3 critique
    popup: bool = True
    son: bool = True
    delai_s: float = 60.0                                        # « nombre » : délai minimal entre deux alertes
    heure_debut: str = "00:00"
    heure_fin: str = "00:00"                                     # égale au début = toute la journée
    jours: list = field(default_factory=lambda: list(range(7)))  # 0 = lundi

    @staticmethod
    def from_dict(d: dict) -> "AlertRule":
        noms = {f.name for f in fields(AlertRule)}
        r = AlertRule(**{k: v for k, v in (d or {}).items() if k in noms})
        if r.declencheur not in DECLENCHEURS:
            r.declencheur = "entree"
        if r.sens not in SENS_REGLE:
            r.sens = "deux"
        r.gravite = max(1, min(3, int(r.gravite or 2)))
        r.classes = [int(c) for c in r.classes if int(c) in (0, 1)] or [0, 1]
        r.jours = [int(j) for j in r.jours if 0 <= int(j) <= 6]
        return r

    def to_dict(self) -> dict:
        return asdict(self)

    # ---------------------------------------------------------------- plage horaire
    @staticmethod
    def _minutes(hhmm: str) -> int:
        try:
            h, m = str(hhmm).split(":")[:2]
            return max(0, min(23, int(h))) * 60 + max(0, min(59, int(m)))
        except (ValueError, TypeError):
            return 0

    def toute_la_journee(self) -> bool:
        return self._minutes(self.heure_debut) == self._minutes(self.heure_fin)

    def en_service(self, wall: float) -> bool:
        """Règle active à cet instant (jour de la semaine et plage horaire, qui peut passer minuit)."""
        if not self.active:
            return False
        t = time.localtime(wall)
        a, b = self._minutes(self.heure_debut), self._minutes(self.heure_fin)
        m = t.tm_hour * 60 + t.tm_min
        if a == b:
            jour = t.tm_wday
        elif a < b:
            if not a <= m < b:
                return False
            jour = t.tm_wday
        else:                                     # ex. 22:00 → 06:00 : après minuit, c'est la plage de la veille
            if not (m >= a or m < b):
                return False
            jour = t.tm_wday if m >= a else (t.tm_wday - 1) % 7
        return jour in self.jours

    # ---------------------------------------------------------------- description
    def description(self) -> str:
        cls = {(0,): "personne", (1,): "véhicule"}.get(tuple(sorted(self.classes)), "objet")
        lieu = f"dans la zone « {self.zone} »" if self.zone else "à l'image"
        u = DECLENCHEURS[self.declencheur][2]
        s = f"{self.seuil:g}"
        entree = f"entre dans la zone « {self.zone} »" if self.zone else "apparaît à l'image"
        txt = {
            "entree": f"{cls} {entree}",
            "duree": f"{cls} présent plus de {s} s {lieu}",
            "immobile": f"{cls} immobile plus de {s} s {lieu}",
            "nombre": f"plus de {s} {cls}s {lieu}",
            "ligne": f"{cls} franchit la ligne « {self.ligne or '?'} »"
                     + ("" if self.sens == "deux" else f" ({SENS_REGLE[self.sens]})"),
            "vitesse": f"{cls} à plus de {s} {u} {lieu}",
            "bouchon": f"embouteillage {lieu} (au moins {s} véhicules, 60 % à l'arrêt ou au pas)",
        }[self.declencheur]
        if not self.toute_la_journee():
            txt += f", de {self.heure_debut} à {self.heure_fin}"
        if len(self.jours) < 7:
            txt += ", " + " ".join(JOURS[j] for j in sorted(self.jours)) if self.jours else ", aucun jour"
        return txt


@dataclass
class ResolvedAlerts:
    """Réglages effectifs d'une caméra : alertes par défaut (générales + remplacements) et règles qui la concernent."""
    defauts: dict
    regles: list

    def reglage(self, kind: str) -> dict:
        return self.defauts.get(kind, {})

    def actif(self, kind: str) -> bool:
        return bool(self.defauts.get(kind, {}).get("active", True))

    def seuil(self, kind: str, secours: float) -> float:
        v = self.defauts.get(kind, {}).get("seuil")
        return float(v) if v is not None else float(secours)


class AlertStore:
    """alertes.json : lecture, écriture et calcul des réglages effectifs d'une caméra."""

    def __init__(self, path: Path, settings=None):
        self.path = Path(path)
        self.settings = settings
        self._lock = threading.Lock()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self._data = self._normaliser(data)

    def _normaliser(self, data: dict) -> dict:
        data = data if isinstance(data, dict) else {}
        g = data.setdefault("general", {})
        dft = g.setdefault("defauts", {})
        for k in DEFAUTS:
            base = defaut_reglages(k, self.settings)
            base.update({kk: v for kk, v in (dft.get(k) or {}).items() if kk in base})
            dft[k] = base
        g["regles"] = [AlertRule.from_dict(r).to_dict() for r in g.get("regles", []) if isinstance(r, dict)]
        cams = data.setdefault("cameras", {})
        for url, c in list(cams.items()):
            if not isinstance(c, dict):
                del cams[url]
                continue
            c.setdefault("nom", "")
            c["defauts"] = {k: v for k, v in (c.get("defauts") or {}).items() if k in DEFAUTS and isinstance(v, dict)}
            c["regles"] = [AlertRule.from_dict(r).to_dict() for r in c.get("regles", []) if isinstance(r, dict)]
        return data

    def data(self) -> dict:
        with self._lock:
            return deepcopy(self._data)

    def save(self, data: dict) -> None:
        data = self._normaliser(deepcopy(data))
        for url in [u for u, c in data["cameras"].items() if not c["defauts"] and not c["regles"]]:
            del data["cameras"][url]                       # caméra sans réglage propre : rien à garder
        with self._lock:
            self._data = data
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def resolve(self, url: str = "") -> ResolvedAlerts:
        with self._lock:
            g = self._data["general"]
            cam = self._data["cameras"].get(url or "", {})
            defauts = {}
            for k, v in g["defauts"].items():
                d = dict(v)
                d.update(cam.get("defauts", {}).get(k, {}))
                defauts[k] = d
            regles = [AlertRule.from_dict(r) for r in g["regles"]] + \
                     [AlertRule.from_dict(r) for r in cam.get("regles", [])]
        return ResolvedAlerts(defauts, [r for r in regles if r.active])


# ===================================================================================================== évaluation
def _lent(st, wall: float) -> bool:
    """Véhicule arrêté ou au pas : immobile, ou moins de BOUCHON_VITESSE longueur de boîte par seconde sur 3 s."""
    if st.stationary_since:
        return True
    pts = st.recent(wall - 3.0)
    if len(pts) < 3 or pts[-1][0] - pts[0][0] < 1.0:
        return False                                           # trop récent pour juger
    dist = sum(((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5 for a, b in zip(pts, pts[1:]))
    taille = max(1.0, sum(max(p[5], 1.0) for p in pts) / len(pts))
    return dist / (pts[-1][0] - pts[0][0]) < BOUCHON_VITESSE * taille


class AlertEngine:
    """Évalue les règles personnalisées d'une source à chaque image analysée."""

    def __init__(self, resolved: ResolvedAlerts):
        self.regles = list(resolved.regles)
        self._depuis: dict[tuple[str, str], float] = {}      # (uid de la piste, id de la règle) -> entrée dans la zone
        self._bouchon: dict[str, float] = {}                 # id de la règle -> début de l'embouteillage
        self._bases: dict[str, dict] = {}                    # id de la règle -> détails communs de ses alertes
        self._n = 0

    def evaluate(self, mgr, vus: list, wall: float, frame, W: int, H: int, out) -> None:
        if not self.regles:
            return
        polys = {z.name: to_px(z.points, W, H) for z in mgr.zones.zones
                 if z.kind != "roi" and z.active and len(z.points) >= 3}
        m_per_px = float(getattr(mgr.zones, "m_per_px", 0.0) or 0.0)
        for r in self.regles:
            if not r.en_service(wall):
                continue
            if r.zone and r.zone not in polys:
                continue                                       # zone absente de cette caméra
            poly = polys.get(r.zone) if r.zone else None
            cle = f"regle:{r.id}"
            cands = [st for st in vus if st.confirmed and st.cls in r.classes and st.box is not None]

            def dedans(st) -> bool:
                if poly is None:
                    return True
                b = st.box
                return point_in_poly(((b[0] + b[2]) / 2, b[3]), poly)

            base = self._bases.get(r.id)              # texte de la condition calculé une fois par règle
            if base is None:
                base = {"niveau": r.gravite, "gravite": r.gravite, "popup": r.popup, "son": r.son,
                        "condition": r.description()}
                if r.zone:
                    base["zone"] = r.zone
                self._bases[r.id] = base
            if r.declencheur == "bouchon":
                vus_zone = [st for st in cands if dedans(st)]
                lents = sum(1 for st in vus_zone if _lent(st, wall))
                if vus_zone and len(vus_zone) >= r.seuil and lents >= BOUCHON_PART_LENTS * len(vus_zone):
                    t0 = self._bouchon.setdefault(r.id, wall)
                    if wall - t0 >= BOUCHON_DUREE_S and mgr._cool(cle, wall, max(1.0, r.delai_s)):
                        mgr._event(out, wall, "personnalisee", r.nom, None,
                                   {**base, "objets": len(vus_zone), "lents": round(100 * lents / len(vus_zone)),
                                    "duree_s": round(wall - t0)}, frame)
                else:
                    self._bouchon.pop(r.id, None)
                continue
            if r.declencheur == "nombre":
                n = sum(1 for st in cands if dedans(st))
                if n > r.seuil and mgr._cool(cle, wall, max(1.0, r.delai_s)):
                    mgr._event(out, wall, "personnalisee", r.nom, None, {**base, "objets": n}, frame)
                continue
            for st in cands:
                if cle in st.fired:
                    continue
                if r.declencheur == "entree":
                    if dedans(st):
                        st.fired.add(cle)
                        mgr._event(out, wall, "personnalisee", r.nom, st, base, frame)
                elif r.declencheur == "duree":
                    k = (st.uid, r.id)
                    if dedans(st):
                        t0 = self._depuis.setdefault(k, wall)
                        if wall - t0 > r.seuil:
                            st.fired.add(cle)
                            mgr._event(out, wall, "personnalisee", r.nom, st, {**base, "duree_s": round(wall - t0)},
                                       frame)
                    else:
                        self._depuis.pop(k, None)
                elif r.declencheur == "immobile":
                    if st.stationary_since and wall - st.stationary_since > r.seuil and dedans(st):
                        st.fired.add(cle)
                        mgr._event(out, wall, "personnalisee", r.nom, st,
                                   {**base, "duree_s": round(wall - st.stationary_since)}, frame)
                elif r.declencheur == "ligne":
                    for nom, sens, _w in st.lines:
                        if nom == r.ligne and (r.sens == "deux" or (sens == "A→B") == (r.sens == "AB")):
                            st.fired.add(cle)
                            mgr._event(out, wall, "personnalisee", r.nom, st, {**base, "sens": sens}, frame)
                            break
                elif r.declencheur == "vitesse" and m_per_px > 0 and dedans(st):
                    pts = st.recent(wall - 2.0)
                    if len(pts) >= 3 and pts[-1][0] - pts[0][0] > 0.5:
                        dist = sum(((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5 for a, b in zip(pts, pts[1:]))
                        kmh = dist / (pts[-1][0] - pts[0][0]) * m_per_px * 3.6
                        if kmh > r.seuil:
                            st.fired.add(cle)
                            mgr._event(out, wall, "personnalisee", r.nom, st, {**base, "vitesse_kmh": round(kmh)},
                                       frame)
        self._n += 1
        if self._n % 300 == 0 and self._depuis:              # entrées des pistes terminées oubliées
            presents = {st.uid for st in mgr.states.values()}
            for k in [k for k in self._depuis if k[0] not in presents]:
                del self._depuis[k]
