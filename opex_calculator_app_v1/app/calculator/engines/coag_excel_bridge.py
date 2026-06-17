"""
coag_excel_bridge.py
====================
Drives OrigOpex.xlsm / COAG_ALL.xlsm via Windows COM by writing to the
EXACT named-range tables that Salesforce CPQ would populate.

Named-range write strategy (mirrors the SF payload exactly):
┌─────────────────────────────────────────────────────────────────────┐
│  Sheet              │  Named range      │  Payload field            │
├─────────────────────────────────────────────────────────────────────┤
│  Bundle Line        │  Bundle.OpexModel │  bundle_line.opex_model   │
│                     │  Bundle.Attribute │  bundle_line.attribute_value│
│  Product Attr Vals  │  PAV.ID           │  product_attribute_values.id│
│                     │  PAV.Attribute2   │  days_per_week            │
│                     │  PAV.Attribute41  │  hours_per_day            │
│                     │  PAV.Attribute42  │  qc_unused_analyzer       │
│  Option Line        │  Option.Name      │  option_lines[0].option_name│
│                     │  Option.ProductType│ option_lines[0].product_type│
│                     │  Option.LineNumber│  option_lines[0].line_number│
│  Option Line Attrs  │  OAV.Name         │  option_line_attributes[n].option_name (assay)│
│                     │  OAV.LineNumber   │  line_number              │
│                     │  OAV.Attribute1   │  annual_workload          │
│                     │  OAV.Attribute2   │  qc_per_day               │
│                     │  OAV.Attribute3   │  repeat_rerun_pct         │
│                     │  OAV.Attribute4   │  qc_unused_analyzer       │
│                     │  OAV.Attribute5   │  batches_per_year         │
│                     │  OAV.Attribute6   │  routine_or_batch         │
│                     │  OAV.Attribute7   │  reagent_size             │
│                     │  OAV.Attribute8   │  hep_monitoring           │
└─────────────────────────────────────────────────────────────────────┘

OAV supports 1 row per assay (row 3 = first assay, row 4 = second, etc.)
The workbook Coag Dashboard array formulas pick up all OAV rows automatically.

Config: set COAG_XLSM_PATH or OPEX_XLSM_PATH env var to the workbook path.
"""

import os
import time
import json
import logging

log = logging.getLogger(__name__)


# ── Named range → (sheet, row_offset, col) ───────────────────────────────────
# Row 4 is the first data row in all input sheets.
# Each assay adds one row (row 4 = assay 1, row 5 = assay 2, etc.)
# Bundle Line and Option Line: only row 4 (single instrument per quote)
#
# OAV sheet columns (from headers in row 2):
#   A=Name, B=LineNumber, C=ItemSequence, D=AnnualWorkload,
#   E=QC/Day, F=%Repeat/Rerun, G=QC Unused Analyzer,
#   H=LinitemID, I=AttributeID, J=BatchesPerYear,
#   K=RoutineOrBatch, L=ReagentSize, M=HepMonitoring

BUNDLE_LINE_SHEET  = 'Bundle Line'
OPTION_LINE_SHEET  = 'Option Line'
OAV_SHEET          = 'Option Line Attributes'
PAV_SHEET          = 'Product Attribute Values'

# Column indices in each sheet (1-based)
BL_COL_NAME       = 2   # B  Name
BL_COL_OPEX_MODEL = 3   # C  Opex Model  → Bundle.OpexModel
BL_COL_LINE_NUM   = 6   # F  Line Number
BL_COL_ITEM_SEQ   = 7   # G  Item Sequence
BL_COL_ATTR_VALUE = 8   # H  Attribute Value → Bundle.Attribute
BL_COL_ID         = 9   # I  Id

OL_COL_NAME       = 3   # C  Option Name
OL_COL_LINE_TYPE  = 4   # D  Line Type
OL_COL_LINE_NUM   = 5   # E  Line Number
OL_COL_ITEM_SEQ   = 6   # F  Item Sequence
OL_COL_PROD_TYPE  = 11  # K  Product Type
OL_COL_ID         = 10  # J  Id

PAV_COL_ID        = 42  # AP PAV.ID
PAV_COL_DAYS_WEEK = 3   # C  PAV.Attribute2  days_per_week
PAV_COL_HOURS_DAY = 43  # AQ PAV.Attribute41 hours_per_day
PAV_COL_QC_UNUSED = 44  # AR PAV.Attribute42 qc_unused_analyzer

OAV_COL_NAME      = 1   # A  assay name (option_name in payload)
OAV_COL_LINE_NUM  = 2   # B  line_number
OAV_COL_ITEM_SEQ  = 3   # C  item_sequence
OAV_COL_WORKLOAD  = 4   # D  annual_workload
OAV_COL_QC_DAY    = 5   # E  qc_per_day_or_batch
OAV_COL_REPEAT    = 6   # F  repeat_rerun_pct (as %, not decimal)
OAV_COL_QC_UNUSED = 7   # G  qc_unused_analyzer ("Yes"/"No")
OAV_COL_LINEITEM  = 8   # H  lineitem_id
OAV_COL_ATTR_ID   = 9   # I  attribute_id
OAV_COL_BATCHES   = 10  # J  batches_per_year
OAV_COL_WORK_TYPE = 11  # K  routine_or_batch
OAV_COL_REAGENT   = 12  # L  reagent_size
OAV_COL_HEP       = 13  # M  hep_monitoring

OAV_DATA_START_ROW = 3  # row 3 = first assay (row 2 = headers)
PAV_DATA_ROW       = 4  # row 4 = values row in PAV sheet
BL_DATA_ROW        = 4  # row 4 = values row in Bundle Line
OL_DATA_ROW        = 4  # row 4 = values row in Option Line


def _xlsm_path():
    raw = (os.environ.get('COAG_XLSM_PATH', '').strip() or
           os.environ.get('OPEX_XLSM_PATH', '').strip())
    if not raw:
        return ''
    if os.path.isabs(raw) and os.path.exists(raw):
        return raw
    cwd_path = os.path.abspath(raw)
    if os.path.exists(cwd_path):
        return cwd_path
    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    root_path = os.path.join(project_root, raw)
    if os.path.exists(root_path):
        return root_path
    return cwd_path


def is_available():
    if not _xlsm_path():
        return False
    try:
        import win32com.client  # noqa
        return True
    except ImportError:
        return False


def _analyser_series(code):
    c = code.upper()
    if c.startswith('CA'): return 'CA'
    if c.startswith('CS'): return 'CS'
    return 'CN'


def _is_ca(code):
    return code.upper().startswith('CA')


def _cell_val(ws, row, col):
    v = ws.Cells(row, col).Value
    if v is None:
        return None
    try:
        f = float(v)
        if f < -2_000_000_000:
            return None
        return f
    except (ValueError, TypeError):
        return str(v) if v else None


def _clear_oav_rows(oav_ws, n_rows=20):
    """Clear all OAV data rows so stale assays don't bleed through."""
    for r in range(OAV_DATA_START_ROW, OAV_DATA_START_ROW + n_rows):
        for c in range(1, 14):
            oav_ws.Cells(r, c).Value = None


def build_payload(analyser_code, assays, days_per_week=7, hours_per_day=8,
                  n_analysers=1, qc_unused_analyzer="No"):
    """
    Build the Salesforce-style payload dict from our internal inputs.
    This is the canonical representation — matches the ChatGPT example exactly.
    """
    # CA-660 uses CA-600 as the workbook instrument code
    wb_code = 'CA-600' if analyser_code.upper() == 'CA-660' else analyser_code

    pav_id    = "PAV_1"
    bl_attr   = pav_id

    payload = {
        "bundle_line": {
            "name":            f"{analyser_code} Group",
            "opex_model":      wb_code,          # what the workbook recognises
            "line_number":     1,
            "item_sequence":   1,
            "attribute_value": bl_attr,           # links Bundle → PAV
            "id":              "BL-001",
        },
        "product_attribute_values": {
            "id":              pav_id,
            "days_per_week":   days_per_week,
            "hours_per_day":   hours_per_day,
            "qc_unused_analyzer": qc_unused_analyzer,
        },
        "option_lines": [
            {
                "name":         f"{analyser_code} Instrument",
                "option_name":  wb_code,
                "line_type":    "Option",
                "line_number":  1,
                "item_sequence":1,
                "id":           "OL-001",
                "product_type": "Instrument",
            }
        ],
        "option_line_attributes": [
            {
                "option_name":         a.get('assay_name', ''),
                "line_number":         idx + 1,
                "item_sequence":       idx + 1,
                "annual_workload":     a.get('annual_workload', 0),
                "qc_per_day_or_batch": a.get('qc_per_day', 3),
                "repeat_rerun_pct":    round(a.get('repeat_rate', 0.05) * 100, 2),
                "qc_unused_analyzer":  qc_unused_analyzer,
                "lineitem_id":         f"OAV-LINE-{idx+1:03d}",
                "attribute_id":        f"OAV-ATTR-{idx+1:03d}",
                "routine_or_batch":    a.get('work_type', 'Routine').capitalize(),
                "reagent_size":        a.get('reagent_size', 'Default'),
                "hep_monitoring":      a.get('hep_monitoring', 'No'),
            }
            for idx, a in enumerate(assays)
        ],
    }
    return payload


def run(analyser_code, assays, days_per_week=7, hours_per_day=8,
        n_analysers=1, qc_unused_analyzer="No") -> dict:
    """
    Drive the XLSM by writing the Salesforce-style payload into the named-range
    input tables (Bundle Line, Option Line, Option Line Attributes, PAV).

    Parameters mirror build_payload().  assays is a list of dicts with keys:
        assay_name, annual_workload, repeat_rate (decimal), qc_per_day,
        work_type (optional), reagent_size (optional), hep_monitoring (optional)
    """
    path = _xlsm_path()
    if not path:
        return {}
    if not os.path.exists(path):
        log.warning("coag_excel_bridge: file not found: %s", path)
        return {}

    try:
        import win32com.client
        import pythoncom
    except ImportError:
        log.warning("coag_excel_bridge: pywin32 not installed")
        return {}

    payload = build_payload(analyser_code, assays, days_per_week,
                            hours_per_day, n_analysers, qc_unused_analyzer)

    SEP = "=" * 65
    excel = wb = None
    try:
        pythoncom.CoInitialize()
        t0 = time.time()

        print(f"\n{SEP}")
        print("  COAG XLSM BRIDGE — PAYLOAD (SF-style)")
        print(SEP)
        print(json.dumps(payload, indent=2))
        print(SEP)
        print(f"  Opening: {path}")

        excel = win32com.client.Dispatch("Excel.Application")
        excel.Visible         = False
        excel.DisplayAlerts   = False
        excel.ScreenUpdating  = False
        excel.EnableEvents    = True

        wb = excel.Workbooks.Open(
            os.path.abspath(path),
            UpdateLinks=0,
            ReadOnly=False,
            IgnoreReadOnlyRecommended=True,
        )
        if wb is None:
            print("  ERROR: Workbooks.Open returned None")
            return {}

        t_open = time.time()
        print(f"  Workbook opened in {t_open - t0:.1f}s: {wb.Name}")

        try:
            excel.Run(f"'{wb.Name}'!Workbook_Open")
            print("  Workbook_Open macro executed")
        except Exception:
            pass

        # ── Sheet handles ─────────────────────────────────────────────────────
        bl_ws  = wb.Sheets(BUNDLE_LINE_SHEET)
        ol_ws  = wb.Sheets(OPTION_LINE_SHEET)
        oav_ws = wb.Sheets(OAV_SHEET)
        pav_ws = wb.Sheets(PAV_SHEET)
        ad_ws  = wb.Sheets('Assay Details')
        xr_ws  = wb.Sheets('SAI X-Ref')

        # ── Clear stale OAV rows ──────────────────────────────────────────────
        _clear_oav_rows(oav_ws, n_rows=30)

        # ── Write Bundle Line ─────────────────────────────────────────────────
        bl = payload["bundle_line"]
        bl_ws.Cells(BL_DATA_ROW, BL_COL_NAME      ).Value = bl["name"]
        bl_ws.Cells(BL_DATA_ROW, BL_COL_OPEX_MODEL).Value = bl["opex_model"]
        bl_ws.Cells(BL_DATA_ROW, BL_COL_LINE_NUM  ).Value = bl["line_number"]
        bl_ws.Cells(BL_DATA_ROW, BL_COL_ITEM_SEQ  ).Value = bl["item_sequence"]
        bl_ws.Cells(BL_DATA_ROW, BL_COL_ATTR_VALUE).Value = bl["attribute_value"]
        bl_ws.Cells(BL_DATA_ROW, BL_COL_ID        ).Value = bl["id"]

        # ── Write Product Attribute Values ────────────────────────────────────
        pav = payload["product_attribute_values"]
        pav_ws.Cells(PAV_DATA_ROW, PAV_COL_ID       ).Value = pav["id"]
        pav_ws.Cells(PAV_DATA_ROW, PAV_COL_DAYS_WEEK).Value = pav["days_per_week"]
        pav_ws.Cells(PAV_DATA_ROW, PAV_COL_HOURS_DAY).Value = pav["hours_per_day"]
        pav_ws.Cells(PAV_DATA_ROW, PAV_COL_QC_UNUSED).Value = pav["qc_unused_analyzer"]

        # ── Write Option Line (instrument) ────────────────────────────────────
        for i, ol in enumerate(payload["option_lines"]):
            row = OL_DATA_ROW + i
            ol_ws.Cells(row, OL_COL_NAME     ).Value = ol["option_name"]
            ol_ws.Cells(row, OL_COL_LINE_TYPE ).Value = ol["line_type"]
            ol_ws.Cells(row, OL_COL_LINE_NUM  ).Value = ol["line_number"]
            ol_ws.Cells(row, OL_COL_ITEM_SEQ  ).Value = ol["item_sequence"]
            ol_ws.Cells(row, OL_COL_PROD_TYPE ).Value = ol["product_type"]
            ol_ws.Cells(row, OL_COL_ID        ).Value = ol["id"]

        # ── Write Option Line Attributes (one row per assay) ──────────────────
        for i, oav in enumerate(payload["option_line_attributes"]):
            row = OAV_DATA_START_ROW + i
            oav_ws.Cells(row, OAV_COL_NAME    ).Value = oav["option_name"]
            oav_ws.Cells(row, OAV_COL_LINE_NUM ).Value = oav["line_number"]
            oav_ws.Cells(row, OAV_COL_ITEM_SEQ ).Value = oav["item_sequence"]
            oav_ws.Cells(row, OAV_COL_WORKLOAD ).Value = oav["annual_workload"]
            oav_ws.Cells(row, OAV_COL_QC_DAY  ).Value = oav["qc_per_day_or_batch"]
            oav_ws.Cells(row, OAV_COL_REPEAT  ).Value = oav["repeat_rerun_pct"]
            oav_ws.Cells(row, OAV_COL_QC_UNUSED).Value = oav["qc_unused_analyzer"]
            oav_ws.Cells(row, OAV_COL_LINEITEM ).Value = oav["lineitem_id"]
            oav_ws.Cells(row, OAV_COL_ATTR_ID  ).Value = oav["attribute_id"]
            oav_ws.Cells(row, OAV_COL_BATCHES  ).Value = oav.get("batches_per_year", 0)
            oav_ws.Cells(row, OAV_COL_WORK_TYPE).Value = oav["routine_or_batch"]
            oav_ws.Cells(row, OAV_COL_REAGENT  ).Value = oav["reagent_size"]
            oav_ws.Cells(row, OAV_COL_HEP      ).Value = oav["hep_monitoring"]

        print(f"  Wrote {len(payload['option_line_attributes'])} OAV rows")

        # ── Force full recalculation ──────────────────────────────────────────
        t_calc_start = time.time()
        excel.Calculation = -4105        # xlCalculationAutomatic
        excel.CalculateBeforeSave = True
        wb.ForceFullCalculation = True
        excel.CalculateFull()
        t_calc = time.time()
        print(f"  CalculateFull() in {t_calc - t_calc_start:.1f}s")

        for macro in ['UpdateOutput', 'RefreshOutput', 'RunAll',
                      'UpdateCalculations', 'RunCalculations']:
            try:
                excel.Run(f"'{wb.Name}'!{macro}")
                print(f"  Macro '{macro}' executed")
            except Exception:
                pass

        # ── Read results from SAI X-Ref col J (Total Output) ─────────────────
        # Col J = H(SUK output) + I(SAI-only output) + M(CA/CS extras).
        # This is the master aggregated output covering reagents, QC materials,
        # calibrators, and accessories in one pass — the same data Conga reads.
        #
        # SAI X-Ref columns:
        #   A=SAI Mat Nr  E=NewSKU  G=SAI Mat Nr (dedup)
        #   H=SUK Output  I=SAI Only Output  J=Total Output
        results = {}
        xr_max_row = xr_ws.UsedRange.Rows.Count

        for r in range(2, xr_max_row + 1):
            mat_raw = xr_ws.Cells(r, 7).Value or xr_ws.Cells(r, 1).Value
            qty_raw = xr_ws.Cells(r, 10).Value   # col J = Total Output

            if mat_raw is None or qty_raw is None:
                continue
            try:
                qty = float(qty_raw)
            except (ValueError, TypeError):
                continue   # skip #N/A, #VALUE!, #REF! etc.
            if qty <= 0:
                continue

            mat = str(int(mat_raw)) if isinstance(mat_raw, float) else str(mat_raw).strip()
            if not mat or mat.startswith('#'):
                continue

            if mat not in results:   # first occurrence = canonical dedup row
                results[mat] = int(round(qty))

        t_total = time.time() - t0
        print()
        print(SEP)
        print(f"  OUTPUTS ({len(results)} items)  "
              f"open={t_open-t0:.1f}s  calc={t_calc-t_calc_start:.1f}s  "
              f"total={t_total:.1f}s")
        print(SEP)
        print(json.dumps({m: q for m, q in sorted(results.items())}, indent=2))
        if not results:
            print("  *** NO RESULTS — check OAV rows were accepted by formulas ***")
        print(SEP)
        print()

        # ── Save debug copy ───────────────────────────────────────────────────
        # Always save a timestamped copy of the calculated workbook so you can
        # open it in Excel and inspect every sheet after the fact.
        # Location: <project_root>/xlsm_debug/  (created automatically)
        try:
            import datetime
            project_root = os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            debug_dir = os.path.join(project_root, 'xlsm_debug')
            os.makedirs(debug_dir, exist_ok=True)
            ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            assay_tag = '_'.join(
                a.get('assay_name', '').replace(' ', '')
                for a in assays[:3]
            )
            debug_name = f"coag_{analyser_code}_{assay_tag}_{ts}.xlsm"
            debug_path = os.path.join(debug_dir, debug_name)
            print(f"file saves as :{debug_path}")
            wb.SaveAs(debug_path)
            print(f"  Debug copy saved: {debug_path}")
        except Exception as _save_err:
            print(f"  Warning: could not save debug copy: {_save_err}")

        log.info("coag_excel_bridge: %d items in %.1fs for %s",
                 len(results), t_total, analyser_code)
        return results

    except Exception as e:
        print(f"\n{SEP}\n  ERROR: {type(e).__name__}: {e}\n{SEP}\n")
        log.error("coag_excel_bridge error: %s", e, exc_info=True)
        return {}

    finally:
        try:
            if wb is not None:  wb.Close(SaveChanges=False)
        except Exception: pass
        try:
            if excel is not None: excel.Quit()
        except Exception: pass
        try:
            pythoncom.CoUninitialize()
        except Exception: pass
