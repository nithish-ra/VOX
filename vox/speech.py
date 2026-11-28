"""Read aloud: Windows' built-in voices (offline, free) through the WinRT speech synthesizer.

Speech is rendered to a WAV in the background, then played with Qt's audio player (so it never clashes
with VOX's sound cues). The pet's mouth follows the actual loudness of the speech.
"""
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import wave

import numpy as np
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

log = logging.getLogger("vox")
MAX_CHARS = 6000          # a long article is trimmed (keeps it responsive)
TAMIL = re.compile(r"[஀-௿]")

_PRELUDE = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
"""

_VOICES = _PRELUDE + r"""
[Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | ForEach-Object {
    "$($_.Id)`t$($_.DisplayName)`t$($_.Language)`t$($_.Gender)" }
"""

_SYNTH = _PRELUDE + r"""
$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$voiceId = $args[2]          # (inside a { } filter, $args means the filter's own arguments — copy it first)
if ($voiceId) {
    $v = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Id -eq $voiceId }
    if ($v) { $s.Voice = $v } else { [Console]::Error.WriteLine("voice not found: $voiceId") }
}
$s.Options.SpeakingRate = [double]$args[3]
$text = [IO.File]::ReadAllText($args[0], [Text.Encoding]::UTF8)
$stream = Await ($s.SynthesizeTextToStreamAsync($text)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
$reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
$n = Await ($reader.LoadAsync([uint32]$stream.Size)) ([uint32])
$bytes = New-Object byte[] $n
$reader.ReadBytes($bytes)
[IO.File]::WriteAllBytes($args[1], $bytes)
"""


def _ps(script, *args, timeout=60):
    tmp = tempfile.mkdtemp(prefix="vox_tts_")
    ps1 = os.path.join(tmp, "s.ps1")
    with open(ps1, "w", encoding="utf-8-sig") as f:
        f.write(script)
    try:
        return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, *args],
                              capture_output=True, timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    finally:
        try:
            os.remove(ps1)
            os.rmdir(tmp)
        except OSError:
            pass


_voices_cache = None


def voices():
    """[(id, name, language, gender)] of the voices installed in Windows (cached)."""
    global _voices_cache
    if _voices_cache is None:
        out = []
        try:
            r = _ps(_VOICES, timeout=30)
            for line in r.stdout.decode("utf-8", "replace").splitlines():
                parts = line.strip().split("\t")
                if len(parts) == 4:
                    out.append(tuple(parts))
        except Exception as e:
            log.warning("listing voices failed: %s", e)
        _voices_cache = out
    return _voices_cache


def tamil_voices():
    return [v for v in voices() if v[2].lower().startswith("ta")]


# ---------- Tamil script -> English letters (so any voice can read it; offline, letter by letter) ----------
_VOWEL = {"அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo", "எ": "e", "ஏ": "e", "ஐ": "ai",
          "ஒ": "o", "ஓ": "o", "ஔ": "au", "ஃ": "h"}
_SIGN = {"ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo", "ெ": "e", "ே": "e", "ை": "ai", "ொ": "o",
         "ோ": "o", "ௌ": "au"}
_CONS = {"க": "k", "ங": "ng", "ச": "s", "ஞ": "nj", "ட": "d", "ண": "n", "த": "th", "ந": "n", "ப": "p",
         "ம": "m", "ய": "y", "ர": "r", "ல": "l", "வ": "v", "ழ": "zh", "ள": "l", "ற": "r", "ன": "n",
         "ஜ": "j", "ஷ": "sh", "ஸ": "s", "ஹ": "h"}
_VIRAMA = "்"


def tamil_to_latin(text):
    """'டேய் நாளைக்கு வரேன்' -> 'dey naalaikku varen' (good enough for an English voice to read)."""
    out, i, s = [], 0, text or ""
    hard = {"ட": "t"}                             # a doubled ட (ட்ட, as in மீட்டிங் / சாப்பிட்டியா) sounds "tt"
    while i < len(s):
        ch = s[i]
        if ch in _CONS:
            nxt = s[i + 1] if i + 1 < len(s) else ""
            doubled = (s[i + 1:i + 3] == _VIRAMA + ch) or (i >= 2 and s[i - 2:i] == ch + _VIRAMA)
            base = hard.get(ch, _CONS[ch]) if doubled else _CONS[ch]
            if nxt == _VIRAMA:
                out.append(base); i += 2; continue
            if nxt in _SIGN:
                out.append(base + _SIGN[nxt]); i += 2; continue
            out.append(base + "a")
        elif ch in _VOWEL:
            out.append(_VOWEL[ch])
        elif ch in _SIGN or ch == _VIRAMA:
            pass                                  # stray sign
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def pick_voice(text, cfg):
    """(voice id, text to speak). Mostly-Tamil text uses a Tamil voice if one is installed; otherwise Tamil
    words are written in English letters and read by your chosen voice — reading never fails over Tamil."""
    sp = cfg.get("speech") or {}
    text = text or ""
    tamil = len(TAMIL.findall(text))
    if tamil:
        letters = sum(1 for c in text if c.isalpha())
        tv = tamil_voices()
        if tv and tamil / max(1, letters) > 0.3:
            want = sp.get("tamil_voice")
            return (want if any(v[0] == want for v in tv) else tv[0][0]), text
        return sp.get("voice", ""), tamil_to_latin(text)
    return sp.get("voice", ""), text


# ---------- chats copied from WhatsApp: read like a conversation, without dates/times ----------
_T = r"\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:[\s  ]?[apAP]\.?[mM]\.?)?"      # 11:17 pm / 23:17 / 11:17 PM
_D = r"\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4}"                                       # 26/11/2026, 11/26/26, 2026-11-26
CHAT_LINE = re.compile(
    r"^\s*(?:\[\s*(?:" + _T + r"\s*,\s*" + _D + r"|" + _D + r"\s*,\s*" + _T + r")\s*\]"   # [11:17 pm, 26/11/2026]
    r"|" + _D + r"\s*,\s*" + _T + r"\s*[-–]"                                        # 26/11/2026, 11:17 pm -   (export)
    r")\s*([^:\n]{1,60}?):\s?(.*)$")
_SYSTEM = re.compile(r"end-to-end encrypted|<media omitted>|this message was deleted|you deleted this message|"
                     r"missed (voice|video) call|^\s*(today|yesterday)\s*$|security code (changed|with)",
                     re.IGNORECASE)


def _speakable_name(name):
    n = re.sub(r"[._]+", " ", name).strip()
    return n or "Someone"


def to_conversation(text):
    """'[11:17 pm, 26/11/2026] Nithish.Ra: Bought this book' (x N) ->
    'Nithish Ra says: Bought this book. Delivery is Tuesday. Siddharth says: Super da!'
    Returns None if the text isn't a copied chat (then it's read exactly as it is)."""
    lines = (text or "").splitlines()
    turns, hits, cur = [], 0, None
    for line in lines:
        m = CHAT_LINE.match(line)
        if m:
            hits += 1
            name, msg = _speakable_name(m.group(1)), m.group(2).strip()
            if _SYSTEM.search(msg):
                continue
            if cur and cur[0] == name:
                cur[1].append(msg)
            else:
                cur = (name, [msg])
                turns.append(cur)
        elif line.strip() and cur is not None and not _SYSTEM.search(line):
            cur[1].append(line.strip())              # a multi-line message continues
    if not hits:
        return None

    def sentence(m):
        m = m.strip()
        return m if not m or m[-1] in ".!?…" else m + "."
    def speaker(name):
        return "You said:" if name.lower() in ("you", "me") else f"{name} says:"
    return "\n".join(speaker(name) + " " + " ".join(sentence(m) for m in msgs if m.strip())
                     for name, msgs in turns if any(m.strip() for m in msgs))


def clean_for_speech(text):
    """Drop things that sound bad read out: URLs, markdown symbols, bullets — and chat dates/times."""
    convo = to_conversation(text)
    if convo:
        text = convo
    t = re.sub(r"https?://\S+", "link", text or "")
    t = re.sub(r"^[\s>*\-•]+", "", t, flags=re.MULTILINE)
    t = re.sub(r"[*_#`]+", "", t)
    t = re.sub(r"\n{2,}", ".\n", t)
    return t.strip()[:MAX_CHARS]


def synthesize(text, voice_id="", rate=1.0):
    """Text -> WAV file path (blocking; run in a worker thread)."""
    tmp = tempfile.mkdtemp(prefix="vox_say_")
    txt, wav = os.path.join(tmp, "t.txt"), os.path.join(tmp, "s.wav")
    with open(txt, "w", encoding="utf-8") as f:
        f.write(text)
    r = _ps(_SYNTH, txt, wav, voice_id or "", f"{float(rate):.2f}", timeout=120)
    os.remove(txt)
    if r.returncode != 0 or not os.path.exists(wav):
        raise RuntimeError("Windows couldn't read that aloud: " + r.stderr.decode("utf-8", "replace")[-200:])
    return wav


def _read_pcm(wav_path):
    """(sample rate, channels, sample width, raw bytes). Some voices (e.g. Tamil 'Valluvar') write a WAV whose
    length field says 'unknown' — Python's wave module rejects those, so fall back to reading the chunks."""
    try:
        with wave.open(wav_path) as w:
            return w.getframerate(), w.getnchannels(), w.getsampwidth(), w.readframes(w.getnframes())
    except Exception:
        b = open(wav_path, "rb").read()
        f = b.find(b"fmt ")
        d = b.find(b"data")
        if f < 0 or d < 0:
            raise
        ch = int.from_bytes(b[f + 10:f + 12], "little")
        sr = int.from_bytes(b[f + 12:f + 16], "little")
        bits = int.from_bytes(b[f + 22:f + 24], "little")
        raw = b[d + 8:]
        sw = bits // 8
        return sr, ch, sw, raw[: len(raw) - len(raw) % max(1, sw * ch)]


def loudness(wav_path, step=0.04):
    """Loudness per 40 ms (0..1) — drives the pet's mouth while it speaks."""
    try:
        sr, ch, sw, raw = _read_pcm(wav_path)
        if sw != 2:
            return [], 0.0
        a = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        if ch > 1:
            a = a.reshape(-1, ch).mean(axis=1)
        hop = max(1, int(sr * step))
        n = len(a) // hop
        if not n:
            return [], len(a) / sr
        rms = np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(axis=1)) / 32768
        peak = float(np.percentile(rms, 95)) or 1.0
        return list(np.clip(rms / peak * 0.6, 0, 1)), len(a) / sr
    except Exception:
        return [], 0.0


class Speaker(QObject):
    """Speaks one text at a time. started/finished signals; level() for lip-sync."""
    started = Signal()
    finished = Signal()
    failed = Signal(str)
    _ready = Signal(str, int)

    def __init__(self):
        super().__init__()
        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.mediaStatusChanged.connect(self._status)
        self._ready.connect(self._play)
        self._env, self._dur, self._t0 = [], 0.0, 0.0
        self._seq = 0
        self._wav = None
        self.busy = False          # preparing or speaking

    def speaking(self):
        return self.busy

    def speak(self, text, cfg):
        self.stop()
        voice, text = pick_voice(clean_for_speech(text), cfg)
        text = text.strip()
        if not text:
            self.failed.emit("Nothing to read")
            return
        self._seq += 1
        seq = self._seq
        self.busy = True
        rate = float((cfg.get("speech") or {}).get("rate", 1.0))

        def work():
            try:
                wav = synthesize(text, voice, rate)
                self._ready.emit(wav, seq)
            except Exception as e:
                log.warning("read aloud failed: %s", e)
                if seq == self._seq:
                    self.busy = False
                    self.failed.emit(str(e)[:200])
        threading.Thread(target=work, daemon=True).start()

    def _play(self, wav, seq):
        if seq != self._seq:                       # stopped / replaced meanwhile
            _remove(wav)
            return
        self._wav = wav
        self._env, self._dur = loudness(wav)
        self.player.setSource(QUrl.fromLocalFile(wav))
        self.player.play()
        self._t0 = time.time()
        self.started.emit()

    def level(self):
        if not self.busy or not self._env or self.player.playbackState() != QMediaPlayer.PlayingState:
            return 0.0
        i = int(self.player.position() / 40)
        return float(self._env[i]) if 0 <= i < len(self._env) else 0.0

    def _status(self, st):
        if st == QMediaPlayer.EndOfMedia:
            self._done()

    def stop(self):
        was = self.busy
        self._seq += 1
        if self.player.playbackState() != QMediaPlayer.StoppedState:
            self.player.stop()
        if was:
            self._done()

    def _done(self):
        self.busy = False
        self.player.setSource(QUrl())
        if self._wav:
            QTimer.singleShot(300, lambda w=self._wav: _remove(w))
            self._wav = None
        self.finished.emit()


def _remove(path):
    try:
        os.remove(path)
        os.rmdir(os.path.dirname(path))
    except OSError:
        pass
