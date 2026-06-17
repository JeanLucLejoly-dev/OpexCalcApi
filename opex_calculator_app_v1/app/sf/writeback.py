"""
app/sf/writeback.py
~~~~~~~~~~~~~~~~~~~

Write calculator results back to Salesforce as Quantity__c updates on the
existing Apttus_Config2__LineItem__c records. Builds an audit JSON
identical in shape to writeback_audit_*.json from sf_writeback_test.py
so revert is symmetric.

Match strategy:
    - For each Reagent/Consumable line in the SF session, look up the
      calculator's mat_number-keyed result.
    - If matched: new_qty = calculator output (which may be 0).
    - If unmatched: new_qty = 0 (clears stale quantities from prior calcs).

This mirrors the legacy XAE behaviour: every Reagent/Consumable line in
the bundle gets refreshed, none are created or deleted.
"""
import json
from datetime import datetime

from app import db
from app.models import SfSession, SfSessionLine, SfSessionArtifact


REAGENT_TYPES = {'Reagents', 'Reagent', 'Consumables', 'Consumable'}


# ---------------------------------------------------------------------------
# Match calc output -> SF lines
# ---------------------------------------------------------------------------

def build_writeback_plan(session: SfSession, calc_results: dict) -> dict:
    """
    Compute the planned update per SF line.

    Args:
        session       — loaded SfSession with .lines populated
        calc_results  — {mat_number: int_packs}

    Returns dict with: {
        'changes':   [ {line_id, mat_number, product_type, item_name, old_qty, new_qty}, ... ],
        'unchanged': [ ...same shape, where old == new ],
        'unmatched_calc_skus': [mat_number, ...]  -- in calc but not in cart
    }
    """
    by_mat = {}
    for line in session.lines:
        if line.product_type not in REAGENT_TYPES:
            continue
        mat = (line.custom_line_item or '').strip()
        if mat:
            by_mat[mat] = line

    changes, unchanged = [], []
    matched_mats = set()
    for line in session.lines:
        if line.product_type not in REAGENT_TYPES:
            continue
        mat = (line.custom_line_item or '').strip()
        # Default: clear any line not in calc output
        new_qty = int(calc_results.get(mat, 0)) if mat else 0
        if mat and mat in calc_results:
            matched_mats.add(mat)

        old_qty = float(line.current_qty or 0)
        rec = {
            'line_id':       line.line_id,
            'mat_number':    mat,
            'product_type':  line.product_type,
            'item_name':     line.product_name or line.description or mat,
            'old_qty':       old_qty,
            'new_qty':       new_qty,
        }
        if int(old_qty) != new_qty:
            changes.append(rec)
        else:
            unchanged.append(rec)

    unmatched_calc = sorted(set(calc_results) - matched_mats)
    return {
        'changes':              changes,
        'unchanged':            unchanged,
        'unmatched_calc_skus':  unmatched_calc,
    }


# ---------------------------------------------------------------------------
# Apply via Salesforce Composite Collections REST
# ---------------------------------------------------------------------------

def _apply_updates(sf, updates):
    """
    updates = [{'Id': ..., 'Apttus_Config2__Quantity__c': N}, ...]
    Returns the raw SF response list.
    """
    if not updates:
        return []
    results = []
    BATCH = 200
    for i in range(0, len(updates), BATCH):
        chunk = updates[i:i + BATCH]
        payload = {
            'allOrNone': False,
            'records': [
                {'attributes': {'type': 'Apttus_Config2__LineItem__c'}, **u}
                for u in chunk
            ],
        }
        resp = sf.restful('composite/sobjects/', method='PATCH', json=payload)
        results.extend(resp)
    return results


def _read_back(sf, line_ids):
    """Verify by re-reading current quantities from SF."""
    if not line_ids:
        return {}
    chunks = [line_ids[i:i + 200] for i in range(0, len(line_ids), 200)]
    out = {}
    for c in chunks:
        in_clause = "','".join(c)
        soql = (
            "SELECT Id, Apttus_Config2__Quantity__c "
            "FROM Apttus_Config2__LineItem__c "
            f"WHERE Id IN ('{in_clause}')"
        )
        res = sf.query_all(soql)
        for r in res.get('records', []):
            out[r['Id']] = r.get('Apttus_Config2__Quantity__c')
    return out


# ---------------------------------------------------------------------------
# Public: writeback
# ---------------------------------------------------------------------------

def execute_writeback(sf, session: SfSession, calc_results: dict,
                      calc_input_payload=None, calc_output_payload=None):
    """
    Perform the full writeback. Computes the plan, applies updates, reads
    back to verify, persists everything to SfSessionArtifact, updates
    SfSessionLine.calc_qty / written_qty, and flips session.status.

    Returns: dict suitable to JSON-serialize for the API response:
        { ok, applied, verified, failed, changes, unchanged, unmatched_calc_skus,
          audit_id, mismatches }
    """
    plan = build_writeback_plan(session, calc_results)
    changes = plan['changes']

    # Build the SF update payload from the planned changes only.
    updates = [
        {'Id': r['line_id'], 'Apttus_Config2__Quantity__c': r['new_qty']}
        for r in changes
    ]

    # Update SfSessionLine.calc_qty for ALL reagent/consumable lines
    # (including those where qty is unchanged).
    for r in plan['changes'] + plan['unchanged']:
        line = SfSessionLine.query.filter_by(
            session_id=session.id, line_id=r['line_id']).first()
        if line:
            line.calc_qty = r['new_qty']

    # Apply the changes through the SF REST API
    sf_response = _apply_updates(sf, updates)

    # Mark which writes succeeded
    success_ids = {r.get('id') for r in sf_response if r.get('success')}
    failures = [r for r in sf_response if not r.get('success')]

    # Read back the rows we tried to change, to verify
    actual = _read_back(sf, [r['line_id'] for r in changes])
    verified, mismatches = 0, []
    for r in changes:
        actual_qty = actual.get(r['line_id'])
        if actual_qty == r['new_qty']:
            verified += 1
            line = SfSessionLine.query.filter_by(
                session_id=session.id, line_id=r['line_id']).first()
            if line:
                line.written_qty = r['new_qty']
                line.current_qty = r['new_qty']  # local cache stays fresh
        else:
            mismatches.append({
                'line_id':    r['line_id'],
                'item_name':  r['item_name'],
                'expected':   r['new_qty'],
                'actual':     actual_qty,
            })

    # Persist artifacts
    artifact = SfSessionArtifact.query.filter_by(session_id=session.id).first()
    audit_blob = {
        'timestamp':    datetime.utcnow().isoformat() + 'Z',
        'session_id':   session.id,
        'config_id':    session.write_config_id,
        'records':      changes,  # has line_id, old_qty, new_qty per
    }
    if artifact:
        if calc_input_payload  is not None:
            artifact.calc_input_json   = json.dumps(calc_input_payload,  default=str)
        if calc_output_payload is not None:
            artifact.calc_output_json  = json.dumps(calc_output_payload, default=str)
        artifact.writeback_request_json  = json.dumps(updates, default=str)
        artifact.writeback_response_json = json.dumps(sf_response, default=str)
        artifact.audit_json              = json.dumps(audit_blob, default=str)

    session.status = 'written' if not failures and not mismatches else 'partial'
    session.written_at = datetime.utcnow()
    db.session.commit()

    return {
        'ok':                   not failures and not mismatches,
        'applied':              len(updates),
        'verified':             verified,
        'failed':               len(failures),
        'changes':              changes,
        'unchanged':            plan['unchanged'],
        'unmatched_calc_skus':  plan['unmatched_calc_skus'],
        'mismatches':           mismatches,
        'failures':             failures,
    }


# ---------------------------------------------------------------------------
# Public: revert
# ---------------------------------------------------------------------------

def execute_revert(sf, session: SfSession):
    """
    Restore each changed line to the value captured in the audit JSON.
    Returns: dict with {'ok', 'reverted', 'failed', 'failures'}.
    """
    artifact = SfSessionArtifact.query.filter_by(session_id=session.id).first()
    if not artifact or not artifact.audit_json:
        raise RuntimeError("No audit record for this session — cannot revert.")

    audit = json.loads(artifact.audit_json)
    records = audit.get('records', [])
    if not records:
        return {'ok': True, 'reverted': 0, 'failed': 0, 'failures': []}

    updates = [
        {'Id': r['line_id'], 'Apttus_Config2__Quantity__c': int(r.get('old_qty') or 0)}
        for r in records
    ]
    sf_response = _apply_updates(sf, updates)
    failures = [r for r in sf_response if not r.get('success')]
    success_count = len(updates) - len(failures)

    # Reset our cached state
    success_ids = {r.get('id') for r in sf_response if r.get('success')}
    for r in records:
        if r['line_id'] in success_ids:
            line = SfSessionLine.query.filter_by(
                session_id=session.id, line_id=r['line_id']).first()
            if line:
                line.current_qty = float(r.get('old_qty') or 0)
                line.written_qty = None

    session.status = 'reverted' if not failures else 'partial_revert'
    session.reverted_at = datetime.utcnow()
    db.session.commit()

    return {
        'ok':       not failures,
        'reverted': success_count,
        'failed':   len(failures),
        'failures': failures,
    }
