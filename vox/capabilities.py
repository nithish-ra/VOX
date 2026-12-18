"""Everything VOX can do — ONE list, used by Settings → "What VOX can do" and by CAPABILITIES.md.

Each item: (name, shortcut action or None, how to use it, what it does).
The shortcut action is a key from shortcuts.ACTIONS; the app shows the user's current combo for it.
When you add a feature, add it here, then run:  python -m vox --capabilities   (rewrites CAPABILITIES.md)
"""
from . import hotkey
from . import shortcuts as sc

SECTIONS = [
    ("🎤", "Talk — voice to clean text, in any app", [
        ("Dictate anywhere", "dictate", "Tap to start and tap again to finish — or hold while you speak and let go.",
         "Speak in English, Tamil or Tanglish; VOX writes it up cleanly and pastes it where your cursor is "
         "(it's also copied to the clipboard)."),
        ("Click the pet to talk", None, "Click the pet once to start, again to finish.",
         "Same as the talk shortcut. You can change what a click does in Settings → Assist."),
        ("Cancel", "cancel", "While recording.", "Throws the recording away. Esc only does this while VOX is busy, "
         "so it works normally everywhere else."),
        ("Output language", "next_language", "Settings → Writing, the pet's language chip, or the shortcut.",
         "Tanglish (Tamil in English letters), English, or Tamil script — whatever you spoke."),
        ("Writing styles", "next_style", "Settings → Writing, the pet's style chip, or the shortcut.",
         "Raw · Message · Email · Notes · Professional · Prompt (turns what you say into a clean prompt for "
         "ChatGPT / Claude / Gemini)."),
        ("What you speak", None, "Settings → Writing → I speak.",
         "Tanglish / mixed, English only, or pure Tamil — picks the best speech engine for it."),
        ("Personal instructions", None, "Settings → Writing.",
         "Your own rules added to every cleanup, e.g. how to sign your emails."),
        ("Vocabulary & auto-corrections", None, "Settings → Vocabulary.",
         "Names and terms VOX should spell right, and fixes for words it keeps getting wrong."),
        ("Result card", "last_result", "Click the pet after a dictation, or the shortcut.",
         "Edit the text, rewrite it as another style or language, and Insert it back into your app (Ctrl+Enter)."),
        ("Paste the last result again", "paste_last", "Press the shortcut in any app.",
         "Types your last dictation again."),
        ("History", "history", "Menu → History…", "Search and copy everything you've dictated, asked or changed."),
    ]),
    ("💬", "Ask & change by voice", [
        ("Ask a question", "ask", "Press, ask anything by voice, press again.",
         "The answer pops up in the pet's bubble, in the language you asked in. Selected text is used as context "
         "(\"what does this error mean?\"). Paste, Copy or 🔊 the answer. No web search — for live facts it says so."),
        ("Ask a follow-up", "ask", "Press again while the answer is open, or click 🎤 Ask follow-up.",
         "Keeps the conversation going about the same thing."),
        ("Change selected text by voice", "edit", "Select text, press, say what to change, press again.",
         "\"make it shorter\", \"more formal\", \"translate to English\", \"Tanglish la maathu\" — replaced in place; "
         "Ctrl+Z in your app undoes it. Optional preview first (Settings → Assist)."),
    ]),
    ("🧠", "Understand what's on your screen", [
        ("Summarize", "summarize", "Select text (or nothing, to read the whole window) and press.",
         "Key points and to-dos in a comic bubble from the pet."),
        ("Reply ideas", "reply", "Select a message or chat (or nothing, for the window) and press.",
         "Suggestions in the same language as the message (Tanglish → Tanglish). Click one to paste it; switch "
         "tone (casual / friendly / formal), get More, or 🎤 Say your idea and VOX writes the reply around it."),
        ("Snip & read", "snip", "Drag a box around anything on screen.",
         "Read images, chats, error messages — then Summarize or Reply ideas."),
        ("Smart copy", None, "Settings → Assist (off by default).",
         "After you copy a long text, the pet offers to summarize it or suggest replies."),
        ("Works without a selection", None, "Just press a shortcut with nothing selected.",
         "VOX reads the window you're in (or lets you snip — your choice in Settings → Assist)."),
    ]),
    ("🔊", "Read aloud", [
        ("Read the selection aloud", "speak", "Select text and press; press again or Esc to stop.",
         "Windows' built-in voices, offline. The pet's mouth moves with the speech."),
        ("Chats read as a conversation", "speak", "Select copied WhatsApp messages and press.",
         "\"Siddharth says … You said …\" — without dates and times."),
        ("Read the window", "speak", "Press with nothing selected.",
         "VOX picks the main content of the window (the chat, the article) and reads just that."),
        ("Read a bubble", None, "Click 🔊 in any VOX bubble.", "Reads that summary, reply or answer aloud."),
        ("Tamil voice", None, "Settings → Assist → Read aloud.",
         "Tamil script is read with a real Tamil voice when Windows has one installed (see README, Setup step 5)."),
        ("Voice and speed", None, "Settings → Assist → Read aloud.", "Pick the voice and 0.75× – 1.5× speed; ▶ Test voice."),
    ]),
    ("💧", "Wellbeing reminders", [
        ("Drink water", None, "Settings → Reminders (on by default, every hour).",
         "The pet reminds you to drink water; tap “Done 💧” to count glasses for today."),
        ("Take a 5-minute break", None, "Settings → Reminders (on by default, every 50 minutes).",
         "Start break → a gentle countdown, then a welcome-back. Time you were away from the PC counts as a break."),
        ("Rest your eyes (20-20-20)", None, "Settings → Reminders (off by default).",
         "Every 20 minutes: look at something 20 feet away for 20 seconds — with a 20-second countdown."),
        ("Stretch & posture", None, "Settings → Reminders (off by default).",
         "A one-minute stretch and a posture check."),
        ("Pause or take a break now", None, "Menu → Reminders.",
         "Pause for an hour or until tomorrow, or start a break any time. Reminders never interrupt dictation, "
         "an open bubble, or full-screen videos and slideshows."),
    ]),
    ("🐾", "Your pixel pet", [
        ("Hover, drag, nap", None, "Hover the pet, drag it anywhere.",
         "Hover shows the style / language chips (and gets a pat); it naps when idle and its eyes follow you."),
        ("Looks", None, "Settings → Pet, or menu → Pet.",
         "Any colour, 6 shapes (mic, cat, bunny, bear, robot, sprout), accessories and a name."),
        ("Shuffle", None, "Menu → Pet → Shuffle now / Auto-shuffle.", "A new random look now, every hour or every day."),
        ("Size, speed & effects", None, "Settings → Pet.",
         "Small → XL, animation speed, and each effect (motion, particles, glow, sound waves, shadow, eyes)."),
        ("Hyper mode", "hyper", "Menu → Pet, Settings → Pet, or the shortcut.",
         "The pet walks, runs, dances and teleports around empty parts of the screen — away from your mouse, calm "
         "while you type or scroll, still during full-screen videos."),
        ("Do a trick", "trick", "Menu → Pet, or the shortcut.", "A dance or a jump."),
        ("Your own characters", None, "Settings → Pet → Character Studio…",
         "Make your own character from PNG images for 12 states (idle, listening, talking, thinking…), with "
         "animations and one-click background removal. A LOKI example is included."),
        ("Classic bar", None, "Menu → Pet → Use pixel pet (off).", "Prefer a small bar instead of the pet."),
    ]),
    ("⚙️", "Control, privacy & setup", [
        ("Keyboard shortcuts", "settings", "Settings → General.",
         "One rule: Ctrl+Alt + the first letter. Change any of them; VOX tells you if another app already owns one."),
        ("Hide / show VOX", "toggle_widget", "Press the shortcut, or menu → Hide VOX.",
         "VOX keeps working while hidden (sounds + tray icon)."),
        ("Show only while dictating", None, "Menu, or Settings → General.", "The pet appears only when you talk."),
        ("Start with Windows", None, "Settings → General.", "VOX is ready as soon as you log in."),
        ("Quit", "quit", "Press the shortcut, or menu → Quit VOX.", "Closes VOX."),
        ("Engines & keys", None, "Settings → Engines & keys.",
         "Free Groq and Gemini keys, Test connection, engine choice; if one fails, VOX retries with the other."),
        ("Privacy", None, "Always on.",
         "VOX never watches your screen or messages — only what you select, snip or copy, when you ask. Your "
         "clipboard is restored; terminals are never sent Ctrl+C. Keys and history stay on this laptop."),
        ("Health check", None, "Run check.bat.", "Tests your keys, microphone and read-aloud voices."),
    ]),
]


def shortcut_text(cfg, action):
    """The combo to show for an action ('' if none / unassigned)."""
    if not action:
        return ""
    cfg = cfg or {}
    if action == "dictate" and "hotkey" not in cfg:
        return hotkey.display(sc.DICTATE_DEFAULT)
    return hotkey.display(sc.get(cfg, action))


def items():
    for _emoji, title, rows in SECTIONS:
        for row in rows:
            yield title, row


def to_markdown():
    """CAPABILITIES.md, with the default shortcuts."""
    out = ["# What VOX can do", "",
           "Everything VOX can do, in one place. The same list is in the app: **Settings → What VOX can do** "
           "(there it shows *your* shortcuts).", "",
           "_This file is generated from `vox/capabilities.py` — edit that file, then run "
           "`python -m vox --capabilities`._", ""]
    for emoji, title, rows in SECTIONS:
        out += [f"## {emoji} {title}", "", "| What | Shortcut | How | What it does |", "|---|---|---|---|"]
        for name, action, how, what in rows:
            keys = shortcut_text({}, action)
            out.append(f"| **{name}** | {'`' + keys + '`' if keys else ''} | {how} | {what} |")
        out.append("")
    return "\n".join(out)
