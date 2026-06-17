#!/usr/bin/env python3
"""
Run from your opex_calculator_app directory:
  python debug_overrides.py

This checks whether the new tables exist, have data, and that the
engine correctly fires the protocol overrides on an INNOVANCE bundle.
"""
import os, sys
os.environ.setdefault('DATABASE_URL', 'sqlite:///opex.db')

sys.path.insert(0, '.')
from app import create_app
from app.models import CoagProtocol, Consumable, Instrument

app = create_app()
with app.app_context():
    print("=== Table checks ===")
    import sqlite3
    conn = sqlite3.connect('opex.db')
    
    for table in ['coag_cs5100_base_items', 'coag_protocol_overrides']:
        try:
            n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            print(f"\n{table}: {n} rows")
            for r in rows: print(f"  {r}")
        except Exception as e:
            print(f"\n{table}: ERROR — {e}")
    
    # Check the wrong RC rows are gone
    wrong = conn.execute("""
        SELECT COUNT(*) FROM coag_reagent_consumables
        WHERE sku IN ('SAI_B4219-1','SAI_10873852','SAI_DADEINNO10x4')
        AND protocol_name='INNOVANCE Heparin SAI_221013'
    """).fetchone()[0]
    print(f"\nWrong INNOVANCE RC rows remaining: {wrong}  (should be 0)")
    
    # Check tpk values
    for proto in ['PT INN SAI_DADEINNO10x4', 'DD INN SAI_10873852']:
        r = conn.execute(
            "SELECT r1_tests_per_kit FROM coag_protocols WHERE protocol_name=?", (proto,)
        ).fetchone()
        print(f"{proto}: tpk={r[0] if r else 'NOT FOUND'}")
    conn.close()
    
    print("\n=== Engine test (INNOVANCE bundle) ===")
    try:
        from app.models import CoagCs5100BaseItem, CoagProtocolOverride
        from app.calculator.engines.coag_general import (
            GeneralCoagInputs, GeneralAssayInput, calculate_coag_general)
        
        cs5100_base     = CoagCs5100BaseItem.query.filter_by(active=1).all()
        proto_overrides = CoagProtocolOverride.query.filter_by(active=1).all()
        print(f"cs5100_base: {len(cs5100_base)} rows")
        print(f"proto_overrides: {len(proto_overrides)} rows")
        for ov in proto_overrides:
            print(f"  Override: {ov.assay_name} + {ov.trigger_assay} → {ov.override_proto}")
        
        inputs = GeneralCoagInputs(
            analyser_code='CS-5100', days_per_week=7, hours_per_day=24, n_analysers=1,
            assays=[
                GeneralAssayInput(assay_name='APTT FSL',          annual_workload=17000, repeat_rate=0.05, qc_per_day=3),
                GeneralAssayInput(assay_name='PT INN',            annual_workload=30000, repeat_rate=0.05, qc_per_day=3),
                GeneralAssayInput(assay_name='FBG',               annual_workload=2500,  repeat_rate=0.05, qc_per_day=3),
                GeneralAssayInput(assay_name='INNOVANCE Heparin', annual_workload=10000, repeat_rate=0.05, qc_per_day=3),
                GeneralAssayInput(assay_name='DD INN',            annual_workload=2500,  repeat_rate=0.05, qc_per_day=3),
            ])
        p  = CoagProtocol.query.all()
        co = Consumable.query.filter_by(instrument_category='coagulation').all()
        an = Instrument.query.filter_by(code='CS-5100', instrument_category='coagulation').first()
        
        res = calculate_coag_general(inputs, p, co, an,
                                     cs5100_base_items=cs5100_base,
                                     protocol_overrides=proto_overrides)
        
        targets = {'10873831': 59, '10873852': 34, '10873932': 91,
                   '10873925':  1, '10873926':  1, '10873927':  1, '10873930': 72}
        print("\nKey items:")
        for item in res.line_items:
            if item.mat_number in targets:
                exp = targets[item.mat_number]
                ok  = '✅' if item.packs == exp else f'❌ (exp {exp})'
                print(f"  {ok} {item.mat_number}: {item.packs}")
    except Exception as e:
        import traceback
        print(f"ERROR: {e}")
        traceback.print_exc()

print("\nDone.")
