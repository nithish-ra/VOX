"""Assist modes: summarize, or suggest replies to, text or a screenshot the user explicitly captured.

Nothing here watches the screen: every call starts from a user action (shortcut, menu, pet click, snip).
Text can go to Groq or Gemini; screenshots need Gemini (it reads images).
"""
import base64
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field

from . import llm, stt
from .config import HISTORY_PATH, secret

log = logging.getLogger("vox")

KINDS = ("summary", "reply")
TONES = [("casual", "Casual"), ("friendly", "Friendly"), ("formal", "Formal")]
REPLY_LANGS = [("same", "Same as message"), ("tanglish", "Tanglish"), ("english", "English"), ("tamil", "Tamil script")]
SUMMARY_LANGS = [("same", "Same as text"), ("english", "English"), ("tanglish", "Tanglish"), ("tamil", "Tamil script")]
SUMMARY_LENGTHS = [("line", "One line"), ("short", "Short"), ("detailed", "Detailed")]
REPLY_LENGTHS = [("short", "Short"), ("medium", "Medium"), ("long", "Longer")]
MAX_CHARS = 12000          # long selections are trimmed (keeps it fast and inside free limits)

_LANG_RULE = {
    "tanglish": "Tanglish: Tamil words written in English letters the way people type on WhatsApp "
                "(e.g. 'naan varuven', 'seri da'), English words in normal English. NEVER Tamil script.",
    "english": "natural English",
    "tamil": "Tamil script (keep names/brands/technical words in English letters)",
}
_SAME = ("the SAME language and script as the source: Tanglish (Tamil in English letters) -> Tanglish, "
         "Tamil script -> Tamil script, English -> English, mixed -> the same mix")


@dataclass
class AssistResult:
    kind: str                                  # summary | reply
    source: str                                # selection | window | snip | copied
    title: str = ""
    summary: str = ""
    actions: list = field(default_factory=list)
    replies: list = field(default_factory=list)
    language: str = ""
    context: str = ""
    seconds: float = 0.0
    source_text: str = ""                      # for selections (kept so "Reply ideas" can reuse it)
    has_image: bool = False
    note: str = ""                             # e.g. read with Windows text recognition


def _lang_line(choice, what):
    if choice == "same" or choice not in _LANG_RULE:
        return f"Write the {what} in {_SAME}."
    return f"Write the {what} in {_LANG_RULE[choice]}."


def summary_system(cfg):
    a = cfg.get("assist", {})
    length = {
        "line": "ONE short sentence (max ~25 words).",
        "short": "2-4 short '- ' bullet points.",
        "detailed": "up to 8 '- ' bullet points covering every important point, plus details that matter.",
    }[a.get("summary_length", "short")]
    return f"""You are VOX's reading assistant. The user captured something on their screen (selected text or a screenshot) and wants to understand it fast.
Summarize it as {length}
Rules:
- If it is a chat/conversation: say who wants what, the latest message, and what the user is expected to answer or do.
- If it is an email: the ask, deadlines and decisions. If it is an error/log/code: what went wrong and the likely fix.
- Keep names, numbers, dates and amounts exact. Never invent anything that is not in the content.
- Plain text only (no markdown headings, no bold). Bullets start with '- '.
- {_lang_line(a.get("summary_language", "same"), "summary")}
- {llm.TAMIL_HINTS}
Return ONLY JSON: {{"title": "3-6 word title", "summary": "...", "actions": ["action items for the user, if any"], "language": "english|tanglish|tamil|mixed|other"}}"""


def reply_system(cfg, intent=None, tone=None):
    a = cfg.get("assist", {})
    n = int(a.get("reply_count", 3))
    tone = tone or a.get("reply_tone", "friendly")
    length = {"short": "1 short line each (like a quick text)", "medium": "1-3 sentences each",
              "long": "a short paragraph each"}[a.get("reply_length", "short")]
    variety = ("Make them genuinely different options (e.g. agree / postpone or decline politely / ask a "
               "follow-up question) where that makes sense.")
    if intent:
        variety = (f"The user told you what they want to say: \"{intent}\". Every suggestion must express exactly "
                   f"that intent — vary only the wording.")
    custom = (cfg.get("custom_instructions") or "").strip()
    return f"""You are VOX, helping the user reply to a message they captured from their screen (selected text or a screenshot of a chat, email or post).
Write {n} reply suggestions the USER could send, answering the latest message(s) from the other person. If it is a screenshot of a chat, messages on the right side are usually the user's own.
- Tone: {tone}. Length: {length}.
- {variety}
- Sound like a real person, not a bot. Keep names. Use emojis only if the conversation does.
- Never promise facts, times, prices or commitments that the user did not state — keep such details open or generic.
- {_lang_line(a.get("reply_language", "same"), "replies")}
- {llm.TAMIL_HINTS}
{"- The user's personal style notes: " + custom if custom else ""}
Return ONLY JSON: {{"context": "one short line: what you are replying to", "replies": ["...", "..."], "language": "english|tanglish|tamil|mixed|other"}}"""


# ---------- model calls ----------
def _engine(cfg, has_image):
    """Gemini reads images and understands Tamil/Tanglish best; Groq is the fallback for text."""
    if has_image:
        return "gemini"
    e = cfg.get("llm_engine", "auto")
    if e in ("groq", "gemini"):
        return e
    return "gemini" if os.environ.get("GEMINI_API_KEY") else "groq"


def _call(cfg, system, text=None, image=None, engine="gemini"):
    if engine == "gemini":
        parts = []
        if image:
            parts.append({"inline_data": {"mime_type": "image/png", "data": base64.b64encode(image).decode()}})
            parts.append({"text": "Here is the screenshot the user captured."})
        if text:
            parts.append({"text": f"<content>\n{text}\n</content>" + llm._glossary(text)})
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0.5, "responseMimeType": "application/json"},
        }
        if image:   # screenshots can only be read by Gemini: allow its backup model and more time
            return stt.gemini_call(cfg, body, timeout=(5, 30))
        # text: one quick Gemini try, then Groq answers instead (see run())
        return stt.gemini_call(cfg, body, timeout=(4, 10), max_models=1)
    return llm._openai_style("https://api.groq.com/openai/v1/chat/completions", secret("GROQ_API_KEY"),
                             cfg["groq_llm_model"], system,
                             f"<content>\n{text}\n</content>" + llm._glossary(text or ""))


def _parse(raw):
    data = _parse_any(raw)
    if isinstance(data, list):            # some models answer with just the list of replies
        return {"replies": data, "summary": "\n".join(f"- {x}" for x in data)}
    if isinstance(data, str):
        return {"summary": data, "replies": [data]}
    return data if isinstance(data, dict) else {}


def _parse_any(raw):
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return {"summary": raw, "replies": [line.strip("-• ").strip() for line in raw.splitlines() if line.strip()]}


def run(kind, cfg, text=None, image=None, source="selection", intent=None, tone=None):
    """Blocking (call from a worker thread). text: captured text; image: PNG bytes of a screenshot."""
    if not text and not image:
        raise ValueError("Nothing to read")
    t0 = time.time()
    if text and len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n[...trimmed]"
    system = summary_system(cfg) if kind == "summary" else reply_system(cfg, intent, tone)
    note = ""
    raw = None
    if image:
        # Screenshots: Gemini reads the image. If Gemini is unreachable (or there's no Gemini key), Windows'
        # built-in text recognition reads it on this PC and the text is summarized instead.
        err = None
        if os.environ.get("GEMINI_API_KEY"):
            try:
                raw = _call(cfg, system, None, image, "gemini")
            except Exception as e:
                err = e
                log.warning("assist: Gemini couldn't read the screenshot (%s); using Windows text recognition", e)
        if raw is None:
            from . import ocr
            found = ocr.read_text(image)
            if len(found) < 20:
                if err:
                    raise err
                raise RuntimeError("Couldn't read any text there — add a Gemini key for images without text")
            text, image, note = found[:MAX_CHARS], None, "read with Windows text recognition"
    if raw is None:
        engine = _engine(cfg, False)
        try:
            raw = _call(cfg, system, text, None, engine)
        except Exception as e:
            other = "groq" if engine == "gemini" else "gemini"
            if not cfg.get("auto_fallback", True) or not os.environ.get(f"{other.upper()}_API_KEY"):
                raise
            log.warning("assist %s failed (%s); trying %s", engine, e, other)
            raw = _call(cfg, system, text, None, other)
    data = _parse(raw)
    replies = [str(r).strip() for r in (data.get("replies") or []) if str(r).strip()]
    res = AssistResult(
        kind=kind, source=source, title=str(data.get("title") or ("Reply ideas" if kind == "reply" else "Summary")),
        summary=str(data.get("summary") or "").strip(), actions=[str(a) for a in data.get("actions") or [] if a],
        replies=replies[: int(cfg.get("assist", {}).get("reply_count", 3)) + 1], language=str(data.get("language", "")),
        context=str(data.get("context") or ""), seconds=time.time() - t0, source_text=text or "",
        has_image=bool(image), note=note)
    if kind == "summary" and not res.summary:
        raise RuntimeError("Couldn't make a summary from that")
    if kind == "reply" and not res.replies:
        raise RuntimeError("Couldn't come up with replies for that")
    if cfg.get("assist", {}).get("save_history", True):
        _save(res)
    return res


# ---------- read the window aloud (Ctrl+Alt+T with nothing selected) ----------
READ_SCRIPT = """You prepare what VOX will READ ALOUD from the window the user is looking at ({what}).
Output ONLY the words to speak — plain text, no markdown, no quotes, no notes.
- Find the MAIN content and read it naturally, in its original wording and language (Tanglish stays Tanglish, Tamil script stays Tamil script). Do not summarize or rephrase.
- Chat (WhatsApp, Telegram…): the visible messages in order as "Name says: message" (messages on the right side are the user's own: "You said: message"). Group a sender's consecutive messages. Skip times, dates, ticks, "typing…", "Today/Yesterday".
- Email: "From <sender>. Subject: <subject>." then the body (skip signatures' legal footers).
- Article / web page / document: the title, then the text.
- Error or dialog: the message and what it asks.
- Skip menus, buttons, tabs, sidebars, navigation, search boxes, ads, cookie banners, URLs (say "a link"), and long numbers/IDs.
- Keep it under about {words} words: if there's more, read the first part and end with "…and there's more."
- If there is nothing worth reading, output exactly: There's nothing to read in this window."""


_TRAIL_TICKS = re.compile(r"[\s✓✔]+$")


def _tidy_script(text):
    """Remove read-ticks at line ends. (Times are NOT stripped by rule — 'train at 10:45' is a real message.)"""
    return "\n".join(_TRAIL_TICKS.sub("", ln) for ln in (text or "").splitlines()).strip()


def read_script(cfg, image, words=400):
    """Screenshot (PNG bytes) -> text to read aloud. Blocking. Returns (text, note)."""
    text, note = _read_script(cfg, image, words)
    return _tidy_script(stt.strip_thinking(text)), note


def _read_script(cfg, image, words):
    note = ""
    if os.environ.get("GEMINI_API_KEY"):
        try:
            out = stt.gemini_call(cfg, {
                "systemInstruction": {"parts": [{"text": READ_SCRIPT.format(what="a screenshot", words=words)}]},
                "contents": [{"role": "user", "parts": [
                    {"inline_data": {"mime_type": "image/png", "data": base64.b64encode(image).decode()}},
                    {"text": "Here is the window. Write what to read aloud."}]}],
                "generationConfig": {"temperature": 0.2},
            }, timeout=(5, 30))
            if out.strip():
                return out.strip(), note
        except Exception as e:
            log.warning("read window: Gemini couldn't read the screenshot (%s); using Windows text recognition", e)
    from . import ocr
    found = ocr.read_text(image)
    if len(found) < 20:
        raise RuntimeError("Couldn't read any text in this window")
    note = "read with Windows text recognition"
    system = READ_SCRIPT.format(what="its text was extracted by OCR, so it includes menus and buttons", words=words) + (
        "\n- OCR note: in chats, each message line usually ENDS with its own timestamp (e.g. '… 5:41 pm' or "
        "'… 17:41'), sometimes followed by ticks — drop those timestamps, but keep times that are part of what "
        "someone wrote (e.g. 'train at 10:45').")
    user = f"<window_text>\n{found[:MAX_CHARS]}\n</window_text>"
    # this path runs when Gemini couldn't be reached, so ask Groq first (plain text, not JSON)
    if os.environ.get("GROQ_API_KEY"):
        try:
            return stt.strip_thinking(llm._openai_style("https://api.groq.com/openai/v1/chat/completions",
                                                        secret("GROQ_API_KEY"), cfg["groq_llm_model"], system, user)), note
        except Exception as e:
            log.warning("read window: Groq failed too (%s)", e)
    out = stt.gemini_call(cfg, {"systemInstruction": {"parts": [{"text": system}]},
                                "contents": [{"role": "user", "parts": [{"text": user}]}],
                                "generationConfig": {"temperature": 0.2}}, timeout=(4, 15), max_models=1)
    return out.strip(), note


def _save(res):
    body = res.summary if res.kind == "summary" else "\n".join(f"- {r}" for r in res.replies)
    if res.actions:
        body += "\n\nTo do:\n" + "\n".join(f"- {a}" for a in res.actions)
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": res.kind, "output_language": res.language,
                "stt": res.source, "llm": "assist",
                "transcript": res.source_text[:4000] if res.source_text else f"[{res.source} screenshot]",
                "text": body, "warning": None,
            }, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("history write failed")
