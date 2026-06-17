"""
Hemostasis / Coagulation Seeder — Full Workbook-Driven
=======================================================
Sheets parsed
-------------
Instrument Table Reference  → CoagAnalyser (9 models + CA-660 alias)
Assay Details HU37:HY81     → CoagAssayAvailability (44 slots × 3 series)
SAI X-Ref                   → mat_number and vials_per_qc_run for all consumables
Consums and Reags (Coag)    → scaling_rule and vol_per_pack_units for accessories
Reagent Master (Coag)       → Consumable rows (reagents / QC / calibrators / accessories)
Test Protocols (Coag)       → CoagProtocol + cal_runs_per_year

Run:
    python seed_coag.py /path/to/COAG_ALL.xlsm
    python seed_coag.py          # auto-discovers workbook next to script
"""

import sys, os, re, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_XLSM_CANDIDATES = [
    'COAG_ALL.xlsm',
    'Systems_Version_-_Hemostasis_Calculator_v6_9_5_reduced.xlsm',
    'Hemostasis_Calculator.xlsm',
]

# ── Calculation behaviour flags for the 8 non-SUK SAI engine assays ───────────
_ASSAY_FLAGS = {
    'fvl':             ('Factor V Leiden',                  1, True,  False, False, True,  False, 0.03, True,  True,  True),
    'at':              ('INNOVANCE Antithrombin',            1, True,  True,  False, False, False, 0.03, False, True,  True),
    'heparin':         ('INNOVANCE Heparin',                 2, False, False, True,  False, False, 0.03, True,  False, True),
    'protein_c':       ('Protein C (Clot)',                  2, False, False, False, False, False, 0.00, False, True,  False),
    'a2_antiplasmin':  ('a2-Antiplasmin',                    2, True,  True,  False, False, False, 0.01, True,  True,  True),
    'plasminogen':     ('Plasminogen',                       2, True,  True,  False, False, False, 0.01, True,  True,  True),
    'antixa_heparin':  ('Anti-Xa (Heparin monitoring)',      2, False, False, True,  False, False, 0.00, True,  False, False),
    'antixa_apixaban': ('Anti-Xa (Apixaban monitoring)',     0, False, False, True,  False, True,  0.00, False, False, False),
}

_NAME_TO_KEY = {
    'Protein C Activity (Clotting)': 'protein_c',
    'BC Plasminogen':                'plasminogen',
    'BC a2 Antiplasmin':             'a2_antiplasmin',
    'INNOVANCE Antithrombin':        'at',
    'HB LMWH Anti-Xa':              'antixa_heparin',
    'HB UFH Anti-Xa':               'antixa_heparin',
    'HB Apixaban Anti-Xa':          'antixa_apixaban',
}

# Clean solution SKU and volume per pack per analyser series
_CLEAN_SKU = {
    'CN': ('SAI_96406119', 500),   # Clean II 500mL
    'CS': ('SAI_96406119', 500),   # Clean II 500mL (CS-5100 uses 5L — overridden below)
    'CA': ('SAI_BT565104', 45),    # CA-CLEAN II 45mL (CA-series specific)
}
_CS5100_CLEAN = ('SAI_97405810', 5000)  # Clean II 5L for CS-5100


def _sv(ws, r, c):
    v = ws.cell(r, c).value
    if v is None: return None
    if isinstance(v, str) and (v.startswith('#') or not v.strip()): return None
    return str(v).strip()

def _fv(ws, r, c):
    v = ws.cell(r, c).value
    if v is None: return None
    if isinstance(v, str) and v.startswith('#'): return None
    try: return float(v)
    except: return None

def _iv(ws, r, c, default=None):
    v = _fv(ws, r, c)
    return int(v) if v is not None else default

def _slug(s):
    return re.sub(r'[^a-z0-9]+', '_', str(s or '').lower().strip()).strip('_')


# ── Parse SAI X-Ref: mat# → (sku, name, vials_per_qc_run) ───────────────────

def _parse_xref(wb):
    """
    SAI X-Ref cols: A=mat#, B=name, C=DEFAULT, D=SAI/SUK ratio, E=NewSKU, F=desc
    Returns: dict  sku → {mat_number, vials_per_qc_run, product_name_xref}
             also:  mat_str → sku  (for reverse lookup)
    """
    ws = wb['SAI X-Ref']
    sku_map  = {}   # sku → {mat_number, vials_per_qc_run, product_name_xref}
    mat_map  = {}   # mat_str → sku
    for r in range(2, ws.max_row + 1):
        mat  = ws.cell(r, 1).value
        name = ws.cell(r, 2).value
        ratio= ws.cell(r, 4).value
        sku  = ws.cell(r, 5).value
        if not sku or not str(sku).startswith('SAI_'): continue
        if not mat: continue
        mat_str = str(mat).strip()
        sku_str = str(sku).strip()
        vials_per_qc_run = None
        if ratio is not None:
            try:
                r_float = float(ratio)
                if r_float > 0:
                    vials_per_qc_run = r_float
            except: pass
        sku_map[sku_str] = {
            'mat_number':       mat_str,
            'vials_per_qc_run': vials_per_qc_run,
            'product_name_xref': str(name or '').strip(),
        }
        mat_map[mat_str] = sku_str
    return sku_map, mat_map


# ── Parse Consums and Reags: SKU → (scaling_rule, vol_per_pack_units) ────────

def _parse_consums_reags(wb):
    """
    Consums and Reags (Coag) row 9 (Item SKUs), row 10 (increase_with_workload),
    row 11 (vol_per_pack), row 12 (Rule).
    Returns: dict  sku → {scaling_rule, vol_per_pack_units}
    """
    ws = wb['Consums and Reags (Coag)']
    result = {}
    # Items are in even columns: B(2), D(4), F(6) ... AB(28)
    for col in range(2, 30, 2):
        sku = ws.cell(9, col).value
        if not sku or not str(sku).startswith('SAI_'): continue
        sku = str(sku).strip()
        iww = ws.cell(10, col).value   # 0=fixed, 1=scales with tests
        vol = ws.cell(11, col).value   # vol per pack in scaling units
        rule_cell = ws.cell(12, col).value  # 'No' or blank

        # Determine scaling rule from data
        try: iww_val = int(float(str(iww or '0')))
        except: iww_val = 0

        vol_int = None
        try:
            if vol is not None and str(vol).strip() not in ('', '#N/A', '#REF!'):
                vol_int = int(float(vol))
        except: pass

        scaling = 'tests' if iww_val == 1 else 'fixed'

        # Special overrides based on known formula patterns
        # CM221346 (Trash CA6): formula is analysers×52/vol → 'weekly'
        if sku == 'SAI_CM221346':
            scaling = 'weekly'
        # 1412714 (CA Cal S): formula is cal_runs/vol → 'cal_runs'
        elif sku == 'SAI_1412714':
            scaling = 'cal_runs'
        # QT1520A (sample cup): scaling=0 but it's not really 'fixed' — it's daily (1/day)
        elif sku == 'SAI_QT1520A':
            scaling = 'daily'
        # 54113521 (sample cups small) and similar: keep as fixed if iww=0
        result[sku] = {'scaling_rule': scaling, 'vol_per_pack_units': vol_int}

    return result


# ── Parse Reagent Master ──────────────────────────────────────────────────────

def _parse_reagent_master(wb):
    ws = wb['Reagent Master (Coag)']
    reagents = []; qc_mats = []; calibrators = []
    reag_consum = []; other_consum = []; oc_by_model = []

    _OC_MODEL_COLS = {}
    for c in range(136, 160):
        v = ws.cell(3, c).value
        if v and isinstance(v, str) and not v.startswith('#'):
            _OC_MODEL_COLS[v.strip()] = c

    current_assay = None
    for r in range(6, ws.max_row + 1):
        assay_val = ws.cell(r, 1).value
        if assay_val and isinstance(assay_val, str) and not assay_val.startswith('*'):
            if r > 250 and any(k in assay_val for k in [
                    'Dead Vol','Vial Type','Rinse','Shutdown','Analyser',
                    'Default','CN-','CS-','CA-']):
                break
            if r < 250:
                current_assay = assay_val.strip()
        if current_assay is None: continue

        sku = _sv(ws, r, 2)
        if sku and sku.startswith('SAI_'):
            reagents.append({
                'assay_name': current_assay, 'sku': sku,
                'is_kit':  str(_sv(ws, r, 3) or '').lower() == 'yes',
                'vol_per_pack_ml': _fv(ws, r, 5),
                'vial_vol_ml':     _fv(ws, r, 6),
                'vials_per_kit':   _fv(ws, r, 7),
                'stability_hrs':   _fv(ws, r, 8),
                'source_row': r,
            })

        qc_sku = _sv(ws, r, 41)
        if qc_sku and qc_sku.startswith('SAI_'):
            qc_mats.append({
                'assay_name': current_assay, 'sku': qc_sku,
                'vol_per_pack_ml': _fv(ws, r, 43),
                'vial_vol_ml':     _fv(ws, r, 44),
                'vials_per_kit':   _fv(ws, r, 45),
                'qc_levels':       _fv(ws, r, 46),
                'stability_hrs':   _fv(ws, r, 47),
                'source_row': r,
            })

        cal_sku = _sv(ws, r, 74)
        if cal_sku and cal_sku.startswith('SAI_'):
            calibrators.append({
                'assay_name': current_assay, 'sku': cal_sku,
                'vol_per_pack_ml': _fv(ws, r, 76),
                'vials_per_pack':  _fv(ws, r, 78),
                'vials_per_run':   _fv(ws, r, 82),
                'source_row': r,
            })

        rc_sku = _sv(ws, r, 91)
        if rc_sku and rc_sku.startswith('SAI_'):
            reag_consum.append({
                'assay_name': current_assay, 'sku': rc_sku,
                'vol_per_pack_ml': _fv(ws, r, 93),
                'source_row': r,
            })

        oc_sku = _sv(ws, r, 124)
        if oc_sku and oc_sku.startswith('SAI_'):
            other_consum.append({
                'assay_name': current_assay, 'sku': oc_sku,
                'vol_per_pack_ml': _fv(ws, r, 126),
                'source_row': r,
            })

        for model, col in _OC_MODEL_COLS.items():
            m_sku = _sv(ws, r, col)
            if m_sku and m_sku.startswith('SAI_'):
                oc_by_model.append({
                    'assay_name': current_assay, 'analyser_model': model,
                    'sku': m_sku, 'source_row': r,
                })

    return {'reagents': reagents, 'qc': qc_mats, 'calibrators': calibrators,
            'reag_consum': reag_consum, 'other_consum': other_consum,
            'oc_by_model': oc_by_model}


# ── Parse cal_runs_per_year from Test Protocols col BZ ───────────────────────


def _parse_descriptions(wb):
    """
    Build mat# → description map.
    Priority: Usage & Output (Displayed) col B/C > SAI X-Ref col A/F.
    Returns dict: mat_str → description_str
    """
    result = {}
    # 1. SAI X-Ref col A=mat, col F=Conga Desc (lower priority)
    ws = wb['SAI X-Ref']
    for r in range(2, ws.max_row + 1):
        mat  = ws.cell(r, 1).value
        desc = ws.cell(r, 6).value
        if mat and desc:
            result[str(mat).strip()] = str(desc).strip()
    # 2. Usage & Output (Displayed) col B=mat, col C=description (higher priority)
    ws2 = wb['Usage & Ouput (Displayed)']
    for r in range(1, ws2.max_row + 1):
        mat  = ws2.cell(r, 2).value
        desc = ws2.cell(r, 3).value
        if mat and desc and str(mat).strip() and str(desc).strip():
            result[str(mat).strip()] = str(desc).strip()
    # 3. Known items not in either sheet
    result['54113521'] = 'PV-10 Push Vial (10 pcs)'
    return result

def _parse_cal_runs_per_year(wb):
    import re as _re
    ws = wb['Test Protocols (Coag)']
    from openpyxl.utils import column_index_from_string
    bz_col = column_index_from_string('BZ')
    result = {}
    prev_assay = None
    for r in range(10, 135):
        assay = ws.cell(r, 2).value
        if assay and isinstance(assay, str): prev_assay = assay
        curr = assay or prev_assay
        if not curr or curr in result: continue
        formula = ws.cell(r, bz_col).value
        if formula is None:
            result[curr] = 0; continue
        s = str(formula)
        m = _re.match(r'=MIN\((\d+),', s)
        result[curr] = int(m.group(1)) if m else 1
    return result


# ── Parse Test Protocols ──────────────────────────────────────────────────────

def _parse_test_protocols(wb):
    ws = wb['Test Protocols (Coag)']
    protocols, seen = [], set()
    def _fv2(r, c):
        v = ws.cell(r, c).value
        if v is None: return None
        if isinstance(v, str) and v.startswith('#'): return None
        try: return float(v)
        except: return None
    def _sv2(r, c):
        v = ws.cell(r, c).value
        if v is None: return None
        if isinstance(v, str) and (v.startswith('#') or not v.strip()): return None
        return str(v).strip()
    from openpyxl.utils import column_index_from_string as _ci
    bu_col = _ci('BU')
    bv_col = _ci('BV')
    bw_col = _ci('BW')

    for r in range(10, ws.max_row + 1):
        assay = _sv2(r, 2)
        if not assay: continue
        r1_sku = _sv2(r, 5)
        if not r1_sku: continue

        # n_qc_levels for reagent demand = count of distinct QC material SKUs (BU + BV).
        # BW col = "Default QC Schedule (runs per day/batch)" — this is the DEFAULT
        # qc_per_day suggestion for the Dashboard, NOT the number of QC levels.
        # Do NOT use BW for n_qc_levels.
        #
        # Special rule: when replications > 1 (factor assays), the QC is run as part
        # of the base assay run — so n_qc_levels = 1 for reagent demand purposes.
        reps_val = int(_fv2(r, 4) or 1)
        if reps_val > 1:
            n_qc = 1
        else:
            bu_v = ws.cell(r, bu_col).value
            bv_v = ws.cell(r, bv_col).value
            n_qc = sum(1 for v in [bu_v, bv_v]
                       if v and str(v) not in ('#N/A', '') and not str(v).startswith('#'))
            n_qc = max(1, n_qc)

        protocols.append({
            'source_row': r, 'assay_name': assay,
            'protocol_name': _sv2(r, 3),
            'replications': int(_fv2(r, 4) or 1),
            'r1_sku': r1_sku, 'r1_vol_ul': _fv2(r, 6),
            'r1_vial_ul': _fv2(r, 8), 'r1_dead_ul': _fv2(r, 10),
            'r1_tests_per_vial': _fv2(r, 12), 'r1_vials_per_kit': _fv2(r, 13),
            'r1_tests_per_kit': _fv2(r, 14),
            'r2_sku': _sv2(r, 15), 'r2_tests_per_kit': _fv2(r, 24),
            'r3_sku': _sv2(r, 25), 'r3_tests_per_kit': _fv2(r, 34),
            'is_default': assay not in seen,
            'n_qc_levels': n_qc,
        })
        seen.add(assay)
    return protocols


# ── Parse Assay Availability ──────────────────────────────────────────────────

def _parse_assay_availability(wb):
    ws = wb['Assay Details']
    rows = []
    series_map = {231: 'CS-Series', 232: 'CA-Series', 233: 'CN-Series'}
    for r in range(38, 82):
        label = ws.cell(r, 229).value
        if not label or not str(label).startswith('Assay Number'): continue
        slot = int(str(label).replace('Assay Number', '').strip())
        for col, series in series_map.items():
            v = ws.cell(r, col).value
            if v and isinstance(v, str) and not v.startswith('#'):
                rows.append({'instrument_series': series,
                             'slot_number': slot, 'assay_name': v.strip()})
    return rows


# ── Main seed function ────────────────────────────────────────────────────────

def run_seed_coag(excel_path=None, app=None):
    # Import here so models are available throughout the function scope
    from app.models import (Consumable, Instrument, CoagAssay,
                            CoagProtocol, CoagAssayAvailability)
    if app is None:
        from app import create_app, db
        app = create_app()
    else:
        from app import db

    if excel_path is None:
        base = os.path.dirname(os.path.abspath(__file__))
        for cand in _XLSM_CANDIDATES:
            full = os.path.join(base, cand)
            if os.path.exists(full): excel_path = full; break
        if excel_path is None:
            sys.exit("Hemostasis workbook not found.\nUsage: python seed_coag.py /path/to/COAG_ALL.xlsm")

    print(f"Loading workbook: {excel_path}")
    import openpyxl
    wb = openpyxl.load_workbook(excel_path, data_only=True)

    with app.app_context():
        CoagAssayAvailability.query.delete()
        CoagProtocol.query.delete()
        CoagAssay.query.delete()
        Instrument.query.filter_by(instrument_category='coagulation').delete()
        db.session.execute(
            db.text("DELETE FROM consumables WHERE instrument_category = 'coagulation'"))
        db.session.commit()
        print("  Cleared existing coag data.")

        # ── Parse all source data ─────────────────────────────────────────────
        print("  Parsing SAI X-Ref...")
        sku_map, mat_map = _parse_xref(wb)
        print(f"    {len(sku_map)} SKU entries with mat# and SAI/SUK ratios")

        print("  Parsing product descriptions...")
        desc_map = _parse_descriptions(wb)
        print(f"    {len(desc_map)} mat# → description entries")

        print("  Parsing Consums and Reags...")
        scaling_map = _parse_consums_reags(wb)
        print(f"    {len(scaling_map)} accessory scaling rules")

        print("  Parsing Reagent Master...")
        rm = _parse_reagent_master(wb)
        for k in ['reagents','qc','calibrators','reag_consum','other_consum','oc_by_model']:
            print(f"    {k}: {len(rm[k])}")

        print("  Parsing Test Protocols col BZ (cal runs/year)...")
        cal_runs_map = _parse_cal_runs_per_year(wb)
        print(f"    {len(cal_runs_map)} assays with cal data")

        # ── CoagAnalyser ─────────────────────────────────────────────────────
        ws_inst = wb['Instrument Table Reference']
        seen_models = set()
        analysers = []

        _CLEAN_BASES = {
            'CN-6000': (48, 52, False, True),
            'CN-6500': (48, 52, False, True),
            'CN-3000': (24, 26, False, True),
            'CN-3500': (24, 26, False, True),
            'CS-5100': (24, 12, True,  False),
            'CS-2500': (24, 26, False, False),
            'CS-2400': (24, 26, False, False),
            'CS-1600': (24, 26, False, False),
            'CA-600':  (24, 26, False, False),
            'CA-660':  (24, 26, False, False),  # alias of CA-600 series
        }

        def _make_analyser(code, sort_order):
            bases = _CLEAN_BASES.get(code, (24, 26, False, False))
            series = 'CA' if code.startswith('CA') else \
                     'CN' if code.startswith('CN') else 'CS'
            if code == 'CS-5100':
                clean_sku, clean_vol = _CS5100_CLEAN
            else:
                clean_sku, clean_vol = _CLEAN_SKU[series]
            return Instrument(
                instrument_category='coagulation',
                product_line=code.split('-')[0],
                code=code, name=f'Sysmex {code}', active=True,
                clean1_base=bases[0], clean2_base=bases[1],
                uses_5l_clean2=bases[2], uses_cuvettes=bases[3],
                clean_sku=clean_sku, clean_vol_per_pack=clean_vol,
                sort_order=sort_order,
            )

        for r in range(2, ws_inst.max_row + 1):
            model = ws_inst.cell(r, 2).value
            if not model or model in seen_models: continue
            seen_models.add(model)
            analysers.append(_make_analyser(model, len(analysers)))

        # Add CA-660 if not already present (may not be in Instrument Table Reference)
        if 'CA-660' not in seen_models:
            analysers.append(_make_analyser('CA-660', len(analysers)))

        db.session.add_all(analysers)
        print(f"  Seeded {len(analysers)} coag analysers (Instrument table).")

        # ── CoagAssayAvailability ─────────────────────────────────────────────
        avail_rows = _parse_assay_availability(wb)
        db.session.add_all([CoagAssayAvailability(**r) for r in avail_rows])
        print(f"  Seeded {len(avail_rows)} assay availability rows.")

        # ── Helper: enrich a Consumable row with X-Ref and scaling data ──────
        def _enrich(sku, consumable_type):
            """Return kwargs from sku_map and scaling_map for this SKU."""
            xref  = sku_map.get(sku, {})
            scale = scaling_map.get(sku, {})

            # vials_per_qc_run: for QC items, comes from SAI/SUK ratio
            # For QC items with no ratio: use levels from QC section
            vials_qc = xref.get('vials_per_qc_run') if consumable_type == 'qc_control' else None

            # Fallback mat_number: if not in X-Ref, use the numeric part of SAI_XXXXX
            mat = xref.get('mat_number') or (sku[4:] if sku.startswith('SAI_') else sku)
            desc = desc_map.get(mat, '') if mat else ''
            return {
                'sai_mat_number':     mat,
                'product_description': desc,
                'vials_per_qc_run':   vials_qc,
                'scaling_rule':       scale.get('scaling_rule'),
                'vol_per_pack_units': scale.get('vol_per_pack_units'),
            }

        consumables = []
        sort_idx    = 0

        def _get_assay_key(assay_name):
            return _NAME_TO_KEY.get(assay_name)

        # ── 3a. Reagent kits ─────────────────────────────────────────────────
        seen_reagent = set()
        for row in rm['reagents']:
            key = (row['assay_name'], row['sku'])
            is_primary = key not in seen_reagent
            seen_reagent.add(key)
            extra = _enrich(row['sku'], 'reagent_kit')
            consumables.append(Consumable(
                instrument_family='coag', instrument_category='coagulation',
                consumable_type='reagent_kit',
                product_name=row['sku'], sku=row['sku'],
                mat_number=extra.get('sai_mat_number'),
                sai_mat_number=extra.get('sai_mat_number'),
                product_description=extra.get('product_description', '') or '',
                assay_key=_get_assay_key(row['assay_name']),
                pack_volume_ml=row['vol_per_pack_ml'],
                notes=(f"assay={row['assay_name']}  vial={row['vial_vol_ml']}mL  "
                       f"vials={row['vials_per_kit']}  kit={'Y' if row['is_kit'] else 'N'}  "
                       f"stab={row['stability_hrs']}hrs"),
                is_primary=is_primary, sort_order=sort_idx, source_row=row['source_row'],
            ))
            sort_idx += 1

        # ── 3b. QC materials ─────────────────────────────────────────────────
        seen_qc = set()
        for row in rm['qc']:
            key = (row['assay_name'], row['sku'])
            is_primary = key not in seen_qc
            seen_qc.add(key)
            extra = _enrich(row['sku'], 'qc_control')
            vials_qc_run = extra.get('vials_per_qc_run')

            # Determine QC frequency: if SAI/SUK ratio from X-Ref looks like 1 vial/day
            # vs per-run — we'll store it in qc_frequency
            # Default: 'per_run' (1 vial per QC run). Special cases from X-Ref below.
            # Ci-Trol 1 (291070) and Ci-Trol 3 (291072) are used 1/day regardless of QC runs
            qc_freq = 'daily' if row['sku'] in ('SAI_291070', 'SAI_291071', 'SAI_291072') else 'per_run'

            # vials_per_pack from the notes field (vials_per_kit column from RM)
            # X-Ref name may indicate a larger actual pack size (e.g. "20x1mL_SYS" means 20)
            vials_pack = int(row['vials_per_kit']) if row.get('vials_per_kit') else None
            xref_info = sku_map.get(row['sku'], {})
            xref_name = xref_info.get('product_name_xref', '')
            # Override vials_per_pack if X-Ref name has a larger count (e.g. "20x1mL")
            import re as _re_vials
            m_vials = _re_vials.search(r"(\d+)x\d+mL", xref_name)
            if m_vials:
                xref_vials = int(m_vials.group(1))  # e.g. "20x1mL" → 20 vials per pack
                if vials_pack and xref_vials > vials_pack:
                    vials_pack = xref_vials  # use the larger X-Ref pack size
            levels     = int(row.get('qc_levels') or 1)

            consumables.append(Consumable(
                instrument_family='coag', instrument_category='coagulation',
                consumable_type='qc_control',
                product_name=row['sku'], sku=row['sku'],
                mat_number=extra.get('sai_mat_number'),
                sai_mat_number=extra.get('sai_mat_number'),
                product_description=extra.get('product_description', '') or '',
                assay_key=_get_assay_key(row['assay_name']),
                pack_volume_ml=row['vol_per_pack_ml'],
                vials_per_pack=vials_pack,
                vials_per_qc_run=vials_qc_run,
                qc_frequency=qc_freq,
                notes=(f"assay={row['assay_name']}  vial={row['vial_vol_ml']}mL  "
                       f"vials={row['vials_per_kit']}  levels={levels}  "
                       f"stab={row['stability_hrs']}hrs"),
                is_primary=is_primary, sort_order=sort_idx, source_row=row['source_row'],
            ))
            sort_idx += 1

        # ── 3c. Calibrators ─────────────────────────────────────────────────
        seen_cal = set()
        for row in rm['calibrators']:
            key = (row['assay_name'], row['sku'])
            is_primary = key not in seen_cal
            seen_cal.add(key)
            extra = _enrich(row['sku'], 'calibrator')
            vials_pack = int(row['vials_per_pack']) if row.get('vials_per_pack') else None
            vials_run  = int(row['vials_per_run'])  if row.get('vials_per_run')  else None
            cal_runs   = cal_runs_map.get(row['assay_name'])
            consumables.append(Consumable(
                instrument_family='coag', instrument_category='coagulation',
                consumable_type='calibrator',
                product_name=row['sku'], sku=row['sku'],
                mat_number=extra.get('sai_mat_number'),
                sai_mat_number=extra.get('sai_mat_number'),
                product_description=extra.get('product_description', '') or '',
                assay_key=_get_assay_key(row['assay_name']),
                pack_volume_ml=row['vol_per_pack_ml'],
                vials_per_pack=vials_pack, vials_per_run=vials_run,
                cal_runs_per_year=cal_runs,
                notes=f"assay={row['assay_name']}",
                is_primary=is_primary, sort_order=sort_idx, source_row=row['source_row'],
            ))
            sort_idx += 1

        # ── 3d. Reagent consumables ─────────────────────────────────────────
        seen_rc = set()
        for row in rm['reag_consum']:
            key = (row['assay_name'], row['sku'])
            is_primary = key not in seen_rc
            seen_rc.add(key)
            extra   = _enrich(row['sku'], 'accessory')
            scaling = scaling_map.get(row['sku'], {})
            consumables.append(Consumable(
                instrument_family='coag', instrument_category='coagulation',
                consumable_type='accessory',
                product_name=row['sku'], sku=row['sku'],
                mat_number=extra.get('sai_mat_number'),
                sai_mat_number=extra.get('sai_mat_number'),
                product_description=extra.get('product_description', '') or '',
                pack_volume_ml=row['vol_per_pack_ml'],
                scaling_rule=scaling.get('scaling_rule'),
                vol_per_pack_units=scaling.get('vol_per_pack_units'),
                notes=f"reagent_consumable  assay={row['assay_name']}",
                is_primary=is_primary, sort_order=sort_idx, source_row=row['source_row'],
            ))
            sort_idx += 1

        # ── 3e. Other consumables (stock items) ─────────────────────────────
        seen_oc = set()
        for row in rm['other_consum']:
            key = (row['assay_name'], row['sku'])
            is_primary = key not in seen_oc
            seen_oc.add(key)
            extra   = _enrich(row['sku'], 'accessory')
            scaling = scaling_map.get(row['sku'], {})
            consumables.append(Consumable(
                instrument_family='coag', instrument_category='coagulation',
                consumable_type='accessory',
                product_name=row['sku'], sku=row['sku'],
                mat_number=extra.get('sai_mat_number'),
                sai_mat_number=extra.get('sai_mat_number'),
                product_description=extra.get('product_description', '') or '',
                pack_volume_ml=row['vol_per_pack_ml'],
                scaling_rule=scaling.get('scaling_rule'),
                vol_per_pack_units=scaling.get('vol_per_pack_units'),
                notes=f"other_consumable  assay={row['assay_name']}",
                is_primary=is_primary, sort_order=sort_idx, source_row=row['source_row'],
            ))
            sort_idx += 1

        # ── 3f. Per-analyser model accessories ──────────────────────────────
        seen_ocm = set()
        for row in rm['oc_by_model']:
            key = (row['analyser_model'], row['sku'])
            if key in seen_ocm: continue
            seen_ocm.add(key)
            extra   = _enrich(row['sku'], 'accessory')
            scaling = scaling_map.get(row['sku'], {})
            model_slug = _slug(row['analyser_model'])
            sku_slug   = _slug(row['sku'])
            consumables.append(Consumable(
                instrument_family=row['analyser_model'],
                instrument_category='coagulation',
                consumable_type='accessory',
                product_name=row['sku'], sku=row['sku'],
                mat_number=extra.get('sai_mat_number'),
                sai_mat_number=extra.get('sai_mat_number'),
                product_description=extra.get('product_description', '') or '',
                role=f"oc_{model_slug}_{sku_slug}"[:40],
                scaling_rule=scaling.get('scaling_rule'),
                vol_per_pack_units=scaling.get('vol_per_pack_units'),
                notes=f"model_specific  model={row['analyser_model']}  assay={row['assay_name']}",
                is_primary=True, sort_order=sort_idx, source_row=row['source_row'],
            ))
            sort_idx += 1

        db.session.add_all(consumables)
        print(f"  Seeded {len(consumables)} coag Consumable rows.")

        # ── CoagAssay (calculation flags only) ──────────────────────────────
        assays = []
        for sort_order, (key, flags) in enumerate(_ASSAY_FLAGS.items(), 1):
            (display_name, include_factor,
             ctrl_n, ctrl_p, hep_ctrl, proc_ctrl, apix_ctrl,
             clean_frac, needs_ovb, needs_shp, uses_cuvettes) = flags
            assays.append(CoagAssay(
                assay_key=key, display_name=display_name,
                include_factor=include_factor, ctrl_n_applies=ctrl_n,
                ctrl_p_applies=ctrl_p, hep_ctrl_applies=hep_ctrl,
                proc_ctrl_applies=proc_ctrl, apix_ctrl_applies=apix_ctrl,
                clean_fraction=clean_frac, needs_ovb=needs_ovb,
                needs_shp=needs_shp, uses_cuvettes=uses_cuvettes,
                sort_order=sort_order,
            ))
        db.session.add_all(assays)
        print(f"  Seeded {len(assays)} coag assay calculation flags.")

        # ── CoagProtocol ─────────────────────────────────────────────────────
        proto_rows = [CoagProtocol(**p) for p in _parse_test_protocols(wb)]
        db.session.add_all(proto_rows)
        print(f"  Seeded {len(proto_rows)} protocol rows.")

        db.session.commit()

        # ── Fix protocol defaults to match Usage & Output sheet + SAI X-Ref ──
        # Source: 'Usage & Ouput (Displayed)' col B/C/E:
        #   E='#N/A' = active/selected (DEFAULT), E=0 = not selected.
        #
        # Assay(s)       Wrong default            Correct default
        # PT INN + all   SAI_DADEINNO10x4 (4mL)  SAI_B4212-50 (10x10mL) ✓
        #   Factor INN      ↑ same Innovin base    ↑ same fix applies to all
        # APTT FSL       SAI_B4219-1 (10x2mL)    SAI_B4219-2  (10x10mL) ✓
        # DD INN         SAI_10873852 (small)     SAI_OPBP07   (large)   ✓
        # TT             SAI_281007 only 1 row    ← already correct
        # ── Fix 1: All Innovin-based assays use SAI_B4212-50 (10x10mL) ─────
        # Source: Usage & Ouput (Displayed) col E:
        #   mat=10873933 Innovin 10x10mL_US_SYS E='#N/A' ← ACTIVE/DEFAULT
        #   mat=10873932 Innovin 10x4mL_US_SYS  E=0      ← not selected
        innovin_wrongs = CoagProtocol.query.filter_by(
            r1_sku='SAI_DADEINNO10x4', is_default=True).all()
        for p in innovin_wrongs:
            p.is_default = False
        innovin_corrects = CoagProtocol.query.filter_by(r1_sku='SAI_B4212-50').all()
        for p in innovin_corrects:
            p.is_default = True
            print(f"  Default fix: {p.assay_name} → SAI_B4212-50 (Innovin 10x10mL)")

        # ── Fix 2: APTT FSL → SAI_B4219-2 (Actin FSL 10x10mL) ───────────
        # SAI X-Ref R8: mat=10873832 SAI_B4219-2 col C='DEFAULT'
        _default_fixes = [
            ('APTT FSL', 'SAI_B4219-1',  'SAI_B4219-2'),
            ('DD INN',   'SAI_10873852', 'SAI_OPBP07'),
        ]
        for assay_name, wrong_sku, correct_sku in _default_fixes:
            wrong   = CoagProtocol.query.filter_by(
                assay_name=assay_name, r1_sku=wrong_sku).first()
            correct = CoagProtocol.query.filter_by(
                assay_name=assay_name, r1_sku=correct_sku).first()
            if wrong:
                wrong.is_default = False
            if correct:
                correct.is_default = True
            if wrong or correct:
                print(f"  Default fix: {assay_name} → {correct_sku}")
        db.session.commit()

        coag_count = db.session.execute(
            db.text("SELECT COUNT(*) FROM consumables WHERE instrument_category='coagulation'")
        ).scalar()
        print()
        print("  Summary:")
        print(f"    Analysers (coag):      {Instrument.query.filter_by(instrument_category='coagulation').count()}")
        print(f"    CoagAssayAvailability: {CoagAssayAvailability.query.count()}")
        print(f"    Consumable (coag):     {coag_count}")
        print(f"    CoagAssay (flags):     {CoagAssay.query.count()}")
        print(f"    CoagProtocol:          {CoagProtocol.query.count()}")


if __name__ == '__main__':
    excel_path = sys.argv[1] if len(sys.argv) > 1 else None
    run_seed_coag(excel_path)
    print()
    print("✓ Coag seeding complete.")
