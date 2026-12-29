"""Headless tests for Masar: the lesson engine, the answer matcher and SQLite.

Run them from the project folder:

    python -m unittest discover -s tests -v

No display, no microphone and no sound card are needed: the tests use a silent
voice, a scripted listener and a window that only records what it was told.
"""

import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import engine as engine_module          # noqa: E402
import lesson as lesson_data            # noqa: E402
import storage                          # noqa: E402
import understand                       # noqa: E402
from listen import ListenError          # noqa: E402


class FakeVoice:
    """Silent voice that finishes every line at once."""

    def __init__(self):
        self.spoken = []
        self.audible = True
        self.silent_mode = False
        self.stopped = []

    def say(self, text, clip=None):
        self.spoken.append((clip, text))
        return "ok"

    def stop(self, reason="stopped"):
        self.stopped.append(reason)

    def skip(self):
        return False

    def status(self):
        return {"mode": "clips+tts", "clips": 26, "player": "test",
                "tts": "pyttsx3", "arabic_voice": "test voice"}


class FakeListener:
    def __init__(self, backend=None, script=None, error=None):
        self.backend = backend
        self.script = list(script or [])
        self.error = error
        self.calls = 0

    def describe(self):
        return "test listener"

    def status(self):
        return {"backend": self.backend, "detail": "", "lang": "ar-EG", "vosk_model": None}

    def listen_once(self, timeout=10):
        self.calls += 1
        if self.error:
            raise ListenError(self.error)
        if self.script:
            return self.script.pop(0)
        raise ListenError("no-speech")


class RecordingUI:
    def __init__(self):
        self.calls = []
        self.questions = []
        self.finished_with = None
        self.lines = []

    def __getattr__(self, name):
        def record(*args):
            self.calls.append((name, args))
            if name == "question":
                self.questions.append(args[0])
            if name == "finished":
                self.finished_with = args
            if name == "line":
                self.lines.append(args)
        return record


def drive(engine, answers, timeout=15):
    """Start the lesson and answer each question as soon as it opens."""
    engine.start()
    answered = set()
    deadline = time.time() + timeout
    while time.time() < deadline:
        question = engine._pending
        if question and question["num"] not in answered:
            index = answers[question["num"] - 1]
            if engine.submit_answer(index, "keyboard"):
                answered.add(question["num"])
        if engine.state == "ended":
            break
        time.sleep(0.02)
    engine.stop()
    return answered


class LessonContentTest(unittest.TestCase):
    def test_shape_of_the_lesson(self):
        says = [i for i in lesson_data.LESSON if i["type"] == "say"]
        self.assertEqual(len(says), 9)
        self.assertEqual([i["clip"] for i in says],
                         ["s%02d" % n for n in range(1, 10)])
        self.assertEqual(lesson_data.QUESTION_COUNT, 3)
        self.assertEqual([q["answer"] for q in lesson_data.QUESTIONS], [1, 0, 1])
        self.assertEqual(lesson_data.QUESTIONS[0]["options"],
                         ["خمسة", "عشرة", "خمسة عشر"])

    def test_every_clip_id_has_audio(self):
        import json
        manifest = json.load(open(os.path.join(HERE, "audio", "clips.json"), encoding="utf-8"))
        needed = []
        for item in lesson_data.LESSON:
            if item["type"] == "say":
                needed.append(item["clip"])
            elif item["type"] == "q":
                needed += [item["clip"] + suffix for suffix in ("p", "r", "w")]
        needed += ["rbody", "rs0", "rs1", "rs2", "rs3", "rtail"]
        for clip in needed:
            self.assertIn(clip, manifest, "missing recording for %s" % clip)


class UnderstandTest(unittest.TestCase):
    def setUp(self):
        self.q1, self.q2, self.q3 = lesson_data.QUESTIONS

    def test_spoken_answers(self):
        self.assertEqual(understand.interpret("عشرة", self.q1)["index"], 1)
        self.assertEqual(understand.interpret("خمسة عشر", self.q1)["index"], 2)
        self.assertEqual(understand.interpret("١٠", self.q1)["index"], 1)
        self.assertEqual(understand.interpret("اتنين", self.q1)["index"], 1)
        self.assertEqual(understand.interpret("درجة الحرارة", self.q3)["index"], 1)

    def test_arabic_digits_do_not_match_short_ordinals(self):
        # "٢٥" must not be read as option number 2.
        self.assertEqual(understand.interpret("٢٥", self.q3)["index"], 2)
        self.assertEqual(understand.interpret("٢٥", self.q2)["type"], "none")

    def test_repeat_requests(self):
        self.assertEqual(understand.interpret("مش سامع", self.q1)["type"], "repeat")
        self.assertEqual(understand.interpret("تاني", self.q1)["type"], "repeat")

    def test_nonsense_is_not_an_answer(self):
        self.assertEqual(understand.interpret("حاجة ملهاش لازمة", self.q1)["type"], "none")


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.store = storage.Store(os.path.join(self.folder, "test.db"))

    def tearDown(self):
        self.store.close()

    def test_session_and_attempts_round_trip(self):
        session = self.store.start_session()
        self.store.record_attempt(session, 1, "سؤال", ["أ", "ب", "ج"], 1, "ب", True, "keyboard")
        self.store.record_attempt(session, 2, "سؤال تاني", ["أ", "ب", "ج"], 0, "أ", False, "voice")
        self.store.finish_session(session, 1, 2)

        summary = self.store.summary()
        self.assertEqual(summary["sessions"], 1)
        self.assertEqual(summary["answers"], 2)
        self.assertEqual(summary["correct"], 1)
        self.assertEqual(summary["accuracy"], 50.0)

        stats = self.store.question_stats()
        self.assertEqual([row["question_no"] for row in stats], [1, 2])
        self.assertEqual(stats[1]["correct"], 0)

        sessions = self.store.recent_sessions()
        self.assertEqual(sessions[0]["score"], 1)
        self.assertEqual(sessions[0]["total"], 2)

        csv_path = os.path.join(self.folder, "progress.csv")
        self.assertEqual(self.store.export_csv(csv_path), 2)
        self.assertTrue(os.path.exists(csv_path))


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.store = storage.Store(os.path.join(self.folder, "test.db"))

    def tearDown(self):
        self.store.close()

    def make_engine(self, listener=None, voice=None, ui=None):
        self.voice = voice or FakeVoice()
        self.listener = listener or FakeListener()
        self.ui = ui or RecordingUI()
        return engine_module.Engine(self.voice, self.listener, self.store, self.ui)

    def test_keyboard_run_records_every_answer(self):
        engine = self.make_engine()
        drive(engine, [1, 0, 1])
        self.assertEqual(self.ui.finished_with[:2], (3, 3))
        self.assertEqual(len(self.ui.questions), 3)

        summary = self.store.summary()
        self.assertEqual(summary["answers"], 3)
        self.assertEqual(summary["correct"], 3)

        sessions = self.store.recent_sessions()
        self.assertEqual(sessions[0]["score"], 3)
        self.assertEqual(sessions[0]["total"], 3)
        self.assertIsNotNone(sessions[0]["finished_at"])

    def test_wrong_answer_is_recorded_as_wrong(self):
        engine = self.make_engine()
        drive(engine, [0, 0, 2])
        self.assertEqual(self.ui.finished_with[:2], (1, 3))
        attempts = self.store.recent_attempts(10)
        self.assertEqual([row["is_correct"] for row in attempts], [0, 1, 0])

    def test_voice_answers_are_understood(self):
        listener = FakeListener(backend="google",
                                script=["عشرة", "لحد ما إحنا نغيّرها", "درجة الحرارة"])
        engine = self.make_engine(listener=listener)
        engine.start()
        deadline = time.time() + 15
        while engine.state != "ended" and time.time() < deadline:
            time.sleep(0.02)
        engine.stop()
        self.assertEqual(self.ui.finished_with[:2], (3, 3))
        attempts = self.store.recent_attempts(10)
        self.assertEqual({row["source"] for row in attempts}, {"voice"})

    def test_microphone_failure_falls_back_to_keyboard(self):
        listener = FakeListener(backend="google", error="network")
        engine = self.make_engine(listener=listener)
        drive(engine, [1, 0, 1])
        self.assertEqual(self.ui.finished_with[:2], (3, 3))
        self.assertEqual(len(self.ui.questions), 3)

    def test_pause_and_resume_do_not_lose_the_run(self):
        engine = self.make_engine()
        engine.start()
        time.sleep(0.1)
        self.assertTrue(engine.pause())
        self.assertEqual(engine.state, "paused")
        self.assertTrue(engine.resume())
        deadline = time.time() + 15
        answered = set()
        while engine.state != "ended" and time.time() < deadline:
            question = engine._pending
            if question and question["num"] not in answered:
                if engine.submit_answer(1, "keyboard"):
                    answered.add(question["num"])
            time.sleep(0.02)
        engine.stop()
        # option 1 is right for questions 1 and 3, wrong for question 2
        self.assertEqual(self.ui.finished_with[:2], (2, 3))


if __name__ == "__main__":
    unittest.main()
