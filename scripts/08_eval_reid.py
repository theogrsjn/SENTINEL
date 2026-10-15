"""Étape 8 : évaluer la ré-identification (Rank-1, mAP Re-ID) et ajouter le résultat au CSV.

Appeler sentinel.reid.metrics sur les embeddings de l'étape 7. Penser à évaluer :
1. le modèle pré-entraîné sans fine-tuning (référence) ;
2. le modèle fine-tuné sur VeRi-776 ;
3. le transfert VeRi-776 -> CityFlow (écart de domaine).
"""


def main() -> None:
    raise NotImplementedError


if __name__ == "__main__":
    main()
