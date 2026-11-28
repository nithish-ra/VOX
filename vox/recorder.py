"""Microphone capture at 16 kHz mono (what Whisper wants)."""
import io
import threading
import wave

import numpy as np
import sounddevice as sd

RATE = 16000


class Recorder:
    def __init__(self):
        self._chunks = []
        self._stream = None
        self._lock = threading.Lock()
        self.level = 0.0  # 0..1, for the widget's meter

    @property
    def recording(self):
        return self._stream is not None

    def _cb(self, indata, frames, time_info, status):
        with self._lock:
            self._chunks.append(indata.copy())
        rms = float(np.sqrt(np.mean(indata ** 2)))
        self.level = min(1.0, rms * 12)

    def start(self):
        self._chunks = []
        self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", callback=self._cb)
        self._stream.start()

    def stop(self):
        """Returns float32 mono numpy array (may be empty)."""
        if not self._stream:
            return np.zeros(0, dtype=np.float32)
        self._stream.stop()
        self._stream.close()
        self._stream = None
        self.level = 0.0
        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.float32)
            return np.concatenate(self._chunks)[:, 0]


def to_wav_bytes(audio):
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()
