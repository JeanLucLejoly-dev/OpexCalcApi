"""
Instrument-specific calculation engines for A1C, DC-1 PPA, GloCyte, SENTiFIT, and SP-50.
Each engine takes AnnualVolumes + reference data from DB and returns a results object.
"""

import math
import bisect
from dataclasses import dataclass, field
from typing import List, Optional

from .core import AnnualVolumes, UserInputs


# ─── Shared result types ──────────────────────────────────────────────────────

@dataclass
class ReagentLineResult:
    """Generic result line for any instrument."""
    product_name: str
    part_number: str
    product_type: str
    annual_qty: int
    calculation_explanation: str
    min_enforced: bool = False
    # Fields present on XNReagentResult but not all instruments — default None so template access is safe
    reagent_type: str = None
    pack_volume_ml: float = None
    utilization_pct: float = None
    usable_volume_ml: float = None
    min_qty_per_year: int = None
    annual_usage_ml: float = None
    packs_calculated: float = None
    packs_recommended: int = None


@dataclass
class InstrumentResults:
    instrument_code: str
    instrument_name: str
    reagents: List[ReagentLineResult] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


# ─── A1C Engine ───────────────────────────────────────────────────────────────

def calculate_a1c(inputs: UserInputs, products_db: list) -> InstrumentResults:
    """
    A1C (HbA1c Analyzer) reagent calculation.

    The test kit comes in packs of 2,500 tests.
    Tier selection: The correct tier (D2–D8) is determined by annual volume.
    Annual A1C = a1c_daily × days_per_week × 52 + sunday_adj.

    Fixed-quantity consumables (calibrators, controls, etc.) are added
    regardless of volume tier.
    """
    results = InstrumentResults('A1C', 'VARIANT II HbA1c Analyzer')

    days = inputs.days_per_week
    sunday_adj = 1 if days == 7 else 0
    annual_a1c = inputs.a1c_daily * days * 52 + sunday_adj * inputs.a1c_daily

    # Test kits: tiered packs of 2,500
    test_kits = math.ceil(annual_a1c / 2500) if annual_a1c > 0 else 0

    results.reagents.append(ReagentLineResult(
        product_name='VARIANT II HbA1c Test Kit 2.0',
        part_number='12000447',
        product_type='test_kit',
        annual_qty=test_kits,
        calculation_explanation=(
            f"Annual A1C volume = {inputs.a1c_daily:.0f} tests/day × "
            f"{days} days/week × 52 weeks = {annual_a1c:,.0f} tests/year\n"
            f"  Pack size = 2,500 tests\n"
            f"  Packs needed = ROUNDUP({annual_a1c:,.0f} ÷ 2,500) = {test_kits}"
        )
    ))

    # QC materials: fixed 6-pack vials, ~2/month = 24/year
    qc_qty = 24 if annual_a1c > 0 else 0
    results.reagents.append(ReagentLineResult(
        product_name='Liquichek QC Material (L1 + L2)',
        part_number='171/172',
        product_type='qc',
        annual_qty=qc_qty,
        calculation_explanation=(
            f"QC material is run daily per CLIA requirements.\n"
            f"  Standard frequency: ~2 kits/month × 12 months = {qc_qty} kits/year"
        )
    ))

    results.notes.append(
        f"Annual A1C test volume: {annual_a1c:,.0f} tests | "
        f"Daily average: {inputs.a1c_daily:.0f} tests/day"
    )
    return results


# ─── DC-1 PPA Engine ──────────────────────────────────────────────────────────

def calculate_dc1(inputs: UserInputs, volumes: AnnualVolumes, lookup_db: list, products_db: list) -> InstrumentResults:
    """
    DC-1 PPA (Digital Cell Morphology) reagent calculation.

    The DC-1 uses pre-paid smart cards:
      - Smart Card 300 Credits (XU-10305): 300 digital reviews
      - Smart Card 900 Credits (XU-10306): 900 digital reviews

    Annual reviews = annual_total × pct_review_rate

    The lookup table (rows 12-118 in Excel) maps annual review volume to the
    optimal combination of 300-credit and 900-credit cards to minimize cost
    while covering the required volume.

    Logic: VLOOKUP(annual_reviews, lookup_table, 3 or 4, TRUE)
    Uses approximate match (TRUE = finds largest value ≤ annual_reviews).
    """
    results = InstrumentResults('DC-1 PPA', 'DC-1 PPA Digital Cell Morphology')

    annual_reviews = round(volumes.annual_review)

    if annual_reviews <= 0:
        results.notes.append("No review volume entered — DC-1 quantities will be 0.")
        return results

    # Sort lookup by volume_from for bisect
    sorted_lookup = sorted(lookup_db, key=lambda r: r.volume_from)
    breakpoints = [r.volume_from for r in sorted_lookup]

    # Approximate match: find largest volume_from ≤ annual_reviews
    idx = bisect.bisect_right(breakpoints, annual_reviews) - 1
    idx = max(0, min(idx, len(sorted_lookup) - 1))
    matched_row = sorted_lookup[idx]

    qty_300 = matched_row.smart_card_300
    qty_900 = matched_row.smart_card_900

    results.reagents.append(ReagentLineResult(
        product_name='PPA Smart Card 300 Credits',
        part_number='XU-10305',
        product_type='smart_card_300',
        annual_qty=qty_300,
        calculation_explanation=(
            f"Annual morphology reviews = {annual_reviews:,}\n"
            f"  Lookup table selects the combination of 300-credit and 900-credit cards\n"
            f"  that covers this volume most efficiently.\n"
            f"  Matched tier: {matched_row.volume_from:,} – {matched_row.volume_to:,} reviews/year\n"
            f"  → {qty_300} × 300-credit cards"
        )
    ))

    results.reagents.append(ReagentLineResult(
        product_name='PPA Smart Card 900 Credits',
        part_number='XU-10306',
        product_type='smart_card_900',
        annual_qty=qty_900,
        calculation_explanation=(
            f"  Same tier as above: {matched_row.volume_from:,} – {matched_row.volume_to:,} reviews/year\n"
            f"  → {qty_900} × 900-credit cards\n"
            f"  Total credits = {qty_300 * 300 + qty_900 * 900:,} "
            f"(covers {annual_reviews:,} reviews + buffer)"
        )
    ))

    # Fixed consumable: immersion oil
    results.reagents.append(ReagentLineResult(
        product_name='DC-1 Immersion Oil, 50 mL',
        part_number='XU-10319',
        product_type='consumable',
        annual_qty=4,
        calculation_explanation=(
            "Immersion oil is a fixed consumable: 4 bottles per year per instrument\n"
            "regardless of test volume (based on manufacturer recommendation)."
        )
    ))

    results.notes.append(f"Annual review volume: {annual_reviews:,} slides")
    return results


# ─── GloCyte Engine ───────────────────────────────────────────────────────────

def calculate_glocyte(inputs: UserInputs, reagents_db: list) -> InstrumentResults:
    """
    GloCyte Cerebrospinal Fluid (CSF) analyzer reagent calculation.

    GloCyte consumptions are driven by three activity types per day:
      1. CSF Analysis (patient samples)
      2. QC Tests (quality control)
      3. Background Checks (instrument verification)

    Per-cycle consumption for each activity type is stored in the DB.

    Annual volumes:
      CSF tests/year = csf_monthly × 12
      QC tests/year  = qc_per_day × days_per_month × 12
      BG checks/year = bg_per_day × days_per_month × 12

    Final pack quantities = ROUNDUP(annual_usage ÷ tests_per_pack)
    subject to: qty ≥ min_qty_per_year
    """
    results = InstrumentResults('GloCyte', 'GloCyte CSF Analyzer')

    annual_csf   = inputs.glocyte_csf_monthly * 12
    annual_days  = inputs.glocyte_days_per_month * 12
    annual_qc    = inputs.glocyte_qc_per_day * annual_days
    annual_bg    = inputs.glocyte_bg_check_per_day * annual_days

    for reagent in sorted(reagents_db, key=lambda r: r.sort_order):
        csf_use = annual_csf  * reagent.csf_analysis_qty
        qc_use  = annual_qc   * reagent.qc_test_qty
        bg_use  = annual_bg   * reagent.background_check_qty
        total_use = csf_use + qc_use + bg_use

        if reagent.tests_per_pack and reagent.tests_per_pack > 0:
            raw_packs = total_use / reagent.tests_per_pack
            final_qty = max(math.ceil(raw_packs), reagent.min_qty_per_year or 0)
        else:
            final_qty = reagent.min_qty_per_year or 0

        results.reagents.append(ReagentLineResult(
            product_name=reagent.product_name,
            part_number=str(reagent.part_number) if reagent.part_number else '',
            product_type=reagent.product_type,
            annual_qty=final_qty,
            calculation_explanation=(
                f"Annual usage breakdown:\n"
                f"  CSF analysis ({annual_csf:,.0f} tests × {reagent.csf_analysis_qty} per test) = {csf_use:,.1f}\n"
                f"  QC tests     ({annual_qc:,.0f} tests × {reagent.qc_test_qty} per test) = {qc_use:,.1f}\n"
                f"  BG checks    ({annual_bg:,.0f} tests × {reagent.background_check_qty} per test) = {bg_use:,.1f}\n"
                f"  Total annual usage = {total_use:,.1f}\n"
                f"  Tests per pack = {reagent.tests_per_pack}\n"
                f"  Packs = ROUNDUP({total_use:,.1f} ÷ {reagent.tests_per_pack}) "
                f"vs min {reagent.min_qty_per_year} → {final_qty}"
            ),
            min_enforced=(final_qty == reagent.min_qty_per_year and total_use > 0)
        ))

    results.notes.append(
        f"Annual CSF: {annual_csf:,.0f} tests | "
        f"Annual QC: {annual_qc:,.0f} | "
        f"Annual BG checks: {annual_bg:,.0f}"
    )
    return results


# ─── SENTiFIT Engine ──────────────────────────────────────────────────────────

def calculate_sentifit(inputs: UserInputs, products_db: list) -> InstrumentResults:
    """
    SENTiFIT FOB (Fecal Occult Blood) analyzer reagent calculation.

    Two analyzer models:
      - SENTiFIT 800: higher throughput, reagent kit covers 1,410 tests
      - SENTiFIT 270: lower throughput, reagent kit covers 500 tests

    For specimen tubes and sample cups:
      annual_qty = ROUNDUP(annual_tests ÷ tests_per_kit)

    For reagent kits:
      annual_tests_equivalent = (cycles × 18) + (annual_days × weeks × 2) +
                                 (daily × 0.01) + daily_volume
      average_daily_equivalent = CEILING(total ÷ annual_days)
      annual_kits = ROUNDUP(annual_tests_equivalent ÷ tests_per_kit)

    Calibrators: 1 kit/month = 12/year (fixed, independent of volume)
    Controls: 1 kit per 10 working weeks = ceil(annual_weeks ÷ 10)
    """
    results = InstrumentResults('SENTiFIT', f'SENTiFIT {inputs.sentifit_model} FOB Analyzer')

    days = inputs.days_per_week
    weeks = 52
    sunday_adj = 1 if days == 7 else 0
    annual_days_val = days * weeks + sunday_adj
    annual_tests = inputs.sentifit_daily * annual_days_val

    # Calibration cycles per year (approximate: 1 cycle per reagent lot change ≈ monthly)
    calibration_cycles = 12

    for product in sorted(products_db, key=lambda p: p.sort_order):
        if product.analyzer_model != inputs.sentifit_model:
            continue

        ptype = product.product_type
        tests_per_kit = product.tests_per_kit or 0

        if ptype in ('tube', 'consumable'):
            # Directly proportional to test volume
            qty = math.ceil(annual_tests / tests_per_kit) if tests_per_kit > 0 else 0
            explanation = (
                f"Annual tests = {annual_tests:,.0f}\n"
                f"  Tests per kit = {tests_per_kit:,.0f}\n"
                f"  Qty = ROUNDUP({annual_tests:,.0f} ÷ {tests_per_kit:,.0f}) = {qty}"
            )
        elif ptype == 'reagent':
            # Buffer/wash overhead + QC + repeat overhead + patient tests
            reagent_cycles = calibration_cycles
            total_equiv = (
                (reagent_cycles * 18)
                + (annual_days_val * 2)    # 2 background rinse cycles per working day
                + (inputs.sentifit_daily * 0.01 * annual_days_val)  # 1% repeats
                + annual_tests
            )
            qty = math.ceil(total_equiv / tests_per_kit) if tests_per_kit > 0 else 0
            explanation = (
                f"Reagent consumption includes patient tests + system overhead:\n"
                f"  Calibration cycles ({reagent_cycles} × 18 equiv) = {reagent_cycles*18:,.0f}\n"
                f"  Daily rinse cycles ({annual_days_val:,.0f} days × 2) = {annual_days_val*2:,.0f}\n"
                f"  Repeat overhead (1%) = {inputs.sentifit_daily * 0.01 * annual_days_val:,.0f}\n"
                f"  Patient tests = {annual_tests:,.0f}\n"
                f"  Total equivalent = {total_equiv:,.0f}\n"
                f"  Kits = ROUNDUP({total_equiv:,.0f} ÷ {tests_per_kit:,.0f}) = {qty}"
            )
        elif ptype == 'calibrator':
            qty = 12  # 1 kit per month
            explanation = (
                "Calibrator is replaced monthly per manufacturer protocol.\n"
                "  Fixed quantity: 12 kits per year"
            )
        elif ptype == 'control':
            # 1 kit per 10 working sessions
            qty = math.ceil(annual_days_val / 10) if tests_per_kit else 12
            explanation = (
                f"Control set is used every ~10 working sessions.\n"
                f"  Annual working days = {annual_days_val:,.0f}\n"
                f"  Qty = ROUNDUP({annual_days_val:,.0f} ÷ 10) = {qty}"
            )
        elif ptype == 'wash':
            # Wash solutions: 1 bottle per week
            qty = weeks + (1 if sunday_adj else 0)
            explanation = (
                f"Wash solution: approximately 1 bottle per working week.\n"
                f"  Annual qty = {qty} bottles"
            )
        else:
            qty = 0
            explanation = "Quantity not calculated for this product type."

        results.reagents.append(ReagentLineResult(
            product_name=product.item_name,
            part_number=str(product.ref_code) if product.ref_code else '',
            product_type=ptype,
            annual_qty=qty,
            calculation_explanation=explanation
        ))

    results.notes.append(
        f"Annual FOB tests: {annual_tests:,.0f} | "
        f"Model: SENTiFIT {inputs.sentifit_model}"
    )
    return results


# ─── SP-50 Engine ─────────────────────────────────────────────────────────────

def calculate_sp50(inputs: UserInputs, volumes: AnnualVolumes, lookup_db: list) -> InstrumentResults:
    """
    SP-50 Sample Processor reagent calculation.

    The SP-50 stains slides for morphological review.
    Daily slide volume = annual_review ÷ working_days_per_year
    (derived from total CBC volume × pct_review_rate)

    Reagent quantities are determined by a lookup table (approximate match):
      VLOOKUP(daily_slides, SP50_table, column, TRUE)

    Two staining configurations:
      - Single stain (default)
      - Double stain (when sp50_double_stain = True)

    Each configuration has its own lookup table in the DB.
    """
    results = InstrumentResults('SP-50', 'SP-50 Sample Processor')

    if not inputs.sp50_present or volumes.annual_review <= 0:
        results.notes.append("SP-50 not configured or no review volume.")
        return results

    working_days = volumes.working_days_per_year
    daily_slides = volumes.annual_review / working_days if working_days > 0 else 0
    daily_slides_rounded = round(daily_slides)

    config = 'double' if inputs.sp50_double_stain else 'single'
    config_label = 'Double Stain' if inputs.sp50_double_stain else 'Single Stain'

    # Filter lookup for this config, sort by slides_per_day
    config_lookup = sorted(
        [r for r in lookup_db if r.config_type == config],
        key=lambda r: r.slides_per_day
    )

    if not config_lookup:
        results.notes.append("SP-50 lookup table not populated in database.")
        return results

    # Approximate match: largest slides_per_day ≤ daily_slides
    breakpoints = [r.slides_per_day for r in config_lookup]
    idx = bisect.bisect_right(breakpoints, daily_slides_rounded) - 1
    idx = max(0, min(idx, len(config_lookup) - 1))
    row = config_lookup[idx]

    reagent_map = [
        ('CELLPACK DCL',                   row.dcl_containers,              'diluent'),
        ('Methanol',                       row.methanol_containers,          'stain'),
        ('Stain 1 Solution',               row.stain1_containers,            'stain'),
        ('Concentrated Phosphate Buffer',  row.conc_buffer_containers,       'buffer'),
        ('Phosphate Buffer',               row.phosphate_buffer_containers,  'buffer'),
        ('Deionized Water',                row.deionized_water_containers,   'water'),
        ('Deionized Water (Conc. Buffer)', row.deionized_water_conc_containers, 'water'),
    ]

    for name, qty, rtype in reagent_map:
        results.reagents.append(ReagentLineResult(
            product_name=name,
            part_number='',
            product_type=rtype,
            annual_qty=qty,
            calculation_explanation=(
                f"SP-50 {config_label} mode.\n"
                f"  Daily slides = {volumes.annual_review:,.0f} annual reviews "
                f"÷ {working_days:,.0f} working days = {daily_slides:.1f} slides/day\n"
                f"  Lookup tier: {row.slides_per_day} slides/day bracket\n"
                f"  Annual containers = {qty} (pre-calculated in lookup table)"
            )
        ))

    results.notes.append(
        f"Daily slides: {daily_slides:.1f} | Config: {config_label} | "
        f"Annual review volume: {volumes.annual_review:,.0f}"
    )
    return results
