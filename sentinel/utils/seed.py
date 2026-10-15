"""Reproductibilité.

À FAIRE : set_seed(seed) qui fixe random, numpy et torch (CPU + CUDA).

POURQUOI : sans graine fixée, deux entraînements identiques donnent des mAP différentes
et on ne peut plus comparer proprement n / s / m ou deux trackers.
"""


def set_seed(seed: int) -> None:
    raise NotImplementedError
