"""The Masar window.

The engine runs the lesson in its own thread; every message it sends reaches
the screen through a queue that the Tk main loop drains. That is the only safe
way to touch Tk from a worker thread, and it keeps the window responsive while
Masar is talking.

The window is built to be used without a mouse. Every control can be reached
with Tab, and the lesson itself is driven by the keyboard:

    1 2 3   answer the open question
    Enter   start the lesson, or hear the current line again
    Space   pause and continue
    M       try the microphone again
    P       open the progress window
"""

import queue
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import arabic_text
import lesson as lesson_data
from progress_window import ProgressWindow

BG = "#0b1424"
PANEL = "#101b2e"
PANEL_2 = "#16243c"
LINE = "#25354f"
TEXT = "#f3f7ff"
MUTED = "#a8b9d6"
ACCENT = "#5eead4"
AMBER = "#ffd166"
OK = "#5eead4"
BAD = "#ff9d9d"
RIGHT_BG = "#12403a"
WRONG_BG = "#4a1d24"

TONE = {"ok": OK, "warn": AMBER, "bad": BAD, None: MUTED}

FONT_CANDIDATES = ("Segoe UI", "Tahoma", "Noto Sans Arabic", "DejaVu Sans", "Arial")


def pick_font(root, size, weight="normal"):
    families = set(tkfont.families(root))
    for name in FONT_CANDIDATES:
        if name in families:
            return tkfont.Font(root=root, family=name, size=size, weight=weight)
    return tkfont.Font(root=root, size=size, weight=weight)


def arabic_digits(number):
    digits = "٠١٢٣٤٥٦٧٨٩"
    return "".join(digits[int(ch)] if ch.isdigit() else ch for ch in str(number))


def wrap_shaped(text, font, max_pixels):
    """Break Arabic text into display lines that fit, then shape each line.

    Tk wraps a shaped (visual order) string from the left, so a wrapped Arabic
    paragraph comes out with its lines in the wrong order. Breaking the logical
    text here and shaping one line at a time keeps every line readable and in
    the right order.
    """
    if max_pixels <= 0:
        return arabic_text.shape(text)
    words = str(text).split()
    if not words:
        return ""
    lines, current = [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if not current or font.measure(arabic_text.shape(candidate)) <= max_pixels:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(arabic_text.shape(line) for line in lines)


class MasarWindow:
    def __init__(self, engine, store, voice, listener):
        self.engine = engine
        self.store = store
        self.voice = voice
        self.listener = listener
        self._queue = queue.Queue()
        self._progress_window = None
        self._option_buttons = []
        self._current_question = None
        self._current_answer_text = None
        self._items = []          # transcript: list of (text, who)
        self._resize_job = None

        self.root = tk.Tk()
        self.root.title("مَسار — الدرس ٠١: المتغيّرات")
        self.root.geometry("980x700")
        self.root.minsize(740, 620)
        self.root.configure(bg=BG)

        self._build()
        self._bind_keys()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(40, self._pump)
        self._welcome()
        self.root.after(120, self._focus_root)

    # ---------- building the window ----------

    def _build(self):
        root = self.root
        self.f_h1 = pick_font(root, 22, "bold")
        self.f_h2 = pick_font(root, 11)
        self.f_body = pick_font(root, 14)
        self.f_bold = pick_font(root, 14, "bold")
        self.f_small = pick_font(root, 10)
        self.f_question = pick_font(root, 16, "bold")
        self.f_option = pick_font(root, 15, "bold")
        self.f_status = pick_font(root, 12, "bold")

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=18, pady=(12, 2))
        brand = tk.Frame(header, bg=BG)
        brand.pack(side="right")
        tk.Label(brand, text=arabic_text.shape("مَسار"), font=self.f_h1,
                 bg=BG, fg=ACCENT).pack(anchor="e")
        tk.Label(brand, text=arabic_text.shape("الدرس ٠١: المتغيّرات — درس صوتي"),
                 font=self.f_h2, bg=BG, fg=MUTED).pack(anchor="e")
        self.status_label = tk.Label(header, text="", font=self.f_status, bg=BG, fg=MUTED)
        self.status_label.pack(side="left", padx=(0, 4))

        facts = tk.Frame(root, bg=BG)
        facts.pack(fill="x", padx=18, pady=(0, 6))
        self.voice_label = tk.Label(facts, text="", font=self.f_small, bg=BG, fg=MUTED)
        self.voice_label.pack(side="right", padx=(0, 16))
        self.mic_label = tk.Label(facts, text="", font=self.f_small, bg=BG, fg=MUTED)
        self.mic_label.pack(side="right", padx=(0, 16))
        self.path_label = tk.Label(facts, text="", font=self.f_small, bg=BG, fg=MUTED)
        self.path_label.pack(side="right", padx=(0, 16))
        self.step_label = tk.Label(facts, text="", font=self.f_small, bg=BG, fg=MUTED)
        self.step_label.pack(side="left")

        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Masar.Horizontal.TProgressbar", troughcolor=PANEL,
                        background=ACCENT, bordercolor=LINE, lightcolor=ACCENT,
                        darkcolor=ACCENT)
        self.progress_bar = ttk.Progressbar(root, style="Masar.Horizontal.TProgressbar",
                                            orient="horizontal", mode="determinate",
                                            maximum=len(lesson_data.LESSON))
        self.progress_bar.pack(fill="x", padx=18, pady=(0, 8))

        # question panel: shown above the transcript only while a question is open
        self.question_frame = tk.Frame(root, bg=PANEL_2, highlightbackground=LINE,
                                       highlightthickness=1)
        self.q_num = tk.Label(self.question_frame, text="", font=self.f_small,
                              bg=PANEL_2, fg=AMBER, anchor="e")
        self.q_num.pack(fill="x", padx=14, pady=(7, 0))
        self.q_stem = tk.Label(self.question_frame, text="", font=self.f_question,
                               bg=PANEL_2, fg=TEXT, anchor="e", justify="right",
                               wraplength=0, padx=14, pady=4)
        self.q_stem.pack(fill="x")
        options = tk.Frame(self.question_frame, bg=PANEL_2)
        options.pack(fill="x", padx=14, pady=(0, 6))
        for column in range(3):
            options.columnconfigure(column, weight=1, uniform="opt")
        for index in range(3):
            button = tk.Button(options, text="", font=self.f_option, bg=PANEL, fg=TEXT,
                               activebackground=LINE, activeforeground=TEXT,
                               relief="flat", bd=0, padx=10, pady=9, wraplength=0,
                               justify="right", anchor="e",
                               command=lambda i=index: self._answer(i))
            # first option on the right, like Arabic reading order
            button.grid(row=0, column=2 - index, sticky="nsew", padx=4)
            self._option_buttons.append(button)
        self.answer_label = tk.Label(self.question_frame, text="", font=self.f_body,
                                     bg=PANEL_2, fg=MUTED, anchor="e", justify="right",
                                     wraplength=0, padx=14, pady=6)
        # packed only when there is a result to show

        # transcript: the running lesson, newest line in bold at the bottom
        text_frame = tk.Frame(root, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        text_frame.pack(fill="both", expand=True, padx=18, pady=(0, 8))
        self.transcript = tk.Text(text_frame, height=3, wrap="none", bg=PANEL, fg=TEXT,
                                  font=self.f_body, relief="flat", padx=12, pady=10,
                                  highlightthickness=0, takefocus=0,
                                  spacing1=1, spacing3=3)
        scroll = tk.Scrollbar(text_frame, command=self.transcript.yview)
        self.transcript.configure(yscrollcommand=scroll.set)
        scroll.pack(side="left", fill="y")
        self.transcript.pack(side="right", fill="both", expand=True)
        self.transcript.tag_configure("current", font=self.f_bold)
        self.transcript.tag_configure("masar", foreground=TEXT)
        self.transcript.tag_configure("you", foreground=AMBER)
        self.transcript.tag_configure("system", foreground=MUTED)
        self.transcript.configure(state="disabled")

        controls = tk.Frame(root, bg=BG)
        controls.pack(fill="x", padx=18, pady=(0, 4))
        self.controls = controls

        self.start_button = tk.Button(controls, text=arabic_text.shape("ابدأ الدرس"),
                                      font=self.f_body, bg=ACCENT, fg="#032a24",
                                      activebackground="#3fd0b8", relief="flat", bd=0,
                                      disabledforeground="#0b2b26",
                                      padx=16, pady=7, command=self._start)
        self.start_button.pack(side="right", padx=(0, 8))
        self.pause_button = tk.Button(controls, text=arabic_text.shape("وقّف"),
                                      font=self.f_body, bg=PANEL, fg=TEXT,
                                      activebackground=LINE, relief="flat", bd=0,
                                      padx=14, pady=7, state="disabled",
                                      disabledforeground="#6b7d99",
                                      command=self._pause)
        self.pause_button.pack(side="right", padx=(0, 8))
        self.repeat_button = tk.Button(controls, text=arabic_text.shape("أعِد السؤال"),
                                       font=self.f_body, bg=PANEL, fg=TEXT,
                                       activebackground=LINE, relief="flat", bd=0,
                                       padx=14, pady=7, command=self._repeat)
        self.repeat_button.pack(side="right", padx=(0, 8))
        self.mic_button = tk.Button(controls, text=arabic_text.shape("الميكروفون"),
                                    font=self.f_body, bg=PANEL, fg=TEXT,
                                    activebackground=LINE, relief="flat", bd=0,
                                    padx=14, pady=7, command=self._retry_mic)
        self.mic_button.pack(side="right", padx=(0, 8))
        self.progress_button = tk.Button(controls, text=arabic_text.shape("تقدمي"),
                                         font=self.f_body, bg=PANEL, fg=TEXT,
                                         activebackground=LINE, relief="flat", bd=0,
                                         padx=14, pady=7, command=self.open_progress)
        self.progress_button.pack(side="left")

        self.hints_label = tk.Label(root, text="", font=self.f_small, bg=BG, fg=MUTED,
                                    anchor="e", justify="right")
        self.hints_label.pack(fill="x", padx=18, pady=(0, 8))
        self._hints = ("مسافة = وقّف/كمّل  ·  إنتر = ابدأ أو أعِد  ·  ١ ٢ ٣ = الإجابة  ·  "
                       "M = الميكروفون  ·  P = تقدمي")

        root.bind("<Configure>", self._on_resize)

    def _bind_keys(self):
        # One handler for every key: Tk rejects Arabic-Indic digits as keysyms,
        # so the character itself is what we look at.
        self.root.bind("<Key>", self._on_key)

    def _focus_root(self):
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    # ---------- layout that follows the window size ----------

    def _on_resize(self, event):
        if event.widget is not self.root:
            return
        if self._resize_job:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(150, self._relayout)

    def _relayout(self):
        self._resize_job = None
        width = self.root.winfo_width()
        self.hints_label.configure(text=wrap_shaped(self._hints, self.f_small,
                                                    max(320, width - 60)))
        self._render_transcript()
        if self._current_question:
            self._set_question_texts()

    def _render_transcript(self):
        width = max(220, self.transcript.winfo_width() - 30)
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        for position, (text, who) in enumerate(self._items):
            last = position == len(self._items) - 1
            if who == "you":
                prefix, tag = "إنت: ", "you"
            elif who == "system":
                prefix, tag = "", "system"
            else:
                prefix, tag = "مَسار: ", "masar"
            body = wrap_shaped(prefix + text, self.f_bold if last else self.f_body, width)
            tags = (tag, "current") if last else (tag,)
            self.transcript.insert("end", body + "\n\n", tags)
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    # ---------- keyboard ----------

    @staticmethod
    def _is_button(event):
        return isinstance(event.widget, (tk.Button, ttk.Button))

    def _on_key(self, event):
        key = event.keysym or ""
        char = event.char or ""

        if key in ("Return", "KP_Enter"):
            if self._is_button(event):
                return None
            self.engine.enter()
            return "break"

        if key == "space" or char == " ":
            if self._is_button(event):
                return None      # the focused button handles its own activation
            self._pause()
            return "break"

        index = None
        if char in "123":
            index = int(char) - 1
        elif char in "١٢٣":
            index = "١٢٣".index(char)
        elif key in ("Arabic_1", "Arabic_2", "Arabic_3"):
            index = int(key[-1]) - 1
        if index is not None:
            self._answer(index)
            return "break"

        if char in ("m", "M", "م"):
            self._retry_mic()
            return "break"
        if char in ("p", "P", "ب"):
            self.open_progress()
            return "break"
        return None

    # ---------- actions ----------

    def _start(self):
        self.engine.start()

    def _pause(self):
        if self.engine.state == "idle":
            self.engine.start()
            return
        if self.engine.toggle_pause():
            paused = self.engine.state == "paused"
            self.pause_button.configure(
                text=arabic_text.shape("كمّل" if paused else "وقّف"))

    def _repeat(self):
        if self.engine.state in ("idle", "ended"):
            self.engine.start()
            return
        self.engine.repeat()

    def _retry_mic(self):
        self.engine.retry_mic()

    def _answer(self, index):
        self.engine.submit_answer(index, "keyboard")

    def open_progress(self):
        if self._progress_window is not None and self._progress_window.alive():
            self._progress_window.focus()
            self._progress_window.refresh()
            return
        self._progress_window = ProgressWindow(self.root, self.store)

    def close(self):
        try:
            self.engine.stop()
        finally:
            self.root.destroy()

    # ---------- queue plumbing ----------

    def _post(self, name, *args):
        self._queue.put((name, args))

    def _pump(self):
        try:
            while True:
                name, args = self._queue.get_nowait()
                handler = getattr(self, "_do_" + name, None)
                if handler:
                    handler(*args)
        except queue.Empty:
            pass
        self.root.after(40, self._pump)

    # ---------- engine callbacks ----------

    def started(self):
        self._post("started")

    def line(self, text, who="masar"):
        self._post("line", text, who)

    def status(self, kind, text):
        self._post("status", kind, text)

    def progress(self, done, total):
        self._post("progress", done, total)

    def question(self, question):
        self._post("question", question)

    def answer_result(self, chosen, right, ok):
        self._post("answer_result", chosen, right, ok)

    def question_closed(self):
        self._post("question_closed")

    def finished(self, score, total, session_id):
        self._post("finished", score, total, session_id)

    def voice_state(self, text, tone=None):
        self._post("voice_state", text, tone)

    def mic_state(self, text, tone=None):
        self._post("mic_state", text, tone)

    def path_state(self, text, tone=None):
        self._post("path_state", text, tone)

    def note(self, text):
        self._post("note", text)

    # ---------- applying them ----------

    def _do_started(self):
        self._items = []
        self._render_transcript()
        self._hide_question()
        self.start_button.configure(state="disabled", text=arabic_text.shape("شغّال…"))
        self.pause_button.configure(state="normal", text=arabic_text.shape("وقّف"))
        self.answer_label.configure(text="")

    def _do_line(self, text, who):
        self._items.append((text, who))
        self._render_transcript()

    def _do_status(self, kind, text):
        colour = {"speaking": ACCENT, "listening": ACCENT, "waiting": AMBER,
                  "paused": AMBER, "done": OK, "idle": MUTED}.get(kind, MUTED)
        self.status_label.configure(text=arabic_text.shape(text), fg=colour)

    def _do_progress(self, done, total):
        self.progress_bar.configure(maximum=total, value=done)
        self.step_label.configure(text=arabic_text.shape(
            "خطوة %s من %s" % (arabic_digits(done), arabic_digits(total))))

    def _do_question(self, question):
        self._current_question = question
        self._current_answer_text = None
        self.question_frame.pack(fill="x", padx=18, pady=(0, 8),
                                 before=self.transcript.master)
        self.q_num.configure(text=arabic_text.shape(
            "السؤال %s من %s" % (arabic_digits(question["num"]),
                                 arabic_digits(lesson_data.QUESTION_COUNT))))
        self.answer_label.configure(text="", fg=MUTED)
        self.answer_label.pack_forget()
        for index, button in enumerate(self._option_buttons):
            label = "%s  %s" % (arabic_digits(index + 1), question["options"][index])
            button.configure(text=arabic_text.shape(label), bg=PANEL, fg=TEXT,
                             state="normal")
        self._set_question_texts()

    def _stem_width(self):
        """Usable width inside the question panel, in pixels."""
        frame = self.question_frame.winfo_width()
        if frame < 300:            # not laid out yet
            frame = self.root.winfo_width() - 36
        return max(260, frame - 40)

    def _set_question_texts(self):
        question = self._current_question
        if not question:
            return
        width = self._stem_width()
        self.q_stem.configure(text=wrap_shaped(question["stem"], self.f_question, width))
        if self._current_answer_text:
            text, colour = self._current_answer_text
            self.answer_label.configure(text=wrap_shaped(text, self.f_body, width),
                                        fg=colour)

    def _do_answer_result(self, chosen, right, ok):
        for index, button in enumerate(self._option_buttons):
            button.configure(state="disabled")
            if index == chosen and ok:
                button.configure(bg=RIGHT_BG, fg=OK)
            elif index == chosen:
                button.configure(bg=WRONG_BG, fg=BAD)
            elif index == right:
                button.configure(bg=RIGHT_BG, fg=OK)
        question = self._current_question
        options = question["options"] if question else ["", "", ""]
        if ok:
            text, colour = "إجابتك صح: %s" % options[chosen], OK
        else:
            text, colour = ("إجابتك: %s — الصح: %s" % (options[chosen], options[right]),
                            BAD)
        self._current_answer_text = (text, colour)
        width = self._stem_width()
        self.answer_label.configure(text=wrap_shaped(text, self.f_body, width), fg=colour)
        if not self.answer_label.winfo_manager():
            self.answer_label.pack(fill="x")

    def _do_question_closed(self):
        self._hide_question()

    def _hide_question(self):
        self._current_question = None
        self.question_frame.pack_forget()

    def _do_finished(self, score, total, session_id):
        self._hide_question()
        self.start_button.configure(state="normal", text=arabic_text.shape("أعِد الدرس"))
        self.pause_button.configure(state="disabled", text=arabic_text.shape("وقّف"))
        self.answer_label.configure(text="")
        self._do_note("خلص الدرس. جاوبت %s صح من %s. النتيجة اتحفظت في قاعدة البيانات."
                      % (arabic_digits(score), arabic_digits(total)))

    def _do_voice_state(self, text, tone):
        self.voice_label.configure(text=arabic_text.shape("الصوت: " + text),
                                   fg=TONE.get(tone, MUTED))

    def _do_mic_state(self, text, tone):
        self.mic_label.configure(text=arabic_text.shape("الميكروفون: " + text),
                                 fg=TONE.get(tone, MUTED))

    def _do_path_state(self, text, tone):
        self.path_label.configure(text=arabic_text.shape("الإجابة: " + text),
                                  fg=TONE.get(tone, MUTED))

    def _do_note(self, text):
        print("[masar] %s" % text, file=sys.stderr)
        self._items.append((text, "system"))
        self._render_transcript()

    # ---------- first screen ----------

    def _welcome(self):
        self.status_label.configure(text=arabic_text.shape("جاهز"), fg=MUTED)
        self.step_label.configure(text=arabic_text.shape("لسه ما بدأناش"))
        self.voice_label.configure(text=arabic_text.shape("الصوت: بيتجهز"), fg=MUTED)
        self.mic_label.configure(text=arabic_text.shape("الميكروفون: بيتجهز"), fg=MUTED)
        self.path_label.configure(text=arabic_text.shape("الإجابة: لسه"), fg=MUTED)
        self.hints_label.configure(text=wrap_shaped(self._hints, self.f_small,
                                                    max(320, self.root.winfo_width() - 60)))
        self._do_note("اضغط إنتر أو زرار «ابدأ الدرس». الدرس بيشتغل بالكيبورد لوحده: "
                      "١ ٢ ٣ للإجابة، مسافة للوقف، إنتر للإعادة، M للميكروفون، P لتقدمك.")
