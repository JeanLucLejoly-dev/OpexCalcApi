"""
OpEx Calculator API — Test Helper
===================================
Sends a POST to /api/v1/calculate and pretty-prints the response.
Edit the PAYLOAD dict below to test different scenarios.

Usage:
    python test_api.py                    # uses defaults below
    python test_api.py --url http://host:5000
    python test_api.py --key my-secret-key
    python test_api.py --scenario low_volume
    python test_api.py --list             # show all built-in scenarios

Requirements:
    pip install requests
"""

import argparse
import json
import sys

try:
    import requests
except ImportError:
    sys.exit("requests not installed — run: pip install requests")


# ── Built-in test scenarios ───────────────────────────────────────────────────
# All percentages are DECIMALS (0.05 = 5%) to match Excel cell format.

SCENARIOS = {

    'default': {
        '_description': '700/day, 7-day, 5% repeat, 80% CBC+Diff + 20% RET, 2 startups, 2 QC runs',
        'daily_volume':             700,
        'days_per_week':            7,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  2,
        'repeat_rate':              0.05,
        'pct_cbc_diff':             0.80,
        'pct_cbc_diff_ret':         0.20,
        'instruments':              ['XN'],
    },

    'cbc_diff_only': {
        '_description': '700/day, 7-day, 5% repeat, 100% CBC+Diff — matches known Excel baseline (SULFOLYSER expect 29)',
        'daily_volume':             700,
        'days_per_week':            7,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  2,
        'repeat_rate':              0.05,
        'pct_cbc_diff':             1.0,
        'instruments':              ['XN'],
    },

    'full_mix': {
        '_description': 'Mixed test profile — CBC/Diff/RET/PLT-F/WPC/LowWBC all active',
        'daily_volume':             500,
        'days_per_week':            5,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  1,
        'repeat_rate':              0.03,
        'pct_cbc_only':             0.10,
        'pct_cbc_diff':             0.55,
        'pct_cbc_diff_ret':         0.15,
        'pct_plt_f':                0.05,
        'pct_wpc':                  0.05,
        'pct_low_wbc':              0.10,
        'bf_monthly':               50,
        'instruments':              ['XN'],
    },

    'multi_module': {
        '_description': 'XN3100-111 via model_code field — 2 analyzers + 1 SP-50',
        'daily_volume':             700,
        'days_per_week':            7,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  1,
        'repeat_rate':              0.05,
        'pct_cbc_diff':             1.0,
        'model_code':               'XN3100-111',
        'instruments':              ['XN'],
    },

    'system_code_as_instrument': {
        '_description': 'XN3000-201-BPR passed directly as instrument code — auto-resolved to 2×XN + 1×SP-50',
        'daily_volume':             700,
        'days_per_week':            7,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  1,
        'repeat_rate':              0.05,
        'pct_cbc_diff':             1.0,
        'instruments':              ['XN3000-201-BPR'],   # unrecognised → SystemConfig lookup
    },

    'low_volume': {
        '_description': '50/day, 5-day — minimal lab; tests pack-size step-down logic',
        'daily_volume':             50,
        'days_per_week':            5,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  1,
        'repeat_rate':              0.02,
        'pct_cbc_diff':             1.0,
        'instruments':              ['XN'],
    },

    'with_dc1': {
        '_description': '200/day, 10% morphology review rate — DC-1 smart cards',
        'daily_volume':             200,
        'days_per_week':            5,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  1,
        'repeat_rate':              0.05,
        'pct_cbc_diff':             1.0,
        'pct_review_rate':          0.10,
        'dc1_review_rate_pct':      10.0,
        'instruments':              ['XN', 'DC-1 PPA'],
    },


    'coag_cn3000': {
        '_description': 'CN-3000 full coag menu — FVL, AT (Default), Heparin, Protein C, A2AP, Plas, Anti-Xa (Hep+Apix)',
        '_endpoint': '/api/v1/calculate/coag',
        'analyser_code': 'CN-3000',
        'days_per_week': 7,
        'at_size': 'Default',
        'refrigerate_qc': False,
        'coag_assays': {
            'fvl':            {'annual_workload': 200, 'repeat_rate': 0.05, 'qc_per_day': 3},
            'at':             {'annual_workload': 500, 'repeat_rate': 0.05, 'qc_per_day': 3},
            'heparin':        {'annual_workload': 300, 'repeat_rate': 0.05, 'qc_per_day': 2},
            'protein_c':      {'annual_workload': 100, 'repeat_rate': 0.05, 'qc_per_day': 2},
            'a2_antiplasmin': {'annual_workload': 150, 'repeat_rate': 0.05, 'qc_per_day': 2},
            'plasminogen':    {'annual_workload': 120, 'repeat_rate': 0.05, 'qc_per_day': 2},
            'antixa_heparin': {'annual_workload': 400, 'repeat_rate': 0.05, 'qc_per_day': 2},
            'antixa_apixaban':{'annual_workload': 200, 'repeat_rate': 0.05, 'qc_per_day': 2},
        },
    },

    'coag_cs5100': {
        '_description': 'CS-5100 — uses 5L Clean II, no cuvettes; AT Large size selected',
        '_endpoint': '/api/v1/calculate/coag',
        'analyser_code': 'CS-5100',
        'days_per_week': 5,
        'at_size': 'Large',
        'refrigerate_qc': True,
        'coag_assays': {
            'at':      {'annual_workload': 800, 'repeat_rate': 0.05, 'qc_per_day': 3},
            'heparin': {'annual_workload': 600, 'repeat_rate': 0.05, 'qc_per_day': 2},
            'antixa_heparin': {'annual_workload': 400, 'repeat_rate': 0.05, 'qc_per_day': 2},
        },
    },

    'coag_heparin_only': {
        '_description': 'Minimal coag — Heparin monitoring only on CN-3000',
        '_endpoint': '/api/v1/calculate/coag',
        'analyser_code': 'CN-3000',
        'days_per_week': 7,
        'coag_assays': {
            'heparin': {'annual_workload': 1200, 'repeat_rate': 0.03, 'qc_per_day': 2},
        },
    },

    'combined_xn_coag': {
        '_description': 'XN hematology + CN-3000 coagulation in one call',
        'daily_volume': 500,
        'days_per_week': 5,
        'repeat_rate': 0.05,
        'pct_cbc_diff': 1.0,
        'instruments': ['XN'],
        'analyser_code': 'CN-3000',
        'coag_assays': {
            'fvl':    {'annual_workload': 100, 'repeat_rate': 0.05, 'qc_per_day': 3},
            'heparin':{'annual_workload': 200, 'repeat_rate': 0.05, 'qc_per_day': 2},
            'antixa_heparin': {'annual_workload': 150, 'repeat_rate': 0.05, 'qc_per_day': 2},
        },
    },
    'salesforce_sim': {
        '_description': 'Simulates a Salesforce CPQ payload with opportunity metadata',
        'daily_volume':             350,
        'days_per_week':            5,
        'controls_per_day':         2,
        'startup_shutdown_cycles':  1,
        'repeat_rate':              0.04,
        'pct_cbc_diff':             0.70,
        'pct_cbc_diff_ret':         0.20,
        'pct_plt_f':                0.10,
        'instruments':              ['XN'],
        'opportunity_id':           'OPP-00123456',
        'quote_id':                 'Q-2025-789',
        'account_name':             'General Hospital Lab',
    },
}


# ── Output formatting ─────────────────────────────────────────────────────────

# Keys that mirror the XLSM OUTPUT_CELLS (in order)
XLSM_OUTPUT_KEYS = [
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

SEP  = '=' * 60
SEP2 = '-' * 60


def print_response(payload: dict, response_json: dict, status: int, elapsed_s: float):
    print(f'\n{SEP}')
    print(f'  OpEx API Response  —  HTTP {status}  ({elapsed_s*1000:.0f} ms)')
    print(SEP)

    if status != 200:
        print(f'\n  ERROR: {json.dumps(response_json, indent=2)}')
        return

    meta   = response_json.get('_meta', {})
    detail = response_json.get('_detail', {})

    # ── Summary ──────────────────────────────────────────────────────────────
    print(f'\n  Account:      {meta.get("account_name") or "(not set)"}')
    print(f'  Opportunity:  {meta.get("opportunity_id") or "(not set)"}')
    print(f'  Quote:        {meta.get("quote_id") or "(not set)"}')
    if meta.get('daily_volume'):
        print(f'  Daily volume: {meta.get("daily_volume"):,.0f}  |  '
              f'{meta.get("days_per_week")} days/wk  |  '
              f'Annual total: {meta.get("annual_total"):,.0f} tests')
        print(f'  Instruments:  {", ".join(meta.get("instruments", []))}')
    if meta.get('analyser_code'):
        print(f'  Coag analyser:{meta["analyser_code"]}  '
              f'AT size={meta.get("at_size","Default")}  '
              f'days/wk={meta.get("days_per_week",7)}')
    if meta.get('model_code'):
        print(f'  Model code:   {meta["model_code"]}  '
              f'({meta.get("num_analyzers", 1)} analyzer(s), '
              f'{meta.get("num_sp50", 0)} SP-50)')
    if meta.get('warnings'):
        for w in meta['warnings']:
            print(f'  ⚠ {w}')
    print(f'  Calc time:    {meta.get("elapsed_ms")} ms')

    # ── XLSM-compatible output ────────────────────────────────────────────────
    print(f'\n{SEP2}')
    print(f'  {"Reagent / Consumable":<28s}  {"Packs":>6}  {"Pack mL":>9}  {"Annual mL":>12}')
    print(SEP2)
    any_output = False
    for key in XLSM_OUTPUT_KEYS:
        qty = response_json.get(key, 0)
        d   = detail.get(key, {})
        if qty and qty > 0:
            any_output = True
            pack_vol   = d.get('pack_vol_ml')
            annual_ml  = d.get('annual_ml')
            min_flag   = ' ⚠min' if d.get('min_enforced') else ''
            vol_str    = f'{pack_vol:>9,.0f}' if pack_vol else '         —'
            ml_str     = f'{annual_ml:>12,.1f}' if annual_ml else '            —'
            print(f'  {key:<28s}  {qty:>6}{min_flag:<5}  {vol_str}  {ml_str}')
    if not any_output:
        print('  (no XN/hematology quantities calculated)')
    print(SEP2)

    # ── Coag SKU output ───────────────────────────────────────────────────────
    coag_items = {k: v for k, v in detail.items()
                  if k.startswith('SAI_') or (not k.startswith('_') and k in response_json
                     and k not in XLSM_OUTPUT_KEYS and response_json[k] > 0)}
    if coag_items:
        print(f'\n  {"SAI SKU":<22}  {"Product":<42}  Packs')
        print(f'  {"-"*22}  {"-"*42}  -----')
        for sku, d in sorted(coag_items.items()):
            packs = d.get('packs', 0)
            name  = d.get('product_name', sku)[:41]
            if packs > 0:
                print(f'  {sku:<22}  {name:<42}  {packs:>4}')
        print()

    # ── Raw JSON for debugging ────────────────────────────────────────────────
    print(f'\n  Raw JSON (payload sent):')
    clean = {k: v for k, v in payload.items() if not k.startswith('_')}
    print('  ' + json.dumps(clean, indent=2).replace('\n', '\n  '))
    print()


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description='OpEx Calculator API test helper')
    parser.add_argument('--url',      default='http://127.0.0.1:5000',
                        help='Base URL of the Flask app (default: http://127.0.0.1:5000)')
    parser.add_argument('--key',      default='opex-dev-key-2025',
                        help='API key (default: opex-dev-key-2025)')
    parser.add_argument('--scenario', default='default',
                        help='Scenario name from SCENARIOS dict (default: default)')
    parser.add_argument('--model',    default=None,
                        help='System model code, e.g. XN2000-201-BPR — runs default scenario with that model')
    parser.add_argument('--json',     default=None,
                        help='Raw JSON payload string — overrides --scenario completely')
    parser.add_argument('--list',     action='store_true',
                        help='List all available scenarios and exit')
    parser.add_argument('--health',   action='store_true',
                        help='Just hit /api/v1/health and exit')
    parser.add_argument('--schema',   action='store_true',
                        help='Print /api/v1/schema and exit')
    args = parser.parse_args()

    base = args.url.rstrip('/')

    # ── --list ────────────────────────────────────────────────────────────────
    if args.list:
        print('\nAvailable scenarios:')
        for name, s in SCENARIOS.items():
            print(f'  {name:<20s}  {s.get("_description", "")}')
        print()
        return

    # ── --health ──────────────────────────────────────────────────────────────
    if args.health:
        r = requests.get(f'{base}/api/v1/health', timeout=10)
        print(f'\nHealth  HTTP {r.status_code}:')
        try:
            print(json.dumps(r.json(), indent=2))
        except Exception:
            print(r.text[:500] or '(empty response)')
            if r.status_code == 404:
                print('\n  → 404 means the API blueprint is not registered.')
                print('  → Make sure app/__init__.py imports and registers api_bp.')
        return

    # ── --schema ──────────────────────────────────────────────────────────────
    if args.schema:
        r = requests.get(f'{base}/api/v1/schema',
                         headers={'X-API-Key': args.key}, timeout=10)
        print(f'\nSchema  HTTP {r.status_code}:')
        try:
            print(json.dumps(r.json(), indent=2))
        except Exception:
            print(r.text[:500] or '(empty response)')
        return

    # ── --json  (raw payload override) ───────────────────────────────────────
    if args.json:
        try:
            payload = json.loads(args.json)
        except json.JSONDecodeError as e:
            sys.exit(f'Invalid JSON: {e}')
        endpoint = f'{base}/api/v1/calculate'
        print(f'\nCustom JSON payload')
        print(f'Endpoint : {endpoint}')

    # ── --model  (quick model-code lookup) ────────────────────────────────────
    elif args.model:
        scenario = dict(SCENARIOS['cbc_diff_only'])
        scenario.pop('_description', None)
        scenario['instruments'] = [args.model]
        payload  = scenario
        endpoint = f'{base}/api/v1/calculate'
        print(f'\nModel    : {args.model}')
        print(f'Endpoint : {endpoint}')
        print(f'Desc     : SystemConfig lookup for {args.model} (using cbc_diff_only profile)')

    # ── --scenario  (named scenario) ─────────────────────────────────────────
    else:
        scenario = SCENARIOS.get(args.scenario)
        if scenario is None:
            sys.exit(f"Unknown scenario '{args.scenario}'. Use --list to see options.")
        payload  = {k: v for k, v in scenario.items() if not k.startswith('_')}
        endpoint = f'{base}{scenario.get("_endpoint", "/api/v1/calculate")}'
        print(f'\nScenario : {args.scenario}')
        print(f'Endpoint : {endpoint}')
        print(f'Desc     : {scenario.get("_description", "")}')

    try:
        import time
        t0 = time.time()
        r = requests.post(
            endpoint,
            json=payload,
            headers={
                'X-API-Key':    args.key,
                'Content-Type': 'application/json',
            },
            timeout=30,
        )
        elapsed = time.time() - t0
    except requests.ConnectionError:
        sys.exit(f'\nCould not connect to {base} — is the Flask app running?')
    except requests.Timeout:
        sys.exit('\nRequest timed out after 30 seconds.')

    try:
        response_json = r.json()
    except ValueError:
        print(f'HTTP {r.status_code} — non-JSON response:')
        print(r.text[:500])
        return

    print_response(payload, response_json, r.status_code, elapsed)


if __name__ == '__main__':
    main()
