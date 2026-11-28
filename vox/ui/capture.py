"""Reading what the user points at — only when they ask (shortcut / menu / pet click).

- read_selection(): copies the current selection with Ctrl+C and ALWAYS restores the previous clipboard.
- grab_window(): screenshot of the foreground window (VOX's own windows are hidden for the grab).
- to_png(): screenshot -> PNG bytes, scaled down for upload.
"""
import ctypes
import logging
import time
from ctypes import wintypes

from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QIODevice, QMimeData, QPoint, Qt
from PySide6.QtGui import QGuiApplication, QImage
from pynput import keyboard

log = logging.getLogger("vox")
user32 = ctypes.windll.user32
TERMINALS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "PuTTY", "VirtualConsoleClass"}
_MOD_VKS = (0x10, 0x11, 0x12, 0x5B, 0x5C)          # shift, ctrl, alt, left/right win


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def is_terminal(hwnd):
    """Ctrl+C in a terminal can stop a running program — never send it there."""
    return bool(hwnd) and window_class(hwnd) in TERMINALS


def _pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def _wait_modifiers_released(limit=1.5):
    """The shortcut's own Ctrl/Alt are still held when it fires; Ctrl+C must go out clean."""
    end = time.time() + limit
    while time.time() < end and any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MOD_VKS):
        _pump(0.02)


def _clone(md: QMimeData):
    """Deep copy of everything on the clipboard (text, rich text, images, files, app formats)."""
    out = QMimeData()
    if md is None:
        return out
    for f in md.formats():
        try:
            out.setData(f, QByteArray(md.data(f)))
        except Exception:
            continue
    if md.hasImage():
        out.setImageData(md.imageData())
    return out


def _empty_selection_copy(md):
    """Code editors copy the WHOLE CURRENT LINE when nothing is selected — that isn't a selection.
    VS Code marks it in its own clipboard format; Visual Studio adds a 'MSDEVLineSelect' format."""
    if md is None:
        return False
    for f in md.formats():
        if "MSDEVLineSelect" in f or "VisualStudioEditorOperationsLineCutCopyClipboardTag" in f:
            return True
        if "vscode-editor-data" in f:
            try:
                raw = bytes(md.data(f)).decode("utf-8", "ignore").replace("\x00", "")
                if '"isFromEmptySelection":true' in raw.replace(" ", ""):
                    return True
            except Exception:
                pass
    return False


def read_selection(timeout=0.7):
    """Return the selected text in the foreground app (or None). The user's clipboard is always restored."""
    fg = user32.GetForegroundWindow()
    if is_terminal(fg):
        return None
    cb = QGuiApplication.clipboard()
    saved = _clone(cb.mimeData())
    had_data = bool(saved.formats())
    _wait_modifiers_released()
    seq0 = user32.GetClipboardSequenceNumber()
    text = None
    try:
        kb = keyboard.Controller()
        with kb.pressed(keyboard.Key.ctrl):
            kb.tap("c")
        end = time.time() + timeout
        while time.time() < end:
            _pump(0.02)
            if user32.GetClipboardSequenceNumber() != seq0:
                _pump(0.05)                      # let the app finish writing all formats
                if not _empty_selection_copy(cb.mimeData()):
                    text = cb.text()
                break
    finally:
        if user32.GetClipboardSequenceNumber() != seq0:
            if had_data:
                cb.setMimeData(saved)            # Qt takes ownership of `saved`
            else:
                cb.clear()
            _pump(0.03)
    text = (text or "").strip()
    return text or None


class _DwmRect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def window_rect(hwnd):
    """Visible bounds of a window in physical pixels (without the invisible resize border)."""
    r = _DwmRect()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def grab_window(hwnd, hide=()):
    """Screenshot of a window as a QImage (VOX widgets in `hide` are hidden during the grab)."""
    if not hwnd:
        return None
    l, t, r, b = window_rect(hwnd)
    if r - l < 20 or b - t < 20:
        return None
    hidden = [w for w in hide if w is not None and w.isVisible()]
    for w in hidden:
        w.hide()
    _pump(0.12)                                  # let Windows repaint what was underneath
    try:
        dpr = QGuiApplication.primaryScreen().devicePixelRatio()
        center = QPoint(int((l + r) / 2 / dpr), int((t + b) / 2 / dpr))
        scr = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        dpr = scr.devicePixelRatio()
        g = scr.geometry()
        x, y = int(l / dpr) - g.x(), int(t / dpr) - g.y()
        w, h = int((r - l) / dpr), int((b - t) / dpr)
        x, y = max(0, x), max(0, y)
        w, h = min(w, g.width() - x), min(h, g.height() - y)
        pm = scr.grabWindow(0, x, y, w, h)
        return pm.toImage() if not pm.isNull() else None
    finally:
        for w in hidden:
            w.show()


def to_png(img: QImage, max_side=1600):
    if max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)
