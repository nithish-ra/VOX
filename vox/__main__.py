"""
python -m vox                 launch the floating widget
python -m vox --check         verify API keys work
python -m vox --text "..."    clean up typed text (test prompts without speaking)
python -m vox --wav file.wav  run a recording through the full pipeline
python -m vox --capabilities  rewrite CAPABILITIES.md (the list of everything VOX can do)
"""
import argparse
import ctypes
import logging
import sys
import wave

import numpy as np

from .config import LOG_PATH, Config, load_env


def main():
    load_env()
    logging.basicConfig(filename=LOG_PATH, level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(prog="vox")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--text")
    ap.add_argument("--wav")
    ap.add_argument("--mode")
    ap.add_argument("--lang", help="output language: keep|english|tamil|tanglish")
    ap.add_argument("--capabilities", action="store_true", help="rewrite CAPABILITIES.md from vox/capabilities.py")
    a = ap.parse_args()

    if a.capabilities:
        from .capabilities import to_markdown
        from .config import ROOT
        (ROOT / "CAPABILITIES.md").write_text(to_markdown(), encoding="utf-8")
        print(f"Wrote {ROOT / 'CAPABILITIES.md'}")
        return

    if a.check or a.text or a.wav:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        from . import pipeline
        from .vocab import Vocab
        cfg = dict(Config())
        if a.mode:
            cfg["mode"] = a.mode
        if a.lang:
            cfg["output_language"] = a.lang
        vocab = Vocab()
        if a.check:
            return check(cfg, vocab)
        if a.text:
            res = pipeline.run_text(a.text, cfg, vocab)
        else:
            res = pipeline.run_audio(read_wav(a.wav), cfg, vocab)
            print("HEARD:", res.transcript)
        print(res.text)
        if res.warning:
            print("WARNING:", res.warning)
        return

    # one widget at a time
    ctypes.windll.kernel32.CreateMutexW(None, False, "VOX_single_instance")
    if ctypes.windll.kernel32.GetLastError() == 183:
        ctypes.windll.user32.MessageBoxW(None, "VOX is already running.", "VOX", 0x40)
        return
    from .ui.controller import run
    sys.exit(run())


def read_wav(path):
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2:
            sys.exit("Use a 16-bit PCM WAV")
        rate, ch = w.getframerate(), w.getnchannels()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if rate != 16000:  # simple linear resample
        n = int(len(a) * 16000 / rate)
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    return a


def check(cfg, vocab):
    import os
    from . import llm
    ok = True
    for provider, env in (("groq", "GROQ_API_KEY"), ("gemini", "GEMINI_API_KEY")):
        if not os.environ.get(env):
            print(f"[ -- ] {provider}: no {env} in .env" + ("  (needed!)" if provider == "groq" else "  (optional backup)"))
            ok = ok and provider != "groq"
            continue
        try:
            out = llm.clean("um so like hello this is a test", dict(cfg, llm_engine=provider, mode="raw"), vocab)
            print(f"[ OK ] {provider}: {out}")
        except Exception as e:
            ok = False
            print(f"[FAIL] {provider}: {e}")
    try:
        import sounddevice as sd
        print(f"[ OK ] microphone: {sd.query_devices(kind='input')['name']}")
    except Exception as e:
        ok = False
        print(f"[FAIL] microphone: {e}")
    try:  # read aloud: informational only (a Tamil voice is optional)
        from . import speech
        vs = speech.voices()
        tv = speech.tamil_voices()
        print(f"[ OK ] read-aloud voices: {len(vs)} installed")
        if tv:
            print(f"[ OK ] tamil voice: {', '.join(v[1] for v in tv)}")
        else:
            print("[ -- ] tamil voice: not installed (optional — Tamil text is read in English letters; "
                  "see README → Setup step 5)")
    except Exception as e:
        print(f"[ -- ] read-aloud voices: couldn't check ({e})")
    print("All good." if ok else "Fix the items above.")


if __name__ == "__main__":
    main()
