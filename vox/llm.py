"""Turn a raw transcript into a clean, formatted draft."""
import re

import requests

from .config import secret
from .stt import gemini_call, strip_thinking

MODES = {
    "raw": "Lightly cleaned dictation: remove filler words and false starts, fix punctuation and obvious grammar. Keep the wording otherwise.",
    "message": "A casual chat message (WhatsApp/Slack). Short, natural, friendly. No greeting or sign-off unless spoken. No markdown.",
    "email": "A complete, well-structured email: greeting, clear paragraphs, polite sign-off. Put 'Subject: ...' on the first line. Plain text, no markdown.",
    "notes": "Structured notes: a short title line, then concise bullet points ('- '). Group related points. Capture action items.",
    "professional": "A polished professional message (LinkedIn/work chat). Confident, concise, courteous. No markdown.",
    "prompt": "A clear, effective prompt the user will paste into an AI assistant (ChatGPT, Claude, Gemini, Groq...).",
}

PROMPT_RULES = """- The speaker is describing what they want an AI assistant to do. Turn it into the prompt they would send. Do NOT do the task, answer the question, or write the deliverable yourself — only write the prompt.
- Address the AI directly in the imperative ("Write...", "Explain...", "Help me...", "Act as...").
- Make it specific and complete using only what the speaker said: the goal, the context they gave, constraints and requirements, and the desired output (format, length, tone, audience) if mentioned or clearly implied.
- Short, simple requests -> a short prompt (1-3 sentences). Requests with several details -> labelled sections ("Goal:", "Context:", "Requirements:", "Output:"), EACH section starting on its own new line, with requirements as '- ' bullets on separate lines. Use only the sections that have content.
- Every sentence and bullet must come from something the speaker actually said. Do not add context, assumptions, libraries, tools or constraints they did not mention (no "use standard libraries", no "the script will run locally"). If something essential is clearly missing, add a short placeholder in [square brackets].
- Fix recognition errors and drop fillers; keep names, numbers and technical terms exact.
- """ + "{tamil_hints}" + """
- {lang}
- Output ONLY the prompt. No preamble, no quotes, no explanations."""


TAMIL_HINTS = ("Watch Tamil negations closely — they flip the meaning: 'venum'/'vennum' = want/need, "
               "'venam'/'vendam'/'vendaam' = do NOT want; 'irukku' = there is, 'illa'/'illai' = there isn't / no; "
               "'pannu' = do, 'pannadha'/'pannatha' = don't do; 'kulla' = within; 'mattum' = only.")


# Small models often read "venam" (don't want) as "venum" (want). Spell out the meaning of words we spot.
GLOSS = [
    (r"\bv(?:e|ae)nd?aa?m\b|\bvendaam\b|வேண்டாம்|வேணாம்", "venam/vendam = do NOT want / no need"),
    (r"\bv(?:e|ae)nn?um\b|\bvendum\b|வேண்டும்|வேணும்", "venum/vendum = want / need"),
    (r"\bpann?ath?a\b|\bpannaadha\b|பண்ணாத", "pannadha = don't do"),
    (r"\billa(?:i|y)?\b|இல்ல", "illa = no / there isn't"),
    (r"\bmudiyaa?dhu\b|\bmudiyathu\b|முடியாது", "mudiyadhu = can't / not possible"),
    (r"\bkoodadhu\b|\bkoodathu\b|கூடாது", "koodadhu = must not"),
    (r"\bnaa?lai(?:ki|kku|ku)?\b|நாளைக்கு|நாளை", "naalaiki = tomorrow"),
    (r"\binn?ik(?:ki|ku)\b|\bindru\b|இன்னைக்கு|இன்று", "inniki = today"),
    (r"\bneth(?:u|thu)\b|நேத்து|நேற்று", "nethu = yesterday"),
]


def _glossary(transcript):
    hits = [g for pat, g in GLOSS if re.search(pat, transcript, re.IGNORECASE)]
    return ("\n<glossary>\n" + "\n".join(hits) + "\n</glossary>") if hits else ""


def _prompt_lang(cfg):
    if cfg["output_language"] == "tamil":
        return LANGS["tamil"]
    return "Write the prompt in clear English (AI assistants work best with it), translating any Tamil/Tanglish."

LANGS = {
    "tanglish": ("Write in Tanglish exactly the way Tamil people type on WhatsApp: Tamil words in English/Latin "
                 "letters (e.g. 'naan varuven', 'treat kudukkanum', 'enna da'), English words in normal English. "
                 "NEVER use Tamil script. Keep the speaker's own Tamil/English mix — do not translate the Tamil "
                 "parts into English. If the speaker spoke only English, write English."),
    "english": "Write the output in natural English, translating any Tamil.",
    "tamil": ("Write the output in Tamil script. Keep brand names, names and technical terms that Tamil "
              "speakers normally write in English (Amazon, college, LeetCode) in English letters."),
}


def build_system(cfg, vocab):
    if cfg["mode"] == "prompt":
        s = ("You are VOX, a prompt-writing assistant. The user spoke the text inside <transcript>; it came from "
             "speech recognition and may contain errors (English words can appear phonetically in Tamil script, "
             "Tamil words in odd romanizations).\nRewrite it as: " + MODES["prompt"] + "\n\nRules:\n"
             + PROMPT_RULES.format(lang=_prompt_lang(cfg), tamil_hints=TAMIL_HINTS))
        if vocab.terms:
            s += "\n- Spell these names/terms exactly like this: " + ", ".join(vocab.terms)
        extra = (cfg.get("custom_instructions") or "").strip()
        if extra:
            s += f"\n\nThe user's personal preferences (follow them where they apply to prompts):\n{extra}"
        return s
    s = f"""You are VOX, a dictation-cleanup engine. The user spoke the text inside <transcript>; it came from speech recognition and may contain errors.
Rewrite it as: {MODES.get(cfg['mode'], MODES['message'])}

Rules:
- Remove fillers and hesitations (um, uh, like, you know, basically, actually, "apdina", "vandhu", "enna na", "matlab").
- If the speaker corrects themselves ("no wait", "sorry, I mean", "illa illa"), keep only the corrected version.
- The transcript may be imperfect: English words can appear spelled phonetically in Tamil script (e.g. 'காலெஜ்' = college, 'அமைஜோன்' = Amazon, 'கங்கராட்ஸ்' = congrats, 'செலெக்ட்' = select) or Tamil words in odd romanizations. First work out what the speaker actually said, then rewrite.
- Fix grammar, punctuation and obvious recognition mistakes, using context.
- {TAMIL_HINTS}
- In casual modes keep the speaker's tone and friendly words like 'da', 'machi', 'bro', 'pa'.
- Keep the speaker's meaning, facts, names, numbers and intent. Never invent details.
- If the transcript is itself a request to draft something (e.g. "write an email to Ravi saying I'll be late"), produce that draft.
- Never answer questions in the transcript or chat with the user — you only produce the text they want to send.
- {LANGS.get(cfg['output_language'], LANGS['tanglish'])}
- Output ONLY the final text. No preamble, no quotes, no explanations."""
    if vocab.terms:
        s += "\n- Spell these names/terms exactly like this: " + ", ".join(vocab.terms)
    extra = (cfg.get("custom_instructions") or "").strip()
    if extra:
        s += f"\n\nThe user's personal style preferences (follow them unless they conflict with the rules above):\n{extra}"
    return s


def pick(cfg):
    """Resolve 'auto': Groq is fastest for English; Gemini gets Tamil/Tanglish meaning (negations, days) right."""
    e = cfg["llm_engine"]
    if e == "auto":
        return "groq" if cfg["input_language"] == "en" else "gemini"
    return e


def clean(transcript, cfg, vocab):
    engine = pick(cfg)
    if engine == "none" or not transcript.strip():
        return transcript
    system = build_system(cfg, vocab)
    user = f"<transcript>\n{transcript}\n</transcript>" + _glossary(transcript)
    if engine == "groq":
        return _openai_style(
            "https://api.groq.com/openai/v1/chat/completions", secret("GROQ_API_KEY"), cfg["groq_llm_model"], system, user
        )
    if engine == "gemini":
        return gemini_call(cfg, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0.2},
        })
    raise ValueError(f"unknown llm_engine {engine!r}")


def _openai_style(url, key, model, system, user):
    body = {"model": model, "temperature": 0.2,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"  # cleanup doesn't need deep thinking; keeps it fast
    r = requests.post(url, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"LLM {r.status_code}: {r.text[:200]}")
    text = r.json()["choices"][0]["message"]["content"] or ""
    return strip_thinking(text)              # also catches stray tags like "</thought>"
