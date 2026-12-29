"""Microphone input for Masar.

Two backends:

    google  speech_recognition + the Google Web Speech API (needs internet)
    vosk    offline recognition with a downloaded Arabic model (optional)

If neither is usable the lesson carries on with keyboard answers, which is the
normal path for a learner who has no microphone.

Recognition always runs in a background thread (see ListenJob) so the window
stays responsive and a keyboard answer is never blocked behind a listening
attempt.
"""

import os
import queue
import threading

LANGS = {"ar-EG": "ar-EG"}


class ListenError(Exception):
    """A recognition attempt that did not produce text."""

    def __init__(self, code, detail=""):
        super().__init__("%s: %s" % (code, detail) if detail else code)
        self.code = code
        self.detail = detail


class Listener:
    def __init__(self, lang="ar-EG", prefer=None, vosk_model=None, timeout=10):
        self.lang = lang
        self.timeout = timeout
        self._backend = None
        self._detail = ""
        self._sr = None
        self._vosk = None
        self._prefer = prefer or os.environ.get("MASAR_LISTEN") or "auto"
        self._vosk_model = vosk_model or os.environ.get("MASAR_VOSK_MODEL") or ""
        self._lock = threading.Lock()
        self._detect()

    # ---------- what is available ----------

    def _detect(self):
        order = ["vosk", "google"] if self._prefer == "vosk" else ["google", "vosk"]
        for name in order:
            if name == "vosk" and self._vosk_ready():
                self._backend = "vosk"
                return
            if name == "google" and self._google_ready():
                self._backend = "google"
                return
        self._backend = None

    def _google_ready(self):
        try:
            import speech_recognition as sr
        except Exception as exc:
            self._detail = "speech_recognition is not installed"
            return False
        try:
            with sr.Microphone() as _source:
                pass
        except Exception as exc:
            self._detail = "no microphone: %s" % exc
            return False
        self._sr = sr
        return True

    def _vosk_ready(self):
        if not self._vosk_model:
            return False
        if not os.path.isdir(self._vosk_model):
            return False
        try:
            import vosk  # noqa: F401
            import sounddevice  # noqa: F401
        except Exception as exc:
            self._detail = "vosk needs vosk and sounddevice installed"
            return False
        return True

    @property
    def backend(self):
        return self._backend

    def describe(self):
        if self._backend == "google":
            return "الميكروفون جاهز (تعرّف جوجل — محتاج إنترنت)"
        if self._backend == "vosk":
            return "الميكروفون جاهز (تعرّف محلي بدون إنترنت)"
        return "مفيش ميكروفون — الإجابة بالكيبورد"

    def status(self):
        return {"backend": self._backend, "detail": self._detail,
                "lang": self.lang, "vosk_model": self._vosk_model or None}

    # ---------- listening ----------

    def listen_once(self, timeout=None):
        """Return what the learner said, or raise ListenError."""
        if self._backend == "google":
            return self._listen_google(timeout or self.timeout)
        if self._backend == "vosk":
            return self._listen_vosk(timeout or self.timeout)
        raise ListenError("nosupport")

    def _listen_google(self, timeout):
        sr = self._sr
        try:
            recognizer = sr.Recognizer()
            recognizer.dynamic_energy_threshold = True
            with sr.Microphone() as source:
                try:
                    recognizer.adjust_for_ambient_noise(source, duration=0.3)
                except Exception:
                    pass
                audio = recognizer.listen(source, timeout=timeout,
                                          phrase_time_limit=timeout)
        except sr.WaitTimeoutError:
            raise ListenError("no-speech")
        except OSError as exc:
            raise ListenError("audio-capture", str(exc))
        except Exception as exc:
            raise ListenError("start-failed", str(exc))
        try:
            return recognizer.recognize_google(audio, language=self.lang)
        except sr.UnknownValueError:
            raise ListenError("no-speech")
        except sr.RequestError as exc:
            raise ListenError("network", str(exc))

    def _listen_vosk(self, timeout):
        try:
            import json as _json
            import sounddevice as sd
            import vosk
        except Exception as exc:
            raise ListenError("start-failed", str(exc))
        model = self._vosk_model
        try:
            with self._lock:
                if self._vosk is None:
                    vosk.SetLogLevel(-1)
                    self._vosk = vosk.Model(model)
                rec = vosk.KaldiRecognizer(self._vosk, 16000)
            frames = queue.Queue()

            def callback(indata, _frames, _time, status):
                frames.put(bytes(indata))

            text = ""
            with sd.RawInputStream(samplerate=16000, blocksize=4000, dtype="int16",
                                   channels=1, callback=callback):
                waited = 0.0
                while waited < timeout:
                    try:
                        data = frames.get(timeout=0.5)
                    except queue.Empty:
                        waited += 0.5
                        continue
                    if rec.AcceptWaveform(data):
                        text = _json.loads(rec.Result()).get("text", "")
                        if text:
                            break
                if not text:
                    text = _json.loads(rec.FinalResult()).get("text", "")
        except ListenError:
            raise
        except Exception as exc:
            raise ListenError("start-failed", str(exc))
        if not text:
            raise ListenError("no-speech")
        return text


class ListenJob:
    """One recognition attempt, running in its own thread.

    poll() returns None while it is still listening, then one of
        ('text', transcript)   or   ('error', code)
    """

    def __init__(self, listener, timeout=10):
        self.listener = listener
        self.timeout = timeout
        self._queue = queue.Queue()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="masar-listen", daemon=True)
        self._thread.start()
        return self

    def _run(self):
        try:
            text = self.listener.listen_once(self.timeout)
            self._queue.put(("text", text))
        except ListenError as exc:
            self._queue.put(("error", exc.code))
        except Exception:
            self._queue.put(("error", "start-failed"))

    def poll(self):
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def cancel(self):
        """Best effort: recognition cannot always be interrupted mid-phrase."""
        return None


class NoListener:
    """Used with --no-mic: the lesson runs on the keyboard from the start."""

    backend = None

    def describe(self):
        return "الميكروفون مقفول — الإجابة بالكيبورد"

    def status(self):
        return {"backend": None, "detail": "disabled with --no-mic", "lang": "ar-EG",
                "vosk_model": None}

    def listen_once(self, timeout=10):
        raise ListenError("nosupport")
