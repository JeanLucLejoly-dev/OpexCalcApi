"""
app/sf/field_mapping.py
~~~~~~~~~~~~~~~~~~~~~~~

Maps Salesforce data (SfSession + lines) onto the calculator form fields.

Two functions, one per calculator type:
    map_to_hemo_form(session)  -> { 'top': {...}, 'assays': [ {...}, ... ] }
    map_to_xn_form(session)    -> { 'top': {...} }                # stub for now
"""

# Known analyser code prefixes — used to extract the analyser code from
# the bundle's APTS_CustomLineItem__c (which looks like "CS-5100 IPU WGN Group").
HEMO_ANALYSER_CODES = (
    'CN-3000', 'CN-3500', 'CN-6000', 'CN-6500',
    'CS-2500', 'CS-5100',
    'CA-660',  'CA-620',  'CA-600',
)


def _extract_analyser_code(bundle_text):
    """Find any known code as a substring of the bundle's display text."""
    if not bundle_text:
        return None
    up = bundle_text.upper()
    for code in HEMO_ANALYSER_CODES:
        if code in up:
            return code
    return None


def _pav(line):
    """Return the PAV dict (already JSON-decoded into the line.pav)."""
    return line.pav or {}


def _first_non_null(values):
    for v in values:
        if v is not None:
            return v
    return None


def map_to_hemo_form(session):
    """
    Map an SfSession's hemostasis data to the coag_general_form fields.

    Returns dict shaped to drive client-side autofill:
        {
            'top': {
                'analyser_code':  'CS-5100',
                'days_per_week':  7,
                'product_name':   'CS-5100 IPU WGN Group',
                'market_mode':    'US',
                'reagent_size':   'default',
            },
            'assays': [
                {'name': 'PT INN', 'workload': 3000, 'repeat': 5,
                 'qc_per_day': 3, 'work_type': 'routine', 'batches': 0},
                ...
            ],
            'meta': {
                'instrument_count':  1,
                'reagent_count':     65,
                'consumable_count':  13,
                'is_recalculation':  True,
            }
        }
    """
    bundle_line = next(
        (l for l in session.lines if l.product_type == 'Bundle'), None)
    instrument_lines = [
        l for l in session.lines if l.product_type == 'Instrument']
    assay_lines = [
        l for l in session.lines if l.product_type == 'Assay']
    reagent_lines = [
        l for l in session.lines
        if l.product_type in ('Reagents', 'Reagent')
    ]
    consumable_lines = [
        l for l in session.lines
        if l.product_type in ('Consumables', 'Consumable')
    ]

    bundle_text = (bundle_line.custom_line_item or bundle_line.product_name) \
        if bundle_line else None
    analyser_code = _extract_analyser_code(bundle_text) or 'CS-5100'

    # days_per_week — read from any assay PAV; fall back to 7
    days = _first_non_null(_pav(l).get('APTS_DaysWeek__c') for l in assay_lines)
    days_per_week = int(days) if days is not None else 7

    # reagent_size — first non-null
    rs = _first_non_null(_pav(l).get('ReagentSize__c') for l in assay_lines)
    reagent_size = (rs or 'Default').lower()
    if reagent_size not in ('default', 's', 'm', 'l'):
        reagent_size = 'default'

    # market_mode — derived from product name
    market_mode = 'OUS' if (bundle_text and 'OUS' in bundle_text.upper()) else 'US'

    assays_out = []
    for a in assay_lines:
        pav = _pav(a)
        work_type = (pav.get('Routine_or_Batch_Work__c') or 'routine').lower()
        if work_type not in ('routine', 'batch'):
            work_type = 'routine'
        assays_out.append({
            'name':         a.custom_line_item or a.product_name or '',
            'workload':     float(pav.get('Annual_Workload__c') or 0),
            # Repeat_Rerun__c is already a percentage in this org (5.0 = 5%)
            'repeat':       float(pav.get('Repeat_Rerun__c') or 5),
            'qc_per_day':   int(pav.get('QC_Day_or_QC_Batch__c') or 2),
            'work_type':    work_type,
            'batches':      int(pav.get('Batches_per_Year__c') or 0),
            'line_id':      a.line_id,
        })

    return {
        'top': {
            'analyser_code': analyser_code,
            'days_per_week': days_per_week,
            'product_name':  bundle_text or '',
            'market_mode':   market_mode,
            'reagent_size':  reagent_size,
        },
        'assays': assays_out,
        'meta': {
            'bundle_text':       bundle_text or '',
            'instrument_count':  len(instrument_lines),
            'reagent_count':     len(reagent_lines),
            'consumable_count':  len(consumable_lines),
            'is_recalculation':  bool(session.is_recalculation),
        },
    }


def map_to_xn_form(session):
    """
    Stub for the XN calculator. Currently the Salesforce sandbox has only
    Hemostasis test data; the XN PAV mapping will be populated when an
    XN sample Quote becomes available.
    """
    bundle_line = next(
        (l for l in session.lines if l.product_type == 'Bundle'), None)
    bundle_text = (bundle_line.custom_line_item or bundle_line.product_name) \
        if bundle_line else None
    return {
        'top': {
            'product_name': bundle_text or '',
        },
        'unsupported': True,
        'message':
            'XN calculator auto-fill is not yet wired. Salesforce data was '
            'loaded successfully (see panel summary), but the PAV-to-form '
            'mapping for XN inputs needs an example XN Quote in the sandbox '
            'to be defined.',
    }
