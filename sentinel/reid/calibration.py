"""Calibration du seuil de similarité (« est-ce le même véhicule ? »).

À FAIRE : choose_threshold(similarities, same_vehicle_labels, max_false_match_rate) -> float.
- On dispose de paires de véhicules avec leur similarité cosinus et l'indication « même véhicule » ou non (jeu de VALIDATION).
- On balaye le seuil (courbe ROC : taux de bonnes ré-identifications contre taux de fausses ré-identifications)
  et on retient le seuil qui respecte un taux de fausse identification maximal accepté.

POURQUOI : le seuil n'est pas universel. Trop bas : fausses alertes (l'objectif central du projet est de ne PAS
saturer l'opérateur). Trop haut : véhicules manqués. À régler sur la validation, jamais sur le test.
"""


def choose_threshold(similarities, same_vehicle_labels, max_false_match_rate: float) -> float:
    raise NotImplementedError
