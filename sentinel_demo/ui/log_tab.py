"""Onglet « Journal » : messages du logiciel en direct (copie du fichier logs/sentinel.log)."""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QTextCursor
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ..utils.logging_setup import FORMAT


class _Bridge(QObject):
    line = Signal(int, str)


class QtLogHandler(logging.Handler):
    """Handler thread-safe : le message est transmis au thread de l'interface par un signal."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.bridge = _Bridge()
        self.setFormatter(logging.Formatter(FORMAT, "%H:%M:%S"))

    def emit(self, record):
        try:
            self.bridge.line.emit(record.levelno, self.format(record))
        except Exception:
            pass


class LogTab(QWidget):
    def __init__(self, log_file=None, parent=None):
        super().__init__(parent)
        self.log_file = log_file
        lay = QVBoxLayout(self)
        h = QHBoxLayout()
        h.addWidget(QLabel("Niveau :"))
        self.niveau = QComboBox()
        for nom, v in (("Infos", logging.INFO), ("Détails (debug)", logging.DEBUG), ("Avertissements", logging.WARNING),
                       ("Erreurs", logging.ERROR)):
            self.niveau.addItem(nom, v)
        h.addWidget(self.niveau)
        h.addStretch(1)
        b_clear = QPushButton("Effacer")
        b_open = QPushButton("Ouvrir le fichier journal")
        h.addWidget(b_clear)
        h.addWidget(b_open)
        lay.addLayout(h)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(5000)
        self.text.setFont(QFont("Consolas", 9))
        lay.addWidget(self.text)
        b_clear.clicked.connect(self.text.clear)
        b_open.clicked.connect(lambda: self.log_file and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_file))))
        self.handler = QtLogHandler()
        self.handler.bridge.line.connect(self.append)
        logging.getLogger().addHandler(self.handler)

    def append(self, level: int, msg: str) -> None:
        if level < self.niveau.currentData():
            return
        couleur = "#f85149" if level >= logging.ERROR else "#d29922" if level >= logging.WARNING else None
        bas = self.text.verticalScrollBar().value() >= self.text.verticalScrollBar().maximum() - 4
        if couleur:
            import html
            self.text.appendHtml(f"<span style='color:{couleur}'>{html.escape(msg)}</span>")
        else:
            self.text.appendPlainText(msg)
        if bas:
            self.text.moveCursor(QTextCursor.MoveOperation.End)

    def detach(self) -> None:
        logging.getLogger().removeHandler(self.handler)
