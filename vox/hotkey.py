"""Global hotkey with press/release events (enables tap-to-toggle AND hold-to-talk)."""
import ctypes
import re

from pynput import keyboard

_QT2PYN = {
    "ctrl": "<ctrl>", "shift": "<shift>", "alt": "<alt>", "meta": "<cmd>", "win": "<cmd>",
    "space": "<space>", "enter": "<enter>", "return": "<enter>", "tab": "<tab>", "esc": "<esc>",
    "backspace": "<backspace>", "ins": "<insert>", "del": "<delete>", "home": "<home>", "end": "<end>",
    "pgup": "<page_up>", "pgdown": "<page_down>", "up": "<up>", "down": "<down>",
    "left": "<left>", "right": "<right>", "capslock": "<caps_lock>", "pause": "<pause>",
}
_MODS = {"<ctrl>", "<shift>", "<alt>", "<cmd>"}


def from_qt(seq: str) -> str:
    """'Ctrl+Shift+Space' -> '<ctrl>+<shift>+<space>'. Raises ValueError if unusable."""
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
    if not (keys & _MODS) and not any(re.fullmatch(r"<f\d+>", k) for k in keys):
        raise ValueError("Use at least one modifier (Ctrl / Alt / Shift / Win) or an F-key")
    keyboard.HotKey.parse("+".join(out))  # validates
    return "+".join(out)


def display(combo: str) -> str:
    """'<ctrl>+<shift>+<space>' -> 'Ctrl+Shift+Space'."""
    names = {"cmd": "Win", "page_up": "PgUp", "page_down": "PgDown", "caps_lock": "CapsLock"}
    out = []
    for part in combo.split("+"):
        p = part.strip("<>")
        out.append(names.get(p, p.upper() if len(p) == 1 else p.title()))
    return "+".join(out)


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
