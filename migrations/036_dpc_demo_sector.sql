-- A real C01 sector for the shared OpenAPI/checks.yaml examples on a fresh database.
INSERT INTO sectors(id, screening_id, name, capacity, inside)
VALUES ('e2e-sector-jazz', 'scr-jazz-1', 'Демо-сектор джазового концерту', 2, 0)
ON CONFLICT (id) DO NOTHING;
