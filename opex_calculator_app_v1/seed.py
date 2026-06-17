"""
Database Seeder — Hematology (Generic Self-Discovering Parser)
===============================================================
Reads all reference data from the OpEx Calculator XLSM workbook.
Populates Consumable (hematology), ConsumptionRate, SystemConfig, and
all standalone instrument tables (A1C, DC-1, SP-50, GloCyte, SENTiFIT).

Consumable rows are tagged: instrument_category='hematology'
  consumable_type='reagent_liquid'  for volume-based reagents
  consumable_type='qc_material'     for counted items with no volume (XN Check, etc.)

Run:
    python seed.py [path_to_excel.xlsm]
"""

import sys, math, os, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import openpyxl

TARGET_SHEETS = ['XN', 'XN-30', 'XNC', 'XNL', '3PD']

_EVENT_KEY_MAP = {
    'cbc':                     'cbc_only',
    'cbc+diff':                'cbc_diff',
    'cbc+diff+wpc':            'cbc_diff_wpc',
    'cbc+diff+ret':            'cbc_diff_ret',
    'cbc+diff+plt-f':          'cbc_diff_pltf',
    'cbc+diff+hpc':            'hpc_mode',
    'whole blood':             'whole_blood',
    'lm':                      'lm_mode',
    'startup - average':       'startup',
    'shutdown':                'shutdown',
    'qc consumption':          'qc_sample',
    'startup - sp-50 daily':   'sp50_startup_daily',
    'per slide on sp-50':      'sp50_per_slide',
    'shutdown sp-50 daily':    'sp50_shutdown_daily',
    'startup - sp-10 daily':   'sp10_startup_daily',
    'per slide on sp-10':      'sp10_per_slide',
    'shutdown sp-10 daily':    'sp10_shutdown_daily',
}

_CONTEXT_OVERRIDES = {
    'low wbc mode': {'cbc+diff': 'low_wbc'},
    'bf mode':      {'cbc+diff': 'bf_mode'},
}

_SKIP_LABELS = {
    'mode change to bf', 'mode change', 'slides/day',
    'startup - sp-50 weekly', 'shutdown sp-50 weekly',
    'startup - sp-10 weekly', 'shutdown sp-10 weekly',
}

def _norm(s): return re.sub(r'\s+', ' ', str(s or '').strip().lower())
def _slug(s): return re.sub(r'[^a-z0-9]+', '_', _norm(s)).strip('_')

def _make_event_key(label, mode_context):
    n = _norm(label)
    if n in _SKIP_LABELS: return None
    ctx = _norm(mode_context)
    if ctx in _CONTEXT_OVERRIDES and n in _CONTEXT_OVERRIDES[ctx]:
        return _CONTEXT_OVERRIDES[ctx][n]
    return _EVENT_KEY_MAP.get(n, _slug(n))

def _to_float(v):
    try: return float(v)
    except: return 0.0

def _to_int_safe(v, default=0):
    """Convert a cell value to int, returning default for None, blanks, and errors like #N/A."""
    if v is None:
        return default
    s = str(v).strip()
    if not s or s.startswith('#'):
        return default
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return default

def _norm_util(v):
    if v is None: return None
    f = float(v)
    return f / 100.0 if f > 1.0 else f


def _parse_packs(ws, instrument_family):
    header_row, cols = None, {}
    for row in ws.iter_rows(max_row=80):
        cm = {str(c.value or '').strip(): c.column for c in row if c.value is not None}
        labels = list(cm.keys())
        if any(l == 'Product' for l in labels) and \
           any('Pack' in l and 'Vol' in l for l in labels) and \
           any('Utiliz' in l for l in labels):
            header_row = row[0].row
            for lbl, col in cm.items():
                if lbl == 'Product':                            cols['product']  = col
                elif 'Pack' in lbl and 'Vol' in lbl:           cols['pack_vol'] = col
                elif 'Utiliz' in lbl:                          cols['utiliz']   = col
                elif 'Usable' in lbl:                          cols['usable']   = col
                elif lbl in ('Min/Yr', 'Min Qty', 'Qty.'):
                    if 'min_yr' not in cols or lbl == 'Min/Yr': cols['min_yr']  = col
            break
    if not header_row:
        print(f"    [WARN] No pack header found in '{instrument_family}'"); return []
    if 'min_yr' not in cols: cols['min_yr'] = 11

    packs = []
    def _safe_cell(v):
        """Return None for Excel error strings (#N/A, #REF!, etc.) and blanks."""
        if v is None: return None
        if isinstance(v, str) and (v.startswith('#') or not v.strip()): return None
        return v

    for r in range(header_row + 1, ws.max_row + 1):
        pv = ws.cell(r, cols['product']).value
        if pv is None or not isinstance(pv, str) or not pv.strip(): break
        product  = pv.strip()
        pack_vol = _safe_cell(ws.cell(r, cols.get('pack_vol', 2)).value)
        utiliz   = _norm_util(_safe_cell(ws.cell(r, cols.get('utiliz', 3)).value))
        usable   = _safe_cell(ws.cell(r, cols.get('usable', 4)).value)
        min_yr   = ws.cell(r, cols['min_yr']).value
        if usable is None and pack_vol is not None and utiliz is not None:
            usable = pack_vol * utiliz
        packs.append({
            'instrument_family':   instrument_family,
            'instrument_category': 'hematology',
            'consumable_type':     'qc_material' if pack_vol is None else 'reagent_liquid',
            'product_name':        product,
            'pack_volume_ml':      _to_float(pack_vol) if pack_vol is not None else None,
            'utilization_pct':     utiliz,
            'usable_volume_ml':    _to_float(usable) if usable is not None else None,
            'min_qty_per_year':    _to_int_safe(min_yr),
        })
    return packs


def _parse_rates(ws, instrument_family):
    pc_cell = None
    for row in ws.iter_rows():
        for cell in row:
            if cell.value and 'Per Cycle' in str(cell.value):
                pc_cell = cell; break
        if pc_cell: break
    if not pc_cell:
        print(f"    [WARN] 'Per Cycle Consumption Tables' not found in '{instrument_family}'"); return []

    pc_col, pc_row = pc_cell.column, pc_cell.row
    ac_col = None
    for col in range(pc_col + 1, ws.max_column + 1):
        v = ws.cell(pc_row, col).value
        if v and 'Annual' in str(v): ac_col = col; break
    end_col = ac_col if ac_col else ws.max_column + 1

    rates, sort_order = [], 0
    current_mode, current_reagents, sp_mode = None, {}, False

    for row_num in range(pc_row + 1, ws.max_row + 1):
        label  = str(ws.cell(row_num, pc_col).value or '').strip()
        data   = {col: ws.cell(row_num, col).value for col in range(pc_col + 1, end_col)}
        non_none = [(col, v) for col, v in data.items() if v is not None and str(v).strip()]
        if not label and not non_none: continue
        if not label: continue
        all_strings = bool(non_none) and all(isinstance(v, str) for _, v in non_none)
        if all_strings:
            current_mode = label
            sp_mode = any(t in label for t in ('SP-50', 'SP-10'))
            current_reagents = {col: str(v).strip() for col, v in non_none if str(v).strip()}
            continue
        if current_mode is None: continue
        if sp_mode:
            ln = label.lower()
            if 'daily' not in ln and 'per slide' not in ln: continue
        event_key = _make_event_key(label, current_mode)
        if event_key is None: continue
        for col, reagent in current_reagents.items():
            raw = data.get(col, 0.0)
            try: volume = float(raw) if raw is not None else 0.0
            except: continue
            rates.append({
                'instrument_family': instrument_family,
                'event_type':        event_key,
                'event_label':       label,
                'mode_context':      current_mode,
                'reagent_name':      reagent,
                'volume_ml':         volume,
                'sort_order':        sort_order,
            })
            sort_order += 1
    return rates


def _parse_system_configs(ws, instrument_family):
    configs = []
    for row in ws.iter_rows():
        cm = {str(c.value or '').strip(): c.column for c in row if c.value is not None}
        labels = list(cm.keys())
        if 'MODEL' not in labels: continue
        if not any(k in labels for k in ('XN-10 Modules', '# XN-20', "# SP's")): continue
        model_col = cm.get('MODEL'); xn10_col = cm.get('XN-10 Modules')
        xn20_col  = cm.get('# XN-20'); sp_col = cm.get("# SP's")
        qc3_col   = cm.get('1 x 3 QC (3)'); qc6_col = cm.get('2 x 3 QC (6)')
        qc9_col   = cm.get('3 x 3 QC (9)')
        if not model_col: continue
        for mr in range(row[0].row + 1, ws.max_row + 1):
            mn = ws.cell(mr, model_col).value
            if not mn or not isinstance(mn, str): continue
            xn10 = ws.cell(mr, xn10_col).value if xn10_col else None
            xn20 = ws.cell(mr, xn20_col).value if xn20_col else None
            sp   = ws.cell(mr, sp_col).value   if sp_col   else None
            if xn10 is None and xn20 is None and sp is None: continue
            configs.append({
                'model_code':        mn.strip(),
                'instrument_family': instrument_family,
                'xn10_modules':      int(xn10) if xn10 is not None else 0,
                'xn20_count':        int(xn20) if xn20 is not None else 0,
                'sp_count':          int(sp)   if sp   is not None else 0,
                'total_analyzers':   (int(xn10 or 0) + int(xn20 or 0)),
                'qc_sets_3':         int(ws.cell(mr, qc3_col).value or 0) if qc3_col else 0,
                'qc_sets_6':         int(ws.cell(mr, qc6_col).value or 0) if qc6_col else 0,
                'qc_sets_9':         int(ws.cell(mr, qc9_col).value or 0) if qc9_col else 0,
            })
        break
    return configs


def run_seed(excel_path, app=None):
    if app is None:
        from app import create_app, db
        from app.models import (
            Instrument, Consumable, ConsumptionRate, SystemConfig,
            A1CProduct, DC1LookupRow, DC1Product,
            SP50LookupRow, GloCyteReagent, SENTiFITProduct,
            CoagAssay, CoagProtocol,
        )
        app = create_app()
    else:
        from app import db
        from app.models import (
            Instrument, Consumable, ConsumptionRate, SystemConfig,
            A1CProduct, DC1LookupRow, DC1Product,
            SP50LookupRow, GloCyteReagent, SENTiFITProduct,
            CoagAssay, CoagProtocol,
        )

    print(f"Loading workbook: {excel_path}")
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    available = [s for s in TARGET_SHEETS if s in wb.sheetnames]
    print(f"Target sheets found: {available}")

    with app.app_context():
        # Clear all tables in safe dependency order
        for mdl in [CoagProtocol, CoagAssay,
                    SENTiFITProduct, GloCyteReagent, SP50LookupRow,
                    DC1Product, DC1LookupRow, A1CProduct,
                    SystemConfig, ConsumptionRate,
                    Consumable,   # replaces InstrumentPack + CoagProduct
                    Instrument]:
            mdl.query.delete()
        db.session.commit()
        print("Cleared existing data.")

        # ── Instruments ───────────────────────────────────────────────────────
        instruments = [
            Instrument(instrument_category='hematology', code='XN',       name='XN Hematology Analyzer',          category='Hematology',    sort_order=1),
            Instrument(instrument_category='hematology', code='XN-30',    name='XN-30 Body Fluid Analyzer',        category='Hematology',    sort_order=2),
            Instrument(instrument_category='hematology', code='A1C',      name='VARIANT II HbA1c Analyzer',        category='Point of Care', sort_order=3),
            Instrument(instrument_category='hematology', code='DC-1 PPA', name='DC-1 PPA Digital Cell Morphology', category='Morphology',    sort_order=4),
            Instrument(instrument_category='hematology', code='SP-50',    name='SP-50 Sample Processor',           category='Automation',    sort_order=5),
            Instrument(instrument_category='hematology', code='GloCyte',  name='GloCyte CSF Analyzer',             category='Body Fluid',    sort_order=6),
            Instrument(instrument_category='hematology', code='SENTiFIT', name='SENTiFIT FOB Analyzer',            category='GI Diagnostics',sort_order=7),
        ]
        db.session.add_all(instruments)
        db.session.commit()
        print(f"  Seeded {len(instruments)} instruments.")

        # ── Hematology Consumables (formerly InstrumentPack) ──────────────────
        all_consumables = []
        for shname in available:
            ws = wb[shname]
            packs = _parse_packs(ws, shname)
            print(f"  [{shname}] discovered {len(packs)} pack variants")
            seen_names = set()
            for p in packs:
                p['is_primary']  = p['product_name'] not in seen_names
                p['sort_order']  = len(all_consumables)
                seen_names.add(p['product_name'])
                all_consumables.append(Consumable(**p))
        db.session.add_all(all_consumables)
        db.session.commit()
        print(f"  Total instrument packs seeded: {len(all_consumables)}")

        # ── Consumption Rates ─────────────────────────────────────────────────
        all_rates = []
        for shname in available:
            ws = wb[shname]
            raw_rates = _parse_rates(ws, shname)
            seen = {}
            for r in raw_rates:
                key = (r['instrument_family'], r['event_type'], r['reagent_name'])
                seen[key] = r
            family_rates = list(seen.values())
            n_evt = len({r['event_type'] for r in family_rates})
            n_rea = len({r['reagent_name'] for r in family_rates})
            print(f"  [{shname}] discovered {len(family_rates)} rate cells "
                  f"({n_evt} event types × up to {n_rea} reagents)")
            for i, r in enumerate(family_rates):
                r['sort_order'] = len(all_rates) + i
                all_rates.append(ConsumptionRate(**r))
        db.session.add_all(all_rates)
        db.session.commit()
        print(f"  Total consumption rate cells seeded: {len(all_rates)}")

        # ── System Configs ────────────────────────────────────────────────────
        all_configs = []
        for shname in available:
            ws = wb[shname]
            configs = _parse_system_configs(ws, shname)
            if configs:
                print(f"  [{shname}] discovered {len(configs)} system model configs")
                all_configs += [SystemConfig(**c) for c in configs]
        db.session.add_all(all_configs)
        db.session.commit()
        print(f"  Total system configs seeded: {len(all_configs)}")

        # ── A1C ──────────────────────────────────────────────────────────────
        a1c = [
            A1CProduct(part_number='12000447',  product_name='VARIANT II HbA1c Test Kit 2.0',  pack_size=2500, product_type='test_kit',   sort_order=1),
            A1CProduct(part_number='171',        product_name='Liquichek QC (L1) (6x1 mL)',     pack_size=6,    product_type='qc',         fixed_qty=12, sort_order=2),
            A1CProduct(part_number='172',        product_name='Liquichek QC (L2) (6x1 mL)',     pack_size=6,    product_type='qc',         fixed_qty=12, sort_order=3),
            A1CProduct(part_number='2702456-NC', product_name='Elution Buffer A',               pack_size=None, product_type='consumable', fixed_qty=12, sort_order=4),
            A1CProduct(part_number='2702457-NC', product_name='Elution Buffer B (2500 mL)',     pack_size=2500, product_type='consumable', fixed_qty=12, sort_order=5),
            A1CProduct(part_number='2702730',    product_name='Wash/Diluent Set',               pack_size=None, product_type='consumable', fixed_qty=12, sort_order=6),
        ]
        db.session.add_all(a1c); db.session.commit()
        print(f"  Seeded {len(a1c)} A1C products.")

        # ── DC-1 ─────────────────────────────────────────────────────────────
        if 'DC-1 PPA' not in wb.sheetnames:
            print("  [SKIP] DC-1 PPA sheet not found — skipping DC-1 lookup rows.")
            db.session.add_all([
                DC1Product(part_number='1002093', product_name='DC-1 Smart Card 300', product_type='smart_card_300', sort_order=1),
                DC1Product(part_number='1002094', product_name='DC-1 Smart Card 900', product_type='smart_card_900', sort_order=2),
                DC1Product(part_number='1002095', product_name='DC-1 Consumables Kit', product_type='consumable', sort_order=3),
            ]); db.session.commit()
        else:
            ws_dc1 = wb['DC-1 PPA']
            dc1_rows = []
            for r in ws_dc1.iter_rows(min_row=12, max_row=118, min_col=1, max_col=3, values_only=True):
                lo, sc300, sc900 = r
                if lo is not None and str(lo).strip() not in ('', 'Annual Reviews'):
                    try:
                        lo_int = int(float(str(lo).replace(',', '')))
                        dc1_rows.append(DC1LookupRow(volume_from=lo_int, volume_to=lo_int,
                                                      smart_card_300=int(sc300 or 0),
                                                      smart_card_900=int(sc900 or 0)))
                    except: pass
            db.session.add_all(dc1_rows)
            dc1_prods = [
                DC1Product(part_number='1002093', product_name='DC-1 Smart Card 300', product_type='smart_card_300', sort_order=1),
                DC1Product(part_number='1002094', product_name='DC-1 Smart Card 900', product_type='smart_card_900', sort_order=2),
                DC1Product(part_number='1002095', product_name='DC-1 Consumables Kit', product_type='consumable',    sort_order=3),
            ]
            db.session.add_all(dc1_prods); db.session.commit()
            print(f"  Seeded {len(dc1_rows)} DC-1 lookup rows + {len(dc1_prods)} DC-1 products.")

        # ── SP-50 ─────────────────────────────────────────────────────────────
        if 'SP-50 Calculation Table' not in wb.sheetnames:
            print("  [SKIP] SP-50 Calculation Table sheet not found.")
        else:
            ws_sp50 = wb['SP-50 Calculation Table']
            _pack = {'dcl':19000,'methanol':3596.13,'stain1':3596.13,'conc_buffer':950,
                     'phos_buffer':3596.13,'di_water':3785.4,'di_water_conc':1000}
            def _to_c(ml, p): return math.ceil(ml / p) if ml and p > 0 else 0
            sp50_rows = []
            for row in ws_sp50.iter_rows(min_row=5, max_row=29, min_col=10, max_col=17, values_only=True):
                spd, dcl, meth, st1, conc, phos, di, di2 = row
                if spd is not None:
                    sp50_rows.append(SP50LookupRow(config_type='single', slides_per_day=int(spd),
                        dcl_containers=_to_c(dcl,_pack['dcl']), methanol_containers=_to_c(meth,_pack['methanol']),
                        stain1_containers=_to_c(st1,_pack['stain1']), conc_buffer_containers=_to_c(conc,_pack['conc_buffer']),
                        phosphate_buffer_containers=_to_c(phos,_pack['phos_buffer']),
                        deionized_water_containers=_to_c(di,_pack['di_water']),
                        deionized_water_conc_containers=_to_c(di2,_pack['di_water_conc'])))
            for row in ws_sp50.iter_rows(min_row=35, max_row=59, min_col=11, max_col=20, values_only=True):
                spd, dcl, meth, st1, st2, conc, phos, di, di2, _ = row
                if spd is not None:
                    sp50_rows.append(SP50LookupRow(config_type='double', slides_per_day=int(spd),
                        dcl_containers=_to_c(dcl,_pack['dcl']), methanol_containers=_to_c(meth,_pack['methanol']),
                        stain1_containers=_to_c(st1,_pack['stain1']), conc_buffer_containers=_to_c(conc,_pack['conc_buffer']),
                        phosphate_buffer_containers=_to_c(phos,_pack['phos_buffer']),
                        deionized_water_containers=_to_c(di,_pack['di_water']),
                        deionized_water_conc_containers=_to_c(di2,_pack['di_water_conc'])))
            db.session.add_all(sp50_rows); db.session.commit()
            print(f"  Seeded {len(sp50_rows)} SP-50 lookup rows.")

        # ── GloCyte ──────────────────────────────────────────────────────────
        glo = [
            GloCyteReagent(part_number='111010', product_name='Cartridge',      product_type='cartridge',   pack_size=200,  tests_per_pack=100, min_qty_per_year=0,  csf_analysis_qty=2,  qc_test_qty=4,   background_check_qty=2,  sort_order=1),
            GloCyteReagent(part_number='111011', product_name='RBC Reagent',    product_type='rbc_reagent', pack_size=1,    tests_per_pack=180, min_qty_per_year=9,  csf_analysis_qty=30, qc_test_qty=0,   background_check_qty=90, sort_order=2),
            GloCyteReagent(part_number='111012', product_name='TNC Reagent',    product_type='tnc_reagent', pack_size=1,    tests_per_pack=180, min_qty_per_year=9,  csf_analysis_qty=30, qc_test_qty=0,   background_check_qty=90, sort_order=3),
            GloCyteReagent(part_number='111013', product_name='Controls (H/L)', product_type='controls',    pack_size=1,    tests_per_pack=None,min_qty_per_year=12, csf_analysis_qty=0,  qc_test_qty=60,  background_check_qty=0,  sort_order=4),
            GloCyteReagent(part_number=None,     product_name='Tips',           product_type='tips',        pack_size=960,  tests_per_pack=192, min_qty_per_year=0,  csf_analysis_qty=5,  qc_test_qty=10,  background_check_qty=5,  sort_order=5),
        ]
        db.session.add_all(glo); db.session.commit()
        print(f"  Seeded {len(glo)} GloCyte reagents.")

        # ── SENTiFIT ─────────────────────────────────────────────────────────
        sf = [
            SENTiFITProduct(analyzer_model='800', item_number=1, item_name='SENTiFIT® pierceTube',          ref_code='1156188', package_description='100 pcs',               product_type='tube',       tests_per_kit=100,  sort_order=1),
            SENTiFITProduct(analyzer_model='800', item_number=2, item_name='SENTiFIT® FOB Gold® latex Wide', ref_code='1156012', package_description='R1:2x60 + R2:6x20',    product_type='reagent',    tests_per_kit=1410, sort_order=2),
            SENTiFITProduct(analyzer_model='800', item_number=3, item_name='Sample cups - 3 mL',            ref_code='SD6007',  package_description='6,000 pcs',             product_type='consumable', tests_per_kit=6000, sort_order=3),
            SENTiFITProduct(analyzer_model='800', item_number=4, item_name='FOB Gold® Screen Diluent',      ref_code='1157501', package_description='2x20 mL',               product_type='diluent',    tests_per_kit=368,  sort_order=4),
            SENTiFITProduct(analyzer_model='800', item_number=5, item_name='Fob Gold® Calibrator Wide',     ref_code='1157401', package_description='Dil 1x5mL + Cal 1x2mL', product_type='calibrator', tests_per_kit=None, sort_order=5, notes='1 kit/month'),
            SENTiFITProduct(analyzer_model='800', item_number=6, item_name='Fob Gold® Control Set Wide',    ref_code='1157103', package_description='2x(1x2) mL',            product_type='control',    tests_per_kit=None, sort_order=6, notes='1 kit per 10 working sessions'),
            SENTiFITProduct(analyzer_model='270', item_number=1, item_name='SENTiFIT® pierceTube',          ref_code='1156188', package_description='100 pcs',               product_type='tube',       tests_per_kit=100,  sort_order=1),
            SENTiFITProduct(analyzer_model='270', item_number=2, item_name='SENTiFIT® FOB Gold® latex Wide', ref_code='1156008', package_description='R1:2x20 + R2:2x20',    product_type='reagent',    tests_per_kit=500,  sort_order=2),
            SENTiFITProduct(analyzer_model='270', item_number=3, item_name='Wash solution C-1',             ref_code='SF0010',  package_description='500 mL',               product_type='wash',       tests_per_kit=None, sort_order=3),
            SENTiFITProduct(analyzer_model='270', item_number=4, item_name='Wash solution N. 3',            ref_code='SF0008',  package_description='500 mL',               product_type='wash',       tests_per_kit=None, sort_order=4),
            SENTiFITProduct(analyzer_model='270', item_number=5, item_name='Wash solution N. 9',            ref_code='SF0009',  package_description='500 mL',               product_type='wash',       tests_per_kit=None, sort_order=5),
            SENTiFITProduct(analyzer_model='270', item_number=6, item_name='Sample cups - 3 mL',            ref_code='SD6007',  package_description='6,000 pcs',             product_type='consumable', tests_per_kit=6000, sort_order=6),
            SENTiFITProduct(analyzer_model='270', item_number=7, item_name='FOB Gold® Screen Diluent',      ref_code='1157501', package_description='2x20 mL',               product_type='diluent',    tests_per_kit=358,  sort_order=7),
            SENTiFITProduct(analyzer_model='270', item_number=8, item_name='Fob Gold® Calibrator Wide',     ref_code='1157401', package_description='Dil 1x5mL + Cal 1x2mL', product_type='calibrator', tests_per_kit=None, sort_order=8, notes='1 kit/month'),
            SENTiFITProduct(analyzer_model='270', item_number=9, item_name='Fob Gold® Control Set Wide',    ref_code='1157103', package_description='2x(1x2) mL',            product_type='control',    tests_per_kit=None, sort_order=9, notes='1 kit per 10 working sessions'),
        ]
        db.session.add_all(sf); db.session.commit()
        print(f"  Seeded {len(sf)} SENTiFIT products.")

        print("\n✓ Database seeding complete.")


_HEMA_XLSM_CANDIDATES = [
    'Excel_Dev_Version_QA_-_Opex_Calculator_082625_003P1_-_Copy.xlsm',
    'Opex_Calculator.xlsm',
    'OpEx_Calculator.xlsm',
]


if __name__ == '__main__':
    if len(sys.argv) > 1:
        excel_file = sys.argv[1]
    else:
        base = os.path.dirname(os.path.abspath(__file__))
        excel_file = None
        for candidate in _HEMA_XLSM_CANDIDATES:
            full = os.path.join(base, candidate)
            if os.path.exists(full):
                excel_file = full
                break
        if excel_file is None:
            sys.exit(
                "Hematology workbook not found in script directory.\n"
                "Pass the path explicitly:\n"
                "  python seed.py /path/to/Opex_Calculator.xlsm"
            )
    run_seed(excel_file)
