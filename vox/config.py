"""Config, secrets and paths. Everything user-editable lives next to the project root."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
VOCAB_PATH = ROOT / "vocab.json"
HISTORY_PATH = ROOT / "history.jsonl"
LOG_PATH = ROOT / "vox.log"
ENV_PATH = ROOT / ".env"
LAST_WAV_PATH = ROOT / "last_recording.wav"

DEFAULTS = {
    # Toggle recording from anywhere. pynput syntax.
    "hotkey": "<ctrl>+<alt>+<space>",
    # Speech-to-text: auto (English->Groq, Tamil/Tanglish->Gemini) | groq | gemini
    "stt_engine": "auto",
    # Cleanup / formatting: auto (English->Groq, Tamil/Tanglish->Gemini) | groq | gemini | none
    "llm_engine": "auto",
    # If the chosen engine fails (quota/outage), retry once with the other provider
    "auto_fallback": True,
    # What you speak: mixed (Tanglish) | en | ta
    "input_language": "mixed",
    # What you get: tanglish (Tamil in English letters) | english | tamil (Tamil script)
    "output_language": "tanglish",
    # raw | message | email | notes | professional
    "mode": "message",
    "auto_paste": True,
    "groq_stt_model": "whisper-large-v3",
    "groq_llm_model": "openai/gpt-oss-120b",
    # lite is faster and far less often "overloaded"; full flash is the backup
    "gemini_model": "gemini-flash-lite-latest",
    # tried in order when the main Gemini model is overloaded / times out
    "gemini_backup_models": ["gemini-flash-latest"],
    # UI
    "sound_effects": True,
    "show_preview": False,          # open the result card after every dictation
    "widget_visibility": "always",  # always | recording
    "custom_instructions": "",      # your personal style rules, added to every cleanup
    "shortcuts": {},                # action -> combo overrides (see vox/shortcuts.py for actions + defaults)
    # Read aloud (Windows voices, offline): "" = Windows default voice; rate 0.5 - 2
    "speech": {"voice": "", "tamil_voice": "", "rate": 1.0},
    # Assist modes (summary / reply ideas) — only run when you trigger them; nothing is watched in the background
    "assist": {
        "reply_language": "same",       # same (as the message) | tanglish | english | tamil
        "reply_tone": "friendly",       # casual | friendly | formal
        "reply_length": "short",        # short | medium | long
        "reply_count": 3,               # 2 - 4 suggestions
        "summary_length": "short",      # line | short | detailed
        "summary_language": "same",     # same | english | tanglish | tamil
        "fallback": "window",           # nothing selected -> read the window | ask to snip
        "smart_copy": False,            # offer summary/reply when you copy a long text (off by default)
        "smart_copy_min": 280,          # characters
        "save_history": True,
        "pet_click": "dictate",         # what clicking the pet does: dictate | summary | reply
        "edit_preview": False,          # change-by-voice: show the new text first instead of replacing directly
    },
    # Wellbeing reminders (water / break / eyes / stretch) — see vox/reminders.py for the defaults
    "reminders": {},
    "water_today": {},              # {"date": "YYYY-MM-DD", "count": n} glasses you ticked off today
    "widget_style": "pet",          # pet (pixel companion) | pill (classic bar)
    "pet_name": "Vox",
    "pet_color": "#7C5CFF",         # any hex colour
    "pet_shape": "mic",             # mic | cat | bunny | bear | robot | sprout
    "pet_accessory": "none",        # none | headphones | crown | bow | shades
    "pet_shuffle": "off",           # off | hourly | daily  (new random look each period)
    "pet_hyper": False,             # roam the screen: walk, run, dance, jump, wave, teleport
    "pet_character": "",            # "" = built-in pixel pet, else a folder name in characters/
    "pet_size": "medium",           # small | medium | large | xl
    "pet_speed": 1.0,               # animation speed multiplier (0.5 - 2)
    "pet_effects": {},              # per-effect on/off overrides: motion, particles, glow, waves, shadow, gaze
    "pet_shuffle_pool": "builtin",  # builtin | mine | both  (what auto-shuffle / Shuffle now picks from)
    "widget_x": None,
    "widget_y": None,
    "pet_x": None,
    "pet_y": None,
    "config_version": 4,
}


def load_env():
    """Minimal .env loader (KEY=VALUE lines) so we don't need python-dotenv."""
    if not ENV_PATH.exists():
        return
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        saved = {}
        if CONFIG_PATH.exists():
            try:
                saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
                self.update(saved)
            except json.JSONDecodeError as e:
                print(f"config.json is invalid ({e}); using defaults")
        # migrate v1 settings
        if saved and saved.get("config_version", 1) < 2:
            if self["output_language"] == "keep":
                self["output_language"] = "tanglish"
            if self["input_language"] == "auto":
                self["input_language"] = "mixed"
            if self["stt_engine"] == "groq":
                self["stt_engine"] = "auto"
            self["config_version"] = 2
        # v3: cleanup engine "auto" (Gemini understands Tamil/Tanglish meaning far better; Groq for English)
        if saved and saved.get("config_version", 1) < 3:
            if self["llm_engine"] == "groq":
                self["llm_engine"] = "auto"
            self["config_version"] = 3
        # v4: one consistent shortcut family (Ctrl+Alt + first letter). Old Ctrl+Shift defaults move over, and
        # combos saved with layout letters (e.g. 'ḥ' from Ctrl+Alt+H on AltGr keyboards) never worked -> reset.
        if saved and saved.get("config_version", 1) < 4:
            if self["hotkey"] == "<ctrl>+<shift>+<space>":
                self["hotkey"] = "<ctrl>+<alt>+<space>"
            self["shortcuts"] = {}
            self["config_version"] = 4
        self.save()

    def save(self):
        CONFIG_PATH.write_text(json.dumps(self, indent=2, ensure_ascii=False), encoding="utf-8")

    def set(self, key, value):
        self[key] = value
        self.save()


def save_env(updates):
    """Write KEY=VALUE pairs into .env (keeping other lines) and the live environment."""
    lines = ENV_PATH.read_text(encoding="utf-8-sig").splitlines() if ENV_PATH.exists() else []
    done = set()
    for i, line in enumerate(lines):
        k = line.split("=", 1)[0].strip()
        if k in updates and not line.lstrip().startswith("#"):
            lines[i] = f"{k}={updates[k]}"
            done.add(k)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in done]
    new = "\n".join(lines) + "\n"
    for k, v in updates.items():
        os.environ[k] = v
    if ENV_PATH.exists():
        old = ENV_PATH.read_text(encoding="utf-8-sig")
        if old == new:
            return
        ENV_PATH.with_name(".env.bak").write_text(old, encoding="utf-8")   # previous keys, just in case
    ENV_PATH.write_text(new, encoding="utf-8")
    for k, v in updates.items():
        os.environ[k] = v


def secret(name):
    v = os.environ.get(name, "").strip()
    if not v:
        raise RuntimeError(f"{name} missing — add it to .env")
    return v
