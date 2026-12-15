"""Petits composants réutilisables : cartes de statistiques, pastilles d'état, formatage."""
from __future__ import annotations

import json
import time

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

ETATS = {
    "connexion": ("Connexion…", "#d29922"), "reconnexion": ("Reconnexion…", "#d29922"), "en_cours": ("En direct", "#3fb950"),
    "erreur": ("Erreur", "#f85149"), "termine": ("Terminé", "#8b949e"), "arrete": ("Arrêté", "#8b949e"),
    "pause": ("Analyse en pause", "#58a6ff"),
}

TYPES_EVT = {
    "intrusion": "Intrusion en zone interdite", "stationnement": "Stationnement prolongé", "maraudage": "Maraudage",
    "affluence": "Affluence", "franchissement": "Franchissement de ligne", "retour_vehicule": "Véhicule déjà vu",
    "flux_perdu": "Perte du flux", "flux_retabli": "Flux rétabli", "objet_suivi": "Objet suivi repéré",
    "personnalisee": "Alerte personnalisée",
}

# gravité : 3 critique, 2 attention, 1 information utile, 0 simple trace
GRAVITE_EVT = {"intrusion": 3, "flux_perdu": 3, "maraudage": 2, "stationnement": 2, "affluence": 2, "objet_suivi": 2,
               "retour_vehicule": 1, "franchissement": 0, "flux_retabli": 0, "personnalisee": 2}
GRAVITES = {3: ("Critique", "#f85149"), 2: ("Attention", "#d29922"), 1: ("Info", "#58a6ff"), 0: ("Trace", "#8b949e")}
_CLES = {"duree_s": "durée", "seuil_s": "seuil", "seuil": "seuil", "personnes": "personnes", "sens": "sens",
         "present_s": "présent depuis", "gid": "identité", "couleur": "couleur", "message": "message",
         "similarite": "similarité", "passages": "passages", "precedent": "précédent passage",
         "source_precedente": "source précédente", "vitesse_kmh": "vitesse", "total": "total sur la ligne",
         "coupure_s": "coupure", "zone": "zone", "objets": "objets", "condition": "condition"}


def gravite(e: dict) -> int:
    """Gravité d'un événement : fixe pour la plupart des types, selon l'intensité pour les alertes graduées
    (affluence, stationnement, maraudage : orange au seuil, rouge quand il est largement dépassé)."""
    t = e.get("type", "")
    base = GRAVITE_EVT.get(t, 1)
    d = event_details(e)
    try:
        if d.get("gravite"):                                 # gravité fixée dans l'éditeur des alertes
            return max(0, min(3, int(d["gravite"])))
    except (TypeError, ValueError):
        pass
    if t not in ("affluence", "stationnement", "maraudage"):
        return base
    try:
        if d.get("niveau") is not None:
            return max(2, min(3, int(d["niveau"])))
        if t == "affluence" and d.get("seuil"):              # anciens événements, sans niveau enregistré
            return 3 if float(d["personnes"]) >= 1.5 * float(d["seuil"]) else 2
        if d.get("seuil_s"):
            return 3 if float(d["duree_s"]) >= 3 * float(d["seuil_s"]) else 2
    except (TypeError, ValueError, KeyError):
        pass
    return base


def event_details(e: dict) -> dict:
    d = e.get("details_json")
    if isinstance(d, dict):
        return d
    try:
        d = json.loads(d or "{}")
    except (TypeError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _objet(e: dict, d: dict) -> str:
    """« Personne P12 (P#4) » / « Véhicule V7 #3, rouge » — vide pour les événements sans objet."""
    typ, oid = (e.get("objet_type") or "").strip(), (e.get("objet_id") or "").strip()
    if typ in ("", "—", "?"):
        return ""
    txt = typ[:1].upper() + typ[1:] + (f" {oid}" if oid not in ("", "—") else "")
    plus = []
    if d.get("gid") is not None:
        plus.append(f"{'P' if typ == 'personne' else 'V'}#{d['gid']}")
    if d.get("couleur"):
        plus.append(str(d["couleur"]))
    return txt + (f" ({', '.join(plus)})" if plus else "")


def describe_event(e: dict) -> str:
    """Phrase lisible décrivant l'événement (tableau, aperçu, fenêtre d'alerte). Ne renvoie jamais une chaîne vide."""
    d = event_details(e)
    t, regle = e.get("type", ""), (e.get("regle") or "").strip()
    obj = _objet(e, d) or "Un objet"
    dur = d.get("duree_s")
    depuis = f" depuis {duree(dur)}" if dur is not None else ""
    seuil_s = f" (seuil {duree(d['seuil_s'])})" if d.get("seuil_s") is not None else ""
    if t == "intrusion":
        txt = f"{obj} est entré dans la zone interdite « {d.get('zone') or regle or '?'} »"
    elif t == "stationnement":
        txt = (f"{obj} est immobile{depuis}{seuil_s}" if regle in ("", "véhicule immobile")
               else f"{obj} stationne{depuis} dans la zone « {regle} »{seuil_s}")
    elif t == "maraudage":
        txt = (f"{obj} reste immobile{depuis}{seuil_s}" if regle in ("", "personne immobile")
               else f"{obj} s'attarde{depuis} dans la zone « {regle} »{seuil_s}")
    elif t == "affluence":
        n, s = d.get("personnes", "?"), d.get("seuil")
        lieu = "à l'image" if regle in ("", "toute l'image") else f"dans la zone « {regle} »"
        txt = (("Affluence très élevée : " if gravite(e) >= 3 else "") + f"{n} personnes {lieu}"
               + (f" (seuil {s})" if s is not None else ""))
    elif t == "franchissement":
        txt = f"{obj} a franchi la ligne « {regle or '?'} »" + (f" dans le sens {d['sens']}" if d.get("sens") else "")
        if d.get("vitesse_kmh"):
            txt += f" à environ {d['vitesse_kmh']} km/h"
        if d.get("total"):
            txt += f" — {d['total']}e passage dans ce sens"
    elif t == "retour_vehicule":
        nom = regle or (f"véhicule #{d['gid']}" if d.get("gid") is not None else "un véhicule")
        txt = f"{nom[:1].upper() + nom[1:]} est de retour"
        if d.get("passages"):
            txt += f" ({d['passages']}e passage)"
        if d.get("precedent"):
            txt += f" — vu le {d['precedent']}" + (f" sur {d['source_precedente']}" if d.get("source_precedente") else "")
        if d.get("similarite") is not None:
            try:
                txt += f", ressemblance {float(d['similarite']):.0%}"
            except (TypeError, ValueError):
                pass
    elif t == "flux_perdu":
        txt = "Le flux vidéo s'est interrompu" + (f" : {d['message']}" if d.get("message") else "")
    elif t == "flux_retabli":
        txt = "Le flux vidéo est rétabli" + (f" après {duree(d['coupure_s'])} de coupure" if d.get("coupure_s") else "")
    elif t == "objet_suivi":
        txt = f"Objet suivi repéré : {regle or obj}"
    elif t == "personnalisee":
        qui = _objet(e, d)
        txt = f"« {regle or 'Alerte'} »" + (f" — {qui}" if qui else "") + (f" : {d['condition']}" if d.get("condition") else "")
        if d.get("objets") is not None:
            txt += f" — {d['objets']} " + ("véhicules" if d.get("lents") is not None else "objets")
            if d.get("lents") is not None:
                txt += f", dont {d['lents']} % à l'arrêt ou au pas"
        if dur is not None:
            txt += f" — depuis {duree(dur)}"
        if d.get("vitesse_kmh"):
            txt += f" — environ {d['vitesse_kmh']} km/h"
        if d.get("sens"):
            txt += f" — sens {d['sens']}"
    else:
        txt = TYPES_EVT.get(t, t or "Événement") + (f" — {regle}" if regle else "")
    if t in ("stationnement", "maraudage") and gravite(e) >= 3:
        txt = "Durée très longue : " + txt[:1].lower() + txt[1:]
    if t in ("intrusion", "franchissement", "stationnement", "maraudage") and d.get("present_s") and dur is None:
        txt += f" (présent depuis {duree(d['present_s'])})"
    connus = {"zone", "duree_s", "seuil_s", "seuil", "personnes", "sens", "present_s", "gid", "couleur", "message",
              "similarite", "passages", "precedent", "source_precedente", "vitesse_kmh", "total", "coupure_s",
              "niveau", "gravite", "popup", "son", "objets", "condition", "lents"}
    autres = [f"{_CLES.get(k, k)} : {v}" for k, v in d.items() if k not in connus]
    return txt + (f" · {', '.join(autres)}" if autres else "")


def hms(t: float | None, date: bool = False) -> str:
    if not t:
        return "—"
    return time.strftime("%d/%m %H:%M:%S" if date else "%H:%M:%S", time.localtime(t))


def duree(s: float | None) -> str:
    if s is None:
        return "—"
    s = int(round(s))
    return f"{s // 3600} h {s % 3600 // 60:02d} min" if s >= 3600 else (f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s")


def dot_icon(color: str, size: int = 12) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


def swatch_icon(bgr: tuple[int, int, int], size: int = 14) -> QIcon:
    b, g, r = bgr
    pm = QPixmap(size, size)
    pm.fill(QColor(r, g, b))
    return QIcon(pm)


class StatCard(QFrame):
    """Carte « grand chiffre + titre »."""

    def __init__(self, title: str, value: str = "—", tooltip: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(0)
        self.t = QLabel(title)
        self.t.setObjectName("cardTitle")
        self.v = QLabel(value)
        self.v.setObjectName("cardValue")
        lay.addWidget(self.t)
        lay.addWidget(self.v)
        if tooltip:
            self.setToolTip(tooltip)

    def set(self, value, color: str | None = None) -> None:
        self.v.setText(str(value))
        self.v.setStyleSheet(f"color: {color};" if color else "")


class MiniStat(QFrame):
    """Petite carte compacte : titre discret au-dessus, valeur en gras."""

    def __init__(self, title: str, value: str = "—", tooltip: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("mini")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 5)
        lay.setSpacing(0)
        self.t = QLabel(title)
        self.t.setObjectName("miniTitle")
        self.v = QLabel(value)
        self.v.setObjectName("miniValue")
        for l in (self.t, self.v):                 # le texte est rogné plutôt que d'élargir le bloc
            l.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            l.setMinimumWidth(0)
        self.setMinimumWidth(60)
        if not tooltip:
            self.setToolTip(title)
        lay.addWidget(self.t)
        lay.addWidget(self.v)
        if tooltip:
            self.setToolTip(tooltip)

    def set(self, value, color: str | None = None) -> None:
        self.v.setText(str(value))
        self.v.setStyleSheet(f"color: {color};" if color else "")


class StateBadge(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.set_state("arrete")

    def set_state(self, state: str, msg: str = "") -> None:
        txt, col = ETATS.get(state, (state, "#8b949e"))
        self.setText(f"● {txt}")
        self.setStyleSheet(f"color: {col}; font-weight: 600;")
        self.setToolTip(msg)


def hbox(*widgets, margins=0, spacing=6) -> QWidget:
    w = QWidget()
    l = QHBoxLayout(w)
    l.setContentsMargins(margins, margins, margins, margins)
    l.setSpacing(spacing)
    for x in widgets:
        if x == "stretch":
            l.addStretch(1)
        else:
            l.addWidget(x)
    return w


class FlowLayout(QLayout):
    """Disposition qui passe à la ligne quand la largeur manque (barres de filtres dans une colonne étroite)."""

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._sp = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, r) -> None:
        super().setGeometry(r)
        self._do(r, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do(self, r, test: bool) -> int:
        x, y, ligne = r.x(), r.y(), 0
        for it in self._items:
            hint = it.sizeHint()
            nx = x + hint.width() + self._sp
            if nx - self._sp > r.right() and ligne > 0:
                x, y = r.x(), y + ligne + self._sp
                nx, ligne = x + hint.width() + self._sp, 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x, ligne = nx, max(ligne, hint.height())
        return y + ligne - r.y()
