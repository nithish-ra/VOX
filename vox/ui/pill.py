"""The floating dictation pill — custom painted, translucent, never steals focus."""
import math
import time
from collections import deque

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import winutil
from . import icons, theme

SH = 16          # room for the soft shadow
W, H = 320, 52   # pill body
BARS = 34


class Pill(QWidget):
    micClicked = Signal()
    cancelClicked = Signal()
    bodyClicked = Signal()
    menuRequested = Signal(QPoint)
    modeChipClicked = Signal(QPoint)
    langChipClicked = Signal(QPoint)
    moved = Signal(QPoint)

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(W + 2 * SH, H + 2 * SH)
        self.setMouseTracking(True)
        self.setWindowTitle("VOX")

        self.state = "idle"        # idle | rec | busy | done | warn | error
        self.title, self.subtitle = "", ""
        self.mode_label, self.lang_label, self.hint = "Message", "Tanglish", ""
        self.levels = deque([0.0] * BARS, maxlen=BARS)
        self.level_fn = lambda: 0.0
        self.t0 = 0.0
        self.phase = 0.0
        self.hover = None
        self._press = None
        self._drag = False
        self._noact = False

        self.anim = QTimer(self)
        self.anim.setInterval(33)
        self.anim.timeout.connect(self._tick)

    # ---------- public API ----------
    def set_labels(self, mode, lang, hint):
        self.mode_label, self.lang_label, self.hint = mode, lang, hint
        self.update()

    def set_state(self, state, title="", subtitle=""):
        self.state, self.title, self.subtitle = state, title, subtitle
        if state == "rec":
            self.t0 = time.time()
            self.levels = deque([0.0] * BARS, maxlen=BARS)
        if state in ("rec", "busy"):
            self.anim.start()
        else:
            self.anim.stop()
        self._update_cursor()
        self.update()

    def place(self, x, y):
        self.move(int(x), int(y))

    def saved_pos(self):
        return self.pos()

    def settle(self):
        pass

    def visual_rect(self):
        return self.geometry().adjusted(SH, SH, -SH, -SH)

    def showEvent(self, e):
        super().showEvent(e)
        if not self._noact:
            try:
                winutil.no_activate(int(self.winId()))
                self._noact = True
            except Exception:
                pass

    # ---------- geometry ----------
    def body(self):
        return QRectF(SH, SH, W, H)

    def regions(self):
        r = self.body()
        reg = {
            "mic": QRectF(r.left() + 8, r.top() + 8, 36, 36),
            "right": QRectF(r.right() - 40, r.top() + 11, 30, 30),
        }
        if self.state == "idle":
            fm = QFontMetrics(theme.font(9, 600))
            x = r.left() + 56
            for key, text in (("mode", self.mode_label), ("lang", self.lang_label)):
                w = fm.horizontalAdvance(text) + 36
                reg[key] = QRectF(x, r.top() + 13, w, 26)
                x += w + 6
        reg["body"] = QRectF(r.left() + 50, r.top(), r.width() - 92, r.height())
        return reg

    def _hit(self, pos):
        reg = self.regions()
        for key in ("mic", "right", "mode", "lang"):
            if key in reg and reg[key].contains(pos):
                if key == "right" and self.state == "busy":
                    return None
                return key
        if self.body().contains(pos):
            return "body"
        return None

    # ---------- animation ----------
    def _tick(self):
        self.phase += 0.033
        if self.state == "rec":
            lvl = self.level_fn()
            prev = self.levels[-1] if self.levels else 0
            self.levels.append(max(lvl, prev * 0.55))
        self.update()

    # ---------- painting ----------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.body()
        rad = H / 2

        for i in range(1, 10):  # soft shadow
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, max(0, 22 - i * 2.4)))
            p.drawRoundedRect(r.adjusted(-i, -i + 3, i, i + 3), rad + i, rad + i)

        p.setBrush(QColor(20, 20, 25, 246))
        p.setPen(QPen(QColor(255, 255, 255, 20), 1))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), rad, rad)

        reg = self.regions()
        self._paint_button(p, reg["mic"])
        getattr(self, f"_paint_{self.state}", self._paint_text)(p, reg)

    def _paint_button(self, p, m):
        c = m.center()
        hov = self.hover == "mic"
        st = self.state
        fill = {"idle": theme.ACCENT_HI if hov else theme.ACCENT, "rec": theme.REC, "busy": theme.SURFACE2,
                "done": theme.OK, "warn": theme.WARN, "error": theme.ERR}[st]
        if st == "rec":
            lvl = self.levels[-1] if self.levels else 0
            g = 18 + 2 + lvl * 7 + math.sin(self.phase * 4) * 1.2
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qc(theme.REC, 60))
            p.drawEllipse(c, g, g)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fill))
        p.drawEllipse(m)
        s = m.width()
        if st == "idle":
            icons.mic(p, c, s * .55, "#FFFFFF")
        elif st == "rec":
            icons.stop(p, c, s * .7, "#FFFFFF")
        elif st == "busy":
            p.setPen(QPen(QColor(theme.ACCENT_HI), 2.6, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            a = int(-self.phase * 360 * 16 * 1.3) % (360 * 16)
            p.drawArc(m.adjusted(9, 9, -9, -9), a, 100 * 16)
        elif st == "done":
            icons.check(p, c, s * .62, "#FFFFFF")
        else:
            icons.bang(p, c, s * .62, "#FFFFFF")

    def _chip(self, p, rect, text, hov):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.HOVER if hov else theme.SURFACE2))
        p.drawRoundedRect(rect, 13, 13)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.font(9, 600))
        p.drawText(rect.adjusted(12, 0, -22, 0), Qt.AlignVCenter | Qt.AlignLeft, text)
        icons.chevron(p, QPointF(rect.right() - 13, rect.center().y() + 1), 9, theme.MUTED)

    def _more(self, p, rect):
        if self.hover == "right":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SURFACE2))
            p.drawEllipse(rect)
        icons.dots(p, rect.center(), 26, theme.TEXT if self.hover == "right" else theme.MUTED)

    def _paint_idle(self, p, reg):
        self._chip(p, reg["mode"], self.mode_label, self.hover == "mode")
        self._chip(p, reg["lang"], self.lang_label, self.hover == "lang")
        self._more(p, reg["right"])

    def _paint_rec(self, p, reg):
        r = self.body()
        el = int(time.time() - self.t0)
        p.setFont(theme.font(9.5, 600))
        p.setPen(QColor(theme.TEXT))
        tr = QRectF(r.right() - 96, r.top(), 48, r.height())
        p.drawText(tr, Qt.AlignVCenter | Qt.AlignRight, f"{el // 60}:{el % 60:02d}")
        x0, x1 = r.left() + 58, r.right() - 106
        n = len(self.levels)
        step = (x1 - x0) / n
        cy = r.center().y()
        p.setPen(Qt.NoPen)
        for i, lv in enumerate(self.levels):
            h = max(3.0, min(1.0, lv ** 0.7) * 30)
            alpha = int(90 + 165 * (i / n))
            p.setBrush(QColor(255, 255, 255, alpha))
            x = x0 + i * step
            p.drawRoundedRect(QRectF(x, cy - h / 2, max(2.0, step - 2.2), h), 1.5, 1.5)
        rr = reg["right"]
        if self.hover == "right":
            p.setBrush(QColor(theme.SURFACE2))
            p.drawEllipse(rr)
        icons.cross(p, rr.center(), 26, theme.TEXT if self.hover == "right" else theme.MUTED, 2)

    def _paint_busy(self, p, reg):
        dots = "." * (1 + int(self.phase * 3) % 3)
        self._two_lines(p, self.title + dots, self.subtitle)

    def _paint_text(self, p, reg):
        self._two_lines(p, self.title, self.subtitle)
        self._more(p, reg["right"])

    _paint_done = _paint_warn = _paint_error = _paint_text

    def _two_lines(self, p, title, sub):
        r = self.body()
        x, w = r.left() + 58, r.width() - 58 - 48
        p.setFont(theme.font(10, 600))
        p.setPen(QColor(theme.TEXT))
        fm = QFontMetrics(p.font())
        if sub:
            p.drawText(QRectF(x, r.top() + 7, w, 20), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(title, Qt.ElideRight, int(w)))
            p.setFont(theme.font(8.5))
            p.setPen(QColor(theme.MUTED))
            fm2 = QFontMetrics(p.font())
            p.drawText(QRectF(x, r.top() + 26, w, 18), Qt.AlignVCenter | Qt.AlignLeft,
                       fm2.elidedText(sub.replace("\n", " "), Qt.ElideRight, int(w)))
        else:
            p.drawText(QRectF(x, r.top(), w, r.height()), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(title, Qt.ElideRight, int(w)))

    # ---------- mouse ----------
    def _update_cursor(self):
        clickable = self.hover in ("mic", "right", "mode", "lang") or (
            self.hover == "body" and self.state in ("done", "warn", "error"))
        self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
        tips = {"mic": "Stop" if self.state == "rec" else f"Start dictation  ({self.hint})",
                "right": "Cancel" if self.state == "rec" else "Menu",
                "mode": "Writing style", "lang": "Output language",
                "body": "Open result" if self.state in ("done", "warn", "error") else ""}
        self.setToolTip(tips.get(self.hover, ""))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = (e.globalPosition().toPoint(), self.pos())
            self._drag = False
        elif e.button() == Qt.RightButton:
            self.menuRequested.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._press and e.buttons() & Qt.LeftButton:
            g0, w0 = self._press
            d = e.globalPosition().toPoint() - g0
            if self._drag or d.manhattanLength() > 4:
                self._drag = True
                self.move(w0 + d)
            return
        h = self._hit(e.position())
        if h != self.hover:
            self.hover = h
            self._update_cursor()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or not self._press:
            return
        self._press = None
        if self._drag:
            self._drag = False
            self.moved.emit(self.saved_pos())
            return
        hit = self._hit(e.position())
        reg = self.regions()
        if hit == "mic":
            self.micClicked.emit()
        elif hit == "right":
            if self.state == "rec":
                self.cancelClicked.emit()
            elif self.state != "busy":
                self.menuRequested.emit(self.mapToGlobal(reg["right"].bottomLeft().toPoint()))
        elif hit in ("mode", "lang"):
            pt = self.mapToGlobal(reg[hit].bottomLeft().toPoint() + QPoint(0, 6))
            (self.modeChipClicked if hit == "mode" else self.langChipClicked).emit(pt)
        elif hit == "body" and self.state in ("done", "warn", "error"):
            self.bodyClicked.emit()

    def leaveEvent(self, _):
        self.hover = None
        self._update_cursor()
        self.update()
