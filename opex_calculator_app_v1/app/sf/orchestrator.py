"""
app/sf/orchestrator.py
~~~~~~~~~~~~~~~~~~~~~~~

One-shot Salesforce round-trip used by the Conga/Salesforce button.

Given a Q-number, this module performs the entire cycle server-side in a
single call:

    1. load_from_proposal_name()  — pull Proposal/Config/Lines/PAVs from SF
    2. map_to_hemo_form()         — turn the PAVs into calculator inputs
    3. calculate_coag_general()   — run the hemostasis engine
    4. execute_writeback()        — patch the Quantity__c values back to SF
    5. write_combined_trace()     — diagnostic XLSX (CART_TRACE_ENABLED gated)

The engine is driven with the SAME defaults the interactive
/coag/full/calculate route uses (hours_per_day=8, n_analysers=1) so the
unattended result is identical to what a user would get by loading the
Q-number into the form and pressing Calculate.

Public entry point:
    run_full_cycle(sf, proposal_name, calculator_type='hemo', dry_run=False)
        -> dict (see _shape_result for keys)
"""
from datetime import datetime

from flask import current_app

from app import db
from .loader import load_from_proposal_name
from .field_mapping import map_to_hemo_form, map_to_xn_form
from .writeback import execute_writeback, build_writeback_plan
from .cart_trace import write_combined_trace


def _build_engine_inputs(autofill):
    """Reconstruct GeneralCoagInputs from a map_to_hemo_form() payload.

    Mirrors the field handling in calculator.routes.coag_full_calculate so
    that the unattended path and the interactive path produce identical
    engine inputs.
    """
    from app.calculator.engines.coag_general import (
        GeneralCoagInputs, GeneralAssayInput,
    )

    top    = autofill.get('top', {}) or {}
    assays = autofill.get('assays', []) or []

    product_name = top.get('product_name', '') or ''
    market_mode  = top.get('market_mode', 'US') or 'US'
    ous_mode = ('OUS' in product_name.upper()) or (market_mode.upper() == 'OUS')

    reagent_size = (top.get('reagent_size') or 'default').strip() or 'default'

    assay_inputs = []
    for a in assays:
        name = (a.get('name') or '').strip()
        if not name:
            continue
        work_type = (a.get('work_type') or 'routine').lower()
        if work_type not in ('routine', 'batch'):
            work_type = 'routine'
        assay_inputs.append(GeneralAssayInput(
            assay_name       = name,
            annual_workload  = float(a.get('workload') or 0),
            # field_mapping already returns repeat as a percentage (5.0 == 5%);
            # the engine wants a fraction, exactly as the form does (/100).
            repeat_rate      = float(a.get('repeat') or 5) / 100,
            qc_per_day       = int(a.get('qc_per_day') or 2),
            work_type        = work_type,
            batches_per_year = int(a.get('batches') or 0),
        ))

    return GeneralCoagInputs(
        analyser_code = top.get('analyser_code', 'CN-3000') or 'CN-3000',
        days_per_week = int(top.get('days_per_week') or 7),
        hours_per_day = 8,   # interactive-form default — kept for parity
        assays        = assay_inputs,
        n_analysers   = 1,   # interactive-form default — kept for parity
        ous_mode      = ous_mode,
        reagent_size  = reagent_size,
    )


def _run_engine(inputs):
    """Run the hemostasis engine with the same DB context as the form route.

    Returns the CoagResults object.
    """
    from app.models import (
        Instrument, Consumable, CoagProtocol,
        CoagCs5100BaseItem, CoagProtocolOverride,
    )
    from app.calculator.engines.coag_general import calculate_coag_general

    protocols_db   = CoagProtocol.query.all()
    consumables_db = Consumable.query.filter_by(
        instrument_category='coagulation').all()
    analyser_db = Instrument.query.filter_by(
        code=inputs.analyser_code, instrument_category='coagulation').first()

    try:
        cs5100_base     = CoagCs5100BaseItem.query.all()
        proto_overrides = CoagProtocolOverride.query.all()
    except Exception:
        cs5100_base, proto_overrides = [], []

    return calculate_coag_general(
        inputs, protocols_db, consumables_db, analyser_db,
        cs5100_base_items=cs5100_base,
        protocol_overrides=proto_overrides,
    )


def _calc_results_from(coag_results):
    """Build the {mat_number: packs} writeback payload (packs > 0 only),
    matching calculator.routes.coag_full_calculate exactly."""
    out = {}
    if coag_results and coag_results.line_items:
        for item in coag_results.line_items:
            mat = (item.mat_number or '').strip()
            if mat and item.packs > 0:
                out[mat] = int(item.packs)
    return out


def _shape_result(session, autofill, coag_results, calc_results,
                  writeback_result, dry_run):
    """Assemble the unified response dict the route returns / renders."""
    line_items = [
        {
            'mat_number':   it.mat_number,
            'product_name': it.product_name,
            'sku':          it.sku,
            'packs':        int(it.packs),
            'section':      it.section,
        }
        for it in (coag_results.line_items if coag_results else [])
    ]
    return {
        'ok':               bool(writeback_result.get('ok')) if writeback_result else True,
        'dry_run':          dry_run,
        'session_id':       session.id,
        'proposal_name':    session.proposal_name,
        'account':          session.account_name,
        'stage':            session.approval_stage,
        'analyser_code':    autofill.get('top', {}).get('analyser_code'),
        'is_recalculation': bool(session.is_recalculation),
        'write_config_id':  session.write_config_id,
        'read_config_id':   session.read_config_id,
        'config_status':    session.write_config_status,
        'assay_count':      len(autofill.get('assays', [])),
        'calc_line_count':  len(line_items),
        'nonzero_skus':     len(calc_results),
        'line_items':       line_items,
        'writeback':        writeback_result,
    }


def run_full_cycle(sf, proposal_name, calculator_type='hemo', dry_run=False):
    """Load → calculate → writeback for one Q-number, in a single call.

    Args:
        sf               authenticated simple_salesforce client
        proposal_name    the Q-number, e.g. 'Q-00057915'
        calculator_type  'hemo' (supported) | 'xn' (not yet wired)
        dry_run          when True, computes the plan and persists the
                         session/calc but does NOT patch Salesforce.

    Returns the unified result dict from _shape_result().

    Raises LookupError (no proposal/config/lines) and ValueError
    (unsupported calculator type) — callers translate to HTTP codes.
    """
    calculator_type = (calculator_type or 'hemo').lower()

    # 1. Load from Salesforce + persist the session
    session = load_from_proposal_name(sf, proposal_name, calculator_type)

    # 2. Map PAVs to calculator inputs
    if calculator_type == 'xn':
        autofill = map_to_xn_form(session)
        raise ValueError(
            "XN auto-calculation is not yet wired. Salesforce data loaded "
            f"into session {session.id}, but the XN engine path needs the "
            "PAV-to-input mapping defined first."
        )
    autofill = map_to_hemo_form(session)

    # 3. Run the hemostasis engine
    inputs       = _build_engine_inputs(autofill)
    coag_results = _run_engine(inputs)
    calc_results = _calc_results_from(coag_results)

    # 4. Writeback (or plan-only on dry-run)
    if dry_run:
        plan = build_writeback_plan(session, calc_results)
        session.status = 'calculated_dryrun'
        db.session.commit()
        writeback_result = {
            'ok':                  True,
            'dry_run':             True,
            'applied':             0,
            'changes':             plan['changes'],
            'unchanged':           plan['unchanged'],
            'unmatched_calc_skus': plan['unmatched_calc_skus'],
        }
    else:
        writeback_result = execute_writeback(
            sf, session, calc_results,
            calc_input_payload  = {'autofill': autofill,
                                   'analyser_code': inputs.analyser_code,
                                   'days_per_week': inputs.days_per_week,
                                   'ous_mode': inputs.ous_mode,
                                   'reagent_size': inputs.reagent_size},
            calc_output_payload = calc_results,
        )

    # 5. Cart trace logging — best-effort. Never breaks the calc pipeline.
    try:
        write_combined_trace(
            session,
            changes      = (writeback_result or {}).get('changes', []),
            calc_results = calc_results,
        )
    except Exception:
        current_app.logger.exception('Cart trace failed (continuing).')

    return _shape_result(session, autofill, coag_results, calc_results,
                         writeback_result, dry_run)
