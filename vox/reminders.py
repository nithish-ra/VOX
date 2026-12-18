"""Wellbeing reminders: drink water, take a break, rest your eyes, stretch.

Pure logic (no Qt) so it can be tested with a fake clock. The controller calls tick() every few seconds and
shows whatever it returns in the pet's bubble.

Gentle by design:
- only while you're actually at the PC (recent mouse/keyboard input),
- never while VOX is busy / a bubble is open / a full-screen video or slideshow is on (the caller says "blocked"),
- time away from the PC (5+ minutes idle) counts as a break: break / eyes / stretch timers start over,
- a reminder you ignore is simply rescheduled — no nagging.
"""
import random
import time

AWAY = 300            # idle this long = you stepped away (counts as a break)
PRESENT = 60          # input within this many seconds = you're at the PC
SNOOZE_MIN = 10

KINDS = {
    # kind: emoji, title, default on, default minutes, choices (minutes), messages
    "water": ("💧", "Time for some water", True, 60, [30, 45, 60, 90, 120], [
        "A glass of water keeps your focus sharp.",
        "Konjam thanni kudinga — your brain will thank you.",
        "Hydration check! Take a few sips.",
        "Water break: a full glass if you can.",
    ]),
    "break": ("☕", "Take a 5-minute break", True, 50, [25, 45, 50, 60, 90], [
        "You've been at it for a while. Stand up, walk around, look outside.",
        "Oru chinna break edunga — stretch your legs for {length} minutes.",
        "Short breaks keep you fresh. Step away for {length} minutes.",
    ]),
    "eyes": ("👀", "Rest your eyes", False, 20, [20, 30, 45, 60], [
        "20-20-20: look at something 20 feet (6 m) away for 20 seconds.",
        "Look far away for 20 seconds and blink a few times.",
    ]),
    "stretch": ("🧘", "Stretch & posture check", False, 45, [30, 45, 60, 90], [
        "Roll your shoulders, stretch your neck, and sit up straight.",
        "Stand up and stretch your arms over your head for a minute.",
        "Posture check: feet flat, back straight, screen at eye level.",
    ]),
}
ORDER = ["break", "water", "stretch", "eyes"]       # when several are due, the most useful one wins
ACTIVITY_SECONDS = {"eyes": 20, "stretch": 60}      # countdowns ('break' uses the configured length)
DEFAULTS = {"enabled": True, "sound": True, "break_length": 5,
            **{k: {"on": v[2], "every": v[3]} for k, v in KINDS.items()}}


def settings(cfg):
    """Reminder settings merged over the defaults (works with old configs that have none)."""
    saved = (cfg or {}).get("reminders") or {}
    out = dict(DEFAULTS, **{k: v for k, v in saved.items() if k not in KINDS})
    for k in KINDS:
        out[k] = dict(DEFAULTS[k], **(saved.get(k) or {}))
    return out


def title(kind, s):
    t = KINDS[kind][1]
    return t.replace("5-minute", f"{s['break_length']}-minute") if kind == "break" else t


class Reminder:
    def __init__(self, kind, s, combined=()):
        self.kind = kind
        self.emoji = KINDS[kind][0]
        self.title = title(kind, s)
        self.message = random.choice(KINDS[kind][5]).format(length=s["break_length"])
        self.combined = tuple(combined)          # other reminders folded into this one (e.g. water during a break)
        if "water" in self.combined:
            self.message += " Grab some water too 💧"

    def __repr__(self):
        return f"Reminder({self.kind}, combined={self.combined})"


class Clock:
    def __init__(self, cfg, now=time.monotonic, idle=lambda: 0.0):
        self.cfg, self.now, self.idle = cfg, now, idle
        self.due = {}
        self.away = False
        self.paused_until = 0.0
        self.reschedule_all()

    # ---------- scheduling ----------
    def s(self):
        return settings(self.cfg)

    def reschedule(self, kind, minutes=None):
        s = self.s()
        self.due[kind] = self.now() + 60 * (minutes if minutes is not None else s[kind]["every"])

    def reschedule_all(self):
        for k in KINDS:
            self.reschedule(k)

    def settings_changed(self):
        """New intervals take effect from now (only for timers whose interval changed)."""
        s, t = self.s(), self.now()
        for k in KINDS:
            self.due[k] = min(self.due.get(k, t + 60 * s[k]["every"]), t + 60 * s[k]["every"])

    def pause(self, seconds):
        self.paused_until = self.now() + seconds

    def resume(self):
        self.paused_until = 0.0

    def paused(self):
        return self.now() < self.paused_until

    def snooze(self, reminder, minutes=SNOOZE_MIN):
        self.reschedule(reminder.kind, minutes)
        for k in reminder.combined:
            self.reschedule(k, minutes)

    def done(self, reminder):
        self.reschedule(reminder.kind)
        for k in reminder.combined:
            self.reschedule(k)

    def break_taken(self):
        """A break (or time away) resets the break, eyes and stretch timers."""
        for k in ("break", "eyes", "stretch"):
            self.reschedule(k)

    # ---------- the heartbeat ----------
    def tick(self, blocked=False):
        """Returns a Reminder to show now, or None."""
        s, idle = self.s(), self.idle()
        if idle >= AWAY:
            self.away = True
            return None
        if self.away and idle < PRESENT:            # back at the PC after a real break
            self.away = False
            self.break_taken()
        if not s["enabled"] or self.paused() or blocked or idle >= PRESENT:
            return None
        t = self.now()
        due = [k for k in ORDER if s[k]["on"] and t >= self.due.get(k, t + 1)]
        if not due:
            return None
        kind = due[0]
        combined = [k for k in due[1:] if k == "water" or kind == "break"]   # a break covers eyes/stretch too
        r = Reminder(kind, s, combined)
        self.done(r)                                 # shown = rescheduled (ignoring it never nags)
        return r

    def next_due(self):
        """(kind, seconds until due) of the next enabled reminder — for Settings / tests."""
        s, t = self.s(), self.now()
        on = [(self.due[k] - t, k) for k in KINDS if s[k]["on"]]
        if not s["enabled"] or not on:
            return None
        secs, kind = min(on)
        return kind, max(0, secs)
