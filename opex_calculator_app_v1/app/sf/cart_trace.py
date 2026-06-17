"""
app/sf/cart_trace.py
~~~~~~~~~~~~~~~~~~~~

Diagnostic logging of the OpEx round-trip between Flask and Salesforce.

Each invocation of run_full_cycle() or the interactive /sf/writeback view
emits ONE XLSX with two sheets:

    Sheet 1 -- "Inbound (SF to OpEx)"
        Proposal metadata and every loaded LineItem, including the
        PAV attributes the calculator engine actually reads.

    Sheet 2 -- "Outbound (OpEx to SF)"
        Three sub-tables that together explain what the writeback layer
        did with the calculator's output:

          a) Changes    -- lines whose Quantity was updated (old != new).
          b) Unchanged  -- lines the calculator addressed but whose
                           current quantity already matched the target.
          c) Unmatched  -- calc results the writeback couldn't find a
                           cart line for (mat_number didn't match any
                           line's custom_line_item / product_code).
          d) Calc Results (full set) -- the entire computed dict, for
                           cross-reference against the inbound sheet.

Files are named:
    Q-00057915_2026-06-12_140632_trace.xlsx

and live under the directory pointed at by config CART_TRACE_DIR
(default: <project root>/cart_traces/).

Everything is gated by the CART_TRACE_ENABLED config flag. If disabled,
or if openpyxl isn't installed, or if any I/O fails, the calculation
pipeline is unaffected -- write_combined_trace returns None silently.
"""
from __future__ import annotations

import os
import re
import logging
from datetime import datetime
from typing import Iterable

from flask import current_app

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SAFE = re.compile(r'[^A-Za-z0-9._-]+')


def _safe_filename(stem: str) -> str:
    return _SAFE.sub('_', stem).strip('_')


def trace_enabled() -> bool:
    if not current_app.config.get('CART_TRACE_ENABLED', False):
        return False
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        log.warning('CART_TRACE_ENABLED=1 but openpyxl is not installed; '
                    'install it to enable trace logging.')
        return False


def trace_dir() -> str:
    """Return the trace directory, creating it if necessary."""
    configured = current_app.config.get('CART_TRACE_DIR') or 'cart_traces'
    if not os.path.isabs(configured):
        configured = os.path.join(current_app.root_path, configured)
    os.makedirs(configured, exist_ok=True)
    return configured


def _path_for(session, kind: str) -> str:
    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    qnum  = _safe_filename(session.proposal_name or 'UNKNOWN')
    return os.path.join(trace_dir(), f'{qnum}_{stamp}_{kind}.xlsx')


def _col_letter(i: int) -> str:
    """1-indexed column number -> Excel letter."""
    s = ''
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def write_combined_trace(session,
                         writeback_result: dict | None = None,
                         calc_results: dict | None = None) -> str | None:
    """Write a single XLSX with both inbound and outbound sheets.

    Args:
        session:           SfSession with loaded .lines.
        writeback_result:  the full dict returned by execute_writeback (or
                           build_writeback_plan on dry-run). Must contain
                           'changes' and ideally also 'unchanged' and
                           'unmatched_calc_skus'. Accepts None for
                           inbound-only diagnostic writes.
        calc_results:      {mat_number: calculated_qty} dict.

    Returns the absolute path to the written file, or None on any failure.
    """
    if not trace_enabled():
        return None

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = Workbook()
        ws_in  = wb.active
        ws_in.title = 'Inbound (SF to OpEx)'
        _write_inbound_sheet(ws_in, session, Font, PatternFill, Alignment)

        ws_out = wb.create_sheet('Outbound (OpEx to SF)')
        _write_outbound_sheet(ws_out, session, writeback_result or {},
                              calc_results or {},
                              Font, PatternFill, Alignment)

        path = _path_for(session, 'trace')
        wb.save(path)
        log.info('Cart trace written: %s', path)
        return path

    except Exception as e:
        log.exception('Cart trace write failed: %s', e)
        return None


# ---------------------------------------------------------------------------
# Sheet builders
# ---------------------------------------------------------------------------

_HDR_FILL = None


def _hdr_fill(PatternFill):
    global _HDR_FILL
    if _HDR_FILL is None:
        _HDR_FILL = PatternFill('solid', fgColor='16325C')
    return _HDR_FILL


def _write_header_row(ws, row_idx, headers, Font, PatternFill, Alignment):
    fill = _hdr_fill(PatternFill)
    bold_white = Font(bold=True, color='FFFFFF')
    aln = Alignment(horizontal='left', vertical='center', wrap_text=True)
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(row=row_idx, column=col, value=h)
        cell.font = bold_white
        cell.fill = fill
        cell.alignment = aln


def _section_heading(ws, row_idx, text, Font):
    cell = ws.cell(row=row_idx, column=1, value=text)
    cell.font = Font(bold=True, size=12, color='16325C')


def _write_inbound_sheet(ws, session, Font, PatternFill, Alignment):
    ws['A1'] = 'INBOUND: Salesforce -> OpEx Calculator'
    ws['A1'].font = Font(bold=True, size=14, color='16325C')

    meta = [
        ('Proposal Name',     session.proposal_name),
        ('Proposal Id',       session.proposal_id),
        ('Account',           session.account_name),
        ('Approval Stage',    session.approval_stage),
        ('Calculator Type',   session.calculator_type),
        ('Read Config Id',    session.read_config_id),
        ('Write Config Id',   session.write_config_id),
        ('Config Status',     session.write_config_status),
        ('Is Recalculation',  bool(session.is_recalculation)),
        ('Retrieved At',      session.retrieved_at.isoformat()
                              if session.retrieved_at else None),
        ('Session DB Id',     session.id),
        ('Line Count',        len(session.lines)),
    ]
    for i, (k, v) in enumerate(meta, start=3):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        ws.cell(row=i, column=2, value=str(v) if v is not None else '')

    start = 3 + len(meta) + 2
    headers = [
        'Line Id', 'Line Number', 'Parent Bundle',
        'Product Code', 'Product Name', 'Description',
        'Product Type', 'Custom Line Item', 'Current Qty',
        'Workload', 'Repeat Rate', 'QC/day', 'Days/Week',
        'Hours/Day', 'Work Type', 'Batches/Year', 'Reagent Size',
        'Market Mode', 'PAV (raw JSON)',
    ]
    _write_header_row(ws, start, headers, Font, PatternFill, Alignment)

    # PAV keys aren't standardised across all instrument families, so read
    # whatever's in the JSON blob and try a handful of common spellings.
    PAV_KEYS = {
        'workload':      ('Workload', 'workload', 'annual_workload'),
        'repeat':        ('Repeat_Rate', 'repeat_rate', 'Repeat'),
        'qc_per_day':    ('QC_per_day', 'qc_per_day'),
        'days_per_week': ('Days_per_week', 'days_per_week'),
        'hours_per_day': ('Hours_per_day', 'hours_per_day'),
        'work_type':     ('Work_Type', 'work_type'),
        'batches':       ('Batches_per_year', 'batches_per_year'),
        'reagent_size':  ('Reagent_Size', 'reagent_size'),
        'market_mode':   ('Market_Mode', 'market_mode'),
    }

    def _pick(pav_dict, keyset):
        for k in keyset:
            if k in pav_dict and pav_dict[k] not in (None, ''):
                return pav_dict[k]
        return None

    for r, line in enumerate(session.lines, start=start + 1):
        pav = line.pav if hasattr(line, 'pav') else {}
        ws.cell(row=r, column=1,  value=line.line_id)
        ws.cell(row=r, column=2,  value=line.line_number)
        ws.cell(row=r, column=3,  value=line.parent_bundle_num)
        ws.cell(row=r, column=4,  value=line.product_code)
        ws.cell(row=r, column=5,  value=line.product_name)
        ws.cell(row=r, column=6,  value=line.description)
        ws.cell(row=r, column=7,  value=line.product_type)
        ws.cell(row=r, column=8,  value=line.custom_line_item)
        ws.cell(row=r, column=9,  value=line.current_qty)
        ws.cell(row=r, column=10, value=_pick(pav, PAV_KEYS['workload']))
        ws.cell(row=r, column=11, value=_pick(pav, PAV_KEYS['repeat']))
        ws.cell(row=r, column=12, value=_pick(pav, PAV_KEYS['qc_per_day']))
        ws.cell(row=r, column=13, value=_pick(pav, PAV_KEYS['days_per_week']))
        ws.cell(row=r, column=14, value=_pick(pav, PAV_KEYS['hours_per_day']))
        ws.cell(row=r, column=15, value=_pick(pav, PAV_KEYS['work_type']))
        ws.cell(row=r, column=16, value=_pick(pav, PAV_KEYS['batches']))
        ws.cell(row=r, column=17, value=_pick(pav, PAV_KEYS['reagent_size']))
        ws.cell(row=r, column=18, value=_pick(pav, PAV_KEYS['market_mode']))
        ws.cell(row=r, column=19, value=line.pav_json or '')

    widths = [22, 12, 14, 18, 32, 36, 14, 22, 12,
              12, 12, 10, 12, 12, 14, 14, 14, 14, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[_col_letter(i)].width = w


def _write_outbound_sheet(ws, session, writeback_result, calc_results,
                          Font, PatternFill, Alignment):
    ws['A1'] = 'OUTBOUND: OpEx Calculator -> Salesforce'
    ws['A1'].font = Font(bold=True, size=14, color='16325C')

    changes   = list(writeback_result.get('changes') or [])
    unchanged = list(writeback_result.get('unchanged') or [])
    unmatched = list(writeback_result.get('unmatched_calc_skus') or [])

    # Build the unified "matched lines" view: every cart line whose
    # mat_number is present in calc_results, regardless of whether the
    # writeback wrote a new value or left it alone. Each row carries a
    # Changed flag derived from old_qty != new_qty so the user can spot
    # the actual updates at a glance.
    matched_rows = []
    for rec in changes:
        matched_rows.append(dict(rec, _changed=True))
    for rec in unchanged:
        # 'unchanged' from build_writeback_plan has the same shape as
        # 'changes' (old/new both set). Only include those whose mat_number
        # was in calc_results -- the writeback may also produce zero-target
        # unchanged rows for cart lines the calc never touched.
        mat = (rec.get('mat_number') or '').strip()
        if mat and mat in calc_results:
            matched_rows.append(dict(rec, _changed=False))

    # Sort: changed first, then by mat_number, so the eye lands on the
    # rows that actually moved.
    matched_rows.sort(key=lambda r: (not r['_changed'],
                                     r.get('mat_number') or ''))

    # Top-of-sheet summary block
    summary = [
        ('Proposal',         session.proposal_name),
        ('Write Config Id',  session.write_config_id),
        ('Writeback OK',     bool(writeback_result.get('ok'))),
        ('Dry Run',          bool(writeback_result.get('dry_run'))),
        ('Matched lines (changed)',   len(changes)),
        ('Matched lines (unchanged)', sum(1 for r in matched_rows if not r['_changed'])),
        ('Unmatched calc results',    len(unmatched)),
        ('Applied',          writeback_result.get('applied', 0)),
    ]
    for i, (k, v) in enumerate(summary, start=3):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        ws.cell(row=i, column=2, value=v if v is not None else '')

    row = 3 + len(summary) + 2

    # ----- Section 1: Matched lines (changed + unchanged together) -----
    _section_heading(ws, row,
                     '1. Matched lines (cart lines whose mat_number was in the calc result)',
                     Font)
    row += 1
    headers = [
        'Changed?', 'Line Id', 'Mat Number', 'Item Name', 'Product Type',
        'Original Quantity', 'New Quantity', 'Delta',
    ]
    _write_header_row(ws, row, headers, Font, PatternFill, Alignment)
    row += 1
    if not matched_rows:
        ws.cell(row=row, column=1,
                value='(none -- no calc result matched any cart line by mat_number)'
                ).font = Font(italic=True, color='54698D')
        row += 1
    else:
        for rec in matched_rows:
            old_q = rec.get('old_qty')
            new_q = rec.get('new_qty')
            try:
                delta = (float(new_q) - float(old_q)
                         if (old_q is not None and new_q is not None) else None)
            except (TypeError, ValueError):
                delta = None
            ws.cell(row=row, column=1,
                    value='YES' if rec['_changed'] else 'no')
            ws.cell(row=row, column=2, value=rec.get('line_id'))
            ws.cell(row=row, column=3, value=rec.get('mat_number'))
            ws.cell(row=row, column=4, value=rec.get('item_name'))
            ws.cell(row=row, column=5, value=rec.get('product_type'))
            ws.cell(row=row, column=6, value=old_q)
            ws.cell(row=row, column=7, value=new_q)
            ws.cell(row=row, column=8, value=delta)
            row += 1
    row += 1

    # ----- Section 2: Unmatched (calc result with no cart line) -------
    _section_heading(ws, row,
                     '2. Unmatched (calc result with no corresponding cart line)',
                     Font)
    row += 1
    _write_header_row(ws, row,
                      ['Mat Number / Key', 'Calculated Value'],
                      Font, PatternFill, Alignment)
    row += 1
    if not unmatched:
        ws.cell(row=row, column=1,
                value='(none)'
                ).font = Font(italic=True, color='54698D')
        row += 1
    else:
        # 'unmatched_calc_skus' might be a list of strings or a list of dicts.
        for item in unmatched:
            if isinstance(item, dict):
                key = item.get('mat_number') or item.get('sku') or item.get('key')
                val = item.get('qty') or item.get('value') or calc_results.get(key, '')
            else:
                key = str(item)
                val = calc_results.get(key, '')
            ws.cell(row=row, column=1, value=key)
            ws.cell(row=row, column=2, value=val)
            row += 1
    row += 1

    # ----- Section 3: Full calc_results dict --------------------------
    _section_heading(ws, row,
                     '3. Calc Results (full set from the calculator engine)',
                     Font)
    row += 1
    _write_header_row(ws, row,
                      ['Mat Number / Key', 'Calculated Value'],
                      Font, PatternFill, Alignment)
    row += 1
    if not calc_results:
        ws.cell(row=row, column=1, value='(none)'
                ).font = Font(italic=True, color='54698D')
    else:
        for k, v in sorted(calc_results.items()):
            ws.cell(row=row, column=1, value=k)
            ws.cell(row=row, column=2, value=v)
            row += 1

    widths = [10, 22, 22, 36, 16, 16, 16, 10]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[_col_letter(i)].width = w


# ---------------------------------------------------------------------------
# Helpers used by the admin UI
# ---------------------------------------------------------------------------

def list_traces() -> list[dict]:
    """Return trace files in newest-first order."""
    d = trace_dir()
    out = []
    if not os.path.isdir(d):
        return out
    for name in os.listdir(d):
        if not name.lower().endswith('.xlsx'):
            continue
        full = os.path.join(d, name)
        try:
            st = os.stat(full)
        except OSError:
            continue
        out.append({
            'name':     name,
            'size':     st.st_size,
            'mtime':    datetime.fromtimestamp(st.st_mtime),
            'q_number': name.split('_', 1)[0],
        })
    out.sort(key=lambda r: r['mtime'], reverse=True)
    return out


def safe_resolve(filename: str) -> str | None:
    """Resolve a user-supplied filename against the trace dir, refusing
    path traversal."""
    if (not filename or '/' in filename or '\\' in filename
            or filename.startswith('.')):
        return None
    full = os.path.abspath(os.path.join(trace_dir(), filename))
    if not full.startswith(os.path.abspath(trace_dir()) + os.sep):
        return None
    return full if os.path.isfile(full) else None