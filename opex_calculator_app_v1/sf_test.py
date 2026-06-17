#!/usr/bin/env python3
"""
sf_test.py
~~~~~~~~~~

CLI for testing Salesforce SOQL queries against the sandbox, ahead of
wiring them into sf_opex_client.SalesforceOpExClient.

Reads credentials from .env (gitignored). Run `python sf_test.py --help`
to see all subcommands. Typical first session:

    python sf_test.py whoami
    python sf_test.py list-proposals --limit 10
    python sf_test.py list-configs --proposal-id <ProposalId>
    python sf_test.py config <ConfigId> --lines
    python sf_test.py describe Apttus_Config2__ProductAttributeValue__c
    python sf_test.py soql "SELECT Id, Name FROM Account LIMIT 3"
"""
import argparse
import json
import os
import sys
from typing import Any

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
# Auth
# ---------------------------------------------------------------------------

def get_sf() -> Salesforce:
    """Build a Salesforce client from .env credentials."""
    load_dotenv()
    username = os.getenv('SF_USERNAME')
    password = os.getenv('SF_PASSWORD')
    token    = os.getenv('SF_SECURITY_TOKEN')
    domain   = os.getenv('SF_DOMAIN', 'test')

    missing = [k for k, v in (
        ('SF_USERNAME', username),
        ('SF_PASSWORD', password),
        ('SF_SECURITY_TOKEN', token),
    ) if not v]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)}")

    try:
        return Salesforce(
            username=username,
            password=password,
            security_token=token,
            domain=domain,
        )
    except SalesforceAuthenticationFailed as e:
        sys.exit(f"Auth failed: {e}\n\n"
                 "Check (in this order):\n"
                 "  1. SF_USERNAME has the sandbox suffix (e.g. ...@sysmex.com.syssfdev)\n"
                 "  2. SF_PASSWORD is the sandbox password (may differ from prod)\n"
                 "  3. SF_SECURITY_TOKEN is current — reset via sandbox UI if unsure\n"
                 "  4. Profile has 'API Enabled' permission\n"
                 "  5. Login IP Ranges on profile aren't blocking your IP")


# ---------------------------------------------------------------------------
# Pretty printing
# ---------------------------------------------------------------------------

def pjson(obj: Any) -> None:
    """Pretty-print JSON, dropping the verbose Salesforce 'attributes' key."""
    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k != 'attributes'}
        if isinstance(o, list):
            return [strip(x) for x in o]
        return o
    print(json.dumps(strip(obj), indent=2, default=str))


def hr(title: str = "") -> None:
    print(f"\n{'-' * 70}")
    if title:
        print(title)
        print('-' * 70)


# ---------------------------------------------------------------------------
# whoami
# ---------------------------------------------------------------------------

def cmd_whoami(_args) -> None:
    sf = get_sf()
    username = os.getenv('SF_USERNAME')

    res = sf.query(
        "SELECT Id, Username, Name, Email, Profile.Name, UserRole.Name, "
        "TimeZoneSidKey, IsActive "
        f"FROM User WHERE Username = '{username}'"
    )
    if res.get('totalSize', 0) == 0:
        sys.exit("Authenticated, but no User record matched SF_USERNAME. "
                 "Check the sandbox suffix on the username.")

    user = res['records'][0]
    print(f"Instance:   https://{sf.sf_instance}")
    print(f"User:       {user['Name']} <{user['Email']}>")
    print(f"Username:   {user['Username']}")
    print(f"User Id:    {user['Id']}")
    print(f"Profile:    {(user.get('Profile') or {}).get('Name', 'n/a')}")
    print(f"Role:       {(user.get('UserRole') or {}).get('Name', 'n/a')}")
    print(f"Active:     {user['IsActive']}")

    org = sf.query("SELECT Id, Name, OrganizationType, IsSandbox, "
                   "InstanceName FROM Organization LIMIT 1")
    if org.get('records'):
        o = org['records'][0]
        print()
        print(f"Org:        {o['Name']}  ({o['OrganizationType']})")
        print(f"Org Id:     {o['Id']}")
        print(f"Instance:   {o.get('InstanceName')}")
        print(f"Sandbox:    {o.get('IsSandbox')}")


# ---------------------------------------------------------------------------
# list-proposals
# ---------------------------------------------------------------------------

def cmd_list_proposals(args) -> None:
    sf = get_sf()
    soql = (
        "SELECT Id, Name, Apttus_Proposal__Account__r.Name, "
        "Apttus_Proposal__Approval_Stage__c, "
        "CreatedDate, LastModifiedDate "
        "FROM Apttus_Proposal__Proposal__c "
        f"ORDER BY LastModifiedDate DESC LIMIT {args.limit}"
    )
    try:
        res = sf.query(soql)
    except SalesforceError as e:
        sys.exit(f"Query failed: {e}\n\n"
                 "If this is a field error, the Apttus Proposal namespace "
                 "may differ in your org. Try:\n"
                 "  python sf_test.py describe Apttus_Proposal__Proposal__c --filter stage")

    print(f"Found {res.get('totalSize', 0)} proposals:\n")
    for r in res.get('records', []):
        acct = (r.get('Apttus_Proposal__Account__r') or {}).get('Name', 'n/a')
        print(f"  {r['Id']}   {r.get('Name')}")
        print(f"    Account:  {acct}")
        print(f"    Stage:    {r.get('Apttus_Proposal__Approval_Stage__c', 'n/a')}")
        print(f"    Modified: {r.get('LastModifiedDate')}")
        print()


# ---------------------------------------------------------------------------
# list-configs
# ---------------------------------------------------------------------------

def cmd_list_configs(args) -> None:
    sf = get_sf()
    where = ""
    if args.proposal_id:
        where = f"WHERE Apttus_Config2__BusinessObjectId__c = '{args.proposal_id}' "
    soql = (
        "SELECT Id, Name, Apttus_Config2__BusinessObjectId__c, "
        "Apttus_Config2__BusinessObjectRefId__c, "
        "Apttus_Config2__Status__c, "
        "Apttus_Config2__VersionNumber__c, "
        "CreatedDate, LastModifiedDate "
        "FROM Apttus_Config2__ProductConfiguration__c "
        f"{where}"
        f"ORDER BY LastModifiedDate DESC LIMIT {args.limit}"
    )
    try:
        res = sf.query(soql)
    except SalesforceError as e:
        sys.exit(f"Query failed: {e}")

    n = res.get('totalSize', 0)
    print(f"Found {n} ProductConfiguration record(s):\n")
    for r in res.get('records', []):
        print(f"  {r['Id']}   v{r.get('Apttus_Config2__VersionNumber__c', '?')}   "
              f"[{r.get('Apttus_Config2__Status__c', '?')}]")
        print(f"    BusinessObject: {r.get('Apttus_Config2__BusinessObjectId__c')}")
        print(f"    Modified:       {r.get('LastModifiedDate')}")
        print()


# ---------------------------------------------------------------------------
# config — THE FIRST QUERY
#
# The LaunchPrototype Visualforce page provides three things to the API:
#   - parentId  = Apttus_Config2__ProductConfiguration__c.Id  (from URL ?id=)
#   - sessionId = current SF user's session token             (auth)
#   - hostUrl   = SF instance URL                             (auth)
#
# Step 1 of any server-side handling: take that configId and verify the
# ProductConfiguration exists, is readable, and grab its metadata —
# including the Proposal it belongs to (BusinessObjectId__c) and its
# Status (must be 'Saved' or 'Finalized' for OpEx to make sense).
# ---------------------------------------------------------------------------

def cmd_config(args) -> None:
    sf = get_sf()
    cfg_id = args.config_id

    # ---- Q1: ProductConfiguration metadata ----
    soql = (
        "SELECT "
        "  Id, "
        "  Name, "
        "  Apttus_Config2__BusinessObjectId__c, "
        "  Apttus_Config2__BusinessObjectRefId__c, "
        "  Apttus_Config2__Status__c, "
        "  Apttus_Config2__EffectiveDate__c, "
        "  Apttus_Config2__VersionNumber__c, "
        "  CreatedDate, LastModifiedDate, "
        "  CreatedBy.Name, LastModifiedBy.Name "
        "FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Id = '{cfg_id}'"
    )
    hr(f"[Q1] ProductConfiguration  Id = {cfg_id}")
    print(soql + "\n")
    try:
        res = sf.query(soql)
    except SalesforceError as e:
        sys.exit(f"Query failed: {e}")

    if res.get('totalSize', 0) == 0:
        sys.exit(f"No ProductConfiguration found with Id = {cfg_id}\n"
                 "Try `python sf_test.py list-configs --limit 10` to find a real Id.")

    pjson(res['records'][0])

    if not args.lines:
        return

    # ---- Q2: Line Items belonging to this Configuration ----
    soql_li = (
        "SELECT "
        "  Id, Name, "
        "  Apttus_Config2__LineNumber__c, "
        "  Apttus_Config2__LineType__c, "
        "  Apttus_Config2__ParentBundleNumber__c, "
        "  Apttus_Config2__ProductId__c, "
        "  Apttus_Config2__ProductId__r.Name, "
        "  Apttus_Config2__ProductId__r.ProductCode, "
        "  Apttus_Config2__Quantity__c, "
        "  Apttus_Config2__PricingStatus__c "
        "FROM Apttus_Config2__LineItem__c "
        f"WHERE Apttus_Config2__ConfigurationId__c = '{cfg_id}' "
        "ORDER BY Apttus_Config2__LineNumber__c "
        "LIMIT 200"
    )
    hr(f"[Q2] Line Items for {cfg_id}")
    print(soql_li + "\n")
    try:
        res_li = sf.query(soql_li)
    except SalesforceError as e:
        print(f"Line items query failed: {e}")
        return

    print(f"Found {res_li.get('totalSize', 0)} line item(s):\n")
    for li in res_li.get('records', []):
        prod = li.get('Apttus_Config2__ProductId__r') or {}
        print(f"  Line {li.get('Apttus_Config2__LineNumber__c')}: "
              f"{prod.get('ProductCode')} - {prod.get('Name')}")
        print(f"    Type:   {li.get('Apttus_Config2__LineType__c')}")
        print(f"    Bundle: {li.get('Apttus_Config2__ParentBundleNumber__c')}")
        print(f"    Qty:    {li.get('Apttus_Config2__Quantity__c')}")
        print(f"    Status: {li.get('Apttus_Config2__PricingStatus__c')}")
        print(f"    Id:     {li['Id']}")
        print()


# ---------------------------------------------------------------------------
# describe — invaluable for finding the real PAV field names
# ---------------------------------------------------------------------------

def cmd_describe(args) -> None:
    sf = get_sf()
    obj_name = args.object_name
    try:
        d = getattr(sf, obj_name).describe()
    except Exception as e:
        sys.exit(f"Describe failed for '{obj_name}': {e}")

    print(f"Object:     {d['name']}  (label: {d['label']})")
    print(f"Custom:     {d.get('custom')}")
    print(f"Updateable: {d.get('updateable')}")
    print(f"Total fields: {len(d['fields'])}")
    if args.filter:
        flt = args.filter.lower()
        fields = [f for f in d['fields']
                  if flt in f['name'].lower() or flt in (f.get('label') or '').lower()]
        print(f"Matching '{args.filter}': {len(fields)}")
    else:
        fields = d['fields']
    print()
    for f in fields:
        req = "" if f.get('nillable') else " [required]"
        print(f"  {f['name']:<55} {f['type']:<14} {f.get('label')}{req}")


# ---------------------------------------------------------------------------
# soql — ad-hoc query
# ---------------------------------------------------------------------------

def cmd_soql(args) -> None:
    sf = get_sf()
    try:
        res = sf.query_all(args.query)
    except SalesforceError as e:
        sys.exit(f"Query failed: {e}")
    print(f"Total: {res.get('totalSize', 0)} record(s)\n")
    pjson(res.get('records', []))




# ---------------------------------------------------------------------------
# Schema helpers
# ---------------------------------------------------------------------------

def _custom_field_names(sf, object_name: str) -> list:
    """
    Return all CUSTOM field API names plus Id and Name on an object.
    Used to build SELECT lists dynamically — works around FIELDS(CUSTOM)'s
    200-row limit and adapts to whatever custom fields a given org has.
    """
    try:
        desc = getattr(sf, object_name).describe()
    except Exception as e:
        sys.exit(f"Describe failed for '{object_name}': {e}")
    out = ['Id', 'Name']
    for f in desc['fields']:
        if f.get('custom') and f['name'] not in out:
            out.append(f['name'])
    return out


# ---------------------------------------------------------------------------
# Line-item fallback chain
#
# Apttus stores line data in different places depending on cart lifecycle:
#
#   Strategy 1: Saved cart on the user's current config
#               -> the new-quote path (user just added products)
#
#   Strategy 2: Most recent Finalized sibling on the same Proposal
#               -> the recalculation path (Saved cart cleared after
#                  Finalize cloned the lines into a snapshot)
#
# Reads fall back through these in order. The write target is always the
# user's Saved cart (config_id passed in), so OpEx results land where the
# user is looking.
# ---------------------------------------------------------------------------

def _load_line_items_with_fallback(sf, config_id, proposal_id, verbose=False):
    """
    Walk through possible line-item sources for an OpEx calculation.

    Pulls the org-specific custom fields used to discriminate row types:
      - APTS_ProductType__c   : 'Bundle' | 'Instrument' | 'Assay' | 'Reagent' | 'Consumable' | ...
      - APTS_CustomLineItem__c : product code/instrument number/assay name (semantics vary by ProductType)
      - APTS_QuickQuoteNum__c  : on the parent ProductConfiguration; bundle grouping key

    Returns:
        (line_items, source_label, source_config_id, is_recalculation)
    """
    base_select = (
        "SELECT Id, Name, "
        "Apttus_Config2__LineNumber__c, "
        "Apttus_Config2__LineType__c, "
        "Apttus_Config2__ParentBundleNumber__c, "
        "Apttus_Config2__ProductId__c, "
        "Apttus_Config2__ProductId__r.Name, "
        "Apttus_Config2__ProductId__r.ProductCode, "
        "Apttus_Config2__ProductId__r.Family, "
        "Apttus_Config2__ProductId__r.Description, "
        "Apttus_Config2__Quantity__c, "
        "Apttus_Config2__PricingStatus__c, "
        # ---- Sysmex custom discriminator fields ----
        "APTS_ProductType__c, "
        "APTS_CustomLineItem__c, "
        # ---- PAV via relationship (assay-level inputs live here) ----
        "Apttus_Config2__AttributeValueId__c, "
        "Apttus_Config2__AttributeValueId__r.APTS_DaysWeek__c, "
        "Apttus_Config2__AttributeValueId__r.Hours_Day__c, "
        "Apttus_Config2__AttributeValueId__r.APTS_BackupUnit__c, "
        "Apttus_Config2__AttributeValueId__r.Annual_Workload__c, "
        "Apttus_Config2__AttributeValueId__r.Repeat_Rerun__c, "
        "Apttus_Config2__AttributeValueId__r.QC_Day_or_QC_Batch__c, "
        "Apttus_Config2__AttributeValueId__r.Calibrations_per_Year__c, "
        "Apttus_Config2__AttributeValueId__r.Batches_per_Year__c, "
        "Apttus_Config2__AttributeValueId__r.Routine_or_Batch_Work__c, "
        "Apttus_Config2__AttributeValueId__r.Shutdowns__c, "
        "Apttus_Config2__AttributeValueId__r.Rinse_Probes__c, "
        "Apttus_Config2__AttributeValueId__r.Run_All_in_Micro_Mode__c, "
        "Apttus_Config2__AttributeValueId__r.Refrigerate_Reagents__c, "
        "Apttus_Config2__AttributeValueId__r.Refrigerate_Routine_QC__c, "
        "Apttus_Config2__AttributeValueId__r.Dade_Hepzyme_Y_N__c, "
        "Apttus_Config2__AttributeValueId__r.HepMonitoring__c, "
        "Apttus_Config2__AttributeValueId__r.QC_Unused_Analyzer__c, "
        "Apttus_Config2__AttributeValueId__r.ReagentSize__c, "
        "Apttus_Config2__AttributeValueId__r.fourmL_Cups_used_for_QC_Deficient_Plasma__c, "
        "Apttus_Config2__AttributeValueId__r.SLD_Mini_Cups_for_QC_Deficient_Plamsa__c "
        "FROM Apttus_Config2__LineItem__c"
    )

    def _try(soql_, label_):
        if verbose:
            hr(f"Trying: {label_}"); print(soql_)
        try:
            res = sf.query_all(soql_)
        except SalesforceError as e:
            if verbose:
                print(f"  -> query failed: {e}")
            return []
        return res.get('records', [])

    # ---- Strategy 1: lines on the current config ----
    label = f"current config {config_id} (Saved cart)"
    soql = f"{base_select} WHERE Apttus_Config2__ConfigurationId__c = '{config_id}' ORDER BY Apttus_Config2__LineNumber__c"
    items = _try(soql, label)
    if items:
        return items, label, config_id, False
    if verbose:
        print(f"  -> 0 records, falling back to Finalized snapshot...")

    # ---- Strategy 2: most-recently-CREATED Finalized sibling ----
    if not proposal_id:
        return [], "(no proposal id; cannot fall back)", None, False

    sib = sf.query(
        "SELECT Id FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Apttus_Config2__BusinessObjectId__c = '{proposal_id}' "
        f"AND Id != '{config_id}' "
        "AND Apttus_Config2__Status__c = 'Finalized' "
        "ORDER BY CreatedDate DESC, LastModifiedDate DESC LIMIT 1"
    )
    if sib.get('totalSize', 0) == 0:
        return [], "(no Finalized siblings found)", None, False

    sib_id = sib['records'][0]['Id']
    label = f"Finalized snapshot {sib_id} (recalculation source)"
    soql = f"{base_select} WHERE Apttus_Config2__ConfigurationId__c = '{sib_id}' ORDER BY Apttus_Config2__LineNumber__c"
    items = _try(soql, label)
    if items:
        return items, label, sib_id, True
    return [], "(Finalized sibling existed but had no lines)", sib_id, True


# ---------------------------------------------------------------------------
# load — pull EVERYTHING needed to feed the OpEx calculator
#
# Walks Config -> LineItems -> PAVs. Displays bundles with their child
# options and all populated PAV fields, so you can see exactly what data
# is available for each analyser line. Use this output to confirm /
# correct the field-name constants in app/api/sf_mapping.py.
# ---------------------------------------------------------------------------

def cmd_load(args) -> None:
    from collections import defaultdict

    sf = get_sf()
    cfg_id = args.config_id

    # ---- Q1: ProductConfiguration metadata ----
    soql_cfg = (
        "SELECT Id, Name, "
        "Apttus_Config2__BusinessObjectId__c, "
        "Apttus_Config2__Status__c, "
        "Apttus_Config2__VersionNumber__c "
        "FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Id = '{cfg_id}'"
    )
    if args.verbose:
        hr("[Q1] ProductConfiguration"); print(soql_cfg)
    res_cfg = sf.query(soql_cfg)
    if res_cfg.get('totalSize', 0) == 0:
        sys.exit(f"No ProductConfiguration found with Id={cfg_id}")
    cfg = res_cfg['records'][0]

    print(f"\nConfig:    {cfg['Name']}  v{cfg.get('Apttus_Config2__VersionNumber__c')}")
    print(f"Status:    {cfg.get('Apttus_Config2__Status__c')}")
    print(f"Proposal:  {cfg.get('Apttus_Config2__BusinessObjectId__c')}")

    # ---- Q2: Line items, walked through fallback chain ----
    line_items, source, source_cfg_id, is_recalc = _load_line_items_with_fallback(
        sf,
        config_id=cfg_id,
        proposal_id=cfg.get('Apttus_Config2__BusinessObjectId__c'),
        verbose=args.verbose,
    )
    if not line_items:
        sys.exit("No line items found in any source. "
                 "Cart may genuinely be empty.")

    print(f"\nRead source:    {source}")
    print(f"Workflow mode:  {'RECALCULATION' if is_recalc else 'NEW QUOTE'}")
    print(f"Read from:      {source_cfg_id}")
    print(f"Write target:   {cfg_id}  (always the Saved cart)")
    if is_recalc and source_cfg_id != cfg_id:
        print()
        print("Note: Lines were read from the Finalized snapshot because the")
        print("      Saved cart is empty. After OpEx runs, results will be")
        print(f"      written to the Saved cart ({cfg_id}), so the user sees")
        print("      a refreshed cart on the screen they're already on.")

    # ---- Organize: group by APTS_ProductType__c ----
    from collections import defaultdict
    by_type = defaultdict(list)
    for li in line_items:
        ptype = (li.get('APTS_ProductType__c') or 'UNKNOWN')
        by_type[ptype].append(li)

    # Group rows into bundles by ParentBundleNumber. The Bundle row itself
    # has no parent; its options/instruments/assays/reagents reference its
    # LineNumber via ParentBundleNumber__c.
    bundles = by_type.get('Bundle', [])
    bundle_by_num = {}
    for b in bundles:
        bnum = b.get('Apttus_Config2__LineNumber__c')
        bundle_by_num[bnum] = {'bundle': b, 'children': []}
    for li in line_items:
        if (li.get('APTS_ProductType__c') or '') == 'Bundle':
            continue
        pnum = li.get('Apttus_Config2__ParentBundleNumber__c')
        if pnum in bundle_by_num:
            bundle_by_num[pnum]['children'].append(li)

    # Type counts header
    print(f"\nLine Items: {len(line_items)} total")
    for t in sorted(by_type):
        print(f"  {t:<20} {len(by_type[t]):>4}")

    # ---- Render: one block per bundle ----
    def _pav(li, key):
        pav = li.get('Apttus_Config2__AttributeValueId__r') or {}
        return pav.get(key)

    def _render_pav_block(li, indent):
        pav = li.get('Apttus_Config2__AttributeValueId__r') or {}
        if not pav:
            return
        populated = [(k, v) for k, v in pav.items()
                     if v not in (None, '', 0, 0.0, False) and k != 'attributes']
        if args.show_empty:
            populated = [(k, v) for k, v in pav.items() if k != 'attributes']
        if not populated:
            return
        print(f"{indent}PAV ({len(populated)} populated):")
        for k, v in sorted(populated):
            print(f"{indent}  {k:<55} {v}")

    for bnum, group in sorted(bundle_by_num.items(),
                              key=lambda kv: (kv[0] is None, kv[0])):
        b = group['bundle']
        bprod = b.get('Apttus_Config2__ProductId__r') or {}
        print(f"\n{'='*70}")
        print(f"BUNDLE   Line {bnum}: {b.get('APTS_CustomLineItem__c') or bprod.get('Name')}")
        print(f"  ProductCode:       {bprod.get('ProductCode')}")
        print(f"  Description:       {bprod.get('Description') or '(none)'}")
        print(f"  Family:            {bprod.get('Family', 'n/a')}")
        print(f"  Qty:               {b.get('Apttus_Config2__Quantity__c')}")
        print(f"  Pricing Status:    {b.get('Apttus_Config2__PricingStatus__c')}")
        print(f"  Bundle Line Id:    {b['Id']}    <-- writeback target for PricingStatus")

        # Group children by ProductType
        children = group['children']
        child_by_type = defaultdict(list)
        for c in children:
            child_by_type[c.get('APTS_ProductType__c') or 'UNKNOWN'].append(c)


        # Render in a meaningful order. Plural forms match this org's
        # APTS_ProductType__c picklist values; singular forms kept as
        # belt-and-braces for orgs that use them.
        for ptype in ('Instrument', 'Assay',
                      'Reagents', 'Reagent',
                      'Consumables', 'Consumable',
                      'Accessory', 'Service', 'UNKNOWN'):
            rows = child_by_type.get(ptype, [])
            if not rows:
                continue
            print(f"\n  -- {len(rows)} {ptype} line(s) --")
            for c in rows:
                cprod = c.get('Apttus_Config2__ProductId__r') or {}
                cli   = c.get('APTS_CustomLineItem__c') or '(blank)'
                desc  = cprod.get('Description') or cprod.get('Name') or '(no name)'
                print(f"    Line {c.get('Apttus_Config2__LineNumber__c')} "
                      f"[{ptype}]  {cli}")
                print(f"      ProductCode:    {cprod.get('ProductCode')}")
                print(f"      Description:    {desc}")
                print(f"      Qty:            {c.get('Apttus_Config2__Quantity__c')}")
                print(f"      Line Id:        {c['Id']}    <-- writeback target")

                if ptype == 'Instrument':
                    print(f"      n_instruments:  {c.get('Apttus_Config2__Quantity__c')}")

                if ptype == 'Assay':
                    print(f"      Annual Workload:    {_pav(c, 'Annual_Workload__c')}")
                    print(f"      Days/Week:          {_pav(c, 'APTS_DaysWeek__c')}")
                    print(f"      Hours/Day:          {_pav(c, 'Hours_Day__c')}")
                    print(f"      Repeat Rate:        {_pav(c, 'Repeat_Rerun__c')}")
                    print(f"      QC/Day or QC/Batch: {_pav(c, 'QC_Day_or_QC_Batch__c')}")
                    print(f"      Calibrations/Year:  {_pav(c, 'Calibrations_per_Year__c')}")
                    print(f"      Batches/Year:       {_pav(c, 'Batches_per_Year__c')}")
                    print(f"      Routine/Batch:      {_pav(c, 'Routine_or_Batch_Work__c')}")
                    print(f"      Backup Unit:        {_pav(c, 'APTS_BackupUnit__c')}")
                    print(f"      Reagent Size:       {_pav(c, 'ReagentSize__c')}")
                    if args.show_empty:
                        _render_pav_block(c, indent='        ')

    print(f"\n{'='*70}")
    print(f"Summary: {len(bundles)} bundle(s), {len(line_items)} total lines")
    instr_count = len(by_type.get('Instrument', []))
    assay_count = len(by_type.get('Assay',      []))
    reag_count  = (len(by_type.get('Reagents', []))    + len(by_type.get('Reagent', [])) +
                   len(by_type.get('Consumables', [])) + len(by_type.get('Consumable', [])))
    print(f"         Instruments: {instr_count}, Assays: {assay_count}, "
          f"Reagent/Consumable: {reag_count}")   
    

# ---------------------------------------------------------------------------
# resolve — Q-number -> ProductConfiguration Id  (step 1 of the test cycle)
# ---------------------------------------------------------------------------

def cmd_resolve(args) -> None:
    """
    Resolve a human-readable Proposal Name (e.g. 'Q-00058550') to the
    underlying ProductConfiguration Id you'll feed to other subcommands.

    Walks two queries:
      A. Apttus_Proposal__Proposal__c        WHERE Name = :qNumber
      B. Apttus_Config2__ProductConfiguration__c
                                              WHERE BusinessObjectId__c = :proposalId
    """
    sf = get_sf()
    q_name = args.proposal_name

    # ---- A. Q-number -> Proposal Id ----
    soql_p = (
        "SELECT Id, Name, "
        "Apttus_Proposal__Account__r.Name, "
        "Apttus_Proposal__Approval_Stage__c "
        "FROM Apttus_Proposal__Proposal__c "
        f"WHERE Name = '{q_name}'"
    )
    try:
        res_p = sf.query(soql_p)
    except SalesforceError as e:
        sys.exit(f"Proposal lookup failed: {e}")

    if res_p.get('totalSize', 0) == 0:
        sys.exit(f"No Proposal found with Name = '{q_name}'.\n"
                 "Check the Q- number (it's case-insensitive but must be exact).")

    proposal    = res_p['records'][0]
    proposal_id = proposal['Id']

    if not args.quiet:
        acct = (proposal.get('Apttus_Proposal__Account__r') or {}).get('Name', 'n/a')
        print(f"Proposal: {q_name}  ->  {proposal_id}")
        print(f"  Account: {acct}")
        print(f"  Stage:   {proposal.get('Apttus_Proposal__Approval_Stage__c')}")
        print()

    # ---- B. Proposal Id -> ProductConfiguration(s) ----
    soql_c = (
        "SELECT Id, Name, "
        "Apttus_Config2__Status__c, "
        "Apttus_Config2__VersionNumber__c, "
        "LastModifiedDate "
        "FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Apttus_Config2__BusinessObjectId__c = '{proposal_id}' "
        "ORDER BY LastModifiedDate DESC"
    )
    try:
        res_c = sf.query(soql_c)
    except SalesforceError as e:
        sys.exit(f"Configuration lookup failed: {e}")

    n = res_c.get('totalSize', 0)
    if n == 0:
        sys.exit(f"No ProductConfiguration exists for Proposal {q_name}.\n"
                 "This usually means the cart has never been opened/saved.\n"
                 "Try a different proposal — 'Accepted' stage proposals "
                 "almost always have a saved config.")

    if args.quiet:
        # Shell-scripting mode: just print the latest config Id and exit.
        print(res_c['records'][0]['Id'])
        return

    print(f"Found {n} ProductConfiguration(s) (newest first):\n")
    for i, c in enumerate(res_c['records']):
        marker = "  <- LATEST" if i == 0 else ""
        print(f"  {c['Id']}   v{c.get('Apttus_Config2__VersionNumber__c', '?')}   "
              f"[{c.get('Apttus_Config2__Status__c', '?')}]{marker}")
        print(f"    Modified: {c['LastModifiedDate']}")

    latest = res_c['records'][0]['Id']
    print()
    print("Next step:")
    print(f"  python sf_test.py config {latest} --lines")



# ---------------------------------------------------------------------------
# diagnose — find where the line items ACTUALLY live for a Proposal
#
# Walks every Configuration on the Proposal and counts line items on each,
# then also checks Apttus_Proposal__Proposal_Line_Item__c. Tells you in one
# shot which record holds the real data.
# ---------------------------------------------------------------------------

def cmd_diagnose(args) -> None:
    sf = get_sf()

    # Allow either a Proposal Id (a6B...) or a Config Id (a38...) — figure
    # out which we got and resolve to the Proposal.
    seed_id = args.id
    if seed_id.startswith('a38') or seed_id.startswith('a4x'):
        # It's a Config Id — look up its parent Proposal.
        r = sf.query(
            "SELECT Apttus_Config2__BusinessObjectId__c "
            "FROM Apttus_Config2__ProductConfiguration__c "
            f"WHERE Id = '{seed_id}'"
        )
        if r.get('totalSize', 0) == 0:
            sys.exit(f"No ProductConfiguration found with Id={seed_id}")
        proposal_id = r['records'][0]['Apttus_Config2__BusinessObjectId__c']
    else:
        proposal_id = seed_id

    print(f"Proposal Id: {proposal_id}\n")

    # ---- 1. Every Configuration on this Proposal ----
    res = sf.query(
        "SELECT Id, Name, "
        "Apttus_Config2__Status__c, "
        "Apttus_Config2__VersionNumber__c, "
        "LastModifiedDate, "
        "CreatedDate "
        "FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Apttus_Config2__BusinessObjectId__c = '{proposal_id}' "
        "ORDER BY LastModifiedDate DESC"
    )
    configs = res.get('records', [])
    print(f"Found {len(configs)} ProductConfiguration(s) on this Proposal:\n")

    # ---- 2. Count line items on each ----
    if configs:
        ids_str = "','".join(c['Id'] for c in configs)
        cnt_res = sf.query_all(
            "SELECT Apttus_Config2__ConfigurationId__c cfg, COUNT(Id) cnt "
            "FROM Apttus_Config2__LineItem__c "
            f"WHERE Apttus_Config2__ConfigurationId__c IN ('{ids_str}') "
            "GROUP BY Apttus_Config2__ConfigurationId__c"
        )
        counts = {r['cfg']: r['cnt'] for r in cnt_res.get('records', [])}

        for c in configs:
            n = counts.get(c['Id'], 0)
            marker = "  <-- HAS LINE ITEMS" if n > 0 else ""
            print(f"  {c['Id']}   v{c.get('Apttus_Config2__VersionNumber__c')}   "
                  f"[{c.get('Apttus_Config2__Status__c'):<10}]   "
                  f"lines={n}{marker}")
            print(f"    Modified: {c['LastModifiedDate']}")
            print(f"    Created:  {c['CreatedDate']}")
        print()

    # ---- 3. Proposal-level line items ----
    try:
        ppl = sf.query(
            "SELECT COUNT() FROM Apttus_Proposal__Proposal_Line_Item__c "
            f"WHERE Apttus_Proposal__Proposal__c = '{proposal_id}'"
        )
        n_ppl = ppl.get('totalSize', 0)
        marker = "  <-- HAS LINE ITEMS" if n_ppl > 0 else ""
        print(f"Apttus_Proposal__Proposal_Line_Item__c: {n_ppl}{marker}")
    except SalesforceError as e:
        print(f"Apttus_Proposal__Proposal_Line_Item__c: query failed ({e})")

    # ---- 4. If nothing has lines, look for them by product code ----
    if not configs or not any(counts.get(c['Id'], 0) > 0 for c in configs):
        print(f"\n{'='*70}")
        print("No line items found via the standard relationships.")
        print("Let's search by a product code we can see in the UI:\n")

        # Use a code from the screenshot — the user can override if needed
        probe = args.probe or 'CS-5100'
        print(f"Probe product code: {probe}")
        try:
            r = sf.query(
                "SELECT Id, Apttus_Config2__ConfigurationId__c, "
                "Apttus_Config2__ProductId__r.ProductCode, "
                "CreatedDate, LastModifiedDate "
                "FROM Apttus_Config2__LineItem__c "
                f"WHERE Apttus_Config2__ProductId__r.ProductCode = '{probe}' "
                "ORDER BY LastModifiedDate DESC LIMIT 5"
            )
            if r.get('totalSize', 0) == 0:
                print(f"  No line items found anywhere with ProductCode='{probe}'.")
                print(f"  Try: --probe '720067515'  or another code from the cart.")
            else:
                print(f"  Found {r['totalSize']} record(s) — sample:\n")
                for rec in r.get('records', []):
                    print(f"    Line:   {rec['Id']}")
                    print(f"    Config: {rec['Apttus_Config2__ConfigurationId__c']}")
                    print(f"    Modified: {rec['LastModifiedDate']}")
                    print()
                print(f"  -> Compare those Config Ids against the list above.")
                print(f"     If they match a config we listed, that one really")
                print(f"     does have lines (counts may have been stale).")
                print(f"     If they don't match, those lines are on a different")
                print(f"     Proposal entirely — share the Config Id and we'll")
                print(f"     trace it back.")
        except SalesforceError as e:
            print(f"  Probe query failed: {e}")

# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    p = argparse.ArgumentParser(
        description="Test SF SOQL queries before wiring them into sf_opex_client.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest='cmd', required=True)

    sub.add_parser('whoami',
                   help='Verify auth, show user/org info'
                   ).set_defaults(func=cmd_whoami)

    p_lp = sub.add_parser('list-proposals',
                          help='List recent Apttus_Proposal__Proposal__c records')
    p_lp.add_argument('--limit', type=int, default=20)
    p_lp.set_defaults(func=cmd_list_proposals)

    p_lc = sub.add_parser('list-configs',
                          help='List ProductConfigurations (optionally for one Proposal)')
    p_lc.add_argument('--proposal-id', help='Filter by Proposal Id')
    p_lc.add_argument('--limit', type=int, default=20)
    p_lc.set_defaults(func=cmd_list_configs)

    p_cfg = sub.add_parser('config',
                           help='[FIRST QUERY] Fetch one ProductConfiguration by Id')
    p_cfg.add_argument('config_id',
                       help='Apttus_Config2__ProductConfiguration__c.Id (15 or 18 char)')
    p_cfg.add_argument('--lines', action='store_true',
                       help='Also fetch all Line Items')
    p_cfg.set_defaults(func=cmd_config)

    p_d = sub.add_parser('describe',
                         help='Show fields on an object (use to find real PAV field names)')
    p_d.add_argument('object_name',
                     help='e.g. Apttus_Config2__ProductAttributeValue__c')
    p_d.add_argument('--filter',
                     help='Only show fields whose name or label contains this string')
    p_d.set_defaults(func=cmd_describe)

    p_s = sub.add_parser('soql', help='Run an arbitrary SOQL query')
    p_s.add_argument('query', help='SOQL query string')
    p_s.set_defaults(func=cmd_soql)

    p_r = sub.add_parser('resolve',
                         help='[STEP 1] Q-number -> ProductConfiguration Id')
    p_r.add_argument('proposal_name', help='Proposal Name from the UI, e.g. Q-00058550')
    p_r.add_argument('--quiet', action='store_true',
                     help='Print only the latest config Id (for shell pipelines)')
    p_r.set_defaults(func=cmd_resolve)


    p_lo = sub.add_parser('load',
                          help='[STEP 2] Load all variables needed for OpEx calc (Config + Lines + PAVs)')
    p_lo.add_argument('config_id', help='ProductConfiguration Id')
    p_lo.add_argument('--family', choices=['XN', 'COAG', 'xn', 'coag'],
                      help='Filter to one analyser family (XN- or CN-/CS- prefixes)')
    p_lo.add_argument('--show-empty', action='store_true',
                      help='Show all PAV fields, including null/zero/empty')
    p_lo.add_argument('--verbose', action='store_true',
                      help='Print the SOQL queries as they run')
    p_lo.set_defaults(func=cmd_load)

    p_diag = sub.add_parser('diagnose',
                            help='Find where line items actually live for a Proposal/Config')
    p_diag.add_argument('id', help='Proposal Id (a6B...) or Config Id (a38...)')
    p_diag.add_argument('--probe', help='Product code to search by (default: CS-5100)')
    p_diag.set_defaults(func=cmd_diagnose)

    args = p.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
