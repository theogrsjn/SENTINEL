"""Cycle de vie des objets suivis d'une source : confirmation, meilleures photos, couleur, sens, vitesse,
franchissements de lignes, zones et événements. Tourne dans le thread d'analyse de la source."""
from __future__ import annotations

import math
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

import cv2
import numpy as np

from .alerts import AlertEngine, ResolvedAlerts
from .colors import dominant_color
from .zones import SourceZones, point_in_poly, segment_crossing, to_px

PERSONNE, VEHICULE = 0, 1
NOMS = {PERSONNE: "personne", VEHICULE: "véhicule"}
FACTEUR_LONG = 3.0       # stationnement / maraudage : rouge à 3 × le seuil de durée
FACTEUR_FOULE = 1.5      # affluence : rouge à 1,5 × le seuil de personnes


@dataclass
class TrackObs:
    tid: int
    cls: int
    box: np.ndarray          # x1, y1, x2, y2
    conf: float


@dataclass
class Event:
    source_id: int
    source_name: str
    wall: float
    kind: str
    rule: str
    obj_type: str
    obj_id: str
    details: dict
    frame: np.ndarray | None = None
    box: tuple | None = None


@dataclass(eq=False)          # comparaison par identité (contient des tableaux numpy)
class TrackState:
    source_id: int
    tid: int
    cls: int
    first_wall: float
    first_mono: float
    last_wall: float
    last_mono: float
    n: int = 0
    conf_max: float = 0.0
    conf_sum: float = 0.0
    confirmed: bool = False
    box: np.ndarray | None = None
    traj: deque = field(default_factory=lambda: deque(maxlen=3000))      # (wall, cx, cy, bx, by, w)
    crops: list = field(default_factory=list)                            # [(score, crop, wall, box)]
    lines: list = field(default_factory=list)                            # [(nom, sens, wall)]
    lines_done: set = field(default_factory=set)
    zones_inside: dict = field(default_factory=dict)                     # nom -> heure d'entrée
    zones_comptees: set = field(default_factory=set)                     # zones dont l'entrée a été comptée
    fired: set = field(default_factory=set)
    color: tuple | None = None                                           # (nom, bgr)
    passage_id: str = ""
    photo_score_saved: float = 0.0
    photo_saved_wall: float = 0.0
    provisional_requested: bool = False
    provisional_tries: int = 0                                     # Re-ID pendant la présence : essais faits
    provisional_next: float = 0.0                                  # heure du prochain essai possible
    deja_vu: dict | None = None
    gid: int | None = None
    stationary_since: float | None = None
    uid: str = field(default_factory=lambda: uuid.uuid4().hex)   # identifiant unique de la piste (= n° du passage)
    crop_try: float = 0.0                                          # dernière évaluation d'une photo

    @property
    def label(self) -> str:
        return f"{'V' if self.cls == VEHICULE else 'P'}{self.tid}"

    @property
    def best(self):
        return max(self.crops, key=lambda c: c[0]) if self.crops else None

    @property
    def duration(self) -> float:
        return max(0.0, self.last_wall - self.first_wall)

    def direction(self) -> str:
        if len(self.traj) < 2:
            return "—"
        a, b = self.traj[0], self.traj[-1]
        dx, dy = b[1] - a[1], b[2] - a[2]
        if math.hypot(dx, dy) < 0.5 * max(self.traj[-1][5], 1):
            return "immobile"
        if abs(dx) >= abs(dy):
            return "→ droite" if dx > 0 else "← gauche"
        return "↓ bas" if dy > 0 else "↑ haut"

    def path_length_px(self) -> float:
        pts = np.array([(t[1], t[2]) for t in self.traj], np.float32)
        return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()) if len(pts) > 1 else 0.0

    def speed_px_s(self) -> float:
        return self.path_length_px() / self.duration if self.duration > 0.5 else 0.0

    def recent(self, since_wall: float) -> list:
        """Points de trajectoire depuis since_wall, en ne parcourant que la fin (la trajectoire peut compter
        3000 points : la parcourir en entier à chaque image, pour chaque objet, coûtait cher)."""
        out = []
        for t in reversed(self.traj):
            if t[0] < since_wall:
                break
            out.append(t)
        out.reverse()
        return out

    def trail(self, since_wall: float) -> list[tuple[int, int]]:
        return [(int(t[3]), int(t[4])) for t in self.recent(since_wall)]


@dataclass
class ManagerOutput:
    events: list = field(default_factory=list)
    opened: list = field(default_factory=list)          # véhicules qui viennent d'être confirmés
    photo_updated: list = field(default_factory=list)   # véhicules dont la meilleure photo s'est nettement améliorée
    provisional: list = field(default_factory=list)     # demandes de Re-ID pendant la présence
    closed: list = field(default_factory=list)          # pistes confirmées terminées
    persons_closed: list = field(default_factory=list)
    persons_opened: list = field(default_factory=list)  # personnes qui viennent d'être confirmées (listes en direct)


def _iou_max(box: np.ndarray, others: np.ndarray) -> float:
    if len(others) == 0:
        return 0.0
    x1 = np.maximum(box[0], others[:, 0]); y1 = np.maximum(box[1], others[:, 1])
    x2 = np.minimum(box[2], others[:, 2]); y2 = np.minimum(box[3], others[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aire = (box[2] - box[0]) * (box[3] - box[1])
    return float((inter / max(aire, 1)).max())


def sharpness(crop: np.ndarray) -> float:
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    h = 64
    g = cv2.resize(g, (max(8, int(g.shape[1] * h / max(g.shape[0], 1))), h))
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


class TrackManager:
    def __init__(self, source_id: int, source_name: str, settings, conf_thresholds: dict[int, float]):
        self.source_id = source_id
        self.source_name = source_name
        self.s = settings
        self.thr = conf_thresholds
        self.zones = SourceZones()
        self.states: dict[tuple[int, int], TrackState] = {}
        self.line_counts: dict[str, dict[str, list[int]]] = {}    # ligne -> {"A→B": [pers, veh], "B→A": [...]}
        # zone -> {"ici": [pers, veh] maintenant, "entrees", "sorties", "duree" (s cumulées, sorties), "pic"}
        self.zone_counts: dict[str, dict[str, list]] = {}
        # passages horodatés (outil « Zones et lignes ») : (wall, "ligne" | "zone", nom, "A→B" | "B→A" | "entrée", cls)
        self.journal_passages: deque = deque(maxlen=20000)
        self.unique = [0, 0]
        self.person_durations: deque = deque(maxlen=500)
        self.heat = np.zeros((36, 64), np.float32)          # densité des personnes (pieds)
        self.heat_veh = np.zeros((36, 64), np.float32)      # densité des véhicules (bas de boîte)
        self.vehicle_durations: deque = deque(maxlen=500)
        self._cooldown: dict[str, float] = {}
        self.frame_size = (0, 0)
        self.person_reid = False          # modèle Re-ID des personnes disponible et activé (mis à jour par le cœur)
        self.buffer_s = 2.0               # mémoire effective du tracker (s), fixée à la création des trackers
        self.alertes = ResolvedAlerts({}, [])   # alertes par défaut et personnalisées de cette caméra (cœur)
        self.engine = AlertEngine(self.alertes)

    def set_alertes(self, resolved: ResolvedAlerts) -> None:
        """Nouveaux réglages d'alertes (éditeur des alertes) : pris en compte à l'image suivante."""
        self.alertes = resolved
        self.engine = AlertEngine(resolved)

    # --------------------------------------------------------------- utilitaires
    def _cool(self, key: str, wall: float, delay: float = 60.0) -> bool:
        if wall - self._cooldown.get(key, -1e9) < delay:
            return False
        self._cooldown[key] = wall
        return True

    def _event(self, out: ManagerOutput, wall, kind, rule, st: TrackState | None, details, frame):
        d = dict(details)
        if st is not None:                    # contexte de l'objet : la description de l'événement en dépend
            d.setdefault("present_s", round(wall - st.first_wall))
            if st.gid is not None:
                d.setdefault("gid", st.gid)
            if st.cls == VEHICULE and st.color:
                d.setdefault("couleur", st.color[0])
        out.events.append(Event(self.source_id, self.source_name, wall, kind, rule,
                                NOMS.get(st.cls, "?") if st else "—", st.label if st else "—", d, frame,
                                tuple(int(v) for v in st.box) if st is not None and st.box is not None else None))

    def _duree_alerte(self, out, wall, kind, rule, st: TrackState, cle: str, duree: float, seuil: float, frame):
        """Alerte de durée en deux temps : orange au seuil, rouge quand la durée atteint FACTEUR_LONG × le seuil."""
        if duree > seuil and cle not in st.fired:
            st.fired.add(cle)
            self._event(out, wall, kind, rule, st, {"duree_s": round(duree), "seuil_s": round(seuil), "niveau": 2},
                        frame)
        if duree > FACTEUR_LONG * seuil and cle + ":long" not in st.fired:
            st.fired.add(cle + ":long")
            self._event(out, wall, kind, rule, st, {"duree_s": round(duree), "seuil_s": round(seuil), "niveau": 3},
                        frame)

    def _affluence(self, out, wall, rule: str, cle: str, n: int, seuil: float, frame):
        """Affluence : orange au-delà du seuil, rouge au-delà de FACTEUR_FOULE × le seuil (rappels espacés d'1 min)."""
        if n <= seuil:
            return
        niveau = 3 if n >= FACTEUR_FOULE * seuil else 2
        if self._cool(cle + (":rouge" if niveau == 3 else ""), wall):
            self._event(out, wall, "affluence", rule, None, {"personnes": n, "seuil": int(seuil), "niveau": niveau},
                        frame)

    def counts_present(self, mono: float) -> tuple[int, int]:
        p = v = 0
        for st in self.states.values():
            if st.confirmed and mono - st.last_mono < 1.0:
                if st.cls == PERSONNE:
                    p += 1
                else:
                    v += 1
        return p, v

    # ------------------------------------------------------------------ photos
    def _consider_crop(self, st: TrackState, frame: np.ndarray, boxes_all: np.ndarray, wall: float) -> None:
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = [int(round(v)) for v in st.box]
        x1, y1, x2, y2 = max(x1, 0), max(y1, 0), min(x2, W), min(y2, H)
        w, h = x2 - x1, y2 - y1
        if min(w, h) < max(8, self.s.reid_min_crop // 2):
            return
        tronque = x1 <= 2 or y1 <= 2 or x2 >= W - 3 or y2 >= H - 3
        autres = boxes_all[np.any(boxes_all != np.asarray(st.box, np.float32), axis=1)] if len(boxes_all) else boxes_all
        recouvrement = _iou_max(np.array([x1, y1, x2, y2], np.float32), autres)
        conf = st.conf_sum / max(st.n, 1)
        base = math.sqrt(w * h) * (0.35 if tronque else 1.0) * (1 - 0.7 * recouvrement) * max(conf, 0.05)
        # plusieurs vues pour la Re-ID (véhicules, et personnes si leur modèle est dans le paquet) ; sinon une
        # seule (vignette)
        k = max(1, int(self.s.reid_crops)) if (st.cls == VEHICULE or self.person_reid) else 1
        pire = min((c[0] for c in st.crops), default=0.0)
        if len(st.crops) >= k and base <= pire:
            return
        crop = frame[y1:y2, x1:x2]
        net = min(1.0, sharpness(crop) / 150.0) ** 0.5
        score = base * (0.4 + 0.6 * net)
        proche = [i for i, c in enumerate(st.crops) if abs(c[2] - wall) < 0.4]       # vues trop rapprochées
        if proche:
            i = proche[0]
            if score > st.crops[i][0]:
                st.crops[i] = (score, crop.copy(), wall, (x1, y1, x2, y2))
            return
        if len(st.crops) < k:
            st.crops.append((score, crop.copy(), wall, (x1, y1, x2, y2)))
        elif score > pire:
            i = min(range(len(st.crops)), key=lambda j: st.crops[j][0])
            st.crops[i] = (score, crop.copy(), wall, (x1, y1, x2, y2))

    # ------------------------------------------------------------------ mise à jour
    def update(self, obs: list[TrackObs], frame: np.ndarray, wall: float, mono: float) -> ManagerOutput:
        out = ManagerOutput()
        H, W = frame.shape[:2]
        self.frame_size = (W, H)
        boxes_all = np.array([o.box for o in obs], np.float32).reshape(-1, 4)
        lignes = [(l, to_px([l.p1, l.p2], W, H)) for l in self.zones.lines if l.active]
        zones = [(z, to_px(z.points, W, H)) for z in self.zones.zones
                 if z.kind != "roi" and z.active and len(z.points) >= 3]
        dans_zone_personnes: dict[str, int] = {}
        ici: dict[str, list[int]] = {z.name: [0, 0] for z, _ in zones}
        al = self.alertes
        vus: list[TrackState] = []

        for o in obs:
            key = (o.cls, o.tid)
            st = self.states.get(key)
            if st is None:
                st = TrackState(self.source_id, o.tid, o.cls, wall, mono, wall, mono)
                self.states[key] = st
            prev = st.traj[-1] if st.traj else None
            vus.append(st)
            st.box = o.box
            st.n += 1
            st.last_wall, st.last_mono = wall, mono
            st.conf_max = max(st.conf_max, o.conf)
            st.conf_sum += o.conf
            x1, y1, x2, y2 = o.box
            cx, cy, bx, by, w = (x1 + x2) / 2, (y1 + y2) / 2, (x1 + x2) / 2, y2, x2 - x1
            st.traj.append((wall, cx, cy, bx, by, w))

            if not st.confirmed and st.n >= self.s.min_track_frames and st.conf_max >= self.thr.get(o.cls, 0.3):
                st.confirmed = True
                self.unique[o.cls] += 1
                if o.cls == VEHICULE:
                    st.passage_id = st.uid
                    if st.crops:
                        st.color = dominant_color(st.best[1])
                    out.opened.append(st)
                else:
                    out.persons_opened.append(st)

            # photos (véhicules ; personnes seulement si l'option est activée). Une vue tous les 0,2 s (véhicules)
            # ou 0,5 s (personnes) suffit : deux images voisines sont presque identiques, et dans une foule de
            # 100 personnes, évaluer chaque photo à chaque image (netteté, recouvrements) coûtait cher.
            if (o.cls == VEHICULE or self.s.keep_person_photos or self.person_reid) and \
                    wall - st.crop_try >= (0.2 if o.cls == VEHICULE else 0.5):
                st.crop_try = wall
                self._consider_crop(st, frame, boxes_all, wall)
            if st.confirmed and o.cls == PERSONNE and self.person_reid and self._wants_provisional(st, wall):
                out.provisional.append(st)               # identité provisoire pendant la présence
            if st.confirmed and o.cls == VEHICULE:
                b = st.best
                if b and st.color is None:
                    st.color = dominant_color(b[1])
                if b and b[0] > 1.3 * st.photo_score_saved and wall - st.photo_saved_wall > 3 and st not in out.opened:
                    out.photo_updated.append(st)
                if self.s.reid_enabled and self._wants_provisional(st, wall):
                    out.provisional.append(st)

            if st.confirmed:
                carte = self.heat if o.cls == PERSONNE else self.heat_veh
                gx = int(np.clip(bx / max(W, 1) * carte.shape[1], 0, carte.shape[1] - 1))
                gy = int(np.clip(by / max(H, 1) * carte.shape[0], 0, carte.shape[0] - 1))
                carte[gy, gx] += 1

            # lignes de comptage
            if prev is not None and st.n >= 2:
                for l, (a, b) in lignes:
                    if l.name in st.lines_done or o.cls not in l.classes:
                        continue
                    sens = segment_crossing((prev[3], prev[4]), (bx, by), a, b)
                    if sens and (l.sens == "deux" or (l.sens == "AB") == (sens > 0)):
                        lab = "A→B" if sens > 0 else "B→A"
                        st.lines_done.add(l.name)
                        st.lines.append((l.name, lab, wall))
                        c = self.line_counts.setdefault(l.name, {"A→B": [0, 0], "B→A": [0, 0]})
                        c[lab][o.cls] += 1
                        self.journal_passages.append((wall, "ligne", l.name, lab, o.cls))
                        if st.confirmed and l.evenement:
                            d = {"sens": lab, "total": c[lab][0] + c[lab][1]}
                            v = st.speed_px_s()
                            if self.zones.m_per_px > 0 and v > 0:
                                d["vitesse_kmh"] = round(v * self.zones.m_per_px * 3.6)
                            self._event(out, wall, "franchissement", l.name, st, d, frame)

            # immobilité (5 dernières secondes)
            recents = st.recent(wall - 5)
            if len(recents) >= 3 and wall - st.first_wall >= 5:
                pts = np.array([(t[1], t[2]) for t in recents])
                immobile = float(np.ptp(pts[:, 0]) + np.ptp(pts[:, 1])) < 0.3 * max(w, 1)
                st.stationary_since = (st.stationary_since or wall) if immobile else None
            else:
                st.stationary_since = None

            # zones
            for z, poly in zones:
                if o.cls not in z.classes:
                    continue
                dedans = point_in_poly((bx, by), poly)
                zc = self.zone_counts.setdefault(z.name, {"ici": [0, 0], "entrees": [0, 0], "sorties": [0, 0],
                                                          "duree": [0.0, 0.0], "pic": [0, 0]})
                if dedans:
                    st.zones_inside.setdefault(z.name, wall)
                    if o.cls == PERSONNE and st.confirmed:
                        dans_zone_personnes[z.name] = dans_zone_personnes.get(z.name, 0) + 1
                    if st.confirmed:
                        ici[z.name][o.cls] += 1
                        if z.name not in st.zones_comptees:
                            st.zones_comptees.add(z.name)
                            zc["entrees"][o.cls] += 1
                            self.journal_passages.append((wall, "zone", z.name, "entrée", o.cls))
                else:
                    entree = st.zones_inside.pop(z.name, None)
                    if z.name in st.zones_comptees:
                        st.zones_comptees.discard(z.name)
                        zc["sorties"][o.cls] += 1
                        if entree is not None:
                            zc["duree"][o.cls] += wall - entree
                    continue
                if not st.confirmed:
                    continue
                cle = f"{z.kind}:{z.name}"
                if z.kind == "interdite" and cle not in st.fired and al.actif("intrusion"):
                    st.fired.add(cle)
                    self._event(out, wall, "intrusion", z.name, st, {"zone": z.name}, frame)
                elif z.kind == "stationnement" and o.cls == VEHICULE and st.stationary_since and al.actif("stationnement"):
                    self._duree_alerte(out, wall, "stationnement", z.name, st, cle, wall - st.stationary_since,
                                       z.seuil, frame)
                elif z.kind == "maraudage" and o.cls == PERSONNE and al.actif("maraudage"):
                    self._duree_alerte(out, wall, "maraudage", z.name, st, cle, wall - st.zones_inside[z.name],
                                       z.seuil, frame)

            # règles globales (sans zone)
            if st.confirmed and st.stationary_since:
                if o.cls == VEHICULE and al.actif("stationnement"):
                    self._duree_alerte(out, wall, "stationnement", "véhicule immobile", st, "immobile",
                                       wall - st.stationary_since, al.seuil("stationnement", self.s.stationary_s),
                                       frame)
                if o.cls == PERSONNE and al.actif("maraudage"):
                    self._duree_alerte(out, wall, "maraudage", "personne immobile", st, "maraudage",
                                       wall - st.stationary_since, al.seuil("maraudage", self.s.loiter_s), frame)

        for nom, n in ici.items():
            zc = self.zone_counts.get(nom)
            if zc is not None:
                zc["ici"] = n
                zc["pic"] = [max(zc["pic"][0], n[0]), max(zc["pic"][1], n[1])]

        # affluence
        if al.actif("affluence"):
            for z, _ in zones:
                if z.kind == "affluence":
                    self._affluence(out, wall, z.name, f"aff:{z.name}", dans_zone_personnes.get(z.name, 0), z.seuil,
                                    frame)
            presentes, _ = self.counts_present(mono)
            self._affluence(out, wall, "toute l'image", "aff:global", presentes, al.seuil("affluence", self.s.crowd_n),
                            frame)

        # alertes personnalisées (éditeur des alertes : règles générales et de cette caméra)
        self.engine.evaluate(self, vus, wall, frame, W, H, out)

        # pistes perdues depuis plus que la mémoire du tracker -> clôture
        for key in [k for k, st in self.states.items() if mono - st.last_mono > max(self.buffer_s, 0.5) + 0.5]:
            st = self.states.pop(key)
            if not st.confirmed:
                continue
            if st.cls == VEHICULE:
                if st.best:
                    st.color = dominant_color(st.best[1])
                self.vehicle_durations.append(st.duration)
                out.closed.append(st)
            else:
                self.person_durations.append(st.duration)
                out.persons_closed.append(st)         # annoncée même sans photo (liste des personnes)
        return out

    PROVISOIRE_ESSAIS, PROVISOIRE_PAS_S = 4, 3.0

    def _wants_provisional(self, st: TrackState, wall: float) -> bool:
        """Re-ID pendant la présence : un premier essai dès quelques vues, puis de nouveaux essais (toutes les 3 s,
        4 au plus) tant que l'objet n'est pas reconnu. Ses premières vues sont souvent petites ou de loin : la
        reconnaissance (et la remise en relief d'un objet suivi) réussit plus tard, avec de meilleures vues."""
        if len(st.crops) < max(2, self.s.reid_crops // 2) or wall < st.provisional_next:
            return False
        if st.provisional_requested and (st.gid is not None or st.provisional_tries >= self.PROVISOIRE_ESSAIS):
            return False
        st.provisional_requested = True
        st.provisional_tries += 1
        st.provisional_next = wall + self.PROVISOIRE_PAS_S
        return True

    def close_all(self) -> list[TrackState]:
        """Clôture de toutes les pistes confirmées (véhicules ET personnes), par exemple quand une vidéo lue en
        boucle repart du début : chacune est ensuite traitée comme une piste terminée normalement."""
        fermes = []
        for st in self.states.values():
            if not st.confirmed:
                continue
            if st.cls == VEHICULE:
                if st.best:
                    st.color = dominant_color(st.best[1])
                self.vehicle_durations.append(st.duration)
            else:
                self.person_durations.append(st.duration)
            fermes.append(st)
        self.states.clear()
        return fermes

    def reset_tracks(self) -> list[TrackState]:
        """Changement de tracker / de modèle, ou vidéo qui reboucle : les pistes en cours sont clôturées."""
        return self.close_all()

    def compteurs(self) -> dict:
        """Compteurs des lignes + des zones (clés « zone:<nom> ») pour le dessin sur la vidéo et le retour arrière."""
        d = dict(self.line_counts)
        for nom, c in list(self.zone_counts.items()):
            d[f"zone:{nom}"] = {"ici": list(c["ici"]), "entrees": list(c["entrees"])}
        return d

    def reset_compteurs(self) -> None:
        self.line_counts.clear()
        self.zone_counts.clear()
        self.journal_passages.clear()
        for st in self.states.values():
            st.lines_done.clear()
            st.zones_comptees.clear()

    def overlay(self, mono: float, wall: float) -> list[dict]:
        items = []
        for st in self.states.values():
            if mono - st.last_mono > 0.6 or st.box is None:
                continue
            extra = ""
            if st.deja_vu:
                extra = f"deja vu {time.strftime('%H:%M', time.localtime(st.deja_vu['last_seen']))}"
            couleur = st.color[0] if st.cls == VEHICULE and st.color else ""
            items.append({"label": st.label, "cls": st.cls, "box": st.box, "conf": st.conf_max, "confirmed": st.confirmed,
                          "extra": extra, "couleur": couleur, "trail": st.trail(wall - self.s.trail_s), "gid": st.gid,
                          "uid": st.uid})
        return items
