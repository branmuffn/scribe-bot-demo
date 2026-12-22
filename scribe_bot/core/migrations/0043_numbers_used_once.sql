-- Second look (2026-12-23): SQLite gives the number of a deleted row to the next new one, if it was the highest. Running the AI
-- again on a talk replaces its tasks, so a tick kept on the phone while offline (or a tap on a page left open) could land on a
-- different, new task. From now on a number is used once. AUTOINCREMENT changes only the definition, not how rows are stored,
-- so it is edited in place like in 0016, 0024 and 0025 (db.py makes connections read it again).
CREATE TABLE numbers_once (id INTEGER PRIMARY KEY AUTOINCREMENT);   -- makes SQLite's own list of the highest numbers
DROP TABLE numbers_once;
INSERT INTO sqlite_sequence (name, seq)
          SELECT 'task', coalesce(max(id), 0) FROM task
UNION ALL SELECT 'decision', coalesce(max(id), 0) FROM decision
UNION ALL SELECT 'person_fact', coalesce(max(id), 0) FROM person_fact
UNION ALL SELECT 'person', coalesce(max(id), 0) FROM person
UNION ALL SELECT 'conversation', coalesce(max(id), 0) FROM conversation
UNION ALL SELECT 'recording', coalesce(max(id), 0) FROM recording;
PRAGMA writable_schema = ON;
UPDATE sqlite_master SET sql = replace(sql, 'INTEGER PRIMARY KEY', 'INTEGER PRIMARY KEY AUTOINCREMENT')
 WHERE type = 'table' AND name IN ('task', 'decision', 'person_fact', 'person', 'conversation', 'recording') AND sql NOT LIKE '%AUTOINCREMENT%';
PRAGMA writable_schema = OFF;
