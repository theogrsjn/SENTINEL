"""Métriques de ré-identification : Rank-1 et mAP Re-ID.

À FAIRE : evaluate_reid(query_feats, gallery_feats, query_ids, gallery_ids, query_cams, gallery_cams) -> dict
avec "rank1" et "mAP".

PRINCIPE : pour chaque requête, classer la galerie par similarité décroissante ;
- Rank-1 = part des requêtes dont le premier résultat est le bon véhicule ;
- mAP = moyenne, sur les requêtes, de la précision moyenne du classement (toutes les bonnes images comptent).

PIÈGE DU PROTOCOLE STANDARD : pour chaque requête, retirer de la galerie les images du MÊME véhicule vues par la
MÊME caméra (sinon la tâche est trop facile). Vérifiez le protocole exact de VeRi-776.
RAPPEL : cette mAP n'est PAS la mAP de détection. Ne jamais les mélanger.

Écrivez ce module vous-mêmes : c'est court, et il se vérifie avec de très petits exemples faits à la main
(voir tests/test_reid_metrics.py).
"""


def evaluate_reid(query_feats, gallery_feats, query_ids, gallery_ids, query_cams, gallery_cams) -> dict:
    raise NotImplementedError
