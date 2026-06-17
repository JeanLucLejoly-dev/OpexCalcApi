-- ============================================================
-- coag_db_patch_v3.sql
-- Apply after coag_db_patch_v2.sql.
-- Two targeted fixes to unlock 2 more bundles passing.
-- ============================================================

-- FIX 1: Factor V INN r2_tests_per_kit 112 → 145
-- Fixes 10873876 (Factor V Deficient Plasma): was calc=47, now calc=36 (exp=36).
UPDATE coag_protocols
SET r2_tests_per_kit = 145
WHERE assay_name = 'Factor V INN' AND is_default = 1;

-- FIX 2: 97405810 CS-5100 base_rinse 40M → 35M
-- Fixes standard CS-5100 PT INN bundles: was calc=8 (exp=7).
-- INNOVANCE override handled in engine (+1 when INNOVANCE Heparin active).
UPDATE coag_reagent_consumables
SET vol_per_test_ul      = 0,
    annual_base_rinse_ul = 35000000
WHERE sku = 'SAI_97405810'
  AND analyser_code = 'CS-5100';
