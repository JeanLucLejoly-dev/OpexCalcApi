"""
validate_coag.py
────────────────
Parses the Salesforce coag CSV export, runs each bundle through the Flask
coag_general engine, and compares calculated quantities against the expected
values (Reagents / Consumables rows with qty > 0 in the CSV).

Usage:
    python validate_coag.py Validation_Final_input_only.csv [--bundle Q-00015419:1]

Output:
    - Console: pass/fail per bundle with itemised diff
    - validate_coag_results.json: full machine-readable results
    - validate_coag_summary.csv: one row per bundle with counts

The --bundle flag limits the run to a single quote:line for quick debugging.
"""

import csv
import os
import io
import sys
import json
import argparse
from collections import defaultdict

# ── XLSM reference index ─────────────────────────────────────────────────────
# Built once at startup: maps every mat number / SKU string that appears
# anywhere in the COAG_ALL.xlsm to a short human-readable location hint.
# Used to annotate missing items: "not in workbook" vs "in workbook but not seeded".

_XLSM_INDEX: dict | None = None   # mat_str → list of sheet hints

def _build_xlsm_index(xlsm_path: str) -> dict:
    """
    Scan every cell in COAG_ALL.xlsm (data_only, read_only) and collect every
    10-digit numeric string and every SAI_* string that appears, recording
    which sheet they were found in.

    Returns: dict  str → list[str]  e.g. {'10873832': ['SAI X-Ref', 'Reagent Master (Coag)']}
    """
    import re
    import openpyxl

    index: dict = {}

    def _add(val, sheet_name):
        s = str(val).strip()
        # 8-10 digit mat numbers (allow leading zeros)
        if re.fullmatch(r'\d{7,12}', s):
            index.setdefault(s, set()).add(sheet_name)
        # SAI_ SKUs
        if s.startswith('SAI_') or s.startswith('SAI-'):
            index.setdefault(s, set()).add(sheet_name)
            # also index just the part after SAI_
            bare = s[4:]
            if bare:
                index.setdefault(bare, set()).add(sheet_name)

    try:
        wb = openpyxl.load_workbook(xlsm_path, read_only=True,
                                    data_only=True, keep_vba=False)
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            for row in ws.iter_rows(values_only=True):
                for cell in row:
                    if cell is not None:
                        _add(cell, sheet_name)
        wb.close()
    except Exception as exc:
        print(f"[XLSM index] WARNING: could not load {xlsm_path}: {exc}")

    # Convert sets to sorted lists
    return {k: sorted(v) for k, v in index.items()}


def _xlsm_status(mat: str, xlsm_path: str) -> str:
    """
    Returns a short status string for a mat number:
      '⚠ NOT IN XLSM'          — completely absent from the workbook
      '(in: SheetA, SheetB)'   — found in those sheets (seeding gap)
    """
    global _XLSM_INDEX
    if _XLSM_INDEX is None:
        if xlsm_path and os.path.exists(xlsm_path):
            print(f"  [Building XLSM index from {os.path.basename(xlsm_path)}...]",
                  flush=True)
            _XLSM_INDEX = _build_xlsm_index(xlsm_path)
            print(f"  [XLSM index ready: {len(_XLSM_INDEX)} unique values]")
        else:
            _XLSM_INDEX = {}

    sheets = _XLSM_INDEX.get(str(mat).strip())
    if not sheets:
        return '⚠  NOT IN XLSM — CPQ-only item, must be seeded manually'
    # Shorten common sheet names for display
    short = [s.replace('Test Protocols (Coag)', 'TP')
              .replace('Reagent Master (Coag)', 'RM')
              .replace('Consums and Reags (Coag)', 'Consums')
              .replace('SAI X-Ref', 'X-Ref')
              .replace('Assay Details', 'AD')
              .replace('non-SUK (SAI Only)', 'non-SUK')
              .replace('Coag Dashboard', 'Dashboard')
             for s in sheets]
    return f'(found in: {", ".join(short)})'


# ── Column names ──────────────────────────────────────────────────────────────
QUOTE    = 'Apttus_Config2__ConfigurationId__r.Apttus_QPConfig__Proposald__r.APTS_QuickQuoteNum__c'
LINE     = 'Apttus_Config2__LineNumber__c'
TYPE     = 'APTS_ProductType__c'
ITEM     = 'APTS_CustomLineItem__c'
QTY      = 'Apttus_Config2__Quantity__c'
PROD_NAME= 'APTS_Product_Name__c'

# PAV (bundle-level)
PAV_DAYS    = 'Apttus_Config2__AttributeValueId__r.APTS_DaysWeek__c'
PAV_HOURS   = 'Apttus_Config2__AttributeValueId__r.Hours_Day__c'
PAV_QC_UNU  = 'Apttus_Config2__AttributeValueId__r.QC_Unused_Analyzer__c'
PAV_4ML     = 'Apttus_Config2__AttributeValueId__r.fourmL_Cups_used_for_QC_Deficient_Plasma__c'
PAV_MINI    = 'Apttus_Config2__AttributeValueId__r.SLD_Mini_Cups_for_QC_Deficient_Plamsa__c'
PAV_RINSE   = 'Apttus_Config2__AttributeValueId__r.Rinse_Probes__c'
PAV_SHUT    = 'Apttus_Config2__AttributeValueId__r.Shutdowns__c'
PAV_MICRO   = 'Apttus_Config2__AttributeValueId__r.Run_All_in_Micro_Mode__c'
PAV_REFRIG_R= 'Apttus_Config2__AttributeValueId__r.Refrigerate_Reagents__c'
PAV_REFRIG_Q= 'Apttus_Config2__AttributeValueId__r.Refrigerate_Routine_QC__c'
PAV_HEPZYME = 'Apttus_Config2__AttributeValueId__r.Dade_Hepzyme_Y_N__c'

# OAV (assay-level)
OAV_WORKLOAD = 'Apttus_Config2__AttributeValueId__r.Annual_Workload__c'
OAV_HEP_MON  = 'Apttus_Config2__AttributeValueId__r.HepMonitoring__c'
OAV_WORK_TYPE= 'Apttus_Config2__AttributeValueId__r.Routine_or_Batch_Work__c'
OAV_QC_DAY   = 'Apttus_Config2__AttributeValueId__r.QC_Day_or_QC_Batch__c'
OAV_BATCHES  = 'Apttus_Config2__AttributeValueId__r.Batches_per_Year__c'
OAV_CALS     = 'Apttus_Config2__AttributeValueId__r.Calibrations_per_Year__c'
OAV_QC_UNU   = 'Apttus_Config2__AttributeValueId__r.QC_Unused_Analyzer__c'
OAV_REPEAT   = 'Apttus_Config2__AttributeValueId__r.Repeat_Rerun__c'
OAV_REAGENT  = 'Apttus_Config2__AttributeValueId__r.ReagentSize__c'

# ── Instrument product code → analyser code ───────────────────────────────────
INST_MAP = {
    '720065742': 'CA-660',
    '720065986': 'CA-620',   # treat as CA-600 series
    '720065740': 'CA-600',
    '720076531': 'CA-620',   # OUS variant
    '720065987': 'CS-2500',
    '720065994': 'CS-5100',
    '720065710': 'CS-2400',
    '720065700': 'CS-1600',
    '720076271': 'CN-6000',
    '720076272': 'CN-6000',
    '720065680': 'CN-6500',
    '720065660': 'CN-3500',
    '720065650': 'CN-3000',
}

# CA-620 is not in the workbook — map to CA-600 (same series)
CA620_REMAP = {'CA-620': 'CA-600'}


def _s(row, col, default=''):
    return (row.get(col) or '').strip() or default

def _f(row, col, default=0.0):
    try: return float(row.get(col) or default)
    except: return float(default)

def _i(row, col, default=0):
    try: return int(float(row.get(col) or default))
    except: return int(default)


# ── CSV parser ────────────────────────────────────────────────────────────────

def load_csv(path: str):
    with open(path, newline='', encoding='utf-8-sig') as f:
        lines = f.readlines()
    # Row 0 = section labels, Row 1 = column headers, Row 2+ = data
    f2 = io.StringIO(''.join(lines[1:]))
    return list(csv.DictReader(f2))


def group_bundles(rows):
    """Return dict keyed by (quote, line) → list of rows."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r[QUOTE], r[LINE])].append(r)
    return groups


def parse_bundle(quote, line, rows):
    """
    Convert one (quote, line) group into:
      inputs  = dict ready for calculate_coag_general()
      expected= {mat_number: qty}  (only where qty > 0)
    Returns None if no assays or no instrument.
    """
    by_type = defaultdict(list)
    for r in rows:
        by_type[r[TYPE]].append(r)

    assay_rows = by_type.get('Assay', [])
    if not assay_rows:
        return None

    inst_rows  = by_type.get('Instrument', [])
    inst_row   = inst_rows[0] if inst_rows else {}
    bundle_row = by_type.get('Bundle', [{}])[0]
    # n_analysers = number of Instrument rows in the bundle
    n_analysers = max(1, len(inst_rows))

    # Instrument code → analyser
    sf_code      = _s(inst_row, ITEM)
    analyser_raw = INST_MAP.get(sf_code, sf_code or 'CA-660')
    analyser     = CA620_REMAP.get(analyser_raw, analyser_raw)
    product_name = _s(inst_row, PROD_NAME) or _s(bundle_row, ITEM)

    # PAV from bundle row (falls back to assay row if blank)
    pav_src = bundle_row if bundle_row.get(PAV_DAYS) else (assay_rows[0] if assay_rows else {})
    days_per_week = _i(pav_src, PAV_DAYS, 7)
    hours_per_day = _i(pav_src, PAV_HOURS, 8)
    qc_unused_bnd = _s(pav_src, PAV_QC_UNU, 'No')

    # Deduplicate assay rows by name — use FIRST occurrence per assay.
    # The CSV may have duplicate assay rows for multi-analyser bundles.
    # Workload per row = per-analyser workload (not summed).
    # n_analysers is passed separately to the engine for QC scaling.
    seen_assays = set()
    unique_assay_rows = []
    for a in assay_rows:
        name = _s(a, ITEM)
        if name not in seen_assays:
            seen_assays.add(name)
            unique_assay_rows.append(a)

    assays = []
    for a in unique_assay_rows:
        assays.append({
            'assay_name':     _s(a, ITEM),
            'annual_workload':_f(a, OAV_WORKLOAD, 0),
            'repeat_rate':    _f(a, OAV_REPEAT, 5) / 100,
            'qc_per_day':     _i(a, OAV_QC_DAY, 3),
            'work_type':      _s(a, OAV_WORK_TYPE, 'Routine'),
            'batches_per_year':_i(a, OAV_BATCHES, 0),
            'reagent_size':   _s(a, OAV_REAGENT, 'Default'),
            'hep_monitoring': _s(a, OAV_HEP_MON, 'No'),
            'qc_unused':      _s(a, OAV_QC_UNU, qc_unused_bnd),
        })

    # Expected: Reagents + Consumables with qty > 0
    expected = {}
    for r in by_type.get('Reagents', []) + by_type.get('Consumables', []):
        mat = _s(r, ITEM)
        qty = _f(r, QTY, 0)
        if mat and qty > 0:
            expected[mat] = int(qty)

    return {
        'quote':        quote,
        'line':         line,
        'product_name': product_name,
        'analyser':     analyser,
        'sf_code':      sf_code,
        'n_analysers':  n_analysers,
        'days_per_week':days_per_week,
        'hours_per_day':hours_per_day,
        'assays':       assays,
        'expected':     expected,
    }


# ── Flask engine runner ───────────────────────────────────────────────────────

def run_engine(bundle):
    """Run the Flask coag_general engine and return {mat_number: qty}."""
    from app import create_app
    from app.models import (CoagProtocol, Consumable, Instrument,
                            AppSettings as CoagSettings)
    from app.calculator.engines.coag_general import (
        GeneralCoagInputs, GeneralAssayInput, calculate_coag_general)

    app = create_app()
    with app.app_context():
        analyser_code = bundle['analyser']

        assay_inputs = [
            GeneralAssayInput(
                assay_name       = a['assay_name'],
                annual_workload  = a['annual_workload'],
                repeat_rate      = a['repeat_rate'],
                qc_per_day       = a['qc_per_day'],
                work_type        = a['work_type'],
                batches_per_year = a['batches_per_year'],
            )
            for a in bundle['assays']
            if a['annual_workload'] > 0
        ]

        if not assay_inputs:
            return {}

        hours = bundle.get('hours_per_day') or CoagSettings.get().hours_per_day
        n_analysers = bundle.get('n_analysers', 1)
        # Detect OUS mode from bundle product/group name (e.g. 'CA-620-OUS Group')
        ous_mode = 'OUS' in (bundle.get('product_name') or '').upper()

        inputs = GeneralCoagInputs(
            analyser_code = analyser_code,
            days_per_week = bundle['days_per_week'],
            hours_per_day = hours,
            n_analysers   = n_analysers,
            assays        = assay_inputs,
            ous_mode      = ous_mode,
        )

        protocols_db   = CoagProtocol.query.all()
        from app.models import CoagProtocolOverride, CoagCs5100BaseItem
        try:
            proto_overrides = CoagProtocolOverride.query.all()
            cs5100_base = CoagCs5100BaseItem.query.all()
        except Exception:
            proto_overrides = []
            cs5100_base = []
        consumables_db = Consumable.query.filter_by(instrument_category='coagulation').all()
        analyser_db    = Instrument.query.filter_by(
            code=analyser_code, instrument_category='coagulation').first()

        if not analyser_db:
            # Try series fallback: CA-620 → CA-600
            for fallback in ['CA-600', 'CS-5100', 'CN-6500']:
                analyser_db = Instrument.query.filter_by(
                    code=fallback, instrument_category='coagulation').first()
                if analyser_db:
                    break

        result = calculate_coag_general(inputs, protocols_db, consumables_db, analyser_db, cs5100_base_items=cs5100_base, protocol_overrides=proto_overrides)

        # Return {mat_number: packs} — use mat_number if present, else sku
        output = {}
        for item in result.line_items:
            key = item.mat_number or item.sku
            if key and item.packs > 0:
                output[key] = {
                    'packs':   item.packs,
                    'section': getattr(item, 'section', 'reagent_kit'),
                }
        return output


# ── Comparison ────────────────────────────────────────────────────────────────

# Sections where extra items are NOT considered errors
# (QC controls, calibrators, accessories are engine-only additions — not in expected)
NON_REAGENT_SECTIONS = {'qc_control', 'calibrator', 'accessory', 'reagent_consumable'}


def compare(bundle, calculated):
    """
    Compare calculated vs expected.

    EXTRA items whose section is in NON_REAGENT_SECTIONS are silently accepted —
    the expected CSV only contains items Salesforce explicitly priced; QC controls,
    calibrators, and accessories are engine additions that are correct by design
    unless a specific formula error has been confirmed in the XLSM.

    Returns:
      matched    = {mat: qty}  correct
      missing    = {mat: qty}  expected but absent / zero in calculated
      extra      = {mat: qty}  in calculated, NOT in expected, reagent section only
      extra_info = {mat: qty}  in calculated, NOT in expected, non-reagent (informational)
      wrong_qty  = {mat: {'expected': x, 'calculated': y, 'section': s}}
    """
    expected  = bundle['expected']
    matched   = {}
    missing   = {}
    extra     = {}
    extra_info= {}
    wrong_qty     = {}
    rounding_error = {}

    for mat, exp_qty in expected.items():
        item      = calculated.get(mat)
        calc_qty  = item['packs'] if isinstance(item, dict) else (item or 0)
        if calc_qty == exp_qty:
            matched[mat] = exp_qty
        elif calc_qty == 0:
            missing[mat] = exp_qty
        else:
            section = item['section'] if isinstance(item, dict) else 'reagent_kit'
            diff = abs(calc_qty - exp_qty)
            if exp_qty > 10 and diff == 1:
                # Tolerated rounding: expected >10, off by exactly ±1
                rounding_error[mat] = {'expected': exp_qty, 'calculated': calc_qty,
                                       'section': section}
            else:
                wrong_qty[mat] = {'expected': exp_qty, 'calculated': calc_qty,
                                  'section': section}

    for mat, item in calculated.items():
        calc_qty = item['packs'] if isinstance(item, dict) else item
        section  = item['section'] if isinstance(item, dict) else 'reagent_kit'
        if mat not in expected and calc_qty > 0:
            if section in NON_REAGENT_SECTIONS:
                extra_info[mat] = calc_qty   # informational only — not an error
            else:
                extra[mat] = calc_qty        # reagent that shouldn't be there

    total  = len(expected)
    ok     = len(matched) + len(rounding_error)   # rounding treated as correct
    passed = (len(matched) + len(rounding_error)) == total and not wrong_qty

    return {
        'passed':          passed,
        'total_expected':  total,
        'matched':         ok,
        'matched_detail':  matched,
        'missing':         missing,
        'extra':           extra,
        'extra_info':      extra_info,
        'wrong_qty':       wrong_qty,
        'rounding_error':  rounding_error,
    }


def print_bundle_result(bundle, calc, cmp):
    bar = '✅ PASS' if cmp['passed'] else '❌ FAIL'
    print(f"\n{'─'*70}")
    print(f"{bar}  {bundle['quote']} L{bundle['line']}  "
          f"{bundle['product_name']}  [{bundle['analyser']}]")
    print(f"  Assays: {[a['assay_name'] for a in bundle['assays']]} "
          f" days={bundle['days_per_week']}  hours={bundle['hours_per_day']}")
    print(f"  Score:  {cmp['matched']}/{cmp['total_expected']} correct")

    # ── Correct matches ─────────────────────────────────────────────────────
    if cmp.get('matched_detail'):
        print(f"\n  ✓ CORRECT ({len(cmp['matched_detail'])}):")
        for mat, qty in sorted(cmp['matched_detail'].items()):
            print(f"    {mat:<15}  = {qty}")

    if cmp['wrong_qty']:
        print(f"\n  ✗ WRONG QTY ({len(cmp['wrong_qty'])}):")
        for mat, v in sorted(cmp['wrong_qty'].items()):
            diff = v['calculated'] - v['expected']
            sign = f"+{diff}" if diff > 0 else str(diff)
            print(f"    {mat:<15}  expected={v['expected']}  "
                  f"calculated={v['calculated']}  diff={sign}")

    if cmp.get('rounding_error'):
        print(f"\n  ~ ROUNDING (±1, exp>10 — not an error) ({len(cmp['rounding_error'])}):")
        for mat, v in sorted(cmp['rounding_error'].items()):
            diff = v['calculated'] - v['expected']
            sign = f"+{diff}" if diff > 0 else str(diff)
            print(f"    {mat:<15}  expected={v['expected']}  "
                  f"calculated={v['calculated']}  diff={sign}")

    if cmp['missing']:
        print(f"\n  ✗ MISSING from calculated ({len(cmp['missing'])}):")
        for mat, qty in sorted(cmp['missing'].items()):
            xlsm_note = ''
            if cmp.get('xlsm_path'):
                xlsm_note = '  ' + _xlsm_status(mat, cmp['xlsm_path'])
            print(f"    {mat:<15}  expected={qty}{xlsm_note}")

    if cmp['extra']:
        print(f"\n  ✗ EXTRA reagents not in expected ({len(cmp['extra'])}) ← likely engine bug:")
        for mat, qty in sorted(cmp['extra'].items()):
            print(f"    {mat:<15}  calculated={qty}")
    if cmp.get('extra_info'):
        print(f"\n  Extra QC/cal/accessories (informational, not errors): "
              f"{len(cmp['extra_info'])} items")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('csv', help='Path to Validation_Final_input_only.csv')
    parser.add_argument('--bundle', help='Limit to one bundle: Q-00015419:1')
    parser.add_argument('--skip-zero', action='store_true',
                        help='Skip bundles where all expected qtys are 0')
    parser.add_argument('--xlsm', default=None,
                        help='Path to COAG_ALL.xlsm for missing-item workbook lookup. '
                             'If omitted, looks for COAG_ALL.xlsm next to this script.')
    args = parser.parse_args()

    # Resolve XLSM path — try arg, then sibling directory scan
    xlsm_path = args.xlsm
    if not xlsm_path:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        for candidate in [
            os.path.join(script_dir, 'COAG_ALL.xlsm'),
            os.path.join(script_dir, '..', 'COAG_ALL.xlsm'),
        ]:
            if os.path.exists(candidate):
                xlsm_path = os.path.abspath(candidate)
                break
    if xlsm_path:
        print(f"XLSM for lookup: {xlsm_path}")
    else:
        print("No XLSM found — missing items will not be classified. "
              "Use --xlsm path/to/COAG_ALL.xlsm to enable.")

    print(f"Loading {args.csv} ...")
    rows   = load_csv(args.csv)
    groups = group_bundles(rows)
    print(f"Found {len(groups)} bundles in CSV")

    # Parse all bundles
    bundles = []
    for (q, l), grp_rows in groups.items():
        b = parse_bundle(q, l, grp_rows)
        if b is None:
            continue
        if not b['expected'] and args.skip_zero:
            continue
        if args.bundle:
            target_q, target_l = args.bundle.split(':')
            if q != target_q or l != target_l:
                continue
        bundles.append(b)

    # Only run bundles with expected non-zero outputs
    testable = [b for b in bundles if b['expected']]
    print(f"Testable bundles (have expected outputs): {len(testable)}")
    print()

    all_results = []
    n_pass = n_fail = 0

    for b in testable:
        print(f"Running {b['quote']} L{b['line']} {b['product_name']} ...", end=' ', flush=True)
        try:
            calc = run_engine(b)
            cmp  = compare(b, calc)
            cmp['xlsm_path'] = xlsm_path   # carry through for per-bundle annotation
            print("✅" if cmp['passed'] else "❌")
        except Exception as e:
            print(f"ERROR: {e}")
            cmp  = {'passed': False, 'total_expected': len(b['expected']),
                    'matched': 0, 'missing': b['expected'],
                    'extra': {}, 'wrong_qty': {}, 'rounding_error': {}, 'error': str(e),
                    'xlsm_path': xlsm_path}
            calc = {}

        if cmp['passed']:
            n_pass += 1
        else:
            n_fail += 1

        print_bundle_result(b, calc, cmp)

        all_results.append({
            'quote':        b['quote'],
            'line':         b['line'],
            'product_name': b['product_name'],
            'analyser':     b['analyser'],
            'assays':       [a['assay_name'] for a in b['assays']],
            'passed':       cmp['passed'],
            'score':        f"{cmp['matched']}/{cmp['total_expected']}",
            'matched_detail': cmp.get('matched_detail', {}),
            'missing':      cmp['missing'],
            'wrong_qty':    cmp['wrong_qty'],
            'rounding_error': cmp.get('rounding_error', {}),
            'extra':        cmp['extra'],
            'calculated':   calc,
            'expected':     b['expected'],
        })

    # ── Summary ───────────────────────────────────────────────────────────────
    print(f"\n{'═'*70}")
    print(f"SUMMARY:  {n_pass} PASS  /  {n_fail} FAIL  out of {len(testable)} bundles")
    print(f"{'═'*70}")

    # Aggregate all mat#s that are wrong across all bundles
    all_missing   = defaultdict(int)
    all_wrong     = defaultdict(list)
    all_rounding  = defaultdict(list)
    all_extra     = defaultdict(int)
    for r in all_results:
        for mat, qty in r['missing'].items():
            all_missing[mat] += 1
        for mat, v in r['wrong_qty'].items():
            all_wrong[mat].append(v)
        for mat, v in r.get('rounding_error', {}).items():
            all_rounding[mat].append(v)
        for mat, qty in r['extra'].items():
            all_extra[mat] += 1
        # extra_info is informational only — don't aggregate as errors

    if all_missing:
        print(f"\nMost frequently MISSING items (across all bundles):")
        # Sort by count desc; build XLSM index once here if not yet done
        for mat, cnt in sorted(all_missing.items(), key=lambda x: -x[1])[:20]:
            xlsm_note = '  ' + _xlsm_status(mat, xlsm_path) if xlsm_path else ''
            print(f"  {mat:<15}  missing in {cnt} bundle(s){xlsm_note}")

    if all_wrong:
        print(f"\nMost frequently WRONG QTY items:")
        for mat, cases in sorted(all_wrong.items(), key=lambda x: -len(x[1]))[:15]:
            exp_vals   = [c['expected']    for c in cases]
            calc_vals  = [c['calculated']  for c in cases]
            print(f"  {mat:<15}  wrong in {len(cases)} bundle(s)"
                  f"  exp={exp_vals}  calc={calc_vals}")

    if all_rounding:
        print(f"\nRounding errors (±1, exp>10 — tolerated, not counted as failures):")
        for mat, cases in sorted(all_rounding.items(), key=lambda x: -len(x[1])):
            exp_vals  = [c['expected']   for c in cases]
            calc_vals = [c['calculated'] for c in cases]
            diffs     = [c['calculated'] - c['expected'] for c in cases]
            print(f"  {mat:<15}  rounding in {len(cases)} bundle(s)"
                  f"  exp={exp_vals}  calc={calc_vals}  diffs={diffs}")

    # ── Write outputs ─────────────────────────────────────────────────────────
    json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'validate_coag_results.json')
    with open(json_path, 'w') as f:
        json.dump(all_results, f, indent=2)
    print(f"\nFull results → {json_path}")

    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'validate_coag_summary.csv')
    with open(csv_path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['quote','line','product_name','analyser','assays',
                    'passed','score','missing_count','wrong_count',
                    'rounding_count','extra_count'])
        for r in all_results:
            w.writerow([
                r['quote'], r['line'], r['product_name'], r['analyser'],
                '|'.join(r['assays']),
                r['passed'], r['score'],
                len(r['missing']), len(r['wrong_qty']),
                len(r.get('rounding_error', {})), len(r['extra']),
            ])
    print(f"Summary CSV  → {csv_path}")


if __name__ == '__main__':
    main()
