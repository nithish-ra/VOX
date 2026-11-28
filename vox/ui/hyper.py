"""HYPER mode: the pet roams the whole screen — corners, edges, anywhere — and walks, runs, dances, jumps, waves.

It is designed not to get in your way:
- it only RESTS in safe places: bare desktop, corners and edges (never over the middle of an open window),
  and keeps clear of title bars / tabs at the top, scrollbars at the right, and any open VOX window,
- short trips are a quick dash; long trips are a teleport (poof!) so it never strolls across your content,
- if something interrupts a trip (you start scrolling, the pointer comes near) it finishes the trip
  instantly instead of stopping mid-screen,
- while resting it picks spots away from the pointer, and freezes if the pointer comes near (so you can click it),
- while you're scrolling / typing / moving the mouse it calms down,
- during full-screen apps (videos, games, slides) it sits still,
- it stops whenever you're dictating, hovering it, dragging it, or have its menu open.
"""
import math
import os
import random
import time

from PySide6.QtCore import QObject, QPointF, QRectF, QTimer
from PySide6.QtGui import QCursor, QGuiApplication

from .. import winutil
from .pet import OX, OY

TICK = 0.04
SPEED = {"walk": 110.0, "run": 300.0}      # px / second
WALK_MAX = 220                              # longer than this -> run
TELEPORT_MIN = 520                          # longer than this -> poof!
POOF = 0.32                                 # seconds for each half of a teleport
AVOID = 320                                 # keep this far (px) from the mouse when choosing a spot
NEAR = 200                                  # pointer this close to a resting pet -> freeze
ACTIVE = 2.0                                # input within this many seconds = you're busy, stay calm
TOP_CLEAR = 72                              # stay below title bars / browser tabs
RIGHT_CLEAR = 28                            # stay off scrollbars on the right edge
SPOT_KINDS = [("corner", 35), ("edge", 45), ("free", 20)]
BUSY_CHOICES = [("sit", 6), ("look", 3)]
FREE_CHOICES = [("walk", 34), ("dance", 14), ("jump", 10), ("wave", 8), ("look", 10), ("sit", 16)]
DURATION = {"dance": (3, 5), "jump": (1.4, 1.4), "wave": (2, 2.5), "look": (2.5, 4), "sit": (3, 7)}


def pet_bounds(pet, area):
    """Allowed range for the sprite's top-left so the visible pet stays on screen and off busy strips."""
    P = pet.P
    x0 = area.left() - (OX - 1) * P + 4
    x1 = area.right() - (OX + 17) * P - RIGHT_CLEAR
    y0 = area.top() + TOP_CLEAR - (OY - 4) * P      # ears/accessories may poke up, the head stays clear
    y1 = area.bottom() - (OY + 15) * P + 2          # feet on the bottom edge
    return x0, x1, y0, y1


def body_rect_at(pet, sprite_pos):
    """Global rect of the pet's body if its sprite top-left were at sprite_pos."""
    pr, sr = pet.pet_rect(), pet.sprite_rect()
    return QRectF(sprite_pos + (pr.topLeft() - sr.topLeft()), pr.size())


class Roamer(QObject):
    def __init__(self, pet, home_fn, avoid_fn=lambda: []):
        super().__init__(pet)
        self.pet, self.home_fn, self.avoid_fn = pet, home_fn, avoid_fn
        self.on = False
        self.returning = False
        self.pos = None            # float sprite position (global)
        self.target = None
        self.speed = 0.0
        self.tp = None             # teleport in progress: {"to": QPointF, "t0": float, "moved": bool}
        self.until = 0.0
        self.next = 0.0
        self._fs, self._fs_t = False, 0.0
        self._last = time.time()
        self.timer = QTimer(self, interval=int(TICK * 1000), timeout=self._tick)

    # ---------- control ----------
    def start(self):
        self.on, self.returning = True, False
        self.next = time.time() + 1.0
        self._last = time.time()
        self.timer.start()

    def stop(self):
        """Turn hyper off: go back home, then stand still."""
        self.on = False
        self.pet.set_action(None)
        home = self.home_fn()
        if home is None:
            if not self.tp:
                self.timer.stop()
            return
        self._sync()
        self.returning = True
        self._travel(QPointF(home))

    def teleport_to(self, sprite_pos):
        """Poof to a spot (used to dodge a VOX window that would cover the pet); works with hyper on or off."""
        self._sync()
        self.target = None
        self.tp = {"to": QPointF(sprite_pos), "t0": time.time(), "moved": False}
        self.pet.set_action("poof_out")
        if not self.timer.isActive():
            self._last = time.time()
            self.timer.start()

    def free_corner(self, blocked):
        """A corner sprite position whose pet body doesn't touch `blocked` (QRect/QRectF), or None."""
        x0, x1, y0, y1 = pet_bounds(self.pet, self._area())
        for pos in (QPointF(x1, y1), QPointF(x0, y1), QPointF(x1, y0), QPointF(x0, y0)):
            if not body_rect_at(self.pet, pos).intersects(QRectF(blocked)):
                return pos
        return None

    # ---------- helpers ----------
    def _sync(self):
        cur = QPointF(self.pet.saved_pos())
        if self.pos is None or (cur - self.pos).manhattanLength() > 3:   # it was dragged / re-placed
            self.pos = cur

    def _area(self):
        c = self.pet.mapToGlobal(self.pet.pet_rect().center().toPoint())
        scr = QGuiApplication.screenAt(c) or QGuiApplication.primaryScreen()
        return scr.availableGeometry()

    def _travel(self, target):
        """Dash for short trips, poof for long ones — never a slow stroll across your content."""
        dist = math.hypot(target.x() - self.pos.x(), target.y() - self.pos.y())
        if dist > TELEPORT_MIN:
            self.teleport_to(target)
            return
        how = "walk" if dist <= WALK_MAX else "run"
        self.target, self.speed = target, SPEED[how]
        self.pet.set_action(how)

    def _finish_trip(self):
        """Interrupted mid-trip: don't stop in the middle of the screen — arrive now."""
        if self.target is not None:
            if (self.target - self.pos).manhattanLength() > 60:
                self.teleport_to(self.target)
            else:
                self._arrive(self.target, time.time())

    def _arrive(self, where, now):
        self.pos = QPointF(where)
        self.pet.place(round(self.pos.x()), round(self.pos.y()))
        self.target = None
        self.pet.set_action(None)
        if self.returning:
            self.returning = False
        if not self.on:
            self.timer.stop()
        self.next = now + random.uniform(1.5, 4)

    def _blocked(self, sprite_pos):
        body = body_rect_at(self.pet, sprite_pos).adjusted(-10, -10, 10, 10)
        return any(body.intersects(QRectF(r)) for r in self.avoid_fn())

    def _candidate(self, area):
        x0, x1, y0, y1 = pet_bounds(self.pet, area)
        kind = random.choices([k for k, _ in SPOT_KINDS], [w for _, w in SPOT_KINDS])[0]
        j = lambda: random.uniform(0, 40)  # noqa: E731
        if kind == "corner":
            return kind, QPointF(random.choice((x0 + j(), x1 - j())), random.choice((y0 + j(), y1 - j())))
        if kind == "edge":
            side = random.choice(("left", "right", "top", "bottom"))
            if side in ("left", "right"):
                return kind, QPointF(x0 + j() if side == "left" else x1 - j(), random.uniform(y0, y1))
            return kind, QPointF(random.uniform(x0, x1), y0 + j() if side == "top" else y1 - j())
        return kind, QPointF(random.uniform(x0, x1), random.uniform(y0, y1))

    def _pick_spot(self, area, mouse):
        """Rest only somewhere safe: bare desktop, a corner or an edge — far from the pointer and VOX windows."""
        dpr = self.pet.devicePixelRatioF()
        best, best_score = None, 0.0
        for _ in range(18):
            kind, s = self._candidate(area)
            body = body_rect_at(self.pet, s)
            c = body.center()
            if math.hypot(c.x() - mouse.x(), c.y() - mouse.y()) < AVOID:
                continue
            if (s - self.pos).manhattanLength() < 160 or self._blocked(s):
                continue
            free = winutil.is_free_spot(c.x() * dpr, c.y() * dpr, os.getpid())
            if kind == "free" and not free:
                continue                      # open space is only OK if nothing is there
            score = (5.0 if free else 1.0) * random.uniform(0.5, 1.0)
            if score > best_score:
                best, best_score = s, score
        return best

    def _paused(self):
        p = self.pet
        return (not p.isVisible() or p.state != "idle" or p.hover is not None or p._menu_open
                or p._press is not None or getattr(p, "hold", False))

    # ---------- main loop ----------
    def _tick(self):
        pet, now = self.pet, time.time()
        elapsed = min(0.25, now - self._last)   # move by real time, not by tick count
        self._last = now

        if self.tp:                              # teleport: poof out -> jump -> poof in
            tp, dt = self.tp, now - self.tp["t0"]
            if self._paused() or dt >= 2 * POOF:
                self.tp = None
                self._arrive(tp["to"], now)
            elif dt >= POOF and not tp["moved"]:
                tp["moved"] = True
                self.pos = QPointF(tp["to"])
                pet.place(round(self.pos.x()), round(self.pos.y()))
                pet.set_action("poof_in")
            return

        if self._paused():
            if self.target is not None and pet.isVisible():
                self._finish_trip()
            if pet.action and not self.tp:
                pet.set_action(None)
            self.next = max(self.next, now + 2.0)
            return
        self._sync()
        if now - self._fs_t > 1.0:
            self._fs, self._fs_t = winutil.fullscreen_app(), now
        if self._fs and not self.returning:
            self._finish_trip()
            if not self.tp:
                pet.set_action(None)
            return

        mouse = QCursor.pos()
        body = body_rect_at(pet, self.pos)
        near = (abs(mouse.x() - body.center().x()) < NEAR and abs(mouse.y() - body.center().y()) < NEAR)
        busy = winutil.idle_seconds() < ACTIVE

        if self.target is not None:              # travelling
            if (near or busy) and not self.returning:
                self._finish_trip()
                return
            d = self.target - self.pos
            dist = math.hypot(d.x(), d.y())
            stepd = self.speed * elapsed
            if dist <= stepd:
                self._arrive(self.target, now)
            else:
                self.pos += d * (stepd / dist)
                if abs(d.x()) > 1:
                    pet.facing = 1 if d.x() > 0 else -1
                pet.place(round(self.pos.x()), round(self.pos.y()))
            return
        if not self.on:
            self.timer.stop()
            return

        # a VOX window (Settings, History, result card) opened over the pet: step out of its way
        if self._blocked(self.pos):
            spot = self._pick_spot(self._area(), mouse)
            if spot is not None:
                self.teleport_to(spot)
            return

        if near:                                 # pointer nearby (maybe to click it): freeze politely
            if pet.action not in (None, "sit", "look"):
                pet.set_action("look")
                self.until = now + 1.5
            self.next = max(self.next, now + 1.5)
            return
        if busy and pet.action not in (None, "sit", "look"):
            pet.set_action("sit")
            self.until = now + 3

        if pet.action and now < self.until:
            return
        if pet.action:
            pet.set_action(None)
            self.next = now + random.uniform(1.0, 3.0)
        if now < self.next:
            return

        choices = BUSY_CHOICES if busy else FREE_CHOICES
        what = random.choices([c for c, _ in choices], [w for _, w in choices])[0]
        if what == "walk":
            spot = self._pick_spot(self._area(), mouse)
            if spot is not None:
                self._travel(spot)
                return
            what = "sit"
        pet.set_action(what)
        self.until = now + random.uniform(*DURATION[what])
