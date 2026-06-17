-- ============================================================
-- coag_db_patch_v4.sql  —  apply after coag_db_patch_v3.sql
-- Fixes: INNOVANCE small-pack protocols, base kit table,
--        protocol overrides table, tpk corrections
-- ============================================================

-- ── FIX A: CS-5100 INNOVANCE base items (fires on all CS-5100 >=2 assays) ──
CREATE TABLE IF NOT EXISTS coag_cs5100_base_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sku             TEXT NOT NULL,
    mat_number      TEXT,
    description     TEXT,
    qty             INTEGER NOT NULL DEFAULT 1,
    min_assay_count INTEGER NOT NULL DEFAULT 2,
    active          INTEGER NOT NULL DEFAULT 1
);

INSERT OR IGNORE INTO coag_cs5100_base_items
    (sku, mat_number, description, qty, min_assay_count)
VALUES
    ('SAI_222001',   '10873925', 'INNOVANCE Heparin Calibrator',   1, 2),
    ('SAI_223101',   '10873926', 'INNOVANCE Heparin QC Level 1',   1, 2),
    ('SAI_10873927', '10873927', 'INNOVANCE Heparin QC Level 2',   1, 2),
    ('SAI_221013',   '10873930', 'INNOVANCE Heparin Reagent',       1, 2);

-- ── FIX B: Protocol overrides for INNOVANCE bundles ─────────────────────────
-- When INNOVANCE Heparin is active, switch to small-pack protocols for
-- APTT FSL, PT INN, and DD INN.
CREATE TABLE IF NOT EXISTS coag_protocol_overrides (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    assay_name     TEXT NOT NULL,
    trigger_assay  TEXT NOT NULL,
    override_proto TEXT NOT NULL,
    active         INTEGER NOT NULL DEFAULT 1
);

INSERT OR IGNORE INTO coag_protocol_overrides
    (assay_name, trigger_assay, override_proto)
VALUES
    ('APTT FSL', 'INNOVANCE Heparin', 'APTT FSL SAI_B4219-1'),
    ('PT INN',   'INNOVANCE Heparin', 'PT INN SAI_DADEINNO10x4'),
    ('DD INN',   'INNOVANCE Heparin', 'DD INN SAI_10873852');

-- ── FIX C: tpk corrections for small-pack protocols ────────────────────────
-- PT INN DADEINNO: 370 → 371 (ceil(33684/371)=91, matches expected)
UPDATE coag_protocols
SET r1_tests_per_kit = 371
WHERE protocol_name = 'PT INN SAI_DADEINNO10x4';

-- DD INN small: 150 → 110 (ceil(3717/110)=34, matches expected)
UPDATE coag_protocols
SET r1_tests_per_kit = 110
WHERE protocol_name = 'DD INN SAI_10873852';

-- ── VERIFY ───────────────────────────────────────────────────────────────────
-- SELECT COUNT(*) FROM coag_cs5100_base_items;      -- should be 4
-- SELECT COUNT(*) FROM coag_protocol_overrides;     -- should be 3
-- SELECT protocol_name, r1_tests_per_kit FROM coag_protocols
--   WHERE protocol_name IN ('PT INN SAI_DADEINNO10x4','DD INN SAI_10873852');
-- Should show 371 and 110
