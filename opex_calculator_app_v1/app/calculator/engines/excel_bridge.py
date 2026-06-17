"""
excel_bridge.py
===============
Drives the original OpEx Calculator XLSM file locally via Windows COM automation.

Opens the workbook invisibly, writes input values to the exact cells the
Salesforce integration uses, forces a full recalculation, reads the output
quantities from column E, then closes Excel cleanly.

Returns a dict of  { reagent_name: quantity }  which the results page
displays in parentheses next to each Python-calculated value for comparison.

Requirements
------------
    pip install pywin32

Configuration
-------------
Set the environment variable OPEX_XLSM_PATH to the full path of your
local XLSM file, e.g.:

    set OPEX_XLSM_PATH=C:\\Users\\LejolyJ\\...\\OpEx_Calculator.xlsm

If not set, the bridge is silently disabled and the results page shows
Python values only.
"""

import os
import json
import logging

log = logging.getLogger(__name__)

# ── Cell map: input field name → (row, col) in 'Usage & Ouput (Displayed)' ──
# All percentage inputs must be written as decimals (5% → 0.05) to match
# what the Excel formulas expect.
INPUT_CELLS = {
    'daily_volume':            (6,  4),   # D6  — # Heme Tests/Day
    'days_per_week':           (7,  4),   # D7  — # Days/Week
    'startup_shutdown_cycles': (13, 4),   # D13 — Startup/Shutdown per day
    'bf_monthly':              (14, 4),   # D14 — # BF / Month
    'hpc_monthly':             (15, 4),   # D15 — # HPC per month
    'repeat_rate':             (16, 4),   # D16 — % Repeats (decimal)
    'pct_low_wbc':             (17, 4),   # D17 — % Reflex Low WBC (decimal)
    'pct_plt_f':               (18, 4),   # D18 — % Reflex PLT-F (decimal)
    'pct_wpc':                 (19, 4),   # D19 — % Reflex WPC (decimal)
    'pct_review_rate':         (22, 4),   # D22 — % Review Rate (Heme) (decimal)
    'sp50_stain_mode':         (24, 4),   # D24 — SP-50 Stain 1=single 2=double
    'pct_cbc_only':            (25, 4),   # D25 — % CBC only (decimal)
    'pct_cbc_diff_ret':        (26, 4),   # D26 — % Retics (decimal)
    'pct_wpc_diff':            (27, 4),   # D27 — % CBC/Diff/WPC (decimal)
    'pct_cbc_diff':            (28, 4),   # D28 — % CBC/Diff (decimal)
}

# ── Cell map: reagent name → row in column E of 'Usage & Ouput (Displayed)' ─
OUTPUT_CELLS = {
    'CELLPACK DCL':     53,   # E53 — CELLPACK DCL 20L
    'CELLSHEATH C':     63,   # E63
    'SULFOLYSER':       65,   # E65 — SULFOLYSER 5L
    'Lysercell WNR':    68,   # E68
    'Fluorocell WNR':   69,   # E69
    'Lysercell WDF':    70,   # E70
    'Fluorocell WDF':   72,   # E72
    'Lysercell WPC':    73,   # E73
    'Fluorocell WPC':   74,   # E74
    'CELLPACK DFL':     75,   # E75
    'Fluorocell RET':   77,   # E77
    'Fluorocell PLT':   78,   # E78
    'CELLCLEAN Auto':   81,   # E81 — CELLCLEAN 20-vial pack
    'DC-1 Smart Card 300': 106,  # E106
    'DC-1 Smart Card 900': 107,  # E107
}

OUTPUT_COL = 5  # column E


def _xlsm_path():
    return os.environ.get('OPEX_XLSM_PATH', '').strip()


def is_available():
    """Return True if the bridge is configured and pywin32 is importable."""
    if not _xlsm_path():
        return False
    try:
        import win32com.client  # noqa
        return True
    except ImportError:
        return False


def run(inputs) -> dict:
    """
    Drive the XLSM and return { reagent_name: excel_quantity }.

    Parameters
    ----------
    inputs : UserInputs
        The same inputs object used by the Python engines.

    Returns
    -------
    dict
        Keyed by reagent name (matching OUTPUT_CELLS keys).
        Returns an empty dict if the bridge is unavailable or any error occurs.
    """
    path = _xlsm_path()
    if not path:
        return {}
    if not os.path.exists(path):
        log.warning("excel_bridge: file not found at %s", path)
        return {}

    try:
        import win32com.client
        import pythoncom
    except ImportError:
        log.warning("excel_bridge: pywin32 not installed — run: pip install pywin32")
        return {}

    excel = None
    wb = None
    try:
        # COM must be initialised on every thread that uses it (Flask is threaded)
        pythoncom.CoInitialize()

        # Open Excel invisibly
        excel = win32com.client.Dispatch("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.ScreenUpdating = False

        wb = excel.Workbooks.Open(
            os.path.abspath(path),
            UpdateLinks=0,
            ReadOnly=False,
            IgnoreReadOnlyRecommended=True,
        )

        sheet_name = 'Usage & Ouput (Displayed)'
        ws = wb.Sheets(sheet_name)

        # ── Write inputs ─────────────────────────────────────────────────────
        # Build the value dict.  Percentages go in as decimals (Excel expects 0.05 not 5).
        values = {
            'daily_volume':            inputs.daily_volume,
            'days_per_week':           inputs.days_per_week,
            'startup_shutdown_cycles': inputs.startup_shutdown_cycles,
            'bf_monthly':              inputs.bf_monthly,
            'hpc_monthly':             inputs.hpc_monthly,
            'repeat_rate':             inputs.repeat_rate,        # already decimal in UserInputs
            'pct_low_wbc':             inputs.pct_low_wbc,
            'pct_plt_f':               inputs.pct_plt_f,
            'pct_wpc':                 inputs.pct_wpc,
            'pct_review_rate':         inputs.pct_review_rate,
            'sp50_stain_mode':         2 if inputs.sp50_double_stain else 1,
            'pct_cbc_only':            inputs.pct_cbc_only,
            'pct_cbc_diff_ret':        inputs.pct_cbc_diff_ret,
            'pct_wpc_diff':            inputs.pct_wpc,            # D27 = % CBC/Diff/WPC
            'pct_cbc_diff':            inputs.pct_cbc_diff,
        }

        for field, (row, col) in INPUT_CELLS.items():
            val = values.get(field, 0)
            ws.Cells(row, col).Value = val

        # ── Force full recalculation ──────────────────────────────────────────
        excel.Calculate()

        # ── Read outputs ──────────────────────────────────────────────────────
        # Excel formula errors arrive via COM as large negative ints, e.g.:
        #   #N/A  = -2146826246   #VALUE! = -2146826273   #REF! = -2146826265
        # Any value below -2_000_000_000 is an Excel error code, not real data.
        EXCEL_ERROR_THRESHOLD = -2_000_000_000

        results = {}
        cell_val_map = {}   # raw COM values before any sanitisation
        for name, row in OUTPUT_CELLS.items():
            cell_val = ws.Cells(row, OUTPUT_COL).Value
            cell_val_map[name] = cell_val   # store raw for JSON dump
            if cell_val is None:
                results[name] = None
                continue
            try:
                numeric = float(cell_val)
                if numeric < EXCEL_ERROR_THRESHOLD:
                    results[name] = None   # Excel formula error (#N/A, #REF!, etc.)
                else:
                    results[name] = int(round(numeric))
            except (ValueError, TypeError):
                results[name] = None   # non-numeric cell value

        log.info("excel_bridge: successfully read %d output values", len(results))

        # ── Raw JSON dump (pre-sanitisation view) ─────────────────────────────
        print("\n" + "="*55)
        print("  EXCEL BRIDGE — Raw COM values (before sanitisation)")
        print("="*55)
        raw_for_json = {name: cell_val_map.get(name) for name in results}
        print(json.dumps(raw_for_json, indent=2, default=str))
        print("="*55)

        # ── Formatted / sanitised summary ─────────────────────────────────────
        print("\n" + "="*55)
        print("  EXCEL BRIDGE — Sanitised values used in comparison")
        print("="*55)
        for name, qty in results.items():
            if qty is not None:
                print(f"  {name:<30s}  {qty}")
            else:
                print(f"  {name:<30s}  (formula error or not configured)")
        print("="*55 + "\n")

        return results

    except Exception as e:
        log.error("excel_bridge error: %s", e, exc_info=True)
        return {}

    finally:
        # Always close without saving to leave the original untouched
        try:
            if wb is not None:
                wb.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            if excel is not None:
                excel.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
