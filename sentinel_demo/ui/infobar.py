"""Bandeau d'informations au-dessus de la vidéo (pendant de la barre de lecture en bas), toujours affiché.

Il montre la source sélectionnée : nom et état, images reçues / analysées par seconde, latence,
images éjectées, personnes et véhicules présents, et le retard d'affichage en mode synchronisé.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

from .style import current
from .widgets import ETATS


class _Chip(QLabel):
    def __init__(self, tip: str = ""):
        super().__init__("—")
        self.setObjectName("infoChip")
        self.setToolTip(tip)
        self.setTextFormat(Qt.TextFormat.RichText)

    def set(self, label: str, value: str, color: str | None = None) -> None:
        c = color or current("text")
        self.setText(f"<span style='color:{current('muted')}'>{label}</span> "
                     f"<span style='color:{c}; font-weight:600'>{value}</span>")


class InfoBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("infobar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 5, 12, 5)
        lay.setSpacing(6)
        self.dot = QLabel("●")
        self.name = QLabel("Aucune source")
        self.name.setObjectName("infoName")
        self.state = QLabel("")
        self.state.setObjectName("infoState")
        lay.addWidget(self.dot)
        lay.addWidget(self.name)
        lay.addWidget(self.state)
        lay.addStretch(1)
        self.c_src = _Chip("Images reçues de la source par seconde")
        self.c_ana = _Chip("Images analysées par seconde (détection + suivi)")
        self.c_lat = _Chip("Latence capture → affichage (médiane)")
        self.c_drop = _Chip("Images remplacées par une plus récente avant analyse (voulu : pas de retard cumulé)")
        self.c_pers = _Chip("Personnes présentes")
        self.c_veh = _Chip("Véhicules présents")
        self.c_delay = _Chip("Mode synchronisé : la vidéo est retardée de cette durée pour que les boîtes collent aux objets")
        self.chips = [self.c_src, self.c_ana, self.c_lat, self.c_drop, self.c_pers, self.c_veh, self.c_delay]
        for i, c in enumerate(self.chips):
            if i:
                sep = QLabel("·")
                sep.setObjectName("infoSep")
                lay.addWidget(sep)
            lay.addWidget(c)
        self._m: dict | None = None
        self._delay: float | None = None
        # masquées en premier quand la place manque (la vidéo ne doit jamais être poussée hors de l'écran)
        self._ordre_masquage = [self.c_delay, self.c_src, self.c_lat, self.c_drop, self.state,
                                self.c_pers, self.c_veh, self.c_ana]
        self._voulu: dict = {}
        self.update_source(None)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, super().minimumSizeHint().height())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def _show(self, w, on: bool) -> None:
        """Visibilité « voulue » (selon les données) ; _fit masque en plus ce qui ne tient pas."""
        self._voulu[w] = on
        w.setVisible(on)

    def _fit(self) -> None:
        for w, on in self._voulu.items():
            w.setVisible(on)
        lay = self.layout()
        self._seps()
        for w in self._ordre_masquage:
            lay.invalidate()
            if lay.sizeHint().width() <= self.width():
                break
            if not w.isHidden():
                w.setVisible(False)
                self._seps()

    def _seps(self) -> None:
        """Un point de séparation seulement entre deux pastilles visibles."""
        lay = self.layout()
        prec = False
        for i in range(lay.count()):
            w = lay.itemAt(i).widget()
            if w is None:
                continue
            if w.objectName() == "infoSep":
                suiv = next((lay.itemAt(j).widget() for j in range(i + 1, lay.count())
                             if lay.itemAt(j).widget() is not None and lay.itemAt(j).widget().objectName() == "infoChip"),
                            None)
                w.setVisible(prec and suiv is not None and self._voulu.get(suiv, False) and not suiv.isHidden())
            elif w.objectName() == "infoChip":
                prec = prec or not w.isHidden()

    def update_source(self, m: dict | None, delay_s: float | None = None) -> None:
        """m = mesures de la source sélectionnée (voir SentinelCore._tick), None si aucune."""
        self._m, self._delay = m, delay_s
        on = m is not None
        for c in self.chips:
            self._show(c, on)
        self._show(self.state, on)
        if not on:
            self.dot.setStyleSheet(f"color: {current('muted')};")
            self.name.setText("Aucune source sélectionnée")
            self.state.setText("")
            self._fit()
            return
        etat = "pause" if m.get("pause") else m.get("etat", "")
        txt, col = ETATS.get(etat, (etat, current("muted")))
        self.dot.setStyleSheet(f"color: {col};")
        self.name.setText(m.get("nom", ""))
        self.state.setText(txt + ("  ⏺ REC" if m.get("enregistrement") else ""))
        self.state.setStyleSheet(f"color: {col};")
        lat = (m.get("latences") or {}).get("bout_en_bout", (None, None))[0]
        drop = 100 * m.get("drop", 0)
        self.c_src.set("Source", f"{m.get('fps_source', 0):.1f} i/s")
        self.c_ana.set("Analyse", f"{m.get('fps_analyse', 0):.1f} i/s")
        self.c_lat.set("Latence", f"{lat:.0f} ms" if lat else "—", current("warn") if lat and lat > 500 else None)
        self.c_drop.set("Éjectées", f"{drop:.0f} %", current("warn") if drop > 50 else None)
        self.c_pers.set("🚶", str(m.get("personnes", 0)))
        self.c_veh.set("🚗", str(m.get("vehicules", 0)))
        if delay_s:
            self.c_delay.set("Retard affichage", f"{delay_s:.1f} s")
        self._show(self.c_delay, bool(delay_s))
        self._fit()
