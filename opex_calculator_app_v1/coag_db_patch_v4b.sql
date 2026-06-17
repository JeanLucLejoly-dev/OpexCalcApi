-- ============================================================
-- coag_db_patch_v4b.sql
-- Apply this INSTEAD of the previous coag_db_patch_v4.sql
-- (or apply on top of it if you already ran v4)
-- ============================================================

-- ── STEP 1: Remove the wrong RC rows added by the earlier v4 patch ──────────
-- These gave qty=1 for the three INNOVANCE small-pack items, which is wrong.
-- The correct quantities (59/91/34) come from the protocol override system instead.
DELETE FROM coag_reagent_consumables
WHERE sku IN ('SAI_B4219-1', 'SAI_10873852', 'SAI_DADEINNO10x4')
  AND protocol_name = 'INNOVANCE Heparin SAI_221013';

-- ── STEP 2: Ensure coag_cs5100_base_items table and data exist ──────────────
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

-- ── STEP 3: Ensure coag_protocol_overrides table and data exist ─────────────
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

-- ── STEP 4: tpk corrections for small-pack protocols ────────────────────────
UPDATE coag_protocols SET r1_tests_per_kit = 371
WHERE protocol_name = 'PT INN SAI_DADEINNO10x4';

UPDATE coag_protocols SET r1_tests_per_kit = 110
WHERE protocol_name = 'DD INN SAI_10873852';

-- ── VERIFY ───────────────────────────────────────────────────────────────────
-- Should return 0 (old wrong rows removed):
-- SELECT COUNT(*) FROM coag_reagent_consumables
--   WHERE sku IN ('SAI_B4219-1','SAI_10873852','SAI_DADEINNO10x4')
--   AND protocol_name='INNOVANCE Heparin SAI_221013';
-- Should return 4:
-- SELECT COUNT(*) FROM coag_cs5100_base_items;
-- Should return 3:
-- SELECT COUNT(*) FROM coag_protocol_overrides;
-- Should show 371 and 110:
-- SELECT protocol_name, r1_tests_per_kit FROM coag_protocols
--   WHERE protocol_name IN ('PT INN SAI_DADEINNO10x4','DD INN SAI_10873852');
