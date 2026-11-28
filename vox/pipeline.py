"""audio -> transcript -> cleaned draft, with provider fallback and history logging."""
import json
import logging
import time

from . import llm, stt
from .config import HISTORY_PATH, LAST_WAV_PATH
from .recorder import to_wav_bytes

log = logging.getLogger("vox")
OTHER = {"groq": "gemini", "gemini": "groq"}


class Result:
    def __init__(self, transcript="", text="", warning=None, seconds=0.0, mode="", lang=""):
        self.transcript, self.text, self.warning, self.seconds = transcript, text, warning, seconds
        self.mode, self.lang = mode, lang


def _with_fallback(call, cfg, key):
    """Run call(cfg); on failure retry once with the other provider. Returns (value, note)."""
    try:
        return call(cfg), None
    except Exception as e:
        alt = OTHER.get(cfg[key])
        if not cfg.get("auto_fallback") or not alt:
            raise
        log.warning("%s=%s failed (%s); trying %s", key, cfg[key], e, alt)
        alt_cfg = dict(cfg, **{key: alt})
        return call(alt_cfg), None  # silent switch to the backup; details are in vox.log


def run_text(transcript, cfg, vocab, save=True):
    t0 = time.time()
    transcript = vocab.apply(transcript)
    warning = None
    cfg = dict(cfg, llm_engine=llm.pick(cfg))
    try:
        text, warning = _with_fallback(lambda c: llm.clean(transcript, c, vocab), cfg, "llm_engine")
        text = vocab.apply(text)
    except Exception as e:  # cleanup failing shouldn't lose your words
        log.exception("cleanup failed")
        text, warning = transcript, "Couldn't polish it — pasted what you said as-is"
    res = Result(transcript, text, warning, time.time() - t0, cfg["mode"], cfg["output_language"])
    if save:
        _save(res, cfg)
    return res


def run_audio(audio, cfg, vocab, on_stage=None):
    stage = on_stage or (lambda s: None)
    t0 = time.time()
    try:  # keep the last clip so a bad result can be re-tested: python -m vox --wav last_recording.wav
        LAST_WAV_PATH.write_bytes(to_wav_bytes(audio))
    except OSError:
        pass
    cfg = dict(cfg, stt_engine=stt.pick(cfg))
    stage("Transcribing")
    transcript, note = _with_fallback(lambda c: stt.transcribe(audio, c, vocab), cfg, "stt_engine")
    log.info("stt %.1fs audio -> %.1fs: %s", stt.duration(audio), time.time() - t0, transcript)
    if not transcript:
        return Result(warning="Didn't catch any speech", mode=cfg["mode"], lang=cfg["output_language"])
    if cfg["llm_engine"] != "none":
        stage("Polishing")
    res = run_text(transcript, cfg, vocab)
    res.warning = res.warning or note
    res.seconds = time.time() - t0
    return res


def _save(res, cfg):
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "mode": cfg["mode"], "output_language": cfg["output_language"],
                "stt": cfg["stt_engine"], "llm": cfg["llm_engine"],
                "transcript": res.transcript, "text": res.text, "warning": res.warning,
            }, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("history write failed")


def load_history():
    if not HISTORY_PATH.exists():
        return []
    out = []
    for line in HISTORY_PATH.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def write_history(entries):
    HISTORY_PATH.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
