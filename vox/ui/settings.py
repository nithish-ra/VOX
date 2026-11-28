"""Settings window: General · Pet · Writing · Vocabulary · Engines & keys · About."""
import os
import random
import threading

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QConicalGradient, QDesktopServices, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import hotkey, llm, pipeline, winutil
from .. import shortcuts as sc
from ..config import ROOT
from . import icons, theme
from . import skins
from .pet import ACCESSORIES, COLORS, DEFAULT_EFFECTS, EFFECTS, SHAPES, SIZES, SPEEDS, PetPreview
from .widgets import ChipGroup, Segmented, Toggle, button, group, label, setting_row

PAGES = ["General", "Pet", "Writing", "Vocabulary", "Engines & keys", "About"]
SHUFFLE = [("off", "Off"), ("hourly", "Every hour"), ("daily", "Every day")]


class _Bridge(QObject):
    tested = Signal(str)


class Swatches(QWidget):
    """Row of colour dots + a rainbow 'custom' dot that opens a colour picker."""
    changed = Signal(str)
    D, GAP = 30, 10

    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.value = value
        self.hover = -1
        n = len(COLORS) + 1
        self.setFixedSize(n * self.D + (n - 1) * self.GAP + 8, self.D + 8)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def setValue(self, v):
        self.value = v
        self.update()

    def _rect(self, i):
        return QRectF(4 + i * (self.D + self.GAP), 4, self.D, self.D)

    def _index(self, pos):
        for i in range(len(COLORS) + 1):
            if self._rect(i).adjusted(-4, -4, 4, 4).contains(pos):
                return i
        return -1

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        presets = [h.lower() for _, h in COLORS]
        custom = self.value.lower() not in presets
        for i in range(len(COLORS) + 1):
            r = self._rect(i)
            is_custom = i == len(COLORS)
            sel = (custom if is_custom else presets[i] == self.value.lower())
            if sel or i == self.hover:
                p.setPen(QPen(QColor("#FFFFFF" if sel else "#6A6A7A"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(r.adjusted(-3, -3, 3, 3))
            p.setPen(Qt.NoPen)
            if is_custom:
                if custom:
                    p.setBrush(QColor(self.value))
                else:
                    g = QConicalGradient(r.center(), 0)
                    for k, c in enumerate(["#FF5C5C", "#FFD45C", "#5BD96A", "#3DC8FF", "#7C5CFF", "#FF6FAE",
                                           "#FF5C5C"]):
                        g.setColorAt(k / 6, QColor(c))
                    p.setBrush(g)
                p.drawEllipse(r)
                p.setPen(QPen(QColor("#FFFFFF"), 2.2, Qt.SolidLine, Qt.RoundCap))
                c = r.center()
                p.drawLine(QPointF(c.x() - 5, c.y()), QPointF(c.x() + 5, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - 5), QPointF(c.x(), c.y() + 5))
            else:
                p.setBrush(QColor(COLORS[i][1]))
                p.drawEllipse(r)

    def mouseMoveEvent(self, e):
        i = self._index(e.position())
        if i != self.hover:
            self.hover = i
            self.setToolTip("" if i < 0 else ("Pick any colour…" if i == len(COLORS) else COLORS[i][0]))
            self.update()

    def leaveEvent(self, _):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._index(e.position())
        if i < 0:
            return
        if i == len(COLORS):
            c = QColorDialog.getColor(QColor(self.value), self, "Pet colour")
            if not c.isValid():
                return
            self.value = c.name()
        else:
            self.value = COLORS[i][1]
        self.update()
        self.changed.emit(self.value)


def _page(title, subtitle):
    inner = QWidget(objectName="page")
    v = QVBoxLayout(inner)
    v.setContentsMargins(32, 28, 32, 28)
    v.setSpacing(14)
    v.addWidget(label(title, "h1"))
    if subtitle:
        v.addWidget(label(subtitle, "muted", wrap=True))
    v.addSpacing(6)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidget(inner)
    return scroll, v


class ShortcutEdit(QWidget):
    """Key-combination box with a clear (✕) button."""

    def __init__(self, combo, clearable=True, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        self.edit = QKeySequenceEdit()
        self.edit.setMaximumSequenceLength(1)
        self.edit.setFixedWidth(180)
        h.addWidget(self.edit)
        self.clear = button("✕", "ghost", lambda: self.edit.clear())
        self.clear.setFixedWidth(30)
        self.clear.setToolTip("Remove this shortcut")
        keep = self.clear.sizePolicy()
        keep.setRetainSizeWhenHidden(True)        # rows line up even where there's no ✕
        self.clear.setSizePolicy(keep)
        self.clear.setVisible(clearable)
        h.addWidget(self.clear)
        self.set_combo(combo)

    def set_combo(self, combo):
        self.edit.setKeySequence(QKeySequence(hotkey.to_qt(combo)) if combo else QKeySequence())

    def sequence(self):
        return self.edit.keySequence().toString(QKeySequence.PortableText)


class SettingsDialog(QDialog):
    saved = Signal()

    def __init__(self, cfg, vocab, shortcut_issues=None, parent=None):
        super().__init__(parent)
        self.cfg, self.vocab = cfg, vocab
        self.shortcut_issues = shortcut_issues or {}
        self.setWindowTitle("VOX Settings")
        self.setWindowIcon(icons.app_icon())
        self.resize(860, 620)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.bridge = _Bridge()
        self.bridge.tested.connect(self._show_test)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QFrame(objectName="sidebar")
        side.setFixedWidth(210)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 22, 14, 18)
        brand = QHBoxLayout()
        logo = label("")
        logo.setPixmap(icons.app_pixmap(30))
        brand.addWidget(logo)
        name = label("VOX", "h1")
        brand.addWidget(name)
        brand.addStretch(1)
        sv.addLayout(brand)
        sv.addSpacing(18)
        self.nav = QListWidget(objectName="nav")
        for p in PAGES:
            QListWidgetItem(p, self.nav)
        sv.addWidget(self.nav, 1)
        sv.addWidget(label("Voice → clean text, anywhere.", "hint", wrap=True))
        root.addWidget(side)

        right = QVBoxLayout()
        right.setSpacing(0)
        self.stack = QStackedWidget()
        for build in (self._general, self._pet, self._writing, self._vocab, self._engines, self._about):
            self.stack.addWidget(build())
        right.addWidget(self.stack, 1)

        foot = QFrame(objectName="footer")
        fh = QHBoxLayout(foot)
        fh.setContentsMargins(24, 12, 24, 12)
        self.foot_msg = label("", "hint")
        fh.addWidget(self.foot_msg)
        fh.addStretch(1)
        fh.addWidget(button("Cancel", None, self.reject))
        save = button("Save changes", "primary", self._save)
        save.setDefault(True)
        fh.addWidget(save)
        right.addWidget(foot)
        root.addLayout(right, 1)

        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

    def _shortcut_values(self):
        """Validate every shortcut box. Returns ({action: combo}, error message or None)."""
        out, seen = {}, {}
        for key, title, _d, _def in sc.ACTIONS:
            seq = self.sc_edits[key].sequence()
            if not seq:
                if key == "dictate":
                    return out, "The Talk / finish shortcut can't be empty."
                out[key] = ""
                continue
            try:
                combo = hotkey.from_qt(seq, allow_plain=key in sc.ALLOW_PLAIN)
            except ValueError as e:
                return out, f"{title}: {e}"
            if combo in seen:
                return out, f"{hotkey.display(combo)} is used for both “{seen[combo]}” and “{title}”."
            seen[combo] = title
            out[key] = combo
        return out, None

    def _reset_shortcuts(self):
        for key, _t, _d, default in sc.ACTIONS:
            self.sc_edits[key].set_combo(default)
        self.foot_msg.setText("Shortcuts reset — press Save changes to keep them.")

    def open_page(self, name):
        if name in PAGES:
            self.nav.setCurrentRow(PAGES.index(name))

    # ---------- pages ----------
    def _general(self):
        page, v = _page("General", "How you start dictating and what happens with the text.")
        self.t_paste = Toggle(self.cfg["auto_paste"])
        self.t_sound = Toggle(self.cfg["sound_effects"])
        self.t_preview = Toggle(self.cfg["show_preview"])
        self.t_startup = Toggle(winutil.startup_enabled())
        self.vis = Segmented([("always", "Always"), ("recording", "Only while dictating")],
                             self.cfg["widget_visibility"])
        self.s_look = Segmented([("pet", "Pixel pet"), ("pill", "Classic bar")], self.cfg.get("widget_style", "pet"))
        v.addWidget(label("KEYBOARD SHORTCUTS", "section"))
        v.addWidget(label("Click a box and press a new combination (e.g. Ctrl+Shift+H). Use the ✕ to remove one. "
                          "Shortcuts work everywhere in Windows; they're paused while this window is open.",
                          "hint", wrap=True))
        self.sc_edits = {}
        rows = []
        for key, title, desc, _default in sc.ACTIONS:
            w = ShortcutEdit(sc.get(self.cfg, key), clearable=key != "dictate")
            issue = self.shortcut_issues.get(key)
            if issue:
                desc = (desc + " " if desc else "") + (f"<span style='color:{theme.WARN}'>⚠ "
                                                       f"{hotkey.display(issue)} is used by another app — "
                                                       f"pick another.</span>")
            self.sc_edits[key] = w
            rows.append(setting_row(title, desc, w))
        v.addWidget(group(*rows))
        v.addWidget(button("Reset shortcuts to defaults", "ghost", self._reset_shortcuts), 0, Qt.AlignLeft)
        v.addSpacing(8)
        v.addWidget(label("BEHAVIOUR", "section"))
        v.addWidget(group(
            setting_row("Paste automatically", "Types the result into the app you're using. "
                        "Off = it's only copied to the clipboard.", self.t_paste),
            setting_row("Show result card", "Open the editable result card after every dictation.", self.t_preview),
            setting_row("Sound cues", "Soft sounds when recording starts and stops.", self.t_sound),
            setting_row("Widget look", "A little pixel companion that reacts while you talk, "
                        "or the compact bar.", self.s_look),
            setting_row("Floating widget", "Keep the widget on screen, or show it only while you dictate "
                        "(VOX stays in the system tray).", self.vis),
            setting_row("Start with Windows", "Launch VOX automatically when you log in.", self.t_startup),
        ))
        v.addStretch(1)
        return page

    def _pet(self):
        page, v = _page("Pet", "Give your companion its own look — or let it surprise you with a new one.")
        c = self.cfg
        self.p_char_id = c.get("pet_character") or ""
        look = {"color": c.get("pet_color", "#7C5CFF"), "shape": c.get("pet_shape", "mic"),
                "accessory": c.get("pet_accessory", "none"), "character": self.p_char_id or None}

        top = QFrame(objectName="group")
        th = QHBoxLayout(top)
        th.setContentsMargins(18, 14, 18, 14)
        th.setSpacing(20)
        self.preview = PetPreview(look)
        th.addWidget(self.preview)
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addStretch(1)
        col.addWidget(label("Name", "h2"))
        self.p_name = QLineEdit(c.get("pet_name") or "Vox")
        self.p_name.setMaxLength(16)
        self.p_name.setFixedWidth(220)
        col.addWidget(self.p_name)
        col.addWidget(label("Click the pet to see its reactions and hyper moves.", "hint"))
        col.addSpacing(6)
        rnd = button("Shuffle look  ✨", None, self._pet_random)
        rnd.setFixedWidth(160)
        col.addWidget(rnd)
        col.addStretch(1)
        th.addLayout(col, 1)
        v.addWidget(top)

        # character: built-in pixel pet or one of yours
        self.p_char = QComboBox()
        self.p_char.setMinimumWidth(220)
        self.p_char.currentIndexChanged.connect(self._char_picked)
        studio = button("Character Studio…", None, self._open_studio)
        crow = QWidget()
        ch = QHBoxLayout(crow)
        ch.setContentsMargins(0, 0, 0, 0)
        ch.addWidget(self.p_char)
        ch.addWidget(studio)
        self._fill_chars()
        v.addWidget(label("CHARACTER", "section"))
        v.addWidget(group(setting_row(
            "Your pet", "The built-in pixel pet, or a character made from your own images "
            "(import them in Character Studio — they stay on this computer). Not sure what to upload? "
            "Character Studio has an Image guide.", crow)))

        def boxed(w):
            f = QFrame(objectName="group")
            h = QHBoxLayout(f)
            h.setContentsMargins(14, 12, 14, 12)
            h.addWidget(w)
            h.addStretch(1)
            return f

        self.p_sw = Swatches(look["color"])
        self.p_sw.changed.connect(lambda _: self._pet_changed())
        self.p_shape = ChipGroup(SHAPES, look["shape"])
        self.p_shape.clicked.connect(lambda _: self._pet_changed())
        self.p_acc = ChipGroup(ACCESSORIES, look["accessory"])
        self.p_acc.clicked.connect(lambda _: self._pet_changed())
        self.p_shuffle = Segmented(SHUFFLE, c.get("pet_shuffle", "off"))
        self.p_pool = Segmented([("builtin", "Built-in looks"), ("mine", "My characters"), ("both", "Both")],
                                c.get("pet_shuffle_pool", "builtin"))
        v.addWidget(label("BUILT-IN PET LOOK", "section"))
        v.addWidget(label("Colour, shape and accessory apply to the built-in pixel pet (picking one switches to it).",
                          "hint", wrap=True))
        for title, w in (("COLOUR", self.p_sw), ("SHAPE", self.p_shape), ("ACCESSORY", self.p_acc)):
            v.addWidget(label(title, "section"))
            v.addWidget(boxed(w))

        self.p_size = Segmented([(k, n) for k, n, _ in SIZES], c.get("pet_size", "medium"))
        self.p_speed = Segmented([(str(s), n) for s, n in SPEEDS], str(float(c.get("pet_speed") or 1.0)))
        self.p_size.changed.connect(lambda _: self._pet_prefs())
        self.p_speed.changed.connect(lambda _: self._pet_prefs())
        v.addWidget(label("SIZE & SPEED", "section"))
        v.addWidget(group(
            setting_row("Size", "How big the pet is on screen.", self.p_size),
            setting_row("Animation speed", "How fast it bounces, blinks, dances and flips frames.", self.p_speed)))

        eff = dict(DEFAULT_EFFECTS, **(c.get("pet_effects") or {}))
        self.p_fx = {}
        rows = []
        for key, title, desc in EFFECTS:
            t = Toggle(eff[key])
            t.toggled.connect(lambda _=False: self._pet_prefs())
            self.p_fx[key] = t
            rows.append(setting_row(title, desc, t))
        v.addWidget(label("EFFECTS", "section"))
        v.addWidget(group(*rows))

        self.p_hyper = Toggle(bool(c.get("pet_hyper")))
        v.addWidget(label("SURPRISE ME", "section"))
        v.addWidget(group(
            setting_row("Hyper mode", "Your pet walks, runs, dances, jumps and waves all over the screen — corners, "
                        "edges, anywhere. It won't get in your way: it prefers empty desktop areas, avoids title "
                        "bars and scrollbars, picks spots away from your mouse, freezes when your "
                        "pointer comes near, calms down while you scroll or type, and sits still during "
                        "full-screen videos.", self.p_hyper),
            setting_row("Auto-shuffle", "A fresh random look every hour or every day — like a wallpaper that "
                        "changes itself. Picking a look by hand turns this off.", self.p_shuffle),
            setting_row("Shuffle picks from", "Built-in looks, your own characters, or both.", self.p_pool)))
        v.addStretch(1)
        self._pet_prefs()
        return page

    def _fill_chars(self):
        self.p_char.blockSignals(True)
        self.p_char.clear()
        self.p_char.addItem("Built-in pixel pet", "")
        for ch in skins.list_characters():
            if ch.resolve("idle"):
                self.p_char.addItem(ch.name, ch.id)
        i = self.p_char.findData(self.p_char_id)
        self.p_char.setCurrentIndex(max(0, i))
        if i < 0:
            self.p_char_id = ""
        self.p_char.blockSignals(False)

    def _char_picked(self, _i):
        self.p_char_id = self.p_char.currentData() or ""
        self.p_shuffle.setValue("off")
        self.preview.set_look(self._pet_look())

    def _open_studio(self):
        from .studio import CharacterStudio
        dlg = CharacterStudio(self.p_char_id, self)
        dlg.changed.connect(lambda: (self._fill_chars(), self.preview.set_look(self._pet_look(), celebrate=False)))
        dlg.activated.connect(lambda cid: (setattr(self, "p_char_id", cid), self._fill_chars(), self._char_picked(0)))
        dlg.show()
        self.studio = dlg

    def _pet_look(self):
        return {"color": self.p_sw.value, "shape": self.p_shape.value(), "accessory": self.p_acc.value(),
                "character": self.p_char_id or None}

    def _pet_prefs(self):
        self.preview.set_prefs(float(self.p_speed.value() or 1.0), {k: t.isChecked() for k, t in self.p_fx.items()})

    def _pet_changed(self):
        self.p_shuffle.setValue("off")
        if self.p_char_id:                      # colour / shape / accessory -> built-in pet
            self.p_char_id = ""
            self._fill_chars()
        self.preview.set_look(self._pet_look())

    def _pet_random(self):
        self.p_sw.setValue(random.choice(COLORS)[1])
        self.p_shape.setValue(random.choice(SHAPES)[0])
        self.p_acc.setValue(random.choice(ACCESSORIES + [("none", "")])[0])
        self._pet_changed()

    def _writing(self):
        page, v = _page("Writing", "How VOX turns your speech into text.")
        self.s_mode = Segmented([(m, m.title()) for m in llm.MODES], self.cfg["mode"])
        self.s_out = Segmented([("tanglish", "Tanglish"), ("english", "English"), ("tamil", "Tamil script")],
                               self.cfg["output_language"])
        self.s_in = Segmented([("mixed", "Tanglish / mixed"), ("en", "English only"), ("ta", "Pure Tamil")],
                              self.cfg["input_language"])
        v.addWidget(label("DEFAULTS", "section"))
        modes_desc = ("Raw: just cleaned up · Message: casual chat · Email: subject, greeting, sign-off · "
                      "Notes: bullet points · Professional: polished, for work/LinkedIn · "
                      "Prompt: turns your request into a prompt for ChatGPT / Claude / Gemini")
        v.addWidget(group(
            self._stacked_row("Writing style", modes_desc, self.s_mode),
            self._stacked_row("Output language", "Tanglish = Tamil words in English letters, like you type "
                              "on WhatsApp. English translates any Tamil.", self.s_out),
            self._stacked_row("I usually speak", "English only uses the faster Groq engine. "
                              "Tanglish / Tamil use Gemini, which understands mixed speech better.", self.s_in),
        ))
        v.addSpacing(8)
        v.addWidget(label("PERSONAL INSTRUCTIONS", "section"))
        self.custom = QPlainTextEdit(self.cfg.get("custom_instructions", ""))
        self.custom.setPlaceholderText(
            "Optional. Anything VOX should always do, e.g.\n"
            "• Sign off emails with \"Regards, Arun\"\n"
            "• Use 'bro' instead of 'da' in professional messages\n"
            "• Keep WhatsApp messages short, no full stops at the end")
        self.custom.setFixedHeight(130)
        v.addWidget(self.custom)
        v.addStretch(1)
        return page

    def _stacked_row(self, title, desc, control):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(4)
        lay.addWidget(label(title, "h2"))
        lay.addWidget(label(desc, "hint", wrap=True))
        lay.addSpacing(6)
        row = QHBoxLayout()
        row.addWidget(control)
        row.addStretch(1)
        lay.addLayout(row)
        return w

    def _vocab(self):
        page, v = _page("Vocabulary", "Teach VOX the names, places and terms you use, and fix words it keeps "
                        "getting wrong.")
        v.addWidget(label("WORDS VOX SHOULD KNOW", "section"))
        v.addWidget(label("Names, companies, acronyms — spelled exactly how you want them.", "hint"))
        self.terms = QListWidget()
        self.terms.setFixedHeight(160)
        for t in self.vocab.terms:
            self.terms.addItem(t)
        v.addWidget(self.terms)
        row = QHBoxLayout()
        self.term_in = QLineEdit(placeholderText="e.g. Siddharth, LeetCode, SSN")
        self.term_in.returnPressed.connect(self._add_term)
        row.addWidget(self.term_in, 1)
        row.addWidget(button("Add", None, self._add_term))
        row.addWidget(button("Remove selected", "danger", lambda: self._remove(self.terms)))
        v.addLayout(row)

        v.addSpacing(14)
        v.addWidget(label("AUTO-CORRECTIONS", "section"))
        v.addWidget(label("When VOX writes the left side, it will be replaced with the right side.", "hint"))
        self.fixes = QListWidget()
        self.fixes.setFixedHeight(140)
        for a, b in self.vocab.replacements.items():
            self._fix_item(a, b)
        v.addWidget(self.fixes)
        row2 = QHBoxLayout()
        self.fix_a = QLineEdit(placeholderText="VOX wrote…")
        self.fix_b = QLineEdit(placeholderText="Should be…")
        self.fix_b.returnPressed.connect(self._add_fix)
        row2.addWidget(self.fix_a, 1)
        row2.addWidget(label("→", "muted"))
        row2.addWidget(self.fix_b, 1)
        row2.addWidget(button("Add", None, self._add_fix))
        row2.addWidget(button("Remove selected", "danger", lambda: self._remove(self.fixes)))
        v.addLayout(row2)
        v.addStretch(1)
        return page

    def _fix_item(self, a, b):
        it = QListWidgetItem(f"{a}   →   {b}")
        it.setData(Qt.UserRole, (a, b))
        self.fixes.addItem(it)

    def _add_term(self):
        t = self.term_in.text().strip()
        existing = {self.terms.item(i).text() for i in range(self.terms.count())}
        if t and t not in existing:
            self.terms.addItem(t)
            self.terms.scrollToBottom()
        self.term_in.clear()

    def _add_fix(self):
        a, b = self.fix_a.text().strip(), self.fix_b.text().strip()
        if a and b:
            self._fix_item(a, b)
            self.fix_a.clear()
            self.fix_b.clear()
            self.fix_a.setFocus()

    def _remove(self, lst):
        for it in lst.selectedItems():
            lst.takeItem(lst.row(it))

    def _engines(self):
        page, v = _page("Engines & keys", "VOX uses free cloud AI. Your keys are stored only on this laptop "
                        "(in the .env file).")
        self.k_groq = self._key_field("GROQ_API_KEY")
        self.k_gem = self._key_field("GEMINI_API_KEY")
        v.addWidget(label("API KEYS", "section"))
        v.addWidget(group(
            setting_row("Groq API key", 'Required. Free at <a href="https://console.groq.com/keys">'
                        'console.groq.com/keys</a>', self.k_groq),
            setting_row("Gemini API key", 'Recommended — best for Tamil & Tanglish. Free at '
                        '<a href="https://aistudio.google.com/apikey">aistudio.google.com/apikey</a>', self.k_gem),
        ))
        for lb in page.findChildren(QLabel):
            if "<a " in lb.text():
                lb.setOpenExternalLinks(True)
        test_row = QHBoxLayout()
        self.test_btn = button("Test connection", None, self._test)
        test_row.addWidget(self.test_btn)
        self.test_out = label("", "hint", wrap=True)
        self.test_out.setTextFormat(Qt.RichText)
        test_row.addWidget(self.test_out, 1)
        v.addLayout(test_row)

        v.addSpacing(8)
        v.addWidget(label("ENGINES", "section"))
        self.s_stt = Segmented([("auto", "Auto"), ("groq", "Groq"), ("gemini", "Gemini")], self.cfg["stt_engine"])
        self.s_llm = Segmented([("auto", "Auto (best)"), ("groq", "Groq"), ("gemini", "Gemini"), ("none", "Off")],
                               self.cfg["llm_engine"])
        self.t_fallback = Toggle(self.cfg["auto_fallback"])
        v.addWidget(group(
            setting_row("Speech recognition", "Auto picks Groq for English and Gemini for Tamil/Tanglish.",
                        self.s_stt),
            setting_row("Cleanup & formatting", "Off pastes exactly what was heard.", self.s_llm),
            setting_row("Automatic fallback", "If one provider is down or out of free quota, use the other.",
                        self.t_fallback),
        ))
        v.addSpacing(8)
        v.addWidget(label("MODELS (ADVANCED)", "section"))
        self.m_fields = {}
        rows = []
        for key, title in (("groq_stt_model", "Groq speech model"), ("groq_llm_model", "Groq cleanup model"),
                           ("gemini_model", "Gemini model"), ("gemini_backup_models", "Gemini backup models")):
            val = self.cfg[key]
            e = QLineEdit(", ".join(val) if isinstance(val, list) else val)
            e.setFixedWidth(260)
            self.m_fields[key] = e
            rows.append(setting_row(title, None, e))
        v.addWidget(group(*rows))
        v.addStretch(1)
        return page

    def _key_field(self, env):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        e = QLineEdit(os.environ.get(env, ""))
        e.setEchoMode(QLineEdit.Password)
        e.setFixedWidth(230)
        e.setPlaceholderText("Paste key")
        eye = button("Show", "ghost")
        eye.clicked.connect(lambda: (e.setEchoMode(QLineEdit.Normal if e.echoMode() == QLineEdit.Password
                                                   else QLineEdit.Password),
                                     eye.setText("Hide" if e.echoMode() == QLineEdit.Normal else "Show")))
        h.addWidget(e)
        h.addWidget(eye)
        w.edit = e
        return w

    def _test(self):
        self.test_btn.setEnabled(False)
        self.test_out.setText("Testing…")
        keys = {"GROQ_API_KEY": self.k_groq.edit.text().strip(), "GEMINI_API_KEY": self.k_gem.edit.text().strip()}
        cfg = dict(self.cfg)
        cfg.update(self._model_values())

        def work():
            out = []
            for prov, env in (("groq", "GROQ_API_KEY"), ("gemini", "GEMINI_API_KEY")):
                if not keys[env]:
                    out.append(f"<span style='color:{theme.MUTED}'>{prov.title()}: no key</span>")
                    continue
                old = os.environ.get(env)
                os.environ[env] = keys[env]
                try:
                    llm.clean("um hello testing", dict(cfg, llm_engine=prov, mode="raw", auto_fallback=False),
                              self.vocab)
                    out.append(f"<span style='color:{theme.OK}'>✓ {prov.title()} works</span>")
                except Exception as e:
                    out.append(f"<span style='color:{theme.ERR}'>✕ {prov.title()}: {str(e)[:90]}</span>")
                finally:
                    if old is None:
                        os.environ.pop(env, None)
                    else:
                        os.environ[env] = old
            self.bridge.tested.emit("&nbsp;&nbsp;&nbsp;".join(out))
        threading.Thread(target=work, daemon=True).start()

    def _show_test(self, html):
        self.test_out.setText(html)
        self.test_btn.setEnabled(True)

    def _about(self):
        page, v = _page("About", None)
        hist = pipeline.load_history()
        words = sum(len((h.get("text") or "").split()) for h in hist)
        v.addWidget(group(
            setting_row("Dictations", None, label(f"{len(hist):,}", "h2")),
            setting_row("Words written by voice", None, label(f"{words:,}", "h2")),
            setting_row("Time saved (approx.)", "Typing ~40 wpm vs speaking ~150 wpm",
                        label(f"{max(0, words / 40 - words / 150):.0f} min", "h2")),
        ))
        v.addSpacing(8)
        v.addWidget(label("FILES", "section"))
        row = QHBoxLayout()
        row.addWidget(button("Open VOX folder", None, lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT)))))
        row.addWidget(button("Open log", None, lambda: os.startfile(ROOT / "vox.log") if (ROOT / "vox.log").exists() else None))
        row.addStretch(1)
        v.addLayout(row)
        v.addSpacing(8)
        v.addWidget(label("VOX · personal voice-to-text for English, Tamil & Tanglish.\n"
                          "Speech: Groq Whisper / Google Gemini · Cleanup: Groq / Gemini", "hint", wrap=True))
        v.addStretch(1)
        return page

    # ---------- save ----------
    def _model_values(self):
        out = {}
        for k, e in self.m_fields.items():
            t = e.text().strip()
            out[k] = [x.strip() for x in t.split(",") if x.strip()] if k == "gemini_backup_models" else t
        return out

    def _save(self):
        combos, err = self._shortcut_values()
        if err:
            self.open_page("General")
            self.foot_msg.setText(f"<span style='color:{theme.ERR}'>{err}</span>")
            return
        combo = combos.pop("dictate")
        c = self.cfg
        c["shortcuts"] = combos
        c.update(hotkey=combo, auto_paste=self.t_paste.isChecked(), sound_effects=self.t_sound.isChecked(),
                 show_preview=self.t_preview.isChecked(), widget_visibility=self.vis.value(), widget_style=self.s_look.value(),
                 mode=self.s_mode.value(), output_language=self.s_out.value(), input_language=self.s_in.value(),
                 custom_instructions=self.custom.toPlainText().strip(), stt_engine=self.s_stt.value(),
                 llm_engine=self.s_llm.value(), auto_fallback=self.t_fallback.isChecked(),
                 pet_name=self.p_name.text().strip() or "Vox", pet_color=self.p_sw.value,
                 pet_shape=self.p_shape.value(), pet_accessory=self.p_acc.value(),
                 pet_shuffle=self.p_shuffle.value(), pet_hyper=self.p_hyper.isChecked(),
                 pet_character=self.p_char_id, pet_size=self.p_size.value(),
                 pet_speed=float(self.p_speed.value() or 1.0), pet_shuffle_pool=self.p_pool.value(),
                 pet_effects={k: t.isChecked() for k, t in self.p_fx.items()})
        for k, val in self._model_values().items():
            if val:
                c[k] = val
        c.save()

        self.vocab.terms = [self.terms.item(i).text() for i in range(self.terms.count())]
        self.vocab.replacements = dict(self.fixes.item(i).data(Qt.UserRole) for i in range(self.fixes.count()))
        self.vocab.save()

        from ..config import save_env
        save_env({"GROQ_API_KEY": self.k_groq.edit.text().strip(),
                  "GEMINI_API_KEY": self.k_gem.edit.text().strip()})
        try:
            if self.t_startup.isChecked() != winutil.startup_enabled():
                winutil.set_startup(self.t_startup.isChecked())
        except Exception as e:
            self.foot_msg.setText(f"Couldn't change auto-start: {e}")
            return
        self.saved.emit()
        self.accept()
