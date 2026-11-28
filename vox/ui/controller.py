"""Wires the UI, hotkey, recorder and AI pipeline together."""
import ctypes
import logging
import os
import random
import sys
import threading
import time

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from .. import hotkey, pipeline, sounds, stt, winutil
from .. import shortcuts as sc
from ..config import Config
from ..llm import MODES
from ..recorder import Recorder
from ..vocab import Vocab
from . import icons, theme
from .card import ResultCard
from .history import HistoryDialog
from .hyper import Roamer
from . import skins
from .pet import ACCESSORIES, COLORS, SHAPES, SIZE_PX, SIZES, Pet, color_name, shape_name
from .studio import CharacterStudio
from .pill import Pill
from .settings import SettingsDialog
from .placement import place_beside
from .widgets import keep_open, make_menu

log = logging.getLogger("vox")

LANGS = [("tanglish", "Tanglish"), ("english", "English"), ("tamil", "Tamil script")]
INPUTS = [("mixed", "Tanglish / mixed"), ("en", "English only"), ("ta", "Pure Tamil")]
SHORT_LANG = dict(LANGS) | {"tamil": "Tamil"}
STAGES = {"Transcribing": "Listening back", "Polishing": "Writing it up"}
SHUFFLE = [("off", "Off"), ("hourly", "Every hour"), ("daily", "Every day")]
MAX_SECONDS = 600
HOLD_SECONDS = 0.6


class Bridge(QObject):
    hk_down = Signal()
    hk_up = Signal()
    stage = Signal(str)
    done = Signal(object)
    failed = Signal(str)
    rewritten = Signal(object)
    rewrite_failed = Signal(str)


def friendly(err: str) -> str:
    e = err.lower()
    if "missing" in e and "key" in e:
        return "Add your API key in Settings → Engines & keys"
    if "connection" in e or "resolve" in e or "timeout" in e or "timed out" in e:
        return "Couldn't reach the AI service — check your internet"
    if "429" in e or "quota" in e or "rate" in e:
        return "Free limit reached — wait a minute or switch engine"
    if "401" in e or "403" in e or "invalid api key" in e:
        return "API key was rejected — check it in Settings"
    if "503" in e or "overloaded" in e or "high demand" in e:
        return "The AI service is busy — try again in a moment"
    if "input" in e and ("device" in e or "stream" in e):
        return "Microphone not available"
    return err[:120]


def _is_own(hwnd):
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


class Controller(QObject):
    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.cfg, self.vocab, self.rec = Config(), Vocab(), Recorder()
        self.b = Bridge()
        self.busy = False
        self.last = None
        self.last_error = None
        self.target = None
        self._press_t = 0.0
        self._ignore_up = False
        self.settings_dlg = None
        self.history_dlg = None
        self.studio_dlg = None
        self.listener = None

        self.pill = None
        self.roamer = None
        self._default_home = None
        self.card = ResultCard()
        self.revert = QTimer(self, singleShot=True, timeout=self._revert_idle)
        self.max_timer = QTimer(self, singleShot=True, timeout=self.stop)
        self.key_watch = QTimer(self, interval=150, timeout=lambda: self.listener and self.listener.check_stuck())
        self.key_watch.start()

        self._shuffle_pick = None   # (period key, look) from "Shuffle now" while auto-shuffle is on
        self.look_timer = QTimer(self, interval=30_000, timeout=self._check_look)
        self.look_timer.start()

        self.user_hidden = False      # hidden with the hide/show shortcut (until shown again)
        self._discard = False         # cancel pressed while processing: drop the result
        self._keys_paused = False     # while Settings is open (so you can record new combos)
        self.shortcuts = hotkey.GlobalShortcuts()
        self.shortcuts.triggered.connect(self._shortcut)

        self._wire()
        self._tray()
        self._make_widget()
        self._start_hotkey()
        self._register_shortcuts(announce=True)
        if isinstance(self.pill, Pet) and self.pill.isVisible():
            QTimer.singleShot(600, lambda: self.pill.state == "idle" and self._show(
                "hi", f"Hi, I'm {self.pill.name}!", f"Click me or press {hotkey.display(self.cfg['hotkey'])}", 3500))

        if not os.environ.get("GROQ_API_KEY") and not os.environ.get("GEMINI_API_KEY"):
            QTimer.singleShot(400, lambda: self.open_settings("Engines & keys"))

    # ---------- setup ----------
    def _wire(self):
        b, c = self.b, self.card
        b.hk_down.connect(self._hk_down)
        b.hk_up.connect(self._hk_up)
        b.stage.connect(lambda s: self.pill.set_state("busy", STAGES.get(s, s), self.pill.subtitle))
        b.done.connect(self._done)
        b.failed.connect(self._failed)
        b.rewritten.connect(self._rewritten)
        b.rewrite_failed.connect(lambda m: (c.set_busy(False), c.flash(f"⚠ {friendly(m)}")))
        c.rewriteRequested.connect(self._rewrite)
        c.insertRequested.connect(self._insert)
        c.copyRequested.connect(lambda t: (QGuiApplication.clipboard().setText(t), c.flash("Copied ✓")))
        c.settingsRequested.connect(lambda: (c.hide(), self.open_settings("Engines & keys")))

    def _make_widget(self):
        """Create the floating widget (pixel pet or classic pill); safe to call again to switch style."""
        old = self.pill
        p = Pet() if self.cfg.get("widget_style", "pet") == "pet" else Pill()
        p.level_fn = lambda: self.rec.level
        p.micClicked.connect(self.toggle)
        p.cancelClicked.connect(self.cancel)
        p.bodyClicked.connect(self.show_card)
        p.menuRequested.connect(lambda pt: self._menu().exec(pt))
        p.modeChipClicked.connect(lambda pt: self._choice_menu("mode", [(m, m.title()) for m in MODES]).exec(pt))
        p.langChipClicked.connect(lambda pt: self._choice_menu("output_language", LANGS).exec(pt))
        p.moved.connect(self._save_pos)
        if self.roamer:
            self.roamer.timer.stop()
            self.roamer = None
        if old is not None:
            st = old.state if old.state in ("idle", "rec", "busy", "done", "warn", "error") else "idle"
            p.set_state(st, old.title, old.subtitle)
            old.hide()
            old.deleteLater()
        self.pill = p
        self.refresh()
        self._place_pill()
        self._apply_visibility()
        if isinstance(p, Pet):
            self.roamer = Roamer(p, self._home, self._own_windows)
            if self.cfg.get("pet_hyper"):
                self.roamer.start()

    def _home(self):
        x, y = self.cfg.get("pet_x"), self.cfg.get("pet_y")
        return QPoint(x, y) if x is not None and y is not None else self._default_home

    def set_hyper(self, on):
        self.cfg.set("pet_hyper", bool(on))
        if not self.roamer:
            return
        if on and not self.roamer.on:
            self.roamer.start()
        elif not on and self.roamer.on:
            self.roamer.stop()

    def _pos_keys(self):
        return ("pet_x", "pet_y") if isinstance(self.pill, Pet) else ("widget_x", "widget_y")

    def _tray(self):
        self.tray = QSystemTrayIcon(icons.app_icon(), self)
        self.tray_menu = make_menu()
        self.tray_menu.aboutToShow.connect(lambda: self._menu(self.tray_menu))
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._tray_click)
        self.tray.show()

    def _tray_click(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self.cfg["widget_visibility"] == "recording" and self.pill.state == "idle":
                self.toggle()
            else:
                self.user_hidden = False
                self.pill.show()
                self.pill.raise_()
        elif reason == QSystemTrayIcon.DoubleClick:
            self.open_settings()

    def _start_hotkey(self):
        if self.listener:
            self.listener.stop()
        try:
            self.listener = hotkey.HotkeyListener(self.cfg["hotkey"], self.b.hk_down.emit, self.b.hk_up.emit)
            self.listener.start()
        except Exception as e:
            log.exception("hotkey")
            self._show("error", "Hotkey problem", f"{e} — change it in Settings", 8000)

    # ---------- keyboard shortcuts ----------
    def sc_text(self, action):
        return hotkey.display(sc.get(self.cfg, action))

    def _register_shortcuts(self, announce=False):
        """(Re)register every shortcut except dictate (own listener) and cancel (only while recording)."""
        self.shortcuts.clear_all()
        self.shortcuts.failed.clear()
        for action in sc.DEFAULTS:
            if action != "cancel":
                self.shortcuts.set(action, sc.get(self.cfg, action))
        bad = [f"{hotkey.display(c)} ({sc.LABEL[a]})" for a, c in self.shortcuts.failed.items()]
        if bad and announce:
            log.warning("shortcuts in use by other apps: %s", bad)
            QTimer.singleShot(4500, lambda: self._show(
                "warn", "Shortcut taken by another app", ", ".join(bad) + " — change it in Settings", 7000))
        return bad

    def _arm_cancel(self, on):
        if on and not self._keys_paused:
            self.shortcuts.set("cancel", sc.get(self.cfg, "cancel"))
        else:
            self.shortcuts.clear("cancel")

    def _shortcut(self, action):
        if self._keys_paused:
            return
        if action == "cancel":
            if self.rec.recording:
                self.cancel()
            elif self.busy:
                self._discard = True
                self._arm_cancel(False)
                self._show("warn", "Cancelled", "", 1500)
        elif action == "toggle_widget":
            self.toggle_hidden()
        elif action == "quit":
            self.quit()
        elif action == "last_result":
            if self.last or self.last_error:
                self._unhide()
                self.show_card()
        elif action == "paste_last":
            if self.last:
                QGuiApplication.clipboard().setText(self.last.text)
                winutil.paste()
        elif action in ("next_style", "next_language"):
            key, opts = ("mode", list(MODES)) if action == "next_style" else \
                ("output_language", [k for k, _ in LANGS])
            cur = self.cfg.get(key)
            nxt = opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else opts[0]
            self._chose(key, nxt)
            name = nxt.title() if key == "mode" else SHORT_LANG.get(nxt, nxt)
            if not self.busy and not self.rec.recording:
                self._show("done", f"{'Writing style' if key == 'mode' else 'Output language'}: {name}", "", 1600)
        elif action == "settings":
            self.open_settings()
        elif action == "history":
            self.open_history()
        elif action == "hyper":
            self.set_hyper(not self.cfg.get("pet_hyper"))
            if isinstance(self.pill, Pet) and not self.busy and not self.rec.recording:
                self._show("hi", "Hyper mode on!" if self.cfg.get("pet_hyper") else "Hyper mode off", "", 1600)
        elif action == "trick":
            self.trick()

    def toggle_hidden(self):
        if self.user_hidden:
            self._unhide()
            if not self.busy and not self.rec.recording and isinstance(self.pill, Pet):
                self._show("hi", "I'm back!", f"{self.sc_text('toggle_widget')} hides me again", 2000)
        else:
            self.user_hidden = True
            self.pill.hide()
            self.card.hide()

    def _unhide(self):
        if self.user_hidden:
            self.user_hidden = False
            self._apply_visibility()

    def _reveal(self):
        """Show the widget for something happening — unless you hid it with the shortcut."""
        if not self.user_hidden:
            self.pill.show()

    def _place_pill(self):
        kx, ky = self._pos_keys()
        x, y = self.cfg.get(kx), self.cfg.get(ky)
        if x is not None and y is not None and QGuiApplication.screenAt(QPoint(x + 40, y + 40)):
            self.pill.place(x, y)
            return
        scr = QGuiApplication.primaryScreen().availableGeometry()
        if isinstance(self.pill, Pet):  # bottom-right corner, above the taskbar
            self.pill.move(scr.right() - self.pill.width() - 24, scr.bottom() - self.pill.height() + 4)
            self.pill.settle()
            self._default_home = self.pill.saved_pos()
        else:
            self.pill.move(scr.center().x() - self.pill.width() // 2, scr.bottom() - self.pill.height() - 6)

    def _save_pos(self, pt):
        kx, ky = self._pos_keys()
        self.cfg[kx], self.cfg[ky] = pt.x(), pt.y()
        self.cfg.save()

    def refresh(self):
        self.pill.set_labels(self.cfg["mode"].title(), SHORT_LANG.get(self.cfg["output_language"], "?"),
                             hotkey.display(self.cfg["hotkey"]))
        self.tray.setToolTip(f"VOX — {hotkey.display(self.cfg['hotkey'])} to dictate")
        if isinstance(self.pill, Pet):
            c = self.cfg
            self.pill.name = c.get("pet_name") or "Vox"
            self.pill.set_size(SIZE_PX.get(c.get("pet_size"), SIZE_PX["medium"]))
            self.pill.set_prefs(c.get("pet_speed") or 1.0, c.get("pet_effects") or {})
            look = self.current_look()
            if look != self.pill.look:
                self.pill.set_look(look)

    # ---------- pet look: chosen, or shuffled like a wallpaper spotlight ----------
    def _period(self):
        mode = self.cfg.get("pet_shuffle", "off")
        return None if mode == "off" else time.strftime("%Y%m%d%H" if mode == "hourly" else "%Y%m%d")

    def chosen_look(self):
        c = self.cfg
        ch = c.get("pet_character") or None
        if ch and not (skins.get(ch) and skins.get(ch).resolve("idle")):
            ch = None                                   # deleted / empty character -> built-in pet
        return {"color": c.get("pet_color", "#7C5CFF"), "shape": c.get("pet_shape", "mic"),
                "accessory": c.get("pet_accessory", "none"), "character": ch}

    def current_look(self):
        key = self._period()
        if key is None:
            return self.chosen_look()
        if self._shuffle_pick and self._shuffle_pick[0] == key:
            return self._shuffle_pick[1]
        return self._random_look(random.Random(key))

    def _random_look(self, rng):
        accs = [a for a, _ in ACCESSORIES] + ["none"] * 2   # bare-headed a bit more often
        look = {"color": rng.choice(COLORS)[1], "shape": rng.choice(SHAPES)[0], "accessory": rng.choice(accs),
                "character": None}
        pool = self.cfg.get("pet_shuffle_pool", "builtin")
        mine = [c.id for c in skins.list_characters() if c.resolve("idle")]
        if mine and (pool == "mine" or (pool == "both" and rng.random() < len(mine) / (len(mine) + 3))):
            look["character"] = rng.choice(mine)
        return look

    def _look_name(self, look):
        ch = skins.get(look.get("character")) if look.get("character") else None
        if ch:
            return ch.name
        acc = "" if look["accessory"] == "none" else f" with {look['accessory']}"
        return f"{color_name(look['color'])} {shape_name(look['shape']).lower()}{acc}"

    def _announce_look(self, look, prefix="New look"):
        if isinstance(self.pill, Pet) and not self.busy and not self.rec.recording:
            self._show("hi", f"{prefix}!", self._look_name(look), 3500)

    def trick(self):
        """User-triggered celebration: dance or jump for a few seconds."""
        if not isinstance(self.pill, Pet) or self.busy or self.rec.recording:
            return
        if self.pill.state != "idle":
            self._revert_idle()
        act, dur = random.choice([("dance", 3.5), ("jump", 2.1)])
        self.pill.set_action(act)
        if self.roamer:
            self.roamer.target = None
            self.roamer.until = time.time() + dur
            self.roamer.next = time.time() + dur + 1.5
        QTimer.singleShot(int(dur * 1000), lambda: self.pill.action == act and self.pill.set_action(None))

    def open_studio(self):
        if self.studio_dlg and self.studio_dlg.isVisible():
            self.studio_dlg.raise_()
            self.studio_dlg.activateWindow()
            return
        self.studio_dlg = CharacterStudio(self.cfg.get("pet_character") or "")
        self.studio_dlg.changed.connect(self._characters_changed)
        self.studio_dlg.activated.connect(self._use_character)
        self.studio_dlg.show()
        self._keep_clear(self.studio_dlg)
        self.studio_dlg.activateWindow()

    def _characters_changed(self):
        if isinstance(self.pill, Pet):
            look = self.current_look()
            if look != self.pill.look:
                self.pill.set_look(look)
            self.pill._skin_cache.clear()
            self.pill.update()

    def _use_character(self, cid):
        if not isinstance(self.pill, Pet):
            self.cfg["widget_style"] = "pet"
            self._make_widget()
        self._chose("pet_character", cid)

    def _check_look(self):
        if not isinstance(self.pill, Pet):
            return
        look = self.current_look()
        if look != self.pill.look:
            self.pill.set_look(look)
            self._announce_look(look)

    def shuffle_now(self):
        cur = self.pill.look if isinstance(self.pill, Pet) else None
        look = cur
        while look == cur:
            look = self._random_look(random.Random())
        key = self._period()
        if key:
            self._shuffle_pick = (key, look)
        else:
            self.cfg.update(pet_color=look["color"], pet_shape=look["shape"], pet_accessory=look["accessory"],
                            pet_character=look.get("character") or "")
            self.cfg.save()
        if not isinstance(self.pill, Pet):
            self.cfg.set("widget_style", "pet")
            self._make_widget()
        self.pill.set_look(look)
        self._announce_look(look, "Ta-da")

    def _custom_color(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.cfg.get("pet_color", "#7C5CFF")), None, "Pet colour")
        if c.isValid():
            self._chose("pet_color", c.name())

    def _apply_visibility(self):
        if self.user_hidden:
            self.pill.hide()
        elif self.cfg["widget_visibility"] == "always" or self.pill.state != "idle":
            self.pill.show()
        else:
            self.pill.hide()

    # ---------- menus ----------
    def _menu(self, m=None):
        m = m or make_menu()
        m.clear()
        rec = self.rec.recording
        a = m.addAction(("Stop dictation" if rec else "Start dictation") + f"\t{hotkey.display(self.cfg['hotkey'])}")
        a.triggered.connect(self.toggle)
        a.setEnabled(not self.busy)
        m.addSeparator()
        for key, title, opts in (("mode", "Writing style", [(x, x.title()) for x in MODES]),
                                 ("output_language", "Output language", LANGS),
                                 ("input_language", "I speak", INPUTS)):
            m.addMenu(self._choice_menu(key, opts, m, title))
        m.addSeparator()
        hint = lambda a: f"	{self.sc_text(a)}" if self.sc_text(a) else ""  # noqa: E731
        m.addAction("Last result" + hint("last_result"), self.show_card).setEnabled(bool(self.last or self.last_error))
        m.addAction("History…" + hint("history"), self.open_history)
        m.addAction("Vocabulary…", lambda: self.open_settings("Vocabulary"))
        m.addAction("Settings…" + hint("settings"), self.open_settings)
        m.addAction("Keyboard shortcuts…", lambda: self.open_settings("General"))
        m.addSeparator()
        m.addAction(("Show VOX" if self.user_hidden else "Hide VOX") + hint("toggle_widget"), self.toggle_hidden)
        only = m.addAction("Show widget only while dictating")
        only.setCheckable(True)
        only.setChecked(self.cfg["widget_visibility"] == "recording")
        only.toggled.connect(lambda on: (self.cfg.set("widget_visibility", "recording" if on else "always"),
                                         self._apply_visibility()))
        m.addMenu(self._pet_menu(m))
        m.addAction("Quit VOX" + hint("quit"), self.quit)
        return m

    def _pet_menu(self, parent):
        pm = make_menu(parent, "Pet")
        trick = pm.addAction("Do a trick  🎉", self.trick)
        trick.setEnabled(isinstance(self.pill, Pet) and not self.busy and not self.rec.recording)
        keep_open(pm.addAction("Shuffle now  ✨", self.shuffle_now))
        pm.addSeparator()
        chars = [("", "Built-in pixel pet")] + [(c.id, c.name) for c in skins.list_characters() if c.resolve("idle")]
        cm = self._choice_menu("pet_character", chars, pm, "Character", sticky=True)
        cm.addSeparator()
        cm.addAction("Character Studio…", self.open_studio)
        pm.addMenu(cm)
        sizes = self._choice_menu("pet_size", [(k, n) for k, n, _ in SIZES], pm, "Size", sticky=True)
        pm.addMenu(sizes)
        colors = self._choice_menu("pet_color", [(h, n) for n, h in COLORS], pm, "Colour", sticky=True)
        colors.addSeparator()
        colors.addAction("Custom colour…", self._custom_color)
        pm.addMenu(colors)
        pm.addMenu(self._choice_menu("pet_shape", SHAPES, pm, "Shape", sticky=True))
        pm.addMenu(self._choice_menu("pet_accessory", ACCESSORIES, pm, "Accessory", sticky=True))
        pm.addMenu(self._choice_menu("pet_shuffle", SHUFFLE, pm, "Auto-shuffle", sticky=True))
        hyper = keep_open(pm.addAction("Hyper mode  🕺  (walks, dances, plays)"))
        hyper.setCheckable(True)
        hyper.setChecked(bool(self.cfg.get("pet_hyper")))
        hyper.toggled.connect(self.set_hyper)
        pm.addAction("Customize…", lambda: self.open_settings("Pet"))
        pm.addSeparator()
        use = pm.addAction("Use pixel pet (off = classic bar)")
        use.setCheckable(True)
        use.setChecked(self.cfg.get("widget_style", "pet") == "pet")
        use.toggled.connect(lambda on: (self.cfg.set("widget_style", "pet" if on else "pill"),
                                        QTimer.singleShot(0, self._make_widget)))
        return pm

    def _choice_menu(self, key, opts, parent=None, title=None, sticky=False):
        sub = make_menu(parent, title)
        grp = QActionGroup(sub)
        acts = []
        for val, text in opts:
            act = QAction(text, sub, checkable=True, checked=self.cfg.get(key) == val)
            act.triggered.connect(lambda _=False, v=val: self._chose(key, v))
            if sticky:
                keep_open(act)
            grp.addAction(act)
            sub.addAction(act)
            acts.append((val, act))
        # re-sync ticks each time it opens (another sticky menu may have changed this setting meanwhile)
        sub.aboutToShow.connect(lambda: [a.setChecked(self.cfg.get(key) == v) for v, a in acts])
        return sub

    def _chose(self, key, val):
        if key in ("pet_color", "pet_shape", "pet_accessory", "pet_character"):
            self.cfg["pet_shuffle"] = "off"   # picking a look by hand stops the shuffle
            self._shuffle_pick = None
            if key != "pet_character":
                self.cfg["pet_character"] = ""  # colour / shape / accessory are for the built-in pet
        self.cfg.set(key, val)
        self.refresh()
        if key.startswith("pet_") and isinstance(self.pill, Pet):
            self._announce_look(self.pill.look, "Looking good")

    # ---------- hotkey: tap = toggle, hold = push-to-talk ----------
    def _hk_down(self):
        if self.busy or self._keys_paused:
            return
        if self.rec.recording:
            self._ignore_up = True
            self.stop()
        else:
            self._ignore_up = False
            self._press_t = time.time()
            self.start()

    def _hk_up(self):
        if self._ignore_up or self._keys_paused:
            return
        if self.rec.recording and time.time() - self._press_t >= HOLD_SECONDS:
            self.stop()

    # ---------- dictation flow ----------
    def toggle(self):
        if self.busy:
            return
        self.stop() if self.rec.recording else self.start()

    def start(self):
        if self.busy or self.rec.recording:
            return
        fg = winutil.foreground()
        if fg and not _is_own(fg):
            self.target = fg
        if self.card.isVisible():
            self.card.hide()
        try:
            self.rec.start()
        except Exception as e:
            log.exception("mic")
            self._failed(f"Microphone: {e}")
            return
        self.revert.stop()
        sounds.play("start", self.cfg["sound_effects"])
        self.pill.set_state("rec")
        self._reveal()
        self.tray.setIcon(icons.app_icon(theme.REC, "stop"))
        self.max_timer.start(MAX_SECONDS * 1000)
        self._discard = False
        self._arm_cancel(True)

    def stop(self):
        if not self.rec.recording:
            return
        self.max_timer.stop()
        audio = self.rec.stop()
        self.tray.setIcon(icons.app_icon())
        if stt.duration(audio) < 0.4:
            self._arm_cancel(False)
            sounds.play("cancel", self.cfg["sound_effects"])
            self._show("warn", "Too short", "Tap to start, tap again to finish — or hold while speaking", 2500)
            return
        sounds.play("stop", self.cfg["sound_effects"])
        self.busy = True
        cfg = dict(self.cfg)
        self.pill.set_state("busy", "Listening back", f"{SHORT_LANG.get(cfg['output_language'])} · "
                                                      f"{cfg['mode'].title()}")
        threading.Thread(target=self._work, args=(audio, cfg), daemon=True).start()

    def cancel(self):
        if self.rec.recording:
            self.max_timer.stop()
            self.rec.stop()
            self._arm_cancel(False)
            self.tray.setIcon(icons.app_icon())
            sounds.play("cancel", self.cfg["sound_effects"])
            self._show("idle")

    def _work(self, audio, cfg):
        try:
            self.b.done.emit(pipeline.run_audio(audio, cfg, self.vocab, on_stage=self.b.stage.emit))
        except Exception as e:
            log.exception("pipeline failed")
            self.b.failed.emit(str(e))

    def _done(self, res):
        self.busy = False
        self._arm_cancel(False)
        if self._discard:                 # cancelled while it was processing
            self._discard = False
            self._show("idle")
            return
        if not res.text:
            sounds.play("cancel", self.cfg["sound_effects"])
            self._show("warn", "Didn't catch that", "Try again a little closer to the mic", 3500)
            return
        self.last, self.last_error = res, None
        QGuiApplication.clipboard().setText(res.text)
        pasted = False
        if self.cfg["auto_paste"]:
            fg = winutil.foreground()
            if not fg or _is_own(fg):
                winutil.focus(self.target)
            winutil.paste()
            pasted = True
        sounds.play("done", self.cfg["sound_effects"])
        verb = "Pasted" if pasted else "Copied to clipboard"
        if res.warning:
            self._show("warn", f"{verb} · {res.warning}", res.text, 6000)
        else:
            self._show("done", f"{verb}  ·  {res.seconds:.1f}s", res.text, 4000)
        if self.cfg["show_preview"]:
            self.show_card()

    def _failed(self, msg):
        self.busy = False
        self._arm_cancel(False)
        if self._discard:
            self._discard = False
            self._show("idle")
            return
        self.last_error = msg
        self.tray.setIcon(icons.app_icon())
        sounds.play("error", self.cfg["sound_effects"])
        self._show("error", "Couldn't finish", friendly(msg), 8000)

    def _show(self, state, title="", sub="", revert_ms=None):
        self.pill.set_state(state, title, sub)
        self._reveal()
        if revert_ms:
            self.revert.start(revert_ms)
        else:
            self.revert.stop()
            if state == "idle":
                self._apply_visibility()

    def _revert_idle(self):
        if self.pill.hover is not None and self.pill.isVisible():
            self.revert.start(1500)  # don't vanish under the mouse
            return
        self.pill.set_state("idle")
        self._apply_visibility()

    # ---------- result card ----------
    def show_card(self):
        anchor = self.pill.visual_rect()
        if self.last_error and (not self.last or self.pill.state == "error"):
            self.card.show_error(self.last_error, anchor)
        elif self.last:
            self.card.show_result(self.last, anchor)

    def _rewrite(self, mode, lang):
        if not self.last or not mode or not lang:
            return
        self.card.set_busy(True)
        cfg = dict(self.cfg, mode=mode, output_language=lang)
        transcript = self.last.transcript

        def work():
            try:
                self.b.rewritten.emit(pipeline.run_text(transcript, cfg, self.vocab, save=False))
            except Exception as e:
                self.b.rewrite_failed.emit(str(e))
        threading.Thread(target=work, daemon=True).start()

    def _rewritten(self, res):
        self.last = res
        QGuiApplication.clipboard().setText(res.text)
        self.card.show_result(res, None)
        self.card.flash("Rewritten · copied ✓")

    def _insert(self, text):
        if not text:
            return
        self.card.hide()
        QGuiApplication.clipboard().setText(text)
        winutil.focus(self.target)
        winutil.paste()
        self._show("done", "Inserted", text, 2500)

    # ---------- windows ----------
    def open_settings(self, page=None):
        if self.settings_dlg and self.settings_dlg.isVisible():
            self.settings_dlg.raise_()
            self.settings_dlg.activateWindow()
        else:
            self.vocab.load()
            self.settings_dlg = SettingsDialog(self.cfg, self.vocab, dict(self.shortcuts.failed))
            self.settings_dlg.saved.connect(self._settings_saved)
            self.settings_dlg.finished.connect(self._resume_keys)
            self._keys_paused = True              # so new combos can be recorded in Settings
            self.shortcuts.clear_all()
            self.settings_dlg.show()
            self._keep_clear(self.settings_dlg)
            self.settings_dlg.activateWindow()
        if page:
            self.settings_dlg.open_page(page)

    def _keep_clear(self, win):
        """Open `win` beside the pet; if the screen is too small for that, the pet steps out of the way."""
        if not self.pill or not self.pill.isVisible():
            return
        if place_beside(win, self.pill.visual_rect()):
            return
        blocked = win.frameGeometry()
        if isinstance(self.pill, Pet) and self.roamer:
            spot = self.roamer.free_corner(blocked)
            if spot is not None:
                self.roamer.teleport_to(spot)
        else:
            scr = QGuiApplication.primaryScreen().availableGeometry()
            for x, y in ((scr.right() - self.pill.width(), scr.bottom() - self.pill.height()),
                         (scr.left(), scr.bottom() - self.pill.height())):
                if not blocked.intersects(self.pill.geometry().translated(x - self.pill.x(), y - self.pill.y())):
                    self.pill.move(x, y)
                    break

    def _own_windows(self):
        """Rects of open VOX windows the roaming pet must keep clear of."""
        out = []
        for w in (self.settings_dlg, self.history_dlg, self.studio_dlg, self.card):
            if w is not None and w.isVisible():
                out.append(w.frameGeometry())
        return out

    def _resume_keys(self, *_):
        self._keys_paused = False
        bad = self._register_shortcuts()
        if bad:
            self._show("warn", "Shortcut taken by another app", ", ".join(bad) + " — change it in Settings", 7000)

    def _settings_saved(self):
        self._start_hotkey()
        if isinstance(self.pill, Pet) != (self.cfg.get("widget_style") == "pet"):
            self._make_widget()
        self.set_hyper(self.cfg.get("pet_hyper"))
        self.refresh()
        self._apply_visibility()
        self._show("done", "Settings saved", "", 1800)

    def open_history(self):
        if self.history_dlg and self.history_dlg.isVisible():
            self.history_dlg.reload()
            self.history_dlg.raise_()
        else:
            self.history_dlg = HistoryDialog()
            self.history_dlg.show()
            self._keep_clear(self.history_dlg)
        self.history_dlg.activateWindow()

    def quit(self):
        self.shortcuts.clear_all()
        if self.rec.recording:
            self.rec.stop()
        if self.listener:
            self.listener.stop()
        self.tray.hide()
        self.app.quit()


def run():
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VOX.Dictation")
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName("VOX")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(icons.app_icon())
    theme.apply(app)

    def hook(t, v, tb):
        log.error("unhandled", exc_info=(t, v, tb))
    sys.excepthook = hook

    ctl = Controller(app)  # noqa: F841 (kept alive by reference)
    return app.exec()
