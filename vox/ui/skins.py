"""Custom characters ("skins"): your own PNG frames for every pet state, stored locally.

Layout on disk (portable — the same folder can later be copied to the phone app):
    VOX/characters/<folder>/character.json
    VOX/characters/<folder>/<state>_<n>.png
Images never leave this computer.
"""
import json
import re
import shutil
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from ..config import ROOT

CHAR_DIR = ROOT / "characters"
EXAMPLES_DIR = ROOT / "examples" / "characters"   # ship-with-VOX examples (read-only; "Add example" copies them)
MAX_SIDE = 512          # imported images are scaled down to this (keeps memory and disk small)
DEFAULT_FPS = 8

# key, label, what VOX uses it for
STATES = [
    ("idle", "Idle", "Resting, nothing happening"),
    ("listening", "Listening", "Mic is on, you're quiet"),
    ("talking", "Talking", "Mic is on, you're speaking. Order frames mouth closed → wide open; "
                           "they follow your voice volume"),
    ("thinking", "Thinking", "Transcribing / writing your text"),
    ("happy", "Happy", "Text pasted, greetings, being patted"),
    ("confused", "Confused", "Didn't catch any speech"),
    ("error", "Error", "Something failed (internet, key, mic)"),
    ("sleeping", "Sleeping", "No use for a couple of minutes"),
    ("jumping", "Jumping", "Hyper mode and tricks"),
    ("running", "Running", "Hyper mode trips"),
    ("dancing", "Dancing", "Hyper mode and tricks"),
    ("teleporting", "Teleporting", "Long hyper trips (poof!)"),
]
STATE_KEYS = [k for k, _, _ in STATES]
STATE_LABEL = {k: lbl for k, lbl, _ in STATES}

# When a state has no images, try these (then idle). Movement/effects are still state-specific.
FALLBACK = {
    "listening": ["talking"], "talking": ["listening"], "thinking": ["confused"],
    "happy": ["dancing", "jumping"], "confused": ["thinking"], "error": ["confused"],
    "sleeping": [], "jumping": ["happy"], "running": [], "dancing": ["happy", "jumping"],
    "teleporting": ["jumping"],
}


def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "character"
    base, n = s, 2
    while (CHAR_DIR / s).exists():
        s, n = f"{base}-{n}", n + 1
    return s


class Character:
    def __init__(self, folder: Path, data: dict):
        self.folder = folder
        self.id = folder.name
        self.name = data.get("name") or folder.name
        self.mirror = bool(data.get("mirror_when_left", True))
        self.states = {k: {"frames": list(v.get("frames", [])), "fps": int(v.get("fps", DEFAULT_FPS))}
                       for k, v in (data.get("states") or {}).items() if k in STATE_KEYS}
        self._images = {}          # filename -> QImage (loaded lazily, only for the active character)
        self.version = 0           # bumps on every change so renderers drop stale caches

    # ---------- persistence ----------
    @classmethod
    def load(cls, folder: Path):
        data = json.loads((folder / "character.json").read_text(encoding="utf-8-sig"))
        return cls(folder, data)

    @classmethod
    def create(cls, name):
        CHAR_DIR.mkdir(exist_ok=True)
        folder = CHAR_DIR / _slug(name)
        folder.mkdir()
        c = cls(folder, {"name": name})
        c.save()
        _cache[c.id] = c          # one shared instance per character
        return c

    def save(self):
        data = {"name": self.name, "version": 1, "mirror_when_left": self.mirror,
                "states": {k: v for k, v in self.states.items() if v["frames"]}}
        (self.folder / "character.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        self.version += 1

    def delete(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def duplicate(self, new_name):
        CHAR_DIR.mkdir(exist_ok=True)
        folder = CHAR_DIR / _slug(new_name)
        shutil.copytree(self.folder, folder)
        c = Character.load(folder)
        c.name = new_name
        c.save()
        _cache[c.id] = c
        return c

    # ---------- frames ----------
    def frames(self, state):
        return self.states.get(state, {}).get("frames", [])

    def fps(self, state):
        return self.states.get(state, {}).get("fps", DEFAULT_FPS)

    def set_fps(self, state, fps):
        self.states.setdefault(state, {"frames": [], "fps": DEFAULT_FPS})["fps"] = max(1, min(30, int(fps)))
        self.save()

    def resolve(self, state):
        """The state whose images are actually shown for `state` (itself, a fallback, or idle)."""
        for s in [state] + FALLBACK.get(state, []) + ["idle"]:
            if self.frames(s):
                return s
        for s in STATE_KEYS:
            if self.frames(s):
                return s
        return None

    def image(self, filename):
        img = self._images.get(filename)
        if img is None:
            img = QImage(str(self.folder / filename))
            if img.isNull():
                img = QImage(1, 1, QImage.Format_ARGB32)
                img.fill(0)
            self._images[filename] = img
        return img

    def unload(self):
        self._images.clear()

    def add_frames(self, state, paths):
        """Copy PNG/JPG/WebP files into the character (scaled down if huge). Returns list of problems."""
        problems = []
        st = self.states.setdefault(state, {"frames": [], "fps": DEFAULT_FPS})
        for src in paths:
            img = QImage(str(src))
            if img.isNull():
                problems.append(f"{Path(src).name}: not an image")
                continue
            fname = Path(src).name
            w0, h0 = img.width(), img.height()
            img = normalise(img)
            name = f"{state}_{int(time.time() * 1000) % 10_000_000}_{len(st['frames'])}.png"
            img.save(str(self.folder / name), "PNG")
            st["frames"].append(name)
            if not has_transparency(img):
                problems.append(f"{fname}: no transparent background — right-click the frame → Remove background")
            if max(w0, h0) < 48:
                problems.append(f"{fname}: very small ({w0}×{h0}) — fine for pixel art, otherwise use 128 px or more")
            if img.width() > img.height() * 2.2 or img.height() > img.width() * 2.6:
                problems.append(f"{fname}: very {'wide' if img.width() > img.height() else 'tall'} "
                                f"({img.width()}×{img.height()}) — it will look small; crop closer to the character")
        self.save()
        return problems

    def remove_frame(self, state, idx):
        fr = self.frames(state)
        if 0 <= idx < len(fr):
            name = fr.pop(idx)
            if not any(name in v["frames"] for v in self.states.values()):
                (self.folder / name).unlink(missing_ok=True)
            self._images.pop(name, None)
            self.save()

    def clear_state(self, state):
        for i in range(len(self.frames(state)) - 1, -1, -1):
            self.remove_frame(state, i)

    def move_frame(self, state, idx, new_idx):
        fr = self.frames(state)
        if 0 <= idx < len(fr) and 0 <= new_idx < len(fr):
            fr.insert(new_idx, fr.pop(idx))
            self.save()

    def remove_background(self, state, idx):
        fr = self.frames(state)
        if 0 <= idx < len(fr):
            name = fr[idx]
            img = cut_background(QImage(str(self.folder / name)))
            img.save(str(self.folder / name), "PNG")
            self._images.pop(name, None)
            self.save()

    def thumbnail(self):
        s = self.resolve("idle")
        return self.image(self.frames(s)[0]) if s else None

    def summary(self):
        own = [k for k in STATE_KEYS if self.frames(k)]
        return f"{len(own)}/{len(STATE_KEYS)} states · {sum(len(self.frames(k)) for k in own)} images"


# ---------- registry (one instance per character, reused) ----------
_cache = {}


def list_characters():
    out = []
    if CHAR_DIR.exists():
        for f in sorted(CHAR_DIR.iterdir()):
            if (f / "character.json").exists():
                try:
                    out.append(get(f.name))
                except Exception:
                    continue
    return out


def get(cid):
    if not cid:
        return None
    c = _cache.get(cid)
    folder = CHAR_DIR / cid
    if c is None or not folder.exists():
        if not (folder / "character.json").exists():
            _cache.pop(cid, None)
            return None
        c = Character.load(folder)
        _cache[cid] = c
    return c


def forget(cid):
    _cache.pop(cid, None)


# ---------- bundled examples ----------
def list_examples():
    """(folder name, display name) of the example characters that ship with VOX."""
    out = []
    if EXAMPLES_DIR.exists():
        for f in sorted(EXAMPLES_DIR.iterdir()):
            meta = f / "character.json"
            if meta.exists():
                try:
                    out.append((f.name, json.loads(meta.read_text(encoding="utf-8-sig")).get("name") or f.name))
                except (OSError, json.JSONDecodeError):
                    continue
    return out


def add_example(folder_name):
    """Copy an example into your own characters (so you can edit it freely). Returns the new Character."""
    src = EXAMPLES_DIR / folder_name
    name = json.loads((src / "character.json").read_text(encoding="utf-8-sig")).get("name") or folder_name
    CHAR_DIR.mkdir(exist_ok=True)
    dest = CHAR_DIR / _slug(name)
    shutil.copytree(src, dest)
    c = Character.load(dest)
    _cache[c.id] = c
    return c


# ---------- image helpers ----------
def normalise(img: QImage) -> QImage:
    img = img.convertToFormat(QImage.Format_ARGB32)
    if max(img.width(), img.height()) > MAX_SIDE:
        img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return trim(img)


def _alpha(img: QImage):
    import numpy as np
    img = img.convertToFormat(QImage.Format_ARGB32)
    ptr = img.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=img.sizeInBytes()).reshape(img.height(), img.bytesPerLine())
    return arr[:, : img.width() * 4].reshape(img.height(), img.width(), 4)  # B, G, R, A


def has_transparency(img: QImage) -> bool:
    if not img.hasAlphaChannel():
        return False
    return bool((_alpha(img)[:, :, 3] < 250).any())


def trim(img: QImage) -> QImage:
    """Crop away fully transparent borders so every frame is sized by its visible content."""
    if not img.hasAlphaChannel():
        return img
    a = _alpha(img)[:, :, 3] > 8
    if not a.any():
        return img
    rows, cols = a.any(axis=1).nonzero()[0], a.any(axis=0).nonzero()[0]
    y0, y1, x0, x1 = rows[0], rows[-1], cols[0], cols[-1]
    pad = 2
    x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
    x1, y1 = min(img.width() - 1, x1 + pad), min(img.height() - 1, y1 + pad)
    return img.copy(int(x0), int(y0), int(x1 - x0 + 1), int(y1 - y0 + 1))


def cut_background(img: QImage, tol=38) -> QImage:
    """Make a solid/near-solid background transparent: flood-fill from the borders with the corner colour."""
    import numpy as np
    img = img.convertToFormat(QImage.Format_ARGB32)
    h, w = img.height(), img.width()
    px = _alpha(img).astype(np.int16)
    corners = np.array([px[0, 0, :3], px[0, w - 1, :3], px[h - 1, 0, :3], px[h - 1, w - 1, :3]])
    bg = np.median(corners, axis=0)
    close = (np.abs(px[:, :, :3] - bg).max(axis=2) <= tol)
    seen = np.zeros((h, w), bool)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if close[y, x] and not seen[y, x]:
                seen[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if close[y, x] and not seen[y, x]:
                seen[y, x] = True
                q.append((y, x))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and not seen[ny, nx] and close[ny, nx]:
                seen[ny, nx] = True
                q.append((ny, nx))
    out = QImage(img)
    a = _alpha(out)  # view into a detached copy is read-only; rebuild instead
    arr = a.copy()
    arr[seen, 3] = 0
    arr[seen, :3] = 0
    res = QImage(arr.tobytes(), w, h, w * 4, QImage.Format_ARGB32).copy()
    return trim(res)
