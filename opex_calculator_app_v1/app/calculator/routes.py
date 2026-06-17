import time
from flask import Blueprint, render_template, request, jsonify, redirect, url_for
from app.models import (
    Instrument, Consumable, ConsumptionRate, SystemConfig,
    A1CProduct, DC1LookupRow, DC1Product, SP50LookupRow,
    GloCyteReagent, SENTiFITProduct, CoagAssay,
)
from app.calculator.engines.core import UserInputs, calculate_annual_volumes
from app.calculator.engines import excel_bridge
from app.calculator.engines import coag_excel_bridge
from app.calculator.engines.xn import calculate_xn
from app.calculator.engines.instruments import (
    calculate_a1c, calculate_dc1, calculate_glocyte,
    calculate_sentifit, calculate_sp50
)

calculator_bp = Blueprint('calculator', __name__, template_folder='templates')


@calculator_bp.route('/')
def index():
    instruments = Instrument.query.filter_by(active=True).order_by(Instrument.sort_order).all()
    return render_template('calculator/index.html', instruments=instruments)


@calculator_bp.route('/calculate', methods=['POST'])
def calculate():
    data = request.form

    def f(key, default=0.0):
        try:
            return float(data.get(key, default))
        except (ValueError, TypeError):
            return float(default)

    def i(key, default=0):
        try:
            return int(data.get(key, default))
        except (ValueError, TypeError):
            return int(default)

    def b(key):
        return data.get(key) in ('on', '1', 'true', 'True')

    selected = data.getlist('instruments')

    inputs = UserInputs(
        instrument_code=selected[0] if selected else 'XN',
        model_code=data.get('model_code', '').strip(),
        daily_volume=f('daily_volume'),
        days_per_week=i('days_per_week', 5),
        repeat_rate=f('repeat_rate') / 100,
        pct_cbc_only=f('pct_cbc_only') / 100,
        pct_cbc_diff=f('pct_cbc_diff') / 100,
        pct_cbc_diff_ret=f('pct_cbc_diff_ret') / 100,
        pct_plt_f=f('pct_plt_f') / 100,
        pct_wpc=f('pct_wpc') / 100,
        pct_low_wbc=f('pct_low_wbc') / 100,
        pct_hpc=f('pct_hpc') / 100,
        pct_review_rate=f('pct_review_rate') / 100,
        bf_monthly=f('bf_monthly'),
        hpc_monthly=f('hpc_monthly'),
        a1c_daily=f('a1c_daily'),
        startup_shutdown_cycles=i('startup_shutdown_cycles', 1),
        controls_per_day=i('controls_per_day', 2),
        num_analyzers=i('num_analyzers', 1),
        sp50_slides_per_day=f('sp50_slides_per_day'),
        sp50_present=b('sp50_present'),
        sp50_double_stain=b('sp50_double_stain'),
        glocyte_csf_monthly=f('glocyte_csf_monthly'),
        glocyte_qc_per_day=f('glocyte_qc_per_day', 2),
        glocyte_bg_check_per_day=f('glocyte_bg_check_per_day', 0),
        glocyte_days_per_month=f('glocyte_days_per_month'),
        sentifit_daily=f('sentifit_daily'),
        sentifit_model=data.get('sentifit_model', '800'),
        dc1_review_rate_pct=f('dc1_review_rate_pct') / 100,
    )

    volumes = calculate_annual_volumes(inputs)
    results = {}

    if 'XN' in selected:
        # Resolve system config for multi-module scaling
        model_code = inputs.model_code.strip() if inputs.model_code else ''
        num_analyzers = inputs.num_analyzers or 1
        num_sp50 = inputs.num_sp50 or 0
        num_sp10 = inputs.num_sp10 or 0
        if model_code:
            cfg = SystemConfig.query.filter_by(model_code=model_code).first()
            if cfg:
                num_analyzers = cfg.total_analyzers or 1
                num_sp50      = cfg.sp_count or 0
        inputs.num_analyzers = num_analyzers
        inputs.num_sp50      = num_sp50
        inputs.num_sp10      = num_sp10

        xn_packs = (Consumable.query
                    .filter_by(instrument_family='XN')
                    .order_by(Consumable.sort_order).all())
        xn_rates = ConsumptionRate.query.filter_by(instrument_family='XN').all()
        results['XN'] = calculate_xn(volumes, xn_packs, xn_rates,
                                      num_analyzers=num_analyzers,
                                      num_sp50=num_sp50, num_sp10=num_sp10)

    if 'A1C' in selected:
        a1c_products = A1CProduct.query.order_by(A1CProduct.sort_order).all()
        results['A1C'] = calculate_a1c(inputs, a1c_products)

    if 'DC-1 PPA' in selected:
        dc1_lookup = DC1LookupRow.query.all()
        dc1_products = DC1Product.query.order_by(DC1Product.sort_order).all()
        results['DC-1 PPA'] = calculate_dc1(inputs, volumes, dc1_lookup, dc1_products)

    if 'GloCyte' in selected:
        glocyte_reagents = GloCyteReagent.query.order_by(GloCyteReagent.sort_order).all()
        results['GloCyte'] = calculate_glocyte(inputs, glocyte_reagents)

    if 'SENTiFIT' in selected:
        sentifit_products = SENTiFITProduct.query.filter_by(
            analyzer_model=inputs.sentifit_model
        ).order_by(SENTiFITProduct.sort_order).all()
        results['SENTiFIT'] = calculate_sentifit(inputs, sentifit_products)

    if 'SP-50' in selected and inputs.sp50_present:
        sp50_lookup = SP50LookupRow.query.all()
        results['SP-50'] = calculate_sp50(inputs, volumes, sp50_lookup)

    # Call the Excel file locally for side-by-side verification (if configured)
    excel_vals = excel_bridge.run(inputs) if excel_bridge.is_available() else {}

    return render_template('calculator/results.html',
                           inputs=inputs,
                           volumes=volumes,
                           results=results,
                           selected_instruments=selected,
                           excel_vals=excel_vals,
                           excel_available=excel_bridge.is_available())


@calculator_bp.route('/api/instruments')

# Legacy redirect — old SAI-only calculator now merged into the full form
@calculator_bp.route('/coag')
def coag_legacy_redirect():
    from flask import redirect, url_for
    return redirect(url_for('calculator.coag_full_form'))


def api_instruments():
    instruments = Instrument.query.filter_by(active=True).order_by(Instrument.sort_order).all()
    return jsonify([{'code': i.code, 'name': i.name, 'category': i.category} for i in instruments])


# ─── HEMOSTASIS ROUTES ──────────────────────────────────────────────────────────

@calculator_bp.route('/coag/full')
def coag_full_form():
    import json
    from app.models import CoagAssayAvailability
    from app.calculator.engines.coag_general import GeneralCoagInputs

    analysers = Instrument.query.filter_by(active=True, instrument_category='coagulation').order_by(Instrument.sort_order).all()

    # Build availability dict: series → ordered assay names
    avail = {}
    for row in CoagAssayAvailability.query.order_by(
            CoagAssayAvailability.instrument_series,
            CoagAssayAvailability.slot_number).all():
        avail.setdefault(row.instrument_series, []).append(row.assay_name)

    # Default to CA-660 → CA-Series
    initial_assays = avail.get('CA-Series', [])

    return render_template('calculator/coag_general_form.html',
                           analysers=analysers,
                           initial_assays=initial_assays,
                           assay_availability_json=json.dumps(avail))


@calculator_bp.route('/coag/full/calculate', methods=['POST'])
def coag_full_calculate():
    import json
    from app.models import CoagProtocol, CoagAssayAvailability
    from app.calculator.engines.coag_general import (
        GeneralCoagInputs, GeneralAssayInput, calculate_coag_general,
        _annual_tests, _qc_cycles
    )

    d = request.form

    def _f(k, default=0.0):
        try:    return float(d.get(k) or default)
        except: return float(default)
    def _i(k, default=0):
        try:    return int(d.get(k) or default)
        except: return int(default)

    # ── SF session passthrough (added for Salesforce integration) ──
    sf_session_id = None
    try:
        v = (d.get('sf_session_id') or '').strip()
        sf_session_id = int(v) if v else None
    except ValueError:
        sf_session_id = None

    analyser_code  = d.get('analyser_code', 'CN-3000')
    days_per_week  = _i('days_per_week', 7)
    assay_count    = _i('assay_count', 0)

    assay_inputs = []
    for idx in range(assay_count):
        name     = d.get(f'assay_name_{idx}', '').strip()
        workload = _f(f'workload_{idx}')
        if not name:
            continue
        assay_inputs.append(GeneralAssayInput(
            assay_name       = name,
            annual_workload  = workload,
            repeat_rate      = _f(f'repeat_{idx}', 5) / 100,
            qc_per_day       = _i(f'qc_per_day_{idx}', 2),
            work_type        = d.get(f'work_type_{idx}', 'routine'),
            batches_per_year = _i(f'batches_{idx}'),
        ))

    product_name = d.get('product_name', '') or ''
    market_mode  = d.get('market_mode', 'US') or 'US'
    ous_mode = ('OUS' in product_name.upper()) or (market_mode.upper() == 'OUS')

    reagent_size = (d.get('reagent_size') or 'default').strip()

    inputs = GeneralCoagInputs(
        analyser_code  = analyser_code,
        days_per_week  = days_per_week,
        hours_per_day  = _i('hours_per_day', 8),
        assays         = assay_inputs,
        ous_mode       = ous_mode,
        reagent_size   = reagent_size,
    )

    protocols_db    = CoagProtocol.query.all()
    consumables_db  = Consumable.query.filter_by(instrument_category='coagulation').all()
    analyser_db     = Instrument.query.filter_by(code=analyser_code, instrument_category='coagulation').first()

    _t_flask_start = time.time()
    from app.models import CoagCs5100BaseItem, CoagProtocolOverride
    try:
        cs5100_base     = CoagCs5100BaseItem.query.all()
        proto_overrides = CoagProtocolOverride.query.all()
    except Exception:
        cs5100_base     = []
        proto_overrides = []
    coag_results = calculate_coag_general(inputs, protocols_db, consumables_db, analyser_db,
                                          cs5100_base_items=cs5100_base,
                                          protocol_overrides=proto_overrides)
    _t_flask = time.time() - _t_flask_start
    print(f"  COAG FLASK ENGINE — calculated in {_t_flask*1000:.0f}ms  "
          f"({len(coag_results.line_items)} line items)")

    assay_summary = []
    for ai in assay_inputs:
        assay_summary.append({
            'name':           ai.assay_name,
            'annual_workload': ai.annual_workload,
            'annual_tests':    _annual_tests(ai, days_per_week),
            'qc_per_day':      ai.qc_per_day,
            'qc_cycles':       _qc_cycles(ai, days_per_week),
            'work_type':       ai.work_type,
        })

    coag_xl_vals   = {}
    coag_xl_time_s = None
    from app.models import AppSettings as _AppSettings
    _xlsm_on = _AppSettings.get().xlsm_enabled and coag_excel_bridge.is_available()
    if _xlsm_on:
        bridge_assays = [
            {'assay_name':      ai.assay_name,
             'annual_workload': ai.annual_workload,
             'repeat_rate':     ai.repeat_rate,
             'qc_per_day':      ai.qc_per_day}
            for ai in assay_inputs if ai.annual_workload and ai.annual_workload > 0
        ]
        _t_xl_start = time.time()
        coag_xl_vals = coag_excel_bridge.run(
            analyser_code = inputs.analyser_code,
            assays        = bridge_assays,
            days_per_week = inputs.days_per_week,
            hours_per_day = inputs.hours_per_day,
            n_analysers   = inputs.n_analysers,
        )
        coag_xl_time_s = round(time.time() - _t_xl_start, 1)

    # ── Build SF writeback payload (added for Salesforce integration) ──
    sf_writeback_data = {}
    if sf_session_id and coag_results and coag_results.line_items:
        for item in coag_results.line_items:
            mat = (item.mat_number or '').strip()
            if mat and item.packs > 0:
                sf_writeback_data[mat] = item.packs

    return render_template('calculator/coag_general_results.html',
                           inputs=inputs,
                           assay_summary=assay_summary,
                           coag_results=coag_results,
                           reagent_size=reagent_size,
                           notes=coag_results.calculation_notes,
                           coag_xl_vals=coag_xl_vals,
                           coag_xl_available=_xlsm_on,
                           flask_time_ms=round(_t_flask * 1000),
                           coag_xl_time_s=coag_xl_time_s,
                           sf_session_id=sf_session_id,
                           sf_writeback_data=sf_writeback_data)