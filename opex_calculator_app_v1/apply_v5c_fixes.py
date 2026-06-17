#!/usr/bin/env python3
"""
apply_v5c_fixes.py  —  Apply all outstanding DB fixes to opex.db
Run from opex_calculator_app directory: python apply_v5c_fixes.py

This script is idempotent — safe to run multiple times.
Each fix checks current state before acting.
"""
import sqlite3, math, sys

con = sqlite3.connect("opex.db")
con.row_factory = sqlite3.Row

def col_exists(table, col):
    cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
    return col in cols

# ── FIX 1: AZ700649 over-count on CN-6000 ─────────────────────────────────
# FBG SAI_B4233-25 vol=1000µL was double-counting with the APTT base_rinse row.
con.execute("""
    UPDATE coag_reagent_consumables
    SET vol_per_test_ul = 0
    WHERE sku = 'SAI_AZ700649'
      AND protocol_name = 'FBG SAI_B4233-25'
      AND analyser_code = 'CN-6000'
""")
print(f"FIX 1  – AZ700649 FBG/CN-6000 vol zeroed: {con.total_changes} row(s)")

# ── FIX 2: Add missing columns if not yet present ─────────────────────────
for table, col, defval in [
    ('instruments',              'market', "'BOTH'"),
    ('consumables',              'market', "'BOTH'"),
    ('coag_protocols',           'market', "'BOTH'"),
    ('coag_protocol_overrides',  'market', "'BOTH'"),
    ('coag_protocol_overrides',  'analyser_code', 'NULL'),
]:
    if not col_exists(table, col):
        con.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT DEFAULT {defval}")
        print(f"FIX 2  – Added {table}.{col}")
    else:
        print(f"FIX 2  – {table}.{col} already exists, skipping ALTER")

# ── FIX 3: Mark instruments market ────────────────────────────────────────
con.execute("UPDATE instruments SET market='OUS' WHERE code IN ('CN-3000','CN-3500','CN-6000','CN-6500')")
print(f"FIX 3  – CN instruments market=OUS: {con.total_changes} row(s)")

# ── FIX 4: Mark consumables market ────────────────────────────────────────
ous_mats = (
    '10873906','10873845','10873835','10873854','10873851','10873850',
    '10873826','10873825','10873824','10873821','10873822','10873823',
    '10873873','10873890','10873847','10873908','10873887','10873886',
    '10873888','10873897','10873923','10873924','10873875','10873938',
    '10873939','10873943','10873896','10873917','10873918','10873920',
    '10873919','10873867','10873940','10873941','10873857','10873856',
    '10873922','10873858','10873916','10873848','10873864','10873866',
    '10873820','10873827','10873829',
)
us_mats = (
    '10873933','10873934','10873932','10873852','10873853','10873930',
    '10873910','10873909','10873876','10873903','10873904','10873902',
    '10874080','10873921','10873855','10873926','10873927','10873929',
    '10873928','10873865','10873936','10873935','10873874','10873891',
    '10873907','10873931',
)
ph = lambda lst: ','.join('?'*len(lst))
con.execute(f"UPDATE consumables SET market='OUS' WHERE mat_number IN ({ph(ous_mats)})", ous_mats)
print(f"FIX 4  – OUS consumables: {con.total_changes} row(s)")
con.execute(f"UPDATE consumables SET market='US'  WHERE mat_number IN ({ph(us_mats)})",  us_mats)
print(f"FIX 4  – US  consumables: {con.total_changes} row(s)")

# ── FIX 5: Fix 10873827/829 instrument_family (prevent double-emit) ────────
con.execute("""
    UPDATE consumables SET instrument_family = 'coag'
    WHERE mat_number IN ('10873827','10873829')
      AND instrument_family = 'CA-600'
""")
print(f"FIX 5  – 10873827/829 family CA-600→coag: {con.total_changes} row(s)")

# ── FIX 6: Mark coag_protocols market ─────────────────────────────────────
con.execute("""
    UPDATE coag_protocols SET market = 'OUS'
    WHERE r1_sku IN (
        'SAI_10873826','SAI_10873851','SAI_B4233-15','SAI_OPAT03',
        'SAI_OUHP49','SAI_OUHP29','SAI_OUIA15','SAI_OWSU11',
        'SAI_OPHL03','SAI_OPAB03'
    )
    OR protocol_name LIKE '%SAI_B4219-2-CN%'
    OR protocol_name LIKE '%SAI_B4219-2-CA%'
""")
print(f"FIX 6  – OUS protocols: {con.total_changes} row(s)")

# ── FIX 7: CA-600 OUS protocol overrides ──────────────────────────────────
for assay, proto in [('APTT FSL','APTT FSL SAI_B4219-2-CA'), ('FBG','FBG SAI_B4233-27')]:
    exists = con.execute(
        "SELECT id FROM coag_protocol_overrides WHERE assay_name=? AND analyser_code='CA-600'",
        (assay,)
    ).fetchone()
    if not exists:
        con.execute("""
            INSERT INTO coag_protocol_overrides
                (assay_name, trigger_assay, override_proto, active, analyser_code, market)
            VALUES (?, '', ?, 1, 'CA-600', 'OUS')
        """, (assay, proto))
        print(f"FIX 7  – CA-600 override inserted: {assay} → {proto}")
    else:
        print(f"FIX 7  – CA-600 override already exists: {assay}")

# ── FIX 8: Mark existing CN-6000 overrides as OUS ─────────────────────────
con.execute("""
    UPDATE coag_protocol_overrides SET market = 'OUS'
    WHERE analyser_code IN ('CN-6000','CN-3000','CN-3500','CN-6500','CA-600')
       OR override_proto LIKE '%SAI_B4219-2-CN%'
       OR override_proto LIKE '%SAI_B4219-2-CA%'
       OR override_proto LIKE '%SAI_10873826%'
       OR override_proto LIKE '%SAI_10873851%'
""")
print(f"FIX 8  – OUS overrides marked: {con.total_changes} row(s)")

# ── FIX 9: CA-600 OUS RC rows ─────────────────────────────────────────────
rc_rows = [
    ('SAI_10873821', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 10,     400000),
    ('SAI_10873822', 'FBG SAI_B4233-27',         'CA-600', 0, 10,     740000),
    ('SAI_10873908', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 1000,  1000000),
    ('SAI_10873820', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 10,      10000),
    ('SAI_96406313', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 50,     307580),
    ('SAI_10873827', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 10,      10000),
    ('SAI_10873829', 'APTT FSL SAI_B4219-2-CA', 'CA-600', 0, 10,      10000),
]
for sku, proto, an, vol, pack, base in rc_rows:
    exists = con.execute(
        "SELECT id FROM coag_reagent_consumables WHERE sku=? AND protocol_name=? AND analyser_code=?",
        (sku, proto, an)
    ).fetchone()
    if not exists:
        con.execute("""
            INSERT INTO coag_reagent_consumables
                (sku, protocol_name, analyser_code, vol_per_test_ul, vol_per_pack_ml, annual_base_rinse_ul)
            VALUES (?,?,?,?,?,?)
        """, (sku, proto, an, vol, pack, base))
        packs = math.ceil(base / (pack*1000)) if base else 0
        print(f"FIX 9  – Inserted RC: {sku} → {packs} packs on {an} OUS")
    else:
        print(f"FIX 9  – RC already exists: {sku}/{proto}/{an}")

# ── FIX 10: Zero FBG vol for 96406313 on CA-600 ───────────────────────────
con.execute("""
    UPDATE coag_reagent_consumables
    SET vol_per_test_ul = 0
    WHERE sku = 'SAI_96406313'
      AND analyser_code = 'CA-600'
      AND protocol_name IN ('FBG SAI_B4233-27', 'FBG SAI_B4233-25')
""")
print(f"FIX 10 – 96406313 FBG vol zeroed CA-600: {con.total_changes} row(s)")

con.commit()
con.close()
print("\n✅ All fixes applied successfully.")
print("   Next: copy coag_general.py to app/calculator/engines/ and restart Flask.")
