-- Masar progress database: a few queries worth knowing.
-- Open the file with any SQLite tool, for example:
--     sqlite3 masar.db < queries.sql
-- The tables are created by storage.py:
--     sessions(id, started_at, finished_at, score, total)
--     attempts(id, session_id, question_no, question, options,
--              chosen_index, chosen_text, is_correct, source, answered_at)

-- 1. Every run of the lesson, newest first.
SELECT id, started_at, finished_at, score, total
FROM sessions
ORDER BY id DESC;

-- 2. Overall accuracy.
SELECT COUNT(*)                            AS answers,
       SUM(is_correct)                     AS correct,
       ROUND(100.0 * SUM(is_correct) / COUNT(*), 1) AS accuracy_percent
FROM attempts;

-- 3. Which question is the hard one.
SELECT question_no,
       COUNT(*)                AS attempts,
       SUM(is_correct)         AS correct,
       ROUND(100.0 * SUM(is_correct) / COUNT(*), 1) AS accuracy_percent
FROM attempts
GROUP BY question_no
ORDER BY accuracy_percent ASC;

-- 4. Answered by voice or by keyboard?
SELECT source, COUNT(*) AS answers
FROM attempts
GROUP BY source;

-- 5. The full history of one question, with the session it belongs to.
SELECT a.answered_at, a.session_id, a.chosen_text, a.is_correct, a.source
FROM attempts a
WHERE a.question_no = 1
ORDER BY a.id DESC;

-- 6. Accuracy per day.
SELECT substr(answered_at, 1, 10) AS day,
       COUNT(*)                   AS answers,
       SUM(is_correct)            AS correct
FROM attempts
GROUP BY day
ORDER BY day DESC;
