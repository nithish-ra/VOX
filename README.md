# VOX — voice → clean text, anywhere

Speak in English, Tamil or Tanglish → VOX transcribes, cleans up, formats, and pastes into whatever app you're in.

**Pipeline:** mic → Groq Whisper large-v3 (speech-to-text) → Groq Llama 3.3 70B (cleanup/format) → clipboard + auto-paste.
Gemini is the backup for both steps; if one provider fails or hits its free limit, VOX retries with the other.

## Setup (once)
1. Run `setup.bat` (already done if `.venv` exists).
2. Get a free key at https://console.groq.com/keys → paste into `.env` as `GROQ_API_KEY=...`
3. (Recommended) free Gemini key at https://aistudio.google.com/apikey → `GEMINI_API_KEY=...`
4. Run `check.bat` — everything should say OK.

## Use
- Double-click **`VOX.bat`** (or turn on *Settings → Start with Windows*). A pill appears at the bottom of the screen and a VOX icon in the tray.
- Click into any app, then use **Ctrl+Shift+Space**:
  - **Tap** to start, **tap** again to finish, or
  - **Hold** while you speak and **let go** to finish.
- The text is pasted where your cursor is (and copied to the clipboard).
- **Keyboard shortcuts** (change them in *Settings → General → Keyboard shortcuts*):

  | Shortcut | Does |
  |---|---|
  | Ctrl+Shift+Space | Talk / finish (tap, or hold while speaking) |
  | Esc | Cancel dictation (only active while recording) |
  | Ctrl+Shift+H | Hide / show VOX |
  | Ctrl+Shift+Q | Quit VOX |
  | *(assign your own)* | Open last result · Paste last result again · Next writing style · Next output language · Settings · History · Hyper mode · Do a trick |

  Shortcuts are registered with Windows, so other apps don't also react to them; if another program already owns a combo, VOX tells you.
- **Pixel pet** (default widget): click the pet to talk/finish · hover it for the style/language bubble (and a pat) · drag it anywhere · it naps when idle.
  - Customize in **Settings → Pet** or menu → **Pet**: any colour, 6 shapes (mic, cat, bunny, bear, robot, sprout), accessories, a name, **Shuffle now**, and **Auto-shuffle** (new random look every hour/day).
  - **Hyper mode** (menu → Pet, or Settings → Pet): the pet walks, runs, dances, jumps and waves all over the screen — corners, edges, anywhere — preferring empty desktop areas and avoiding title bars/scrollbars. It only rests on empty desktop, corners or edges; short trips are a quick dash, long trips a teleport (poof!), and if you start scrolling mid-trip it arrives instantly instead of stopping on your page. It picks spots away from your mouse, freezes when the pointer comes near, calms down while you scroll/type, sits still during full-screen videos, and walks home when you turn it off.
  - **Your own characters** (Settings → Pet → *Character Studio…*, or menu → Pet → Character): create a character, drop PNG images (transparent background works best) onto any of 12 states — Idle, Listening, Talking, Thinking, Happy, Confused, Error, Sleeping, Jumping, Running, Dancing, Teleporting. Several images = an animation (drag to reorder, set fps). Talking frames follow your voice volume. States without images reuse another state's image with that state's movement and effects. One-click *Remove background* for solid backgrounds. Stored only in `characters/` on this computer.
  - **Size** (Small · Medium · Large · XL), **animation speed**, and individual **effects** (motion, particles, glow, sound waves, shadow, eyes-follow) in Settings → Pet. **Do a trick 🎉** in menu → Pet.
  - Switch back to the bar via menu → Pet → *Use pixel pet* or *Settings → General → Widget look*.
- On the classic bar: **mic** = start/stop · **Message ▾ / Tanglish ▾** = quick switch · **⋯** or right-click = menu · drag to move.
- **Writing styles:** Raw · Message · Email · Notes · Professional · **Prompt** (turns what you say into a clean prompt for ChatGPT / Claude / Gemini — it writes the prompt, it doesn't do the task).
- After a dictation, **click the pill** to open the result card: edit, **rewrite as** another style/language, **Insert** back into your app (Ctrl+Enter).
- **History** (menu → History…) — search and copy everything you've dictated.

## Settings (menu → Settings…)
- **General** — hotkey, auto-paste, result card, sounds, widget always / only while dictating, start with Windows.
- **Writing** — default style, output language, what you speak, **personal instructions** (e.g. how to sign emails).
- **Vocabulary** — names/terms VOX should spell right, and auto-corrections (wrong → right).
- **Engines & keys** — API keys, *Test connection*, engine choice, fallback, model names.

## Test without speaking
```
.venv\Scripts\python.exe -m vox --text "um so tell ravi naan konjam late-a varuven, like 10 minutes" --mode message --lang english
```

## Files
`config.json` settings (hotkey changes need a restart) · `vocab.json` your vocabulary · `history.jsonl` everything you've dictated · `vox.log` errors.

## Roadmap
- [x] Windows desktop widget
- [ ] Tune Tamil/Tanglish prompts on real use
- [ ] Android app: floating bubble + mic keyboard, same APIs, no laptop needed
- [ ] Vocabulary sync between laptop and phone
