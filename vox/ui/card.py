"""Result card: review, edit, rewrite and insert the last dictation."""
from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QPlainTextEdit, QVBoxLayout,
                               QWidget)

from ..llm import MODES
from . import icons, theme
from .placement import place_beside
from .widgets import ChipGroup, button, label

MODE_LABELS = [(m, m.title()) for m in MODES]
LANG_LABELS = [("tanglish", "Tanglish"), ("english", "English"), ("tamil", "தமிழ்")]


class ResultCard(QWidget):
    rewriteRequested = Signal(str, str)     # mode, lang
    insertRequested = Signal(str)
    copyRequested = Signal(str)
    settingsRequested = Signal()

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("VOX — result")
        self.setWindowIcon(icons.app_icon())
        self.setFixedWidth(500)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        self.frame = QFrame(objectName="card")
        sh = QGraphicsDropShadowEffect(self.frame)
        sh.setBlurRadius(30)
        sh.setOffset(0, 8)
        sh.setColor(QColor(0, 0, 0, 160))
        self.frame.setGraphicsEffect(sh)
        outer.addWidget(self.frame)

        v = QVBoxLayout(self.frame)
        v.setContentsMargins(18, 14, 14, 16)
        v.setSpacing(10)

        head = QHBoxLayout()
        self.title = label("Last dictation", "h2")
        self.meta = label("", "hint")
        head.addWidget(self.title)
        head.addSpacing(6)
        head.addWidget(self.meta)
        head.addStretch(1)
        head.addWidget(button("✕", "ghost", self.hide))
        v.addLayout(head)

        self.edit = QPlainTextEdit()
        self.edit.setFont(theme.font(11))
        self.edit.setMinimumHeight(130)
        self.edit.setMaximumHeight(260)
        v.addWidget(self.edit)

        self.warn = label("", "hint", wrap=True)
        self.warn.setStyleSheet(f"color:{theme.WARN};")
        v.addWidget(self.warn)

        self.heard_btn = button("Show what VOX heard", "ghost", self._toggle_heard)
        self.heard_btn.setStyleSheet("text-align:left; padding-left:0;")
        self.heard = label("", "muted", wrap=True)
        self.heard.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.heard.setFont(theme.font(9))
        self.heard.hide()
        v.addWidget(self.heard_btn, 0, Qt.AlignLeft)
        v.addWidget(self.heard)

        self.opts = QWidget()
        ov = QVBoxLayout(self.opts)
        ov.setContentsMargins(0, 2, 0, 0)
        ov.setSpacing(8)
        ov.addWidget(label("REWRITE AS", "section"))
        self.modes = ChipGroup(MODE_LABELS)
        self.modes.clicked.connect(lambda m: self.rewriteRequested.emit(m, self.langs.value()))
        ov.addWidget(self.modes)
        self.langs = ChipGroup(LANG_LABELS)
        self.langs.clicked.connect(lambda lg: self.rewriteRequested.emit(self.modes.value(), lg))
        ov.addWidget(self.langs)
        v.addWidget(self.opts)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status = label("", "hint")
        self.copy_btn = button("Copy", None, lambda: self.copyRequested.emit(self.text()))
        self.settings_btn = button("Open settings", None, self.settingsRequested.emit)
        self.insert_btn = button("Insert  ⏎", "primary", lambda: self.insertRequested.emit(self.text()))
        self.insert_btn.setToolTip("Paste into the app you were using (Ctrl+Enter)")
        foot.addWidget(self.status)
        foot.addStretch(1)
        foot.addWidget(self.settings_btn)
        foot.addWidget(self.copy_btn)
        foot.addWidget(self.insert_btn)
        v.addLayout(foot)

        QShortcut(QKeySequence("Ctrl+Return"), self, activated=lambda: self.insertRequested.emit(self.text()))
        QShortcut(QKeySequence("Escape"), self, activated=self.hide)
        self._drag = None

    def text(self):
        return self.edit.toPlainText().strip()

    def _toggle_heard(self):
        vis = not self.heard.isVisible()
        self.heard.setVisible(vis)
        self.heard_btn.setText("Hide what VOX heard" if vis else "Show what VOX heard")
        self.adjustSize()

    # ---------- content ----------
    def show_result(self, res, anchor: QRect):
        self.title.setText("Last dictation")
        self.meta.setText(f"{res.seconds:.1f}s" if res.seconds else "")
        self.edit.setReadOnly(False)
        self.edit.setPlainText(res.text)
        self.heard.setText(res.transcript or "—")
        self.warn.setText(f"⚠  {res.warning}" if res.warning else "")
        self.warn.setVisible(bool(res.warning))
        self.heard_btn.show()
        self.opts.show()
        self.modes.setValue(res.mode)
        self.langs.setValue(res.lang)
        self.settings_btn.hide()
        self.copy_btn.show()
        self.insert_btn.show()
        self.set_busy(False)
        if anchor is not None:
            self._present(anchor)
        self.edit.setFocus()
        self.edit.moveCursor(self.edit.textCursor().MoveOperation.End)

    def show_error(self, msg, anchor: QRect):
        self.title.setText("Something went wrong")
        self.meta.setText("")
        self.edit.setPlainText(msg)
        self.edit.setReadOnly(True)
        self.warn.hide()
        self.heard.hide()
        self.heard_btn.hide()
        self.opts.hide()
        self.copy_btn.hide()
        self.insert_btn.hide()
        self.settings_btn.show()
        self.status.setText("")
        self._present(anchor)

    def set_busy(self, busy, msg="Rewriting…"):
        self.status.setText(msg if busy else "")
        self.modes.setEnabled(not busy)
        self.langs.setEnabled(not busy)
        self.insert_btn.setEnabled(not busy)
        self.edit.setReadOnly(busy)

    def flash(self, msg):
        self.status.setText(msg)

    def _present(self, anchor: QRect):
        self.adjustSize()
        place_beside(self, anchor, ("above", "left", "right", "below"), gap=10)
        self.show()
        self.raise_()
        self.activateWindow()

    # drag by the card background
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None
