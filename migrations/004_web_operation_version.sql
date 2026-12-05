ALTER TABLE operations ADD COLUMN version bigint NOT NULL DEFAULT 1;

UPDATE operations
SET version = CASE status WHEN 'running' THEN 2 ELSE 3 END
WHERE status <> 'pending';
