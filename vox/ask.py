"""Ask mode: ask VOX a question by voice and get a short answer in the pet's comic bubble.

Selected text (if any) is used as context ("what does this error mean?", "is this email polite?").
Answers come in the language of the question (Tanglish -> Tanglish). No web search: the model answers
from what it knows, and says so when a question needs live information.
"""
import json
import logging
import os
import re
import time

from . import llm, stt
from .config import HISTORY_PATH, secret

log = logging.getLogger("vox")
MAX_CONTEXT = 12000
MAX_TURNS = 4                      # earlier questions kept for follow-ups

SYSTEM = """You are VOX, a friendly voice assistant on the user's Windows laptop. The user asked you a question by voice; your answer appears in a small speech bubble and may be read aloud.

Rules:
- Answer in the SAME language and style as the question: English -> English; Tanglish (Tamil in English letters) -> Tanglish the way people type on WhatsApp (e.g. 'idhu oru error da, file illa nu solludhu') with NO Tamil-script characters at all, not even one word; Tamil script -> Tamil script. If the user asks for a specific language, use that.
- Be short and direct: the answer first, in 1-4 sentences. Use a few '- ' bullet points only when steps or a list really help. No headings, no tables, no markdown bold, no greetings, no "Great question".
- If <selected_text> is given, the question is most likely about it — use it. If the question is unrelated to it, just answer the question.
- Code or commands go on their own lines, plain (no ``` fences).
- You cannot browse the web. For live facts (today's news, prices, scores, weather) say briefly that you can't check live information, then give what you know and that it may be out of date. Today's date is {today}.
- If you don't know or aren't sure, say so honestly instead of guessing.
- The question is a voice transcript and may have small recognition mistakes — read it charitably.
- {hints}"""


def _call(cfg, system, user, engine):
    if engine == "gemini":
        return stt.gemini_call(cfg, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0.4},
        }, timeout=(5, 30))
    return llm._openai_style("https://api.groq.com/openai/v1/chat/completions", secret("GROQ_API_KEY"),
                             cfg["groq_llm_model"], system, user)


def _tidy(text):
    t = (text or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", t, flags=re.M)        # code fences -> plain lines
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)                             # **bold** -> bold
    t = re.sub(r"^#{1,6}\s*", "", t, flags=re.M)                       # headings -> plain lines
    t = re.sub(r"^\s*[*•]\s+", "- ", t, flags=re.M)                    # any bullet style -> '- '
    return re.sub(r"\n{3,}", "\n\n", t).strip()


_TAMIL = re.compile(r"[஀-௿]")
_TAMIL_WORD = re.compile(r"[஀-௿]+")


def _keep_tanglish(question, answer):
    """Asked in English letters but a few Tamil-script words slipped into the answer -> write them in English
    letters too. A mostly-Tamil answer (e.g. the user asked for Tamil) is left alone."""
    if _TAMIL.search(question) or not _TAMIL.search(answer) or re.search(r"tamil\s*(script|ezhuth)", question, re.I):
        return answer
    letters = sum(ch.isalpha() for ch in answer) or 1
    if len(_TAMIL.findall(answer)) / letters > 0.3:
        return answer
    from .speech import tamil_to_latin
    return _TAMIL_WORD.sub(lambda m: tamil_to_latin(m.group()), answer)


def build_user(question, context=None, turns=None):
    parts = []
    for q, a in (turns or [])[-MAX_TURNS:]:
        parts.append(f"<earlier_question>\n{q}\n</earlier_question>\n<earlier_answer>\n{a}\n</earlier_answer>")
    if context and context.strip():
        ctx = context if len(context) <= MAX_CONTEXT else context[:MAX_CONTEXT] + "\n[…cut]"
        parts.append(f"<selected_text>\n{ctx}\n</selected_text>")
    parts.append(f"<question>\n{question.strip()}\n</question>")
    return "\n".join(parts) + llm._glossary(question)


def run(question, cfg, context=None, turns=None):
    """Blocking (worker thread). Returns (answer, seconds)."""
    if not question or not question.strip():
        raise ValueError("Didn't catch the question")
    t0 = time.time()
    system = SYSTEM.format(today=time.strftime("%d %B %Y"), hints=llm.TAMIL_HINTS)
    user = build_user(question, context, turns)
    e = cfg.get("llm_engine", "auto")
    first = e if e in ("groq", "gemini") else ("gemini" if os.environ.get("GEMINI_API_KEY") else "groq")
    try:
        out = _call(cfg, system, user, first)
    except Exception as err:
        other = "groq" if first == "gemini" else "gemini"
        if not cfg.get("auto_fallback", True) or not os.environ.get(f"{other.upper()}_API_KEY"):
            raise
        log.warning("ask: %s failed (%s); trying %s", first, err, other)
        out = _call(cfg, system, user, other)
    out = _keep_tanglish(question, _tidy(out))
    if not out:
        raise RuntimeError("Couldn't come up with an answer — try asking again")
    return out, time.time() - t0


def save_history(question, answer, context=None):
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": "ask", "output_language": "",
                "stt": "voice", "llm": "ask",
                "transcript": question + (f"\n[about the selection]\n{context[:2000]}" if context else ""),
                "text": answer, "warning": None,
            }, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("history write failed")
