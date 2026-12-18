"""Wires the UI, hotkey, recorder and AI pipeline together."""
import ctypes
import logging
import os
import random
import sys
import threading
import time

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from .. import hotkey, pipeline, sounds, stt, winutil
from .. import assist as assist_mod
from .. import speech
from .. import edit as edit_mod
from .. import ask as ask_mod
from .. import reminders as rem_mod
from ..config import DEFAULTS as _CFG_DEFAULTS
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
from . import capture
from .bubble import SOURCE_TEXT, AssistBubble
from .placement import place_beside
from .snip import SnipOverlay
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
    assist_done = Signal(object, int)
    assist_failed = Signal(str, int)
    edit_done = Signal(object, int)
    edit_failed = Signal(str, int)
    ask_done = Signal(object, int)
    ask_failed = Signal(str, int)
    script_ready = Signal(str, int)
    script_failed = Signal(str, int)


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


def assist_mod_defaults():
    return dict(_CFG_DEFAULTS["assist"])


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
        # assist modes (summary / reply ideas) — only ever run on your action
        self.bubble = AssistBubble()
        self.speaker = speech.Speaker()
        self._speak_quiet = False
        self._script_pending = False   # preparing a read-aloud script from the window
        self.speaker.started.connect(self._speak_started)
        self.speaker.finished.connect(self._speak_finished)
        self.speaker.failed.connect(self._speak_failed)
        threading.Thread(target=speech.voices, daemon=True).start()   # Settings lists them instantly later
        self.snip = None
        self._assist_seq = 0
        self._assist_pending = False
        self._assist_src = None
        self._assist_tone = None
        self._intent_ctx = None          # "say your idea": the next dictation becomes the reply's intent
        self._edit_ctx = None            # change-by-voice: the next recording is the instruction
        self._edit_last = None
        self._ask_ctx = None             # ask mode: the next recording is a question
        self._ask_convo = None           # {"context", "target", "turns"} of the open answer (for follow-ups)
        self._offer_text = ""
        self._reading_sel = False
        self.assist_target = None
        self._last_fg = None             # last non-VOX window (so menu / tray actions know where you were)
        self.fg_watch = QTimer(self, interval=400, timeout=self._track_fg)
        self.fg_watch.start()
        # wellbeing reminders (water / break / eyes / stretch) — gentle, never while you're busy
        self.reminders = rem_mod.Clock(self.cfg, idle=lambda: winutil.idle_seconds())
        self._reminder = None
        self._countdown = None           # {"kind", "end", "emoji"} while a break / eye-rest timer runs
        self.rem_timer = QTimer(self, interval=15_000, timeout=self._reminder_tick)
        self.rem_timer.start()
        self.cd_timer = QTimer(self, interval=500, timeout=self._countdown_tick)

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
        b.assist_done.connect(self._assist_done)
        b.assist_failed.connect(self._assist_failed)
        b.edit_done.connect(self._edit_done)
        b.edit_failed.connect(self._edit_failed)
        b.ask_done.connect(self._ask_done)
        b.ask_failed.connect(self._ask_failed)
        b.script_ready.connect(self._script_ready)
        b.script_failed.connect(self._script_failed)
        bb = self.bubble
        bb.pasteRequested.connect(self._paste_reply)
        bb.copyRequested.connect(lambda t: (QGuiApplication.clipboard().setText(t), bb.flash("Copied ✓")))
        bb.switchRequested.connect(lambda k: self._assist_again(k))
        bb.toneRequested.connect(lambda t: self._assist_again("reply", tone=t))
        bb.moreRequested.connect(lambda: self._assist_again("reply", tone=self._assist_tone))
        bb.sayIdeaRequested.connect(self._say_idea)
        bb.offerChosen.connect(lambda k: self._assist_go(k, text=self._offer_text, source="copied"))
        bb.closed.connect(self._bubble_closed)
        bb.replaceRequested.connect(self._edit_replace)
        bb.speakRequested.connect(lambda t: self.read_aloud(t))
        bb.followUpRequested.connect(self._ask_follow_up)
        bb.reminderAction.connect(self._reminder_action)
        QGuiApplication.clipboard().dataChanged.connect(self._clip_changed)

    def _make_widget(self):
        """Create the floating widget (pixel pet or classic pill); safe to call again to switch style."""
        old = self.pill
        p = Pet() if self.cfg.get("widget_style", "pet") == "pet" else Pill()
        p.level_fn = lambda: self.rec.level
        p.micClicked.connect(self._pet_clicked)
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

    # ---------- assist: summary / reply ideas (only on your action — nothing runs in the background) ----------
    def _track_fg(self):
        fg = winutil.foreground()
        if fg and not _is_own(fg) and capture.window_class(fg) not in (
                "Shell_TrayWnd", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland"):
            self._last_fg = fg

    def _pet_clicked(self):
        mode = (self.cfg.get("assist") or {}).get("pet_click", "dictate")
        if mode == "dictate" or self.rec.recording or self.busy:
            self.toggle()
        else:
            self.assist(mode)

    def _click_menu(self, parent):
        sub = make_menu(parent, "Clicking the pet")
        grp = QActionGroup(sub)
        cur = (self.cfg.get("assist") or {}).get("pet_click", "dictate")
        for val, text in (("dictate", "Starts dictation"), ("summary", "Summarizes selection"),
                          ("reply", "Suggests replies")):
            act = QAction(text, sub, checkable=True, checked=cur == val)
            act.triggered.connect(lambda _=False, v=val: self._set_assist("pet_click", v))
            keep_open(act)
            grp.addAction(act)
            sub.addAction(act)
        return sub

    def _set_assist(self, key, val):
        a = dict(assist_mod_defaults(), **(self.cfg.get("assist") or {}))
        a[key] = val
        self.cfg.set("assist", a)

    def assist(self, kind, source=None):
        """Summary / reply ideas for what you selected; nothing selected -> the window (or a snip)."""
        if self.busy or self.rec.recording or self._assist_pending or self.snip is not None:
            return
        fg = winutil.foreground()
        if fg and _is_own(fg) and self._last_fg:      # invoked from a VOX menu/tray: go back to your app
            winutil.focus(self._last_fg)
            fg = winutil.foreground()
        own = not fg or _is_own(fg)
        if not own:
            self.assist_target = fg
        text = None
        if not own:
            self._reading_sel = True
            try:
                text = capture.read_selection()
            finally:
                QTimer.singleShot(600, lambda: setattr(self, "_reading_sel", False))
        if text:
            self._assist_go(kind, text=text, source="selection")
            return
        if own or (self.cfg.get("assist") or {}).get("fallback", "window") == "snip":
            self.start_snip(kind)
            return
        img = capture.grab_window(fg, hide=[self.pill, self.bubble, self.card])
        if img is None:
            self.start_snip(kind)
            return
        self._assist_go(kind, image=capture.to_png(img), source="window")

    def start_snip(self, kind):
        if self.busy or self.rec.recording or self._assist_pending or self.snip is not None:
            return
        fg = winutil.foreground()
        if fg and not _is_own(fg):
            self.assist_target = fg
        elif self._last_fg:
            self.assist_target = self._last_fg
        shown = [w for w in (self.pill, self.bubble, self.card) if w.isVisible()]
        for w in shown:
            w.hide()
        QApplication.processEvents()
        time.sleep(0.12)                                  # let Windows repaint under VOX before freezing

        def finish():
            self.snip = None
            for w in shown:
                if w is self.pill:
                    self._apply_visibility()
                elif w is not self.bubble:
                    w.show()

        self.snip = SnipOverlay(kind)
        self.snip.captured.connect(
            lambda img, k: (finish(), self._assist_go(k, image=capture.to_png(img), source="snip")))
        self.snip.cancelled.connect(finish)
        self.snip.start()

    def _assist_go(self, kind, text=None, image=None, source="selection", intent=None, tone=None):
        self._assist_seq += 1
        seq = self._assist_seq
        self._assist_src = {"text": text, "image": image, "source": source}
        self._assist_pending = True
        self._assist_tone = tone
        if isinstance(self.pill, Pet):
            self.pill.reading = True
            self.pill.hold = True
        what = "Reading" if kind == "summary" else "Thinking of replies"
        self.revert.stop()
        self.pill.set_state("busy", what, SOURCE_TEXT.get(source, ""))
        self._reveal()
        if self.bubble.isVisible():
            self.bubble.show_busy(f"{what}…")
        elif self.user_hidden:
            self.bubble.show_loading(kind, source, self._bubble_anchor())
        self._arm_cancel(True)
        cfg = dict(self.cfg)
        cfg["assist"] = dict(assist_mod_defaults(), **(self.cfg.get("assist") or {}))

        def work():
            try:
                self.b.assist_done.emit(assist_mod.run(kind, cfg, text=text, image=image, source=source,
                                                       intent=intent, tone=tone), seq)
            except Exception as e:
                log.exception("assist failed")
                self.b.assist_failed.emit(str(e), seq)
        threading.Thread(target=work, daemon=True).start()

    def _assist_again(self, kind, tone=None):
        if self._assist_src and not self._assist_pending:
            self._assist_go(kind, tone=tone, **self._assist_src)

    def _bubble_anchor(self):
        if self.pill.isVisible():
            if isinstance(self.pill, Pet):
                return self.pill.halo_rect()          # keep the pet's thinking dots / sparkles visible
            return self.pill.visual_rect()
        c = QCursor.pos()
        return QRect(c.x() - 2, c.y() - 2, 4, 4)

    def _assist_done(self, res, seq):
        if seq != self._assist_seq:
            return                                        # cancelled / superseded
        self._assist_pending = False
        self.busy = False
        if isinstance(self.pill, Pet):
            self.pill.reading = False
            self.pill.set_state("hi")                     # silent cheer next to the comic bubble
            self.revert.start(1800)
            self.bubble.accent = QColor(self.pill.pal["body"]) if not self.pill.skin else QColor(theme.ACCENT)
        else:
            self._show("done", "Ready", "", 1500)
        sounds.play("done", self.cfg["sound_effects"])
        self.bubble.show_result(res, self._bubble_anchor(), tone=self._assist_tone)
        self._arm_cancel(True)

    def _assist_failed(self, msg, seq):
        if seq != self._assist_seq:
            return
        self._assist_pending = False
        self.busy = False
        if isinstance(self.pill, Pet):
            self.pill.reading = False
            self.pill.hold = self.bubble.isVisible()
        sounds.play("error", self.cfg["sound_effects"])
        if self.bubble.isVisible() or self.user_hidden:
            self.bubble.show_error(friendly(msg), self._bubble_anchor())
        else:
            self._show("error", "Couldn't read that", friendly(msg), 7000)
        self._arm_cancel(False)

    def _assist_cancel(self):
        self._assist_seq += 1
        self._assist_pending = False
        if isinstance(self.pill, Pet):
            self.pill.reading = False
            self.pill.hold = False
        self.bubble.dismiss()
        self._show("warn", "Cancelled", "", 1200)
        self._arm_cancel(False)

    def _bubble_closed(self):
        if self._assist_pending:
            self._assist_seq += 1
            self._assist_pending = False
            self.busy = False
        if (self._intent_ctx is not None or self._edit_ctx is not None or self._ask_ctx is not None) \
                and self.rec.recording:
            self.cancel()
        self._edit_ctx = None
        self._intent_ctx = None
        self._ask_ctx = None
        self._ask_convo = None
        if isinstance(self.pill, Pet):
            self.pill.reading = False
            self.pill.hold = False
        if self.pill.state == "busy" and not self.busy:
            self._revert_idle()
        self._arm_cancel(False)

    def _paste_reply(self, text):
        self.bubble.dismiss()
        QGuiApplication.clipboard().setText(text)
        target = self.assist_target or self._last_fg
        if target:
            winutil.focus(target)
        winutil.paste()
        sounds.play("done", self.cfg["sound_effects"])
        self._show("done", "Answer pasted" if self.bubble.kind == "ask" else "Reply pasted", text, 2500)

    def _say_idea(self):
        """Tap the talk key (or click the pet) again to finish: what you said becomes the reply's intent."""
        if not self._assist_src or self.rec.recording or self.busy:
            return
        self._intent_ctx = dict(self._assist_src)
        self.bubble.show_listening()
        self.start()

    def _reply_from_voice(self, audio):
        ctx, self._intent_ctx = self._intent_ctx, None
        sounds.play("stop", self.cfg["sound_effects"])
        self.busy = True
        self.bubble.show_busy("Writing your reply…")
        self._assist_seq += 1
        seq = self._assist_seq
        self._assist_pending = True
        self.pill.set_state("busy", "Writing your reply", "")
        cfg = dict(self.cfg)
        cfg["assist"] = dict(assist_mod_defaults(), **(self.cfg.get("assist") or {}))
        tone = self._assist_tone

        def work():
            try:
                c = dict(cfg, stt_engine=stt.pick(cfg))
                said, _ = pipeline._with_fallback(lambda cc: stt.transcribe(audio, cc, self.vocab), c, "stt_engine")
                if not (said or "").strip():
                    raise RuntimeError("Didn't catch that — try again a little closer to the mic")
                self.b.assist_done.emit(assist_mod.run("reply", cfg, text=ctx["text"], image=ctx["image"],
                                                       source=ctx["source"], intent=said.strip(), tone=tone), seq)
            except Exception as e:
                log.exception("reply from voice failed")
                self.b.assist_failed.emit(str(e), seq)
        threading.Thread(target=work, daemon=True).start()

    def _clip_changed(self):
        """Smart copy (off by default): offer help after YOU copy a long text. Never reads anything else."""
        a = self.cfg.get("assist") or {}
        if not a.get("smart_copy") or self._reading_sel:
            return
        if self.busy or self.rec.recording or self._assist_pending or self.snip is not None:
            return
        owner = ctypes.windll.user32.GetClipboardOwner()
        if owner and _is_own(owner):
            return                                        # VOX itself put it there
        text = (QGuiApplication.clipboard().text() or "").strip()
        if len(text) < int(a.get("smart_copy_min", 280)):
            return
        fg = winutil.foreground()
        if fg and not _is_own(fg):
            self.assist_target = fg
        self._offer_text = text
        self.bubble.show_offer(len(text), self._bubble_anchor())
        self._arm_cancel(True)

    # ---------- change selection by voice (Ctrl+Alt+C) ----------
    def edit_by_voice(self):
        """Select text -> press -> say what to change -> press again: the selection is rewritten in place."""
        if self._edit_ctx is not None and self.rec.recording:
            self.stop()                                    # second press finishes
            return
        if self.busy or self.rec.recording or self._assist_pending or self.snip is not None:
            return
        fg = winutil.foreground()
        if fg and _is_own(fg) and self._last_fg:
            winutil.focus(self._last_fg)
            fg = winutil.foreground()
        sel = None
        if fg and not _is_own(fg):
            self._reading_sel = True
            try:
                sel = capture.read_selection()
            finally:
                QTimer.singleShot(600, lambda: setattr(self, "_reading_sel", False))
        if not sel:
            self._show("warn", "Select some text first",
                       f"Then press {self.sc_text('edit')} and say what to change", 3500)
            return
        self.assist_target = fg
        self._edit_ctx = {"text": sel, "target": fg}
        self.start()
        if not self.rec.recording:
            self._edit_ctx = None
            return
        self.bubble.show_note(
            "Say what to change",
            "e.g. “make it shorter”, “more formal”, “translate to English”, “fix grammar”, “Tanglish la maathu”",
            self._bubble_anchor(),
            extra=f"{len(sel):,} characters selected · press {self.sc_text('edit')} again when done · Esc cancels")
        self._arm_cancel(True)

    def _edit_from_voice(self, audio):
        ctx, self._edit_ctx = self._edit_ctx, None
        sounds.play("stop", self.cfg["sound_effects"])
        self.busy = True
        self._assist_seq += 1
        seq = self._assist_seq
        self._assist_pending = True
        if isinstance(self.pill, Pet):
            self.pill.hold = True
        # the comic bubble shows the status, so the pet just thinks (no duplicate text bubble beside it)
        self.pill.set_state("busy", "" if isinstance(self.pill, Pet) else "Changing your text", "")
        self.bubble.show_note("Changing your text…", "One moment — Esc to cancel.", self._bubble_anchor())
        cfg = dict(self.cfg)

        def work():
            try:
                c = dict(cfg, stt_engine=stt.pick(cfg))
                said, _ = pipeline._with_fallback(lambda cc: stt.transcribe(audio, cc, self.vocab), c, "stt_engine")
                said = (said or "").strip()
                if not said:
                    raise RuntimeError("Didn't catch what to change — try again a little closer to the mic")
                new, secs = edit_mod.run(ctx["text"], said, cfg)
                self.b.edit_done.emit({"text": new, "instr": said, "secs": secs, "orig": ctx["text"],
                                       "target": ctx["target"]}, seq)
            except Exception as e:
                log.exception("change by voice failed")
                self.b.edit_failed.emit(str(e), seq)
        threading.Thread(target=work, daemon=True).start()

    def _edit_done(self, res, seq):
        if seq != self._assist_seq:
            return                                         # cancelled
        self._assist_pending = False
        self.busy = False
        self._edit_last = res
        if (self.cfg.get("assist") or {}).get("edit_preview"):
            if isinstance(self.pill, Pet):
                self.pill.set_state("hi")
                self.revert.start(1500)
            self.bubble.show_edit_preview(res["text"], res["instr"], res["secs"], self._bubble_anchor())
            self._arm_cancel(True)
            return
        self.bubble.dismiss()
        self._apply_edit(res)

    def _edit_replace(self, text):
        if self._edit_last:
            res = dict(self._edit_last, text=text)
            self.bubble.dismiss()
            self._apply_edit(res)

    def _apply_edit(self, res):
        QGuiApplication.clipboard().setText(res["text"])
        if res.get("target"):
            winutil.focus(res["target"])
        winutil.paste()
        sounds.play("done", self.cfg["sound_effects"])
        self._show("done", "Changed  ·  Ctrl+Z to undo", f"“{res['instr']}”", 3500)
        if (self.cfg.get("assist") or {}).get("save_history", True):
            edit_mod.save_history(res["orig"], res["instr"], res["text"])
        self._arm_cancel(False)

    def _edit_failed(self, msg, seq):
        if seq != self._assist_seq:
            return
        self._assist_pending = False
        self.busy = False
        self.bubble.dismiss()
        sounds.play("error", self.cfg["sound_effects"])
        self._show("error", "Couldn't change that", friendly(msg), 6000)
        self._arm_cancel(False)

    # ---------- ask a question (Ctrl+Alt+/) ----------
    def ask_by_voice(self):
        """Press -> ask anything by voice -> press again: the answer pops up in the bubble.
        Selected text is used as context. With an answer open, pressing again asks a follow-up."""
        if self._ask_ctx is not None and self.rec.recording:
            self.stop()                                    # second press finishes
            return
        if self.bubble.isVisible() and self.bubble.kind == "ask" and self._ask_convo and not self.busy:
            self._ask_follow_up()
            return
        if self.busy or self.rec.recording or self._assist_pending or self.snip is not None:
            return
        fg = winutil.foreground()
        if fg and _is_own(fg) and self._last_fg:
            winutil.focus(self._last_fg)
            fg = winutil.foreground()
        sel = None
        if fg and not _is_own(fg):
            self._reading_sel = True
            try:
                sel = capture.read_selection()
            finally:
                QTimer.singleShot(600, lambda: setattr(self, "_reading_sel", False))
            self.assist_target = fg
        self._ask_convo = None
        self._ask_ctx = {"context": sel or None, "target": fg if fg and not _is_own(fg) else None, "turns": []}
        self.start()
        if not self.rec.recording:
            self._ask_ctx = None
            return
        self.bubble.show_note(
            "Ask me anything",
            "e.g. “what does this error mean?”, “is this email polite?”, “oru nalla birthday wish sollu”"
            if sel else "e.g. “how do I take a screenshot in Windows?”, “what's 18% of 2450?”",
            self._bubble_anchor(),
            extra=(f"About your selection ({len(sel):,} characters) · " if sel else "")
            + f"press {self.sc_text('ask')} again when done · Esc cancels")
        self._arm_cancel(True)

    def _ask_follow_up(self):
        if not self._ask_convo or self.rec.recording or self.busy or self._assist_pending:
            return
        self._ask_ctx = dict(self._ask_convo)
        self.start()
        if not self.rec.recording:
            self._ask_ctx = None
            return
        self.bubble.show_listening(f"ask your follow-up (or press {self.sc_text('ask')} when done)")

    def _ask_from_voice(self, audio):
        ctx, self._ask_ctx = self._ask_ctx, None
        sounds.play("stop", self.cfg["sound_effects"])
        self.busy = True
        self._assist_seq += 1
        seq = self._assist_seq
        self._assist_pending = True
        if isinstance(self.pill, Pet):
            self.pill.hold = True
        self.pill.set_state("busy", "" if isinstance(self.pill, Pet) else "Thinking", "")
        if self.bubble.isVisible() and self.bubble.kind == "ask":
            self.bubble.show_busy("Thinking…")              # follow-up: keep the last answer on screen meanwhile
        else:
            self.bubble.show_note("Thinking…", "One moment — Esc to cancel.", self._bubble_anchor())
        cfg = dict(self.cfg)

        def work():
            try:
                c = dict(cfg, stt_engine=stt.pick(cfg))
                said, _ = pipeline._with_fallback(lambda cc: stt.transcribe(audio, cc, self.vocab), c, "stt_engine")
                said = (said or "").strip()
                if not said:
                    raise RuntimeError("Didn't catch the question — try again a little closer to the mic")
                answer, secs = ask_mod.run(said, cfg, context=ctx["context"], turns=ctx["turns"])
                self.b.ask_done.emit(dict(ctx, question=said, answer=answer, secs=secs), seq)
            except Exception as e:
                log.exception("ask failed")
                self.b.ask_failed.emit(str(e), seq)
        threading.Thread(target=work, daemon=True).start()

    def _ask_done(self, res, seq):
        if seq != self._assist_seq:
            return                                         # cancelled
        self._assist_pending = False
        self.busy = False
        self._ask_convo = {"context": res["context"], "target": res["target"],
                           "turns": res["turns"] + [(res["question"], res["answer"])]}
        if res["target"]:
            self.assist_target = res["target"]
        if isinstance(self.pill, Pet):
            self.pill.set_state("hi")                      # silent cheer next to the comic bubble
            self.revert.start(1800)
            self.bubble.accent = QColor(self.pill.pal["body"]) if not self.pill.skin else QColor(theme.ACCENT)
        else:
            self._show("done", "Answered", "", 1500)
        sounds.play("done", self.cfg["sound_effects"])
        self.bubble.show_answer(res["question"], res["answer"], res["secs"], self._bubble_anchor(),
                                context_chars=len(res["context"] or ""))
        self._arm_cancel(True)
        if (self.cfg.get("assist") or {}).get("save_history", True):
            ask_mod.save_history(res["question"], res["answer"], res["context"])

    def _ask_failed(self, msg, seq):
        if seq != self._assist_seq:
            return
        self._assist_pending = False
        self.busy = False
        self._ask_convo = None
        if isinstance(self.pill, Pet):
            self.pill.hold = True
        sounds.play("error", self.cfg["sound_effects"])
        self.bubble.show_error(friendly(msg), self._bubble_anchor())
        self._arm_cancel(True)

    # ---------- wellbeing reminders ----------
    def _reminder_blocked(self):
        """Never interrupt: dictation, AI work, reading aloud, an open bubble / card / snip, Settings, a running
        timer, or a full-screen app (videos, slideshows, games)."""
        return bool(self.rec.recording or self.busy or self._assist_pending or self._script_pending
                    or self.speaker.speaking() or self.snip is not None or self.bubble.isVisible()
                    or self.card.isVisible() or self._keys_paused or self._countdown is not None
                    or winutil.fullscreen_app())

    def _reminder_tick(self):
        r = self.reminders.tick(blocked=self._reminder_blocked())
        if r:
            self.show_reminder(r)

    def _water_count(self):
        w = self.cfg.get("water_today") or {}
        return w.get("count", 0) if w.get("date") == time.strftime("%Y-%m-%d") else 0

    def show_reminder(self, r):
        s = rem_mod.settings(self.cfg)
        self._reminder = r
        if s["sound"]:
            sounds.play("remind")
        if self.user_hidden or not self.pill.isVisible():
            # VOX is hidden: a quiet Windows notification instead of the pet's bubble
            self.tray.showMessage(f"{r.emoji}  {r.title}", r.message, icons.app_icon(), 10000)
            return
        buttons = {
            "water": [("Done 💧", "primary", "done"), (f"Snooze {rem_mod.SNOOZE_MIN} min", None, "snooze")],
            "break": [("Start break", "primary", "start"), (f"Snooze {rem_mod.SNOOZE_MIN} min", None, "snooze"),
                      ("Skip", "ghost", "skip")],
            "eyes": [("Start 20 s", "primary", "start"), ("Skip", "ghost", "skip")],
            "stretch": [("Start 1 min", "primary", "start"), ("Done", "ghost", "done")],
        }[r.kind]
        n = self._water_count()
        meta = f"{n} glass{'es' if n != 1 else ''} of water today" if r.kind == "water" and n else ""
        self.revert.stop()
        if isinstance(self.pill, Pet):
            self.pill.set_state("hi")                  # silent wave next to the bubble
            self.revert.start(2500)
            self.bubble.accent = QColor(self.pill.pal["body"]) if not self.pill.skin else QColor(theme.ACCENT)
        self.bubble.show_reminder(r.emoji, r.title, r.message, buttons, self._bubble_anchor(), meta=meta)
        self._arm_cancel(True)

    def _reminder_action(self, action):
        r = self._reminder
        if action == "end":
            self._countdown_finish(early=True)
            return
        if r is None:
            self.bubble.dismiss()
            return
        if action == "done":
            self.reminders.done(r)
            self.bubble.dismiss()
            if r.kind == "water" or "water" in r.combined:
                n = self._water_count() + 1
                self.cfg.set("water_today", {"date": time.strftime("%Y-%m-%d"), "count": n})
                self._show("hi", "Nice! 💧", f"{n} glass{'es' if n != 1 else ''} today", 2200)
            else:
                self._show("hi", "Nice! ✨", "", 1800)
        elif action == "snooze":
            self.reminders.snooze(r)
            self.bubble.dismiss()
            self._show("done", f"Okay — again in {rem_mod.SNOOZE_MIN} minutes", "", 1800)
        elif action == "skip":
            self.bubble.dismiss()
        elif action == "start":
            self.start_countdown(r.kind)
        self._reminder = None if action != "start" else r

    def take_break(self, kind="break"):
        """Menu → Reminders → Take a break now."""
        if self._countdown is not None or self.rec.recording or self.busy:
            return
        self._reminder = rem_mod.Reminder(kind, rem_mod.settings(self.cfg))
        self.start_countdown(kind)

    def start_countdown(self, kind):
        s = rem_mod.settings(self.cfg)
        secs = s["break_length"] * 60 if kind == "break" else rem_mod.ACTIVITY_SECONDS.get(kind, 60)
        emoji = rem_mod.KINDS[kind][0]
        title, msg = {
            "break": ("Break time", "Stand up, stretch, look outside. I'll tell you when it's over."),
            "eyes": ("Look far away", "Something 20 feet (6 m) away. Blink a few times."),
            "stretch": ("Stretch", "Neck, shoulders, arms over your head — slowly."),
        }.get(kind, (rem_mod.KINDS[kind][1], ""))
        self._countdown = {"kind": kind, "end": time.monotonic() + secs, "emoji": emoji}
        if isinstance(self.pill, Pet):
            self.pill.set_state("hi")
            self.revert.start(2000)
        self.bubble.show_countdown(emoji, title, msg, self._bubble_anchor())
        self.bubble.set_countdown(secs)
        self.cd_timer.start()
        self._arm_cancel(True)

    def _countdown_tick(self):
        cd = self._countdown
        if cd is None:
            self.cd_timer.stop()
            return
        if not self.bubble.isVisible() or self.bubble.kind != "countdown":
            self._countdown_finish(early=True, silent=True)   # closed (✕ / Esc) or another feature took over
            return
        left = cd["end"] - time.monotonic()
        self.bubble.set_countdown(left)
        if left <= 0:
            self._countdown_finish()

    def _countdown_finish(self, early=False, silent=False):
        self.cd_timer.stop()
        cd, self._countdown = self._countdown, None
        self._reminder = None
        if cd is None:
            return
        if cd["kind"] == "break":
            self.reminders.break_taken()
        else:
            self.reminders.reschedule(cd["kind"])
        if silent:
            return
        if early:
            self.bubble.dismiss()
            self._show("hi", "Okay! Back to it 💪", "", 1600)
            return
        if rem_mod.settings(self.cfg)["sound"]:
            sounds.play("remind")
        if cd["kind"] == "break":
            self.bubble.show_reminder("🎉", "Welcome back!", "Break done — you're refreshed. Let's go!",
                                      [("Let's go", "primary", "skip")], self._bubble_anchor(), auto_close_ms=8000)
        else:
            self.bubble.dismiss()
            self._show("hi", "Eyes rested ✨" if cd["kind"] == "eyes" else "Nice stretch ✨", "", 2000)

    def _reminders_menu(self, parent):
        rm = make_menu(parent, "Reminders")
        s = rem_mod.settings(self.cfg)
        for kind in ("water", "break", "eyes", "stretch"):
            emoji, title = rem_mod.KINDS[kind][0], rem_mod.title(kind, s)
            act = keep_open(rm.addAction(f"{emoji}  {title}  (every {s[kind]['every']} min)"))
            act.setCheckable(True)
            act.setChecked(bool(s[kind]["on"]))
            act.toggled.connect(lambda on, k=kind: self._set_reminder(k, on))
        rm.addSeparator()
        rm.addAction("☕  Take a break now", self.take_break).setEnabled(self._countdown is None)
        if self.reminders.paused():
            rm.addAction("Resume reminders", self.reminders.resume)
        else:
            rm.addAction("Pause for 1 hour", lambda: self._pause_reminders(3600, "for an hour"))
            midnight = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d")) + 86400
            rm.addAction("Pause for today", lambda: self._pause_reminders(midnight - time.time(), "for today"))
        rm.addAction("Reminder settings…", lambda: self.open_settings("Reminders"))
        return rm

    def _set_reminder(self, kind, on):
        r = dict(self.cfg.get("reminders") or {})
        r[kind] = dict(rem_mod.settings(self.cfg)[kind], on=bool(on))
        self.cfg.set("reminders", r)
        self.reminders.reschedule(kind)

    def _pause_reminders(self, seconds, how):
        self.reminders.pause(seconds)
        self._show("done", f"Reminders paused {how}", "", 1800)

    # ---------- read aloud (Ctrl+Alt+T) ----------
    def read_aloud(self, text=None):
        """Read the selection (or the open bubble / given text) aloud. Pressing again stops."""
        if self.speaker.speaking():
            self.speaker.stop()
            return
        if self._script_pending:
            self._cancel_script()
            return
        if self.rec.recording or self.busy or self.snip is not None:
            return
        from_bubble = False
        if text is None:
            fg = winutil.foreground()
            if fg and _is_own(fg) and self._last_fg:
                winutil.focus(self._last_fg)
                fg = winutil.foreground()
            if fg and not _is_own(fg):
                self._reading_sel = True
                try:
                    text = capture.read_selection()
                finally:
                    QTimer.singleShot(600, lambda: setattr(self, "_reading_sel", False))
            if not text and self.bubble.isVisible() and self.bubble.read_text:
                text, from_bubble = self.bubble.read_text, True
            if not text and fg and not _is_own(fg):
                self._read_window(fg)
                return
        else:
            from_bubble = self.bubble.isVisible()
        if not text or not text.strip():
            self._show("warn", "Select some text first",
                       f"Then press {self.sc_text('speak')} and I'll read it aloud", 3500)
            return
        self._speak_quiet = from_bubble              # the bubble is already on screen: no extra text bubble
        self.revert.stop()
        if isinstance(self.pill, Pet):
            self.pill.set_state("speak", "" if from_bubble else "Getting ready to read…",
                                "" if from_bubble else f"{self.sc_text('speak')} or Esc to stop")
        else:
            self.pill.set_state("busy", "Getting ready to read", "")
        self._reveal()
        self.speaker.speak(text, self.cfg)
        self._arm_cancel(True)

    def _read_window(self, fg):
        """Nothing selected: Gemini looks at the window and writes what to read (main content only)."""
        img = capture.grab_window(fg, hide=[self.pill, self.bubble, self.card])
        if img is None:
            self._show("warn", "Select some text first", f"Then press {self.sc_text('speak')}", 3500)
            return
        png = capture.to_png(img)
        self._assist_seq += 1
        seq = self._assist_seq
        self._script_pending = True
        self.revert.stop()
        if isinstance(self.pill, Pet):
            self.pill.reading = True
        self.pill.set_state("busy", "Looking at your screen", f"{self.sc_text('speak')} or Esc to stop")
        self._reveal()
        self._arm_cancel(True)
        cfg = dict(self.cfg)

        def work():
            try:
                text, _note = assist_mod.read_script(cfg, png)
                self.b.script_ready.emit(text, seq)
            except Exception as e:
                log.exception("read window aloud failed")
                self.b.script_failed.emit(str(e), seq)
        threading.Thread(target=work, daemon=True).start()

    def _script_ready(self, text, seq):
        if seq != self._assist_seq or not self._script_pending:
            return                                         # cancelled meanwhile
        self._script_pending = False
        if isinstance(self.pill, Pet):
            self.pill.reading = False
        self._speak_quiet = False
        self.speaker.speak(text, self.cfg)

    def _script_failed(self, msg, seq):
        if seq != self._assist_seq or not self._script_pending:
            return
        self._script_pending = False
        if isinstance(self.pill, Pet):
            self.pill.reading = False
        self._show("warn", "Couldn't read this window", friendly(msg), 6000)
        self._arm_cancel(False)

    def _cancel_script(self):
        self._assist_seq += 1
        self._script_pending = False
        if isinstance(self.pill, Pet):
            self.pill.reading = False
        self._show("idle")
        self._arm_cancel(False)

    def _speak_started(self):
        self.pill.level_fn = self.speaker.level        # the pet's mouth follows the speech
        if isinstance(self.pill, Pet):
            self.pill.set_state("speak", "" if self._speak_quiet else "Reading aloud",
                                "" if self._speak_quiet else f"{self.sc_text('speak')} or Esc to stop")
        else:
            self.pill.set_state("busy", "Reading aloud", "Esc to stop")

    def _speak_finished(self):
        self.pill.level_fn = lambda: self.rec.level
        if self.pill.state in ("speak", "busy") and not self.busy and not self.rec.recording:
            self._show("idle")
        self._arm_cancel(False)

    def _speak_failed(self, msg):
        self.pill.level_fn = lambda: self.rec.level
        self._show("warn", "Couldn't read that aloud", friendly(msg), 6000)
        self._arm_cancel(False)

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
        if not hasattr(self, "_warned"):
            self._warned = set()
        if bad and announce:
            self._warned.update(bad)
            log.warning("shortcuts in use by other apps: %s", bad)
            QTimer.singleShot(4500, lambda: self._show(
                "warn", "Shortcut taken by another app", ", ".join(bad) + " — change it in Settings", 7000))
        return bad

    def _arm_cancel(self, on):
        on = on or self.bubble.isVisible() or self._assist_pending or self.speaker.speaking() or self._script_pending
        if on and not self._keys_paused:
            self.shortcuts.set("cancel", sc.get(self.cfg, "cancel"))
        else:
            self.shortcuts.clear("cancel")

    def _shortcut(self, action):
        if self._keys_paused:
            return
        if action == "cancel":
            if self.speaker.speaking():
                self.speaker.stop()
            elif self._script_pending:
                self._cancel_script()
            elif self.bubble.isVisible() and not self.rec.recording:
                self.bubble.dismiss()
            elif self._assist_pending and not self.busy:
                self._assist_cancel()
            elif self.rec.recording:
                self.cancel()
            elif self.busy:
                self._discard = True
                self._arm_cancel(False)
                self._show("warn", "Cancelled", "", 1500)
        elif action == "edit":
            self.edit_by_voice()
        elif action == "ask":
            self.ask_by_voice()
        elif action == "speak":
            self.read_aloud()
        elif action in ("summarize", "reply"):
            self.assist("summary" if action == "summarize" else "reply")
        elif action == "snip":
            self.start_snip(None)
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
        hint = lambda a: f"	{self.sc_text(a)}" if self.sc_text(a) else ""  # noqa: E731
        idle = not self.busy and not self.rec.recording
        m.addAction("Summarize selection" + hint("summarize"),
                    lambda: QTimer.singleShot(120, lambda: self.assist("summary"))).setEnabled(idle)
        m.addAction("Reply ideas" + hint("reply"),
                    lambda: QTimer.singleShot(120, lambda: self.assist("reply"))).setEnabled(idle)
        m.addAction("Read aloud" + hint("speak"),
                    lambda: QTimer.singleShot(120, self.read_aloud)).setEnabled(idle)
        m.addAction("Change selection by voice" + hint("edit"),
                    lambda: QTimer.singleShot(120, self.edit_by_voice)).setEnabled(idle)
        m.addAction("Ask a question" + hint("ask"),
                    lambda: QTimer.singleShot(120, self.ask_by_voice)).setEnabled(idle)
        m.addAction("Snip && read" + hint("snip"),            # && = a real "&" in menus
                    lambda: QTimer.singleShot(120, lambda: self.start_snip(None))).setEnabled(idle)
        m.addMenu(self._click_menu(m))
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
        m.addAction("What can VOX do?…", lambda: self.open_settings("What VOX can do"))
        m.addSeparator()
        m.addAction(("Show VOX" if self.user_hidden else "Hide VOX") + hint("toggle_widget"), self.toggle_hidden)
        only = m.addAction("Show widget only while dictating")
        only.setCheckable(True)
        only.setChecked(self.cfg["widget_visibility"] == "recording")
        only.toggled.connect(lambda on: (self.cfg.set("widget_visibility", "recording" if on else "always"),
                                         self._apply_visibility()))
        m.addMenu(self._pet_menu(m))
        m.addMenu(self._reminders_menu(m))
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
        if self.speaker.speaking():
            self.speaker.stop()                     # don't record VOX's own voice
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
            if self._edit_ctx is not None:
                self._edit_ctx = None
                self.bubble.dismiss()
            if self._intent_ctx is not None:
                self._intent_ctx = None
                self.bubble.show_busy("")
            if self._ask_ctx is not None:
                self._ask_ctx = None
                if self._ask_convo and self.bubble.kind == "ask":
                    self.bubble.show_busy("")         # follow-up: keep the last answer
                else:
                    self.bubble.dismiss()
            self._arm_cancel(False)
            sounds.play("cancel", self.cfg["sound_effects"])
            self._show("warn", "Too short", "Tap to start, tap again to finish — or hold while speaking", 2500)
            return
        if self._edit_ctx is not None:            # change-by-voice instruction — not a normal dictation
            self._edit_from_voice(audio)
            return
        if self._ask_ctx is not None:             # ask mode question — not a normal dictation
            self._ask_from_voice(audio)
            return
        if self._intent_ctx is not None:          # "say your idea" for a reply — not a normal dictation
            self._reply_from_voice(audio)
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
            if self._edit_ctx is not None:
                self._edit_ctx = None
                self.bubble.dismiss()
            if self._intent_ctx is not None:
                self._intent_ctx = None
                self.bubble.show_busy("")
            if self._ask_ctx is not None:
                self._ask_ctx = None
                if self._ask_convo and self.bubble.kind == "ask":
                    self.bubble.show_busy("")         # follow-up cancelled: keep the last answer
                else:
                    self.bubble.dismiss()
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
        for w in (self.settings_dlg, self.history_dlg, self.studio_dlg, self.card, self.bubble):
            if w is not None and w.isVisible():
                out.append(w.frameGeometry())
        return out

    def _resume_keys(self, *_):
        self._keys_paused = False
        bad = self._register_shortcuts()
        new = [b for b in bad if b not in self._warned]   # tell you once per conflict, not every time
        if new:
            self._show("warn", "Shortcut taken by another app", ", ".join(new) + " — change it in Settings", 7000)
        self._warned.update(bad)

    def _settings_saved(self):
        self._start_hotkey()
        if isinstance(self.pill, Pet) != (self.cfg.get("widget_style") == "pet"):
            self._make_widget()
        self.set_hyper(self.cfg.get("pet_hyper"))
        self.refresh()
        self._apply_visibility()
        self.reminders.settings_changed()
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
        self.rem_timer.stop()
        self.cd_timer.stop()
        self.shortcuts.clear_all()
        self.speaker.stop()
        self.bubble.hide()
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
