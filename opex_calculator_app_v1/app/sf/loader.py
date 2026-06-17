"""
app/sf/loader.py
~~~~~~~~~~~~~~~~

Salesforce data loading. Walks Q-number -> Proposal -> ProductConfiguration ->
LineItems (with Saved/Finalized fallback) and persists everything to a
SfSession + SfSessionLine + SfSessionArtifact triple in the local DB.

Exposes one function:  load_from_proposal_name(sf, proposal_name) -> SfSession
"""
import json
from datetime import datetime

from app import db
from app.models import SfSession, SfSessionLine, SfSessionArtifact


# ---------------------------------------------------------------------------
# Field list assembled here so all callers stay in sync. Matches the
# field set in sf_test.py that we know returns useful data.
# ---------------------------------------------------------------------------

LINE_ITEM_SELECT = (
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
    "APTS_ProductType__c, "
    "APTS_CustomLineItem__c, "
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


# ---------------------------------------------------------------------------
# Lookup helpers
# ---------------------------------------------------------------------------

def _resolve_proposal(sf, proposal_name):
    """Q-number -> Proposal Id + display fields."""
    res = sf.query(
        "SELECT Id, Name, Apttus_Proposal__Account__r.Name, "
        "Apttus_Proposal__Approval_Stage__c "
        "FROM Apttus_Proposal__Proposal__c "
        f"WHERE Name = '{proposal_name}'"
    )
    if res.get('totalSize', 0) == 0:
        raise LookupError(f"No Proposal found with Name = '{proposal_name}'")
    return res['records'][0]


def _resolve_latest_config(sf, proposal_id):
    """Most-recently-modified ProductConfiguration on this Proposal."""
    res = sf.query(
        "SELECT Id, Name, Apttus_Config2__Status__c, "
        "Apttus_Config2__VersionNumber__c, LastModifiedDate "
        "FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Apttus_Config2__BusinessObjectId__c = '{proposal_id}' "
        "ORDER BY LastModifiedDate DESC LIMIT 1"
    )
    if res.get('totalSize', 0) == 0:
        raise LookupError(
            f"No ProductConfiguration exists on Proposal {proposal_id}. "
            "Cart may never have been opened/saved."
        )
    return res['records'][0]

def resolve_proposal_name_from_config(sf, config_id):
    """ProductConfiguration Id (a38...) -> Proposal Name (Q-number).
 
    Used by the Apttus cart-launch path, where the VF page's `id` URL
    parameter is the ProductConfiguration Id rather than the Proposal Id.
    Two SOQL queries: ProductConfiguration -> BusinessObjectId (= Proposal Id)
    -> Proposal Name.
 
    Raises LookupError with a specific message at each failure point so the
    /sf/run route can surface it cleanly as a 404.
    """
    if not config_id:
        raise LookupError("config_id is empty")
 
    res = sf.query(
        "SELECT Apttus_Config2__BusinessObjectId__c "
        "FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Id = '{config_id}' LIMIT 1"
    )
    if res.get('totalSize', 0) == 0:
        raise LookupError(
            f"No ProductConfiguration found with Id = '{config_id}'.")
    proposal_id = res['records'][0].get('Apttus_Config2__BusinessObjectId__c')
    if not proposal_id:
        raise LookupError(
            f"ProductConfiguration {config_id} has no "
            "Apttus_Config2__BusinessObjectId__c (Proposal link).")
 
    prop = sf.query(
        "SELECT Name FROM Apttus_Proposal__Proposal__c "
        f"WHERE Id = '{proposal_id}' LIMIT 1"
    )
    if prop.get('totalSize', 0) == 0:
        raise LookupError(
            f"ProductConfiguration {config_id} points to Proposal "
            f"{proposal_id} which does not exist.")
    return prop['records'][0]['Name']
    
def _load_lines_with_fallback(sf, write_config_id, proposal_id):
    """
    Strategy 1: lines on the current (Saved) config — new-quote path.
    Strategy 2: latest Finalized sibling config — recalculation path.

    Returns: (line_items, source_config_id, is_recalculation)
    """
    soql = (f"{LINE_ITEM_SELECT} "
            f"WHERE Apttus_Config2__ConfigurationId__c = '{write_config_id}' "
            "ORDER BY Apttus_Config2__LineNumber__c")
    res = sf.query_all(soql)
    items = res.get('records', [])
    if items:
        return items, write_config_id, False

    # Fall back to most-recently-CREATED Finalized sibling
    sib = sf.query(
        "SELECT Id FROM Apttus_Config2__ProductConfiguration__c "
        f"WHERE Apttus_Config2__BusinessObjectId__c = '{proposal_id}' "
        f"AND Id != '{write_config_id}' "
        "AND Apttus_Config2__Status__c = 'Finalized' "
        "ORDER BY CreatedDate DESC, LastModifiedDate DESC LIMIT 1"
    )
    if sib.get('totalSize', 0) == 0:
        return [], None, False

    sib_id = sib['records'][0]['Id']
    soql = (f"{LINE_ITEM_SELECT} "
            f"WHERE Apttus_Config2__ConfigurationId__c = '{sib_id}' "
            "ORDER BY Apttus_Config2__LineNumber__c")
    res = sf.query_all(soql)
    return res.get('records', []), sib_id, True


# ---------------------------------------------------------------------------
# Persist to DB
# ---------------------------------------------------------------------------

def _persist(proposal, config, source_config_id, is_recalc, line_items,
             calculator_type, raw_payload):
    """Write SfSession + SfSessionLine rows + SfSessionArtifact, return session."""
    session = SfSession(
        proposal_name      = proposal['Name'],
        proposal_id        = proposal['Id'],
        account_name       = (proposal.get('Apttus_Proposal__Account__r') or {}).get('Name'),
        approval_stage     = proposal.get('Apttus_Proposal__Approval_Stage__c'),
        write_config_id    = config['Id'],
        write_config_status= config.get('Apttus_Config2__Status__c'),
        read_config_id     = source_config_id,
        is_recalculation   = bool(is_recalc),
        calculator_type    = calculator_type,
        retrieved_at       = datetime.utcnow(),
        status             = 'loaded',
    )
    db.session.add(session)
    db.session.flush()  # get session.id

    for li in line_items:
        prod = li.get('Apttus_Config2__ProductId__r') or {}
        pav  = li.get('Apttus_Config2__AttributeValueId__r') or {}
        # Drop noisy 'attributes' key the SF response embeds
        pav_clean = {k: v for k, v in pav.items() if k != 'attributes'}
        db.session.add(SfSessionLine(
            session_id        = session.id,
            line_id           = li['Id'],
            product_type      = li.get('APTS_ProductType__c') or '',
            custom_line_item  = li.get('APTS_CustomLineItem__c') or '',
            product_code      = prod.get('ProductCode'),
            product_name      = prod.get('Name'),
            description       = prod.get('Description'),
            line_number       = str(li.get('Apttus_Config2__LineNumber__c') or ''),
            parent_bundle_num = str(li.get('Apttus_Config2__ParentBundleNumber__c') or '') or None,
            current_qty       = float(li.get('Apttus_Config2__Quantity__c') or 0),
            pav_json          = json.dumps(pav_clean) if pav_clean else None,
        ))

    db.session.add(SfSessionArtifact(
        session_id     = session.id,
        raw_load_json  = json.dumps(raw_payload, default=str),
    ))
    db.session.commit()
    return session


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def load_from_proposal_name(sf, proposal_name, calculator_type='hemo'):
    """
    Resolve Q-number and load every line item into the local DB.

    Returns the persisted SfSession (with .lines populated).
    Raises LookupError on Q-number / config / lines miss.
    """
    proposal = _resolve_proposal(sf, proposal_name)
    config   = _resolve_latest_config(sf, proposal['Id'])

    line_items, source_id, is_recalc = _load_lines_with_fallback(
        sf, config['Id'], proposal['Id'])
    if not line_items:
        raise LookupError(
            f"No line items found for {proposal_name}. "
            "Saved cart is empty and no Finalized snapshot exists."
        )

    raw_payload = {
        'proposal':         proposal,
        'config':           config,
        'source_config_id': source_id,
        'is_recalculation': is_recalc,
        'line_items':       line_items,
    }

    return _persist(
        proposal, config, source_id, is_recalc, line_items,
        calculator_type, raw_payload,
    )
