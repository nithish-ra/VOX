"""Windows glue: focus handling, pasting, auto-start."""
import ctypes
import os
import subprocess
import time
from pathlib import Path

from pynput import keyboard

from .config import ROOT

user32 = ctypes.windll.user32
STARTUP_LNK = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup\VOX.lnk"


def no_activate(hwnd):
    """Clicking this window must not steal focus from the app you're typing in."""
    style = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
    user32.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x80)  # NOACTIVATE | TOOLWINDOW


def foreground():
    return user32.GetForegroundWindow()


def focus(hwnd):
    if hwnd and user32.IsWindow(hwnd):
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        if user32.GetForegroundWindow() != hwnd:
            # Windows sometimes refuses to switch the foreground window. Standard workaround: briefly share
            # input with the current foreground thread, then ask again (no keystrokes are sent).
            cur = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
            me = ctypes.windll.kernel32.GetCurrentThreadId()
            if cur and cur != me and user32.AttachThreadInput(me, cur, True):
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    user32.AttachThreadInput(me, cur, False)
        time.sleep(0.12)


def paste():
    kb = keyboard.Controller()
    for k in (keyboard.Key.shift, keyboard.Key.alt, keyboard.Key.cmd):
        kb.release(k)
    time.sleep(0.03)
    with kb.pressed(keyboard.Key.ctrl):
        kb.tap("v")


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    """Seconds since the last mouse/keyboard/scroll input anywhere in Windows."""
    info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 999.0
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", ctypes.c_uint)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def is_free_spot(x, y, own_pid=None):
    """True if the screen point (physical px) shows bare desktop / no app window — a truly unused area."""
    h = user32.WindowFromPoint(_POINT(int(x), int(y)))
    if not h:
        return True
    root = user32.GetAncestor(h, 2) or h  # GA_ROOT
    if own_pid is not None:
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
        if pid.value == own_pid:
            return True  # that's VOX itself
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(root, cls, 64)
    return cls.value in ("Progman", "WorkerW")


def fullscreen_app():
    """True when the foreground window covers its whole monitor (video, game, slideshow)."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, cls, 64)
    if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return False
    if user32.IsZoomed(hwnd):  # a maximized window (e.g. with an auto-hide taskbar) is not "full screen"
        return False
    r = _RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    mi = _MONITORINFO(ctypes.sizeof(_MONITORINFO))
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(mi)):
        return False
    m = mi.rcMonitor
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


def startup_enabled():
    return STARTUP_LNK.exists()


def set_startup(enabled):
    if not enabled:
        STARTUP_LNK.unlink(missing_ok=True)
        return
    pyw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{STARTUP_LNK}');"
          f"$s.TargetPath='{pyw}';$s.Arguments='-m vox';$s.WorkingDirectory='{ROOT}';"
          f"$s.Description='VOX voice dictation';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
