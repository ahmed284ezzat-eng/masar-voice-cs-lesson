# مَسار — Masar

**Lesson 01: variables.** A voice lesson in Egyptian Arabic for blind and
low-vision learners, as a Windows desktop application.

Masar teaches one idea — what a variable is — entirely by voice. It speaks nine
short explanations, asks three questions, listens to the answer, and tells the
learner why the answer was right or wrong. Everything also appears on screen in
large Arabic text, and every question can be answered from the keyboard, so the
lesson works with no microphone and with no sound at all.

The learner's answers are stored in a local SQLite database: one row per
answered question, one row per run of the lesson. A progress window shows the
score history and which question keeps catching them out.

This is the Python rebuild of the original single-file web lesson: same lesson,
same order, same Arabic wording, and the same 26 recorded narration clips.

## What you need

- Windows 10 or 11
- Python 3.11 (3.9 and newer work; nothing here needs 3.11 specifically)
- Speakers or headphones
- A microphone, only if you want to answer by voice

## Install

```
pip install -r requirements.txt
```

Or the same thing as one line, if you would rather not use the file:

```
pip install pyttsx3 SpeechRecognition arabic-reshaper python-bidi
```

The 26 narration clips are already in `audio/`, and Windows plays them with
what it already has, so the lesson speaks even before you install anything.
`pyttsx3` is only needed for the handful of lines that have no recording (the
nudges, the retry messages and the setup notices). `SpeechRecognition` is only
needed for voice answers.

## Run

```
python masar.py
```

Check the setup first if something is silent:

```
python masar.py --check
```

That prints the Python and Tk versions, the database path (and writes a test
row to prove it is writable), which sound is available, and whether a
microphone was found. It exits without opening the window.

Options:

| Option | What it does |
| --- | --- |
| `--db PATH` | keep the progress database somewhere else |
| `--no-mic` | keyboard answers only |
| `--no-tts` | no text to speech, recorded narration only |
| `--no-audio` | no sound at all: the lesson runs on screen and keyboard |
| `--no-shape-text` | show the Arabic as plain text (see below) |
| `--check` | print the setup and exit |

## Keys

The lesson is designed to be used without a mouse. Everything is reachable with
Tab, and these keys work anywhere in the window:

| Key | What it does |
| --- | --- |
| `1` `2` `3` (or `١` `٢` `٣`) | answer the open question |
| `Enter` | start the lesson; hear the current line again; move on when there is no sound |
| `Space` | pause and continue |
| `M` | try the microphone again |
| `P` | open the progress window |
| `Esc` | close the progress window |

## What the lesson says

Nine spoken lines, three questions:

1. A cupboard with a drawer labelled "sugar" — the label is the name, the sugar
   is the value.
2. The computer does the same thing: it reserves a place in memory and gives it
   a name. That is a variable.
3. Put 21 in the same variable: the name stays, the value changes.
4. `age = 20` puts 20 inside the variable called age — the name is not the value.
5. Why bother: change it once, it changes everywhere.
6. A variable lives in memory, so it is temporary; files are for keeping things.

Then the questions:

| Question | Options | Answer |
| --- | --- | --- |
| `price` holds 5, then 10. What is it now? | ٥ / ١٠ / ١٥ | ١٠ |
| How long does a variable keep its value? | until we change it / until the screen closes / one second | until we change it |
| Best name for storing today's temperature? | X / temperature / 25 | temperature |

At the end Masar recaps, says the score, and offers to run the lesson again.

## How it is built

| File | What it does |
| --- | --- |
| `masar.py` | starts the app, parses the options, `--check` |
| `lesson.py` | the lesson text, questions, keys and spoken messages |
| `engine.py` | runs one pass through the lesson in a background thread |
| `voice.py` | sound out: recorded clips, then text to speech, then silence |
| `listen.py` | sound in: Google recogniser, optional Vosk, or nothing |
| `understand.py` | turns "عشرة" or "اتنين" into an answer index |
| `storage.py` | the SQLite database |
| `ui.py` | the Tkinter window |
| `progress_window.py` | the progress window |
| `report.py` | the same progress printed in the terminal |
| `arabic_text.py` | joins and reorders Arabic letters for display |
| `queries.sql` | example SQL over the progress database |
| `audio/` | the 26 recorded clips and their durations |

The window never runs the lesson itself. `engine.py` runs it in its own thread
and sends every change to the window through a queue, which the Tk main loop
drains; that is why the window stays responsive while Masar is talking and why
the engine can be tested with no display at all.

Sound has three layers, tried in this order:

1. **The recording** for that line, played with Windows' own media interface
   (`winmm` through `ctypes`, so no extra package). On macOS and Linux the
   player is `ffplay`, `mpg123`, `mpv`, `afplay` or `cvlc`, whichever exists.
2. **Text to speech** with `pyttsx3` over Windows SAPI, using an Arabic voice if
   one is installed. This covers the lines with no recording.
3. **Silence**: the text stays on screen, `Enter` moves on, and the keyboard
   answers still work.

Voice answers use `speech_recognition` with the Google recogniser
(`ar-EG`), which needs internet. If `vosk` and `sounddevice` are installed and
`MASAR_VOSK_MODEL` points at an Arabic Vosk model, recognition happens offline
instead. After three failed listening attempts the lesson switches to keyboard
answers by itself, and says so in Arabic.

## Progress and the SQL part

The database lives in `%LOCALAPPDATA%\Masar\masar.db` (Linux:
`~/.local/share/Masar/masar.db`). `--db` or the `MASAR_DB` environment variable
moves it.

```sql
sessions(id, started_at, finished_at, score, total)
attempts(id, session_id, question_no, question, options,
         chosen_index, chosen_text, is_correct, source, answered_at)
```

`source` is `voice` or `keyboard`, so the database also shows how the learner
answered.

Three ways to look at it:

- press `P` in the window: score history, per-question accuracy, and a button
  that writes every attempt to a CSV file for Excel
- `python report.py` in the terminal
- `queries.sql`, with any SQLite tool: overall accuracy, the hardest question,
  answers by voice or keyboard, accuracy per day

## Arabic on screen

Tk 8.6 does not join Arabic letters or lay them out right to left, so plain
Arabic in a Tk label shows up as disconnected letters in the wrong order.
`arabic-reshaper` and `python-bidi` turn the text into its joined forms in
visual order, and the window breaks long lines itself before shaping them, so
wrapped paragraphs keep the right line order.

`--no-shape-text` turns that off and shows the logical text instead. Use it if
you read the window with a screen reader: the joined forms are the right thing
for the eye, and the plain text is the right thing for a reader that speaks the
characters it finds.

## Tests

```
python -m unittest discover -s tests -v
```

Twelve tests, no display, no microphone and no sound card needed. They cover the
lesson content and its clip ids, the answer matcher, the database, and full runs
of the engine (keyboard answers, voice answers, a microphone that fails, pause
and resume).

What was checked on the machine this was built on: the engine, the database, the
answer matcher, `--check`, and the window itself (rendered and inspected: the
question panel, the marked answers, the finished screen, the progress window,
and a full run in silent mode). What could not be checked there: real sound
output on Windows, and voice recognition without a microphone. The Windows
playback path and the Google recogniser are written and guarded, but they have
not been heard working.

## If something is wrong

**No sound at all.** Run `python masar.py --check`. It prints `sound clips` when
the recordings are found and the player it will use. If it says `sound tts`,
the recordings were found but no player was, so only the spoken messages will
work. If it says `silent`, use `--no-audio` and read the lesson on screen.

**The recorded voice is missing, or the voice sounds robotic.** The recordings
are always used first. The robotic lines are the ones with no recording; they
come from the Windows voice, and Windows only speaks Arabic if an Arabic voice
is installed (Settings → Time & language → Speech → Add voices).

**The microphone does not work.** Windows asks for microphone permission the
first time; allow it for Python. Voice answers also need internet. Without
either, the lesson keeps working: press `1`, `2` or `3`.

**`pip install pyttsx3` fails.** You can skip it. The recorded narration still
plays; only the nudges and the setup notices fall back to the screen.

**`ModuleNotFoundError: No module named 'tkinter'` on Linux.** Install
`python3-tk` from your distribution.

## Credits

The narration is the recorded lesson from the original single-file web version
of Masar; the clips are unchanged.
