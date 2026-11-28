"""Personal vocabulary: names/terms to bias recognition, plus heard->correct fixes."""
import json
import re

from .config import VOCAB_PATH

DEFAULT_VOCAB = {
    "terms": ["VOX", "WhatsApp", "LinkedIn", "Slack", "Gmail"],
    "replacements": {"vox": "VOX"},
}


class Vocab:
    def __init__(self):
        self.terms, self.replacements = [], {}
        self.load()

    def load(self):
        if not VOCAB_PATH.exists():
            VOCAB_PATH.write_text(json.dumps(DEFAULT_VOCAB, indent=2, ensure_ascii=False), encoding="utf-8")
        data = json.loads(VOCAB_PATH.read_text(encoding="utf-8-sig"))
        self.terms = data.get("terms", [])
        self.replacements = data.get("replacements", {})

    def save(self):
        VOCAB_PATH.write_text(
            json.dumps({"terms": self.terms, "replacements": self.replacements}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def add_term(self, term):
        term = term.strip()
        if term and term not in self.terms:
            self.terms.append(term)
            self.save()

    def add_replacement(self, heard, correct):
        heard, correct = heard.strip(), correct.strip()
        if heard and correct:
            self.replacements[heard] = correct
            if correct not in self.terms:
                self.terms.append(correct)
            self.save()

    def whisper_prompt(self, limit_chars=600):
        """Whisper uses the prompt as 'previous text' — listing terms biases spelling."""
        if not self.terms:
            return None
        out = "Glossary: " + ", ".join(self.terms)
        return out[:limit_chars]

    def apply(self, text):
        for heard, correct in self.replacements.items():
            text = re.sub(rf"(?<!\w){re.escape(heard)}(?!\w)", correct, text, flags=re.IGNORECASE)
        return text
