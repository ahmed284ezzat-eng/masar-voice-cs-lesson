"""SQLite storage for Masar.

Two tables:

    sessions   one row per run of the lesson
    attempts   one row per answered question, linked to its session

The database lives in the user's data folder (see default_db_path). Set the
MASAR_DB environment variable to keep it somewhere else, which the tests do.
"""

import csv
import datetime
import os
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    score       INTEGER,
    total       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS attempts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    question_no  INTEGER NOT NULL,
    question     TEXT NOT NULL,
    options      TEXT NOT NULL,
    chosen_index INTEGER NOT NULL,
    chosen_text  TEXT NOT NULL,
    is_correct   INTEGER NOT NULL,
    source       TEXT NOT NULL,
    answered_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attempts_session  ON attempts(session_id);
CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_no);
"""


def now():
    """Local time with the offset, so rows stay readable and sortable."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def default_db_path():
    if os.environ.get("MASAR_DB"):
        return os.path.abspath(os.environ["MASAR_DB"])
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "Masar", "masar.db")


class Store:
    """All reads and writes of the learner's progress.

    One connection is shared between the lesson thread and the window, so every
    call takes the same lock.
    """

    def __init__(self, path=None):
        self.path = os.path.abspath(path or default_db_path())
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.commit()

    # ---------- writing ----------

    def start_session(self):
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO sessions (started_at, total) VALUES (?, ?)", (now(), 0)
            )
            self._db.commit()
            return cur.lastrowid

    def record_attempt(self, session_id, question_no, question, options,
                       chosen_index, chosen_text, is_correct, source):
        with self._lock:
            cur = self._db.execute(
                """INSERT INTO attempts
                   (session_id, question_no, question, options, chosen_index,
                    chosen_text, is_correct, source, answered_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (session_id, question_no, question, "|".join(options),
                 chosen_index, chosen_text, 1 if is_correct else 0, source, now()),
            )
            self._db.commit()
            return cur.lastrowid

    def finish_session(self, session_id, score, total):
        with self._lock:
            self._db.execute(
                "UPDATE sessions SET finished_at = ?, score = ?, total = ? WHERE id = ?",
                (now(), score, total, session_id),
            )
            self._db.commit()

    # ---------- reading ----------

    def summary(self):
        with self._lock:
            row = self._db.execute(
                """SELECT
                     (SELECT COUNT(*) FROM sessions)                          AS sessions,
                     (SELECT COUNT(*) FROM sessions WHERE finished_at IS NOT NULL) AS finished,
                     (SELECT COUNT(*) FROM attempts)                          AS answers,
                     (SELECT COALESCE(SUM(is_correct), 0) FROM attempts)      AS correct,
                     (SELECT COALESCE(MAX(finished_at), '') FROM sessions)    AS last_finished
                """
            ).fetchone()
        data = dict(row)
        data["accuracy"] = round(100.0 * data["correct"] / data["answers"], 1) if data["answers"] else 0.0
        return data

    def question_stats(self):
        with self._lock:
            rows = self._db.execute(
                """SELECT question_no,
                          COUNT(*)                          AS attempts,
                          COALESCE(SUM(is_correct), 0)      AS correct,
                          MAX(answered_at)                  AS last_at
                   FROM attempts
                   GROUP BY question_no
                   ORDER BY question_no"""
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["accuracy"] = round(100.0 * item["correct"] / item["attempts"], 1) if item["attempts"] else 0.0
            out.append(item)
        return out

    def recent_sessions(self, limit=10):
        with self._lock:
            rows = self._db.execute(
                """SELECT id, started_at, finished_at, score, total
                   FROM sessions ORDER BY id DESC LIMIT ?""", (limit,)
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["accuracy"] = round(100.0 * (item["score"] or 0) / item["total"], 1) if item["total"] else None
            out.append(item)
        return out

    def recent_attempts(self, limit=20):
        with self._lock:
            rows = self._db.execute(
                """SELECT a.answered_at, a.session_id, a.question_no, a.chosen_text,
                          a.is_correct, a.source
                   FROM attempts a ORDER BY a.id DESC LIMIT ?""", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def export_csv(self, path):
        """Write every attempt to a CSV file the learner can open in Excel."""
        with self._lock:
            rows = self._db.execute(
                """SELECT a.id, s.started_at AS session_started, a.question_no,
                          a.question, a.chosen_text, a.is_correct, a.source, a.answered_at
                   FROM attempts a JOIN sessions s ON s.id = a.session_id
                   ORDER BY a.id"""
            ).fetchall()
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(["attempt_id", "session_started", "question_no", "question",
                             "chosen_answer", "correct", "answered_by", "answered_at"])
            for row in rows:
                writer.writerow([row["id"], row["session_started"], row["question_no"],
                                 row["question"], row["chosen_text"],
                                 "yes" if row["is_correct"] else "no",
                                 row["source"], row["answered_at"]])
        return len(rows)

    def close(self):
        with self._lock:
            self._db.close()
