"""Edit selection by voice: rewrite text the user selected, following a spoken instruction.

"make it shorter", "more formal", "translate to English", "fix grammar", "Tanglish la maathu"...
The result replaces the selection (a normal paste, so Ctrl+Z in the app undoes it).
"""
import json
import logging
import os
import re
import time

from . import llm, stt
from .config import HISTORY_PATH, secret

log = logging.getLogger("vox")
MAX_CHARS = 12000

SYSTEM = """You are VOX's text editor. The user selected some text in another app and told you (by voice) how to change it.
Apply the instruction to the selected text and return ONLY the new text that will replace the selection.

Rules:
- Do exactly what was asked, nothing more. Keep everything else as it was: meaning, names, numbers, dates, links, code, emojis, line breaks and list formatting.
- Translation requests translate the whole text. "Tanglish" means Tamil written in English letters the way people type on WhatsApp (e.g. 'naan varuven', 'seri da'), never Tamil script. "Tamil" means Tamil script unless they say Tanglish.
- The instruction may be in Tamil/Tanglish/English, e.g. 'chinna ah pannu' = make it shorter, 'formal ah maathu' = make it formal, 'English la maathu' = translate to English, 'Tanglish la maathu' = convert to Tanglish, 'spelling sari pannu' = fix spelling.
- If the instruction is unclear, make the smallest sensible change.
- Never answer questions inside the text, never add greetings, notes, quotes or explanations.
- {hints}
- Output ONLY the replacement text."""


def _call(cfg, system, user, engine):
    if engine == "gemini":
        return stt.gemini_call(cfg, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0.3},
        }, timeout=(4, 12), max_models=1)
    return llm._openai_style("https://api.groq.com/openai/v1/chat/completions", secret("GROQ_API_KEY"),
                             cfg["groq_llm_model"], system, user)


def _clean(out, original):
    out = (out or "").strip()
    out = re.sub(r"^```[a-zA-Z]*\n|\n?```$", "", out).strip()
    if len(out) > 1 and out[0] == out[-1] and out[0] in "\"'“”" and not (original.startswith(out[0])):
        out = out[1:-1].strip()
    # keep the selection's trailing newline, so replacing a whole line/paragraph doesn't glue lines together
    if original.endswith("\n") and not out.endswith("\n"):
        out += "\n"
    return out


def run(selection, instruction, cfg):
    """Blocking (worker thread). Returns (new_text, seconds)."""
    if not selection or not selection.strip():
        raise ValueError("Select some text first")
    if not instruction or not instruction.strip():
        raise ValueError("Didn't catch what to change")
    t0 = time.time()
    text = selection if len(selection) <= MAX_CHARS else selection[:MAX_CHARS]
    system = SYSTEM.format(hints=llm.TAMIL_HINTS)
    user = (f"<instruction>\n{instruction.strip()}\n</instruction>\n<selected_text>\n{text}\n</selected_text>"
            + llm._glossary(instruction + " " + text))
    e = cfg.get("llm_engine", "auto")
    first = e if e in ("groq", "gemini") else ("gemini" if os.environ.get("GEMINI_API_KEY") else "groq")
    try:
        out = _call(cfg, system, user, first)
    except Exception as err:
        other = "groq" if first == "gemini" else "gemini"
        if not cfg.get("auto_fallback", True) or not os.environ.get(f"{other.upper()}_API_KEY"):
            raise
        log.warning("edit: %s failed (%s); trying %s", first, err, other)
        out = _call(cfg, system, user, other)
    out = _clean(out, selection)
    if not out.strip():
        raise RuntimeError("Couldn't make that change")
    return out, time.time() - t0


def save_history(original, instruction, result):
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": "edit", "output_language": "",
                "stt": "selection", "llm": "edit", "transcript": f"[{instruction}]\n{original[:4000]}",
                "text": result, "warning": None,
            }, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("history write failed")
