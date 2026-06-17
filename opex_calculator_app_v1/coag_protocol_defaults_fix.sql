-- ============================================================
-- coag_protocol_defaults_fix.sql
-- ============================================================
-- Replicates the live DB changes made to correct CoagProtocol
-- is_default flags to match the workbook SAI X-Ref col C=DEFAULT.
--
-- Changes:
--   PT INN   : default SAI_DADEINNO10x4 → SAI_B4212-50  (Innovin 10x10mL)
--   APTT FSL : default SAI_B4219-1     → SAI_B4219-2   (Actin FSL 10x10mL)
--   DD INN   : default SAI_10873852    → SAI_OPBP07    (INN D-Dimer Large)
--   TT       : stays   SAI_281007      (only one TT protocol in DB — correct)
--
-- Run against your app SQLite DB:
--   sqlite3 instance\opex_calc.db < coag_protocol_defaults_fix.sql
-- ============================================================

-- PT INN: mark SAI_DADEINNO10x4 as non-default, SAI_B4212-50 as default
UPDATE coag_protocol SET is_default = 0
WHERE assay_name = 'PT INN' AND r1_sku = 'SAI_DADEINNO10x4';

UPDATE coag_protocol SET is_default = 1
WHERE assay_name = 'PT INN' AND r1_sku = 'SAI_B4212-50';

-- APTT FSL: mark SAI_B4219-1 as non-default, SAI_B4219-2 as default
UPDATE coag_protocol SET is_default = 0
WHERE assay_name = 'APTT FSL' AND r1_sku = 'SAI_B4219-1';

UPDATE coag_protocol SET is_default = 1
WHERE assay_name = 'APTT FSL' AND r1_sku = 'SAI_B4219-2';

-- DD INN: mark SAI_10873852 as non-default, SAI_OPBP07 as default
UPDATE coag_protocol SET is_default = 0
WHERE assay_name = 'DD INN' AND r1_sku = 'SAI_10873852';

UPDATE coag_protocol SET is_default = 1
WHERE assay_name = 'DD INN' AND r1_sku = 'SAI_OPBP07';


-- Verify
SELECT assay_name, r1_sku, is_default
FROM coag_protocol
WHERE assay_name IN ('PT INN','APTT FSL','DD INN','TT')
ORDER BY assay_name, is_default DESC;
