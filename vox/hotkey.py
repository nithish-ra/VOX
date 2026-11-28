"""Global hotkeys.

- HotkeyListener: the dictation key, with press/release events (tap-to-toggle AND hold-to-talk).
- GlobalShortcuts: every other VOX shortcut, registered with Windows (RegisterHotKey) so the combo is
  reserved for VOX — other apps don't also react to it — and conflicts with other programs are detected.
"""
import ctypes
import re
from ctypes import wintypes

from pynput import keyboard
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

_QT2PYN = {
    "ctrl": "<ctrl>", "shift": "<shift>", "alt": "<alt>", "meta": "<cmd>", "win": "<cmd>",
    "space": "<space>", "enter": "<enter>", "return": "<enter>", "tab": "<tab>", "esc": "<esc>",
    "backspace": "<backspace>", "ins": "<insert>", "del": "<delete>", "home": "<home>", "end": "<end>",
    "pgup": "<page_up>", "pgdown": "<page_down>", "up": "<up>", "down": "<down>",
    "left": "<left>", "right": "<right>", "capslock": "<caps_lock>", "pause": "<pause>",
}
_MODS = {"<ctrl>", "<shift>", "<alt>", "<cmd>"}


def from_qt(seq: str, allow_plain=False) -> str:
    """'Ctrl+Shift+Space' -> '<ctrl>+<shift>+<space>'. Raises ValueError if unusable.
    allow_plain: accept a single key without modifiers (used for Esc = cancel, only active while recording)."""
    out = []
    for part in seq.split("+"):
        p = part.strip().lower()
        if not p:
            raise ValueError("empty key")
        if p in _QT2PYN:
            out.append(_QT2PYN[p])
        elif re.fullmatch(r"f\d{1,2}", p):
            out.append(f"<{p}>")
        elif len(p) == 1:
            out.append(p)
        else:
            raise ValueError(f"unsupported key: {part}")
    keys = set(out)
    if not (keys & _MODS) and not any(re.fullmatch(r"<f\d+>", k) for k in keys) and not allow_plain:
        raise ValueError("Use at least one modifier (Ctrl / Alt / Shift / Win) or an F-key")
    if keys <= _MODS:
        raise ValueError("Add a normal key after the modifiers (e.g. Ctrl+Shift+H)")
    keyboard.HotKey.parse("+".join(out))  # validates
    return "+".join(out)


def display(combo: str) -> str:
    """'<ctrl>+<shift>+<space>' -> 'Ctrl+Shift+Space'."""
    if not combo:
        return ""
    names = {"cmd": "Win", "page_up": "PgUp", "page_down": "PgDown", "caps_lock": "CapsLock", "esc": "Esc"}
    out = []
    for part in combo.split("+"):
        p = part.strip("<>")
        out.append(names.get(p, p.upper() if len(p) == 1 else p.title()))
    return "+".join(out)


def to_qt(combo: str) -> str:
    """'<ctrl>+<shift>+h' -> 'Ctrl+Shift+H' (for QKeySequence)."""
    return display(combo).replace("Win+", "Meta+")


# ---------- Windows-registered shortcuts ----------
_WIN_MOD = {"<ctrl>": 0x2, "<shift>": 0x4, "<alt>": 0x1, "<cmd>": 0x8}
_WIN_VK = {"<space>": 0x20, "<enter>": 0x0D, "<tab>": 0x09, "<esc>": 0x1B, "<backspace>": 0x08,
           "<insert>": 0x2D, "<delete>": 0x2E, "<home>": 0x24, "<end>": 0x23, "<page_up>": 0x21,
           "<page_down>": 0x22, "<left>": 0x25, "<up>": 0x26, "<right>": 0x27, "<down>": 0x28,
           "<caps_lock>": 0x14, "<pause>": 0x13}
# punctuation keys by their physical position (US layout names), independent of the active keyboard layout
OEM_VK = {",": 0xBC, ".": 0xBE, "/": 0xBF, ";": 0xBA, "'": 0xDE, "[": 0xDB, "]": 0xDD, "\\": 0xDC,
          "-": 0xBD, "=": 0xBB, "`": 0xC0}
VK_NAME = {**{v: k for k, v in OEM_VK.items()}, **{v: k for k, v in _WIN_VK.items()}}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def to_win(combo: str):
    """'<ctrl>+<shift>+h' -> (modifier flags, virtual key) for RegisterHotKey."""
    mods, vk = 0, None
    for part in combo.split("+"):
        if part in _WIN_MOD:
            mods |= _WIN_MOD[part]
        elif part in _WIN_VK:
            vk = _WIN_VK[part]
        elif re.fullmatch(r"<f(\d{1,2})>", part):
            vk = 0x6F + int(part[2:-1])
        elif len(part) == 1 and part.isascii() and part.isalnum():
            vk = ord(part.upper())
        elif part in OEM_VK:
            vk = OEM_VK[part]
    if vk is None:
        raise ValueError(f"can't register {combo}")
    return mods, vk


class _HotkeyWindow(QWidget):
    """Hidden native window that receives WM_HOTKEY messages."""

    def __init__(self, on_id):
        super().__init__()
        self.on_id = on_id
        self.winId()  # create the HWND without showing anything

    def nativeEvent(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                self.on_id(int(msg.wParam))
                return True, 0
        return False, 0


class GlobalShortcuts(QObject):
    """action -> combo, registered system-wide. `triggered(action)` fires when pressed anywhere."""
    triggered = Signal(str)

    def __init__(self):
        super().__init__()
        self._win = _HotkeyWindow(self._fired)
        self._hwnd = int(self._win.winId())
        self._next = 1
        self.active = {}      # action -> (id, combo)
        self.failed = {}      # action -> combo that another program already owns

    def set(self, action, combo):
        """(Re)bind an action. Returns True if Windows accepted it (or combo is empty)."""
        self.clear(action)
        self.failed.pop(action, None)
        if not combo:
            return True
        try:
            mods, vk = to_win(combo)
        except ValueError:
            self.failed[action] = combo
            return False
        hid = self._next
        self._next += 1
        if ctypes.windll.user32.RegisterHotKey(self._hwnd, hid, mods | MOD_NOREPEAT, vk):
            self.active[action] = (hid, combo)
            return True
        self.failed[action] = combo
        return False

    def clear(self, action):
        if action in self.active:
            hid, _ = self.active.pop(action)
            ctypes.windll.user32.UnregisterHotKey(self._hwnd, hid)

    def clear_all(self):
        for a in list(self.active):
            self.clear(a)

    def _fired(self, hid):
        for action, (i, _) in self.active.items():
            if i == hid:
                self.triggered.emit(action)
                return


class HotkeyListener:
    """Calls on_down when the full combo becomes pressed, on_up when any of its keys is released."""

    def __init__(self, combo, on_down, on_up):
        self.keys = set(keyboard.HotKey.parse(combo))
        self.on_down, self.on_up = on_down, on_up
        self.pressed, self.active = set(), False
        self.listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self.listener.daemon = True

    def start(self):
        self.listener.start()

    def stop(self):
        self.listener.stop()

    def _canon(self, key):
        # With Ctrl held, Windows reports letters as control chars ('\x04' for D); use the virtual key instead.
        vk = getattr(key, "vk", None)
        if isinstance(key, keyboard.KeyCode) and vk and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
            return keyboard.KeyCode.from_char(chr(vk).lower())
        return self.listener.canonical(key)

    def _press(self, key):
        k = self._canon(key)
        self.pressed.add(k)
        if not self.active and self.keys <= self.pressed:
            self.active = True
            self.on_down()

    def _release(self, key):
        k = self._canon(key)
        self.pressed.discard(k)
        if self.active and k in self.keys:
            self.active = False
            self.pressed.clear()  # resync; avoids stuck modifiers after lock screen / UAC
            self.on_up()

    # --- safety net: Windows can drop key-up events (busy hook, lock screen, UAC prompts) ---
    _GENERIC = {keyboard.Key.ctrl: (0x11,), keyboard.Key.shift: (0x10,), keyboard.Key.alt: (0x12,),
                keyboard.Key.cmd: (0x5B, 0x5C)}

    def _vks(self, k):
        if k in self._GENERIC:
            return self._GENERIC[k]
        vk = getattr(k, "vk", None) or getattr(getattr(k, "value", None), "vk", None)
        if vk:
            return (vk,)
        ch = getattr(k, "char", None)
        return (ctypes.windll.user32.VkKeyScanW(ord(ch)) & 0xFF,) if ch else ()

    def combo_held(self):
        gas = ctypes.windll.user32.GetAsyncKeyState
        return all(any(gas(v) & 0x8000 for v in self._vks(k)) for k in self.keys)

    def check_stuck(self):
        """Call periodically: if we think the combo is down but it physically isn't, emit the missed key-up."""
        if self.active and not self.combo_held():
            self.active = False
            self.pressed.clear()
            self.on_up()
