"""Règle d'alerte « N passages en T minutes » (SF1.9 : réapparition anormale d'un véhicule).

À FAIRE : should_alert(passage_timestamps, now_ts, min_passages, window_minutes) -> bool.

CONSIGNE IMPORTANTE : écrivez-la comme une FONCTION PURE. Elle reçoit les horodatages (en secondes) des passages
déjà enregistrés d'un même véhicule et l'instant courant, et renvoie vrai/faux. Elle ne lit JAMAIS l'horloge du
système. POURQUOI : elle se teste alors avec de fausses dates, sans GPU ni vidéo (tests/test_reid_rules.py).

Questions à trancher en équipe (et à documenter) :
- le passage en cours compte-t-il dans le total ?
- la fenêtre est-elle glissante (les N derniers passages tiennent-ils en T minutes ?) ?
- que faire des horodatages en désordre ?
- une alerte déjà levée doit-elle être répétée à chaque nouveau passage ?
"""


def should_alert(passage_timestamps: list[float], now_ts: float, min_passages: int, window_minutes: float) -> bool:
    raise NotImplementedError
