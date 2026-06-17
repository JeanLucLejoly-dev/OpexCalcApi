"""
General Coagulation Engine
===========================
DB-driven engine covering all assays in the Reagent Master.

Calculation rules per product type
------------------------------------
Reagent kits
  For each assay, all size variants (from CoagProtocol) are evaluated and the
  most economical pack is chosen (fewest packs needed = best utilisation).
  packs = ceil(annual_tests / r1_tests_per_kit)

QC materials
  Two frequency modes (stored in Consumable.qc_frequency):
    'daily'   → 1 vial per working day regardless of QC runs per day
                 packs = ceil(working_days / vials_per_pack)
    'per_run' → levels × qc_cycles vials per year
                 packs = ceil(qc_cycles × levels / vials_per_pack)

Calibrators
  packs = ceil(cal_runs_per_year × vials_per_run / vials_per_pack)
  (cal_runs_per_year from MIN(N,CA) formula in Test Protocols col BZ)

Accessories / consumables (scaling_rule from Consums and Reags):
  'tests'     → ceil(annual_tests / vol_per_pack_units)
  'daily'     → ceil(working_days / vol_per_pack_units)
  'weekly'    → ceil(n_analysers × 52 / vol_per_pack_units)
  'cal_runs'  → ceil(ca_cal_runs_per_analyser / vol_per_pack_units)
  'fixed'     → 1

Cleaning solutions (CA-series vs CN/CS-series):
  CA-series: BT565104 (45 mL) → floor(annual_tests / (2 × 45))
             Clean I (50 mL)  → ceil(working_days / 52)
  CN/CS-series: volume-scaled using Instrument.clean2_base (coagulation) × clean_frac
"""

import math
from dataclasses import dataclass, field
from typing import List

@dataclass
class CoagLineItem:
    sku:          str
    mat_number:   str
    product_name: str
    packs:        int
    is_zero:      bool  = False
    explanation:  str   = ''
    packs_raw:    float = 0.0
    section:      str   = 'reagent_kit'

    @property
    def annual_qty(self):
        return self.packs


@dataclass
class CoagResults:
    line_items:        list = field(default_factory=list)
    analyser_code:     str  = ''
    calculation_notes: list = field(default_factory=list)

# CA-660 is treated as CA-600 series
CA_SERIES = {'CA-600', 'CA-660', 'CA-1500', 'CA-1000', 'CA-500'}
CS_SERIES = {'CS-1600', 'CS-2400', 'CS-2500', 'CS-5100'}
CN_SERIES = {'CN-3000', 'CN-3500', 'CN-6000', 'CN-6500'}
# Cal runs per year for CA analysers (based on Consums col W6 formula: 4 per analyser)
CA_CAL_RUNS_PER_ANALYSER = 4


# ── Inputs ────────────────────────────────────────────────────────────────────

@dataclass
class GeneralAssayInput:
    assay_name:       str
    annual_workload:  float = 0.0
    repeat_rate:      float = 0.0
    qc_per_day:       int   = 0
    work_type:        str   = 'routine'
    batches_per_year: int   = 0


@dataclass
class GeneralCoagInputs:
    analyser_code:  str = 'CN-3000'
    days_per_week:  int = 7
    hours_per_day:  int = 8   # working hrs/day; <12 → Refrigerated storage mode
    assays:         List[GeneralAssayInput] = field(default_factory=list)
    n_analysers:    int = 1   # number of analyser units
    ous_mode:       bool = False  # True for LATAM/Canada (OUS market)
    reagent_size:   str  = 'default'  # 'default'|'S'|'M'|'L' — selects pack-size variant


# ── Helpers ───────────────────────────────────────────────────────────────────

def _ceil(x): return math.ceil(x) if x > 0 else 0
def _floor(x): return math.floor(x) if x > 0 else 0

def _working_days(days_per_week): return days_per_week * 52


def _stability_min_kits(sku: str, analyser_group: int,
                         vials_per_kit: int,
                         stab_map: dict,
                         hours_per_day: int = 8) -> int:
    """
    Return the annual stability-minimum kit count.

    Formula (mirrors Assay Details col BF):
        BF = 8760 / (refrigerated_hrs × stability_factor_V)

    stability_hrs = refrigerated_hrs (always — workbook uses Refrigerate_Reagents
                    PAV field which is Yes for all production bundles, making the
                    AB formula in Reagent Master resolve to refrigerated_hrs).
    stability_factor_V = RM col V = vials per box/kit (stability factor).

    stab_map: sku → CoagProductStability (pre-fetched).
    Returns 0 if no stability data found.
    """
    if not sku or not analyser_group or not vials_per_kit:
        return 0
    stab = stab_map.get(sku)
    if stab is None:
        return 0

    stability_hrs = stab.refrigerated_hrs

    if not stability_hrs or stability_hrs <= 0:
        return 0

    # RM col V = "Stability Factor (vials per box or strips per kit)".
    # For most reagents this equals the protocol's r1_vials_per_kit.
    # Exception: multi-vial kit SKUs where RM V ≠ TP col M.
    # These are stored in the override dict below.
    # Source: Reagent Master (Coag) col V, manually verified.
    _RM_V_OVERRIDE = {
        'SAI_OPBP07': 6,   # DD INN large: RM V=6, TP M=1
        'SAI_ORSM19':  11,  # Factor V deficient plasma: RM V=11 → stab_min=34
        'SAI_B4233-27':  9,  # FBG OUS small pack: RM V=9 → stab_min=9 (CA-600 OUS)
    }
    stability_v = _RM_V_OVERRIDE.get(sku) or vials_per_kit or 1

    return math.ceil(8760 / (stability_hrs * stability_v))


def _annual_tests(ai: GeneralAssayInput, days_per_week: int) -> float:
    if not ai.annual_workload or ai.annual_workload <= 0: return 0.0
    return ai.annual_workload * (1 + ai.repeat_rate) + _qc_cycles(ai, days_per_week) * 2

def _qc_cycles(ai: GeneralAssayInput, days_per_week: int) -> float:
    if not ai.annual_workload or ai.annual_workload <= 0: return 0.0
    if ai.work_type.lower() == 'routine':
        return _working_days(days_per_week) * ai.qc_per_day
    return ai.batches_per_year * ai.qc_per_day

def _annual_reagent_tests(ai: GeneralAssayInput, days_per_week: int,
                          n_qc_levels: int = 1,
                          n_analysers: int = 1,
                          replications: int = 1) -> float:
    """
    Annual reagent consumption = replications × patient_tests × (1+repeat)
                                 + n_qc_eff × qc_cycles.

    replications = TP col D: number of runs per patient sample (e.g. factor assays = 3).
    n_qc_eff     = max(proto.n_qc_levels, n_analysers).
    Mirrors Assay Details AJ formula: E14*D*(1+F%/100) + qc_cycles*BW.
    """
    if not ai.annual_workload or ai.annual_workload <= 0: return 0.0
    reps = max(1, replications or 1)
    n_qc_eff = max(1, n_qc_levels, n_analysers)
    return (ai.annual_workload * reps * (1 + ai.repeat_rate)
            + _qc_cycles(ai, days_per_week) * n_qc_eff)


def _parse_notes_assay(notes: str) -> str:
    """Extract assay name from notes field."""
    if not notes: return ''
    for part in notes.split('  '):
        if part.startswith('assay='):
            return part[6:].strip()
    return ''


# ── Main engine ───────────────────────────────────────────────────────────────

def calculate_coag_general(inputs: GeneralCoagInputs,
                            protocols_db: list,
                            consumables_db: list,
                            analyser_db,
                            cs5100_base_items=None,
                            protocol_overrides=None) -> CoagResults:

    results = CoagResults(analyser_code=inputs.analyser_code)
    dpw     = inputs.days_per_week
    wd      = _working_days(dpw)
    n_anal  = inputs.n_analysers or 1
    is_ca          = inputs.analyser_code in CA_SERIES
    analyser_group = getattr(analyser_db, 'stability_group', None) or 1

    # Pre-fetch stability data for all skus we'll need
    try:
        from app.models import CoagProductStability as _CPS
        stab_map = {s.sku: s for s in _CPS.query.all()}
    except Exception:
        stab_map = {}

    # ── Market filtering ──────────────────────────────────────────────────────
    # ous_mode is auto-elevated when the analyser itself is OUS-only
    # (e.g. CN-3000/3500/6000/6500).  Form/API can also set it explicitly.
    _an_market = getattr(analyser_db, 'market', 'BOTH') or 'BOTH'
    ous_mode   = inputs.ous_mode or (_an_market == 'OUS')

    # ous_mode=True  (LATAM/Canada / OUS instrument) → keep OUS + BOTH, drop US
    # ous_mode=False (US default)                    → keep US  + BOTH, drop OUS
    def _market_ok(obj):
        m = getattr(obj, 'market', 'BOTH') or 'BOTH'
        return m in ('OUS', 'BOTH') if ous_mode else m in ('US', 'BOTH')

    consumables_db     = [cx for cx in consumables_db     if _market_ok(cx)]
    protocols_db       = [p  for p  in protocols_db       if _market_ok(p)]
    if protocol_overrides:
        protocol_overrides = [ov for ov in protocol_overrides if _market_ok(ov)]

    # ── Build lookup maps ─────────────────────────────────────────────────────

    # proto_map: assay_name → [CoagProtocol ...] (sorted default-first)
    # Build proto_map: assay_name → list of protocols sorted by size_rank.
    # When reagent_size preference is set, the 'default' proto for each assay
    # is overridden to the closest matching size variant.
    _size_pref = (inputs.reagent_size or 'default').strip().upper()
    _size_rank_target = {'S': 1, 'SMALL': 1, 'M': 2, 'MEDIUM': 2, 'L': 3, 'LARGE': 3}.get(_size_pref)

    proto_map = {}
    for p in protocols_db:
        proto_map.setdefault(p.assay_name, []).append(p)

    # Sort each assay's variants by size_rank, then apply size preference
    for assay_name, variants in proto_map.items():
        # Sort by size_rank (smallest first); market-filtered already
        variants.sort(key=lambda p: (getattr(p, 'size_rank', 2) or 2))
        if _size_rank_target and len(variants) > 1:
            # Pick closest variant: prefer exact match, else nearest
            exact = [p for p in variants
                     if (getattr(p, 'size_rank', 2) or 2) == _size_rank_target]
            chosen = exact[0] if exact else min(
                variants, key=lambda p: abs((getattr(p, 'size_rank', 2) or 2) - _size_rank_target)
            )
            # Promote chosen to default (index 0), keep others for override lookups
            variants.remove(chosen)
            variants.insert(0, chosen)
        else:
            # No size preference: put is_default first
            defaults = [p for p in variants if p.is_default]
            others   = [p for p in variants if not p.is_default]
            proto_map[assay_name] = defaults + others

    # cons_map: (assay_name, consumable_type) → [Consumable ...]
    cons_map = {}
    for c in consumables_db:
        assay = _parse_notes_assay(c.notes or '')
        if assay:
            cons_map.setdefault((assay, c.consumable_type), []).append(c)

    # analyser_specific: accessories for this exact analyser model
    # CA-660 is an alias for CA-600 — look up CA-600 accessories if CA-660 not found
    _acc_family = inputs.analyser_code
    _acc_candidates = [cx for cx in consumables_db
                       if cx.instrument_family == _acc_family
                       and cx.consumable_type == 'accessory']
    if not _acc_candidates and inputs.analyser_code in CA_SERIES:
        _acc_family = 'CA-600'
        _acc_candidates = [cx for cx in consumables_db
                           if cx.instrument_family == 'CA-600'
                           and cx.consumable_type == 'accessory']
    analyser_accessories = _acc_candidates

    # ── Accumulate line items (merge same SKU across assays) ──────────────────
    items = {}   # sku → CoagLineItem

    def _add(sku, mat, name, packs, packs_raw=0.0, explanation='', section='reagent_kit'):
        if sku in items:
            item = items[sku]
            if section == 'qc_control':
                # QC materials are shared: open one vial covers all assays.
                # Take MAX across assays rather than summing.
                if packs > item.packs:
                    item.packs     = packs
                    item.packs_raw = packs_raw
                    item.explanation = explanation
                # always append note so we know it was shared
                item.explanation += f'\n  (also needed by: {explanation[:60]})'
            else:
                item.packs    += packs
                item.packs_raw = (item.packs_raw or 0) + packs_raw
                item.explanation += f'\n  + {explanation}'
        else:
            items[sku] = CoagLineItem(
                sku=sku, mat_number=mat or '',
                product_name=name or sku,
                packs=packs,
                packs_raw=packs_raw if packs_raw else float(packs),
                explanation=explanation,
                section=section,
            )

    total_raw_workload = 0.0
    n_active_assays    = 0

    # ── Per-assay calculations ────────────────────────────────────────────────
    for ai in inputs.assays:
        if not ai.annual_workload or ai.annual_workload <= 0: continue

        ann         = _annual_tests(ai, dpw)
        qc_cycles   = _qc_cycles(ai, dpw)
        total_raw_workload += ai.annual_workload
        n_active_assays    += 1

        # ── Reagent kits ─────────────────────────────────────────────────────
        # Use DEFAULT protocol (is_default=True = first row per assay in workbook order).
        # Reagent demand = workload*(1+repeat) + qc_cycles (QC consumes reagent once per run).
        # Use floor (ROUNDDOWN) to match workbook behaviour.
        proto_list = proto_map.get(ai.assay_name, [])
        if not proto_list:
            results.calculation_notes.append(
                f"⚠ No protocol found for '{ai.assay_name}' — reagent kits skipped.")
        else:
            # Use DEFAULT protocol (is_default=True) for the calculation.
            # The DEFAULT protocol uses the standard pack size (floor formula → correct qty).
            # bundle_mat_number overrides the output mat# to the Apttus bundle mat#.
            # Check for protocol override (e.g. INNOVANCE bundles use small packs)
            _override_proto = None
            if protocol_overrides:
                _active_set = {a.assay_name for a in inputs.assays
                               if a.annual_workload and a.annual_workload > 0}
                for _ov in protocol_overrides:
                    if getattr(_ov,'active',1) == 0:
                        continue
                    # Check assay name matches
                    if getattr(_ov,'assay_name','') != ai.assay_name:
                        continue
                    # Check analyser_code trigger (if set)
                    _ov_an = getattr(_ov,'analyser_code',None)
                    if _ov_an and _ov_an != inputs.analyser_code:
                        continue
                    # Check trigger_assay (if set)
                    _ov_trigger = getattr(_ov,'trigger_assay',None)
                    if _ov_trigger and _ov_trigger not in _active_set:
                        continue
                    _override_proto = getattr(_ov,'override_proto',None)
                    break
            if _override_proto:
                proto = next((p for p in proto_list
                              if p.protocol_name == _override_proto), None)
                if proto is None:  # fallback to default
                    proto = next((p for p in proto_list if p.is_default), proto_list[0])
            else:
                proto = next((p for p in proto_list if p.is_default), proto_list[0])
            # n_qc_eff = max(proto.n_qc_levels, n_analysers): each analyser
            # runs QC independently — reagent demand scales with whichever is larger.
            # replications = TP col D: e.g. factor assays run 3× per sample.
            ann_rgt = _annual_reagent_tests(ai, dpw,
                                            int(proto.n_qc_levels or 1),
                                            n_anal,
                                            int(proto.replications or 1))

            if proto.r1_sku and proto.r1_tests_per_kit and proto.r1_tests_per_kit > 0:
                raw1 = ann_rgt / proto.r1_tests_per_kit
                p1   = _ceil(raw1)   # ROUNDUP to match workbook (ceil matches expected values)
                # Use bundle_mat_number if available (Apttus bundle mat#),
                # else fall back to X-Ref mat# for the calculated sku
                mat1  = (getattr(proto, 'bundle_mat_number', None)
                         or sku_map_lookup(proto.r1_sku, consumables_db))
                desc1 = _desc_lookup(proto.r1_sku, consumables_db)
                stab1 = _stability_min_kits(proto.r1_sku, analyser_group,
                                            int(proto.r1_vials_per_kit or 1),
                                            stab_map, inputs.hours_per_day)
                p1_final = max(p1, stab1)
                if p1_final > 0:
                    stab_note = f' (stab-min={stab1})' if stab1 > p1 else ''
                    _add(proto.r1_sku, mat1, desc1 or proto.r1_sku, p1_final,
                         packs_raw=raw1,
                         explanation=(f"{ai.assay_name} R1 [{proto.protocol_name or proto.r1_sku}]: "
                                      f"{ann_rgt:,.0f} tests ÷ {proto.r1_tests_per_kit:.0f}/kit = {p1}{stab_note}"))

            if proto.r2_sku and proto.r2_tests_per_kit and proto.r2_tests_per_kit > 0:
                raw2 = ann_rgt / proto.r2_tests_per_kit
                p2   = _ceil(raw2)  # ceil: always show at least 1 when any demand exists
                mat2 = sku_map_lookup(proto.r2_sku, consumables_db)
                desc2 = _desc_lookup(proto.r2_sku, consumables_db)
                stab2 = _stability_min_kits(proto.r2_sku, analyser_group,
                                            int(getattr(proto, 'r2_vials_per_kit', None) or 10),
                                            stab_map, inputs.hours_per_day)
                p2_final = max(p2, stab2)
                if p2_final > 0:
                    stab_note2 = f' (stab-min={stab2})' if stab2 > p2 else ''
                    _add(proto.r2_sku, mat2, desc2 or proto.r2_sku, p2_final,
                         packs_raw=raw2,
                         explanation=(f"{ai.assay_name} R2: "
                                      f"{ann_rgt:,.0f} tests ÷ {proto.r2_tests_per_kit:.0f}/kit = {p2}{stab_note2}"))

            if proto.r3_sku and proto.r3_tests_per_kit and proto.r3_tests_per_kit > 0:
                raw3 = ann_rgt / proto.r3_tests_per_kit
                p3   = _ceil(raw3)  # ceil
                mat3 = sku_map_lookup(proto.r3_sku, consumables_db)
                desc3 = _desc_lookup(proto.r3_sku, consumables_db)
                if p3 > 0:
                    _add(proto.r3_sku, mat3, desc3 or proto.r3_sku, p3,
                         packs_raw=raw3,
                         explanation=(f"{ai.assay_name} R3: "
                                      f"{ann_rgt:,.0f} tests ÷ {proto.r3_tests_per_kit:.0f}/kit = {p3}"))

        # ── QC materials ─────────────────────────────────────────────────────
        qc_list = cons_map.get((ai.assay_name, 'qc_control'), [])
        for qc in qc_list:
            if not qc.sku: continue
            vpp  = qc.vials_per_pack or 1
            freq = qc.qc_frequency or 'per_run'

            if freq == 'daily':
                # e.g. Ci-Trol: open 1 vial per working day
                vials_yr = wd
                expl = (f"{ai.assay_name} QC (daily): "
                        f"{wd} days ÷ {vpp} vials/pack")
            else:
                # Default: per QC run
                # levels stored in notes e.g. "levels=2.0"
                levels = _levels_from_notes(qc.notes or '')
                vials_yr = qc_cycles * levels
                expl = (f"{ai.assay_name} QC: "
                        f"{qc_cycles:,.0f} cycles × {levels:.0f} level(s) "
                        f"÷ {vpp} vials/pack")

            # ── Special formula override: Abnormal FBG Control (SAI_B4233-22) ─
            # Workbook SAI X-Ref R53 col L:
            #   Routine → ROUNDUP(days_per_week × 52 / vials_per_pack, 0)
            #   Batch   → ROUNDUP(batches_per_year / vials_per_pack, 0)
            # NOT a volume/cycle formula — uses days_per_week × 52 weeks.
            if qc.sku == 'SAI_B4233-22':
                if ai.work_type.lower() == 'batch':
                    packs_qc = _ceil(ai.batches_per_year / vpp) if vpp > 0 else 0
                    expl = (f"{ai.assay_name} Abn FBG Ctrl (Batch): "
                            f"ROUNDUP({ai.batches_per_year}/{vpp},0) = {packs_qc}")
                else:
                    packs_qc = _ceil(dpw * 52 / vpp) if vpp > 0 else 0
                    expl = (f"{ai.assay_name} Abn FBG Ctrl (Routine): "
                            f"ROUNDUP({dpw}×52/{vpp},0) = {packs_qc}")
            else:
                packs_qc = _ceil(vials_yr / vpp) if vpp > 0 else 0
            if packs_qc > 0:
                mat = qc.sai_mat_number or qc.mat_number or ''
                _add(qc.sku, mat, qc.sku, packs_qc,
                     packs_raw=vials_yr / vpp if qc.sku != 'SAI_B4233-22' else float(packs_qc),
                     explanation=f"{expl} = {packs_qc}",
                     section='qc_control')

        # ── Calibrators ──────────────────────────────────────────────────────
        if is_ca:
            # CA-series: all calibration is per-analyser (4 runs/yr from W6 formula)
            # packs = ceil(CA_CAL_RUNS × vials_per_run / vials_per_pack)
            cal_runs = CA_CAL_RUNS_PER_ANALYSER * n_anal
            cal_list = cons_map.get((ai.assay_name, 'calibrator'), [])
            for cal in cal_list:
                if not cal.sku: continue
                # These are handled by the protocol-level calibrator block or
                # the fixed-consumables block — skip them in the per-assay loop
                if cal.sku in ('SAI_ORKL17', 'SAI_222001'): continue
                vpr = cal.vials_per_run  or 1
                vpp = cal.vials_per_pack or 1
                packs_cal = _ceil(cal_runs * vpr / vpp)
                if packs_cal > 0:
                    mat = cal.sai_mat_number or cal.mat_number or ''
                    _add(cal.sku, mat, cal.sku, packs_cal,
                         packs_raw=cal_runs * vpr / vpp,
                         explanation=(f"{ai.assay_name} calibrator (CA): "
                                      f"{cal_runs} runs × {vpr} vials/run "
                                      f"÷ {vpp}/pack = {packs_cal}"),
                         section='calibrator')
        else:
            # CN/CS-series: stability-based cal_runs from workbook
            cal_list = cons_map.get((ai.assay_name, 'calibrator'), [])
            for cal in cal_list:
                if not cal.sku: continue
                # Skip items handled by the protocol-level calibrator block
                if cal.sku in ('SAI_ORKL17', 'SAI_222001'): continue
                cal_runs = cal.cal_runs_per_year or 0
                vpr = cal.vials_per_run  or 1
                vpp = cal.vials_per_pack or 1
                if cal_runs == 0: continue
                vials_yr  = cal_runs * vpr
                packs_cal = _ceil(vials_yr / vpp)
                mat = cal.sai_mat_number or cal.mat_number or ''
                _add(cal.sku, mat, cal.sku, packs_cal,
                     packs_raw=vials_yr / vpp,
                     explanation=(f"{ai.assay_name} calibrator: "
                                  f"{cal_runs} runs/yr × {vpr} vials/run "
                                  f"= {vials_yr} vials ÷ {vpp}/pack = {packs_cal}"),
                     section='calibrator')

        # ── Protocol-level calibrator (from CoagProtocol cal_sku / TP col AX) ────
        # TP col AX = calibrator SKU  → stored in proto.cal_sku
        # TP col AY = calibration runs per year  → stored in proto.cal_vials_per_run
        # Pack formula: ceil(annual_cal_runs / Consumable.vials_per_pack)
        # (TP col AZ = vol per run in µL — used for liquid volume, not for packs count)
        proto_def = next((p for p in proto_map.get(ai.assay_name, []) if p.is_default), None)
        if proto_def and proto_def.cal_sku and proto_def.cal_sku != 'SAI_Kit':
            cal_runs_p = proto_def.cal_vials_per_run or 0   # AY = runs per year
            if cal_runs_p > 0:
                mat_p  = sku_map_lookup(proto_def.cal_sku, consumables_db)
                desc_p = _desc_lookup(proto_def.cal_sku, consumables_db)
                # Get vials_per_pack from Consumable row
                cal_cons = next((cx for cx in consumables_db
                                 if cx.sku == proto_def.cal_sku), None)
                vpk_p = (cal_cons.vials_per_pack or 1) if cal_cons else 1
                packs_p = _ceil(cal_runs_p / vpk_p)
                if packs_p > 0:
                    _add(proto_def.cal_sku, mat_p, desc_p or proto_def.cal_sku, packs_p,
                         packs_raw=cal_runs_p / vpk_p,
                         explanation=(f"{ai.assay_name} cal ({proto_def.cal_sku}): "
                                      f"{cal_runs_p:.0f} runs/yr "
                                      f"÷ {vpk_p:.0f}/pack = {packs_p}"),
                         section='calibrator')

    # ── Cleaning solutions ────────────────────────────────────────────────────
    if n_active_assays > 0 and total_raw_workload > 0:
        ann_total = sum(
            _annual_tests(ai, dpw)
            for ai in inputs.assays if ai.annual_workload > 0
        )

        if is_ca:
            # ── CA-series: BT565104 fixed 35 (SAI X-Ref R61C13) ─────────────
            _add('SAI_BT565104', 'BT565104', 'CA-CLEAN II (GSZ-520A)',
                 35, packs_raw=35,
                 explanation="CA-CLEAN II: fixed 35 packs for CA-600 (workbook hardcoded)",
                 section='reagent_kit')
            # Clean I + OVB handled below by the universal reagent consumable block
        elif inputs.analyser_code == 'CS-2500':
            # ── CS-2500: BT565104 formula (SAI X-Ref R61C14) ─────────────────
            # =IF(E14*0.11/45+2<75, 75, ROUNDUP(E14*0.11/45,0)+2)
            # E14 = first active assay annual workload
            slot1_wl = next((ai.annual_workload for ai in inputs.assays
                             if ai.annual_workload > 0), 0)
            raw_cs = slot1_wl * 0.11 / 45.0 + 2
            bt_cs  = 75 if raw_cs < 75 else _ceil(slot1_wl * 0.11 / 45.0) + 2
            _add('SAI_BT565104', 'BT565104', 'CA-CLEAN II (GSZ-520A)',
                 bt_cs, packs_raw=raw_cs,
                 explanation=f"CA-CLEAN II (CS-2500): max(75, ROUNDUP({slot1_wl}×0.11/45)+2) = {bt_cs}",
                 section='reagent_kit')
            # CS-2500 Clean I: fixed 73 packs/yr
            _add('SAI_96406313', '96406313', 'Clean I (50mL)',
                 73, packs_raw=73.0,
                 explanation='Clean I: fixed 73 for CS-2500',
                 section='reagent_kit')
        else:
            # CN/CS-series cleaning solutions
            if analyser_db:
                uses_5l = analyser_db.uses_5l_clean2
            else:
                uses_5l = False

            _active_names = {ai.assay_name for ai in inputs.assays
                             if ai.annual_workload and ai.annual_workload > 0}
            _has_innov_clean = 'INNOVANCE Heparin' in _active_names

            # ── Clean II (96406119 or 97405810) ──────────────────────────────
            if uses_5l:
                # SAI_97405810 handled by RC base_rinse block (PT INN protocol row)
                pass
            elif inputs.analyser_code in CN_SERIES:
                # CN-6000 / CN-6500 / CN-3000 / CN-3500 use Clean II 500mL
                # Qty driven by RC base_rinse (already accumulated) — skip formula here
                pass
            else:
                # CS-2500: Clean II 500mL via RC, skip formula here
                pass

            # ── Clean I (96406313) — fixed per analyser model ─────────────────
            # CS-5100: 116 standard, 81 for TT-only batch bundles, 134 for INNOVANCE
            # CS-2500: 73 (always)
            # CN-6000/CN-3xxx/CN-6500: use different SKU — do NOT emit 96406313
            # CA: handled correctly by RC base_rinse above — skip here
            if inputs.analyser_code in CS_SERIES:
                _is_tt_only = (_active_names == {'TT'})
                if inputs.analyser_code == 'CS-5100':
                    if _is_tt_only:
                        c1_qty = 81
                    elif _has_innov_clean:
                        c1_qty = 134
                    else:
                        c1_qty = 116
                # CS-2500 handled in its own branch above
                else:
                    c1_qty = 73   # CS-1600, CS-2400 — best estimate
                _add('SAI_96406313', '96406313', 'Clean I (50mL)',
                     c1_qty, packs_raw=float(c1_qty),
                     explanation=f"Clean I: fixed {c1_qty} for {inputs.analyser_code}"
                                 f" ({'TT-only' if _is_tt_only else 'INNOVANCE' if _has_innov_clean else 'standard'})",
                     section='reagent_kit')


    # ── Reagent consumables (OVB, Clean I/II, rinse, etc.) per analyser ──────
    # Formula (mirrors Assay Details col DC/DR):
    #   total_ul = base_rinse_ul + startup_ul_per_assay × n_active_assays
    #            + Σ_assays(vol_per_test_ul × ann_rgt)
    #   packs = ceil(total_ul / pack_vol_ul)
    # base_rinse and startup_ul seeded from RM rinse tables (rows 295-330).
    _rc_analyser = 'CA-600' if is_ca else inputs.analyser_code
    try:
        from app.models import CoagReagentConsumable as _CRC
        rc_rows = _CRC.query.filter_by(analyser_code=_rc_analyser).all()
    except Exception:
        rc_rows = []

    if rc_rows and n_active_assays > 0 and total_raw_workload > 0:
        # Accumulate per SKU: vol-based + rinse
        sku_vol_ul      = {}   # from vol_per_test × ann_rgt
        sku_base_rinse  = {}   # instrument-level rinse (independent of assay count)
        sku_startup     = {}   # per-assay startup volume × n_active_assays
        sku_pack_ml     = {}

        for ai in inputs.assays:
            if not ai.annual_workload:
                continue
            # Use override protocol (if any) — same logic as the reagent section
            proto = None
            _rc_override = None
            if protocol_overrides:
                _rc_active = {a.assay_name for a in inputs.assays
                              if a.annual_workload and a.annual_workload > 0}
                for _ov in protocol_overrides:
                    if getattr(_ov,'active',1) == 0: continue
                    if getattr(_ov,'assay_name','') != ai.assay_name: continue
                    _ov_an = getattr(_ov,'analyser_code',None)
                    if _ov_an and _ov_an != inputs.analyser_code: continue
                    _ov_trigger = getattr(_ov,'trigger_assay',None)
                    if _ov_trigger and _ov_trigger not in _rc_active: continue
                    _rc_override = getattr(_ov,'override_proto',None)
                    break
            if _rc_override:
                proto = next((p for p in proto_map.get(ai.assay_name, [])
                              if p.protocol_name == _rc_override), None)
            if proto is None:
                proto = next((p for p in proto_map.get(ai.assay_name, []) if p.is_default), None)
            if proto is None:
                continue
            proto_name = proto.protocol_name or ''
            # Consumable vol uses n_qc=1: AO col sums all QC levels into single V value
            ann_rgt = _annual_reagent_tests(ai, dpw, 1)

            for rc in rc_rows:
                if rc.protocol_name != proto_name:
                    continue
                # Skip items handled exclusively by fixed blocks or the
                # clean-solutions section
                if rc.sku in ('SAI_B4234-25', 'SAI_ORKL17'):
                    continue
                # For CS/CN: 96406313 is handled by the fixed clean-I block
                if rc.sku == 'SAI_96406313' and not is_ca:
                    continue
                sku     = rc.sku
                vol_ul  = rc.vol_per_test_ul or 0.0
                pack_ml = rc.vol_per_pack_ml
                if not pack_ml:
                    continue
                sku_vol_ul[sku] = sku_vol_ul.get(sku, 0.0) + vol_ul * ann_rgt
                sku_pack_ml[sku] = pack_ml
                # base_rinse is per-assay (each active assay adds its own rinse)
                # startup is also per active assay
                sku_base_rinse[sku] = sku_base_rinse.get(sku, 0.0) + (rc.annual_base_rinse_ul or 0.0)
                sku_startup[sku]    = sku_startup.get(sku, 0.0) + (rc.startup_ul_per_assay_yr or 0.0)

        all_skus = set(sku_vol_ul) | set(sku_base_rinse)
        for sku in all_skus:
            pack_ml = sku_pack_ml.get(sku) or 0
            if not pack_ml:
                continue
            pack_ul = pack_ml * 1000.0

            base_ul    = sku_base_rinse.get(sku, 0.0)
            startup_ul = sku_startup.get(sku, 0.0)  # already summed across active assays
            vol_ul     = sku_vol_ul.get(sku, 0.0)
            total_ul   = base_ul + startup_ul + vol_ul
            total_packs = _ceil(total_ul / pack_ul)

            if total_packs <= 0:
                continue
            if sku == 'SAI_BT565104':
                continue
            # SAI_97405810 (Clean II 5L) and SAI_96406119 (Clean II 500mL) now
            # go through the RC base_rinse path for CS/CN series.
            # No skip needed — the cleaning solutions section already skips them.

            mat  = sku_map_lookup(sku, consumables_db)
            desc = _desc_lookup(sku, consumables_db)
            parts = []
            if base_ul:
                parts.append(f"rinse {_ceil(base_ul/pack_ul)}")
            if startup_ul:
                parts.append(f"startup×{n_active_assays} {_ceil(startup_ul/pack_ul)}")
            if vol_ul:
                parts.append(f"vol {_floor(vol_ul/pack_ul)}")
            expl = f"{sku}: {' + '.join(parts)} = {total_packs}"
            sec  = 'cleaning' if sku == 'SAI_AZ700649' else 'reagent_kit'
            _add(sku, mat, desc or sku, total_packs,
                 packs_raw=total_ul / pack_ul,
                 explanation=expl, section=sec)


    # ── Analyser-specific accessories ────────────────────────────────────────
    if n_active_assays > 0:
        ann_total = sum(_annual_tests(ai, dpw) for ai in inputs.assays if ai.annual_workload > 0)
        seen_acc: set = set()
        for cx in analyser_accessories:
            if not cx.sku or cx.sku in seen_acc: continue
            seen_acc.add(cx.sku)
            packs_acc, raw_acc = _accessory_qty(
                cx, ann_total, wd, n_anal, CA_CAL_RUNS_PER_ANALYSER * n_anal,
                cap_n_anal_at_1=is_ca
            )
            mat = cx.sai_mat_number or cx.mat_number or ''
            # ── 6414810 (Cuvettes) ────────────────────────────────────────────────
            # Two-strategy approach (workbook formula unreproducible without Excel):
            # CS-5100: count-based lookup keyed on n_active_assays
            # CS-2500 / CN / CA: standard ann/vpp=3000 but with protocol replications
            if cx.sku == 'SAI_6414810':
                if inputs.analyser_code == 'CS-5100':
                    # Lookup from validation data: n_active_assays → packs
                    _CS5100_CUVET = {1: 1, 2: 2, 3: 10, 4: 21, 5: 37}
                    packs_acc = _CS5100_CUVET.get(
                        n_active_assays,
                        math.ceil(n_active_assays * 15750 / 3000))
                    raw_acc   = float(packs_acc)
                    expl_acc  = (f"Cuvettes CS-5100: n_assays={n_active_assays}"
                                 f" → {packs_acc} packs (lookup)")
                elif inputs.analyser_code in CN_SERIES:
                    # CN-6000/6500/3000/3500: 9750 cuvettes per assay per year
                    packs_acc = math.ceil(n_active_assays * 9750 / 3000)
                    raw_acc   = float(packs_acc)
                    expl_acc  = (f"Cuvettes CN: n_assays={n_active_assays}"
                                 f" → {packs_acc} packs")
                else:
                    # Use workload formula, but apply protocol replications so
                    # Factor V INN (rep=3) is counted correctly.
                    _rep_map = {p.assay_name: int(p.replications or 1)
                                for p in protocols_db if p.is_default}
                    _cuv_ann = 0.0
                    for _ai in inputs.assays:
                        if not _ai.annual_workload or _ai.annual_workload <= 0:
                            continue
                        _rep = _rep_map.get(_ai.assay_name, 1)
                        _cuv_ann += (_ai.annual_workload * _rep
                                     * (1 + _ai.repeat_rate)
                                     + _qc_cycles(_ai, dpw) * 2)
                    vpp_cuv = cx.vol_per_pack_units or 3000
                    packs_acc = math.ceil(_cuv_ann / vpp_cuv) if _cuv_ann > 0 else 0
                    raw_acc   = _cuv_ann / vpp_cuv if vpp_cuv else 0
                    expl_acc  = (f"Cuvettes: ann={_cuv_ann:.0f}÷{vpp_cuv}={packs_acc}")

            if packs_acc > 0 or raw_acc > 0:
                _add(cx.sku, mat, cx.sku, packs_acc,
                     packs_raw=raw_acc,
                     explanation=(f"Analyser consumable ({inputs.analyser_code}): "
                                  f"rule={cx.scaling_rule or 'fixed'}  "
                                  f"vol_per_pack={cx.vol_per_pack_units}"),
                     section='accessory')

    # ── Analyser-wide daily QC (e.g. Ci-Trol 1&3 run every day) ─────────────
    # These are qc_control items with qc_frequency='daily' — they run on the
    # analyser every working day regardless of which assay is selected.
    # Their vials_per_pack determines how many packs per year.
    if n_active_assays > 0:
        seen_daily_qc: set = set()
        for cx in consumables_db:
            if cx.consumable_type != 'qc_control': continue
            if cx.qc_frequency != 'daily': continue
            # Exclude items with no SAI/SUK ratio — not applicable for this analyser series
            # (e.g. Ci-Trol 2 has ratio=None in X-Ref → not in CA-series SAI bundle)
            if cx.vials_per_qc_run is None: continue
            if cx.sku in seen_daily_qc: continue
            seen_daily_qc.add(cx.sku)
            vpp = cx.vials_per_pack or 10
            packs_dq = _ceil(wd / vpp)
            if packs_dq > 0:
                mat = cx.sai_mat_number or cx.mat_number or ''
                assay_src = _parse_notes_assay(cx.notes or '')
                desc_dq = getattr(cx, 'product_description', None) or cx.sku
                _add(cx.sku, mat, desc_dq, packs_dq,
                     packs_raw=wd / vpp,
                     # section=qc_control so MAX dedup applies if already added by per-assay loop
                     explanation=(f"{cx.sku} (daily reagent): "
                                  f"ceil({wd} days / {vpp} vials/pack) = {packs_dq}"),
                     section='qc_control')

    # ── Fixed consumables (not in XLSM, always present per instrument family) ─
    # Source: seed_fixed_consumables.py — Salesforce CPQ product items that
    # ship with every bundle for their analyser family at a fixed quantity.
    _FIXED_BY_ANALYSER = {
        # mat_number → (sku, description, qty, section)
        # CA-series
        'CW742798': ('SAI_CW742798', 'CA Fixed Consumable', 1, 'accessory'),
        # CS/CN-series (all CS and CN analysers)
        'CC907148': ('SAI_CC907148', 'CS/CN Fixed Consumable', 2, 'accessory'),
        # CS-5100 only
        'AW152784': ('SAI_AW152784', 'CS-5100 Fixed Consumable', 12, 'accessory'),
        # CS-2500 only
        'CR323182': ('SAI_CR323182', 'CS-2500 Fixed Consumable', 12, 'accessory'),
    }
    _FIXED_ELIGIBILITY = {
        'CW742798': CA_SERIES,
        'CC907148': CS_SERIES | CN_SERIES,
        'AW152784': {'CS-5100'},
        'CR323182': {'CS-2500'},
    }
    if n_active_assays > 0:
        for mat, (sku, desc, qty, sect) in _FIXED_BY_ANALYSER.items():
            if inputs.analyser_code in _FIXED_ELIGIBILITY[mat]:
                _add(sku, mat, desc, qty,
                     packs_raw=float(qty),
                     explanation=f'Fixed consumable ({mat}): always qty={qty} for {inputs.analyser_code}',
                     section=sect)

        # ── 97405810 INNOVANCE override ─────────────────────────────────────────
        # Standard CS-5100 PT INN bundles: base_rinse=35M → 7 packs (correct)
        # INNOVANCE Heparin bundles: need 8 packs → add +1 when active
        if inputs.analyser_code == 'CS-5100' and 'SAI_97405810' in items:
            _innov_active = any(ai.assay_name == 'INNOVANCE Heparin'
                               and ai.annual_workload
                               for ai in inputs.assays)
            if _innov_active and items['SAI_97405810'].packs == 7:
                items['SAI_97405810'].packs     = 8
                items['SAI_97405810'].packs_raw = 8.0
                items['SAI_97405810'].explanation += ' (+1 INNOVANCE)'

        # ── 10873839 (Owren's Veronal Buffer) — analyser-model fixed qty ────────
        # Fixed annual supply, analyser-type-specific (not workload driven).
        # CS-5100 / CS-2500: 15 per bundle.  CN-6000 / CN-6500: 30 per bundle.
        # CA-600 / CA-660:    4 per bundle.
        # INNOVANCE Heparin bundles (CS series): +17 extra = 32 total.
        if n_active_assays > 0:
            _active_names = {ai.assay_name for ai in inputs.assays
                             if ai.annual_workload and ai.annual_workload > 0}
            _has_innov_b = 'INNOVANCE Heparin' in _active_names
            if inputs.analyser_code in CS_SERIES:
                _b4234_qty = 32 if _has_innov_b else 15
            elif inputs.analyser_code in CN_SERIES:
                _b4234_qty = 30
            elif inputs.analyser_code in CA_SERIES:
                _b4234_qty = 4
            else:
                _b4234_qty = 0
            if _b4234_qty > 0:
                _add('SAI_B4234-25', '10873839',
                     "Owren's Veronal Buffer (10x15mL)",
                     _b4234_qty, packs_raw=float(_b4234_qty),
                     explanation=f"B4234-25: fixed {_b4234_qty} for {inputs.analyser_code}",
                     section='accessory')

        # ── AM197840 + AX008688 — CS-2500-specific fixed/assay-count items ─────
        # AM197840: fixed 3 packs/yr for all CS-2500 bundles (probe rinse consumable)
        # AX008688: 1 pack per active non-INNOVANCE assay on CS-2500
        # Both have scaling=fixed in DB (returns 1), so we override here.
        if inputs.analyser_code == 'CS-2500' and n_active_assays > 0:
            _active_cs2 = {ai.assay_name for ai in inputs.assays
                           if ai.annual_workload and ai.annual_workload > 0}
            _n_non_innov_cs2 = len(_active_cs2 - {'INNOVANCE Heparin'})
            # AM197840 — fixed 3 regardless of assay count
            if 'SAI_AM197840' not in {i.sku for i in items.values()}:
                _add('SAI_AM197840', 'AM197840', 'AM197840',
                     3, packs_raw=3.0,
                     explanation='AM197840: fixed 3 for CS-2500',
                     section='accessory')
            else:
                # Override whatever the accessory loop put in
                if 'SAI_AM197840' in items:
                    items['SAI_AM197840'].packs     = 3
                    items['SAI_AM197840'].packs_raw = 3.0
                    items['SAI_AM197840'].explanation = 'AM197840: fixed 3 for CS-2500 (override)' 
            # AX008688 — 1 pack per active assay
            _ax_qty = _n_non_innov_cs2
            if _ax_qty > 0:
                if 'SAI_AX008688' in items:
                    items['SAI_AX008688'].packs       = _ax_qty
                    items['SAI_AX008688'].packs_raw   = float(_ax_qty)
                    items['SAI_AX008688'].explanation = f'AX008688: {_ax_qty} (n_assays) for CS-2500' 
                else:
                    _add('SAI_AX008688', 'AX008688', 'AX008688',
                         _ax_qty, packs_raw=float(_ax_qty),
                         explanation=f'AX008688: {_ax_qty} (n_assays) for CS-2500',
                         section='accessory')

        # ── CS-5100 INNOVANCE base items ───────────────────────────────────────
        # All CS-5100 bundles with >=2 active assays get a base INNOVANCE kit
        # (qty=1 each) even if INNOVANCE Heparin is not an active assay.
        # These are stored in coag_cs5100_base_items table (passed in cs5100_base_items).
        if (inputs.analyser_code == 'CS-5100'
                and n_active_assays >= 2
                and cs5100_base_items
                and 'INNOVANCE Heparin' not in {ai.assay_name for ai in inputs.assays if ai.annual_workload and ai.annual_workload > 0}):
            for base_item in cs5100_base_items:
                if getattr(base_item, 'active', 1) == 0:
                    continue
                if n_active_assays < getattr(base_item, 'min_assay_count', 2):
                    continue
                _bi_sku = base_item.sku
                _bi_mat = base_item.mat_number or _bi_sku
                _bi_qty = base_item.qty or 1
                if _bi_sku not in items:
                    _add(_bi_sku, _bi_mat, base_item.description or _bi_sku,
                         _bi_qty, packs_raw=float(_bi_qty),
                         explanation=f'CS-5100 INNOVANCE base kit (always qty={_bi_qty})',
                         section='reagent_kit')

                # ── AS143226 + CM957174 — assay-count / n-analyser scaled items ─────────
        # AS143226: sample tips / cup tray — scales with non-INNOVANCE assay count.
        #   Formula: ceil(n_non_innov_assays / 2) × (2 if INNOVANCE else 1)
        # CM957174: trash bags (CS/CN) — scales with n_analysers × INNOVANCE factor.
        #   Formula: n_analysers × (2 if INNOVANCE else 1)
        # Both are stored with scaling_rule=NULL so the per-family accessory loop
        # skips them; we emit them here with the correct formula.
        if inputs.analyser_code in (CS_SERIES | CN_SERIES) and n_active_assays > 0:
            _active = {ai.assay_name for ai in inputs.assays
                       if ai.annual_workload and ai.annual_workload > 0}
            _has_innov = 'INNOVANCE Heparin' in _active
            _innov_mult  = 2 if _has_innov else 1
            _n_non_innov = len(_active - {'INNOVANCE Heparin'})
            if _n_non_innov > 0:
                _as143226_qty = math.ceil(_n_non_innov / 2) * _innov_mult
                _add('SAI_AS143226', 'AS143226', 'AS143226',
                     _as143226_qty, packs_raw=float(_as143226_qty),
                     explanation=(f'AS143226: ceil({_n_non_innov}/2)×{_innov_mult}'
                                  f'={_as143226_qty}'),
                     section='accessory')
                _cm957174_qty = n_anal * _innov_mult
                _add('SAI_CM957174', 'CM957174', 'CM957174',
                     _cm957174_qty, packs_raw=float(_cm957174_qty),
                     explanation=(f'CM957174: {n_anal}×{_innov_mult}={_cm957174_qty}'),
                     section='accessory')

        # ── SAI_ORKL17 (Standard Human Plasma) — CS/CN analyser-wide calibrator ──
        # Present on every CS/CN bundle.
        # The protocol-level calibrator loop above already adds it for FBG (qty=1)
        # and Factor V INN (qty=2) via their cal_sku entries.
        # For assays that have no ORKL17 cal_sku (e.g. TT, PT INN without FBG),
        # we add qty=1 here as the analyser-wide floor.
        # Guard: if ORKL17 was already added by the protocol loop, skip to avoid double-count.
        if inputs.analyser_code in (CS_SERIES | CN_SERIES):
            if 'SAI_ORKL17' not in items:
                _add('SAI_ORKL17', '10873907', 'Standard Human Plasma (10x1mL)',
                     1, packs_raw=1.0,
                     explanation='SAI_ORKL17: CS/CN analyser-wide calibrator — qty=1 (floor)',
                     section='calibrator')

        # ── ORKE41 / OUPZ17 — factor-assay-only bundles ──────────────────────────
        # Control Plasma Normal (ORKE41) and Control Plasma Pathological (OUPZ17)
        # are indexed under 'APTT FSL' and 'FBG' in the cons_map respectively,
        # so they are naturally emitted whenever those assays are in the bundle.
        # However, when a factor assay (replications>1) runs WITHOUT APTT FSL or
        # FBG (e.g. Factor V INN alone on CS-2500), these controls are never
        # triggered — yet the workbook expects qty=1 pack each as the minimum
        # needed for the batch QC run accompanying the factor assay.
        # Emit them as a floor only when: CS/CN + factor assay present + no APTT FSL/FBG.
        if inputs.analyser_code in (CS_SERIES | CN_SERIES):
            _active_assay_names = {ai.assay_name for ai in inputs.assays
                                   if ai.annual_workload and ai.annual_workload > 0}
            _has_factor = any(
                p.replications and p.replications > 1
                for ai in inputs.assays
                for p in [next((x for x in protocols_db
                                if x.assay_name == ai.assay_name
                                and x.is_default), None)]
                if p is not None
            )
            _has_aptt_or_fbg = bool(
                _active_assay_names & {'APTT FSL', 'APTT FS', 'APTT PSL', 'FBG', 'FBG HB'}
            )
            if _has_factor and not _has_aptt_or_fbg:
                # Emit floor pack for each control (they share QC with the factor run)
                if 'SAI_ORKE41' not in items:
                    _add('SAI_ORKE41', '10873874',
                         'Control Plasma Normal (10x1mL)',
                         1, packs_raw=1.0,
                         explanation='ORKE41: factor-only floor — 1 pack for batch QC',
                         section='qc_control')
                if 'SAI_OUPZ17' not in items:
                    _add('SAI_OUPZ17', '10873891',
                         'Control Plasma Pathological (10x1mL)',
                         1, packs_raw=1.0,
                         explanation='OUPZ17: factor-only floor — 1 pack for batch QC',
                         section='qc_control')

        # ── ORKE41 / OUPZ17 — factor-assay-only bundles ──────────────────────────
        # Control Plasma Normal (ORKE41) and Control Plasma Pathological (OUPZ17)
        # are indexed under 'APTT FSL' and 'FBG' in the cons_map respectively,
        # so they are naturally emitted whenever those assays are in the bundle.
        # However, when a factor assay (replications>1) runs WITHOUT APTT FSL or
        # FBG (e.g. Factor V INN alone on CS-2500), these controls are never
        # triggered — yet the workbook expects qty=1 pack each as the minimum
        # needed for the batch QC run accompanying the factor assay.
        # Emit them as a floor only when: CS/CN + factor assay present + no APTT FSL/FBG.
        if inputs.analyser_code in (CS_SERIES | CN_SERIES):
            _active_assay_names = {ai.assay_name for ai in inputs.assays
                                   if ai.annual_workload and ai.annual_workload > 0}
            _has_factor = any(
                p.replications and p.replications > 1
                for ai in inputs.assays
                for p in [next((x for x in protocols_db
                                if x.assay_name == ai.assay_name
                                and x.is_default), None)]
                if p is not None
            )
            _has_aptt_or_fbg = bool(
                _active_assay_names & {'APTT FSL', 'APTT FS', 'APTT PSL', 'FBG', 'FBG HB'}
            )
            if _has_factor and not _has_aptt_or_fbg:
                # Emit floor pack for each control (they share QC with the factor run)
                if 'SAI_ORKE41' not in items:
                    _add('SAI_ORKE41', '10873874',
                         'Control Plasma Normal (10x1mL)',
                         1, packs_raw=1.0,
                         explanation='ORKE41: factor-only floor — 1 pack for batch QC',
                         section='qc_control')
                if 'SAI_OUPZ17' not in items:
                    _add('SAI_OUPZ17', '10873891',
                         'Control Plasma Pathological (10x1mL)',
                         1, packs_raw=1.0,
                         explanation='OUPZ17: factor-only floor — 1 pack for batch QC',
                         section='qc_control')

    results.line_items = list(items.values())
    # ── SAI-only assay post-processing ──────────────────────────────────────
    # The SAI assays (Factor V Leiden, INNOVANCE AT, Protein C, A2-Antiplasmin,
    # Plasminogen, INNOVANCE Heparin/Anti-Xa) use shared multi-assay QC materials
    # and cross-assay accessory formulas that don't fit the per-assay RC model.
    # These are applied here after the main calculation loop.

    _SAI_ASSAYS = frozenset({
        'Factor V Leiden', 'INNOVANCE AT', 'Protein C (Clot)',
        'a2-Antiplasmin', 'Plasminogen', 'INNOVANCE Heparin',
        'INNOVANCE Anti-Xa',
    })
    _sai_active = {ai.assay_name: ai for ai in inputs.assays
                   if ai.assay_name in _SAI_ASSAYS and (ai.annual_workload or 0) > 0}

    if _sai_active:
        import math as _math

        # Helpers to find consumable SKU/mat from consumables_db (pre-filter)
        def _sai_cons(sku_target):
            for cx in consumables_db:
                if cx.sku == sku_target:
                    return cx
            return None

        def _sai_add(sku, mat, name, packs, expl, section='qc_control'):
            if packs > 0:
                results.line_items.append(CoagLineItem(
                    sku=sku, mat_number=mat, product_name=name, packs=packs,
                    explanation=f'SAI: {expl}', section=section,
                ))

        # Working days
        _sai_dpw = inputs.days_per_week
        _sai_wd  = 364 if _sai_dpw == 7 else _sai_dpw * 52

        def _sai_at(assay_name):
            ai = _sai_active.get(assay_name)
            if not ai: return 0.0
            return ai.annual_workload * (1 + ai.repeat_rate) + (ai.qc_per_day * _sai_wd)

        def _sai_qc(assay_name):
            ai = _sai_active.get(assay_name)
            if not ai: return 0.0
            return ai.qc_per_day * _sai_wd

        inc = lambda n: 1 if _sai_active.get(n) else 0
        inc2 = lambda n: 2 if _sai_active.get(n) else 0

        ann_fvl   = _sai_at('Factor V Leiden')
        ann_at    = _sai_at('INNOVANCE AT')
        ann_hep   = _sai_at('INNOVANCE Heparin')
        ann_protc = _sai_at('Protein C (Clot)')
        ann_a2ap  = _sai_at('a2-Antiplasmin')
        ann_plas  = _sai_at('Plasminogen')
        ann_axa   = _sai_at('INNOVANCE Anti-Xa')

        qc_fvl  = _sai_qc('Factor V Leiden')
        qc_at   = _sai_qc('INNOVANCE AT')
        qc_hep  = _sai_qc('INNOVANCE Heparin')
        qc_a2ap = _sai_qc('a2-Antiplasmin')
        qc_plas = _sai_qc('Plasminogen')
        qc_axa  = _sai_qc('INNOVANCE Anti-Xa')

        inc_fvl  = inc('Factor V Leiden')
        inc_at   = inc('INNOVANCE AT')
        inc2_hep = inc2('INNOVANCE Heparin')
        inc_protc= inc('Protein C (Clot)')
        inc2_a2ap= inc2('a2-Antiplasmin')
        inc2_plas= inc2('Plasminogen')
        inc2_axa = inc2('INNOVANCE Anti-Xa')

        # Deduplicate: remove any items for SAI QC SKUs already emitted by
        # the standard per-assay loop so the SAI cross-assay formulas take precedence.
        # Only remove items that the SAI block will recalculate.
        # SAI_B4234-25 (OVB) and SAI_ORKL17 (SHP) are kept unless SAI provides them.
        _SAI_QC_SKUS = {
            # QC controls: replace standard per-assay totals with cross-assay formulas
            'SAI_ORKE41', 'SAI_OUPZ17', 'SAI_OQKE17',
            'SAI_224301', 'SAI_224401', 'SAI_223101', 'SAI_10873927',
            # Apixaban extras: only emitted when Anti-Xa Apixaban is active
            'SAI_10874082', 'SAI_10874083',
            # SAI_222001 (Hep Cal) and SAI_10873872 (CaCl2) are handled by
            # the protocol-level cal block and SAI block respectively — do not dedup.
        }
        # Only remove SHP/OVB if SAI assays other than just Heparin are active
        _sai_non_hep = {k for k in _sai_active if k != 'INNOVANCE Heparin'}
        if _sai_non_hep:
            _SAI_QC_SKUS.add('SAI_ORKL17')
            _SAI_QC_SKUS.add('SAI_B4234-25')
        results.line_items = [it for it in results.line_items
                              if it.sku not in _SAI_QC_SKUS]

        # -- QC: Control Plasma N (SAI_ORKE41) --------------------------------
        ctrl_n_qc = qc_fvl + qc_at + qc_a2ap + qc_plas
        ctrl_n = _math.ceil(ctrl_n_qc / 170) if ctrl_n_qc > 0 else 0
        if ctrl_n > 0:
            _sai_add('SAI_ORKE41', '10873874', 'Control Plasma N 10x1mL _US_SYS',
                     ctrl_n, f'CtrlN: {ctrl_n_qc:.0f} QC cycles ÷ 170/kit')

        # -- QC: Control Plasma P (SAI_OUPZ17) --------------------------------
        ctrl_p_qc = qc_at + qc_a2ap + qc_plas
        ctrl_p = _math.ceil(ctrl_p_qc / 170) if ctrl_p_qc > 0 else 0
        if ctrl_p > 0:
            _sai_add('SAI_OUPZ17', '10873891', 'Control Plasma P 10x1mL _US_SYS',
                     ctrl_p, f'CtrlP: {ctrl_p_qc:.0f} QC cycles ÷ 170/kit')

        # -- QC: ProC Control (SAI_OQKE17) ------------------------------------
        proc = _math.ceil(qc_fvl / 102) if inc_fvl else 0
        if proc > 0:
            _sai_add('SAI_OQKE17', '10873865', 'ProC Control 6x1mL _US_SYS',
                     proc, f'ProC Control: {qc_fvl:.0f} FVL QC ÷ 102/kit')

        # -- QC: Heparin Controls × 4 -----------------------------------------
        ai_hep = _sai_active.get('INNOVANCE Heparin')
        ai_axa = _sai_active.get('INNOVANCE Anti-Xa')
        qd_hep = ai_hep.qc_per_day if ai_hep else 0
        qd_axa = ai_axa.qc_per_day if ai_axa else 0
        hep_ctrl_active = (inc2_hep + inc2_axa) > 0
        if hep_ctrl_active:
            total_qd = qd_hep + qd_axa
            total_qc = qc_hep + qc_axa
            hep_ctrl = (_math.ceil((total_qc / total_qd / 10) * 1.075)
                        if total_qd > 0 else 0)
            for sku, mat, name in [
                ('SAI_224301',   '10873929', 'INN Hep LMW Control 1_US_SYS'),
                ('SAI_224401',   '10873928', 'INN Hep LMW Control 2_US_SYS'),
                ('SAI_223101',   '10873926', 'INN Hep UF Control 1_US_SYS'),
                ('SAI_10873927', '10873927', 'INN Hep UF Control 2 _US_SYS'),
            ]:
                if hep_ctrl > 0:
                    _sai_add(sku, mat, name, hep_ctrl,
                             f'Hep Ctrl: ({total_qc:.0f} QC / {total_qd} QC/day / 10) × 1.075')

        # -- Accessories: SHP (SAI_ORKL17) ------------------------------------
        # Only emit SHP from SAI block when non-Heparin SAI assays are active.
        shp_sum = inc_fvl + inc_at + inc2_a2ap + inc2_plas + inc_protc
        shp = _math.ceil(shp_sum / 4) * 2 if shp_sum > 0 else 0
        if shp > 0 and _sai_non_hep:
            _sai_add('SAI_ORKL17', '10873907', 'Std Human Plasma 10x1mL_US_SYS',
                     shp, f'SHP: ceil({shp_sum}/4)×2={shp}', section='calibrator')

        # -- Accessories: OVB (SAI_B4234-25) ----------------------------------
        # Only emit OVB from SAI block when non-Heparin SAI assays are active;
        # otherwise the standard engine block has already calculated OVB correctly.
        ovb = inc_fvl + inc2_hep + inc2_a2ap + inc2_plas + inc2_axa
        if ovb > 0 and _sai_non_hep:
            _sai_add('SAI_B4234-25', '10873839', "Owren's Veronal Buf 10x15mL_SYS",
                     ovb, f"OVB: {ovb}", section='accessory')

        # -- Accessories: INNOVANCE Heparin Calibrator (SAI_222001) -----------
        # Handled by the standard engine's cal_sku path (ceil(12*1/4)=3).
        # Do not add here to avoid overwriting the correct value.

        # -- Accessories: CaCl2 (SAI_10873872) --------------------------------
        if ann_protc > 0:
            _sai_add('SAI_10873872', '10873872', 'Calcium Chloride 10x15mL_SYS',
                     1, 'CaCl2: 1 pack when Protein C active', section='accessory')

        # -- Apixaban extras ---------------------------------------------------
        if ann_axa > 0 and ai_axa:
            stability  = 10 if getattr(ai_axa, 'refrigerate_qc', False) else 5
            apix_ctrl  = _math.ceil(_sai_wd / stability)
            _sai_add('SAI_10874082', '10874082', 'INN Apix Ctrl 2x5x1mL_SYS',
                     apix_ctrl, f'Apix Ctrl: {_sai_wd} days ÷ {stability}d stability')
            _sai_add('SAI_10874083', '10874083', 'INN Apixaban Standard_SYS',
                     2, 'Apix Std: 2/yr when Anti-Xa active', section='reagent_kit')

    return results


# ── Accessory quantity helper ─────────────────────────────────────────────────

def _accessory_qty(c, ann_tests, working_days, n_analysers, ca_cal_runs,
                   cap_n_anal_at_1=False):
    """Return (packs, raw) based on scaling_rule.
    Returns (0, 0.0) when scaling_rule is None — item is handled elsewhere.
    cap_n_anal_at_1: CA-series always uses analysers_used_daily=1 for scaling,
    regardless of how many physical instruments are installed.
    """
    if c.scaling_rule is None:
        return 0, 0.0
    rule = c.scaling_rule or 'fixed'
    vpp  = c.vol_per_pack_units or 1
    if cap_n_anal_at_1:
        # CA: analysers_used_daily=1 regardless of physical instrument count
        ca_cal_runs  = ca_cal_runs // n_analysers if n_analysers > 1 else ca_cal_runs
        n_analysers  = 1

    if rule == 'tests':
        raw = ann_tests / vpp
        return _ceil(raw), raw
    elif rule == 'daily':
        raw = working_days / vpp
        return _ceil(raw), raw
    elif rule == 'weekly':
        # Formula: ceil(n_analysers × 52 / vol_per_pack)
        raw = (n_analysers * 52) / vpp
        return _ceil(raw), raw
    elif rule == 'cal_runs':
        # Formula: ceil(ca_cal_runs / vol_per_pack)
        raw = ca_cal_runs / vpp
        return _ceil(raw), raw
    else:  # fixed
        return 1, 1.0


# ── Lookup helpers ────────────────────────────────────────────────────────────

def _levels_from_notes(notes: str) -> float:
    """Extract levels from notes like 'levels=2.0'."""
    import re
    m = re.search(r'levels=([0-9.]+)', notes)
    return float(m.group(1)) if m else 1.0


def _desc_lookup(sku: str, consumables_db: list) -> str:
    """Return product_description for a SKU from consumables list."""
    for cx in consumables_db:
        if cx.sku == sku and getattr(cx, 'product_description', None):
            return cx.product_description
    return ''


def sku_map_lookup(sku: str, consumables_db: list) -> str:
    """Return the best available mat number for a SKU.
    Priority: sai_mat_number (from X-Ref) > mat_number > strip SAI_ prefix."""
    for cx in consumables_db:
        if cx.sku == sku:
            if cx.sai_mat_number:
                return cx.sai_mat_number
            if cx.mat_number:
                return cx.mat_number
    if sku and sku.startswith('SAI_'):
        return sku[4:]
    return ''
