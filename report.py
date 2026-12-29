"""Print the learner's progress from the SQLite database.

    python report.py
    python report.py --db other.db --csv progress.csv

This is the same data the progress window shows, without opening the window,
so it is also a quick way to check that the lesson is writing what it should.
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import storage


def main(argv=None):
    parser = argparse.ArgumentParser(description="Masar progress report")
    parser.add_argument("--db", help="path to the SQLite file")
    parser.add_argument("--csv", help="also write every attempt to this CSV file")
    args = parser.parse_args(argv)

    store = storage.Store(args.db)
    try:
        summary = store.summary()
        print("database  %s" % store.path)
        print("lessons   %d (%d finished)" % (summary["sessions"], summary["finished"]))
        print("answers   %d, correct %d, accuracy %.1f%%"
              % (summary["answers"], summary["correct"], summary["accuracy"]))
        if summary["last_finished"]:
            print("last run  %s" % summary["last_finished"])

        print("\nsessions")
        for row in store.recent_sessions(10):
            score = "-" if row["score"] is None else "%s/%s" % (row["score"], row["total"])
            print("  #%-3s %-20s %s" % (row["id"], (row["finished_at"] or row["started_at"])[:19], score))

        print("\nper question")
        for row in store.question_stats():
            print("  question %s: %d attempts, %d correct (%.0f%%), last %s"
                  % (row["question_no"], row["attempts"], row["correct"],
                     row["accuracy"], row["last_at"][:19]))

        print("\nlast answers")
        for row in store.recent_attempts(10):
            print("  %s  q%s  %-28s %s  (%s)"
                  % (row["answered_at"][:19], row["question_no"], row["chosen_text"],
                     "correct" if row["is_correct"] else "wrong", row["source"]))

        if args.csv:
            count = store.export_csv(args.csv)
            print("\nwrote %d rows to %s" % (count, os.path.abspath(args.csv)))
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
