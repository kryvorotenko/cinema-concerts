-- Give the seeded cinema screening a real DPC sector for admission demos.
INSERT INTO sectors(id, screening_id, name, capacity, inside)
VALUES ('e2e-sector-film', 'scr-film-1', 'Демо-сектор вечірнього сеансу', 2, 0)
ON CONFLICT (id) DO NOTHING;
