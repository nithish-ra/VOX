"""Every keyboard shortcut VOX offers: key, label, description, default combo ('' = not assigned).

"dictate" is stored in config["hotkey"] (tap/hold, handled by HotkeyListener).
All others live in config["shortcuts"] and are registered with Windows (GlobalShortcuts).
"""

ACTIONS = [
    ("dictate", "Talk / finish", "Tap to start and tap again to finish — or hold while you speak.",
     "<ctrl>+<shift>+<space>"),
    ("cancel", "Cancel dictation", "Throw away the current recording. Only active while recording, "
     "so the key works normally everywhere else.", "<esc>"),
    ("toggle_widget", "Hide / show VOX", "Hide the floating pet/bar; press again to bring it back. "
     "VOX keeps working (sounds + tray icon).", "<ctrl>+<shift>+h"),
    ("quit", "Quit VOX", "Close VOX completely.", "<ctrl>+<shift>+q"),
    ("last_result", "Open last result", "Edit, rewrite or re-insert your last dictation.", ""),
    ("paste_last", "Paste last result again", "Types your last result into the current app.", ""),
    ("next_style", "Next writing style", "Message → Email → Notes → Professional → Prompt → Raw.", ""),
    ("next_language", "Next output language", "Tanglish → English → Tamil script.", ""),
    ("settings", "Open settings", "", ""),
    ("history", "Open history", "", ""),
    ("hyper", "Hyper mode on / off", "Let the pet roam and play, or stay put.", ""),
    ("trick", "Do a trick", "The pet dances or jumps.", ""),
]
LABEL = {k: lbl for k, lbl, _, _ in ACTIONS}
DEFAULTS = {k: d for k, _, _, d in ACTIONS if k != "dictate"}
ALLOW_PLAIN = {"cancel"}          # actions that may use a single key (registered only while recording)


def get(cfg, action):
    """Current combo for an action ('' if unassigned)."""
    if action == "dictate":
        return cfg.get("hotkey", "")
    return (cfg.get("shortcuts") or {}).get(action, DEFAULTS.get(action, ""))
