"""Dessin des superpositions (OpenCV, texte ASCII pour la vitesse) et floutage des personnes."""
from __future__ import annotations

import hashlib
import time
import unicodedata

import cv2
import numpy as np

from .zones import SourceZones, to_px

COUL_CLASSE = {0: (80, 200, 80), 1: (0, 165, 255)}       # personne : vert ; véhicule : orange (BGR)
ZONE_COUL = {"interdite": (60, 60, 230), "stationnement": (0, 200, 255), "maraudage": (200, 120, 255),
             "affluence": (255, 160, 60), "comptage": (200, 200, 200), "roi": (255, 255, 255)}


def ascii_(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()


def id_color(label: str) -> tuple[int, int, int]:
    h = int(hashlib.md5(label.encode()).hexdigest()[:6], 16)
    return (60 + (h & 127), 60 + ((h >> 8) & 127), 60 + ((h >> 16) & 127))


def display_label(it: dict) -> str:
    """Nom affiché d'un objet : son identité globale (Re-ID) quand elle est connue, qui reste la même d'un passage à
    l'autre et d'une caméra à l'autre (V#12, P#4) ; sinon le numéro de piste du tracker (V57, P203), qui change à
    chaque nouvelle piste."""
    g = it.get("gid")
    if g is not None:
        return f"{'V' if it.get('cls') == 1 else 'P'}#{g}"
    return it["label"]


def blur_persons(frame: np.ndarray, items: list[dict]) -> None:
    H, W = frame.shape[:2]
    for it in items:
        if it["cls"] != 0:
            continue
        x1, y1, x2, y2 = [int(v) for v in it["box"]]
        x1, y1, x2, y2 = max(x1, 0), max(y1, 0), min(x2, W), min(y2, H)
        if x2 - x1 > 4 and y2 - y1 > 4:
            roi = frame[y1:y2, x1:x2]
            k = max(9, (min(x2 - x1, y2 - y1) // 4) | 1)
            frame[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (k, k), 0)


def _text(img, txt, org, color, scale=0.5, bg=(20, 20, 20)):
    txt = ascii_(txt)
    (tw, th), b = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x, y = int(org[0]), int(org[1])
    y = max(y, th + 4)
    cv2.rectangle(img, (x, y - th - 4), (x + tw + 6, y + b - 1), bg, -1)
    cv2.putText(img, txt, (x + 3, y - 2), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def draw_focus(img: np.ndarray, it: dict, color, text: str, ep: int, echelle: float, trail: bool = True) -> None:
    """Mise en relief d'un objet : cadre épais à coins renforcés, contour sombre, nom au-dessus, trajectoire.
    Toujours dessinée, quels que soient les réglages des boîtes et des textes."""
    x1, y1, x2, y2 = [int(v) for v in it["box"]]
    e = max(2, ep + 1)
    c = tuple(int(v) for v in color)
    if trail and len(it.get("trail") or []) > 1:
        pts = np.array(it["trail"], np.int32)
        cv2.polylines(img, [pts], False, (20, 20, 20), e + 2, cv2.LINE_AA)
        cv2.polylines(img, [pts], False, c, e, cv2.LINE_AA)
    cv2.rectangle(img, (x1 - 1, y1 - 1), (x2 + 1, y2 + 1), (20, 20, 20), e + 3, cv2.LINE_AA)
    cv2.rectangle(img, (x1, y1), (x2, y2), c, e, cv2.LINE_AA)
    L = max(8, int(0.25 * min(x2 - x1, y2 - y1)))
    for (px, py, dx, dy) in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)):
        cv2.line(img, (px, py), (px + dx * L, py), c, e + 2, cv2.LINE_AA)
        cv2.line(img, (px, py), (px, py + dy * L), c, e + 2, cv2.LINE_AA)
    if text:
        noir = sum(c) > 380                              # texte noir sur les couleurs claires
        _text(img, text, (x1, y1 - e - 2), (0, 0, 0) if noir else (255, 255, 255), echelle * 1.1, bg=c)


def _zone_px(points, geo, W: int, H: int) -> np.ndarray:
    """Points de zone (0..1 de l'image complète) en pixels de l'image dessinée (éventuellement zoomée)."""
    if geo is None:
        return to_px(points, W, H)
    ox, oy, f, FW, FH = geo
    return (to_px(points, FW, FH) - np.array([ox, oy], np.float32)) * f


def draw(frame: np.ndarray, items: list[dict], zones: SourceZones | None, s, hud: dict | None = None,
         line_counts: dict | None = None, focus=None, overlays: bool = True, keep=None, geo=None,
         small_rule: bool = False) -> np.ndarray:
    """Renvoie une copie annotée de l'image.

    focus    : fonction item -> (couleur BGR, texte) | None ; les objets concernés sont mis en relief, même si
               overlays est faux ou si les boîtes sont masquées dans les réglages ;
    overlays : False = aucune boîte, trajectoire, zone ni texte (image brute, hors mise en relief) ;
    keep     : fonction item -> bool ; seuls les objets retenus ont une boîte normale ;
    geo      : (ox, oy, f, W, H) quand l'image est une partie agrandie / réduite de l'image complète (zoom) ;
    small_rule : (affichage à l'écran) les objets trop petits À L'ÉCRAN (côté < min_info_px) n'ont que leur
               contour, sans texte ni trajectoire, quels que soient les réglages ; en zoomant, ils grossissent et
               retrouvent l'affichage normal. Faux pour les enregistrements et captures (pleine résolution).
    """
    img = frame.copy()
    H, W = img.shape[:2]
    mini = int(getattr(s, "min_info_px", 0) or 0) if small_rule else 0
    if s.blur_persons:
        blur_persons(img, items)
    ep = max(1, int(s.thickness * max(W, 640) / 1280))
    echelle = 0.45 * max(W, 640) / 1280 + 0.15
    relief = []
    if focus is not None:
        for it in items:
            st = focus(it)
            if st is not None:
                relief.append((it, st))
    en_relief = {id(it) for it, _ in relief}

    if overlays and s.show_zones and zones is not None:
        etiquettes = {}
        for z in zones.zones:
            zc = (line_counts or {}).get(f"zone:{z.name}")
            if zc and z.kind == "comptage":
                etiquettes[z.name] = f"{z.name}  ici {sum(zc['ici'])}  entrees {sum(zc['entrees'])}"
            elif zc and z.kind == "affluence":
                etiquettes[z.name] = f"{z.name}  {zc['ici'][0]}/{int(z.seuil)}"
        polys = [(z, _zone_px(z.points, geo, W, H).astype(np.int32)) for z in zones.zones
                 if z.active and len(z.points) >= 3]
        if polys:
            # Le fondu (zones à 18 %) n'est calculé que dans le rectangle qui contient les zones et leurs noms :
            # ailleurs l'image est inchangée, donc le résultat est identique pour bien moins de calcul.
            xs, ys = [], []
            for z, pts in polys:
                pts[:] = np.clip(pts, -4 * max(W, H), 5 * max(W, H))     # zoom : points loin hors champ bornés
                xs += [int(pts[:, 0].min()), int(pts[:, 0].max())]
                ys += [int(pts[:, 1].min()), int(pts[:, 1].max())]
                (tw, th), b = cv2.getTextSize(ascii_(etiquettes.get(z.name, z.name)), cv2.FONT_HERSHEY_SIMPLEX, echelle, 1)
                x0, y0 = int(pts[0][0]), max(int(pts[0][1]), th + 4)
                xs += [x0, x0 + tw + 6]
                ys += [y0 - th - 4, y0 + b]
            m = ep + 2
            x1, y1 = max(0, min(xs) - m), max(0, min(ys) - m)
            x2, y2 = min(W, max(xs) + m + 1), min(H, max(ys) + m + 1)
            calque = img[y1:y2, x1:x2].copy() if x2 > x1 and y2 > y1 else None
            for z, pts in polys:
                c = ZONE_COUL.get(z.kind, (200, 200, 200))
                if z.kind != "roi" and calque is not None:
                    cv2.fillPoly(calque, [pts - np.array([x1, y1], np.int32)], c)
                cv2.polylines(img, [pts], True, c, ep, cv2.LINE_AA)
                _text(img, etiquettes.get(z.name, z.name), pts[0], c, echelle)
            if calque is not None:
                img[y1:y2, x1:x2] = cv2.addWeighted(calque, 0.18, img[y1:y2, x1:x2], 0.82, 0)
        for l in zones.lines:
            if not l.active:
                continue
            a, b = _zone_px([l.p1, l.p2], geo, W, H).astype(np.int32)
            cv2.line(img, tuple(a), tuple(b), l.color, ep + 1, cv2.LINE_AA)
            cv2.circle(img, tuple(a), ep + 3, l.color, -1)
            txt = f"{l.name}  A"
            if line_counts and l.name in line_counts:
                c = line_counts[l.name]
                parts = ([f"A>B {sum(c['A→B'])}"] if l.sens != "BA" else []) + \
                        ([f"B>A {sum(c['B→A'])}"] if l.sens != "AB" else [])
                txt = f"{l.name}  " + "  ".join(parts)
            _text(img, txt, (a[0] + 6, a[1] - 6), l.color, echelle)
            _text(img, "B", (b[0] + 6, b[1] - 6), l.color, echelle)

    for it in (items if overlays else ()):
        if id(it) in en_relief or (keep is not None and not keep(it)):
            continue
        x1, y1, x2, y2 = [int(v) for v in it["box"]]
        if x2 < 0 or y2 < 0 or x1 > W or y1 > H:
            continue                                 # hors de la partie affichée (zoom)
        nom = display_label(it)
        c = id_color(nom) if s.show_ids else COUL_CLASSE.get(it["cls"], (200, 200, 200))   # même couleur à chaque retour
        if not it["confirmed"]:
            c = (150, 150, 150)
        if mini and max(x2 - x1, y2 - y1) < mini:
            # trop petit à l'écran pour des textes lisibles : contour seul (zoomer pour voir les infos)
            if s.show_boxes:
                cv2.rectangle(img, (x1, y1), (x2, y2), c, max(1, ep - 1), cv2.LINE_AA)
            continue
        if s.show_trails and len(it["trail"]) > 1:
            cv2.polylines(img, [np.array(it["trail"], np.int32)], False, c, max(1, ep - 1), cv2.LINE_AA)
        if s.show_boxes:
            cv2.rectangle(img, (x1, y1), (x2, y2), c, ep, cv2.LINE_AA)
            morceaux = []
            if s.show_ids:
                morceaux.append(nom)
            if s.show_conf:
                morceaux.append(f"{it['conf']:.2f}")
            if it.get("couleur") and getattr(s, "show_colors", False):
                morceaux.append(it["couleur"])
            if it.get("extra"):
                morceaux.append(("| " if morceaux else "") + it["extra"])
            texte = getattr(s, "labels_persons", True) if it["cls"] == 0 else getattr(s, "labels_vehicles", True)
            if morceaux and texte:                   # option : boîte seule, sans texte, par classe
                _text(img, " ".join(morceaux), (x1, y1 - 2), (255, 255, 255), echelle, bg=c)

    for it, (couleur, texte) in relief:              # par-dessus tout le reste
        draw_focus(img, it, couleur, texte, ep, echelle)

    if hud:                                   # seulement pour les vidéos enregistrées (l'écran a son bandeau)
        draw_hud(img, hud)
    return img


def scale_items(items: list[dict], f: float) -> list[dict]:
    """Superpositions mises à l'échelle d'une image réduite."""
    if abs(f - 1.0) < 1e-3:
        return items
    return [{**it, "box": tuple(float(v) * f for v in it["box"]),
             "trail": [(int(x * f), int(y * f)) for x, y in (it.get("trail") or [])]} for it in items]


def fit(frame: np.ndarray, items: list[dict], max_w: int, max_h: int) -> tuple[np.ndarray, list[dict], float]:
    """Image réduite à la taille d'affichage et superpositions mises à la même échelle."""
    H, W = frame.shape[:2]
    f = min(1.0, max_w / max(W, 1), max_h / max(H, 1)) if max_w > 0 and max_h > 0 else 1.0
    if f < 0.9:
        frame = cv2.resize(frame, (max(1, int(round(W * f))), max(1, int(round(H * f)))), interpolation=cv2.INTER_AREA)
        return frame, scale_items(items, f), f
    return frame, items, 1.0


PLEIN = (0.0, 0.0, 1.0, 1.0)


def region_px(region, W: int, H: int) -> tuple[int, int, int, int]:
    """Région normalisée (x0, y0, x1, y1) en pixels entiers de l'image complète (au moins 2 x 2)."""
    x0, y0, x1, y1 = region
    px0, py0 = int(max(0.0, min(x0, 1.0)) * W), int(max(0.0, min(y0, 1.0)) * H)
    px1, py1 = int(round(max(0.0, min(x1, 1.0)) * W)), int(round(max(0.0, min(y1, 1.0)) * H))
    return px0, py0, max(px1, px0 + 2), max(py1, py0 + 2)


def crop_fit(frame: np.ndarray, items: list[dict], max_w: int, max_h: int, region=None):
    """Partie `region` de l'image (zoom), mise à la taille où elle sera affichée (agrandie si besoin), et
    superpositions transformées de la même façon. Renvoie (image, objets, geo) avec geo = (ox, oy, f, W, H)."""
    H, W = frame.shape[:2]
    if region is None or tuple(region) == PLEIN:
        img, its, f = fit(frame, items, max_w, max_h)
        return img, its, ((0, 0, f, W, H) if f != 1.0 else None)
    x0, y0, x1, y1 = region_px(region, W, H)
    crop = frame[y0:y1, x0:x1]
    cw, ch = x1 - x0, y1 - y0
    f = min(max_w / cw, max_h / ch) if max_w > 0 and max_h > 0 else 1.0
    f = min(f, 8.0)
    out_w, out_h = max(1, int(round(cw * f))), max(1, int(round(ch * f)))
    img = cv2.resize(crop, (out_w, out_h), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
    its = [{**it, "box": tuple((float(v) - (x0 if k % 2 == 0 else y0)) * f for k, v in enumerate(it["box"])),
            "trail": [(int((x - x0) * f), int((y - y0) * f)) for x, y in (it.get("trail") or [])]} for it in items]
    return img, its, (x0, y0, f, W, H)


def draw_fitted(frame: np.ndarray, items: list[dict], zones: SourceZones, s, line_counts: dict | None,
                max_w: int, max_h: int, focus=None, region=None) -> np.ndarray:
    """Comme draw(), mais l'image (ou la partie zoomée `region`) est d'abord mise à la taille où elle sera affichée.

    Épaisseurs et textes sont proportionnels à la largeur de l'image affichée : ils gardent la même taille à
    l'écran quel que soit le zoom, tandis que les objets grossissent (et retrouvent leurs infos s'ils étaient trop
    petits). Pour une fraction du calcul d'un dessin en pleine résolution suivi d'une réduction."""
    img, its, geo = crop_fit(frame, items, max_w, max_h, region)
    return draw(img, its, zones, s, None, line_counts, focus=focus, geo=geo, small_rule=True)


def thumbnail(frame: np.ndarray, items: list[dict], width: int = 240) -> np.ndarray:
    """Vignette de l'image complète pour la mini-carte du zoom, avec le contour des objets (1 px)."""
    H, W = frame.shape[:2]
    f = width / max(W, 1)
    img = cv2.resize(frame, (width, max(1, int(round(H * f)))), interpolation=cv2.INTER_AREA)
    for it in items:
        x1, y1, x2, y2 = [int(v * f) for v in it["box"]]
        cv2.rectangle(img, (x1, y1), (x2, y2), COUL_CLASSE.get(it["cls"], (200, 200, 200)), 1)
    return img


def draw_hud(img: np.ndarray, hud: dict) -> None:
    """Bandeau d'infos incrusté en haut de l'image (vidéos enregistrées)."""
    W = img.shape[1]
    echelle = 0.45 * max(W, 640) / 1280 + 0.15
    txt = (f"{time.strftime('%H:%M:%S')}  |  source {hud.get('fps_source', 0):.1f} i/s  |  analyse "
           f"{hud.get('fps_analyse', 0):.1f} i/s  |  latence {hud.get('latence_ms', 0):.0f} ms  |  ejectees "
           f"{100 * hud.get('drop', 0):.0f}%  |  personnes {hud.get('personnes', 0)}  vehicules {hud.get('vehicules', 0)}")
    if hud.get("retard_ms"):
        txt += f"  |  video retardee {hud['retard_ms'] / 1000:.1f} s (boites synchronisees)"
    cv2.rectangle(img, (0, 0), (W, int(26 * echelle / 0.6)), (15, 15, 15), -1)
    cv2.putText(img, ascii_(txt), (8, int(18 * echelle / 0.6)), cv2.FONT_HERSHEY_SIMPLEX, echelle, (230, 230, 230), 1, cv2.LINE_AA)
