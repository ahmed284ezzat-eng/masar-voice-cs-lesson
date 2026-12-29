"""Runs one pass through the lesson, in its own thread.

The engine knows nothing about Tkinter. It reports everything through the
small callback interface below, which the window implements by putting each
call on the Tk event queue. That also means the engine can be tested without a
display: tests/test_engine.py plugs in a silent voice, a scripted listener and
a recording window.

Callbacks the window must provide:

    started()                                  a run has begun
    line(text, who)                            who is 'masar' or 'you'
    status(kind, text)                         kind: idle/speaking/listening/
                                               waiting/paused/done
    progress(done, total)                      position in the lesson
    question(question)                         a question is open
    answer_result(chosen, right, ok)           mark the answer on screen
    question_closed()                          the question is no longer open
    finished(score, total, session_id)         the lesson ended
    voice_state(text, tone) / mic_state(text, tone) / path_state(text, tone)
    note(text)                                 a system message, not spoken
"""

import threading
import time
import traceback

import lesson as lesson_data
import understand
from listen import ListenJob


class Engine:
    NUDGE_AFTER = 35.0        # seconds before Masar offers help
    LISTEN_SECONDS = 10       # one recognition attempt
    MIC_TRIES = 3             # attempts before falling back to the keyboard

    def __init__(self, voice, listener, store, ui, lesson=lesson_data):
        self.voice = voice
        self.listener = listener
        self.store = store
        self.ui = ui
        self.lesson = lesson

        self._lock = threading.RLock()
        self._thread = None
        self._state = "idle"          # idle | running | paused | ended
        self._stop = threading.Event()
        self._running = threading.Event()   # set while not paused
        self._running.set()
        self._answer_event = threading.Event()
        self._answer_index = None
        self._answer_source = None
        self._pending = None
        self._repeat_event = threading.Event()
        self._correct = 0
        self._mic_mode = True
        self._mic_supported = None
        self._mic_tries = 0
        self._session = None

    # ---------- public controls ----------

    @property
    def state(self):
        return self._state

    def start(self):
        """Start a new run. Any run still going is stopped first."""
        self._stop_previous()
        self._stop.clear()
        self._running.set()
        self._answer_event.clear()
        self._repeat_event.clear()
        self._answer_index = None
        self._answer_source = None
        self._pending = None
        self._correct = 0
        self._mic_tries = 0
        self._mic_mode = self._mic_supported is not False
        self._state = "running"
        self._thread = threading.Thread(target=self._run, name="masar-lesson", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._running.set()
        self.voice.stop("stopped")
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)

    def pause(self):
        if self._state != "running":
            return False
        self._running.clear()
        self._state = "paused"
        self.voice.stop("paused")
        self.ui.status("paused", "متوقف مؤقتًا")
        self.ui.path_state("متوقف", "warn")
        return True

    def resume(self):
        if self._state != "paused":
            return False
        self._state = "running"
        self._running.set()
        self.ui.status("speaking", "بيكمّل")
        return True

    def toggle_pause(self):
        if self._state == "paused":
            return self.resume()
        if self._state == "running":
            return self.pause()
        return False

    def repeat(self):
        """Hear the current line, or the open question, again."""
        if self._state in ("idle", "ended"):
            return False
        if self._state == "paused":
            return False
        self._repeat_event.set()
        self.voice.stop("repeat")
        return True

    def enter(self):
        """Enter: start, repeat, or move on when there is no sound at all."""
        if self._state in ("idle", "ended"):
            self.start()
            return True
        if self.voice.skip():
            return True
        return self.repeat()

    def submit_answer(self, index, source="keyboard"):
        with self._lock:
            if self._state not in ("running", "paused"):
                return False
            question = self._pending
            if not question:
                return False
            if self._answer_event.is_set():
                return False
            if index < 0 or index >= len(question["options"]):
                return False
            self._answer_index = index
            self._answer_source = source
            self._answer_event.set()
            return True

    def retry_mic(self):
        """M: try the microphone again, for this question or the next one."""
        if self._state == "idle":
            self.ui.note("ابدأ الدرس، وبعدها الميكروفون هيتجرب في أول سؤال.")
            return False
        if self.listener.backend is None:
            self._mic_supported = False
            self._mic_mode = False
            self.ui.mic_state("الميكروفون مش متاح", "bad")
            self._announce(lesson_data.MIC_MESSAGES["nosupport"])
            return False
        self._mic_supported = True
        self._mic_mode = True
        self._mic_tries = 0
        self.ui.mic_state("متاح — هيتجرب في السؤال الجاي", "ok")
        if not self._pending:
            self._announce("الميكروفون متاح، وهيتجرب في السؤال الجاي. وتقدر تجاوب بالكيبورد في أي وقت.")
        return True

    # ---------- the run ----------

    def _stop_previous(self):
        self._stop.set()
        self._running.set()
        self.voice.stop("stopped")
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)

    def _run(self):
        self.ui.started()
        self._report_setup()
        try:
            self._session = self.store.start_session()
        except Exception as exc:
            self._session = None
            self.ui.note("قاعدة البيانات مش شغالة: %s" % exc)

        items = self.lesson.LESSON
        try:
            for position, item in enumerate(items):
                if self._stop.is_set() or item["type"] == "end":
                    break
                self._wait_until_running()
                if self._stop.is_set():
                    break
                self.ui.progress(position + 1, len(items))
                if item["type"] == "say":
                    self.ui.status("speaking", "بيتكلم")
                    self._speak(item["text"], item["clip"])
                else:
                    self._ask(item)
            if not self._stop.is_set():
                self._finish()
        except Exception:
            self.ui.note("حصلت مشكلة في الدرس: %s" % traceback.format_exc(limit=2))
        finally:
            self._pending = None
            if self._state != "ended":
                self._state = "idle" if self._stop.is_set() else self._state
            self.ui.status("idle", "جاهز")

    def _report_setup(self):
        sound = self.voice.status()
        mic = self.listener.status()
        if sound["mode"] == "clips+tts":
            self.ui.voice_state("التسجيلات الأصلية + نطق", "ok")
        elif sound["mode"] == "clips":
            self.ui.voice_state("التسجيلات الأصلية", "ok")
        elif sound["mode"] == "tts":
            self.ui.voice_state("نطق الجهاز", "warn")
        else:
            self.ui.voice_state("مفيش صوت — نص على الشاشة", "bad")
        if mic["backend"] is None:
            self._mic_supported = False
            self._mic_mode = False
            self.ui.mic_state("مفيش ميكروفون — كيبورد", "warn")
            self.ui.path_state("كيبورد", "warn")
        else:
            self.ui.mic_state(self.listener.describe(), "ok")

        if sound["mode"] == "silent":
            self._announce(lesson_data.INTRO_NO_AUDIO)
        elif not sound["tts"]:
            self._announce(lesson_data.INTRO_NO_TTS)
        elif not sound["arabic_voice"]:
            self._announce(lesson_data.INTRO_NO_ARABIC_VOICE)
        if mic["backend"] is None:
            self._announce(lesson_data.INTRO_NO_MIC)

    def _finish(self):
        total = self.lesson.QUESTION_COUNT
        self.ui.question_closed()
        self.ui.progress(len(self.lesson.LESSON), len(self.lesson.LESSON))
        self.ui.status("done", "خلص الدرس")
        score = max(0, min(total, self._correct))
        self._speak(lesson_data.FINISH_RECAP, "rbody")
        self._speak(lesson_data.SCORE_LINES[score], "rs%d" % score)
        self._speak(lesson_data.FINISH_TAIL, "rtail")
        if self._session is not None:
            try:
                self.store.finish_session(self._session, score, total)
            except Exception as exc:
                self.ui.note("مش قادر أسجل النتيجة: %s" % exc)
        self._state = "ended"
        self.ui.finished(score, total, self._session)

    # ---------- speaking ----------

    def _speak(self, text, clip=None):
        self.ui.line(text, "masar")
        while not self._stop.is_set():
            self._wait_until_running()
            if self._stop.is_set():
                break
            reason = self.voice.say(text, clip)
            if reason == "stopped":
                return "stopped"
            if reason == "paused":
                self._wait_until_running()
                continue
            if reason == "repeat":
                self._repeat_event.clear()
                continue
            return reason
        return "stopped"

    def _announce(self, text, clip=None):
        """A line that is shown always, and spoken only when sound is available."""
        if self.voice.audible:
            self._speak(text, clip)
        else:
            self.ui.line(text, "masar")

    def _wait_until_running(self):
        while not self._running.is_set() and not self._stop.is_set():
            time.sleep(0.05)

    # ---------- one question ----------

    def _ask(self, question):
        self._answer_event.clear()
        self._repeat_event.clear()
        self._answer_index = None
        self._answer_source = None
        self._pending = question
        self.ui.question(question)
        self.ui.status("speaking", "بيقرا السؤال")
        self._speak(question["prompt"], question["clip"] + "p")
        if self._stop.is_set():
            self._pending = None
            return

        self.ui.status("waiting", "مستني إجابتك")
        if not (self._mic_mode and self._mic_supported is not False):
            self.ui.path_state("كيبورد", "warn")

        job = None
        started = time.monotonic()
        nudged = False
        self._mic_tries = 0
        while not self._answer_event.is_set() and not self._stop.is_set():
            self._wait_until_running()
            if self._stop.is_set():
                break
            if self._repeat_event.is_set():
                self._repeat_event.clear()
                if job:
                    job.cancel()
                    job = None
                self.ui.status("speaking", "بيعيد السؤال")
                self._speak(question["prompt"], question["clip"] + "p")
                self.ui.status("waiting", "مستني إجابتك")
                started = time.monotonic()
                nudged = False
                continue

            if job is None and self._mic_mode and self._mic_supported is not False:
                job = ListenJob(self.listener, self.LISTEN_SECONDS).start()
                self.ui.mic_state("بيسمعك", "ok")
                self.ui.path_state("صوت", "ok")
                self.ui.status("listening", "بيسمعك دلوقتي")

            event = job.poll() if job else None
            if event is None:
                self._answer_event.wait(0.1)
            else:
                job = None
                self.ui.status("waiting", "مستني إجابتك")
                self._handle_listening(event, question)

            if not nudged and time.monotonic() - started > self.NUDGE_AFTER:
                nudged = True
                if not (job and self._mic_mode):
                    self._announce(lesson_data.NUDGE)

        if job:
            job.cancel()
        if self._stop.is_set():
            self._pending = None
            return

        index = self._answer_index
        source = self._answer_source or "keyboard"
        ok = index == question["answer"]
        if ok:
            self._correct += 1
        self.ui.line("إجابتي: %s" % question["options"][index], "you")
        self.ui.answer_result(index, question["answer"], ok)
        self._record(question, index, ok, source)
        self._pending = None
        self.ui.status("speaking", "إجابة صح" if ok else "الإجابة كانت غلط")
        self._speak(question["right"] if ok else question["wrong"],
                    question["clip"] + ("r" if ok else "w"))

    def _handle_listening(self, event, question):
        kind, value = event
        if kind == "text":
            verdict = understand.interpret(value, question)
            if verdict["type"] in ("answer", "ambiguous"):
                self._answer_index = verdict["index"]
                self._answer_source = "voice"
                self._answer_event.set()
                return
            if verdict["type"] == "repeat":
                self._repeat_event.set()
                self._speak(lesson_data.REPEAT_ACK, "norepeat")
                return
            self._mic_tries += 1
            if self._mic_tries >= self.MIC_TRIES:
                self._switch_to_keyboard(lesson_data.SWITCH_TO_KEYBOARD)
            else:
                self._speak(lesson_data.RETRY_NO_HEAR, "nohear")
            return

        code = value
        if code == "no-speech":
            self._mic_tries += 1
            if self._mic_tries >= self.MIC_TRIES:
                self._switch_to_keyboard(lesson_data.SWITCH_TO_KEYBOARD)
            else:
                self._announce(lesson_data.RETRY_NOTHING_HEARD)
            return
        if code in ("aborted", "cancelled"):
            return
        self._mic_problem(code)

    def _mic_problem(self, code):
        self._mic_supported = False
        self._mic_mode = False
        self.ui.mic_state("الميكروفون مش متاح", "bad")
        self.ui.path_state("كيبورد", "warn")
        self._announce(lesson_data.MIC_MESSAGES.get(code, lesson_data.MIC_MESSAGES["start-failed"]))

    def _switch_to_keyboard(self, text):
        self._mic_mode = False
        self.ui.mic_state("مش شغال — بنكمل بالكيبورد", "warn")
        self.ui.path_state("كيبورد", "warn")
        self._announce(text)

    def _record(self, question, index, ok, source):
        if self._session is None:
            return
        try:
            self.store.record_attempt(
                session_id=self._session,
                question_no=question["num"],
                question=question["stem"],
                options=question["options"],
                chosen_index=index,
                chosen_text=question["options"][index],
                is_correct=ok,
                source=source,
            )
        except Exception as exc:
            self.ui.note("مش قادر أسجل الإجابة: %s" % exc)
