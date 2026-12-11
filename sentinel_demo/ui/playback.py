"""Barre de lecture sous la vidéo : retour arrière dans les images analysées, pause, vitesse, direct.

Chaque source garde en mémoire ses dernières images analysées (JPEG de l'image BRUTE, 960 px de large, durée
réglable dans Paramètres → Affichage) avec, à part, les boîtes de chaque image. Les boîtes ne sont donc pas
incrustées dans la vidéo : la relecture peut se faire avec ou sans boîtes, avec ou sans mise en relief (boutons de
la barre), et les fiches des objets y retrouvent les moments où chaque objet était visible.
La barre est une timeline générale : elle pilote toutes les sources en même temps (même instant, même vitesse,
même pause), les horodatages étant communs. L'analyse, elle, continue toujours en direct.
"""
from __future__ import annotations

import bisect
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QToolButton

from .icons import icon
from .style import current

MAX_OCTETS = 120 * 1024 * 1024          # par source
VITESSES = [0.25, 0.5, 1.0, 1.5, 2.0, 4.0, 8.0]


def _mmss(s: float) -> str:
    s = max(0, int(round(s)))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class FrameBuffer:
    """Images de relecture d'une source : horodatages + ReplayFrame (image brute + boîtes)."""

    def __init__(self):
        self.t: list[float] = []
        self.data: list = []
        self.octets = 0
        self.dropped_until = 0.0            # instant avant lequel les images ont été oubliées (mémoire pleine)

    def add(self, t: float, frame, seconds: float) -> None:
        if self.t and t <= self.t[-1]:
            t = self.t[-1] + 1e-3
        self.t.append(t)
        self.data.append(frame)
        self.octets += frame.nbytes
        n = 0
        while n < len(self.t) - 1 and (self.t[n] < t - seconds or self.octets > MAX_OCTETS):
            self.octets -= self.data[n].nbytes
            n += 1
        if n:
            self.dropped_until = self.t[n - 1]
            del self.t[:n]
            del self.data[:n]

    @property
    def start(self) -> float:
        return self.t[0] if self.t else 0.0

    @property
    def end(self) -> float:
        return self.t[-1] if self.t else 0.0

    def index_at(self, t: float) -> int:
        return max(0, min(len(self.t) - 1, bisect.bisect_right(self.t, t) - 1))

    def range(self, t0: float, t1: float) -> list[tuple[float, object]]:
        """Images entre t0 et t1 (références : elles restent valides même si la mémoire avance)."""
        i = bisect.bisect_left(self.t, t0)
        j = bisect.bisect_right(self.t, t1)
        return list(zip(self.t[i:j], self.data[i:j]))


@dataclass
class _State:
    buf: FrameBuffer = field(default_factory=FrameBuffer)
    live: bool = True
    playing: bool = True
    pos: float = 0.0
    shown: int = -1
    shown_frame: object = None


class PlaybackController(QObject):
    """Mémoire et lecture par source. show_frame(sid, image) : image à afficher pour une source en relecture.

    `render(frame, overlays, highlight)` dessine une image de relecture (fourni par le cœur) ; `overlays` et
    `highlight` sont les calques choisis dans la barre (boîtes, mise en relief)."""
    show_frame = Signal(int, object)
    changed = Signal(int)                 # état d'une source modifié (direct / relecture / vitesse…)

    def __init__(self, settings, parent=None, render=None):
        super().__init__(parent)
        self.settings = settings
        self.render = render
        self.overlays = True                  # boîtes, textes, trajectoires et zones en relecture
        self.highlight = True                 # mise en relief des objets suivis en relecture
        self.st: dict[int, _State] = {}
        self.speed = 1.0                      # vitesse de relecture, commune à toutes les sources
        self._last = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def state(self, sid: int | None) -> _State | None:
        return self.st.get(sid) if sid is not None else None

    def push(self, sid: int, t: float, frame) -> None:
        s = self.st.setdefault(sid, _State())
        s.buf.add(t, frame, max(5.0, float(self.settings.timeshift_s)))

    def set_layers(self, overlays: bool | None = None, highlight: bool | None = None) -> None:
        """Calques de la relecture : les images en cours de relecture sont redessinées tout de suite."""
        if overlays is not None:
            self.overlays = overlays
        if highlight is not None:
            self.highlight = highlight
        self.refresh_frames()

    def refresh_frames(self) -> None:
        for sid, s in self.st.items():
            if not s.live and s.buf.t:
                self._show(sid, s, force=True)

    def image(self, frame) -> QImage | None:
        if self.render is not None:
            return self.render(frame, self.overlays, self.highlight)
        img = QImage()
        img.loadFromData(frame.jpeg, "JPG")
        return img

    def shown_frame(self, sid: int):
        """Image de relecture affichée pour une source (None en direct)."""
        s = self.st.get(sid)
        return s.shown_frame if s is not None and not s.live else None

    def drop(self, sid: int) -> None:
        self.st.pop(sid, None)

    def clear(self) -> None:
        """Vide la mémoire de relecture de toutes les sources (effacement des données) et revient au direct."""
        for sid in list(self.st):
            self.st[sid] = _State()
            self.changed.emit(sid)

    def is_live(self, sid: int) -> bool:
        s = self.st.get(sid)
        return s is None or s.live

    # ------------------------------------------------------------ commandes
    def go_live(self, sid: int) -> None:
        s = self.st.get(sid)
        if s and not s.live:
            s.live, s.playing, s.shown, s.shown_frame = True, True, -1, None
            self.changed.emit(sid)

    def seek(self, sid: int, t: float, playing: bool | None = None) -> None:
        s = self.st.get(sid)
        if not s or not s.buf.t:
            return
        s.pos = min(max(t, s.buf.start), s.buf.end)
        s.live = False
        if playing is not None:
            s.playing = playing
        self._show(sid, s, force=True)
        self.changed.emit(sid)

    def step(self, sid: int, dt: float) -> None:
        s = self.st.get(sid)
        if not s or not s.buf.t:
            return
        base = s.buf.end if s.live else s.pos
        if s.live and dt > 0:
            return
        if not s.live and base + dt >= s.buf.end:
            self.go_live(sid)
            return
        self.seek(sid, base + dt)

    def toggle_play(self, sid: int) -> None:
        s = self.st.get(sid)
        if not s or not s.buf.t:
            return
        if s.live:                                   # pause en direct : on fige l'image courante
            self.seek(sid, s.buf.end, playing=False)
        else:
            s.playing = not s.playing
            self.changed.emit(sid)

    def set_speed(self, sid: int | None, v: float) -> None:
        """Vitesse gardée même en direct. En direct, une vitesse < ×1 lance un ralenti à partir de maintenant ;
        une vitesse > ×1 s'appliquera à la prochaine relecture (on ne peut pas aller plus vite que le direct)."""
        self.speed = v
        s = self.st.get(sid) if sid is not None else None
        if s and s.live and v < 1.0 and s.buf.t:
            self.seek(sid, s.buf.end, playing=True)
        for k in self.st:
            self.changed.emit(k)

    # ------------------------------------------------------------ timeline générale (toutes les sources)
    def _avec_images(self) -> list[tuple[int, _State]]:
        return [(sid, s) for sid, s in self.st.items() if s.buf.t]

    def span(self) -> tuple[float, float] | None:
        """Début et fin de la mémoire commune (union des mémoires des sources), None sans image."""
        st = self._avec_images()
        if not st:
            return None
        return min(s.buf.start for _, s in st), max(s.buf.end for _, s in st)

    def all_live(self) -> bool:
        return all(s.live for _, s in self._avec_images())

    def any_playing(self) -> bool:
        """En relecture : au moins une source avance (sinon tout est en pause)."""
        st = [s for _, s in self._avec_images() if not s.live]
        return not st or any(s.playing for s in st)

    def position(self) -> float:
        """Instant affiché par la timeline : celui des sources en relecture (elles sont synchronisées)."""
        st = self._avec_images()
        rel = [s.pos for _, s in st if not s.live]
        if rel:
            return max(rel)
        sp = self.span()
        return sp[1] if sp else 0.0

    def go_live_all(self) -> None:
        for sid in list(self.st):
            self.go_live(sid)

    def seek_all(self, t: float, playing: bool | None = None) -> None:
        for sid, _s in self._avec_images():
            self.seek(sid, t, playing)

    def step_all(self, dt: float) -> None:
        sp = self.span()
        if sp is None or (self.all_live() and dt > 0):
            return
        base = sp[1] if self.all_live() else self.position()
        if base + dt >= sp[1]:
            self.go_live_all()
        else:
            self.seek_all(base + dt)

    def toggle_play_all(self) -> None:
        st = self._avec_images()
        if not st:
            return
        if self.all_live():                          # pause en direct : chaque source fige son image courante
            for sid, s in st:
                self.seek(sid, s.buf.end, playing=False)
            return
        jouer = not self.any_playing()
        t = self.position()
        for sid, s in st:
            if s.live:                               # une source revenue au direct rejoint la relecture commune
                self.seek(sid, t, playing=jouer)
            else:
                s.playing = jouer
                self.changed.emit(sid)

    def set_speed_all(self, v: float) -> None:
        self.speed = v
        if v < 1.0 and self.all_live():
            for sid, s in self._avec_images():
                self.seek(sid, s.buf.end, playing=True)
        for k in self.st:
            self.changed.emit(k)

    # ------------------------------------------------------------ lecture
    def _show(self, sid: int, s: _State, force: bool = False) -> None:
        i = s.buf.index_at(s.pos)
        fr = s.buf.data[i]
        if force or fr is not s.shown_frame:
            s.shown, s.shown_frame = i, fr
            img = self.image(fr)
            if img is not None:
                self.show_frame.emit(sid, img)

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = now - self._last, now
        for sid, s in self.st.items():
            if s.live or not s.buf.t:
                continue
            if s.pos < s.buf.start:                  # la mémoire a avancé sous la position (pause longue)
                s.pos = s.buf.start
            if s.playing:
                s.pos += dt * self.speed
                if s.pos >= s.buf.end:
                    self.go_live(sid)
                    continue
            self._show(sid, s)


class PlaybackBar(QFrame):
    """Timeline générale sous la mosaïque : [PAUSE générale] · reculer · lecture/pause · avancer · curseur · temps ·
    vitesse · Direct. Chaque commande s'applique à toutes les sources ouvertes en même temps."""
    global_pause = Signal(bool)          # True : analyse et vidéo arrêtées pour toutes les sources

    def __init__(self, ctrl: PlaybackController, parent=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self.sid: int | None = None
        self._dragging = False
        self._global = False
        self._icon_state: tuple | None = None
        self.setObjectName("playbar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(6)

        self.b_global = QPushButton("PAUSE")
        self.b_global.setObjectName("bigPause")
        self.b_global.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_global.setIconSize(QSize(16, 16))
        self.b_global.setToolTip("Arrête l'analyse des modèles et fige la vidéo de toutes les sources")
        self.b_global.clicked.connect(lambda: self.set_global(not self._global, emit=True))
        lay.addWidget(self.b_global)
        sep = QFrame()
        sep.setObjectName("vsep")
        sep.setFixedSize(1, 24)
        lay.addSpacing(4)
        lay.addWidget(sep)
        lay.addSpacing(4)

        def btn(name, tip, slot, obj="playBtn", taille=16):
            b = QToolButton()
            b.setObjectName(obj)
            b.setIconSize(QSize(taille, taille))
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            b.setProperty("ico", name)
            lay.addWidget(b)
            return b

        self.b_back = btn("back", "Reculer de 10 s (toutes les vidéos)", lambda: self._do(lambda: self.ctrl.step_all(-10)))
        self.b_play = btn("pause", "Pause / lecture de toutes les vidéos (l'analyse continue en direct)",
                          lambda: self._do(self.ctrl.toggle_play_all), "playMain", 16)
        self.b_fwd = btn("forward", "Avancer de 10 s (toutes les vidéos)", lambda: self._do(lambda: self.ctrl.step_all(10)))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setObjectName("playSlider")
        self.slider.setRange(0, 1000)
        self.slider.setToolTip("Timeline générale : position commune à toutes les vidéos dans les images gardées en mémoire")
        self.slider.sliderPressed.connect(self._press)
        self.slider.sliderMoved.connect(self._move)
        self.slider.sliderReleased.connect(self._release)
        lay.addWidget(self.slider, 1)
        self.time = QLabel("—")
        self.time.setObjectName("playTime")
        self.time.setMinimumWidth(0)
        self.time.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.slider.setMinimumWidth(60)
        self.time.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.time)
        self.speed = QComboBox()
        self.speed.setObjectName("compact")
        for v in VITESSES:
            self.speed.addItem(f"×{v:g}", v)
        self.speed.setCurrentIndex(VITESSES.index(1.0))
        self.speed.setToolTip("Vitesse de relecture (au-delà de ×1, la relecture rattrape le direct)")
        self.speed.currentIndexChanged.connect(self._speed_changed)
        lay.addWidget(self.speed)
        # calques de la relecture : la vidéo gardée en mémoire est brute, les boîtes sont ajoutées à la lecture
        self.b_boxes = QToolButton()
        self.b_boxes.setObjectName("playToggle")
        self.b_boxes.setText("▭ Boîtes")
        self.b_boxes.setCheckable(True)
        self.b_boxes.setChecked(ctrl.overlays)
        self.b_boxes.setToolTip("Relecture avec ou sans les boîtes, textes, trajectoires et zones "
                                "(la vidéo en mémoire est brute : rien n'est incrusté)")
        self.b_boxes.toggled.connect(lambda on: self.ctrl.set_layers(overlays=on))
        self.b_relief = QToolButton()
        self.b_relief.setObjectName("playToggle")
        self.b_relief.setText("★ Relief")
        self.b_relief.setCheckable(True)
        self.b_relief.setChecked(ctrl.highlight)
        self.b_relief.setToolTip("Relecture avec ou sans la mise en relief des objets suivis")
        self.b_relief.toggled.connect(lambda on: self.ctrl.set_layers(highlight=on))
        for b in (self.b_boxes, self.b_relief):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            lay.addWidget(b)
        self.b_live = QPushButton("Direct")
        self.b_live.setObjectName("liveBtn")
        self.b_live.setIconSize(QSize(12, 12))
        self.b_live.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_live.setToolTip("Revenir au direct (toutes les vidéos)")
        self.b_live.clicked.connect(lambda: self._do(self.ctrl.go_live_all))
        lay.addWidget(self.b_live)
        self.set_global(False)
        ctrl.changed.connect(lambda _sid: self.refresh())
        self.t = QTimer(self)
        self.t.setInterval(200)
        self.t.timeout.connect(self.refresh)
        self.t.start()
        self.refresh()

    def set_global(self, on: bool, emit: bool = False) -> None:
        self._global = on
        self.b_global.setText("REPRENDRE" if on else "PAUSE")
        self.b_global.setIcon(icon("play" if on else "pause", "#ffffff"))
        self.b_global.setProperty("active", on)
        self._polish(self.b_global)
        if emit:
            self.global_pause.emit(on)
        self.refresh()

    def _icons(self, playing: bool, live: bool, actif: bool) -> None:
        etat = (playing, live, actif, current("text"))
        if etat == self._icon_state:
            return
        self._icon_state = etat
        txt, muted = current("text"), current("muted")
        c = txt if actif else muted
        self.b_back.setIcon(icon("back", c))
        self.b_fwd.setIcon(icon("forward", c if not live else muted))
        self.b_play.setIcon(icon("pause" if playing else "play", "#ffffff"))
        self.b_live.setIcon(icon("live", current("err") if live else muted))
        self.b_live.setProperty("live", live)
        self._polish(self.b_live)

    def set_sid(self, sid: int | None) -> None:
        """Source sélectionnée (la timeline pilote toutes les sources ; gardé pour l'état des boutons)."""
        self.sid = sid
        self.refresh()

    def _speed_changed(self, _i: int) -> None:
        self.ctrl.set_speed_all(float(self.speed.currentData()))
        self.refresh()

    def _do(self, fn) -> None:
        fn()
        self.refresh()

    # ------------------------------------------------------------ curseur
    def _t_of(self, v: int) -> float:
        sp = self.ctrl.span()
        return sp[0] + (sp[1] - sp[0]) * v / 1000 if sp else 0.0

    def _press(self) -> None:
        if self.ctrl.span() is None:
            return
        self._dragging = True
        self._was_playing = self.ctrl.all_live() or self.ctrl.any_playing()
        self.ctrl.seek_all(self._t_of(self.slider.value()), playing=False)

    def _move(self, v: int) -> None:
        if self._dragging:
            self.ctrl.seek_all(self._t_of(v), playing=False)

    def _release(self) -> None:
        if not self._dragging:
            return
        self._dragging = False
        if self.ctrl.span() is not None and self.slider.value() >= 995:
            self.ctrl.go_live_all()
        elif self.ctrl.span() is not None:
            self.ctrl.seek_all(self._t_of(self.slider.value()), playing=getattr(self, "_was_playing", True))
        self.refresh()

    # ------------------------------------------------------------ affichage
    def refresh(self) -> None:
        sp = self.ctrl.span()
        actif = sp is not None and self.ctrl.settings.timeshift_s > 0
        for w in (self.b_back, self.b_play, self.b_fwd, self.slider, self.b_live):
            w.setEnabled(actif)
        if self.speed.currentData() != self.ctrl.speed and self.ctrl.speed in VITESSES:
            self.speed.blockSignals(True)
            self.speed.setCurrentIndex(VITESSES.index(self.ctrl.speed))
            self.speed.blockSignals(False)
        self.b_global.setEnabled(bool(self.ctrl.st) or self.sid is not None or self._global)
        if not actif:
            self.slider.setValue(1000)
            self.time.setText("Aucune source" if not self.ctrl.st and self.sid is None else
                              ("Retour arrière désactivé" if self.ctrl.settings.timeshift_s <= 0 else "En attente d'images…"))
            self._icons(True, True, False)
            return
        live, playing = self.ctrl.all_live(), self.ctrl.any_playing()
        span = max(sp[1] - sp[0], 1e-3)
        pos = sp[1] if live else self.ctrl.position()
        if not self._dragging:
            self.slider.blockSignals(True)
            self.slider.setValue(int(1000 * (pos - sp[0]) / span))
            self.slider.blockSignals(False)
        self._icons(live or playing, live, True)
        retard = sp[1] - pos
        heure = time.strftime("%H:%M:%S", time.localtime(pos))
        if live:
            attente = f" · ×{self.ctrl.speed:g} en relecture" if self.ctrl.speed > 1 else ""
            self.time.setText(f"{heure} · mémoire {_mmss(span)}{attente}")
        else:
            self.time.setText(f"{heure} · −{_mmss(retard)}" + ("" if playing else " · pause"))

    @staticmethod
    def _polish(w) -> None:
        w.style().unpolish(w)
        w.style().polish(w)
