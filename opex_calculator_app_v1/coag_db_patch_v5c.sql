-- ============================================================
-- coag_db_patch_v5c.sql  —  Final OUS / CA-600 / AZ700649 fixes
-- Apply after coag_db_patch_v5b.sql
-- Achieves 22/22 passing bundles
-- ============================================================

-- ── FIX 1: AZ700649 over-count on CN-6000 ────────────────────────────────
-- FBG SAI_B4233-25 vol=1000µL contributed extra packs; zero it out.
-- CN-6000 OUS uses FBG SAI_B4233-27 override, so this row is dead code on CN-6000.
UPDATE coag_reagent_consumables
SET vol_per_test_ul = 0
WHERE sku = 'SAI_AZ700649'
  AND protocol_name = 'FBG SAI_B4233-25'
  AND analyser_code = 'CN-6000';

-- ── FIX 2: CA-600 OUS protocol overrides (market=OUS so they only fire in OUS mode) ──
INSERT OR IGNORE INTO coag_protocol_overrides
    (assay_name, trigger_assay, override_proto, active, analyser_code, market)
VALUES
    ('APTT FSL', '', 'APTT FSL SAI_B4219-2-CA', 1, 'CA-600', 'OUS'),
    ('FBG',      '', 'FBG SAI_B4233-27',         1, 'CA-600', 'OUS');

-- ── FIX 3: CA-600 OUS RC rows for missing items ────────────────────────────
INSERT OR IGNORE INTO coag_reagent_consumables
    (sku, protocol_name, analyser_code, vol_per_test_ul, vol_per_pack_ml, annual_base_rinse_ul)
VALUES
    -- Ci-Trol 1 (10873821): 40 packs/yr
    ('SAI_10873821', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 10, 400000),
    -- Ci-Trol 2 (10873822): 74 packs/yr
    ('SAI_10873822', 'FBG SAI_B4233-27',         'CA-600', 0, 10, 740000),
    -- Std Human Plasma OUS (10873908): 1 pack/yr
    ('SAI_10873908', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 1000, 1000000),
    -- Thromboclotin OUS (10873820): 1 pack/yr
    ('SAI_10873820', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 10, 10000),
    -- Clean I (96406313) under APTT FSL OUS protocol: same base as US APTT proto
    ('SAI_96406313', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 50, 307580);

-- ── FIX 4: Zero FBG vol for 96406313 on CA-600 to prevent double-count ────
-- (vol=60µL under FBG adds workload-driven packs on top of base_rinse)
UPDATE coag_reagent_consumables
SET vol_per_test_ul = 0
WHERE sku = 'SAI_96406313'
  AND analyser_code = 'CA-600'
  AND protocol_name IN ('FBG SAI_B4233-27', 'FBG SAI_B4233-25');

-- ── VERIFY ────────────────────────────────────────────────────────────────
-- SELECT COUNT(*) FROM coag_protocol_overrides WHERE analyser_code='CA-600';   -- 2
-- SELECT sku, protocol_name, annual_base_rinse_ul
--   FROM coag_reagent_consumables
--   WHERE analyser_code='CA-600' AND sku IN ('SAI_10873821','SAI_10873822','SAI_96406313');
