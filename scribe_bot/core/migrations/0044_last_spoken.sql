-- "Last spoken" of a person jumped back when an older talk was processed after a newer one (2026-12-31). Put right once from
-- the latest talk they are in (not in Trash); a date that is already later stays.
UPDATE person SET last_spoken_at = max(coalesce(last_spoken_at, ''), (
  SELECT max(strftime('%Y-%m-%dT%H:%M:%S+00:00', c.started_at)) FROM speaker s JOIN conversation c ON c.id = s.conversation_id
  WHERE s.person_id = person.id AND c.deleted_at IS NULL AND strftime('%s', c.started_at) IS NOT NULL))
WHERE EXISTS (SELECT 1 FROM speaker s JOIN conversation c ON c.id = s.conversation_id
  WHERE s.person_id = person.id AND c.deleted_at IS NULL AND strftime('%s', c.started_at) IS NOT NULL);
