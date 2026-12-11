"""Écran de chargement : carte aux bords arrondis, barre qui se remplit progressivement, tâche et pourcentage centrés.

Une fois les modèles chargés, l'écran peut afficher les choix de démarrage (GPU / CPU, profil, détecteur,
affichage, disposition) avant l'ouverture de la fenêtre principale.

En cas d'erreur au démarrage, l'écran passe en mode « échec » : barre rouge, message, détails (trace complète)
et boutons Ouvrir le journal / Copier les détails / Fermer.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEventLoop, QPropertyAnimation, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter,
                           QPainterPath)
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPlainTextEdit, QPushButton, QWidget

from .style import PALETTES


def _c(hex_: str, alpha: int | None = None) -> QColor:
    c = QColor(hex_)
    if alpha is not None:
        c.setAlpha(alpha)
    return c


class SplashScreen(QWidget):
    W, H = 600, 330          # carte (chargement)
    H_ERR = 540              # carte (erreur, avec les détails)
    W_OPT = 760              # carte (choix de démarrage)
    M = 24                   # marge pour l'ombre
    R = 18                   # rayon des coins
    BAR_Y = 212              # position de la barre depuis le haut de la carte

    def __init__(self, theme: str, version: str, subtitle: str = "ECE Paris · ING4 · PPE Groupe 5"):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.h, self.cw, self.bar_y = self.H, self.W, self.BAR_Y
        self._options = False
        self._result: dict | None = None
        self.setFixedSize(self.cw + 2 * self.M, self.h + 2 * self.M)
        self.p = PALETTES.get(theme, PALETTES["sombre"])
        self.version, self.subtitle = version, subtitle
        self._msg = "Démarrage…"
        self._error: str | None = None
        self._loop: QEventLoop | None = None
        self._log: Path | None = None
        self._target = 0.0       # valeur annoncée par le chargement
        self._ceiling = 0.0      # plafond atteignable pendant une tâche longue
        self._shown = 0.0        # valeur affichée (animée)
        self._phase = 0.0        # reflet qui glisse sur la barre
        self._last = time.perf_counter()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._fade: QPropertyAnimation | None = None
        self._build_error_widgets()

    # ------------------------------------------------------------------ widgets du mode erreur
    def _build_error_widgets(self) -> None:
        p = self.p
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.details.setStyleSheet(
            f"QPlainTextEdit {{ background: {p['input']}; color: {p['text']}; border: 1px solid {p['border']};"
            f" border-radius: 8px; padding: 6px; font-family: Consolas, 'Courier New', monospace; font-size: 8.5pt; }}")
        self.buttons = QWidget(self)
        h = QHBoxLayout(self.buttons)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        btn = (f"QPushButton {{ background: {p['panel2']}; color: {p['text']}; border: 1px solid {p['border']};"
               f" border-radius: 7px; padding: 7px 14px; }} QPushButton:hover {{ border-color: {p['accent']}; }}")
        self.b_log = QPushButton("Ouvrir le journal")
        self.b_copy = QPushButton("Copier les détails")
        self.b_close = QPushButton("Fermer")
        for b in (self.b_log, self.b_copy):
            b.setStyleSheet(btn)
        self.b_close.setStyleSheet(
            f"QPushButton {{ background: {p['err']}; color: white; border: 1px solid {p['err']}; border-radius: 7px;"
            f" padding: 7px 22px; font-weight: 700; }} QPushButton:hover {{ background: #ff6a63; }}")
        for b in (self.b_log, self.b_copy, self.b_close):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        h.addWidget(self.b_log)
        h.addWidget(self.b_copy)
        h.addStretch(1)
        h.addWidget(self.b_close)
        self.b_close.clicked.connect(self._close_error)
        self.b_copy.clicked.connect(self._copy)
        self.b_log.clicked.connect(lambda: self._log and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log))))
        self.details.hide()
        self.buttons.hide()

    # ------------------------------------------------------------------ API
    def show(self) -> None:
        self._center()
        self.setWindowOpacity(0.0)
        super().show()
        self._timer.start()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(220)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.start()
        self._pump(0.25)

    def set_progress(self, msg: str, pct: float) -> None:
        """Nouvelle étape : la barre glisse jusqu'à pct."""
        self._msg = msg
        self._target = max(self._target, float(pct))
        self._ceiling = self._target
        self._pump(0.35)

    def work(self, fn, until: float):
        """Exécute fn (tâche longue) dans un thread ; pendant ce temps la barre progresse doucement vers `until`."""
        res: dict = {}

        def run():
            try:
                res["v"] = fn()
            except BaseException as e:  # remonté dans le thread principal
                res["e"] = e

        t = threading.Thread(target=run, name="chargement", daemon=True)
        self._ceiling = max(self._target, float(until) - 1.0)
        t.start()
        while t.is_alive():
            QApplication.processEvents()
            t.join(0.015)
        self._ceiling = self._target
        if "e" in res:
            raise res["e"]
        return res.get("v")

    def show_error(self, message: str, details: str = "", log_file: Path | None = None) -> None:
        """Passe l'écran en mode erreur et attend que l'utilisateur clique sur Fermer."""
        self._error = message.strip().splitlines()[0] if message.strip() else "Erreur inconnue"
        self._log = Path(log_file) if log_file else None
        self.b_log.setVisible(self._log is not None)
        self._ceiling = self._target
        self._options = False
        if getattr(self, "opts", None) is not None:
            self.opts.hide()
        self.h, self.cw, self.bar_y = self.H_ERR, self.W, self.BAR_Y
        self.setFixedSize(self.cw + 2 * self.M, self.h + 2 * self.M)
        self._center()
        x0 = self.M + 48
        y_det = self.M + self.bar_y + 64
        self.details.setGeometry(x0, y_det, self.cw - 96, self.h - (self.bar_y + 64) - 70)
        self.buttons.setGeometry(x0, self.M + self.h - 54, self.cw - 96, 38)
        txt = message.strip()
        if details.strip() and details.strip() not in txt:
            txt += "\n\n" + details.strip()
        if self._log:
            txt += f"\n\nJournal : {self._log}"
        self.details.setPlainText(txt)
        self.details.show()
        self.buttons.show()
        if not self.isVisible():
            super().show()
        self.setWindowOpacity(1.0)
        if not self._timer.isActive():
            self._timer.start()
        self.raise_()
        self.activateWindow()
        self.b_close.setFocus()
        self.update()
        self._loop = QEventLoop()
        self._loop.exec()

    def ask_options(self, core, devices: list[dict], gpu_hint: str, warnings: list[str]) -> dict | None:
        """Affiche les choix de démarrage sous la barre (pleine) et attend « Ouvrir » (dict) ou « Quitter » (None)."""
        from .startup_options import StartupOptions
        self._target = self._ceiling = 100.0
        self._pump(0.5, until_full=True)
        self.opts = StartupOptions(core, devices, gpu_hint, warnings, self)
        self.opts.accepted.connect(self._options_done)
        self.opts.rejected.connect(lambda: self._options_done(None))
        self.opts.size_changed.connect(self._layout_options)
        self._options = True
        self.cw, self.bar_y = self.W_OPT, 150
        self._layout_options()
        self.opts.show()
        self.raise_()
        self.activateWindow()
        self.opts.b_ok.setFocus()
        self.update()
        self._result = None
        self._loop = QEventLoop()
        self._loop.exec()
        self._loop = None
        return self._result

    def _layout_options(self) -> None:
        """Taille de la carte selon le contenu des choix (le bloc « Réglages avancés » s'ouvre et se ferme)."""
        x0, y0 = self.M + 40, self.M + self.bar_y + 44
        w = self.cw - 80
        self.opts.setFixedWidth(w)
        self.opts.adjustSize()
        hh = max(self.opts.sizeHint().height(), 300)
        self.h = self.bar_y + 44 + hh + 28
        scr = QGuiApplication.primaryScreen()
        if scr is not None:                               # ne jamais dépasser l'écran
            self.h = min(self.h, scr.availableGeometry().height() - 2 * self.M - 10)
            hh = self.h - (self.bar_y + 44) - 28
        self.setFixedSize(self.cw + 2 * self.M, self.h + 2 * self.M)
        self.opts.setGeometry(x0, y0, w, hh)
        self._center()
        self.update()

    def _options_done(self, res: dict | None) -> None:
        self._result = res
        if self._loop is not None:
            self._loop.quit()

    def resume_progress(self, msg: str, pct: float) -> None:
        """Après les choix : retour à la barre de progression (rechargement éventuel des modèles)."""
        if getattr(self, "opts", None) is not None:
            self.opts.hide()
        self._options = False
        self.h, self.cw, self.bar_y = self.H, self.W, self.BAR_Y
        self.setFixedSize(self.cw + 2 * self.M, self.h + 2 * self.M)
        self._center()
        self._target = self._ceiling = self._shown = float(pct)
        self._msg = msg
        self._pump(0.1)

    def finish(self, win: QWidget | None = None) -> None:
        self._target = self._ceiling = 100.0
        self._pump(0.6, until_full=True)
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(260)
        a.setStartValue(self.windowOpacity())
        a.setEndValue(0.0)
        a.setEasingCurve(QEasingCurve.Type.OutCubic)
        a.finished.connect(self._close)
        self._fade = a
        a.start()
        if win is not None:
            win.raise_()
            win.activateWindow()

    def close(self) -> bool:  # fermeture immédiate
        self._timer.stop()
        return super().close()

    # ------------------------------------------------------------- interne
    def _center(self) -> None:
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.center().x() - self.width() // 2, g.center().y() - self.height() // 2)

    def _close_error(self) -> None:
        if self._loop is not None:
            self._loop.quit()
        self.close()

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.details.toPlainText())
        self.b_copy.setText("Copié")
        QTimer.singleShot(1500, lambda: self.b_copy.setText("Copier les détails"))

    def keyPressEvent(self, e) -> None:
        if self._error is not None and e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._close_error()
        elif self._options and getattr(self, "opts", None) is not None:
            self.opts.keyPressEvent(e)
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e) -> None:
        if self._options:
            self._result = None
        if self._loop is not None and self._loop.isRunning():
            self._loop.quit()
        super().closeEvent(e)

    def _close(self) -> None:
        self._timer.stop()
        super().close()

    def _pump(self, seconds: float, until_full: bool = False) -> None:
        fin = time.perf_counter() + seconds
        while time.perf_counter() < fin:
            QApplication.processEvents()
            if until_full and self._shown >= 99.9:
                break
            if not until_full and abs(self._shown - self._target) < 0.3 and seconds < 0.3:
                break
            time.sleep(0.008)

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.1, now - self._last)
        self._last = now
        if self._ceiling > self._target:          # tâche longue : avance asymptotique
            self._target += (self._ceiling - self._target) * min(1.0, dt * 0.35)
        self._shown += (self._target - self._shown) * min(1.0, dt * 7.0)
        if self._target - self._shown < 0.05:
            self._shown = self._target
        self._phase = (self._phase + dt * 0.55) % 1.6
        self.update()

    # ------------------------------------------------------------- dessin
    def paintEvent(self, _ev) -> None:
        p = self.p
        err = self._error is not None
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        card = QRectF(self.M, self.M, self.cw, self.h)

        # ombre douce
        g.setPen(Qt.PenStyle.NoPen)
        for i in range(12, 0, -1):
            g.setBrush(_c("#000000", int(9 * (13 - i) / 12) + 2))
            g.drawRoundedRect(card.adjusted(-i, -i + 4, i, i + 4), self.R + i, self.R + i)

        # carte
        path = QPainterPath()
        path.addRoundedRect(card, self.R, self.R)
        g.fillPath(path, _c(p["bg"]))
        g.setPen(_c(p["err"] if err else p["border"]))
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), self.R, self.R)

        x0 = card.left() + 48
        # logo
        lr = QRectF(x0, card.top() + 62, 52, 52)
        g.setPen(Qt.PenStyle.NoPen)
        grad = QLinearGradient(lr.topLeft(), lr.bottomRight())
        grad.setColorAt(0, _c(p["accent"]))
        grad.setColorAt(1, _c(p["accent2"]))
        g.setBrush(grad)
        g.drawRoundedRect(lr, 13, 13)
        g.setBrush(_c("#ffffff"))
        g.drawEllipse(QRectF(lr.left() + 11, lr.top() + 16, 30, 20))
        g.setBrush(_c(p["accent2"]))
        g.drawEllipse(QRectF(lr.left() + 20.5, lr.top() + 20.5, 11, 11))

        # titre et sous-titres
        tx = lr.right() + 18
        g.setPen(_c(p["text"]))
        g.setFont(QFont("Segoe UI", 24, QFont.Weight.Bold))
        g.drawText(QRectF(tx, lr.top() - 6, card.right() - tx - 40, 40),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Sentinel Vision")
        g.setPen(_c(p["muted"]))
        g.setFont(QFont("Segoe UI", 10))
        g.drawText(QRectF(tx, lr.top() + 34, card.right() - tx - 40, 22),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"Démo de vidéosurveillance intelligente · v{self.version}")
        if not err and not self._options:
            g.setFont(QFont("Segoe UI", 9))
            g.drawText(QRectF(x0, card.bottom() - 34, card.width() - 96, 20),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, self.subtitle)

        # barre de progression
        bw, bh = card.width() - 96, 10
        bar = QRectF(x0, card.top() + self.bar_y, bw, bh)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(_c(p["panel2"]))
        g.drawRoundedRect(bar, bh / 2, bh / 2)
        frac = max(0.0, min(1.0, self._shown / 100.0))
        if frac > 0 or err:
            fill = QRectF(bar.left(), bar.top(), max(bh, bw * (frac if not err else max(frac, 0.02))), bh)
            fp = QPainterPath()
            fp.addRoundedRect(fill, bh / 2, bh / 2)
            fg = QLinearGradient(fill.topLeft(), fill.topRight())
            fg.setColorAt(0, _c("#b62324" if err else p["accent2"]))
            fg.setColorAt(1, _c(p["err"] if err else p["accent"]))
            g.fillPath(fp, fg)
            if frac < 1.0 and not err:                 # reflet qui glisse
                cx = bar.left() + (self._phase - 0.3) * bw
                sh = QLinearGradient(cx - 60, 0, cx + 60, 0)
                sh.setColorAt(0.0, _c("#ffffff", 0))
                sh.setColorAt(0.5, _c("#ffffff", 70))
                sh.setColorAt(1.0, _c("#ffffff", 0))
                g.save()
                g.setClipPath(fp)
                g.fillRect(fill, sh)
                g.restore()

        f1, f2 = QFont("Segoe UI", 10), QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        m1, m2 = QFontMetrics(f1), QFontMetrics(f2)
        if self._options:
            g.setFont(f2)
            g.setPen(_c(p["ok"]))
            g.drawText(QRectF(x0, bar.bottom() + 8, bw, 22), Qt.AlignmentFlag.AlignHCenter,
                       "Modèles chargés — choisissez vos options de démarrage")
            g.end()
            return
        if err:
            # étape en échec + message, centrés sous la barre
            g.setFont(f2)
            g.setPen(_c(p["err"]))
            t = m2.elidedText(f"Échec : {self._msg.rstrip('…')}", Qt.TextElideMode.ElideRight, int(bw))
            g.drawText(QRectF(x0, bar.bottom() + 12, bw, 20), Qt.AlignmentFlag.AlignHCenter, t)
            g.setFont(f1)
            g.setPen(_c(p["text"]))
            t = m1.elidedText(self._error or "", Qt.TextElideMode.ElideRight, int(bw))
            g.drawText(QRectF(x0, bar.bottom() + 33, bw, 20), Qt.AlignmentFlag.AlignHCenter, t)
            g.end()
            return

        # tâche en cours + pourcentage, centrés sous la barre
        msg = self._msg
        pct = f"{int(round(self._shown))} %"
        sep = "   ·   "
        maxw = bw - m2.horizontalAdvance("100 %") - m1.horizontalAdvance(sep)
        msg = m1.elidedText(msg, Qt.TextElideMode.ElideRight, int(maxw))
        w = m1.horizontalAdvance(msg + sep) + m2.horizontalAdvance(pct)
        x = bar.center().x() - w / 2
        y = bar.bottom() + 30
        g.setFont(f1)
        g.setPen(_c(p["text"]))
        g.drawText(int(x), int(y), msg)
        x += m1.horizontalAdvance(msg)
        g.setPen(_c(p["muted"]))
        g.drawText(int(x), int(y), sep)
        x += m1.horizontalAdvance(sep)
        g.setFont(f2)
        g.setPen(_c(p["accent"]))
        g.drawText(int(x), int(y), pct)
        g.end()
