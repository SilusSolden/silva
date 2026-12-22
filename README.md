<<<<<<< HEAD
# Silva

Silva is a voice assistant that runs on your own Windows PC. She listens, talks back, and can:

- see through your webcam,
- learn what things are,
- build small programs for you,
- design parts and robot bodies,
- research topics online and write you a report,
- keep a step-by-step journal of every task,
- repair herself when something in her code breaks.

Her hearing works offline and her voice runs on your PC. She uses as little of the computer as she can, so games and everything else come first.

> **Silva is still experimental.** Some features are new and still being worked on, and you may run into bugs, odd answers or things that don't work yet.
> If you find a bug, have an idea, or want to ask something, please email the owner at **SilusSolden@gmail.com**.
> Say what you did, what you expected, and what happened. If you can, attach the files `last_crash.txt` or `silva.log` from `%USERPROFILE%\.silva\logs\`.

---

## Contents

1. [What you need](#what-you-need)
2. [Installing](#installing)
3. [Starting Silva](#starting-silva)
4. [Stream Deck (optional)](#stream-deck-optional)
5. [What she can do](#what-she-can-do)
6. [Staying safe and light](#staying-safe-and-light)
7. [Settings](#settings)
8. [Troubleshooting](#troubleshooting)
9. [Updating GitHub (owner and admins)](#updating-github-owner-and-admins)
10. [Contact](#contact)

---

## What you need

| | Needed | Notes |
|---|---|---|
| Windows | 10 or 11, 64-bit | Silva is built and tested on Windows. |
| Python | **3.12** (3.11 also works) | Not 3.13 yet: the hand and face tracking library (MediaPipe) doesn't support it. Tick **"Add python.exe to PATH"** when you install it. |
| Microphone | Yes | Any USB or headset mic. A dedicated mic, like a Fifine on a BEACN, works best. |
| Speakers or headset | Yes | |
| Webcam | Optional | Only for her eyes (seeing you, what you hold, hand modes, holograms). |
| Memory (RAM) | 16 GB or more | 32 GB is comfortable. |
| Graphics card | Optional | Not needed. By default she leaves the graphics card alone for your games. |
| Disk space | About 10 GB | For her voice, hearing and AI models. |
| Internet | For setup | After setup, hearing, voice, coding help and making programs all work offline. Research, Wikipedia and the weather need internet. |
| [Ollama](https://ollama.com/download) | Optional | Needed for coding help, making programs, harder math and the picture model. |
| [Git](https://git-scm.com/download/win) | Optional | Only for downloading with `git clone`, and for the owner's "update your GitHub" command. |
| Elgato Stream Deck | Optional | See [Stream Deck](#stream-deck-optional). |

## Installing

1. **Get Silva.** Click **Code → Download ZIP** on this page and unzip it, or run:
   ```
   git clone https://github.com/SilusSolden/silva.git
   ```
2. **Install what she needs.** Open a terminal in the `silva` folder (in File Explorer, click the address bar, type `cmd` and press Enter), then run:
   ```
   python -m pip install -r requirements.txt
   ```
   This takes a while the first time. Some of the packages are large.
3. **Her voice (Kokoro).** Download `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the [kokoro-onnx releases page](https://github.com/thewh1teagle/kokoro-onnx/releases). Put both in:
   ```
   %USERPROFILE%\.silva\models\kokoro\
   ```
   Create the folder if it isn't there. Without these files she uses a different voice.
4. **Offline hearing and coding help (recommended).** Install [Ollama](https://ollama.com/download), then double-click **`setup-offline.bat`**. It installs offline speech recognition (Whisper) and downloads her small coding model. This is the only time it needs the internet.
5. **Her eyes (optional).** You don't need to do anything. The first time you say **"turn on your eyes"**, she downloads the small models her eyes need. For a bigger vision brain that recognises thousands of everyday things, say **"install your bigger vision brain"**.
6. **Text messages and email (optional).** Copy `owner_secrets.example.json` to `owner_secrets.json` and fill in your own details. That file is never sent to GitHub.

## Starting Silva

- **`Silva.pyw`**: double-click to start her with only her screen showing (no black window). Double-click it again to bring her screen forward.
- **`run.bat`**: starts her with the console window, which is handy for seeing what she's doing.
- **`run-typed.bat`**: starts her in typed mode, with no microphone.

The first time she starts, she creates her settings in `%USERPROFILE%\.silva\config.json`. You can look at `config.example.json` to see what can be changed.

**Things to try first:**
- "What can you do?" or "What are all your features?"
- "What's the weather?"
- "Turn on your eyes", then "Open the mirror"
- "Make me a program that reminds me to drink water"
- "Search the internet for solar panels"
- "Go to sleep" and "Wake up, Silva"

## Stream Deck (optional)

Silva works with an Elgato Stream Deck. It was tested on a Stream Deck XL.

1. **A button that starts Silva.** In the Stream Deck app, drag **System → Open** onto a key and choose `silva-stream-deck.bat`, or `silva-stream-deck.vbs` so no window flashes up. Pressing it starts Silva, or brings her window forward if she's already running.
2. **Buttons that run her commands.** Tell her which page and slot, and what the button should do:
   - "Stream deck page 1 slot 3 to open the mirror"
   - "Set stream deck page 1 slot 5 to the weather" (a weather tile that updates itself)
   - "Stream deck page 1 slot 4": she opens a box where you can type the command
   - "List my stream deck", to hear what each button does
   - "Press stream deck page 1 slot 3"

   Pages and slots go from 1 to 32. Only approved users can set up buttons.

## What she can do

The full list, with example phrases for every feature, is in **[docs/FEATURES.md](docs/FEATURES.md)**. Silva writes that file herself from her own code, so it stays up to date. You can also just ask her: **"what are all your features?"**, **"what does the hologram do?"** or **"can you do 3D designs?"**

### Seeing
- **Eyes and the mirror.** A see-through camera window. She tells you who's there, what you're holding and how many fingers you're holding up.
  Try: "open the mirror", "what am I holding?", "zoom in on the mirror".
- **Teaching her.** Hold something up or point at it and tell her what it is. She remembers its whole outline and where it lives.
  Try: "what I'm pointing at is the microphone", "zoom in on this object and describe what you think it is".
- **Hand modes.** Draw in the air, play guitar on strings you draw yourself, and point at things to outline them.
  Try: "draw mode", "guitar mode", "turn the guitar down", "clear the drawing".
- **Holograms.** A 3D model floating over the camera picture that you move with your hands, and step-by-step build guides.

### Making things
- **Programs.** "Make me a program that…": she writes it, tests it, fixes it, and keeps it in test mode until you say keep it. "List all the ways I can bring my programs up" shows every way to open and control each program.
- **Part designer and robot bodies.** Design brackets, mounts and plates, or a robot body that fits a budget. She adds servos, cameras, boards and tracks, routes the cables, checks cooling, and gives you her opinion.
- **Coding help.** Ask coding questions out loud. A local model answers, and it only ever reads your files.

### Learning
- **Research with a report.** "Search the internet for…": she gives you a summary, key points and sources. Then you can ask "how would you apply it to yourself?" or say "apply it".
- **Skills.** "Learn welding": she studies it, waits for your OK, then uses it right away with no update needed. She only learns when you ask, unless you say "learn on your own".
- **Her wishlist.** When she can't do something you've asked for twice, she writes it down with how it would work. You can approve it or say no.
- **Teaching her how you want things done.** She does things your way from then on, for everyone, until you correct her. Try:
  - "you're supposed to do it this way: …"
  - "from now on, always …"
  - "when I ask for the weather, just give the temperature"
  - "say 'on it' instead of 'understood'"
  - "here's how to make my coffee order: …"

  Say "what are your rules" to list them, or "no, that's wrong, do it like this…" to correct the last one.

### Keeping track
- **Seeing you come back.** Her eyes quietly watch the webcam for your face, with no windows open.
  - Say "mark this as important: call the bank" or "tell me when I get back to feed the dog".
  - When you come back into view after 3 or more minutes away, she wakes up by herself and tells you.
  - "Turn off your eyes" or "stop watching for me" frees the webcam.
- **Task journal.** Every task is written down step by step. You can ask:
  - "walk me through it"
  - "list your tasks"
  - "what was the task you got stuck on and how far did you get?"
  - "continue"
- **Error banner.** If a task can't be finished, a red ERROR sign flashes and she tells you what went wrong.

### Keeping herself healthy
- **Ultron protocol.** If a change breaks her code, she finds the file and line, puts back her last working version, checks it three times, and says "I'm fully restored". It all happens in the background.
- **Microphone doctor.** If the mic is there but she can't hear you, she works out why, fixes it, and remembers the fix for next time.
- **Brain check.** "What is your current brain on?" tells you what your PC is running and how busy each part is.
- **Low power mode.** "Turn on low power mode" keeps the whole PC under 60% processor use.

### Everyday
Weather, news, notes, to-do lists, reminders, math, look-ups, image tools, a video editor, and her tone ("talk more chill", "go to sassy mode").

## Staying safe and light

- **Hearing stays on your PC.** It works offline with Whisper.
- **Light by default.** Her voice uses at most 4 processor threads, and background learning is off unless you turn it on. In low power mode she also runs at below-normal priority, so other programs always come first.
- **Low power mode** keeps the whole PC under 60%. If it goes over for a few seconds, she ends her own heaviest task. She never touches your own programs or games.
- **Graphics card.** It's off by default, so your games get the whole card.
- **Your yes comes first.** New programs, changes to her code and new skills all wait for your yes. Programs always run in test mode before they're kept.
- **Your private files never go to GitHub.** Settings, users and secrets files (`config.json`, `users.json`, `owner_secrets.json`) are listed in `.gitignore`. The GitHub command also refuses to send anything that looks like a password or key.

## Settings

Settings live in `%USERPROFILE%\.silva\config.json`. Most of them can also be changed by voice.

| Setting | Default | What it does |
|---|---|---|
| `low_power` | `false` | Turns low power mode on, with the 60% processor limit. |
| `cpu_limit_pct` | `60` | The processor limit used in low power mode. |
| `learn_only_when_asked` | `true` | When true, she only learns when you ask. |
| `gpu_use` | `"off"` | Graphics card use: `off`, `small` or `on`. |
| `ultron_enabled` | `true` | Turns the Ultron protocol (self-repair) on or off. |
| `task_update_seconds` | `90` | How often she tells you how a task is going. |
| `stt_engine` | `"auto"` | `offline` always uses Whisper for hearing. |

## Troubleshooting

- **She can't hear me.** Ask "why couldn't you hear me?". The microphone doctor tries to fix it by itself. Also check that the mic isn't muted, either in Windows or on the mic.
- **Something broke after an update.** Say "run the Ultron protocol". Your own version of any file she puts back is kept in `%USERPROFILE%\.silva\ultron\quarantine\`.
- **Her processor use is too high.** Say "turn on low power mode", or "how busy is the processor?".
- **Logs.** `%USERPROFILE%\.silva\logs\silva.log` records what she heard and did, and `last_crash.txt` says why she last stopped.
- **Still stuck?** Email **SilusSolden@gmail.com** with the log.

## Updating GitHub (owner and admins)

Silva can send her newest code to this GitHub page herself. Only the owner and admins can do this.

1. Say **"update your GitHub"**. She:
   - refreshes `docs/FEATURES.md`,
   - checks what changed,
   - checks every changed file for passwords and keys,
   - shows you the list of files.
2. Say **"yes, push it"**, and she commits and pushes. Say **"cancel the push"** to stop.

If something looks like a password or key, nothing is sent yet. She says which file and line, and shows the line with the secret hidden. Then you can say:
- **"look into it"**: she checks whether it's a real secret or a made-up one in a test, and tells you why.
- **"it's fine, send it anyway"** (owner only): she marks the line as safe and goes ahead.
- **"leave that file out"**: she sends everything else.

A line that ends with the comment `not-a-secret` is never flagged.

If GitHub asks you to sign in, open a terminal in the `silva` folder once, run `git push`, sign in, and then ask her again.

## Contact

Bugs, ideas, questions and requests go to **SilusSolden@gmail.com**.

Silva is a personal project and still growing. Thank you for trying her and for any help finding what needs fixing.
