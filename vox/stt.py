"""Speech-to-text engines. Each returns the raw transcript string."""
import base64
import json
import logging
import re

import requests

from .config import secret
from .recorder import RATE, to_wav_bytes

TIMEOUT = 60
log = logging.getLogger("vox")
# AI "thinking" sometimes leaks into the answer as tags (e.g. a stray "</thought>") — never show those
_THINK_BLOCK = re.compile(r"<(thought|think|thinking)>.*?</\1>", re.DOTALL | re.IGNORECASE)
_THINK_TAG = re.compile(r"</?(thought|think|thinking)>", re.IGNORECASE)


def strip_thinking(text):
    return _THINK_TAG.sub("", _THINK_BLOCK.sub("", text or "")).strip()


def pick(cfg):
    """Resolve 'auto': Groq Whisper is fastest for English; Gemini handles Tamil/Tanglish far better."""
    e = cfg["stt_engine"]
    if e == "auto":
        return "groq" if cfg["input_language"] == "en" else "gemini"
    return e


def transcribe(audio, cfg, vocab):
    engine = pick(cfg)
    if engine == "groq":
        return _groq(audio, cfg, vocab)
    if engine == "gemini":
        return _gemini(audio, cfg, vocab)
    raise ValueError(f"unknown stt_engine {engine!r}")


def _groq(audio, cfg, vocab):
    data = {"model": cfg["groq_stt_model"], "response_format": "json", "temperature": "0"}
    if cfg["input_language"] in ("en", "ta"):
        data["language"] = cfg["input_language"]
    prompt = vocab.whisper_prompt()
    if prompt:
        data["prompt"] = prompt
    r = requests.post(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {secret('GROQ_API_KEY')}"},
        files={"file": ("audio.wav", to_wav_bytes(audio), "audio/wav")},
        data=data,
        timeout=TIMEOUT,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Groq STT {r.status_code}: {r.text[:200]}")
    return r.json().get("text", "").strip()


def gemini_instruction(cfg, vocab):
    if cfg["output_language"] == "tamil" or cfg["input_language"] == "ta":
        script = ("Write Tamil words in Tamil script. Write English words that the speaker said in "
                  "English (Latin letters), e.g. 'Amazon', 'college', 'meeting'.")
    else:
        script = ("Write EVERYTHING in English/Latin letters — never use Tamil script. English words in "
                  "normal English spelling; Tamil words romanized the way Tamil people type on WhatsApp "
                  "(e.g. 'enna da panra', 'naan varuven', 'treat kudukkanum', 'sollu', 'paakalam').")
    s = ("Transcribe this voice recording exactly as spoken. The speaker is Tamil and may speak English, "
         "Tamil, or freely mix both in one sentence (Tanglish). " + script +
         " Do not translate, correct, summarize or answer anything — just the words spoken. "
         "If there is no speech, output nothing.")
    if vocab.terms:
        s += " Names/terms that may appear (spell exactly): " + ", ".join(vocab.terms)
    return s


def _gemini(audio, cfg, vocab):
    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": gemini_instruction(cfg, vocab)},
                {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(to_wav_bytes(audio)).decode()}},
            ],
        }],
        "generationConfig": {"temperature": 0},
    }
    return gemini_call(cfg, body)


def gemini_call(cfg, body, timeout=(5, 25), max_models=None):
    """Call Gemini, stepping through backup models when one is overloaded.
    timeout / max_models are optional (assist uses them to fail over to Groq quickly); defaults = old behaviour."""
    models = [cfg["gemini_model"]] + [m for m in cfg.get("gemini_backup_models", []) if m != cfg["gemini_model"]]
    if max_models:
        models = models[:max_models]
    body = dict(body)
    body["generationConfig"] = dict(body.get("generationConfig", {}), thinkingConfig={"thinkingLevel": "low"})
    # The first timeout value also limits SENDING the request. Recordings / screenshots are hundreds of KB, which
    # can't upload in 5 s on a slow connection (e.g. a phone hotspot) -> allow ~1 s per 20 KB (at least the default).
    payload = json.dumps(body).encode()
    send_time = min(90.0, max(float(timeout[0]), len(payload) / 1024 / 20))
    err = None
    for model in models:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": secret("GEMINI_API_KEY"), "Content-Type": "application/json"},
                data=payload,
                timeout=(send_time, timeout[1]),
            )
        except requests.RequestException as e:  # timeout / network blip -> next model
            err = RuntimeError(f"Gemini {model}: {type(e).__name__}")
            log.warning("%s", err)
            continue
        if r.status_code == 200:
            cands = r.json().get("candidates") or []
            parts = (cands[0].get("content") or {}).get("parts", []) if cands else []
            return strip_thinking("".join(p.get("text", "") for p in parts if not p.get("thought")))
        err = RuntimeError(f"Gemini {model} {r.status_code}: {r.text[:200]}")
        if r.status_code not in (429, 500, 503, 504):
            break
        log.warning("%s", err)
    raise err


def duration(audio):
    return len(audio) / RATE
