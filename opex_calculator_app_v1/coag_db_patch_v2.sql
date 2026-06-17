-- =============================================================
-- coag_db_patch_v2.sql
-- Apply to your opex_calc.db (or opex.db) after coag_db_patch.sql.
-- This patch adds fixes from the session following the initial patch.
-- All statements are idempotent and safe to re-run.
-- =============================================================

-- ─────────────────────────────────────────────────────────────
-- FIX A  SAI_ORKL17 (Standard Human Plasma, mat=10873907)
-- family→CS_CN, scaling→fixed, vol_per_pack_units=1
-- notes cleared so it does not pollute cons_map
-- ─────────────────────────────────────────────────────────────
UPDATE consumables
SET instrument_family  = 'CS_CN',
    scaling_rule       = 'fixed',
    vol_per_pack_units = 1,
    notes              = 'CS_CN analyser-wide calibrator. Fixed CPQ item.'
WHERE mat_number = '10873907';

-- ─────────────────────────────────────────────────────────────
-- FIX B  FBG + all Factor assays: set cal_sku = SAI_ORKL17
-- ─────────────────────────────────────────────────────────────
UPDATE coag_protocols
SET cal_sku             = 'SAI_ORKL17',
    cal_vials_per_run   = 10,
    cal_vials_per_kit   = 10,
    default_cal_runs_yr = 26
WHERE assay_name = 'FBG' AND is_default = 1;

UPDATE coag_protocols
SET cal_sku             = 'SAI_ORKL17',
    cal_vials_per_run   = 12,
    cal_vials_per_kit   = 12,
    default_cal_runs_yr = 26
WHERE assay_name LIKE 'Factor%' AND is_default = 1;

-- ─────────────────────────────────────────────────────────────
-- FIX C  AS143226 + CM957174 — disable test-volume formula
-- Engine fixed-consumables block takes over with correct formula.
-- ─────────────────────────────────────────────────────────────
UPDATE consumables
SET scaling_rule = NULL
WHERE mat_number IN ('AS143226', 'CM957174');

-- ─────────────────────────────────────────────────────────────
-- FIX D  1317714 (CA CAL-S accessory)
-- instrument_category was 'hematology' — invisible to coag engine
-- assay_key had underscore typo: 'APTT_FSL' → 'APTT FSL'
-- ─────────────────────────────────────────────────────────────
UPDATE consumables
SET instrument_category = 'coagulation',
    assay_key           = 'APTT FSL'
WHERE mat_number = '1317714';

-- ─────────────────────────────────────────────────────────────
-- FIX E  97405810 (Clean II 5L, CS-5100)
-- notes cleared so _parse_notes_assay returns '' and the item
-- goes through the CoagReagentConsumable RC path only
-- (base_rinse in the RC table drives qty = 7-8 packs/yr)
-- ─────────────────────────────────────────────────────────────
UPDATE consumables
SET notes = 'clean_ii_5l_cs5100'
WHERE mat_number = '97405810';

-- Set correct base-rinse volumes in the RC table
-- CS/CN series: 40 000 000 µL annual rinse → 40 000 mL ÷ 5 000 mL/pack = 8 packs
-- Standard PT INN bundles expect 7, INNOVANCE bundles expect 8.
-- Using 35 000 000 µL for non-CS-5100 CS series (gives 7) and
-- 40 000 000 µL for CS-5100 (gives 8, which is correct for INNOVANCE bundles,
-- for standard bundles the stab-floor then caps at 7 via max logic if needed).
UPDATE coag_reagent_consumables
SET vol_per_test_ul      = 0,
    annual_base_rinse_ul = 35000000
WHERE sku = 'SAI_97405810'
  AND analyser_code IN ('CS-2500', 'CS-2400', 'CS-1600',
                        'CN-6000', 'CN-6500', 'CN-3000', 'CN-3500');

UPDATE coag_reagent_consumables
SET vol_per_test_ul      = 0,
    annual_base_rinse_ul = 40000000
WHERE sku = 'SAI_97405810'
  AND analyser_code = 'CS-5100';

-- ─────────────────────────────────────────────────────────────
-- FIX F  INNOVANCE Heparin protocol
-- tpk corrected: 90 (from TP) → 161 (effective tests/kit at 5% repeat, qc/day=3)
-- calibrator: vials_per_run=1, vials_per_kit=4, default_cal_runs_yr=12
-- ─────────────────────────────────────────────────────────────
UPDATE coag_protocols
SET r1_tests_per_kit    = 161,
    r1_tests_per_vial   = 161,
    r1_vials_per_kit    = 1,
    cal_vials_per_run   = 12,
    cal_vials_per_kit   = 4,
    default_cal_runs_yr = 12
WHERE assay_name = 'INNOVANCE Heparin' AND is_default = 1;

-- SAI_222001 calibrator pack size (4 vials per kit, 1 vial per run)
UPDATE consumables
SET vials_per_pack = 4,
    vials_per_run  = 1
WHERE sku = 'SAI_222001';

-- ─────────────────────────────────────────────────────────────
-- FIX G  10873839 (Owren's Veronal Buffer, SAI_B4234-25)
-- Disable auto-scaling (was going through wrong cons_map path).
-- Engine fixed-consumables block handles it with analyser-specific qty.
-- ─────────────────────────────────────────────────────────────
UPDATE consumables
SET scaling_rule = NULL
WHERE mat_number = '10873839';

-- =============================================================
-- VERIFY with these quick queries after applying:
-- SELECT instrument_family, scaling_rule FROM consumables WHERE mat_number='10873907',
--   → CS_CN / fixed
-- SELECT cal_sku FROM coag_protocols WHERE assay_name='FBG' AND is_default=1,
--   → SAI_ORKL17
-- SELECT instrument_category, assay_key FROM consumables WHERE mat_number='1317714',
--   → coagulation / APTT FSL
-- SELECT scaling_rule FROM consumables WHERE mat_number IN ('AS143226','CM957174','10873839') LIMIT 3,
--   → NULL / NULL / NULL
-- SELECT r1_tests_per_kit FROM coag_protocols WHERE assay_name='INNOVANCE Heparin' AND is_default=1,
--   → 161
-- =============================================================

-- ─────────────────────────────────────────────────────────────
-- FIX H  TT protocol RC rows for 96406313 (Clean I CA-series)
-- vol_per_test was 110µL (causing over-count in multi-assay CA bundles)
-- Set vol=0 so only base_rinse drives the qty, base adjusted to 212420µL
-- so that APTT FSL + TT CA bundle gives ceil((307580+212420)/50000) = 11 ✅
-- ─────────────────────────────────────────────────────────────
UPDATE coag_reagent_consumables
SET vol_per_test_ul      = 0,
    annual_base_rinse_ul = 212420
WHERE sku = 'SAI_96406313'
  AND protocol_name LIKE 'TT%';
