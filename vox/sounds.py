"""Tiny synthesized UI sounds (no audio files needed)."""
import io
import threading
import wave
import winsound

import numpy as np

RATE = 44100


def _tone(notes, vol=0.16):
    out = []
    for freq, dur in notes:
        t = np.arange(int(RATE * dur)) / RATE
        env = np.minimum(1, t / 0.008) * np.exp(-t * 18)  # soft attack, quick decay
        out.append(np.sin(2 * np.pi * freq * t) * env)
    pcm = (np.concatenate(out) * vol * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


SOUNDS = {
    "start": _tone([(784, 0.07), (1175, 0.12)]),
    "stop": _tone([(1175, 0.07), (784, 0.12)]),
    "done": _tone([(1319, 0.09)], vol=0.10),
    "cancel": _tone([(523, 0.1)], vol=0.12),
    "error": _tone([(330, 0.12), (247, 0.18)]),
    "remind": _tone([(880, 0.12), (1109, 0.12), (1319, 0.22)], vol=0.09),   # soft rising chime
}


def play(name, enabled=True):
    if not enabled or name not in SOUNDS:
        return
    threading.Thread(target=winsound.PlaySound, args=(SOUNDS[name], winsound.SND_MEMORY), daemon=True).start()
