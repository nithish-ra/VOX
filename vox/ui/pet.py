"""VOX's pixel companion: a little creature that reacts to what VOX is doing.

Drop-in alternative to Pill (same signals and public API). The pet sits on screen;
a speech bubble beside it shows chips / waveform / status. Transparent areas are click-through.
Look = colour (any hex) + shape + accessory; see COLORS / SHAPES / ACCESSORIES.
"""
import math
import random
import time
from collections import deque

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QFontMetrics, QGuiApplication, QPainter, QPen, QPixmap, QPolygonF,
                           QRadialGradient)
from PySide6.QtWidgets import QWidget

from .. import winutil
from . import icons, theme

SIZES = [("small", "Small", 4), ("medium", "Medium", 6), ("large", "Large", 7), ("xl", "XL", 8)]
SIZE_PX = {k: v for k, _, v in SIZES}
P = SIZE_PX["medium"]    # default screen pixels per art pixel (each pet has its own .P)
SW, SHT = 26, 25         # sprite canvas in art pixels (extra headroom for jumps)
OX, OY = 5, 8            # head origin inside the canvas (head is 16 x 13, feet below)
M, GAP = 6, 6            # window margin, bubble-to-pet gap
BW, BH = 236, 56         # speech bubble
SPW, SPH = SW * P, SHT * P   # default sprite size (use pet.SPW / pet.SPH for a specific pet)
BARS = 26
SLEEP_AFTER = 120        # seconds of idling before the pet dozes off
SPEEDS = [(0.5, "0.5×"), (0.75, "0.75×"), (1.0, "1×"), (1.5, "1.5×"), (2.0, "2×")]
EFFECTS = [("motion", "Motion", "Bounce, hop, tilt and squash"),
           ("particles", "Particles", "Sparkles, hearts, confetti, Zz, ?, music notes"),
           ("glow", "Recording glow", "Red glow while the mic is on"),
           ("waves", "Sound waves", "Waves around the pet while you talk"),
           ("shadow", "Shadow", "Soft shadow under the pet"),
           ("gaze", "Eyes follow mouse", "Built-in pets only")]
DEFAULT_EFFECTS = {k: True for k, _, _ in EFFECTS}

COLORS = [("Violet", "#7C5CFF"), ("Ocean", "#3D8BFF"), ("Mint", "#2ECC9A"), ("Lime", "#8BD13A"),
          ("Lemon", "#F5C92E"), ("Sunset", "#FF8A3D"), ("Ruby", "#E8435A"), ("Bubblegum", "#FF6FAE"),
          ("Snow", "#E6E4F2"), ("Midnight", "#3B4170")]
SHAPES = [("mic", "Mic"), ("cat", "Cat"), ("bunny", "Bunny"), ("bear", "Bear"), ("robot", "Robot"),
          ("sprout", "Sprout")]
ACCESSORIES = [("none", "None"), ("headphones", "Headphones"), ("crown", "Crown"), ("bow", "Bow"),
               ("shades", "Shades")]
DEFAULT_LOOK = {"color": "#7C5CFF", "shape": "mic", "accessory": "none", "character": None}

FIXED = {"white": "#FFFFFF", "cheek": "#FF8FB8", "mouth": "#3A0F2A", "tongue": "#FF5C7A", "spark": "#FFD45C",
         "sweat": "#6EC8FF", "heart": "#FF5C8A", "gold": "#FFD45C", "gold_dk": "#D9A21E", "jewel": "#FF5C7A",
         "bow": "#FF6FAE", "bow_dk": "#C43D78", "phones": "#1E1E2E", "cup": "#FF5C7A", "lens": "#101018",
         "leaf": "#5BD96A", "stem": "#2E9E48"}


def color_name(hexcol):
    for name, h in COLORS:
        if h.lower() == hexcol.lower():
            return name
    return "Custom"


def shape_name(key):
    return dict(SHAPES).get(key, key.title())


def palette(hexcol):
    """Derive every body tone from one colour, so any colour works."""
    base = QColor(hexcol)
    if not base.isValid():
        base = QColor(DEFAULT_LOOK["color"])
    h = max(0.0, base.hslHueF())
    s, l = base.hslSaturationF(), base.lightnessF()

    def mix(c, other, t):
        o = QColor(other)
        return QColor.fromRgbF(c.redF() + (o.redF() - c.redF()) * t, c.greenF() + (o.greenF() - c.greenF()) * t,
                               c.blueF() + (o.blueF() - c.blueF()) * t)

    dark_body = l < 0.32
    return {
        "body": base, "shade": base.darker(125), "rim": base.lighter(118), "light": mix(base, "#FFFFFF", .45),
        "mesh": base.darker(150), "foot": base.darker(190), "hi": mix(base, "#FFFFFF", .9),
        "out": QColor.fromHslF(h, min(s, .45), .10), "band": QColor.fromHslF(h, min(s, .35), .18),
        "band_hi": QColor.fromHslF(h, min(s, .30), .36),
        "eye": QColor("#F4F0FF") if dark_body else QColor("#140F26"),
        "glint": QColor("#140F26") if dark_body else QColor("#FFFFFF"),
        "wave": mix(base, "#FFFFFF", .55), "zz": mix(base, "#FFFFFF", .55),
    }


# ---- head: rounded capsule; shapes add a mesh grille, band, ears, antenna, leaves... ----
_SPANS = {0: (4, 11), 1: (2, 13), 11: (2, 13), 12: (4, 11)}
MASK = {(x, y) for y in range(13) for x in range(_SPANS.get(y, (1, 14))[0], _SPANS.get(y, (1, 14))[1] + 1)}


def _base(shape):
    out = {}
    for x, y in MASK:
        if any((x + dx, y + dy) not in MASK for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
            c = "out"
        elif y <= 4 and shape == "mic":
            c = "mesh" if y >= 2 and 3 <= x <= 12 and (x + y) % 2 else "light"
        elif y == 5 and shape in ("mic", "robot"):
            c = "band"
        elif x == 13 or y == 11:
            c = "shade"
        elif x == 2:
            c = "rim"
        else:
            c = "body"
        out[(x, y)] = c
    out[(3, 2)] = out[(2, 3)] = "hi"
    if shape != "mic":
        out[(4, 2)] = "hi"
    return out


def _mirror(pixels):
    return pixels + [(15 - x, y, c) for x, y, c in pixels]


_EXTRAS = {
    "cat": _mirror([(3, -4, "out"), (3, -3, "out"), (4, -3, "out"), (3, -2, "out"), (4, -2, "cheek"),
                    (5, -2, "out"), (3, -1, "out"), (4, -1, "cheek"), (5, -1, "body"), (6, -1, "out"),
                    (3, 0, "out"), (4, 0, "body"), (5, 0, "body"), (6, 0, "body")]),
    "bunny": _mirror([(5, -4, "out"), (4, -3, "out"), (5, -3, "body"), (6, -3, "out"), (4, -2, "out"),
                      (5, -2, "cheek"), (6, -2, "out"), (4, -1, "out"), (5, -1, "cheek"), (6, -1, "out"),
                      (5, 0, "body")]),
    "bear": _mirror([(3, -2, "out"), (4, -2, "out"), (2, -1, "out"), (3, -1, "cheek"), (4, -1, "body"),
                     (5, -1, "out"), (2, 0, "out"), (3, 0, "body"), (4, 0, "body"), (5, 0, "body")]),
    "robot": [(7, -1, "foot"), (8, -1, "foot"), (7, -2, "foot"), (8, -2, "foot"),
              (7, -4, "led"), (8, -4, "led"), (7, -3, "led"), (8, -3, "led"),
              (6, -3, "out"), (9, -3, "out"), (6, -4, "out"), (9, -4, "out")],
    "sprout": [(7, -1, "stem"), (7, -2, "stem"), (8, -2, "stem"), (5, -3, "leaf"), (6, -3, "leaf"),
               (6, -2, "leaf"), (9, -4, "leaf"), (10, -4, "leaf"), (9, -3, "leaf"), (8, -3, "leaf")],
}

_HEADPHONES = _mirror([(5, -2, "phones"), (6, -2, "phones"), (7, -2, "phones"), (3, -1, "phones"),
                       (4, -1, "phones"), (2, 0, "phones"), (1, 1, "phones"), (0, 2, "phones"), (0, 3, "phones"),
                       (0, 4, "cup"), (0, 5, "cup"), (0, 6, "cup"), (0, 7, "cup"), (-1, 5, "cup"),
                       (-1, 6, "cup")])
_ACC = {
    "headphones": _HEADPHONES,
    "crown": [(x, -1, "gold") for x in range(5, 11)] + [(5, -2, "gold"), (10, -2, "gold"), (7, -2, "gold"),
                                                        (8, -2, "gold"), (7, -3, "gold"), (8, -3, "gold"),
                                                        (7, -1, "jewel"), (8, -1, "jewel"), (5, 0, "gold_dk"),
                                                        (10, 0, "gold_dk")],
    "bow": [(10, -1, "bow"), (14, -1, "bow"), (10, 0, "bow"), (11, 0, "bow"), (12, 0, "bow_dk"),
            (13, 0, "bow"), (14, 0, "bow"), (10, 1, "bow"), (14, 1, "bow")],
    "shades": [(x, 7, "lens") for x in range(3, 13)] + [(x, 8, "lens") for x in (3, 4, 5, 6, 9, 10, 11, 12)]
              + [(4, 7, "white"), (10, 7, "white")],
}

Q_GLYPH = ["###", "..#", ".##", "...", ".#."]
Z_BIG = ["####", "..#.", ".#..", "####"]
Z_SMALL = ["###", "..#", ".#.", "###"]
HEART = [".#.#.", "#####", ".###.", "..#.."]
NOTE = ["..##", "..#.", "###.", "##.."]
ARC1 = [(16, 8), (17, 9), (17, 10), (16, 11)]
ARC2 = [(18, 6), (19, 7), (20, 8), (20, 9), (20, 10), (20, 11), (19, 12), (18, 13)]
CONFETTI = ["#FFD45C", "#FF5C8A", "#6EC8FF", "#5BD96A", "#C9BCFF"]


class Pet(QWidget):
    micClicked = Signal()
    cancelClicked = Signal()
    bodyClicked = Signal()
    menuRequested = Signal(QPoint)
    modeChipClicked = Signal(QPoint)
    langChipClicked = Signal(QPoint)
    moved = Signal(QPoint)

    def __init__(self, look=None, size_px=P):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.side = "left"         # which side of the pet the bubble sits on
        self.P = 0
        self.set_size(size_px)
        self.speed = 1.0
        self.effects = dict(DEFAULT_EFFECTS)
        self.skin = None           # skins.Character when a custom character is active
        self._skin_cache = {}      # (filename, box px, dpr) -> QPixmap, scaled once
        self._skin_state, self._skin_t = None, 0.0
        self._prev_pix, self._xfade_t = None, 0.0
        self._mouth, self._speaking, self._quiet_since = 0.0, False, None   # smoothed voice for animation
        self._mouth_idx, self._mouth_t = 0, 0.0
        self._skin_src = None
        self.setMouseTracking(True)
        self.setWindowTitle("VOX")

        self.state = "idle"
        self.title, self.subtitle = "", ""
        self.mode_label, self.lang_label, self.hint = "Message", "Tanglish", ""
        self.name = "Vox"
        self.levels = deque([0.0] * BARS, maxlen=BARS)
        self.level_fn = lambda: 0.0
        self.lvl = 0.0
        self.t0 = self.t_state = self.active_t = time.time()
        self.hover = None
        self.gaze = (0, 0)
        self.track_gaze = True
        self.fx = "spark"
        self.reading = False       # assist: reading glasses while VOX reads your selection / screen
        self.hold = False          # stay put (a speech bubble is attached to the pet)
        self.action = None         # hyper-mode activity: walk | run | dance | jump | wave | look | sit
        self.act_t = 0.0
        self.facing = 1
        self._linger = 0.0
        self._menu_open = False
        self._press = None
        self._drag = False
        self._noact = False
        self.set_look(look or DEFAULT_LOOK)

        self.anim = QTimer(self)
        self.anim.setInterval(40)
        self.anim.timeout.connect(self._tick)

    # ---------- public API (same as Pill) ----------
    def set_labels(self, mode, lang, hint):
        self.mode_label, self.lang_label, self.hint = mode, lang, hint
        self.update()

    def set_look(self, look):
        self.look = dict(DEFAULT_LOOK, **{k: v for k, v in (look or {}).items() if v})
        self.pal = palette(self.look["color"])
        self.base = _base(self.look["shape"])
        from . import skins
        skin = skins.get(self.look.get("character"))
        if skin is not self.skin:
            if self.skin is not None:
                self.skin.unload()
            self.skin = skin
            self._skin_cache.clear()
            self._prev_pix = None
        self.update()

    def set_size(self, size_px):
        """Resize the pet (art pixel = size_px screen px), keeping it where it stands."""
        size_px = int(size_px)
        if size_px == self.P:
            return
        keep = self.saved_pos() if self.P else None
        self.P = size_px
        self.SPW, self.SPH = SW * size_px, SHT * size_px
        self.setFixedSize(M + BW + GAP + self.SPW + M, self.SPH + 2 * M)
        if hasattr(self, "_skin_cache"):
            self._skin_cache.clear()
        if keep is not None:
            self.place(keep.x(), keep.y())
        self.update()

    def set_prefs(self, speed=None, effects=None):
        if speed:
            self.speed = float(speed)
        if effects is not None:
            self.effects = dict(DEFAULT_EFFECTS, **effects)
        self.update()

    def set_action(self, action):
        if action != self.action:
            self.action, self.act_t = action, time.time()
            if action:
                self.active_t = time.time()

    def set_state(self, state, title="", subtitle=""):
        if state != self.state:
            self.t_state = time.time()
        if state == "done":
            self.fx = random.choice(["spark", "hearts", "confetti"])
        self.state, self.title, self.subtitle = state, title, subtitle
        self.active_t = time.time()
        if state == "rec":
            self.t0 = time.time()
            self.levels = deque([0.0] * BARS, maxlen=BARS)
        self._update_cursor()
        self.update()

    def place(self, x, y):
        """Position by the pet's own top-left (stable no matter which side the bubble is on)."""
        s = self.sprite_rect()
        self.move(int(x - s.x()), int(y - s.y()))
        self.settle()

    def saved_pos(self):
        s = self.sprite_rect()
        return self.pos() + QPoint(int(s.x()), int(s.y()))

    def settle(self):
        """Put the bubble on whichever side of the pet has room on screen."""
        s = self.sprite_rect().translated(QPointF(self.pos()))
        scr = QGuiApplication.screenAt(s.center().toPoint()) or QGuiApplication.primaryScreen()
        a = scr.availableGeometry()
        want = self.side
        if self.side == "left" and s.left() - GAP - BW < a.left():
            want = "right"
        elif self.side == "right" and s.right() + GAP + BW > a.right():
            want = "left"
        if want != self.side:
            old = self.sprite_rect().x()
            self.side = want
            self.move(self.x() + int(old - self.sprite_rect().x()), self.y())
            self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.anim.start()
        if not self._noact:
            try:
                winutil.no_activate(int(self.winId()))
                self._noact = True
            except Exception:
                pass

    def hideEvent(self, e):
        super().hideEvent(e)
        self.anim.stop()

    # ---------- geometry ----------
    def sprite_rect(self):
        return QRectF(M + BW + GAP if self.side == "left" else M, M, self.SPW, self.SPH)

    def pet_rect(self):
        s, P = self.sprite_rect(), self.P
        return QRectF(s.x() + (OX - 1) * P, s.y() + (OY - 1) * P, 18 * P, 17 * P)

    def bubble_rect(self):
        cy = M + (OY + 6.5) * self.P
        return QRectF(M if self.side == "left" else M + self.SPW + GAP, cy - BH / 2, BW, BH)

    def halo_rect(self):
        """Global rect of the pet PLUS the space its effects use (thinking dots, ?, Zz, hearts above the head;
        sparkles and sound waves at the sides). Speech bubbles stay outside this."""
        s, P = self.sprite_rect(), self.P
        top = s.y() + (OY - 5) * P
        return QRectF(s.x(), top, s.width(), s.bottom() - top).translated(QPointF(self.pos())).toAlignedRect()

    def visual_rect(self):
        """Global rect of what's actually visible (pet + its bubble) — what other windows must not cover."""
        P = self.P
        r = self.pet_rect().adjusted(-P, -4 * P, P, P)
        if self.bubble_on() or self.state != "idle":
            r = r.united(self.bubble_rect())
        return r.translated(QPointF(self.pos())).toAlignedRect()

    def bubble_on(self):
        if self.state in ("hi", "busy", "speak") and not self.title:   # silent next to a comic bubble
            return self.hover is not None or self._menu_open
        return (self.state != "idle" or self.hover is not None or self._menu_open
                or time.time() < self._linger)

    def sleeping(self):
        return (self.state == "idle" and self.hover is None and not self._menu_open
                and time.time() - self.active_t > SLEEP_AFTER)

    def regions(self):
        r = self.bubble_rect()
        reg = {"bubble": r, "pet": self.pet_rect(),
               "right": QRectF(r.right() - 38, r.center().y() - 15, 30, 30)}
        if self.state == "idle":
            fm = QFontMetrics(theme.font(9, 600))
            x = r.left() + 12
            for key, text in (("mode", self.mode_label), ("lang", self.lang_label)):
                w = fm.horizontalAdvance(text) + 36
                reg[key] = QRectF(x, r.center().y() - 13, w, 26)
                x += w + 6
        return reg

    def _hit(self, pos):
        reg = self.regions()
        if self.bubble_on():
            for key in ("right", "mode", "lang"):
                if key in reg and reg[key].contains(pos):
                    return None if key == "right" and self.state == "busy" else key
            if reg["bubble"].contains(pos):
                return "bubble"
        if reg["pet"].contains(pos):
            return "pet"
        return None

    # ---------- animation ----------
    # Voice -> animation. Raw mic level jumps around many times a second; animating it directly looks like a
    # glitch. So: smooth it (fast attack, slow release), and decide "speaking" with hysteresis + a hold time.
    SPEAK_ON, SPEAK_OFF, SPEAK_HOLD = 0.14, 0.06, 0.4

    def _update_voice(self, lvl):
        now = time.time()
        k = 0.55 if lvl > self._mouth else 0.18
        self._mouth += (lvl - self._mouth) * k
        if not self._speaking:
            if self._mouth > self.SPEAK_ON:
                self._speaking, self._quiet_since = True, None
        elif self._mouth < self.SPEAK_OFF:
            if self._quiet_since is None:
                self._quiet_since = now
            elif now - self._quiet_since > self.SPEAK_HOLD:
                self._speaking = False
        else:
            self._quiet_since = None

    def _tick(self):
        if self.state in ("rec", "speak"):
            lvl = self.level_fn()
            prev = self.levels[-1] if self.levels else 0
            self.levels.append(max(lvl, prev * 0.55))
            self.lvl = max(lvl, self.lvl * 0.7)
            self._update_voice(lvl)
        else:
            self.lvl = 0.0
            self._mouth, self._speaking, self._quiet_since = 0.0, False, None
        if self.track_gaze and self.effects.get("gaze", True) and self.isVisible():
            c = self.mapToGlobal(self.pet_rect().center().toPoint())
            d = QCursor.pos() - c
            self.gaze = (1 if d.x() > 25 else 0, 1 if d.y() > 60 else 0)
        else:
            self.gaze = (0, 0)
        self.update()

    # ---------- painting ----------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.bubble_on():
            self._paint_bubble(p)
        self.paint_sprite(p, self.sprite_rect().topLeft())

    # -- bubble --
    def _paint_bubble(self, p):
        r = self.bubble_rect()
        rad = 16
        p.setPen(Qt.NoPen)
        for i in range(1, 6):
            p.setBrush(QColor(0, 0, 0, max(0, 20 - i * 3.5)))
            p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), rad + i, rad + i)
        fill = QColor(20, 20, 25, 246)
        tint = QColor(self.pal["body"])
        tint.setAlpha(90)
        p.setBrush(fill)
        p.setPen(QPen(tint, 1.2))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), rad, rad)
        cy = r.center().y()
        if self.side == "left":
            tip, base = r.right() + GAP - 1, r.right() - 1.5
        else:
            tip, base = r.left() - GAP + 1, r.left() + 1.5
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawPolygon(QPolygonF([QPointF(base, cy - 7), QPointF(tip, cy), QPointF(base, cy + 7)]))

        reg = self.regions()
        st = self.state
        if st == "idle":
            self._chip(p, reg["mode"], self.mode_label, self.hover == "mode")
            self._chip(p, reg["lang"], self.lang_label, self.hover == "lang")
            self._more(p, reg["right"])
        elif st == "rec":
            self._paint_wave(p, r, reg["right"])
        elif st == "busy":
            dots = "." * (1 + int(time.time() * 3) % 3)
            self._two_lines(p, r, self.title + dots, self.subtitle, right_pad=14)
        else:
            col = {"done": QColor(theme.OK), "warn": QColor(theme.WARN), "error": QColor(theme.ERR)}.get(
                st, self.pal["body"])
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(r.left() + 16, r.top() + 18 if self.subtitle else cy), 3.5, 3.5)
            self._two_lines(p, r, self.title, self.subtitle, left_pad=26)
            self._more(p, reg["right"])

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

    def _paint_wave(self, p, r, rr):
        el = int(time.time() - self.t0)
        p.setFont(theme.font(9.5, 600))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(r.right() - 92, r.top(), 48, r.height()), Qt.AlignVCenter | Qt.AlignRight,
                   f"{el // 60}:{el % 60:02d}")
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.REC))
        if int(time.time() * 2) % 2 == 0:
            p.drawEllipse(QPointF(r.left() + 16, r.center().y()), 4, 4)
        x0, x1 = r.left() + 28, r.right() - 98
        n = len(self.levels)
        step = (x1 - x0) / n
        cy = r.center().y()
        for i, lv in enumerate(self.levels):
            h = max(3.0, min(1.0, lv ** 0.7) * 30)
            p.setBrush(QColor(255, 255, 255, int(90 + 165 * (i / n))))
            p.drawRoundedRect(QRectF(x0 + i * step, cy - h / 2, max(2.0, step - 2.2), h), 1.5, 1.5)
        if self.hover == "right":
            p.setBrush(QColor(theme.SURFACE2))
            p.drawEllipse(rr)
        icons.cross(p, rr.center(), 26, theme.TEXT if self.hover == "right" else theme.MUTED, 2)

    def _two_lines(self, p, r, title, sub, left_pad=14, right_pad=44):
        x, w = r.left() + left_pad, r.width() - left_pad - right_pad
        p.setFont(theme.font(10, 600))
        p.setPen(QColor(theme.TEXT))
        fm = QFontMetrics(p.font())
        if sub:
            p.drawText(QRectF(x, r.top() + 8, w, 20), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(title, Qt.ElideRight, int(w)))
            p.setFont(theme.font(8.5))
            p.setPen(QColor(theme.MUTED))
            fm2 = QFontMetrics(p.font())
            p.drawText(QRectF(x, r.top() + 28, w, 18), Qt.AlignVCenter | Qt.AlignLeft,
                       fm2.elidedText(sub.replace("\n", " "), Qt.ElideRight, int(w)))
        else:
            p.drawText(QRectF(x, r.top(), w, r.height()), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(title, Qt.ElideRight, int(w)))

    # -- the pet (also used by the Settings preview) --
    def skin_state(self, st, act, asleep, petted):
        """Which custom-character state matches what VOX is doing right now."""
        if act in ("poof_out", "poof_in"):
            return "teleporting"
        if act in ("walk", "run"):
            return "running"
        if act in ("dance", "jump"):
            return {"dance": "dancing", "jump": "jumping"}[act]
        if act == "wave":
            return "happy"
        if st == "speak":                      # reading aloud: mouth frames follow the voice
            return "talking"
        if st == "rec":
            return "talking" if self._speaking else "listening"
        named = {"busy": "thinking", "done": "happy", "hi": "happy", "warn": "confused", "error": "error"}.get(st)
        if named:
            return named
        return "sleeping" if asleep else "happy" if petted else "idle"

    def paint_sprite(self, p, origin):
        P = self.P
        now = time.time()
        spd = self.speed
        t = now * spd
        dt = (now - self.t_state) * spd
        st = self.state
        asleep = self.sleeping()
        petted = st == "idle" and self.hover == "pet"
        act = self.action if st == "idle" and not petted else None
        adt = (now - self.act_t) * spd
        cheer = st == "hi" or (st == "done" and dt < 2.5)
        sx, sy = origin.x(), origin.y()
        bob = hx = lf = rf = 0
        step = 0
        if act == "walk":
            step = int(t / 0.16) % 2
            bob = step
            lf, rf = (-1, 0) if step else (0, 1)
        elif act == "run":
            step = int(t / 0.09) % 2
            bob = -step
            lf, rf = (-1, 1) if step else (0, 0)
        elif act == "dance":
            bob = -(int(t / 0.3) % 2)
            hx = 1 if int(t / 0.6) % 2 else -1
            cheer = True
        elif act == "jump":
            bob = -round(4 * abs(math.sin(math.pi * adt / 0.7)))
            cheer = bob < -1
        elif st == "idle":
            bob = 0 if petted else int(t / (1.2 if asleep else 0.6)) % 2
        elif st in ("rec", "speak"):
            bob = 0 if self.skin is not None else (1 if self._mouth > 0.3 else 0)
        elif st == "busy":
            bob = int(t / 0.3) % 2
        elif st in ("done", "hi"):
            bob = -round(3 * abs(math.sin(math.pi * dt / 0.4))) if dt < 0.8 else int(t / 0.6) % 2
        elif st == "error" and dt < 0.5:
            hx = 1 if int(dt * 20) % 2 else -1
        if not self.effects.get("motion", True):
            bob = hx = 0

        poof = None
        if act in ("poof_out", "poof_in"):       # teleport: fade out/in inside a burst of sparkles
            k = min(1.0, (now - self.act_t) / 0.32)   # real time: the trip itself is timed in real seconds
            poof = k
            p.setOpacity(1 - k if act == "poof_out" else k)

        # ground shadow + recording glow (smooth)
        cx = sx + (OX + 8) * P
        p.setPen(Qt.NoPen)
        if self.effects.get("shadow", True):
            p.setBrush(QColor(0, 0, 0, 70 if bob >= 0 else 40))
            p.drawEllipse(QPointF(cx, sy + (OY + 15.4) * P), 6.5 * P + min(bob, 0) * P, P * 0.9)
        if st == "rec" and self.effects.get("glow", True):
            g = QRadialGradient(QPointF(cx, sy + (OY + 6.5) * P), 11 * P)
            g.setColorAt(0, theme.qc(theme.REC, int(50 + min(1.0, self._mouth * 1.5) * 120)))
            g.setColorAt(1, theme.qc(theme.REC, 0))
            p.setBrush(g)
            p.drawEllipse(QPointF(cx, sy + (OY + 6.5) * P), 11 * P, 11 * P)

        pal = self.pal
        led = pal["band_hi"]
        if st == "rec":
            led = QColor(theme.REC) if int(t * 2) % 2 == 0 else pal["band_hi"]
        elif st == "busy":
            led = QColor(theme.ACCENT_HI) if int(t * 4) % 2 == 0 else pal["band_hi"]
        elif st in ("done", "hi"):
            led = QColor(theme.OK)
        elif st == "error":
            led = QColor(theme.ERR)

        def col(c):
            if isinstance(c, QColor):
                return QColor(c)
            if c == "led":
                return QColor(led)
            return QColor(pal[c]) if c in pal else QColor(FIXED.get(c, c))

        def dot(x, y, c, follow=True, alpha=255):
            q = col(c)
            q.setAlpha(alpha)
            X = sx + (OX + x + (hx if follow else 0)) * P
            Y = sy + (OY + y + (bob if follow else 0)) * P
            p.fillRect(QRectF(X, Y, P, P), q)

        def glyph(rows, x, y, c, alpha=255):
            for j, row in enumerate(rows):
                for i, ch in enumerate(row):
                    if ch == "#":
                        dot(x + i, y + j, c, False, alpha)

        if self.skin is not None and self.skin.resolve("idle") is not None:
            self._paint_skin(p, sx, sy, st, act, asleep, petted, t, dt, adt, bob, hx, poof, now)
            p.setRenderHint(QPainter.Antialiasing, False)
        else:
            p.setRenderHint(QPainter.Antialiasing, False)
            self._paint_pixel_body(dot, st, t, act, cheer, step, lf, rf, asleep, petted)

        self._paint_fx(dot, glyph, st, t, dt, asleep, petted, act, step)
        if poof is not None:
            p.setOpacity(1.0)
            if self.effects.get("particles", True):
                r = 3 + poof * 8 if act == "poof_out" else 11 - poof * 8
                fade = int(255 * (1 - abs(poof - 0.5)))
                for i in range(8):
                    a = i * math.pi / 4 + t * 2
                    bx, by = 7.5 + r * math.cos(a), 6 + r * 0.8 * math.sin(a)
                    c = ("spark", "heart", "wave")[i % 3]
                    dot(round(bx), round(by), c, False, fade)
                    if i % 2 == 0:
                        for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            dot(round(bx) + ddx, round(by) + ddy, c, False, fade // 2)
        p.setRenderHint(QPainter.Antialiasing, True)

    def _paint_pixel_body(self, dot, st, t, act, cheer, step, lf, rf, asleep, petted):
        for xs, off in (((4, 5, 6), lf), ((9, 10, 11), rf)):   # feet stay planted while the head bobs
            for x in xs:
                dot(x + off, 13, "foot", False)
                dot(x + off, 14, "out", False)

        if cheer:                                # arms up, waving
            w = int(t / 0.22) % 2
            for ax in (0, 15):
                k = w if ax == 0 else 1 - w
                dot(ax, 3 + k, "foot")
                dot(ax, 4 + k, "foot")
        elif act == "wave":
            w = int(t / 0.2) % 2
            dot(0, 8, "foot")
            dot(0, 9, "foot")
            dot(15 + w, 3, "foot")
            dot(15, 4, "foot")
            dot(15, 5, "foot")
        elif act in ("walk", "run"):             # arms swing opposite to each other
            dot(0, 8 - step, "foot")
            dot(0, 9 - step, "foot")
            dot(15, 7 + step, "foot")
            dot(15, 8 + step, "foot")
        else:
            for ax in (0, 15):
                dot(ax, 8, "foot")
                dot(ax, 9, "foot")

        for (x, y), c in self.base.items():
            dot(x, y, c)
        for x, y, c in _EXTRAS.get(self.look["shape"], []):
            dot(x, y, c)
        if self.look["shape"] in ("mic", "robot"):
            dot(7, 5, "led")
            dot(8, 5, "led")
        acc = self.look["accessory"]
        if acc != "shades":
            for x, y, c in _ACC.get(acc, []):
                dot(x, y, c)
        self._paint_face(dot, st, t, asleep, petted, act)
        if st == "busy" and self.reading and acc != "shades":      # round reading glasses
            for ex in (3, 9):
                for x, y in ((0, 7), (0, 8), (0, 9), (3, 7), (3, 8), (3, 9), (1, 6), (2, 6), (1, 10), (2, 10)):
                    dot(ex + x, y, "gold")
            dot(7, 7, "gold")
            dot(8, 7, "gold")
        if acc == "shades":
            for x, y, c in _ACC["shades"]:
                dot(x, y, c)

    # -- custom character (your images) --
    def _scaled(self, fname, box):
        dpr = self.devicePixelRatioF() or 1.0
        key = (fname, box, dpr, id(self.skin), self.skin.version)
        pm = self._skin_cache.get(key)
        if pm is None:
            img = self.skin.image(fname)
            target = max(1, int(box * dpr))
            # small pixel-art stays crisp; big artwork gets smooth scaling
            mode = Qt.FastTransformation if max(img.width(), img.height()) * 2 <= target else Qt.SmoothTransformation
            pm = QPixmap.fromImage(img.scaled(target, target, Qt.KeepAspectRatio, mode))
            pm.setDevicePixelRatio(dpr)
            if len(self._skin_cache) > 160:       # bounded: frames of one character at one size
                self._skin_cache.clear()
            self._skin_cache[key] = pm
        return pm

    def _paint_skin(self, p, sx, sy, st, act, asleep, petted, t, dt, adt, bob, hx, poof, now):
        P, sk = self.P, self.skin
        want = self.skin_state(st, act, asleep, petted)
        src = sk.resolve(want)
        if want != self._skin_state:
            if src != self._skin_src:               # different images: short crossfade from what was on screen
                self._prev_pix = getattr(self, "_last_pix", None)
                self._xfade_t = now
            self._skin_state, self._skin_t, self._skin_src = want, now, src
        frames = sk.frames(src)
        n = len(frames)
        if st in ("rec", "speak") and src == "talking" and n > 1:
            # mouth follows your (smoothed) voice, changing at most ~11 times a second like real lip-sync
            target = min(n - 1, int(round(min(1.0, self._mouth * 1.8) * (n - 1))))
            if target != self._mouth_idx and now - self._mouth_t >= 0.09:
                self._mouth_idx += 1 if target > self._mouth_idx else -1   # step through frames, no jumps
                self._mouth_t = now
            self._mouth_idx = max(0, min(n - 1, self._mouth_idx))
            idx = self._mouth_idx
        else:
            idx = int((now - self._skin_t) * self.speed * sk.fps(src)) % n
        box = 18 * P
        pix = self._scaled(frames[idx], box)
        self._last_pix = pix

        # simulated movement on top of the frames (motion, not a new facial expression)
        sxs = sys_ = 1.0
        rot = 0.0
        pivot_mid = False
        if self.effects.get("motion", True):
            if want == "idle":
                b = math.sin(t * 2.5)
                sxs, sys_ = 1 - .012 * b, 1 + .025 * b
            elif want == "sleeping":
                b = math.sin(t * 1.2)
                sxs, sys_ = 1 + .01 * b, 1 + .02 * b
            elif want == "talking":
                sxs = sys_ = 1 + .05 * min(1.0, self._mouth * 1.5)
            elif want == "listening":
                sxs = sys_ = 1 + .015 * math.sin(t * 3)
            elif want == "thinking":
                rot = 5 * math.sin(t * 1.6)
            elif want == "happy":
                if petted:
                    rot = 4 * math.sin(t * 4)
                elif dt < 0.4:
                    sxs = sys_ = 1 + .1 * math.sin(math.pi * dt / 0.4)
            elif want == "confused":
                rot = 7 * math.sin(t * 3.5)
            elif want == "error":
                sxs, sys_ = 1.03, .95
            elif want == "dancing":
                rot = 9 * math.sin(t * 5)
            elif want == "running":
                rot = (10 if act == "run" else 5) * self.facing
            elif want == "jumping":
                ph = (adt % 0.7) / 0.7
                if ph < .12 or ph > .9:
                    sxs, sys_ = 1.08, .9
            elif want == "teleporting" and poof is not None:
                s = max(.05, 1 - poof if act == "poof_out" else poof)
                sxs = sys_ = s
                rot = 360 * poof * (1 if act == "poof_out" else -1)
                pivot_mid = True
        flip = want == "running" and sk.mirror and self.facing < 0

        ax = sx + (OX + 8 + hx) * P
        ay = sy + (OY + 15 + bob) * P
        base_op = p.opacity()
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.translate(ax, ay)

        def draw(pm, op):
            if pm is None or op <= 0:
                return
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            p.save()
            if pivot_mid:
                p.translate(0, -h / 2)
                p.rotate(rot)
                p.scale(sxs, sys_)
                p.translate(0, h / 2)
            else:
                p.rotate(rot)
                p.scale(-sxs if flip else sxs, sys_)
            p.setOpacity(base_op * op)
            p.drawPixmap(QRectF(-w / 2, -h, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
            p.restore()

        k = (now - self._xfade_t) / 0.12
        if k < 1 and self._prev_pix is not None and self._prev_pix is not pix:
            draw(self._prev_pix, 1 - k)
            draw(pix, k)
        else:
            draw(pix, 1.0)
        p.restore()

    def _paint_face(self, dot, st, t, asleep, petted, act):
        gx, gy = self.gaze
        if act in ("walk", "run"):
            gx, gy = (1 if self.facing > 0 else 0), 0
        elif act == "look":
            gx, gy = int(t / 0.7) % 2, 0
        if act in ("dance", "jump", "wave"):
            st = "hi"   # happy face

        def eyes(y=7):
            for ex in (4, 10):
                for a in (0, 1):
                    for b in (0, 1, 2):
                        dot(ex + a, y + b, "eye")
                dot(ex + gx, y + gy, "glint")

        def lines(y=9):
            for x in (4, 5, 10, 11):
                dot(x, y, "eye")

        def happy():
            for ex in (3, 9):
                for x, y in ((0, 9), (1, 8), (2, 8), (3, 9)):
                    dot(ex + x, y, "eye")

        def cheeks():
            for x in (2, 3, 12, 13):
                dot(x, 10, "cheek")

        if st == "idle":
            if asleep:
                lines()
                dot(7, 10, "mouth")
            elif petted:
                happy()
                for x, y in ((6, 10), (7, 11), (8, 11), (9, 10)):
                    dot(x, y, "mouth")
            else:
                lines() if (t % 4.2) < 0.14 else eyes()
                dot(7, 10, "mouth")
                dot(8, 10, "mouth")
            cheeks()
        elif st in ("rec", "speak"):
            lines() if (t % 5.0) < 0.12 else eyes()
            xs = (6, 7, 8, 9) if self._mouth > 0.35 else (7, 8)
            for x in xs:
                dot(x, 10, "mouth")
            if self._speaking:
                for x in xs:
                    dot(x, 11, "mouth")
                dot(7, 11, "tongue")
                dot(8, 11, "tongue")
            cheeks()
        elif st == "busy":
            look = 1 if math.sin(t * 3) > 0 else 0
            for ex in (4, 10):
                for a in (0, 1):
                    for b in (7, 8, 9):
                        dot(ex + a, b, "white")
                dot(ex + look, 7, "out")
                dot(ex + look, 8, "out")
            dot(7, 10, "mouth")
            dot(8, 10, "mouth")
        elif st in ("done", "hi"):
            happy()
            for x, y in ((5, 10), (6, 11), (7, 11), (8, 11), (9, 11), (10, 10)):
                dot(x, y, "mouth")
            dot(7, 11, "tongue")
            dot(8, 11, "tongue")
            cheeks()
        elif st == "warn":
            lines()
            for x, y in ((6, 11), (7, 10), (8, 11), (9, 10)):
                dot(x, y, "mouth")
        else:  # error
            for ex in (3, 10):
                for x, y in ((0, 0), (2, 0), (1, 1), (0, 2), (2, 2)):
                    dot(ex + x, 7 + y, "eye")
            for x, y in ((7, 10), (8, 10), (7, 11), (8, 11)):
                dot(x, y, "mouth")

    def _paint_fx(self, dot, glyph, st, t, dt, asleep, petted, act=None, step=0):
        if st in ("rec", "speak") and not act:
            if not self.effects.get("waves", True):
                return
        elif not self.effects.get("particles", True):
            return
        if act == "run":
            back = -2 if self.facing > 0 else 17
            dot(back, 14, "light", False, 170 if step else 90)
            dot(back - self.facing, 13 + step, "light", False, 90)
            return
        if act == "dance":
            k = int(t / 0.6) % 2
            glyph(NOTE, 16 if k else -4, -3 + int(t * 2) % 2, "spark")
            glyph(NOTE, -4 if k else 16, 1, "wave", 150)
            return
        if act == "wave" and int(t / 0.4) % 2:
            glyph(HEART, 17, -4, "heart", 200)
            return
        if st in ("rec", "speak"):
            pulse = int(t * 6) % 3
            for arc, need in ((ARC1, 0.06), (ARC2, 0.3)):
                if self._mouth > need:
                    a = 230 if pulse else 150
                    for x, y in arc:
                        dot(x, y, "wave", alpha=a)
                        dot(15 - x, y, "wave", alpha=a)
        elif st == "busy":
            k = int(t * 3) % 4
            for i, x in enumerate((6, 8, 10)):
                if i < k:
                    dot(x, -3, "light", False)
        elif st in ("done", "hi"):
            fx = "spark" if st == "hi" else self.fx
            if fx == "hearts":
                rise = int(dt * 4) % 4
                glyph(HEART, 15, -4 + (3 - rise) // 2, "heart", 255 if rise < 3 else 120)
                glyph(HEART, -5, -2 - rise // 2, "heart", 160)
            elif fx == "confetti" and dt < 3:
                for i in range(12):
                    x = (i * 7) % 26 - 5
                    y = int(-4 + (dt * 9 + i * 5) % 19)
                    dot(x, y, CONFETTI[i % len(CONFETTI)], False)
            else:
                on = int(t * 5) % 2
                for sx, sy in ((-3, -1), (17, 1), (15, -3)):
                    if on:
                        for x, y in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                            dot(sx + x, sy + y, "spark", False)
                    else:
                        dot(sx, sy, "spark", False)
        elif st == "warn":
            glyph(Q_GLYPH, 15, -4, "spark")
        elif st == "error":
            for x, y in ((17, 0), (16, 1), (17, 1), (16, 2), (17, 2)):
                dot(x, y, "sweat")
        elif petted:
            rise = int(t * 3) % 3
            glyph(HEART, 15, -2 - rise, "heart", 240 - rise * 60)
        elif asleep:
            phase = int(t / 0.9) % 2
            glyph(Z_BIG, 13, -3 + phase, "zz", 230)
            glyph(Z_SMALL, 18, -4 + (1 - phase), "zz", 140)

    # ---------- mouse ----------
    def _update_cursor(self):
        clickable = self.hover in ("right", "mode", "lang") or (
            self.hover == "pet" and self.state != "busy") or (
            self.hover == "bubble" and self.state in ("done", "warn", "error"))
        self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
        tips = {"pet": ("Click to finish" if self.state == "rec" else
                        "" if self.state == "busy" else f"Click to talk to {self.name}  ({self.hint})"),
                "right": "Cancel" if self.state == "rec" else "Menu",
                "mode": "Writing style", "lang": "Output language",
                "bubble": "Open result" if self.state in ("done", "warn", "error") else ""}
        self.setToolTip(tips.get(self.hover, ""))

    def _open_menu(self, signal, pt):
        """Keep the bubble on screen while one of its menus is open (exec() blocks inside emit)."""
        self._menu_open = True
        try:
            signal.emit(pt)
        finally:
            self._menu_open = False
            self._linger = time.time() + 0.8
            self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = (e.globalPosition().toPoint(), self.pos())
            self._drag = False
        elif e.button() == Qt.RightButton:
            self._open_menu(self.menuRequested, e.globalPosition().toPoint())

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
            if h is not None:
                self.active_t = time.time()
            self.hover = h
            self._update_cursor()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or not self._press:
            return
        self._press = None
        if self._drag:
            self._drag = False
            self.settle()
            self.moved.emit(self.saved_pos())
            return
        hit = self._hit(e.position())
        reg = self.regions()
        if hit == "pet" and self.state != "busy":
            self.micClicked.emit()
        elif hit == "right":
            if self.state == "rec":
                self.cancelClicked.emit()
            elif self.state != "busy":
                self._open_menu(self.menuRequested, self.mapToGlobal(reg["right"].bottomLeft().toPoint()))
        elif hit in ("mode", "lang"):
            pt = self.mapToGlobal(reg[hit].bottomLeft().toPoint() + QPoint(0, 6))
            self._open_menu(self.modeChipClicked if hit == "mode" else self.langChipClicked, pt)
        elif hit == "bubble" and self.state in ("done", "warn", "error"):
            self.bodyClicked.emit()

    def leaveEvent(self, _):
        if self.hover is not None:
            self._linger = time.time() + 0.8
        self.hover = None
        self._update_cursor()
        self.update()


class PetPreview(QWidget):
    """Live, animated pet for Settings / Character Studio. Click it to cycle through its reactions,
    or call show_state() with a character state (idle, listening, talking, ... teleporting)."""
    STATES = ["idle", "rec", "busy", "done", "warn", "error", "dance", "walk", "run", "jump", "wave"]
    ACTIONS = {"dance", "walk", "run", "jump", "wave"}
    # character state -> (VOX state, hyper action, mic level) that produces it — the same path the real pet uses
    DRIVE = {"idle": ("idle", None, 0), "listening": ("rec", None, 0), "talking": ("rec", None, 1),
             "thinking": ("busy", None, 0), "happy": ("done", None, 0), "confused": ("warn", None, 0),
             "error": ("error", None, 0), "sleeping": ("idle", None, 0), "jumping": ("idle", "jump", 0),
             "running": ("idle", "run", 0), "dancing": ("idle", "dance", 0), "teleporting": ("idle", "poof", 0)}

    def __init__(self, look=None, parent=None, size_px=5):
        super().__init__(parent)
        self.pet = Pet(look, size_px)
        self.pet.track_gaze = False
        self.talk = 0.75
        self.pet.level_fn = lambda: abs(math.sin(time.time() * 4.5)) * self.talk
        self.i = 0
        self.forced = None
        self.setFixedSize(self.pet.SPW + 20, self.pet.SPH + 10)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to see its reactions")
        self.timer = QTimer(self, interval=40, timeout=self._tick)
        self.timer.start()

    def set_look(self, look, celebrate=True):
        self.pet.set_look(look)
        self.pet.set_action(None)
        self.forced = None
        self.pet.set_state("hi" if celebrate else "idle")
        self.i = -1

    def set_prefs(self, speed=None, effects=None):
        self.pet.set_prefs(speed, effects)

    def show_state(self, cstate):
        """Play one character state exactly as the live pet would reach it."""
        st, act, lvl = self.DRIVE[cstate]
        self.forced = cstate
        self.talk = 0.0 if cstate == "listening" else 0.75
        self.pet.set_state(st)
        self.pet.active_t = time.time() - (999 if cstate == "sleeping" else 0)
        self.pet.set_action("poof_out" if act == "poof" else act)

    def _tick(self):
        if self.forced == "teleporting":       # loop the poof out / in
            if time.time() - self.pet.act_t > 0.42:
                self.pet.set_action("poof_in" if self.pet.action == "poof_out" else "poof_out")
        elif self.forced == "sleeping":
            self.pet.active_t = time.time() - 999
        self.pet._tick()
        self.update()

    def mousePressEvent(self, _):
        self.forced = None
        self.i = (self.i + 1) % len(self.STATES)
        s = self.STATES[self.i]
        self.pet.set_state("idle" if s in self.ACTIONS else s)
        self.pet.set_action(s if s in self.ACTIONS else None)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self.pet.paint_sprite(p, QPointF(10, 5))
