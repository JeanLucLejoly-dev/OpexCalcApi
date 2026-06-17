"""
seed_fixed_consumables.py
=========================
Seeds consumables that are always included in Salesforce/Apttus bundles
at a fixed quantity but are absent from the COAG_ALL.xlsm workbook.

These were identified by cross-referencing the validation CSV against all
four uploaded workbooks — none of the four workbooks contain these mat numbers.
They are hardcoded Salesforce product items that ship with every quote for
their respective instrument family.

Items seeded
------------
  CW742798  qty=1   CA-series (CA-600, CA-620 → CA-600, CA-660)
                    Appears on every CA bundle regardless of assay or workload.
                    Instrument codes: 720065742 (CA-660), 720065986 (CA-620/600),
                                      720076531 (CA-600).

  CC907148  qty=2   CS-series + CN-series (CS-2500, CS-5100, CN-6000, CN-6500)
                    Appears on every CS/CN bundle.
                    NOT present on CA bundles.

  AW152784  qty=12  CS-5100 ONLY
                    Appears on every CS-5100 bundle, always qty=12.

  CR323182  qty=12  CS-2500 ONLY
                    Appears on primary CS-2500 bundles, always qty=12.
                    (Backup/satellite CS-2500 lines show qty=1 — those are
                     handled as a separate backup-instrument product in CPQ.)

Usage
-----
    python seed_fixed_consumables.py

Or call from another script:
    from seed_fixed_consumables import seed_fixed_consumables
    seed_fixed_consumables(app)
"""

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))


FIXED_CONSUMABLES = [
    # ── CA-series ─────────────────────────────────────────────────────────────
    {
        'mat_number':        'CW742798',
        'sku':               'SAI_CW742798',
        'product_description': 'CA Fixed Consumable (CW742798)',
        'instrument_category': 'coagulation',
        'instrument_family': 'CA',          # CA-600 and CA-660
        'consumable_type':   'accessory',
        'scaling_rule':      'fixed',
        'vol_per_pack_units': 1,
        'notes':             'Fixed qty=1 on all CA-series bundles. '
                             'Source: Salesforce CPQ — not in XLSM workbook.',
    },

    # ── CS/CN-series ──────────────────────────────────────────────────────────
    {
        'mat_number':        'CC907148',
        'sku':               'SAI_CC907148',
        'product_description': 'CS/CN Fixed Consumable (CC907148)',
        'instrument_category': 'coagulation',
        'instrument_family': 'CS_CN',       # CS-2500, CS-5100, CN-6000, CN-6500
        'consumable_type':   'accessory',
        'scaling_rule':      'fixed',
        'vol_per_pack_units': 2,             # always qty=2 per bundle
        'notes':             'Fixed qty=2 on all CS/CN-series bundles (not CA). '
                             'Source: Salesforce CPQ — not in XLSM workbook.',
    },

    # ── CS-5100 only ──────────────────────────────────────────────────────────
    {
        'mat_number':        'AW152784',
        'sku':               'SAI_AW152784',
        'product_description': 'CS-5100 Fixed Consumable (AW152784)',
        'instrument_category': 'coagulation',
        'instrument_family': 'CS',
        'consumable_type':   'accessory',
        'scaling_rule':      'fixed',
        'vol_per_pack_units': 12,            # always qty=12
        'notes':             'Fixed qty=12 on CS-5100 bundles only. '
                             'Source: Salesforce CPQ — not in XLSM workbook.',
    },

    # ── CS/CN-series Standard Human Plasma calibrator ────────────────────────
    # qty=1 on all CS/CN bundles (analyser-wide calibration standard)
    # qty=2 when any factor assay (replications>1) is present in the bundle
    # This is handled by special logic in the engine.
    {
        'mat_number':        '10873907',
        'sku':               'SAI_ORKL17',
        'product_description': 'Standard Human Plasma (10x1mL)',
        'instrument_category': 'coagulation',
        'instrument_family': 'CS_CN',
        'consumable_type':   'calibrator',
        'scaling_rule':      'fixed',
        'vol_per_pack_units': 1,            # base qty=1; engine adds 2nd pack for factor assays
        'notes':             'Analyser-wide calibrator for CS/CN series. '
                             'qty=1 routine; qty=2 when factor assay (replications>1) present. '
                             'Source: Reagent Master BV area R7. Not in XLSM output formula '
                             '(seeded via non-SUK sheet).',
    },

    # ── CS-2500 only ──────────────────────────────────────────────────────────
    {
        'mat_number':        'CR323182',
        'sku':               'SAI_CR323182',
        'product_description': 'CS-2500 Fixed Consumable (CR323182)',
        'instrument_category': 'coagulation',
        'instrument_family': 'CS',
        'consumable_type':   'accessory',
        'scaling_rule':      'fixed',
        'vol_per_pack_units': 12,            # always qty=12 on primary bundles
        'notes':             'Fixed qty=12 on CS-2500 primary bundles. '
                             'Source: Salesforce CPQ — not in XLSM workbook.',
    },
]


def seed_fixed_consumables(app=None):
    if app is None:
        from app import create_app
        app = create_app()

    with app.app_context():
        from app import db
        from app.models import Consumable

        inserted = 0
        skipped  = 0

        for row in FIXED_CONSUMABLES:
            existing = Consumable.query.filter_by(mat_number=row['mat_number']).first()
            if existing:
                skipped += 1
                print(f"  SKIP  {row['mat_number']} — already in DB")
                continue

            c = Consumable(
                mat_number          = row['mat_number'],
                sku                 = row['sku'],
                product_name        = row.get('product_description', row['mat_number']),
                product_description = row.get('product_description', ''),
                instrument_category = row['instrument_category'],
                instrument_family   = row.get('instrument_family', ''),
                consumable_type     = row['consumable_type'],
                scaling_rule        = row['scaling_rule'],
                vol_per_pack_units  = row['vol_per_pack_units'],
                notes               = row.get('notes', ''),
            )
            db.session.add(c)
            inserted += 1
            print(f"  ADD   {row['mat_number']}  qty={row['vol_per_pack_units']}"
                  f"  family={row.get('instrument_family','?')}"
                  f"  — {row.get('product_description','')}")

        db.session.commit()
        print(f"\nDone: {inserted} inserted, {skipped} already existed.")
        return inserted, skipped


# ── Engine hook ───────────────────────────────────────────────────────────────
# The coag_general engine must output these for every bundle.
# They are not driven by assay/workload — they are always output once per
# instrument family at their fixed vol_per_pack_units quantity.
#
# How the engine uses them:
#   For each Consumable with scaling_rule='fixed' and instrument_family set,
#   the engine checks whether the active analyser_code belongs to that family:
#
#     CA family  → analyser in ('CA-600', 'CA-660')
#     CS family  → analyser in ('CS-2500', 'CS-5100', 'CS-2400', 'CS-1600')
#     CN family  → analyser in ('CN-3000', 'CN-3500', 'CN-6000', 'CN-6500')
#     CS_CN family → CS or CN
#
#   The fixed qty = vol_per_pack_units (no calculation needed).
#
# NOTE: AW152784 and CR323182 are CS-family but only apply to specific models.
#   The engine needs to check mat_number specifically:
#     AW152784  → CS-5100 only
#     CR323182  → CS-2500 only
#   This is encoded in INSTRUMENT_OVERRIDES below and used by the engine patch.

INSTRUMENT_OVERRIDES = {
    'SAI_AW152784': ('CS-5100',),
    'SAI_CR323182': ('CS-2500',),
    # SAI_ORKL17 applies to all CS_CN — handled separately in engine (factor-aware qty)
}

FAMILY_TO_ANALYSERS = {
    'CA':    ('CA-600', 'CA-660'),
    'CS':    ('CS-1600', 'CS-2400', 'CS-2500', 'CS-5100'),
    'CN':    ('CN-3000', 'CN-3500', 'CN-6000', 'CN-6500'),
    'CS_CN': ('CS-1600', 'CS-2400', 'CS-2500', 'CS-5100',
              'CN-3000', 'CN-3500', 'CN-6000', 'CN-6500'),
}


if __name__ == '__main__':
    seed_fixed_consumables()
