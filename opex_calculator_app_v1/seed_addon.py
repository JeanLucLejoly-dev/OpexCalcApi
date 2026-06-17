"""
seed_addon.py
=============
Applies manual DB additions that are not derivable from the XLSM workbooks.
Safe to run multiple times — each entry is upserted by its unique key.

Run after seed_coag.py:
    python seed_addon.py

Add new entries to COAG_ACCESSORIES below as you discover them.
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app, db
from app.models import Consumable


# ── Manual consumable additions ───────────────────────────────────────────────
# Each dict must have at minimum: sku, mat_number, instrument_category,
# instrument_family, consumable_type.
# 
# Identifying these: when the XLSM validation sheet lists a mat# that doesn't
# appear in either workbook file, it must be added manually here with the
# known scaling rule and pack size from the physical product catalogue.

COAG_ACCESSORIES = [
    {
        # 1317714 — CA CAL L (large CA calibrator cup set)
        # Present in XLSM validation for CA-660 APTT FSL + TT, qty = 1.
        # Formula: ceil(CA_CAL_RUNS_PER_ANALYSER / vol_per_pack_units)
        #        = ceil(4 / 4) = 1   →   vol_per_pack_units = 4
        # Not found in OrigOpex.xlsm or COAG_ALL.xlsm — must be a newer
        # or region-specific part added after the workbook was last published.
        'sku':                 'SAI_1317714',
        'mat_number':          '1317714',
        'sai_mat_number':      '1317714',
        'product_name':        'SAI_1317714',
        'product_description': 'CA CAL L',        # update if you know the real name
        'instrument_category': 'coagulation',
        'instrument_family':   'CA-600',          # CA-660 → engine looks up CA-600
        'consumable_type':     'accessory',
        'scaling_rule':        'cal_runs',         # qty = ceil(4 cal_runs / pack_size)
        'vol_per_pack_units':  4,                  # 4 cups/pack → ceil(4/4) = 1
        'assay_key':           'APTT FSL',
        'notes':               'model_specific  model=CA-600  assay=APTT FSL',
        'is_primary':          True,
        'sort_order':          255,
    },
]


def run_seed_addon():
    app = create_app()
    with app.app_context():
        added = updated = skipped = 0

        for entry in COAG_ACCESSORIES:
            sku = entry['sku']
            fam = entry.get('instrument_family', 'coag')
            cat = entry.get('instrument_category', 'coagulation')

            existing = Consumable.query.filter_by(
                sku=sku,
                instrument_family=fam,
                instrument_category=cat
            ).first()

            if existing:
                # Update fields that may have changed
                changed = False
                for k, v in entry.items():
                    if hasattr(existing, k) and getattr(existing, k) != v:
                        setattr(existing, k, v)
                        changed = True
                if changed:
                    db.session.commit()
                    print(f"  Updated  : {sku} ({fam})")
                    updated += 1
                else:
                    print(f"  Unchanged: {sku} ({fam})")
                    skipped += 1
            else:
                item = Consumable(**entry)
                db.session.add(item)
                db.session.commit()
                print(f"  Added    : {sku} ({fam})  mat={entry.get('mat_number')}")
                added += 1

        print()
        print(f"seed_addon complete — added={added}  updated={updated}  skipped={skipped}")

        # Quick verify
        row = Consumable.query.filter_by(sku='SAI_1317714', instrument_family='CA-600').first()
        if row:
            print(f"  ✅ 1317714 in DB: mat={row.mat_number}  rule={row.scaling_rule}  "
                  f"vol_per_pack={row.vol_per_pack_units}")
        else:
            print("  ❌ 1317714 NOT found after seed — check for errors above")


if __name__ == '__main__':
    run_seed_addon()
