"""
app/sf/routes.py
~~~~~~~~~~~~~~~~

Flask blueprint for the Salesforce-integration endpoints.

Interactive (existing -- used by the calculator UI):
    POST /sf/get-data
    POST /sf/writeback/<session_id>
    POST /sf/revert/<session_id>
    GET  /sf/session/<session_id>
    GET  /sf/status

Headless (used by the Apttus CPQ cart button):
    GET|POST|OPTIONS /sf/run
        ?proposal=Q-00057915          (one OR the other)
        ?config_id=a38TP000008DIuCYAS
        &api_key=opex-dev-key-2025
        &dry_run=1                    (optional)
        &calculator_type=hemo|xn      (optional, default hemo)

    Returns JSON: {ok, status, ...}. CORS enabled with Private Network Access
    header for browsers calling from a public origin (Salesforce VF page) to
    a private IP (the Flask host on a corp network).

Cart-trace logging (XLSX) fires from BOTH paths when CART_TRACE_ENABLED=1:
  - headless: inside orchestrator.run_full_cycle()
  - interactive: at the end of the /sf/writeback/<session_id> view
"""
import os
from datetime import datetime
from functools import wraps
from flask import Blueprint, request, jsonify, current_app

from app import db
from app.models import SfSession
from .client import get_sf, describe_environment, SfAuthError
from .loader import load_from_proposal_name, resolve_proposal_name_from_config
from .field_mapping import map_to_hemo_form, map_to_xn_form
from .writeback import execute_writeback, execute_revert
from .orchestrator import run_full_cycle
from .cart_trace import write_combined_trace


sf_bp = Blueprint('sf', __name__, url_prefix='/sf')


@sf_bp.after_request
def _log_response(resp):
    if request.path.startswith('/sf/run'):
        print(f"[/sf/run] -> {resp.status_code} "
              f"len={resp.calculate_content_length() or '?'}",
              flush=True)
    return resp


# ---------------------------------------------------------------------------
# API-key guard -- same mechanism as app/api (X-API-Key header or ?api_key=,
# key from API_KEY env var). Applied only to the headless /sf/run entrypoint;
# the interactive panel endpoints are unchanged.
# ---------------------------------------------------------------------------

def _api_key():
    return os.environ.get('API_KEY', 'opex-dev-key-2025')


def require_api_key(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        # CORS preflight requests never carry custom auth headers --
        # let them through; the actual GET/POST is still key-checked.
        if request.method == 'OPTIONS':
            return f(*args, **kwargs)
        key = (request.headers.get('X-API-Key') or
               request.values.get('api_key', ''))
        if key != _api_key():
            return jsonify({
                'ok': False,
                'error': 'unauthorized',
                'message': 'Provide a valid API key via X-API-Key header '
                           'or api_key query param.',
            }), 401
        return f(*args, **kwargs)
    return wrapper


def _cors(resp):
    """Attach permissive CORS headers so a Salesforce-hosted button can
    call /sf/run cross-origin with fetch()/XHR. The Allow-Private-Network
    header is required by Chrome 117+ when a public origin (like
    *.force.com) calls an RFC1918 private IP (10.x / 192.168.x / 172.16.x).
    """
    resp.headers['Access-Control-Allow-Origin']          = '*'
    resp.headers['Access-Control-Allow-Methods']         = 'GET, POST, OPTIONS'
    resp.headers['Access-Control-Allow-Headers']         = 'Content-Type, X-API-Key'
    resp.headers['Access-Control-Allow-Private-Network'] = 'true'
    return resp


@sf_bp.after_request
def _add_cors_to_run(resp):
    """Apply CORS headers to the headless /sf/run endpoint only."""
    if request.path.startswith('/sf/run'):
        print(f"[/sf/run] -> {resp.status_code}", flush=True)
        return _cors(resp)
    return resp


# ---------------------------------------------------------------------------
# GET|POST|OPTIONS /sf/run -- HEADLESS one-shot for the SF/Conga cart button
#
#   The button POSTs (or GETs) here, the server loads from SF, runs the
#   engine, writes Quantities back to the Saved cart, and returns JSON.
#
#   Two ways to identify the deal:
#       ?proposal=Q-00057915          -- the Q-number directly
#       ?config_id=a38TP000008DIuCYAS -- ProductConfiguration Id (cart URL)
#
#   Other params:
#       calculator_type   'hemo' (default) | 'xn'
#       dry_run = 1|true  plan only, no SF write
#       api_key           required unless X-API-Key header present
# ---------------------------------------------------------------------------

@sf_bp.route('/run', methods=['GET', 'POST', 'OPTIONS'])
@require_api_key
def run():
    print(f"[/sf/run] {request.method} args={dict(request.values)} "
      f"origin={request.headers.get('Origin')} "
      f"ua={request.headers.get('User-Agent','')[:60]}",
      flush=True)
    # CORS preflight -- 200 with no body. Hypercorn's WSGI shim chokes on
    # 204+tuple form responses, so return a plain 200 Response object.
    if request.method == 'OPTIONS':
        return _cors(current_app.response_class('', status=200,
                                                mimetype='text/plain'))

    # Accept inputs from query string, form body, or JSON body.
    src = dict(request.values)
    if request.is_json:
        try:
            src.update(request.get_json(silent=True) or {})
        except Exception:
            pass

    proposal_name = (
        src.get('proposal') or src.get('proposal_name') or src.get('q') or ''
    ).strip()
    config_id = (src.get('config_id') or src.get('configId') or '').strip()
    calculator_type = (src.get('calculator_type') or 'hemo').lower()
    dry_run = str(src.get('dry_run', '')).lower() in ('1', 'true', 'yes', 'on')

    if not proposal_name and not config_id:
        return jsonify({
            'ok': False, 'status': 'ERROR',
            'error': 'Provide either ?proposal=Q-00057915 or '
                     '?config_id=a38... (ProductConfiguration Id).',
        }), 400

    try:
        sf = get_sf()
    except SfAuthError as e:
        current_app.logger.error('SF auth error: %s', e)
        return jsonify({'ok': False, 'status': 'ERROR',
                        'proposal_name': proposal_name,
                        'config_id': config_id,
                        'error': f'Salesforce authentication failed: {e}'}), 503

    # If launched from the Apttus cart, we get a ProductConfiguration Id
    # instead of a Q-number. Resolve it server-side before running the cycle.
    if not proposal_name and config_id:
        try:
            proposal_name = resolve_proposal_name_from_config(sf, config_id)
        except LookupError as e:
            return jsonify({'ok': False, 'status': 'ERROR',
                            'config_id': config_id,
                            'error': str(e)}), 404
        current_app.logger.info(
            'Resolved config_id %s -> proposal %s', config_id, proposal_name)

    try:
        result = run_full_cycle(sf, proposal_name, calculator_type, dry_run)
    except LookupError as e:
        return jsonify({'ok': False, 'status': 'ERROR',
                        'proposal_name': proposal_name,
                        'config_id': config_id,
                        'error': str(e)}), 404
    except ValueError as e:
        return jsonify({'ok': False, 'status': 'ERROR',
                        'proposal_name': proposal_name,
                        'config_id': config_id,
                        'error': str(e)}), 422
    except Exception as e:
        current_app.logger.exception('Headless run failed for %s', proposal_name)
        return jsonify({'ok': False, 'status': 'ERROR',
                        'proposal_name': proposal_name,
                        'config_id': config_id,
                        'error': f'Run failed: {e}'}), 502

    result['status'] = 'OK' if result.get('ok') else 'PARTIAL'
    if config_id and 'config_id' not in result:
        result['config_id'] = config_id
    return jsonify(result), 200


# ---------------------------------------------------------------------------
# GET /sf/status -- quick health check, no SF call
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
# POST /sf/get-data -- interactive UI entry point (unchanged)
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
        'ok':               True,
        'session_id':       session.id,
        'proposal_name':    session.proposal_name,
        'account':          session.account_name,
        'stage':            session.approval_stage,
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
        'autofill':         autofill,
    })


# ---------------------------------------------------------------------------
# POST /sf/writeback/<session_id> -- interactive writeback
# Logs an XLSX trace after writeback completes (gated by CART_TRACE_ENABLED).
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

    # Cart trace logging -- best-effort. Never breaks the response to the UI.
    # Mirrors what orchestrator.run_full_cycle does for the headless path,
    # so a manual Q-number entry from the UI produces the same XLSX format.
    try:
        write_combined_trace(
            session,
            writeback_result = result,
            calc_results = calc_results,
        )
    except Exception:
        current_app.logger.exception('Cart trace failed for session %s (continuing).',
                                     session_id)

    return jsonify({'session_id': session.id, **result})


# ---------------------------------------------------------------------------
# POST /sf/revert/<session_id> -- interactive revert (unchanged)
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
# GET /sf/session/<session_id> -- debug helper (unchanged)
# ---------------------------------------------------------------------------

@sf_bp.route('/session/<int:session_id>', methods=['GET'])
def session_detail(session_id):
    session = SfSession.query.get(session_id)
    if not session:
        return jsonify({'ok': False, 'error': f'Session {session_id} not found'}), 404
    return jsonify({
        'ok':            True,
        'session_id':    session.id,
        'proposal_name': session.proposal_name,
        'status':        session.status,
        'retrieved_at':  session.retrieved_at.isoformat() if session.retrieved_at else None,
        'written_at':    session.written_at.isoformat()   if session.written_at   else None,
        'reverted_at':   session.reverted_at.isoformat()  if session.reverted_at  else None,
        'line_count':    len(session.lines),
    })