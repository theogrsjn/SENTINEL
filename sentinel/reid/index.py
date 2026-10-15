"""Mémoire des embeddings de véhicules (SF1.5, stockage SF3.3).

À FAIRE : une classe EmbeddingIndex qui enveloppe FAISS.
- __init__(dim) : index EXACT de type « produit scalaire » (vecteurs normalisés => similarité cosinus).
- add(vector, metadata) : ajoute un vecteur et ses métadonnées (caméra, horodatage, identifiant de piste, chemin du recadrage).
- search(vector, k) : renvoie les k plus proches avec leur similarité ET leurs métadonnées.
- __len__ : nombre de vecteurs mémorisés.

POINTS D'ATTENTION :
- FAISS ne stocke QUE les vecteurs : conservez les métadonnées à côté, alignées sur l'ordre d'insertion ;
- ne cherchez jamais dans un index vide (cas à gérer) ;
- ne passez à un index approché (IVF, HNSW) que si le volume l'exige : l'exact suffit pour des milliers de véhicules.

POURQUOI une classe : plus tard, la même interface pourra être branchée sur PostgreSQL pour les métadonnées sans
toucher au reste du code.
"""


class EmbeddingIndex:
    def __init__(self, dim: int):
        raise NotImplementedError

    def add(self, vector, metadata: dict) -> int:
        """Ajoute un vecteur normalisé et renvoie son numéro dans l'index."""
        raise NotImplementedError

    def search(self, vector, k: int = 5) -> list[dict]:
        raise NotImplementedError

    def __len__(self) -> int:
        raise NotImplementedError
