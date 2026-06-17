#!/usr/bin/env python3
"""
sf_writeback_test.py
~~~~~~~~~~~~~~~~~~~~

Test that we can update Apttus_Config2__LineItem__c.Apttus_Config2__Quantity__c
records in the sandbox.

What it does:
    1. Loads all line items from a configuration (same query as sf_test.py).
    2. Finds all Reagents and Consumables where Qty = 0.
    3. DRY RUN by default: prints what would change.
    4. With --apply: writes Qty=100 to each, then reads back to verify.
    5. Writes an audit file you can use to reverse the changes.

Safety:
    - DRY RUN is the default. Nothing changes without --apply.
    - --apply prompts for confirmation before writing.
    - Every change logged to writeback_audit_<timestamp>.json with old + new
      values, so you can manually reverse with --revert.

Typical usage:
    # Step 1: see what would change (default, no risk)
    python sf_writeback_test.py a38TP000008rCuTYAU

    # Step 2: actually write the changes
    python sf_writeback_test.py a38TP000008rCuTYAU --apply

    # Step 3 (if needed): undo using the audit file
    python sf_writeback_test.py a38TP000008rCuTYAU --revert writeback_audit_2026-05-01_*.json
"""
import argparse
import json
import os
import sys
from datetime import datetime

try:
    from dotenv import load_dotenv
except ImportError:
    sys.exit("Missing dependency. Run: pip install python-dotenv simple-salesforce")

try:
    from simple_salesforce import Salesforce, SalesforceError
    from simple_salesforce.exceptions import SalesforceAuthenticationFailed
except ImportError:
    sys.exit("Missing dependency. Run: pip install simple-salesforce")


# ---------------------------------------------------------------------------
# Auth (copy of sf_test.get_sf so this script is self-contained)
# ---------------------------------------------------------------------------

def get_sf() -> Salesforce:
    load_dotenv()
    username = os.getenv('SF_USERNAME')
    password = os.getenv('SF_PASSWORD')
    token    = os.getenv('SF_SECURITY_TOKEN')
    domain   = os.getenv('SF_DOMAIN', 'test')
    if not all((username, password, token)):
        sys.exit("Missing SF_USERNAME, SF_PASSWORD, or SF_SECURITY_TOKEN in .env")
    try:
        return Salesforce(username=username, password=password,
                          security_token=token, domain=domain)
    except SalesforceAuthenticationFailed as e:
        sys.exit(f"Auth failed: {e}")


# ---------------------------------------------------------------------------
# simple revert back to 0 if it is 100 
# ---------------------------------------------------------------------------

def cmd_simple_revert(sf, config_id, target_qty, skip_confirm):
    """
    Simple revert: find all Reagent/Consumable lines currently at target_qty
    and set them back to 0. Only safe if you're certain the test was the
    only thing that set those records to target_qty.
    """
    soql = (
        "SELECT Id, APTS_ProductType__c, APTS_CustomLineItem__c "
        "FROM Apttus_Config2__LineItem__c "
        f"WHERE Apttus_Config2__ConfigurationId__c = '{config_id}' "
        "AND APTS_ProductType__c IN ('Reagents','Consumables','Reagent','Consumable') "
        f"AND Apttus_Config2__Quantity__c = {target_qty}"
    )
    res = sf.query_all(soql)
    candidates = res.get('records', [])

    print(f"\nSimple revert:")
    print(f"  Config:     {config_id}")
    print(f"  Found:      {len(candidates)} records currently at qty={target_qty}")
    print(f"  Action:     set each back to 0")
    if not candidates:
        print("Nothing to do.")
        return

    if not skip_confirm:
        ans = input(f"Type 'yes' to set {len(candidates)} records to 0: ").strip().lower()
        if ans != 'yes':
            return

    updates = [{'Id': r['Id'], 'Apttus_Config2__Quantity__c': 0} for r in candidates]
    results = update_quantities(sf, updates)
    successes = sum(1 for r in results if r.get('success'))
    print(f"Reverted {successes}/{len(updates)} records to 0")


# ---------------------------------------------------------------------------
# Load candidates: Reagents/Consumables with Qty=0
# ---------------------------------------------------------------------------

def find_candidates(sf, config_id):
    """
    Return list of LineItems where APTS_ProductType__c IN ('Reagents',
    'Consumables', 'Reagent', 'Consumable') AND Quantity__c = 0.
    """
    soql = (
        "SELECT Id, APTS_ProductType__c, APTS_CustomLineItem__c, "
        "Apttus_Config2__Quantity__c "
        "FROM Apttus_Config2__LineItem__c "
        f"WHERE Apttus_Config2__ConfigurationId__c = '{config_id}' "
        "AND APTS_ProductType__c IN ('Reagents','Consumables','Reagent','Consumable') "
        "AND Apttus_Config2__Quantity__c = 0 "
        "ORDER BY APTS_ProductType__c, APTS_CustomLineItem__c"
    )
    try:
        res = sf.query_all(soql)
    except SalesforceError as e:
        sys.exit(f"Candidate query failed: {e}")
    return res.get('records', [])


# ---------------------------------------------------------------------------
# Bulk update via Composite Collections (up to 200 records per call)
# ---------------------------------------------------------------------------

def update_quantities(sf, updates):
    """
    updates: list of dicts each containing {'Id': ..., 'Apttus_Config2__Quantity__c': N}
    Returns: list of {id, success, errors} from Salesforce.
    """
    results = []
    BATCH = 200
    for i in range(0, len(updates), BATCH):
        chunk = updates[i:i + BATCH]
        payload = {
            'allOrNone': False,
            'records':   [{'attributes': {'type': 'Apttus_Config2__LineItem__c'}, **rec}
                          for rec in chunk],
        }
        try:
            resp = sf.restful('composite/sobjects/', method='PATCH',
                              json=payload)
            results.extend(resp)
        except SalesforceError as e:
            sys.exit(f"Batch update failed: {e}")
    return results


# ---------------------------------------------------------------------------
# Verify by reading back
# ---------------------------------------------------------------------------

def read_back(sf, line_ids):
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
# Dry run
# ---------------------------------------------------------------------------

def cmd_dry_run(sf, config_id, target_qty):
    candidates = find_candidates(sf, config_id)

    print(f"\nConfig:        {config_id}")
    print(f"Candidates:    {len(candidates)} line(s) with Qty=0")
    print(f"Mode:          DRY RUN (no changes will be made)")
    print(f"Target qty:    {target_qty}\n")

    if not candidates:
        print("No candidates found. Nothing to do.")
        return

    print(f"{'#':<3} {'Type':<12} {'Item':<14} {'Old Qty':>8} -> {'New Qty':>8}  {'Line Id'}")
    print('-' * 90)
    for i, rec in enumerate(candidates, 1):
        ptype = rec.get('APTS_ProductType__c', '')
        item  = rec.get('APTS_CustomLineItem__c', '') or '(blank)'
        old   = rec.get('Apttus_Config2__Quantity__c', 0)
        print(f"{i:<3} {ptype:<12} {item:<14} {old:>8} -> {target_qty:>8}  {rec['Id']}")

    print()
    print("To actually apply these changes, re-run with --apply")


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------

def cmd_apply(sf, config_id, target_qty, skip_confirm):
    candidates = find_candidates(sf, config_id)
    print(f"\nConfig:        {config_id}")
    print(f"Candidates:    {len(candidates)} line(s) with Qty=0")
    print(f"Target qty:    {target_qty}")
    if not candidates:
        print("\nNo candidates found. Nothing to do.")
        return

    if not skip_confirm:
        ans = input(f"\nThis will UPDATE {len(candidates)} records in Salesforce. "
                    f"Type 'yes' to proceed: ").strip().lower()
        if ans != 'yes':
            print("Aborted.")
            return

    # ---- Snapshot old values into audit file ----
    timestamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    audit_path = f'writeback_audit_{timestamp}.json'
    audit = {
        'timestamp':      timestamp,
        'config_id':      config_id,
        'target_qty':     target_qty,
        'records':        [
            {
                'Id':        r['Id'],
                'product_type': r.get('APTS_ProductType__c'),
                'item_code':    r.get('APTS_CustomLineItem__c'),
                'old_qty':      r.get('Apttus_Config2__Quantity__c'),
                'new_qty':      target_qty,
            }
            for r in candidates
        ],
    }
    with open(audit_path, 'w') as f:
        json.dump(audit, f, indent=2, default=str)
    print(f"\nAudit file written: {audit_path}")
    print("(Save this — needed for --revert)")

    # ---- Build update payload ----
    updates = [
        {'Id': r['Id'], 'Apttus_Config2__Quantity__c': target_qty}
        for r in candidates
    ]

    print(f"\nWriting {len(updates)} updates...")
    results = update_quantities(sf, updates)

    successes = [r for r in results if r.get('success')]
    failures  = [r for r in results if not r.get('success')]
    print(f"  Succeeded: {len(successes)}")
    print(f"  Failed:    {len(failures)}")
    for f_ in failures[:5]:
        print(f"    {f_.get('id')}: {f_.get('errors')}")

    # ---- Read back to verify ----
    print(f"\nReading back to verify...")
    actual = read_back(sf, [r['Id'] for r in candidates])

    matched, mismatched = 0, []
    for rec in candidates:
        new_actual = actual.get(rec['Id'])
        if new_actual == target_qty:
            matched += 1
        else:
            mismatched.append((rec, new_actual))

    print(f"  Verified at target qty: {matched}/{len(candidates)}")
    if mismatched:
        print(f"  MISMATCHES ({len(mismatched)}):")
        for rec, actual_val in mismatched[:10]:
            print(f"    {rec['Id']}  expected={target_qty}  actual={actual_val}")

    print(f"\nAudit file: {audit_path}")
    if matched == len(candidates):
        print(f"To revert: python sf_writeback_test.py {config_id} --revert {audit_path}")


# ---------------------------------------------------------------------------
# Revert
# ---------------------------------------------------------------------------

def cmd_revert(sf, config_id, audit_path, skip_confirm):
    if not os.path.isfile(audit_path):
        sys.exit(f"Audit file not found: {audit_path}")
    with open(audit_path) as f:
        audit = json.load(f)

    if audit.get('config_id') != config_id:
        sys.exit(f"Audit file is for config {audit.get('config_id')}, "
                 f"not {config_id}. Refusing to apply.")

    records = audit.get('records', [])
    print(f"\nRevert plan:")
    print(f"  Audit file: {audit_path}")
    print(f"  Records to revert: {len(records)}")
    print(f"  Each record will have Quantity restored to its pre-change value.\n")

    if not skip_confirm:
        ans = input(f"Type 'yes' to revert: ").strip().lower()
        if ans != 'yes':
            print("Aborted.")
            return

    updates = [
        {'Id': r['Id'], 'Apttus_Config2__Quantity__c': r['old_qty']}
        for r in records
    ]
    print(f"Writing {len(updates)} reverts...")
    results = update_quantities(sf, updates)
    successes = sum(1 for r in results if r.get('success'))
    print(f"  Succeeded: {successes}/{len(updates)}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('config_id',
                    help='Apttus_Config2__ProductConfiguration__c.Id (the read source — '
                         'usually the Finalized snapshot for testing)')
    ap.add_argument('--apply',  action='store_true',
                    help='Actually write the changes (default is dry run)')
    ap.add_argument('--qty',    type=int, default=100,
                    help='Quantity to set (default: 100)')
    ap.add_argument('--revert', metavar='AUDIT_FILE',
                    help='Revert a previous --apply run using its audit JSON')
    ap.add_argument('--yes',    action='store_true',
                    help='Skip the confirmation prompt')
    ap.add_argument('--simple-revert', action='store_true',
                    help='Set everything currently at --qty back to 0 '
                         '(no audit file needed; assumes test value is unique)')

    args = ap.parse_args()


    sf = get_sf()

    if args.revert:
        cmd_revert(sf, args.config_id, args.revert, args.yes)
    elif args.simple_revert:
        cmd_simple_revert(sf, args.config_id, args.qty, args.yes)
    elif args.apply:
        cmd_apply(sf, args.config_id, args.qty, args.yes)
    else:
        cmd_dry_run(sf, args.config_id, args.qty)


if __name__ == '__main__':
    main()
