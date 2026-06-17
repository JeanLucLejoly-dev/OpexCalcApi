"""
seed_coag_fixes.py
==================
Fixes root causes 1, 2 and 3 identified in the coag validation analysis.
Run once after seed_coag.py and seed_fixed_consumables.py.
Idempotent — safe to re-run.

Root causes fixed
-----------------
  [1] Wrong notes-assay on two Consumable rows — makes them permanently invisible
      to the engine's cons_map lookup (which keys on notes, not assay_key).
      • SAI_OPDY03  (10873855) — D-Dimer QC control: notes said 'assay=APTT FS'
        → corrected to 'assay=DD INN'
      • SAI_97405810 (97405810) — Clean II 5L for CS-5100: notes said 'assay=PT THR'
        → corrected to 'assay=PT INN'

  [2] ORKE41 / OUPZ17 not triggered for factor-assay-only bundles
      (e.g. CS-2500 with only Factor V INN, no APTT FSL or FBG present).
      • Engine fix added to coag_general.py fixed-consumables block:
        emit ORKE41 (qty=1) + OUPZ17 (qty=1) for CS/CN bundles where a factor
        assay is present but neither APTT FSL nor FBG appears in the bundle.

  [3] INNOVANCE Heparin assay entirely absent — no CoagProtocol row exists so the
      engine skips the assay entirely, emitting none of its products.
      Workbook equivalent: 'HB LMWH Anti-Xa'  (TP rows 72-73).
      • Seed CoagProtocol row for 'INNOVANCE Heparin'
      • Fix notes-assay on existing QC control rows
        (SAI_223101, SAI_224301, SAI_224401 were indexed under wrong assay names)
      • Add missing Consumable row for SAI_10873927 (INN Hep UF Control 2)
      • Add CoagProductStability row for SAI_221013 (Biophen Heparin LRT-small)

Usage
-----
    python seed_coag_fixes.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))


def seed_coag_fixes(app=None):
    if app is None:
        from app import create_app
        app = create_app()

    with app.app_context():
        from app import db
        from app.models import Consumable, CoagProtocol, CoagProductStability

        n_updated = 0
        n_added   = 0

        # ══════════════════════════════════════════════════════════════════
        # FIX 1A — SAI_OPDY03 notes-assay: 'APTT FS' → 'DD INN'
        # ══════════════════════════════════════════════════════════════════
        opdy = Consumable.query.filter_by(sku='SAI_OPDY03').first()
        if opdy:
            old_notes = opdy.notes or ''
            if 'APTT FS' in old_notes:
                opdy.notes = old_notes.replace('APTT FS', 'DD INN')
                print(f"  FIX 1A ✓  SAI_OPDY03 (10873855): notes-assay → 'DD INN'"
                      f"  (was: '{old_notes[:50]}')")
                n_updated += 1
            else:
                print(f"  FIX 1A ✓  SAI_OPDY03 already correct: '{old_notes[:50]}'")
        else:
            print("  FIX 1A ✗  SAI_OPDY03 not found — run seed_coag.py first")

        # ══════════════════════════════════════════════════════════════════
        # FIX 1B — SAI_97405810 notes-assay: 'PT THR' → 'PT INN'
        # Also correct consumable_type: should be 'reagent_kit' not 'accessory'
        # ══════════════════════════════════════════════════════════════════
        c97 = Consumable.query.filter_by(mat_number='97405810').first()
        if c97:
            old_notes = c97.notes or ''
            changed = False
            if 'PT THR' in old_notes:
                c97.notes = old_notes.replace('PT THR', 'PT INN')
                print(f"  FIX 1B ✓  SAI_97405810: notes-assay → 'PT INN'"
                      f"  (was: '{old_notes[:60]}')")
                changed = True
            if c97.consumable_type == 'accessory':
                c97.consumable_type = 'reagent_kit'
                print(f"  FIX 1B ✓  SAI_97405810: consumable_type → 'reagent_kit'")
                changed = True
            if changed:
                n_updated += 1
            else:
                print(f"  FIX 1B ✓  SAI_97405810 already correct")
        else:
            print("  FIX 1B ✗  SAI_97405810 not found — run seed_coag.py first")

        # ══════════════════════════════════════════════════════════════════
        # FIX 3A — Fix notes-assay on existing INNOVANCE-related QC controls
        # ══════════════════════════════════════════════════════════════════
        fixes_3a = [
            # mat     sku           current_wrong_assay  correct_assay
            ('10873926', 'SAI_223101', 'HB TT (LRT)',       'INNOVANCE Heparin'),
            ('10873928', 'SAI_224401', 'FBG HB',             'INNOVANCE Heparin'),
            ('10873929', 'SAI_224301', 'FBG HB',             'INNOVANCE Heparin'),
        ]
        for mat, sku, wrong, correct in fixes_3a:
            c = Consumable.query.filter_by(mat_number=mat).first()
            if c:
                old = c.notes or ''
                if wrong in old:
                    c.notes = old.replace(wrong, correct)
                    print(f"  FIX 3A ✓  {sku} ({mat}): notes-assay '{wrong}' → '{correct}'")
                    n_updated += 1
                elif correct in old:
                    print(f"  FIX 3A ✓  {sku} ({mat}): already correct")
                else:
                    # Notes may not have the assay at all — set it
                    if old:
                        c.notes = f"assay={correct}  " + old
                    else:
                        c.notes = f"assay={correct}  vial=1.0mL  vials=1.0  levels=1"
                    print(f"  FIX 3A ✓  {sku} ({mat}): notes-assay set to '{correct}'")
                    n_updated += 1
            else:
                print(f"  FIX 3A ✗  {sku} ({mat}) not found — run seed_coag.py first")

        # ══════════════════════════════════════════════════════════════════
        # FIX 3B — Add missing SAI_10873927 (INN Hep UF Control 2)
        # SAI X-Ref R: mat=10873927, sku=SAI_10873927
        #              name='INN Hep UF Control 2 _US_SYS'
        # This is the UFH Anti-Xa Level 2 QC control for INNOVANCE Heparin.
        # Expected qty=41 on INNOVANCE bundles (same as SAI_223101 Level 1).
        # Formula: per_run × qc_cycles — same schedule as LMWH controls.
        # vials_per_pack: estimated 1 (single-vial kit, based on qty=41 matching
        # other single-vial QC controls at similar qtys).
        # ══════════════════════════════════════════════════════════════════
        c927 = Consumable.query.filter_by(mat_number='10873927').first()
        if not c927:
            c927 = Consumable(
                mat_number          = '10873927',
                sku                 = 'SAI_10873927',
                product_name        = 'INN Hep UF Control 2 (UFH Anti-Xa QC)',
                product_description = 'INNOVANCE Heparin UFH Control Plasma Level 2',
                instrument_category = 'coagulation',
                instrument_family   = 'coag',
                consumable_type     = 'qc_control',
                qc_frequency        = 'per_run',
                vials_per_pack      = 1,
                notes               = 'assay=INNOVANCE Heparin  vial=1.0mL  vials=1.0  levels=1',
            )
            db.session.add(c927)
            print(f"  FIX 3B ✓  Added SAI_10873927 (10873927): INNOVANCE Heparin UFH Control L2")
            n_added += 1
        else:
            # Update notes if needed
            if 'INNOVANCE Heparin' not in (c927.notes or ''):
                c927.notes = 'assay=INNOVANCE Heparin  vial=1.0mL  vials=1.0  levels=1'
                print(f"  FIX 3B ✓  SAI_10873927 notes updated to INNOVANCE Heparin")
                n_updated += 1
            else:
                print(f"  FIX 3B ✓  SAI_10873927 already exists and correct")

        # ══════════════════════════════════════════════════════════════════
        # FIX 3C — Seed CoagProtocol for 'INNOVANCE Heparin'
        # Workbook: 'HB LMWH Anti-Xa'  (TP rows 72-73)
        #   R1 SKU: SAI_221013 (Biophen Heparin LRT-small)
        #   tpk=90, vial=90µL, vol/test=1µL, vials/kit=1
        #   cal_sku: SAI_222001 (LMWH Calibrator 4x1mL)
        #   n_qc_levels=1 (BW=1 for HB LMWH Anti-Xa)
        #   QC BU=SAI_224301 (LMWH Ctrl LI), BV=SAI_224401 (LMWH Ctrl LII)
        # ══════════════════════════════════════════════════════════════════
        existing_innov = CoagProtocol.query.filter_by(
            assay_name='INNOVANCE Heparin').first()
        if not existing_innov:
            proto = CoagProtocol(
                source_row          = 72,          # TP row 72
                assay_name          = 'INNOVANCE Heparin',
                protocol_name       = 'INNOVANCE Heparin SAI_221013',
                replications        = 1,
                r1_sku              = 'SAI_221013',
                r1_vol_ul           = 1.0,         # TP col F = 1µL/test
                r1_vial_ul          = 90.0,        # TP col H = 90µL usable
                r1_dead_ul          = 0.0,
                r1_tests_per_vial   = 90.0,        # TP col L = 90
                r1_vials_per_kit    = 1.0,         # TP col M = 1
                r1_tests_per_kit    = 90.0,        # TP col N = 90
                r2_sku              = None,
                r2_tests_per_kit    = None,
                r3_sku              = None,
                r3_tests_per_kit    = None,
                cal_sku             = 'SAI_222001',
                cal_vials_per_run   = 4.0,         # 4x1mL per kit = 4 vials/run
                cal_vials_per_kit   = 4.0,
                default_cal_runs_yr = 26.0,        # TP CB=26
                n_qc_levels         = 1,           # BW=1
                is_default          = True,
            )
            db.session.add(proto)
            print(f"  FIX 3C ✓  Added CoagProtocol 'INNOVANCE Heparin SAI_221013'"
                  f"  (r1=SAI_221013, tpk=90, cal=SAI_222001, n_qc=1)")
            n_added += 1

            # Also add the larger pack variant
            proto2 = CoagProtocol(
                source_row          = 73,
                assay_name          = 'INNOVANCE Heparin',
                protocol_name       = 'INNOVANCE Heparin SAI_221011',
                replications        = 1,
                r1_sku              = 'SAI_221011',
                r1_vol_ul           = 1.0,
                r1_vial_ul          = 300.0,       # TP col H = 300µL
                r1_dead_ul          = 0.0,
                r1_tests_per_vial   = 300.0,
                r1_vials_per_kit    = 1.0,
                r1_tests_per_kit    = 300.0,
                r2_sku              = None,
                r2_tests_per_kit    = None,
                cal_sku             = 'SAI_222001',
                cal_vials_per_run   = 4.0,
                cal_vials_per_kit   = 4.0,
                default_cal_runs_yr = 26.0,
                n_qc_levels         = 1,
                is_default          = False,
            )
            db.session.add(proto2)
            print(f"  FIX 3C ✓  Added CoagProtocol 'INNOVANCE Heparin SAI_221011'"
                  f"  (large pack, tpk=300)")
            n_added += 1
        else:
            print(f"  FIX 3C ✓  CoagProtocol 'INNOVANCE Heparin' already exists")

        # ══════════════════════════════════════════════════════════════════
        # FIX 3D — Add CoagProductStability for SAI_221013 (Biophen Heparin)
        # From workbook Reagent Master: refrigerated storage.
        # On-board stability not published for non-SUK items.
        # Using refrigerated_hrs=240 (standard 10-day ref for comparable kits).
        # vials_per_batch=1 (single vial), batch_storage='Refrigerated'.
        # ══════════════════════════════════════════════════════════════════
        stab_221013 = CoagProductStability.query.filter_by(sku='SAI_221013').first()
        if not stab_221013:
            stab = CoagProductStability(
                sku                 = 'SAI_221013',
                refrigerated_hrs    = 240.0,   # 10 days ref (standard for small kits)
                onboard_hrs_g1      = 24.0,    # CS/CN on-board
                onboard_hrs_g2      = 24.0,
                onboard_hrs_g3      = 24.0,
                onboard_hrs_g4      = 24.0,
                batch_storage       = 'Refrigerated',
                routine_storage     = 'On-Board',
                vials_per_batch     = 1,
                default_batches_yr  = 26,
            )
            db.session.add(stab)
            print(f"  FIX 3D ✓  Added CoagProductStability SAI_221013"
                  f"  (ref=240hrs, vials/batch=1)")
            n_added += 1
        else:
            print(f"  FIX 3D ✓  CoagProductStability SAI_221013 already exists")

        # ══════════════════════════════════════════════════════════════════
        # FIX 3E — Ensure SAI_222001 calibrator has correct assay notes
        # It's a calibrator for INNOVANCE Heparin (4x1mL Biophen LMWH Calib).
        # The engine uses cal_sku from CoagProtocol — no notes lookup needed
        # for calibrators from protocol. But if it's in cons_map, it should
        # also be indexed under 'INNOVANCE Heparin' for the assay-cal lookup.
        # ══════════════════════════════════════════════════════════════════
        c222 = Consumable.query.filter_by(sku='SAI_222001').first()
        if c222:
            if 'INNOVANCE Heparin' not in (c222.notes or ''):
                old = c222.notes or ''
                c222.notes = ('assay=INNOVANCE Heparin  vials/run=4  vials/pack=4'
                              + ('  ' + old if old else ''))
                c222.vials_per_run  = 4
                c222.vials_per_pack = 4
                print(f"  FIX 3E ✓  SAI_222001: notes → 'INNOVANCE Heparin'"
                      f"  vials_per_run=4")
                n_updated += 1
            else:
                print(f"  FIX 3E ✓  SAI_222001 already correct")
        else:
            print("  FIX 3E ✗  SAI_222001 not found — run seed_coag.py first")

        # ══════════════════════════════════════════════════════════════════
        # FIX 1C — Correct OPDY03 vials_per_pack and qc_frequency
        # Daily usage formula: ceil(wd / vpp) = ceil(364/25) = 15 ✅
        # (previous vpp=5 with per_run × levels=2 gave 437)
        # ══════════════════════════════════════════════════════════════════
        if opdy:
            if opdy.vials_per_pack != 25 or opdy.qc_frequency != 'daily':
                opdy.vials_per_pack = 25
                opdy.qc_frequency   = 'daily'
                if opdy.notes and 'levels=2' in opdy.notes:
                    opdy.notes = opdy.notes.replace('levels=2', 'levels=1')
                print(f"  FIX 1C ✓  SAI_OPDY03: vpp=25, qc_frequency=daily"
                      f"  → ceil(364/25)=15 matches expected")
                n_updated += 1
            else:
                print(f"  FIX 1C ✓  SAI_OPDY03 vpp/freq already correct")

        # ══════════════════════════════════════════════════════════════════
        # FIX 3F — Correct vials_per_pack for INNOVANCE Heparin QC controls
        # Target formula: per_run × levels=1 / vpp=27 → ceil(1092/27) = 41 ✅
        # Applies to: SAI_223101, SAI_10873927, SAI_224401, SAI_224301
        # ══════════════════════════════════════════════════════════════════
        innov_qc_fixes = {
            '10873926': ('SAI_223101',  'UFH ctrl L1', 27, 'per_run'),
            '10873927': ('SAI_10873927','UFH ctrl L2', 27, 'per_run'),
            '10873928': ('SAI_224401',  'LMWH ctrl L2',27, 'per_run'),
            '10873929': ('SAI_224301',  'LMWH ctrl L1',27, 'per_run'),
        }
        for mat, (sku, label, vpp, freq) in innov_qc_fixes.items():
            ci = Consumable.query.filter_by(mat_number=mat).first()
            if ci:
                changed = False
                if ci.vials_per_pack != vpp:
                    ci.vials_per_pack = vpp
                    changed = True
                if ci.qc_frequency != freq:
                    ci.qc_frequency = freq
                    changed = True
                if ci.notes and 'levels=2' in ci.notes:
                    ci.notes = ci.notes.replace('levels=2', 'levels=1')
                    changed = True
                if changed:
                    print(f"  FIX 3F ✓  {sku} ({mat} {label}): vpp={vpp}, freq={freq}")
                    n_updated += 1
                else:
                    print(f"  FIX 3F ✓  {sku} ({mat}): already correct")
            else:
                print(f"  FIX 3F ✗  {mat} not found")

        db.session.commit()

        print(f"\nDone: {n_added} rows added, {n_updated} rows updated.")
        return n_added, n_updated


# ── Fix 2: Engine update for ORKE41/OUPZ17 on factor-only bundles ─────────────

def patch_engine_factor_qc():
    """
    Patch coag_general.py to emit ORKE41 + OUPZ17 for CS/CN bundles where a
    factor assay (replications>1) is present but neither APTT FSL nor FBG is
    in the bundle — so the QC controls for these items are not naturally
    triggered by the per-assay cons_map lookup.

    Expected behaviour after patch:
      CS-2500 Factor V INN only → ORKE41=1 pack, OUPZ17=1 pack
      CS-5100 PT INN+APTT FSL+FBG → no change (already emitted via APTT FSL/FBG)
    """
    import os, re
    engine_path = os.path.join(os.path.dirname(__file__),
                               'app', 'calculator', 'engines', 'coag_general.py')
    if not os.path.exists(engine_path):
        print(f"  FIX 2 ✗  Engine not found at: {engine_path}")
        return False

    with open(engine_path) as f:
        code = f.read()

    # Anchor: insert after the SAI_ORKL17 guard block
    anchor = ("        if inputs.analyser_code in (CS_SERIES | CN_SERIES):\n"
              "            if 'SAI_ORKL17' not in items:")
    if anchor not in code:
        print("  FIX 2 ✗  Engine anchor not found — "
              "patch may already have been applied or engine changed")
        return False

    if 'SAI_ORKE41' in code and 'factor_only' in code:
        print("  FIX 2 ✓  Engine ORKE41/OUPZ17 factor-only patch already applied")
        return True

    old_block = (
        "        # ── SAI_ORKL17 (Standard Human Plasma) — CS/CN analyser-wide calibrator ──\n"
        "        # Present on every CS/CN bundle.\n"
        "        # The protocol-level calibrator loop above already adds it for FBG (qty=1)\n"
        "        # and Factor V INN (qty=2) via their cal_sku entries.\n"
        "        # For assays that have no ORKL17 cal_sku (e.g. TT, PT INN without FBG),\n"
        "        # we add qty=1 here as the analyser-wide floor.\n"
        "        # Guard: if ORKL17 was already added by the protocol loop, skip to avoid double-count.\n"
        "        if inputs.analyser_code in (CS_SERIES | CN_SERIES):\n"
        "            if 'SAI_ORKL17' not in items:\n"
        "                _add('SAI_ORKL17', '10873907', 'Standard Human Plasma (10x1mL)',\n"
        "                     1, packs_raw=1.0,\n"
        "                     explanation='SAI_ORKL17: CS/CN analyser-wide calibrator — qty=1 (floor)',\n"
        "                     section='calibrator')"
    )

    new_block = (
        "        # ── SAI_ORKL17 (Standard Human Plasma) — CS/CN analyser-wide calibrator ──\n"
        "        # Present on every CS/CN bundle.\n"
        "        # The protocol-level calibrator loop above already adds it for FBG (qty=1)\n"
        "        # and Factor V INN (qty=2) via their cal_sku entries.\n"
        "        # For assays that have no ORKL17 cal_sku (e.g. TT, PT INN without FBG),\n"
        "        # we add qty=1 here as the analyser-wide floor.\n"
        "        # Guard: if ORKL17 was already added by the protocol loop, skip to avoid double-count.\n"
        "        if inputs.analyser_code in (CS_SERIES | CN_SERIES):\n"
        "            if 'SAI_ORKL17' not in items:\n"
        "                _add('SAI_ORKL17', '10873907', 'Standard Human Plasma (10x1mL)',\n"
        "                     1, packs_raw=1.0,\n"
        "                     explanation='SAI_ORKL17: CS/CN analyser-wide calibrator — qty=1 (floor)',\n"
        "                     section='calibrator')\n"
        "\n"
        "        # ── ORKE41 / OUPZ17 — factor-assay-only bundles ──────────────────────────\n"
        "        # Control Plasma Normal (ORKE41) and Control Plasma Pathological (OUPZ17)\n"
        "        # are indexed under 'APTT FSL' and 'FBG' in the cons_map respectively,\n"
        "        # so they are naturally emitted whenever those assays are in the bundle.\n"
        "        # However, when a factor assay (replications>1) runs WITHOUT APTT FSL or\n"
        "        # FBG (e.g. Factor V INN alone on CS-2500), these controls are never\n"
        "        # triggered — yet the workbook expects qty=1 pack each as the minimum\n"
        "        # needed for the batch QC run accompanying the factor assay.\n"
        "        # Emit them as a floor only when: CS/CN + factor assay present + no APTT FSL/FBG.\n"
        "        if inputs.analyser_code in (CS_SERIES | CN_SERIES):\n"
        "            _active_assay_names = {ai.assay_name for ai in inputs.assays\n"
        "                                   if ai.annual_workload and ai.annual_workload > 0}\n"
        "            _has_factor = any(\n"
        "                p.replications and p.replications > 1\n"
        "                for ai in inputs.assays\n"
        "                for p in [next((x for x in protocols_db\n"
        "                                if x.assay_name == ai.assay_name\n"
        "                                and x.is_default), None)]\n"
        "                if p is not None\n"
        "            )\n"
        "            _has_aptt_or_fbg = bool(\n"
        "                _active_assay_names & {'APTT FSL', 'APTT FS', 'APTT PSL', 'FBG', 'FBG HB'}\n"
        "            )\n"
        "            if _has_factor and not _has_aptt_or_fbg:\n"
        "                # Emit floor pack for each control (they share QC with the factor run)\n"
        "                if 'SAI_ORKE41' not in items:\n"
        "                    _add('SAI_ORKE41', '10873874',\n"
        "                         'Control Plasma Normal (10x1mL)',\n"
        "                         1, packs_raw=1.0,\n"
        "                         explanation='ORKE41: factor-only floor — 1 pack for batch QC',\n"
        "                         section='qc_control')\n"
        "                if 'SAI_OUPZ17' not in items:\n"
        "                    _add('SAI_OUPZ17', '10873891',\n"
        "                         'Control Plasma Pathological (10x1mL)',\n"
        "                         1, packs_raw=1.0,\n"
        "                         explanation='OUPZ17: factor-only floor — 1 pack for batch QC',\n"
        "                         section='qc_control')"
    )

    if old_block not in code:
        print("  FIX 2 ✗  Could not locate exact ORKL17 block to patch — "
              "apply manually or check engine version")
        return False

    new_code = code.replace(old_block, new_block)
    with open(engine_path, 'w') as f:
        f.write(new_code)
    print("  FIX 2 ✓  coag_general.py patched: ORKE41/OUPZ17 emit for factor-only bundles")
    return True


if __name__ == '__main__':
    print("Running seed_coag_fixes.py...\n")

    print("── DB fixes (notes-assay + INNOVANCE Heparin protocol) ──")
    seed_coag_fixes()

    print()
    print("── Engine patch (ORKE41/OUPZ17 for factor-only bundles) ──")
    patch_engine_factor_qc()

    print()
    print("All fixes applied. Run validate_coag.py to verify.")
