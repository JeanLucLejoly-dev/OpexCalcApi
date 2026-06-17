"""
OpEx Calculator REST API  — v1
================================
Accepts POST requests in the same field format that the Excel COM bridge
writes to the XLSM workbook (field names match INPUT_CELLS in excel_bridge.py,
percentages as decimals, e.g. 5% → 0.05).

Returns a JSON response whose keys exactly match the OUTPUT_CELLS dict in
excel_bridge.py — so the original Salesforce integration can swap the XLSM
endpoint for this URL with no changes to the caller.

Endpoint
--------
    POST  /api/v1/calculate
    GET   /api/v1/health
    GET   /api/v1/schema        ← documents every accepted input field

Authentication
--------------
    Header:       X-API-Key: <key>
    Query param:  ?api_key=<key>
    Default key:  opex-dev-key-2025   (override with API_KEY env var)

Input fields  (all optional except daily_volume)
--------------
  Identical to the XLSM input cells:
    daily_volume            int/float  — tests per operating day         (D6)
    days_per_week           int        — 1–7, default 5                  (D7)
    controls_per_day        int        — QC runs/day, default 2          (D9)
    startup_shutdown_cycles int        — per day, default 1              (D13)
    bf_monthly              float      — body fluid tests/month          (D14)
    hpc_monthly             float      — HPC tests/month                 (D15)
    repeat_rate             float      — decimal, e.g. 0.05 = 5%        (D16)
    pct_low_wbc             float      — decimal                         (D17)
    pct_plt_f               float      — decimal                         (D18)
    pct_wpc                 float      — decimal                         (D19)
    pct_review_rate         float      — decimal                         (D22)
    sp50_stain_mode         int        — 1=single, 2=double              (D24)
    pct_cbc_only            float      — decimal                         (D25)
    pct_cbc_diff_ret        float      — decimal (RET channel)           (D26)
    pct_cbc_diff            float      — decimal (CBC+Diff)              (D28)

  Extra fields accepted for multi-instrument or metadata (not in XLSM):
    model_code              str        — e.g. "XN3100-111" (SystemConfig lookup)
    instruments             list[str]  — e.g. ["XN","A1C"]; default ["XN"]
    a1c_daily               float      — A1C tests/day
    dc1_review_rate_pct     float      — DC-1 review rate %
    glocyte_csf_monthly     float
    glocyte_qc_per_day      int
    glocyte_bg_check_per_day int
    glocyte_days_per_month  float
    sentifit_daily          float
    sentifit_model          str        — "800" or "270"
    opportunity_id          str        — passed through to response
    quote_id                str        — passed through to response
    account_name            str        — passed through to response

Output  (mirrors XLSM OUTPUT_CELLS — integer pack quantities)
------
    {
      "CELLPACK DCL":       489,
      "CELLSHEATH C":       248,
      "SULFOLYSER":          29,
      "Lysercell WNR":       88,
      "Fluorocell WNR":      36,
      "Lysercell WDF":       87,
      "Fluorocell WDF":      69,
      "Lysercell WPC":        0,
      "Fluorocell WPC":       0,
      "CELLPACK DFL":         0,
      "Fluorocell RET":       0,
      "Fluorocell PLT":       0,
      "CELLCLEAN Auto":       0,
      "DC-1 Smart Card 300":  0,
      "DC-1 Smart Card 900":  0,
      "_meta": { ... }
    }

  All OUTPUT_CELLS keys are always present; value is 0 if not applicable.
  Keys with leading underscore are metadata, not reagent quantities.
"""

import os
import time
import math
from functools import wraps
from flask import Blueprint, request, jsonify, current_app

from app import db
from app.models import (
    Instrument, Consumable, ConsumptionRate, SystemConfig,
    A1CProduct, DC1LookupRow, DC1Product,
    SP50LookupRow, GloCyteReagent, SENTiFITProduct, CoagProtocol, CoagSettings,
)
from app.calculator.engines.core import UserInputs, calculate_annual_volumes
from app.calculator.engines.xn import calculate_xn
from app.calculator.engines.instruments import (
    calculate_a1c, calculate_dc1, calculate_glocyte,
    calculate_sentifit, calculate_sp50,
)

api_bp = Blueprint('api', __name__)


# ── Auth ──────────────────────────────────────────────────────────────────────

def _api_key():
    return os.environ.get('API_KEY', 'opex-dev-key-2025')

def require_api_key(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        key = (request.headers.get('X-API-Key') or
               request.args.get('api_key', ''))
        if key != _api_key():
            return jsonify({
                'error': 'Unauthorized',
                'message': 'Provide a valid API key via X-API-Key header or api_key query param.'
            }), 401
        return f(*args, **kwargs)
    return decorated


# ── Output skeleton (always returned, mirrors OUTPUT_CELLS exactly) ───────────

_OUTPUT_KEYS = [
    'CELLPACK DCL',
    'CELLSHEATH C',
    'SULFOLYSER',
    'Lysercell WNR',
    'Fluorocell WNR',
    'Lysercell WDF',
    'Fluorocell WDF',
    'Lysercell WPC',
    'Fluorocell WPC',
    'CELLPACK DFL',
    'Fluorocell RET',
    'Fluorocell PLT',
    'CELLCLEAN Auto',
    'DC-1 Smart Card 300',
    'DC-1 Smart Card 900',
]


def _empty_output():
    """Return a zeroed output dict with all OUTPUT_CELLS keys present."""
    return {k: 0 for k in _OUTPUT_KEYS}


# ── Input parsing ─────────────────────────────────────────────────────────────

def _f(data, key, default=0.0):
    try:
        return float(data.get(key, default) or default)
    except (ValueError, TypeError):
        return float(default)

def _i(data, key, default=0):
    try:
        return int(data.get(key, default) or default)
    except (ValueError, TypeError):
        return int(default)

def _b(data, key, default=False):
    v = data.get(key, default)
    if isinstance(v, bool):
        return v
    return str(v).lower() in ('1', 'true', 'yes', 'on')

def _s(data, key, default=''):
    return str(data.get(key, default) or default)


def _build_inputs(data: dict) -> UserInputs:
    """
    Map the Excel-format request body to a UserInputs instance.
    Percentages arrive as decimals (0.05) matching what the bridge writes.
    controls_per_day is D9 in the sheet (not in INPUT_CELLS but accepted here).
    """
    instruments = data.get('instruments', ['XN'])
    if isinstance(instruments, str):
        instruments = [instruments]

    # sp50_stain_mode: 1=single, 2=double (matches D24 in sheet)
    sp50_stain_mode = _i(data, 'sp50_stain_mode', 1)

    return UserInputs(
        instrument_code          = instruments[0] if instruments else 'XN',
        model_code               = _s(data, 'model_code'),
        daily_volume             = _f(data, 'daily_volume'),
        days_per_week            = _i(data, 'days_per_week', 5),
        repeat_rate              = _f(data, 'repeat_rate', 0.03),   # already decimal
        # Test mix — arrive as decimals matching D25–D28
        pct_cbc_only             = _f(data, 'pct_cbc_only'),
        pct_cbc_diff             = _f(data, 'pct_cbc_diff'),
        pct_cbc_diff_ret         = _f(data, 'pct_cbc_diff_ret'),
        pct_plt_f                = _f(data, 'pct_plt_f'),
        pct_wpc                  = _f(data, 'pct_wpc'),
        pct_low_wbc              = _f(data, 'pct_low_wbc'),
        pct_hpc                  = 0.0,                             # not in XLSM input cells
        pct_review_rate          = _f(data, 'pct_review_rate'),
        # Operational
        startup_shutdown_cycles  = _i(data, 'startup_shutdown_cycles', 1),
        controls_per_day         = _i(data, 'controls_per_day', 2),
        # Monthly
        bf_monthly               = _f(data, 'bf_monthly'),
        hpc_monthly              = _f(data, 'hpc_monthly'),
        # SP-50
        sp50_present             = sp50_stain_mode > 0,
        sp50_double_stain        = sp50_stain_mode == 2,
        # Other instruments
        a1c_daily                = _f(data, 'a1c_daily'),
        glocyte_csf_monthly      = _f(data, 'glocyte_csf_monthly'),
        glocyte_qc_per_day       = _f(data, 'glocyte_qc_per_day', 2),
        glocyte_bg_check_per_day = _f(data, 'glocyte_bg_check_per_day'),
        glocyte_days_per_month   = _f(data, 'glocyte_days_per_month', 22),
        sentifit_daily           = _f(data, 'sentifit_daily'),
        sentifit_model           = _s(data, 'sentifit_model', '800'),
        dc1_review_rate_pct      = _f(data, 'dc1_review_rate_pct'),
    )


# ── Known single-instrument codes ────────────────────────────────────────────
# Any instrument code NOT in this set is treated as a system model_code and
# looked up in SystemConfig.  The resolved module counts are used for XN calcs.

_KNOWN_INSTRUMENT_CODES = {
    'XN', 'XN-30', 'XNC', 'XNL',
    'SP-50', 'SP-10',
    'A1C', 'DC-1 PPA', 'DC1',
    'GloCyte', 'SENTiFIT',
    '3PD', 'UC',
}


def _resolve_system(data: dict) -> dict:
    """
    Determine num_analyzers, num_sp50, instruments list, and the resolved
    model_code / config by applying this priority order:

    1. If 'instruments' contains an unrecognised code (not in _KNOWN_INSTRUMENT_CODES),
       treat that code as a model_code and look it up in SystemConfig.
    2. If 'model_code' is provided, look it up in SystemConfig.
    3. If 'num_analyzers' / 'num_sp50' are provided explicitly, use those.
    4. Otherwise default to 1 XN analyzer, 0 SP-50.

    Returns a dict:
      {
        'instruments':    list of known instrument codes to calculate,
        'num_analyzers':  int,
        'num_sp50':       int,
        'num_sp10':       int,
        'model_code':     str,    # resolved model code (may differ from input)
        'cfg':            SystemConfig | None,
        'warnings':       list[str],
      }
    """
    warnings  = []
    cfg       = None
    resolved_model_code = _s(data, 'model_code')

    raw_instruments = data.get('instruments', ['XN'])
    if isinstance(raw_instruments, str):
        raw_instruments = [raw_instruments]

    # Separate known instrument codes from unknown ones
    known   = [c for c in raw_instruments if c in _KNOWN_INSTRUMENT_CODES]
    unknown = [c for c in raw_instruments if c not in _KNOWN_INSTRUMENT_CODES]

    # Treat any unknown code as a model_code (first one wins)
    if unknown:
        candidate = unknown[0]
        if len(unknown) > 1:
            warnings.append(
                f"Multiple unrecognised instrument codes {unknown}; "
                f"using '{candidate}' as model_code."
            )
        resolved_model_code = candidate
        # Unknown codes become XN calculations — the system config tells us
        # how many modules; we don't add the raw string to instruments list
        if 'XN' not in known:
            known.insert(0, 'XN')

    # Look up SystemConfig by model_code
    if resolved_model_code:
        cfg = SystemConfig.query.filter_by(model_code=resolved_model_code).first()
        if cfg is None:
            warnings.append(
                f"Model code '{resolved_model_code}' not found in SystemConfig — "
                f"defaulting to 1 analyzer, 0 SP."
            )

    # Determine module counts
    if cfg is not None:
        # XN-10 and XN-20 are both treated as XN analyzers
        num_analyzers = (cfg.xn10_modules or 0) + (cfg.xn20_count or 0)
        num_analyzers = max(1, num_analyzers)
        num_sp50      = cfg.sp_count or 0
        num_sp10      = 0   # SP-10 not yet in SystemConfig schema
        # If the config has SPs, make sure SP-50 engine runs too
        if num_sp50 > 0 and 'SP-50' not in known:
            known.append('SP-50')
    else:
        num_analyzers = max(1, _i(data, 'num_analyzers', 1))
        num_sp50      = _i(data, 'num_sp50', 0)
        num_sp10      = _i(data, 'num_sp10', 0)

    # Final instrument list — always at least ['XN'] if nothing else
    instruments = known if known else ['XN']

    return {
        'instruments':   instruments,
        'num_analyzers': num_analyzers,
        'num_sp50':      num_sp50,
        'num_sp10':      num_sp10,
        'model_code':    resolved_model_code,
        'cfg':           cfg,
        'warnings':      warnings,
    }


# ── Coag input builder (general engine) ──────────────────────────────────────

# Mapping from old key-based format to assay names in the general engine
_SAI_KEY_TO_ASSAY = {
    'fvl':             'Factor V Leiden',
    'at':              'INNOVANCE AT',
    'heparin':         'INNOVANCE Heparin',
    'protein_c':       'Protein C (Clot)',
    'a2_antiplasmin':  'a2-Antiplasmin',
    'plasminogen':     'Plasminogen',
    'antixa_heparin':  'INNOVANCE Anti-Xa',
    'antixa_apixaban': 'INNOVANCE Anti-Xa',   # combined into same assay
}

def _build_general_coag_inputs(data: dict):
    """
    Build GeneralCoagInputs from either:
    1. New format: {"assays": [{"assay_name": "PT INN", "annual_workload": 5000, ...}, ...]}
    2. Legacy key format: {"fvl_workload": 200, "at_workload": 500, ...}
    3. Structured legacy: {"coag_assays": {"fvl": {"annual_workload": 200, ...}, ...}}
    """
    from app.calculator.engines.coag_general import GeneralCoagInputs, GeneralAssayInput

    analyser_code = _s(data, 'analyser_code', 'CS-5100')
    days_per_week = _i(data, 'days_per_week', 7)
    hours_per_day = _i(data, 'hours_per_day', 8)
    product_name  = _s(data, 'product_name', '')
    market_mode   = _s(data, 'market_mode', 'US')
    ous_mode = ('OUS' in product_name.upper()) or (market_mode.upper() == 'OUS')

    assay_list = data.get('assays')  # new format

    if assay_list:
        # New assay-list format
        assay_inputs = []
        for a in assay_list:
            rr = float(a.get('repeat_rate', 0.05) or 0.05)
            if rr > 1: rr /= 100
            assay_inputs.append(GeneralAssayInput(
                assay_name      = a['assay_name'],
                annual_workload = float(a.get('annual_workload', 0) or 0),
                repeat_rate     = rr,
                qc_per_day      = int(a.get('qc_per_day', 3) or 3),
            ))
    else:
        # Legacy key-based format — map to assay names
        coag_dict = data.get('coag_assays', {})
        assay_inputs = []
        seen_antixa = False
        for key, assay_name in _SAI_KEY_TO_ASSAY.items():
            # Skip duplicate Anti-Xa (antixa_heparin and antixa_apixaban both map to INNOVANCE Anti-Xa)
            if assay_name == 'INNOVANCE Anti-Xa' and seen_antixa:
                continue
            if coag_dict:
                entry = coag_dict.get(key, {})
                wl = float(entry.get('annual_workload', 0) or 0)
                # For Anti-Xa, sum heparin + apixaban workloads
                if key == 'antixa_heparin':
                    wl += float((coag_dict.get('antixa_apixaban') or {}).get('annual_workload', 0) or 0)
                rr = float(entry.get('repeat_rate', 0.05) or 0.05)
                if rr > 1: rr /= 100
                qpd = int(entry.get('qc_per_day', 3) or 3)
            else:
                wl = _f(data, f'{key}_workload')
                if key == 'antixa_heparin':
                    wl += _f(data, 'antixa_apixaban_workload')
                rr = _f(data, f'{key}_repeat', 5)
                if rr > 1: rr /= 100
                qpd = _i(data, f'{key}_qc_per_day', 3)
            if wl > 0:
                assay_inputs.append(GeneralAssayInput(assay_name, wl, rr, qpd))
            if assay_name == 'INNOVANCE Anti-Xa':
                seen_antixa = True

    return GeneralCoagInputs(
        analyser_code = analyser_code,
        days_per_week = days_per_week,
        hours_per_day = hours_per_day,
        assays        = assay_inputs,
        ous_mode      = ous_mode,
    )


# ── /api/v1/calculate ─────────────────────────────────────────────────────────

@api_bp.route('/api/v1/calculate', methods=['POST'])
@require_api_key
def calculate():
    t0 = time.time()

    # Accept JSON or form data
    data = request.get_json(silent=True) or request.form.to_dict()
    if not data:
        return jsonify({'error': 'Request body must be JSON or form data.'}), 400

    # daily_volume is required for XN/hematology — optional for coag-only calls
    has_coag  = bool(data.get('coag_assays') or data.get('analyser_code'))
    has_hema  = _f(data, 'daily_volume') > 0
    if not has_hema and not has_coag:
        return jsonify({'error': "'daily_volume' required for hematology, "
                                  "or provide 'coag_assays' for hemostasis."}), 422

    # Resolve system config — handles model codes, unknown instrument codes,
    # multi-module systems, and explicit num_analyzers/num_sp50 overrides.
    sys = _resolve_system(data)
    instruments   = sys['instruments']
    num_analyzers = sys['num_analyzers']
    num_sp50      = sys['num_sp50']
    num_sp10      = sys['num_sp10']
    resolved_model_code = sys['model_code']

    try:
        inputs  = _build_inputs(data)
        # Patch inputs with resolved module counts so engines see correct values
        inputs.num_analyzers = num_analyzers
        inputs.num_sp50      = num_sp50
        inputs.num_sp10      = num_sp10
        inputs.model_code    = resolved_model_code
        inputs.sp50_present  = num_sp50 > 0 or inputs.sp50_present
        volumes = calculate_annual_volumes(inputs)
    except Exception as e:
        return jsonify({'error': 'Input parsing failed.', 'detail': str(e)}), 422

    # Start with a zeroed output dict — same keys as OUTPUT_CELLS
    output = _empty_output()
    detail = {}   # per-reagent breakdown returned under _detail key

    # ── XN ───────────────────────────────────────────────────────────────────
    if 'XN' in instruments and has_hema:
        xn_packs = (Consumable.query
                    .filter_by(instrument_family='XN')
                    .order_by(Consumable.sort_order).all())
        xn_rates = ConsumptionRate.query.filter_by(instrument_family='XN').all()

        xn_res = calculate_xn(volumes, xn_packs, xn_rates,
                               num_analyzers=num_analyzers,
                               num_sp50=num_sp50, num_sp10=num_sp10)

        for r in xn_res.reagents:
            name = r.reagent_name
            if name in output:
                output[name] = r.packs_recommended
            detail[name] = {
                'packs':        r.packs_recommended,
                'pack_vol_ml':  r.pack_volume_ml,
                'annual_ml':    r.annual_usage_ml,
                'min_enforced': r.min_enforced,
            }

    # ── DC-1 PPA ─────────────────────────────────────────────────────────────
    if 'DC-1 PPA' in instruments or 'DC1' in instruments:
        dc1_lookup   = DC1LookupRow.query.all()
        dc1_products = DC1Product.query.order_by(DC1Product.sort_order).all()
        dc1_res = calculate_dc1(inputs, volumes, dc1_lookup, dc1_products)
        for item in dc1_res.line_items:
            name = item.product_name
            if name in output:
                output[name] = item.annual_qty
            detail[name] = {'packs': item.annual_qty}

    # ── A1C ──────────────────────────────────────────────────────────────────
    if 'A1C' in instruments:
        a1c_products = A1CProduct.query.order_by(A1CProduct.sort_order).all()
        a1c_res = calculate_a1c(inputs, a1c_products)
        for item in a1c_res.line_items:
            detail[item.product_name] = {'packs': item.annual_qty}

    # ── GloCyte ───────────────────────────────────────────────────────────────
    if 'GloCyte' in instruments:
        glocyte_reagents = GloCyteReagent.query.order_by(GloCyteReagent.sort_order).all()
        glo_res = calculate_glocyte(inputs, glocyte_reagents)
        for item in glo_res.line_items:
            detail[item.product_name] = {'packs': item.annual_qty}

    # ── SENTiFIT ──────────────────────────────────────────────────────────────
    if 'SENTiFIT' in instruments:
        sf_products = SENTiFITProduct.query.filter_by(
            analyzer_model=inputs.sentifit_model
        ).order_by(SENTiFITProduct.sort_order).all()
        sf_res = calculate_sentifit(inputs, sf_products)
        for item in sf_res.line_items:
            detail[item.product_name] = {'packs': item.annual_qty}

    # ── Hemostasis / Coagulation ─────────────────────────────────────────────
    coag_output = {}   # sku → packs
    if has_coag or 'Coag' in instruments or 'CN' in str(instruments) or 'CS' in str(instruments):
        from app.calculator.engines.coag_general import calculate_coag_general
        from app.models import CoagProtocol, CoagProtocolOverride, CoagCs5100BaseItem
        coag_inputs    = _build_general_coag_inputs(data)
        analyser_db    = Instrument.query.filter_by(instrument_category='coagulation',
                             code=coag_inputs.analyser_code).first()
        consumables_db = Consumable.query.filter_by(instrument_category='coagulation').all()
        protocols_db   = CoagProtocol.query.all()
        overrides_db   = CoagProtocolOverride.query.all()
        cs5100_base    = CoagCs5100BaseItem.query.all()
        coag_res = calculate_coag_general(coag_inputs, protocols_db, consumables_db,
                                          analyser_db, cs5100_base_items=cs5100_base,
                                          protocol_overrides=overrides_db)
        for item in coag_res.line_items:
            coag_output[item.sku] = item.packs
            detail[item.sku] = {
                'packs':        item.packs,
                'packs_raw':    round(item.packs_raw, 4) if item.packs_raw else None,
                'product_name': item.product_name,
                'mat_number':   item.mat_number,
                'explanation':  item.explanation,
            }

    # ── Build response ────────────────────────────────────────────────────────
    elapsed_ms = round((time.time() - t0) * 1000, 1)

    # The primary output mirrors the XLSM exactly: reagent_name → integer qty.
    # _meta is extra context; callers that only want the XLSM-compatible output
    # can ignore or strip keys starting with '_'.
    response = dict(output)   # flat reagent quantities at top level
    response.update(coag_output)  # coag SKU → packs merged at top level
    response['_meta'] = {
        'elapsed_ms':     elapsed_ms,
        'instruments':    instruments,
        'model_code':     resolved_model_code or None,
        'num_analyzers':  num_analyzers,
        'num_sp50':       num_sp50,
        'daily_volume':   inputs.daily_volume,
        'days_per_week':  inputs.days_per_week,
        'annual_total':   round(volumes.annual_total) if has_hema else 0,
        'opportunity_id': data.get('opportunity_id'),
        'quote_id':       data.get('quote_id'),
        'account_name':   data.get('account_name'),
        'warnings':       sys['warnings'],
    }
    response['_detail'] = detail   # per-reagent breakdown (mL, pack size, etc.)

    return jsonify(response), 200


# ── /api/v1/health ────────────────────────────────────────────────────────────

@api_bp.route('/api/v1/health', methods=['GET'])
def health():
    try:
        from app.models import Instrument
        n = Instrument.query.count()
        coag_a = Instrument.query.filter_by(instrument_category='coagulation').count()
        coag_s = CoagAssay.query.count()
        coag_c = Consumable.query.filter_by(instrument_category='coagulation').count()
        heme_c = Consumable.query.filter_by(instrument_category='hematology').count()
        return jsonify({
            'status': 'ok',
            'instruments_in_db': n,
            'hema_consumables': heme_c,
            'coag_consumables': coag_c,
            'coag_analysers': coag_a,
            'coag_assays': coag_s,
        }), 200
    except Exception as e:
        return jsonify({'status': 'error', 'detail': str(e)}), 500


# ── /api/v1/calculate/coag  (dedicated hemostasis endpoint) ──────────────────

@api_bp.route('/api/v1/calculate/coag', methods=['POST'])
@require_api_key
def calculate_coag_endpoint():
    """
    Dedicated hemostasis endpoint — no daily_volume required.

    Accepts both flat and structured (coag_assays) formats.
    Returns a flat dict of  { SAI_SKU: packs }  plus _meta and _detail.

    See /api/v1/schema for full field documentation.
    """
    t0   = time.time()
    data = request.get_json(silent=True) or request.form.to_dict()
    if not data:
        return jsonify({'error': 'Request body must be JSON or form data.'}), 400

    try:
        coag_inputs = _build_general_coag_inputs(data)
    except Exception as e:
        return jsonify({'error': 'Input parsing failed.', 'detail': str(e)}), 422

    from app.calculator.engines.coag_general import calculate_coag_general
    from app.models import CoagProtocol, CoagProtocolOverride, CoagCs5100BaseItem

    analyser_db = Instrument.query.filter_by(
                      code=coag_inputs.analyser_code, instrument_category='coagulation').first()
    if analyser_db is None:
        valid = [a.code for a in Instrument.query.filter_by(instrument_category='coagulation').all()]
        return jsonify({'error': f"Analyser '{coag_inputs.analyser_code}' not found.",
                        'valid_codes': valid}), 422

    consumables_db = Consumable.query.filter_by(instrument_category='coagulation').all()
    coag_res = calculate_coag_general(
        coag_inputs,
        CoagProtocol.query.all(),
        consumables_db,
        analyser_db,
        cs5100_base_items=CoagCs5100BaseItem.query.all(),
        protocol_overrides=CoagProtocolOverride.query.all(),
    )

    output = {}
    detail = {}
    for item in coag_res.line_items:
        output[item.sku] = item.packs
        detail[item.sku] = {
            'packs':        item.packs,
            'packs_raw':    round(item.packs_raw, 4) if item.packs_raw else None,
            'product_name': item.product_name,
            'mat_number':   item.mat_number,
            'explanation':  item.explanation,
        }

    elapsed_ms = round((time.time() - t0) * 1000, 1)
    response = dict(output)
    response['_meta'] = {
        'elapsed_ms':    elapsed_ms,
        'analyser_code': coag_inputs.analyser_code,
        'days_per_week': coag_inputs.days_per_week,
        'ous_mode':      coag_inputs.ous_mode,
        'opportunity_id': data.get('opportunity_id'),
        'quote_id':       data.get('quote_id'),
        'account_name':   data.get('account_name'),
    }
    response['_detail'] = detail
    return jsonify(response), 200




# ── /api/v1/calculate/coag/full  (general full-menu engine) ──────────────────

@api_bp.route('/api/v1/calculate/coag/full', methods=['POST'])
@require_api_key
def calculate_coag_full():
    """
    Full-menu coagulation endpoint.
    Accepts any assay available in CoagAssayAvailability.
    Input format:
    {
      "analyser_code": "CN-3000",
      "days_per_week": 7,
      "assays": [
        {"assay_name": "PT INN",   "annual_workload": 5000, "repeat_rate": 0.05, "qc_per_day": 2},
        {"assay_name": "APTT FS",  "annual_workload": 4800, "repeat_rate": 0.05, "qc_per_day": 2},
        {"assay_name": "FBG",      "annual_workload": 3200, "repeat_rate": 0.05, "qc_per_day": 2}
      ],
      "opportunity_id": "OPP-001"
    }
    repeat_rate can be decimal (0.05) or percentage (5.0) — both accepted.
    """
    import time as _time
    t0 = _time.time()
    data = request.get_json(silent=True) or request.form.to_dict()
    if not data:
        return jsonify({'error': 'Request body must be JSON.'}), 400

    from app.calculator.engines.coag_general import (
        GeneralCoagInputs, GeneralAssayInput, calculate_coag_general)

    analyser_code = data.get('analyser_code', 'CN-3000')
    days_per_week = int(data.get('days_per_week', 7) or 7)
    raw_assays    = data.get('assays', [])

    if not isinstance(raw_assays, list) or len(raw_assays) == 0:
        return jsonify({'error': "'assays' must be a non-empty list."}), 422

    assay_inputs = []
    for entry in raw_assays:
        if not isinstance(entry, dict):
            continue
        rr = float(entry.get('repeat_rate', 0.05) or 0.05)
        if rr > 1:
            rr /= 100
        assay_inputs.append(GeneralAssayInput(
            assay_name       = str(entry.get('assay_name', '')).strip(),
            annual_workload  = float(entry.get('annual_workload', 0) or 0),
            repeat_rate      = rr,
            qc_per_day       = int(entry.get('qc_per_day', 0) or 0),
            work_type        = str(entry.get('work_type', 'routine') or 'routine'),
            batches_per_year = int(entry.get('batches_per_year', 0) or 0),
        ))

    inputs = GeneralCoagInputs(
        analyser_code  = analyser_code,
        days_per_week  = days_per_week,
        hours_per_day  = int(data.get('hours_per_day') or CoagSettings.get().hours_per_day),
        assays         = assay_inputs,
    )

    protocols_db   = CoagProtocol.query.all()
    consumables_db = Consumable.query.filter_by(instrument_category='coagulation').all()
    analyser_db    = Instrument.query.filter_by(code=analyser_code, instrument_category='coagulation').first()

    if analyser_db is None:
        valid = [a.code for a in Instrument.query.filter_by(instrument_category='coagulation').all()]
        return jsonify({'error': f"Analyser '{analyser_code}' not found. Valid: {valid}"}), 422

    from app.models import CoagCs5100BaseItem, CoagProtocolOverride
    try:
        cs5100_base     = CoagCs5100BaseItem.query.all()
        proto_overrides = CoagProtocolOverride.query.all()
    except Exception:
        cs5100_base     = []
        proto_overrides = []
    coag_res = calculate_coag_general(inputs, protocols_db, consumables_db, analyser_db,
                                      cs5100_base_items=cs5100_base,
                                      protocol_overrides=proto_overrides)

    output, detail = {}, {}
    for item in coag_res.line_items:
        output[item.sku] = item.packs
        detail[item.sku] = {
            'packs':        item.packs,
            'packs_raw':    round(item.packs_raw, 4) if item.packs_raw else None,
            'mat_number':   item.mat_number or '',
            'product_name': item.product_name,
            'explanation':  item.explanation,
        }

    elapsed = round((_time.time() - t0) * 1000, 1)
    response = dict(output)
    response['_meta'] = {
        'elapsed_ms':     elapsed,
        'analyser_code':  analyser_code,
        'days_per_week':  days_per_week,
        'active_assays':  [ai.assay_name for ai in assay_inputs if ai.annual_workload > 0],
        'notes':          coag_res.calculation_notes,
        'opportunity_id': data.get('opportunity_id'),
        'quote_id':       data.get('quote_id'),
        'account_name':   data.get('account_name'),
    }
    response['_detail'] = detail
    return jsonify(response), 200


# ── /api/v1/schema ────────────────────────────────────────────────────────────

@api_bp.route('/api/v1/schema', methods=['GET'])
@require_api_key
def schema():
    """Return the full input/output field documentation as JSON."""
    return jsonify({
        'description': (
            'Accepts the same field names and decimal format as the Excel '
            'COM bridge (excel_bridge.py INPUT_CELLS).  Returns the same '
            'reagent-name keys as OUTPUT_CELLS with integer pack quantities.'
        ),
        'endpoint':  'POST /api/v1/calculate',
        'auth':      'X-API-Key header or ?api_key= query param',
        'inputs': {
            'daily_volume':            {'type': 'float',    'required': True,  'xlsm_cell': 'D6',  'note': 'Tests per operating day'},
            'days_per_week':           {'type': 'int',      'default': 5,      'xlsm_cell': 'D7'},
            'controls_per_day':        {'type': 'int',      'default': 2,      'xlsm_cell': 'D9',  'note': 'QC runs per day'},
            'startup_shutdown_cycles': {'type': 'int',      'default': 1,      'xlsm_cell': 'D13'},
            'bf_monthly':              {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D14'},
            'hpc_monthly':             {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D15'},
            'repeat_rate':             {'type': 'float',    'default': 0.03,   'xlsm_cell': 'D16', 'note': 'Decimal: 0.05 = 5%'},
            'pct_low_wbc':             {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D17', 'note': 'Decimal'},
            'pct_plt_f':               {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D18', 'note': 'Decimal'},
            'pct_wpc':                 {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D19', 'note': 'Decimal'},
            'pct_review_rate':         {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D22', 'note': 'Decimal'},
            'sp50_stain_mode':         {'type': 'int',      'default': 0,      'xlsm_cell': 'D24', 'note': '0=none, 1=single, 2=double'},
            'pct_cbc_only':            {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D25', 'note': 'Decimal'},
            'pct_cbc_diff_ret':        {'type': 'float',    'default': 0.0,    'xlsm_cell': 'D26', 'note': 'Decimal'},
            'pct_cbc_diff':            {'type': 'float',    'default': 1.0,    'xlsm_cell': 'D28', 'note': 'Decimal'},
            'model_code':              {'type': 'str',      'default': '',     'note': 'SystemConfig lookup — overrides num_analyzers/num_sp50'},
            'instruments':             {'type': 'list[str]','default': ['XN'], 'note': 'e.g. ["XN","A1C","DC-1 PPA"]'},
        },
        'outputs': {k: {'type': 'int', 'note': 'Pack count; 0 if not applicable'}
                    for k in _OUTPUT_KEYS},
        'example_request': {
            'daily_volume': 700,
            'days_per_week': 7,
            'controls_per_day': 2,
            'startup_shutdown_cycles': 2,
            'repeat_rate': 0.05,
            'pct_cbc_diff': 0.80,
            'pct_cbc_diff_ret': 0.20,
            'instruments': ['XN'],
        },
    }), 200
