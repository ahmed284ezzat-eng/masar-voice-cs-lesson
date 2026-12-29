"""Masar — lesson 01: variables. A voice lesson in Egyptian Arabic.

Run it:

    python masar.py

Options:

    --db PATH        keep the progress database somewhere else
    --no-mic         do not use the microphone, keyboard answers only
    --no-tts         do not use text to speech, recorded narration only
    --no-audio       no sound at all: the lesson runs on screen and keyboard
    --no-shape-text  show the Arabic as plain text (better for screen readers)
    --check          print the setup, test the database, and exit
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="masar", description="Masar — درس المتغيّرات (درس صوتي)")
    parser.add_argument("--db", help="path to the SQLite progress database")
    parser.add_argument("--no-mic", action="store_true", help="keyboard answers only")
    parser.add_argument("--no-tts", action="store_true", help="no text to speech")
    parser.add_argument("--no-audio", action="store_true", help="no sound at all")
    parser.add_argument("--shape-text", dest="shape", action="store_true", default=None,
                        help="join and reorder Arabic letters for display (default)")
    parser.add_argument("--no-shape-text", dest="shape", action="store_false",
                        help="leave the Arabic as plain text")
    parser.add_argument("--lang", default="ar-EG", help="recognition language")
    parser.add_argument("--check", action="store_true",
                        help="print the setup and a database test, then exit")
    return parser


def check(args):
    import tempfile
    import storage
    import voice as voice_module
    from listen import Listener, NoListener

    print("Masar check")
    print("  python      %s" % sys.version.split()[0])
    try:
        import tkinter
        print("  tkinter     %s" % tkinter.TkVersion)
    except Exception as exc:
        print("  tkinter     MISSING (%s)" % exc)

    db_path = args.db or storage.default_db_path()
    print("  database    %s" % os.path.abspath(db_path))
    folder = os.path.dirname(os.path.abspath(db_path)) or "."
    try:
        os.makedirs(folder, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".db", delete=True) as fh:
            store = storage.Store(fh.name)
            session = store.start_session()
            store.record_attempt(session, 1, "اختبار", ["أ", "ب", "ج"], 1, "ب", True, "keyboard")
            store.finish_session(session, 1, 1)
            summary = store.summary()
            store.close()
        print("  sqlite      ok (%d attempt written and read back)" % summary["answers"])
    except Exception as exc:
        print("  sqlite      FAILED: %s" % exc)

    sound = voice_module.Voice(use_tts=not args.no_tts).status()
    print("  sound       %s" % sound["mode"])
    print("              recordings: %d, player: %s, speech: %s, arabic voice: %s"
          % (sound["clips"], sound["player"], sound["tts"], sound["arabic_voice"]))
    listener = NoListener() if args.no_mic else Listener(lang=args.lang)
    print("  microphone  %s" % listener.describe())
    if listener.status().get("detail"):
        print("              %s" % listener.status()["detail"])
    print("Run: python masar.py" + ("" if args.db is None else " --db %s" % args.db))
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.check:
        return check(args)

    import arabic_text
    import storage
    import voice as voice_module
    from engine import Engine
    from listen import Listener, NoListener
    from ui import MasarWindow

    if args.shape is not None:
        arabic_text.configure(args.shape)

    store = storage.Store(args.db)
    the_voice = voice_module.Voice(use_tts=not (args.no_tts or args.no_audio),
                                   use_clips=not args.no_audio)
    listener = NoListener() if args.no_mic else Listener(lang=args.lang)

    engine = Engine(the_voice, listener, store, None)
    window = MasarWindow(engine, store, the_voice, listener)
    engine.ui = window

    try:
        window.root.mainloop()
    finally:
        engine.stop()
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
