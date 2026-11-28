"""Every keyboard shortcut VOX offers: key, label, description, default combo ('' = not assigned).

One consistent family: Ctrl+Alt + the first letter of what it does (Speak = Space).
Ctrl+Alt is almost unused by apps (Ctrl+Shift clashes with Chrome / VS Code / Office), and every combo is
registered with Windows, so a clash with another program is detected and shown in Settings.

"dictate" is stored in config["hotkey"] (tap/hold, handled by HotkeyListener).
All others live in config["shortcuts"] and are registered with Windows (GlobalShortcuts).
"""

ACTIONS = [
    ("dictate", "Talk / finish", "Ctrl+Alt+Space — tap to start and tap again to finish, or hold while you speak.",
     "<ctrl>+<alt>+<space>"),
    ("cancel", "Cancel / close", "Throw away the current recording, or close VOX's speech bubble. Only active "
     "while recording or while a bubble is open, so Esc works normally everywhere else.", "<esc>"),
    ("summarize", "Summarize", "E for Explain — summarize the text you selected (or the window).", "<ctrl>+<alt>+e"),
    ("reply", "Reply ideas", "R for Reply — suggestions for the message you selected (or the window). "
     "Click one to paste it.", "<ctrl>+<alt>+r"),
    ("snip", "Snip & read", "A for Area — drag a box around anything on screen.", "<ctrl>+<alt>+a"),
    ("speak", "Read aloud", "T for Tell me — reads the text you selected (or VOX's open bubble) aloud. "
     "Press again or Esc to stop.", "<ctrl>+<alt>+t"),
    ("edit", "Change selection by voice", "C for Change — select text, press, say what to change "
     "(\"make it shorter\", \"translate to English\"…), press again. Ctrl+Z undoes it.", "<ctrl>+<alt>+c"),
    ("ask", "Ask a question", "/ like the ? key — press, ask anything by voice, press again. Selected text is "
     "used as context (\"what does this error mean?\").", "<ctrl>+<alt>+/"),
    ("toggle_widget", "Hide / show VOX", "H for Hide — VOX keeps working (sounds + tray icon).", "<ctrl>+<alt>+h"),
    ("quit", "Quit VOX", "Q for Quit.", "<ctrl>+<alt>+q"),
    ("last_result", "Open last result", "O for Open — edit, rewrite or re-insert your last dictation.",
     "<ctrl>+<alt>+o"),
    ("paste_last", "Paste last result again", "V like paste — types your last result into the current app.",
     "<ctrl>+<alt>+v"),
    ("next_style", "Next writing style", "W for Writing style — Message → Email → Notes → Professional → "
     "Prompt → Raw.", "<ctrl>+<alt>+w"),
    ("next_language", "Next output language", "L for Language — Tanglish → English → Tamil script.",
     "<ctrl>+<alt>+l"),
    ("settings", "Open settings", "Comma, like Ctrl+, opens settings in most apps.", "<ctrl>+<alt>+,"),
    ("history", "Open history", "", ""),
    ("hyper", "Hyper mode on / off", "P for Play — the pet roams and plays, or stays put.", "<ctrl>+<alt>+p"),
    ("trick", "Do a trick", "D for Dance — the pet dances or jumps.", "<ctrl>+<alt>+d"),
]
LABEL = {k: lbl for k, lbl, _, _ in ACTIONS}
DEFAULTS = {k: d for k, _, _, d in ACTIONS if k != "dictate"}
DICTATE_DEFAULT = dict((k, d) for k, _, _, d in ACTIONS)["dictate"]
ALLOW_PLAIN = {"cancel"}          # actions that may use a single key (registered only while recording)


def get(cfg, action):
    """Current combo for an action ('' if unassigned)."""
    if action == "dictate":
        return cfg.get("hotkey", "")
    return (cfg.get("shortcuts") or {}).get(action, DEFAULTS.get(action, ""))
