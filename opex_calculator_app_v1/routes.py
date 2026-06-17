"""
app/sf/routes.py
~~~~~~~~~~~~~~~~

Flask blueprint exposing the three Salesforce-integration endpoints used
by the calculator UI:

    POST /sf/get-data
        Body: { "proposal_name": "Q-00057915", "calculator_type": "hemo"|"xn" }
        -> Loads from SF, persists to DB, returns autofill data + session_id

    POST /sf/writeback/<session_id>
        Body: { "calc_results": { "10873836": 37, "CW742798": 1, ... },
                "calc_input":   { ... echoed for audit ... },
                "calc_output":  { ... raw engine output for audit ... } }
        -> Computes plan, applies updates, returns success/diff JSON

    POST /sf/revert/<session_id>
        -> Restores quantities from the audit JSON written at writeback time

    GET  /sf/session/<session_id>     (small helper for debugging/UI)
        -> Returns the SfSession state and line summary
"""
from datetime import datetime
from flask import Blueprint, request, jsonify, current_app

from app import db
from app.models import SfSession
from .client import get_sf, describe_environment, SfAuthError
from .loader import load_from_proposal_name
from .field_mapping import map_to_hemo_form, map_to_xn_form
from .writeback import execute_writeback, execute_revert


sf_bp = Blueprint('sf', __name__, url_prefix='/sf')


# ---------------------------------------------------------------------------
# GET /sf/status — quick health check, no SF call
# ---------------------------------------------------------------------------

@sf_bp.route('/status', methods=['GET'])
def status():
    username, domain = describe_environment()
    return jsonify({
        'username': username,
        'domain':   domain,
        'configured': bool(username and username != '(not configured)'),
    })


# ---------------------------------------------------------------------------
# POST /sf/get-data
# ---------------------------------------------------------------------------

@sf_bp.route('/get-data', methods=['POST'])
def get_data():
    try:
        payload = request.get_json(force=True) or {}
    except Exception as e:
        return jsonify({'ok': False, 'error': f'Invalid JSON: {e}'}), 400

    proposal_name   = (payload.get('proposal_name') or '').strip()
    calculator_type = (payload.get('calculator_type') or 'hemo').lower()

    if not proposal_name:
        return jsonify({'ok': False, 'error': 'proposal_name is required'}), 400
    if calculator_type not in ('hemo', 'xn'):
        return jsonify({'ok': False, 'error': "calculator_type must be 'hemo' or 'xn'"}), 400

    try:
        sf = get_sf()
    except SfAuthError as e:
        current_app.logger.error('SF auth error: %s', e)
        return jsonify({'ok': False, 'error': str(e)}), 503

    try:
        session = load_from_proposal_name(sf, proposal_name, calculator_type)
    except LookupError as e:
        return jsonify({'ok': False, 'error': str(e)}), 404
    except Exception as e:
        current_app.logger.exception('SF load failed for %s', proposal_name)
        return jsonify({'ok': False, 'error': f'Salesforce load failed: {e}'}), 502

    if calculator_type == 'hemo':
        autofill = map_to_hemo_form(session)
    else:
        autofill = map_to_xn_form(session)

    return jsonify({
        'ok':            True,
        'session_id':    session.id,
        'proposal_name': session.proposal_name,
        'account':       session.account_name,
        'stage':         session.approval_stage,
        'is_recalculation': bool(session.is_recalculation),
        'read_config_id':   session.read_config_id,
        'write_config_id':  session.write_config_id,
        'config_status':    session.write_config_status,
        'line_counts': {
            'total':      len(session.lines),
            'instrument': sum(1 for l in session.lines if l.product_type == 'Instrument'),
            'assay':      sum(1 for l in session.lines if l.product_type == 'Assay'),
            'reagent':    sum(1 for l in session.lines if l.product_type in ('Reagents', 'Reagent')),
            'consumable': sum(1 for l in session.lines if l.product_type in ('Consumables', 'Consumable')),
        },
        'autofill':      autofill,
    })


# ---------------------------------------------------------------------------
# POST /sf/writeback/<session_id>
# ---------------------------------------------------------------------------

@sf_bp.route('/writeback/<int:session_id>', methods=['POST'])
def writeback(session_id):
    session = SfSession.query.get(session_id)
    if not session:
        return jsonify({'ok': False, 'error': f'Session {session_id} not found'}), 404

    try:
        payload = request.get_json(force=True) or {}
    except Exception as e:
        return jsonify({'ok': False, 'error': f'Invalid JSON: {e}'}), 400

    calc_results = payload.get('calc_results') or {}
    if not isinstance(calc_results, dict):
        return jsonify({'ok': False, 'error': 'calc_results must be a dict'}), 400

    # Coerce values to int (SF Quantity is stored as Number(15,0) here)
    try:
        calc_results = {str(k): int(round(float(v))) for k, v in calc_results.items()}
    except (ValueError, TypeError) as e:
        return jsonify({'ok': False, 'error': f'calc_results values must be numeric: {e}'}), 400

    try:
        sf = get_sf()
    except SfAuthError as e:
        return jsonify({'ok': False, 'error': str(e)}), 503

    try:
        result = execute_writeback(
            sf, session, calc_results,
            calc_input_payload  = payload.get('calc_input'),
            calc_output_payload = payload.get('calc_output'),
        )
    except Exception as e:
        current_app.logger.exception('Writeback failed for session %s', session_id)
        return jsonify({'ok': False, 'error': f'Writeback failed: {e}'}), 502

    return jsonify({'session_id': session.id, **result})


# ---------------------------------------------------------------------------
# POST /sf/revert/<session_id>
# ---------------------------------------------------------------------------

@sf_bp.route('/revert/<int:session_id>', methods=['POST'])
def revert(session_id):
    session = SfSession.query.get(session_id)
    if not session:
        return jsonify({'ok': False, 'error': f'Session {session_id} not found'}), 404

    try:
        sf = get_sf()
    except SfAuthError as e:
        return jsonify({'ok': False, 'error': str(e)}), 503

    try:
        result = execute_revert(sf, session)
    except RuntimeError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    except Exception as e:
        current_app.logger.exception('Revert failed for session %s', session_id)
        return jsonify({'ok': False, 'error': f'Revert failed: {e}'}), 502

    return jsonify({'session_id': session.id, **result})


# ---------------------------------------------------------------------------
# GET /sf/session/<session_id>
# ---------------------------------------------------------------------------

@sf_bp.route('/session/<int:session_id>', methods=['GET'])
def session_detail(session_id):
    session = SfSession.query.get(session_id)
    if not session:
        return jsonify({'ok': False, 'error': f'Session {session_id} not found'}), 404
    return jsonify({
        'ok':              True,
        'session_id':      session.id,
        'proposal_name':   session.proposal_name,
        'status':          session.status,
        'retrieved_at':    session.retrieved_at.isoformat() if session.retrieved_at else None,
        'written_at':      session.written_at.isoformat()   if session.written_at   else None,
        'reverted_at':     session.reverted_at.isoformat()  if session.reverted_at  else None,
        'line_count':      len(session.lines),
    })
