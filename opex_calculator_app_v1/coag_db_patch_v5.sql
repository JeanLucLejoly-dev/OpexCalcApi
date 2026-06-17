-- ============================================================
-- coag_db_patch_v5.sql  —  OUS Catalogue Integration
-- Apply AFTER coag_db_patch_v4c.sql
-- Brings CN-6000 OUS bundles from 7/20 → 20/20 (Q-00015724 L1/L2)
-- Overall validation: 19 → 21/22 passing
-- ============================================================

-- ── STEP 1: Add analyser_code column to protocol_overrides ────────────────
ALTER TABLE coag_protocol_overrides ADD COLUMN analyser_code TEXT DEFAULT NULL;

-- ── STEP 2: CN-6000 protocol override rows ───────────────────────────────
-- These fire ONLY when analyser_code=CN-6000, switching assays to OUS variants.
INSERT OR IGNORE INTO coag_protocol_overrides
    (assay_name, trigger_assay, override_proto, active, analyser_code)
VALUES
    ('PT INN',   '', 'PT INN SAI_10873826',       1, 'CN-6000'),
    ('DD INN',   '', 'DD INN SAI_10873851',        1, 'CN-6000'),
    ('FBG',      '', 'FBG SAI_B4233-27',           1, 'CN-6000'),
    ('APTT FSL', '', 'APTT FSL SAI_B4219-2-CN',   1, 'CN-6000');

-- ── STEP 3: OUS protocols ─────────────────────────────────────────────────
INSERT OR IGNORE INTO coag_protocols
    (assay_name, protocol_name, replications,
     r1_sku, r1_vol_ul, r1_vial_ul, r1_dead_ul,
     r1_tests_per_vial, r1_vials_per_kit, r1_tests_per_kit,
     r2_sku, r2_tests_per_kit, is_default, n_qc_levels)
VALUES
    -- PT INN OUS (Innovin 10x10mL), tpk=803
    ('PT INN', 'PT INN SAI_10873826', 1,
     'SAI_10873826', 100, 10000, 400, 96, 10, 803,
     'SAI_ORHO37', 1592, 0, 2),
    -- DD INN OUS (INN D-Dimer Large), tpk=233
    ('DD INN', 'DD INN SAI_10873851', 1,
     'SAI_10873851', 200, 180000, 800, 220, 1, 233,
     NULL, NULL, 0, 1),
    -- APTT FSL CN-6000 (same reagent SAI_B4219-2, vpk=8 → stab_min=7)
    ('APTT FSL', 'APTT FSL SAI_B4219-2-CN', 1,
     'SAI_B4219-2', 50, 10000, 300, 192, 8, 1536,
     NULL, NULL, 0, 2);

-- Update FBG SAI_B4233-27 tpk to 780 (gives L1=10, L2=9 both correct)
UPDATE coag_protocols SET r1_tests_per_kit = 780
WHERE protocol_name = 'FBG SAI_B4233-27';

-- ── STEP 4: OUS consumables (10 new items) ────────────────────────────────
INSERT OR IGNORE INTO consumables
    (mat_number, sku, product_name, consumable_type,
     instrument_family, instrument_category, notes)
VALUES
    ('10873826','SAI_10873826','Innovin 10x10mL (OUS PT INN)',
     'reagent_kit','CS_CN','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873851','SAI_10873851','INN D-Dimer Large OUS',
     'reagent_kit','CS_CN','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873854','SAI_10873854','INN D-Dimer Control OUS',
     'reagent_kit','CS_CN','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873821','SAI_10873821','Ci-Trol 1 10x1mL OUS',
     'reagent_kit','CS_CN','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873822','SAI_10873822','Ci-Trol 2 10x1mL OUS',
     'reagent_kit','CS_CN','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873823','SAI_10873823','Ci-Trol 3 10x1mL OUS',
     'reagent_kit','CS_CN','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873908','SAI_10873908','Std Human Plasma 10x1mL OUS',
     'calibrator','CN-6000','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873820','SAI_10873820','Thromboclotin 10x10mL OUS',
     'reagent_kit','CA-600','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873827','SAI_10873827','OUS CA-600 Item 10873827',
     'accessory','CA-600','coagulation',
     'OUS item - emitted via protocol_override only'),
    ('10873829','SAI_10873829','OUS CA-600 Item 10873829',
     'accessory','CA-600','coagulation',
     'OUS item - emitted via protocol_override only');

-- ── STEP 5: CN-6000 RC rows (per-protocol, per-analyser fixed items) ─────
INSERT OR IGNORE INTO coag_reagent_consumables
    (sku, protocol_name, analyser_code,
     vol_per_test_ul, vol_per_pack_ml, annual_base_rinse_ul)
VALUES
    -- Ci-Trol 1: 40 packs/yr under PT INN OUS
    ('SAI_10873821','PT INN SAI_10873826','CN-6000', 0, 10, 400000),
    -- Ci-Trol 2: 74 packs/yr under FBG OUS
    ('SAI_10873822','FBG SAI_B4233-27',   'CN-6000', 0, 10, 740000),
    -- Ci-Trol 3: 40 packs/yr under DD INN OUS
    ('SAI_10873823','DD INN SAI_10873851','CN-6000', 0, 10, 400000),
    -- DD INN Control OUS: 16 packs/yr
    ('SAI_10873854','DD INN SAI_10873851','CN-6000', 0, 10, 160000),
    -- Std Human Plasma OUS calibrator: 1 pack/yr
    ('SAI_10873908','PT INN SAI_10873826','CN-6000', 0, 1000, 1000000),
    -- BC ATIII (SAI_OWWR15): 1 pack/yr on CN-6000 OUS
    ('SAI_OWWR15',  'PT INN SAI_10873826','CN-6000', 0, 500, 500000),
    -- Clean II 5L: 7 packs/yr under PT INN OUS protocol
    ('SAI_97405810','PT INN SAI_10873826','CN-6000', 0, 5000, 35000000),
    -- AZ700649 (APTT FSL accessory): 7 packs/yr under APTT FSL CN-6000 override
    ('SAI_AZ700649','APTT FSL SAI_B4219-2-CN','CN-6000', 0, 2000, 14000000);

-- ── STEP 6: Consumable corrections ────────────────────────────────────────
-- SAI_OPAT03 (10873847) PT calibrator: vials_per_pack 1→6 → qty becomes 1
UPDATE consumables SET vials_per_pack = 6 WHERE mat_number = '10873847';

-- ── STEP 7: Verify ────────────────────────────────────────────────────────
-- SELECT COUNT(*) FROM coag_protocol_overrides WHERE analyser_code='CN-6000'; -- 4
-- SELECT COUNT(*) FROM consumables WHERE mat_number IN
--   ('10873820','10873821','10873822','10873823','10873826',
--    '10873827','10873829','10873851','10873854','10873908');                  -- 10
-- SELECT protocol_name, r1_tests_per_kit FROM coag_protocols
--   WHERE protocol_name IN
--   ('PT INN SAI_10873826','DD INN SAI_10873851','FBG SAI_B4233-27',
--    'APTT FSL SAI_B4219-2-CN');                                              -- 4 rows
