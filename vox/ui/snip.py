"""Snip overlay: the screen freezes and dims, you drag a box around what VOX should read."""
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QWidget

from . import theme
from .widgets import button


class SnipOverlay(QWidget):
    captured = Signal(object, str)      # QImage, kind ("summary" | "reply")
    cancelled = Signal()

    def __init__(self, kind=None):
        """kind: run that mode straight away; None = let the user choose after selecting."""
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.kind = kind
        self.screen_ = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        g = self.screen_.geometry()
        self.shot = self.screen_.grabWindow(0)            # frozen copy of the screen (device pixels)
        self.setGeometry(g)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.origin = None
        self.sel = QRect()
        self.done = False

        self.choice = QWidget(self)
        h = QHBoxLayout(self.choice)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(button("Summarize", "primary", lambda: self._finish("summary")))
        h.addWidget(button("Reply ideas", "primary", lambda: self._finish("reply")))
        h.addWidget(button("Cancel", None, self._cancel))
        self.choice.adjustSize()
        self.choice.hide()

    def start(self):
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    # ---------- painting ----------
    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(self.rect(), self.shot)
        p.fillRect(self.rect(), QColor(8, 8, 14, 135))
        if not self.sel.isNull():
            r = self.sel.normalized()
            dpr = self.shot.devicePixelRatio() or 1
            src = QRectF(r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr)
            p.drawPixmap(QRectF(r), self.shot, src)
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.drawRect(r.adjusted(0, 0, -1, -1))
            p.setPen(QColor("#FFFFFF"))
            p.setFont(theme.font(8.5, 600))
            p.drawText(r.left() + 4, r.top() - 6, f"{r.width()} × {r.height()}")
        if not self.done:
            msg = ("Drag around what VOX should read  ·  Esc to cancel" if self.kind is None else
                   f"Drag around what to {'summarize' if self.kind == 'summary' else 'reply to'}  ·  Esc to cancel")
            p.setFont(theme.font(11, 600))
            fm = p.fontMetrics()
            w = fm.horizontalAdvance(msg) + 36
            box = QRect((self.width() - w) // 2, 28, w, 40)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 20, 26, 235))
            p.setRenderHint(QPainter.Antialiasing)
            p.drawRoundedRect(box, 20, 20)
            p.setPen(QColor(theme.TEXT))
            p.drawText(box, Qt.AlignCenter, msg)

    # ---------- mouse / keys ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self._cancel()
            return
        if e.button() == Qt.LeftButton:
            self.choice.hide()
            self.done = False
            self.origin = e.position().toPoint()
            self.sel = QRect(self.origin, self.origin)
            self.update()

    def mouseMoveEvent(self, e):
        if self.origin is not None and e.buttons() & Qt.LeftButton:
            self.sel = QRect(self.origin, e.position().toPoint()).normalized()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.origin is None:
            return
        self.origin = None
        r = self.sel.normalized()
        if r.width() < 12 or r.height() < 12:
            self.sel = QRect()
            self.update()
            return
        self.done = True
        if self.kind:
            self._finish(self.kind)
            return
        self.choice.adjustSize()
        x = min(max(r.left(), 8), self.width() - self.choice.width() - 8)
        y = r.bottom() + 10 if r.bottom() + 10 + self.choice.height() < self.height() else r.top() - self.choice.height() - 10
        self.choice.move(QPoint(x, max(8, y)))
        self.choice.show()
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self._cancel()

    def _finish(self, kind):
        r = self.sel.normalized()
        dpr = self.shot.devicePixelRatio() or 1
        img = self.shot.copy(int(r.x() * dpr), int(r.y() * dpr), int(r.width() * dpr), int(r.height() * dpr)).toImage()
        self.close()
        self.captured.emit(img, kind)

    def _cancel(self):
        self.close()
        self.cancelled.emit()
