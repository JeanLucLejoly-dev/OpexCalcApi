-- ============================================================
-- coag_db_patch_v5b.sql  —  Market column (US / OUS / BOTH)
-- Derived directly from SAI X-Ref col B and col F in COAG_ALL.xlsm
-- Apply after coag_db_patch_v5.sql
-- ============================================================

-- ── STEP 1: Add market column to consumables ─────────────────────────────
ALTER TABLE consumables ADD COLUMN market TEXT NOT NULL DEFAULT 'BOTH';

-- ── STEP 2: OUS-only items (_OUS_SYS in col B or col F of SAI X-Ref) ─────
UPDATE consumables SET market = 'OUS' WHERE mat_number IN (
    '10873906', '10873845', '10873835', '10873854', '10873851', '10873850',
    '10873826', '10873825', '10873824', '10873821', '10873822', '10873823',
    '10873873', '10873890', '10873847', '10873908', '10873887', '10873886',
    '10873888', '10873897', '10873923', '10873924', '10873875', '10873938',
    '10873939', '10873943', '10873896', '10873917', '10873918', '10873920',
    '10873919', '10873867', '10873940', '10873941', '10873857', '10873856',
    '10873922', '10873858', '10873916', '10873848', '10873864', '10873866',
    '10873820'
);

-- ── STEP 3: US-only items (_US_SYS in col B of SAI X-Ref) ────────────────
UPDATE consumables SET market = 'US' WHERE mat_number IN (
    '10873933', '10873934', '10873932', '10873852', '10873853', '10873930',
    '10873910', '10873909', '10873876', '10873903', '10873904', '10873902',
    '10874080', '10873921', '10873855', '10873926', '10873927', '10873929',
    '10873928', '10873865', '10873936', '10873935', '10873874', '10873891',
    '10873907', '10873931'
);
-- Everything else stays DEFAULT 'BOTH'

-- ── STEP 4: Add market column to coag_protocols ───────────────────────────
ALTER TABLE coag_protocols ADD COLUMN market TEXT NOT NULL DEFAULT 'BOTH';

-- OUS protocols (use OUS reagent SKUs as r1)
UPDATE coag_protocols SET market = 'OUS'
WHERE r1_sku IN (
    'SAI_10873826', 'SAI_10873851', 'SAI_B4233-15', 'SAI_OPAT03',
    'SAI_OUHP49',   'SAI_OUHP29',   'SAI_OUIA15',   'SAI_OWSU11',
    'SAI_OPHL03',   'SAI_OPAB03'
)
OR protocol_name LIKE '%SAI_B4219-2-CN%'
OR protocol_name LIKE '%SAI_B4219-2-CA%';

-- US protocols (use US-only reagent SKUs as r1)
UPDATE coag_protocols SET market = 'US'
WHERE r1_sku IN (
    'SAI_B4212-50',  'SAI_B4212-100', 'SAI_DADEINNO10x4',
    'SAI_10873852',  'SAI_OPBP07',    'SAI_221013',
    'SAI_OPFH05',    'SAI_10873909',  'SAI_ORSM19',
    'SAI_10873903',  'SAI_OQGP17',    'SAI_OQGR13',
    'SAI_OUBD37',    'SAI_OPGL03',    'SAI_OPDY03',
    'SAI_ORKL17',    'SAI_OUHP49',    'SAI_ORKE41'
)
AND market != 'OUS';  -- don't override OUS-only already set

-- ── STEP 5: Add market column to coag_protocol_overrides ──────────────────
ALTER TABLE coag_protocol_overrides ADD COLUMN market TEXT NOT NULL DEFAULT 'BOTH';

-- Mark CN-6000 and any future CA-600 OUS overrides as OUS
UPDATE coag_protocol_overrides SET market = 'OUS'
WHERE analyser_code IN ('CN-6000', 'CA-600')
   OR override_proto LIKE '%SAI_B4219-2-CN%'
   OR override_proto LIKE '%SAI_B4219-2-CA%'
   OR override_proto LIKE '%SAI_10873826%'
   OR override_proto LIKE '%SAI_10873851%';

-- ── VERIFY ────────────────────────────────────────────────────────────────
-- SELECT market, COUNT(*) FROM consumables GROUP BY market;
-- → BOTH: ~71, OUS: ~43, US: ~26
-- SELECT market, COUNT(*) FROM coag_protocols GROUP BY market;
-- SELECT market, COUNT(*) FROM coag_protocol_overrides GROUP BY market;

-- ── STEP 6: Add market column to instruments table ────────────────────────
ALTER TABLE instruments ADD COLUMN market TEXT NOT NULL DEFAULT 'BOTH';

-- CN-series are OUS-only instruments (LATAM/Canada)
UPDATE instruments SET market = 'OUS'
WHERE code IN ('CN-3000', 'CN-3500', 'CN-6000', 'CN-6500');
-- CS/CA series stay 'BOTH' (available in US and OUS markets)

-- ── STEP 7: Fill in any OUS consumables missing from the table ────────────
-- These are OUS items from SAI X-Ref that may not yet exist as rows.
-- INSERT OR IGNORE is safe to run multiple times.
INSERT OR IGNORE INTO consumables
    (mat_number, sku, product_name, consumable_type,
     instrument_family, instrument_category, market, notes)
VALUES
    ('10873845','SAI_OPAB03',   'vWF Antigen OUS',                 'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873850','SAI_10873850', 'INN D-Dimer Small OUS',           'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873825','SAI_10873825', 'Innovin 10x4mL OUS',              'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873824','SAI_10873824', 'Innovin 12x20mL OUS',             'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873873','SAI_10873873', 'Control Plasma N OUS',            'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873890','SAI_10873890', 'Control Plasma P OUS',            'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873923','SAI_10873923', 'Dabigatran Control OUS',          'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873924','SAI_10873924', 'Dabigatran Standard OUS',         'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873875','SAI_10873875', 'Factor V Def Plasma OUS',         'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873938','SAI_10873938', 'INN Apixaban Control OUS',        'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873939','SAI_10873939', 'INN Apixaban Standard OUS',       'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873943','SAI_10873943', 'INN Edoxaban Control OUS',        'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873896','SAI_10873896', 'INN Edoxaban Standard OUS',       'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873917','SAI_10873917', 'INN Hep LMW Control 1 OUS',      'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873918','SAI_10873918', 'INN Hep LMW Control 2 OUS',      'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873920','SAI_10873920', 'INN Hep UF Control 1 OUS',       'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873919','SAI_10873919', 'INN Hep UF Control 2 OUS',       'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873867','SAI_10873867', 'INN Heparin Calibrator OUS',      'calibrator', 'coag','coagulation','OUS','OUS item'),
    ('10873940','SAI_10873940', 'INN Rivaroxaban Control OUS',     'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873941','SAI_10873941', 'INN Rivaroxaban Standard OUS',    'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873857','SAI_10873857', 'INNOVANCE AT Large OUS',          'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873856','SAI_10873856', 'INNOVANCE AT Small OUS',          'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873922','SAI_10873922', 'INNOVANCE DTI Assay OUS',         'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873858','SAI_10873858', 'INNOVANCE Free PS Ag OUS',        'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873916','SAI_10873916', 'INNOVANCE Heparin OUS',           'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873848','SAI_10873848', 'ProC Ac R Kit OUS',               'reagent_kit','coag','coagulation','OUS','OUS item'),
    ('10873864','SAI_10873864', 'ProC Control OUS',                'qc_control', 'coag','coagulation','OUS','OUS item'),
    ('10873866','SAI_10873866', 'ProC Global OUS',                 'reagent_kit','coag','coagulation','OUS','OUS item');

-- ── VERIFY ────────────────────────────────────────────────────────────────
-- SELECT market, COUNT(*) FROM consumables GROUP BY market;
-- → BOTH: ~351, OUS: ~46, US: ~26
-- SELECT market, COUNT(*) FROM instruments WHERE instrument_category='coagulation' GROUP BY market;
-- → BOTH: 6, OUS: 4
