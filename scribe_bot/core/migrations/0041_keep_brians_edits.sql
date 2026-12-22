-- H3 (backend review, 2026-12-21): running the AI again brought back tasks Brian had finished, deleted or reworded, and
-- replaced the talk names and summaries he typed. New columns only; no existing value changes.
-- ai_text: the AI's own wording, so an item he reworded is still recognized when the AI finds it again.
-- kept: he acted on the task in a way no other column shows (Looks right, Still need it, Reopen), so it stays.
ALTER TABLE task ADD COLUMN ai_text TEXT;
ALTER TABLE task ADD COLUMN kept INTEGER NOT NULL DEFAULT 0;
ALTER TABLE decision ADD COLUMN ai_text TEXT;
ALTER TABLE person_fact ADD COLUMN ai_text TEXT;
-- title_chosen / summary_chosen: he typed it (like type_chosen), so the AI leaves it alone.
ALTER TABLE conversation ADD COLUMN title_chosen INTEGER NOT NULL DEFAULT 0;
ALTER TABLE conversation ADD COLUMN summary_chosen INTEGER NOT NULL DEFAULT 0;

-- Fill them in for what he already did, from the saved Undo steps (they're kept, and hold the text before each edit).
CREATE TEMP TABLE m41_step AS
  SELECT u.id AS uid, u.label, u.created_at AS at, json_extract(s.value, '$.id') AS rid,
         json_extract(s.value, '$.before.title') AS title, json_extract(s.value, '$.before.summary') AS summary,
         json_extract(s.value, '$.before.text') AS text, json_extract(s.value, '$.before.value') AS value
  FROM undo_action u, json_each(u.snapshot) s
  WHERE u.undone_at IS NULL AND (u.label, json_extract(s.value, '$.table')) IN (VALUES
    ('Task edited', 'task'), ('Marked as right', 'task'), ('Edited a decision', 'decision'), ('Edited a note', 'person_fact'),
    ('Renamed the talk', 'conversation'), ('Edited the summary', 'conversation'));
CREATE INDEX temp.m41_step_row ON m41_step(label, rid, uid);

-- The first edit's "before" is the AI's wording. (Steps older than the row belong to an earlier row with the same id.)
UPDATE task SET ai_text = coalesce((SELECT m.title FROM m41_step m WHERE m.label = 'Task edited' AND m.rid = task.id
  AND m.at >= task.created_at ORDER BY m.uid LIMIT 1), title) WHERE conversation_id IS NOT NULL;
UPDATE decision SET ai_text = coalesce((SELECT m.text FROM m41_step m WHERE m.label = 'Edited a decision' AND m.rid = decision.id
  AND m.at >= decision.created_at ORDER BY m.uid LIMIT 1), text);
UPDATE person_fact SET ai_text = coalesce((SELECT m.value FROM m41_step m WHERE m.label = 'Edited a note' AND m.rid = person_fact.id
  AND m.at >= person_fact.created_at ORDER BY m.uid LIMIT 1), value);
UPDATE task SET kept = 1 WHERE EXISTS (SELECT 1 FROM m41_step m WHERE m.label = 'Marked as right' AND m.rid = task.id
  AND m.at >= task.created_at);
-- A name or summary he typed, unless the AI has written new notes since (then it's the AI's again).
UPDATE conversation SET title_chosen = 1 WHERE EXISTS (SELECT 1 FROM m41_step m WHERE m.label = 'Renamed the talk'
  AND m.rid = conversation.id AND m.at >= conversation.created_at AND NOT EXISTS (SELECT 1 FROM ledger_entry l
    WHERE l.conversation_id = conversation.id AND l.task = 'extract' AND l.status = 'ok' AND l.time > m.at
    AND l.sent_summary NOT LIKE '%for detailed notes'));
UPDATE conversation SET summary_chosen = 1 WHERE summary IS NOT NULL AND EXISTS (SELECT 1 FROM m41_step m
  WHERE m.label = 'Edited the summary' AND m.rid = conversation.id AND m.at >= conversation.created_at
  AND NOT EXISTS (SELECT 1 FROM ledger_entry l WHERE l.conversation_id = conversation.id AND l.task = 'extract'
    AND l.status = 'ok' AND l.time > m.at AND l.sent_summary NOT LIKE '%for detailed notes'));
DROP TABLE temp.m41_step;
