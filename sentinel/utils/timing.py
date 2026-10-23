"""Mesure de latence propre (sert aux phases 2, 3 et 5).

À FAIRE : un petit chronomètre qui
- fait un warm-up (quelques inférences ignorées),
- mesure séparément prétraitement / inférence / post-traitement,
- renvoie p50 et p95 (pas la moyenne),
- appelle torch.cuda.synchronize() avant de lire l'horloge.

POURQUOI : le GPU est asynchrone. Sans synchronize, on mesure le temps de LANCER le calcul,
pas de le FAIRE, et la contrainte « moins de 100 ms par image » n'est plus vérifiable.
"""


def measure_latency(fn, n_warmup: int = 10, n_runs: int = 100) -> dict:
    """Doit renvoyer {"p50_ms": ..., "p95_ms": ...}."""
    raise NotImplementedError
