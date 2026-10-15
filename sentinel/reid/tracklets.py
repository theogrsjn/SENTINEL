"""Du suivi (phase 2) à un embedding par piste, et notion de « passage ».

À FAIRE :
- aggregate_track_embedding(embeddings, method) : combine les embeddings d'UNE piste en un seul vecteur
  (moyenne puis RE-NORMALISATION, ou K meilleures images).
- is_track_finished(last_seen_ts, now_ts, lost_after_s) : une piste est terminée quand le véhicule n'a pas été vu
  depuis un certain délai ; sa fin = UN passage.

POURQUOI un embedding par piste : un véhicule arrêté 10 secondes à 30 images/seconde serait sinon compté
comme 300 passages, et la règle « 3 passages en 30 minutes » n'aurait plus aucun sens.

POINTS D'ATTENTION : ne gardez pour la moyenne que des recadrages de bonne qualité (boîte assez grande, pas coupée
par le bord) : un seul mauvais recadrage peut déplacer la moyenne.
"""


def aggregate_track_embedding(embeddings, method: str = "mean"):
    raise NotImplementedError


def is_track_finished(last_seen_ts: float, now_ts: float, lost_after_s: float) -> bool:
    raise NotImplementedError
