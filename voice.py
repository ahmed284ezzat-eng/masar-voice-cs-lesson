"""Sound output for Masar: the recorded narration first, text to speech second,
silence last. Nothing here needs an internet connection.

say() blocks until the line is finished and returns one of

    'ok'      the line finished
    'paused'  the user paused; the engine waits, then speaks the line again
    'repeat'  the user asked to hear the line again
    'skip'    the line had no sound at all and the user pressed Enter
    'stopped' the lesson was stopped

The recorded clips are the 26 mp3 files in audio/, the same narration the
original web page embedded. They are played with Windows' own media interface
(winmm through ctypes) or with whatever command line player exists, so no
extra package is needed for sound. pyttsx3 is only used for the few lines that
have no recording: the nudges, the retry messages and the setup notices.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR = os.path.join(HERE, "audio")

# Command line players, in the order we try them. Each entry is the program
# name plus the flags it needs for "play this file and exit".
POSIX_PLAYERS = [
    ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet"]),
    ("mpg123", ["-q"]),
    ("mpv", ["--no-video", "--really-quiet"]),
    ("afplay", []),
    ("cvlc", ["--play-and-exit", "--quiet"]),
]


class Voice:
    def __init__(self, audio_dir=AUDIO_DIR, use_tts=True, use_clips=True, log=None):
        self.audio_dir = audio_dir
        self.log = log or (lambda *a: None)
        self._clips = {}
        self._stop_reason = None
        self._skip = threading.Event()
        self._silent_waiting = False
        self._player = None            # ('windows', player) or ('posix', name, args) or ('none',)
        self._tts = None               # the pyttsx3 engine, created on first use
        self._tts_state = "unknown"    # unknown | ready | missing | broken
        self._tts_voice = None         # name of the Arabic voice we found, if any
        self._mci_alias = None
        self._proc = None
        self._lock = threading.Lock()

        if os.environ.get("MASAR_MUTE"):
            use_clips = use_tts = False
        self._use_tts = use_tts
        self._use_clips = use_clips
        if use_clips:
            self._load_clips()

    # ---------- what is available ----------

    def _load_clips(self):
        manifest = os.path.join(self.audio_dir, "clips.json")
        try:
            with open(manifest, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            self.log("no clip manifest: %s" % exc)
            return
        for cid, info in data.items():
            path = os.path.join(self.audio_dir, info["file"])
            if os.path.exists(path):
                self._clips[cid] = {"path": path, "seconds": float(info.get("seconds") or 0)}
        self.log("%d clips loaded" % len(self._clips))

    def clip_path(self, clip_id):
        item = self._clips.get(clip_id)
        return item["path"] if item else None

    def _detect_player(self):
        if self._player is not None:
            return self._player
        if not self._use_clips or not self._clips:
            self._player = ("none",)
            return self._player
        if os.name == "nt":
            self._player = ("windows",)
            return self._player
        for name, flags in POSIX_PLAYERS:
            if shutil.which(name):
                self._player = ("posix", name, flags)
                return self._player
        self._player = ("none",)
        return self._player

    def _init_tts(self):
        if self._tts_state != "unknown":
            return self._tts_state
        if not self._use_tts:
            self._tts_state = "missing"
            return self._tts_state
        try:
            import pyttsx3
        except Exception as exc:
            self.log("pyttsx3 not installed: %s" % exc)
            self._tts_state = "missing"
            return self._tts_state
        try:
            engine = pyttsx3.init()
            self._tts = engine
            try:
                for v in engine.getProperty("voices") or []:
                    names = []
                    for field in (getattr(v, "id", ""), getattr(v, "name", "")):
                        if field:
                            names.append(str(field))
                    for lang in getattr(v, "languages", []) or []:
                        try:
                            names.append(lang.decode("utf-8", "ignore") if isinstance(lang, bytes) else str(lang))
                        except Exception:
                            pass
                    blob = " ".join(names).lower()
                    if "ar" in blob:
                        self._tts_voice = getattr(v, "name", None) or "Arabic voice"
                        try:
                            engine.setProperty("voice", v.id)
                        except Exception:
                            pass
                        break
            except Exception:
                pass
            try:
                engine.setProperty("rate", 150)
            except Exception:
                pass
            self._tts_state = "ready"
        except Exception as exc:
            self.log("pyttsx3 failed to start: %s" % exc)
            self._tts_state = "broken"
        return self._tts_state

    @property
    def audible(self):
        return bool(self._clips) or self._init_tts() == "ready"

    @property
    def silent_mode(self):
        return not self.audible

    def status(self):
        """A short description of the sound setup, for the window and --check."""
        player = self._detect_player()
        if player[0] == "windows":
            player_name = "Windows media (winmm)"
        elif player[0] == "posix":
            player_name = player[1]
        else:
            player_name = None
        tts = self._init_tts()
        if self._clips and player_name:
            mode = "clips+tts" if tts == "ready" else "clips"
        elif self._clips and not player_name:
            mode = "tts" if tts == "ready" else "silent"
        elif tts == "ready":
            mode = "tts"
        else:
            mode = "silent"
        return {
            "mode": mode,
            "clips": len(self._clips),
            "player": player_name,
            "tts": "pyttsx3" if tts == "ready" else None,
            "arabic_voice": self._tts_voice,
        }

    # ---------- speaking ----------

    def say(self, text, clip=None):
        self._stop_reason = None
        self._skip.clear()
        path = self.clip_path(clip) if clip else None
        if path:
            expected = self._clips.get(clip, {}).get("seconds", 0.0)
            if self._play(path, expected):
                return self._reason()
            self.log("clip %s did not play, falling back to speech" % clip)
        if self._init_tts() == "ready":
            self._speak_tts(text)
            return self._reason()
        return self._wait_silently(text)

    def _reason(self):
        return self._stop_reason or "ok"

    def stop(self, reason="stopped"):
        """Ask the current line to stop. Safe to call from any thread."""
        with self._lock:
            self._stop_reason = reason
        self._stop_process()
        if self._mci_alias:
            self._mci_send("stop %s" % self._mci_alias)
        if self._tts is not None:
            try:
                self._tts.stop()
            except Exception:
                pass

    def skip(self):
        """Enter while a silent line is on screen: move on immediately."""
        if self._silent_waiting:
            self._skip.set()
            return True
        return False

    # ---------- the three ways to make a sound ----------

    def _play(self, path, expected=0.0):
        player = self._detect_player()
        if player[0] == "windows":
            return self._play_windows(path, expected)
        if player[0] == "posix":
            return self._play_process([player[1]] + player[2] + [path], expected)
        return False

    def _play_windows(self, path, expected=0.0):
        """Play with the Windows media interface (MCI), no extra package."""
        try:
            import ctypes
            from ctypes import wintypes
        except Exception:
            return False
        try:
            winmm = ctypes.WinDLL("winmm")
        except Exception as exc:
            self.log("winmm not available: %s" % exc)
            return False
        winmm.mciSendStringW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR,
                                         wintypes.UINT, wintypes.HANDLE]
        winmm.mciSendStringW.restype = wintypes.UINT
        self._winmm = winmm

        alias = "masarclip"
        self._mci_send("close %s" % alias)
        if self._mci_send('open "%s" type mpegvideo alias %s' % (path, alias)):
            self.log("MCI could not open %s" % path)
            return False
        self._mci_alias = alias
        if self._mci_send("play %s" % alias):
            self._mci_close()
            return False
        started = time.monotonic()
        while True:
            if self._stop_reason:
                self._mci_close()
                return True
            mode = self._mci_send("status %s mode" % alias, want_text=True)
            if (mode or "").strip() != "playing":
                break
            time.sleep(0.05)
        played = time.monotonic() - started
        self._mci_close()
        # A clip that "finishes" in a fraction of its length did not really play
        # (no sound card, unsupported codec). Let the caller fall back.
        return not (expected > 3.0 and played < expected * 0.5)

    def _mci_send(self, command, want_text=False):
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(256) if want_text else None
            err = self._winmm.mciSendStringW(command, buf, 256 if buf else 0, None)
            if err and self.log:
                self.log("MCI error %s on: %s" % (err, command.split(" ")[0]))
            return buf.value if buf is not None else err
        except Exception:
            return None

    def _mci_close(self):
        if self._mci_alias:
            self._mci_send("close %s" % self._mci_alias)
            self._mci_alias = None

    def _play_process(self, argv, expected=0.0):
        started = time.monotonic()
        try:
            self._proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL)
        except Exception as exc:
            self.log("player %s failed: %s" % (argv[0], exc))
            self._proc = None
            return False
        try:
            while self._proc.poll() is None:
                if self._stop_reason:
                    self._stop_process()
                    return True
                time.sleep(0.05)
            played = time.monotonic() - started
            return not (expected > 3.0 and played < expected * 0.5)
        finally:
            self._proc = None

    def _stop_process(self):
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _speak_tts(self, text):
        if self._init_tts() != "ready":
            return False
        try:
            self._tts.say(text)
            self._tts.runAndWait()
        except Exception as exc:
            self.log("speech failed: %s" % exc)
            self._tts_state = "broken"
            return False
        return True

    def _wait_silently(self, text):
        """No sound at all: hold the line long enough to read, Enter moves on."""
        seconds = max(3.0, len(text) * 0.06)
        end = time.monotonic() + seconds
        self._silent_waiting = True
        try:
            while time.monotonic() < end:
                if self._stop_reason:
                    return self._stop_reason
                if self._skip.is_set():
                    self._skip.clear()
                    return "skip"
                time.sleep(0.05)
            return "ok"
        finally:
            self._silent_waiting = False
