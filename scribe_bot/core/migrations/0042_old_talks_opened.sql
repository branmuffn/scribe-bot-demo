-- H5 (backend review, 2026-12-21): talks with AI notes ('extracted') never recorded that they were opened and never got
-- a "New" badge. From now on they do. The ones already there count as opened, so they don't all turn "New" at once
-- (the same as 0013 did when the badge began). Only the empty "opened" mark of those talks is filled in.
UPDATE conversation SET opened_at = coalesce(updated_at, created_at) WHERE status = 'extracted' AND opened_at IS NULL;
