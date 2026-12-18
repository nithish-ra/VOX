# VOX — voice → clean text, anywhere

Speak in English, Tamil or Tanglish → VOX transcribes, cleans up, formats, and pastes into whatever app you're in.

**Everything VOX can do:** see [CAPABILITIES.md](CAPABILITIES.md) — also in the app under *Settings → What VOX can do* (or menu → *What can VOX do?*).

**Pipeline:** mic → speech-to-text (*Auto*: Gemini for Tamil / Tanglish, Groq Whisper large-v3 for English) → cleanup & formatting (*Auto*: Gemini for Tamil / Tanglish, Groq gpt-oss-120b for English) → clipboard + auto-paste.
If one provider fails or hits its free limit, VOX retries with the other.

## Setup (once)
1. Run `setup.bat` (already done if `.venv` exists).
2. Get a free key at https://console.groq.com/keys → paste into `.env` as `GROQ_API_KEY=...`
3. (Recommended) free Gemini key at https://aistudio.google.com/apikey → `GEMINI_API_KEY=...`
4. Run `check.bat` — everything should say OK.
5. (Optional) **Tamil voice for Read aloud** (Ctrl+Alt+T). VOX reads aloud with Windows' built-in voices. English and Tanglish work out of the box (the Indian English voices *Heera* / *Ravi* sound best). To hear **Tamil script** with real Tamil pronunciation, install Windows' Tamil voice:
   1. Windows **Settings → Time & language → Language & region**.
   2. **Add a language → Tamil (India)** (skip if it's already listed).
   3. **⋯ next to Tamil (India) → Language options** → make sure **Text-to-speech / Speech** is installed.
   4. **Restart Windows**, then restart VOX.

   Check it worked: `check.bat` shows `tamil voice: OK`, and *Settings → Assist → Read aloud → Tamil voice* lists it. (Narrator "natural voices" only work inside Narrator — apps like VOX can't use them.) Without a Tamil voice, VOX still reads Tamil text, converted to English letters.

## Use
- Double-click **`VOX.bat`** (or turn on *Settings → Start with Windows*). A pill appears at the bottom of the screen and a VOX icon in the tray.
- Click into any app, then use **Ctrl+Alt+Space**:
  - **Tap** to start, **tap** again to finish, or
  - **Hold** while you speak and **let go** to finish.
- The text is pasted where your cursor is (and copied to the clipboard).
- **Keyboard shortcuts — one rule: Ctrl+Alt + the first letter of what it does** (change them in *Settings → General*):

  | Ctrl+Alt + | Does | Remember |
  |---|---|---|
  | Space | Talk / finish (tap, or hold while speaking) | **S**peak |
  | E | Summarize the selection (or the window) | **E**xplain |
  | R | Reply ideas for the selection (or the window) | **R**eply |
  | A | Snip an area, then Summarize or Reply ideas | **A**rea |
  | T | Read aloud — the selected text (copied WhatsApp chats are read as a conversation, without dates/times), or VOX's open bubble; with nothing selected it reads the main content of the window you're in. Windows' built-in voices; press again or Esc to stop. 🔊 in bubbles does the same | **T**ell me |
  | C | Change the selected text by voice — press, say *"make it shorter"* / *"translate to English"* / *"Tanglish la maathu"*, press again; Ctrl+Z undoes | **C**hange |
  | / | Ask a question — press, ask anything by voice, press again: the answer pops up in the bubble (in the language you asked in). Selected text is used as context (*"what does this error mean?"*). **🎤 Ask follow-up** (or press again while the answer is open) keeps the conversation going; Paste / Copy / 🔊. No web search — for live facts it tells you it can't check | **?** key |
  | H | Hide / show VOX | **H**ide |
  | Q | Quit VOX | **Q**uit |
  | O | Open last result | **O**pen |
  | V | Paste last result again | V = paste |
  | W | Next writing style | **W**riting |
  | L | Next output language | **L**anguage |
  | , | Settings | like Ctrl+, in apps |
  | P | Hyper mode on / off | **P**lay |
  | D | Do a trick | **D**ance |
  | **Esc** | Cancel dictation / close the bubble | only active while recording or a bubble is open |

  Why Ctrl+Alt: Ctrl+Shift combos clash with Chrome, VS Code and Office (reopen tab, close window, replace…). Shortcuts are registered with Windows, so other apps don't also react; if another program already owns a combo, VOX tells you once and marks it in Settings. The shortcut box records the physical key, so keyboard layouts where Ctrl+Alt types special letters work too.
- **Pixel pet** (default widget): click the pet to talk/finish · hover it for the style/language bubble (and a pat) · drag it anywhere · it naps when idle.
  - Customize in **Settings → Pet** or menu → **Pet**: any colour, 6 shapes (mic, cat, bunny, bear, robot, sprout), accessories, a name, **Shuffle now**, and **Auto-shuffle** (new random look every hour/day).
  - **Hyper mode** (menu → Pet, or Settings → Pet): the pet walks, runs, dances, jumps and waves all over the screen — corners, edges, anywhere — preferring empty desktop areas and avoiding title bars/scrollbars. It only rests on empty desktop, corners or edges; short trips are a quick dash, long trips a teleport (poof!), and if you start scrolling mid-trip it arrives instantly instead of stopping on your page. It picks spots away from your mouse, freezes when the pointer comes near, calms down while you scroll/type, sits still during full-screen videos, and walks home when you turn it off.
  - **Example character:** `examples/characters/loki` ships with VOX — in Character Studio click *Add an example character…* to copy it into your own characters, then *Use as my pet*. Use it as a template for the image set your own character needs.
  - **Your own characters** (Settings → Pet → *Character Studio…*, or menu → Pet → Character): create a character, drop PNG images (transparent background works best) onto any of 12 states — Idle, Listening, Talking, Thinking, Happy, Confused, Error, Sleeping, Jumping, Running, Dancing, Teleporting. Several images = an animation (drag to reorder, set fps). Talking frames follow your voice volume. States without images reuse another state's image with that state's movement and effects. One-click *Remove background* for solid backgrounds. Stored only in `characters/` on this computer.
  - **Size** (Small · Medium · Large · XL), **animation speed**, and individual **effects** (motion, particles, glow, sound waves, shadow, eyes-follow) in Settings → Pet. **Do a trick 🎉** in menu → Pet.
  - Switch back to the bar via menu → Pet → *Use pixel pet* or *Settings → General → Widget look*.
- On the classic bar: **mic** = start/stop · **Message ▾ / Tanglish ▾** = quick switch · **⋯** or right-click = menu · drag to move.
- **Writing styles:** Raw · Message · Email · Notes · Professional · **Prompt** (turns what you say into a clean prompt for ChatGPT / Claude / Gemini — it writes the prompt, it doesn't do the task).
- **Assist — no voice needed** (Settings → *Assist*):
  - **Summarize** (Ctrl+Alt+E): select text in any app (or select nothing to read the whole window) → the pet pops a comic speech bubble with the key points and to-dos.
  - **Reply ideas** (Ctrl+Alt+R): select a message or chat → 3 suggestions in the *same language as the message* (Tanglish → Tanglish). **Click one to paste it** into your app. Switch tone (casual / friendly / formal), get *More*, or **Say your idea** and VOX writes the reply around what you said.
  - **Snip & read** (Ctrl+Alt+A): drag a box around anything on screen (chats, images, error messages) — read by Gemini.
  - **Smart copy** (off by default): after you copy a long text, the pet offers to summarize it or suggest replies.
  - Privacy: VOX never watches your screen or messages — it reads only what you select, snip or copy, when you ask. Your clipboard is restored after reading a selection. Terminals are never sent Ctrl+C (it could stop a running program); VOX reads the window image instead.
- **Wellbeing reminders** (Settings → *Reminders*, or menu → *Reminders*): the pet reminds you to **drink water** (every hour; *Done 💧* counts your glasses today) and to **take a 5-minute break** (every 50 min; *Start break* runs a countdown and welcomes you back). Optional: **rest your eyes** (20-20-20) and **stretch & posture**. Snooze 10 min, pause for an hour / today, or *Take a break now*. Reminders never interrupt dictation, an open bubble or full-screen videos, and time away from the PC (5+ min) counts as a break. When VOX is hidden they arrive as a quiet Windows notification.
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
