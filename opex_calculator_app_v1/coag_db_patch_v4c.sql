-- ============================================================
-- coag_db_patch_v4c.sql  —  fixes the active=NULL problem
-- Apply this after v4b (or on top of v4/v4b)
-- ============================================================

-- Fix protocol_overrides active column (was NULL due to INSERT not setting it)
UPDATE coag_protocol_overrides SET active = 1 WHERE active IS NULL;

-- Remove duplicate rows (keep only the 3 with lowest ids)
DELETE FROM coag_protocol_overrides
WHERE id NOT IN (
    SELECT MIN(id)
    FROM coag_protocol_overrides
    GROUP BY assay_name, trigger_assay, override_proto
);

-- Remove duplicate base items (keep only the 4 with lowest ids)
DELETE FROM coag_cs5100_base_items
WHERE id NOT IN (
    SELECT MIN(id)
    FROM coag_cs5100_base_items
    GROUP BY sku
);

-- Verify
-- SELECT COUNT(*) FROM coag_protocol_overrides;   -- should be 3
-- SELECT COUNT(*) FROM coag_cs5100_base_items;    -- should be 4
-- SELECT id, assay_name, active FROM coag_protocol_overrides;
