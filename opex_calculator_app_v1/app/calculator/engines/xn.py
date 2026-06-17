"""
XN Hematology Analyzer Engine
==============================
All consumption rates and pack data are loaded from the database.
No rates are hardcoded here.

Multi-module scaling:
  startup / shutdown : annual_startup_cycles  × num_analyzers
  QC samples         : annual_qc_samples (already total across all modules as entered)
  SP-50 / SP-10      : annual_sp50_* / annual_sp10_* computed from num_sp units

Engine event_type → annual count mapping
-----------------------------------------
The dict below maps every known event_type key (from ConsumptionRate) to its
annual occurrence count from AnnualVolumes.  Keys not present here are ignored.
Add new event_types (e.g. for XN-30 or future instruments) by extending this map.
"""

import math
from dataclasses import dataclass, field
from typing import List, Dict, Optional

from .core import AnnualVolumes


# ─── Result dataclasses ───────────────────────────────────────────────────────

@dataclass
class XNReagentResult:
    reagent_name:             str
    reagent_type:             str
    pack_volume_ml:           Optional[float]
    utilization_pct:          Optional[float]
    usable_volume_ml:         Optional[float]
    min_qty_per_year:         int
    annual_usage_ml:          float
    packs_calculated:         float
    packs_recommended:        int
    calculation_explanation:  str
    min_enforced:             bool = False
    part_number:              str  = ''

    # aliases for template compatibility
    @property
    def product_name(self):  return self.reagent_name
    @property
    def product_type(self):  return self.reagent_type
    @property
    def annual_qty(self):    return self.packs_recommended


@dataclass
class XNResults:
    reagents:          List[XNReagentResult] = field(default_factory=list)
    calculation_notes: List[str]             = field(default_factory=list)
    num_analyzers:     int                   = 1
    num_sp50:          int                   = 0
    num_sp10:          int                   = 0


# ─── Human-readable event labels ─────────────────────────────────────────────

_EVENT_LABELS = {
    'cbc_only':              'CBC only',
    'cbc_diff':              'CBC+Diff',
    'cbc_diff_wpc':          'CBC+Diff+WPC',
    'cbc_diff_ret':          'CBC+Diff+RET',
    'cbc_diff_pltf':         'CBC+Diff+PLT-F',
    'low_wbc':               'Low WBC mode',
    'bf_mode':               'Body Fluid mode',
    'hpc_mode':              'HPC mode',
    'startup':               'Startup cycles',
    'shutdown':              'Shutdown cycles',
    'qc_sample':             'QC samples',
    # XN-30
    'whole_blood':           'Whole Blood',
    'lm_mode':               'Low Mixed mode',
    # SP
    'sp50_startup_daily':    'SP-50 startup (daily)',
    'sp50_per_slide':        'SP-50 per slide',
    'sp50_shutdown_daily':   'SP-50 shutdown (daily)',
    'sp10_startup_daily':    'SP-10 startup (daily)',
    'sp10_per_slide':        'SP-10 per slide',
    'sp10_shutdown_daily':   'SP-10 shutdown (daily)',
}

_CYCLE_UNIT = {
    'startup': 'cycle', 'shutdown': 'cycle',
    'qc_sample': 'sample',
    'sp50_startup_daily': 'day', 'sp50_per_slide': 'slide',
    'sp50_shutdown_daily': 'day',
    'sp10_startup_daily': 'day', 'sp10_per_slide': 'slide',
    'sp10_shutdown_daily': 'day',
}


# ─── Event count map ─────────────────────────────────────────────────────────

def _event_counts(volumes: AnnualVolumes, num_analyzers: int) -> Dict[str, float]:
    """
    Maps every known event_type key to its annual occurrence count.
    startup/shutdown are multiplied by num_analyzers.
    """
    return {
        # Test modes
        'cbc_only':             volumes.annual_cbc_only,
        'cbc_diff':             volumes.annual_cbc_diff,
        'cbc_diff_wpc':         volumes.annual_wpc,
        'cbc_diff_ret':         volumes.annual_cbc_diff_ret,
        'cbc_diff_pltf':        volumes.annual_plt_f,
        'low_wbc':              volumes.annual_low_wbc,
        'bf_mode':              volumes.annual_bf,
        'hpc_mode':             volumes.annual_hpc,
        # Operational — scale with analyzer count
        'startup':              volumes.annual_startup_cycles * num_analyzers,
        'shutdown':             volumes.annual_startup_cycles * num_analyzers,
        # QC — user enters total across all analyzers
        'qc_sample':            volumes.annual_qc_samples,
        # XN-30 modes
        'whole_blood':          volumes.annual_total,
        'lm_mode':              0,   # requires separate input — not yet in form
        # SP-50
        'sp50_startup_daily':   volumes.annual_sp50_startup_daily,
        'sp50_per_slide':       volumes.annual_sp50_per_slide,
        'sp50_shutdown_daily':  volumes.annual_sp50_shutdown_daily,
        # SP-10
        'sp10_startup_daily':   volumes.annual_sp10_startup_daily,
        'sp10_per_slide':       volumes.annual_sp10_per_slide,
        'sp10_shutdown_daily':  volumes.annual_sp10_shutdown_daily,
    }


# ─── Pack rounding ───────────────────────────────────────────────────────────

def _packs(annual_ml: float, usable_vol_ml: float, min_qty: int):
    """Return (raw, final, min_enforced). Minimum only applies when annual_ml > 0."""
    if annual_ml <= 0 or not usable_vol_ml or usable_vol_ml <= 0:
        return 0.0, 0, False
    raw     = annual_ml / usable_vol_ml
    rounded = math.ceil(raw)
    final   = max(rounded, min_qty)
    return raw, final, (final == min_qty and min_qty > rounded)


# ─── Main calculation ─────────────────────────────────────────────────────────

def calculate_xn(volumes: AnnualVolumes,
                 packs_db: list,
                 consumption_rates_db: list,
                 num_analyzers: int = 1,
                 num_sp50: int = 0,
                 num_sp10: int = 0) -> XNResults:
    """
    Parameters
    ----------
    volumes              AnnualVolumes from calculate_annual_volumes()
    packs_db             ALL InstrumentPack rows for this family (primary + alternatives)
    consumption_rates_db list of ConsumptionRate ORM objects for this family
    num_analyzers        total XN-10 + XN-20 module count
    num_sp50             number of SP-50 units
    num_sp10             number of SP-10 units

    Pack-size selection logic
    -------------------------
    For each unique product name:
      1. Compute annual_ml from consumption rates.
      2. If annual_ml > 0  → use the PRIMARY pack; apply its minimum as a floor.
      3. If annual_ml == 0 → fall back to the SMALLEST available pack variant
                             (by usable_volume_ml) and apply ITS minimum.
                             This respects contractual minimum-order commitments
                             even when no volume is consumed in the chosen test mix.
    Display filter
    --------------
    annual_ml <= 0  →  row suppressed entirely (no consumption = no order,
                        contractual minimums are irrelevant without volume).
    annual_ml > 0   →  row shown; minimum applied as a floor on the chosen
                        pack size only.
    """
    results = XNResults(num_analyzers=num_analyzers,
                        num_sp50=num_sp50, num_sp10=num_sp10)

    # ── Rate lookups ──────────────────────────────────────────────────────────
    rate_map: Dict[str, Dict[str, float]] = {}
    for cr in consumption_rates_db:
        rate_map.setdefault(cr.reagent_name, {})[cr.event_type] = cr.volume_ml

    def _norm_name(n: str) -> str:
        return n.strip().replace('-', ' ').upper()

    rate_map_norm: Dict[str, Dict[str, float]] = {
        _norm_name(k): v for k, v in rate_map.items()
    }

    counts = _event_counts(volumes, num_analyzers)

    # ── Group all pack variants by product name ───────────────────────────────
    # Structure: { product_name: {'primary': pack|None, 'all': [pack, ...]} }
    from collections import defaultdict
    pack_groups: Dict[str, dict] = defaultdict(lambda: {'primary': None, 'all': []})
    for p in packs_db:
        pack_groups[p.product_name]['all'].append(p)
        if p.is_primary:
            pack_groups[p.product_name]['primary'] = p

    # Determine display order: primary packs first (in their natural sort order),
    # then any product_names that only have non-primary variants.
    seen: set[str] = set()
    ordered_names = []
    for p in sorted(packs_db, key=lambda x: (not x.is_primary, x.sort_order)):
        if p.product_name not in seen:
            ordered_names.append(p.product_name)
            seen.add(p.product_name)

    # ── Process each product group ────────────────────────────────────────────
    for name in ordered_names:
        group  = pack_groups[name]
        primary = group['primary']
        all_variants = group['all']

        rates = rate_map.get(name) or rate_map_norm.get(_norm_name(name), {})

        # Skip products with no rate data and no variants with a minimum
        max_min = max((p.min_qty_per_year or 0) for p in all_variants)
        if not rates and max_min == 0:
            continue

        # ── Compute annual volume ─────────────────────────────────────────────
        annual_ml = 0.0
        contribution_lines = []
        for event_type, count in counts.items():
            rate = rates.get(event_type, 0.0)
            if count > 0 and rate > 0:
                contrib = count * rate
                annual_ml += contrib
                contribution_lines.append((event_type, count, rate, contrib))

        # ── Select optimal pack size ──────────────────────────────────────────
        # Rule 1: Start from the PRIMARY pack (or largest if no primary).
        # Rule 2: If consumption > 0 and the primary yields calc >= min_qty,
        #         use the primary — no waste issue.
        # Rule 3: If minimum would be enforced on the primary (calc < min_qty),
        #         step DOWN through smaller variants (largest→smallest) and
        #         stop at the first size where calc >= min_qty naturally.
        #         If no smaller size escapes the minimum, use the smallest
        #         available — minimum still applies but on least-wasteful size.
        # Rule 4: If consumption == 0, always use the smallest variant and
        #         apply its minimum (contractual obligation regardless of use).

        valid_variants = sorted(
            [p for p in all_variants if (p.usable_volume_ml or 0) > 0],
            key=lambda p: p.usable_volume_ml   # ascending: smallest first
        )

        chosen = None
        fallback_note = None

        if not valid_variants:
            chosen = primary or (all_variants[0] if all_variants else None)
            if chosen is None:
                continue

        elif annual_ml <= 0:
            # No consumption — row will be suppressed below; no further work needed
            continue

        else:
            # Consumption > 0 — start from primary (or largest)
            start = primary or valid_variants[-1]

            calc_start = math.ceil(annual_ml / start.usable_volume_ml)
            min_start  = start.min_qty_per_year or 0

            if calc_start >= min_start:
                # Primary works without forcing the minimum — done
                chosen = start
            else:
                # Minimum would be enforced on primary — try stepping down
                # Collect variants smaller than the starting pack, largest-first
                smaller = sorted(
                    [p for p in valid_variants if p.usable_volume_ml < start.usable_volume_ml],
                    key=lambda p: p.usable_volume_ml,
                    reverse=True   # step down one at a time
                )
                chosen = None
                for variant in smaller:
                    calc_v = math.ceil(annual_ml / variant.usable_volume_ml)
                    min_v  = variant.min_qty_per_year or 0
                    if calc_v >= min_v:
                        chosen = variant
                        fallback_note = (
                            f"Stepped down from {start.pack_volume_ml:,.0f} mL primary "
                            f"to {chosen.pack_volume_ml:,.0f} mL pack — calculated "
                            f"{calc_v} packs naturally meets minimum of {min_v}, "
                            f"reducing waste."
                        )
                        break

                if chosen is None:
                    # No smaller size escapes the minimum — use smallest to waste least
                    chosen = valid_variants[0]
                    calc_s = math.ceil(annual_ml / chosen.usable_volume_ml)
                    fallback_note = (
                        f"Minimum order cannot be avoided at any pack size — "
                        f"using smallest ({chosen.pack_volume_ml:,.0f} mL) "
                        f"to minimise waste "
                        f"({calc_s} calc vs minimum {chosen.min_qty_per_year or 0})."
                    )

        usable = chosen.usable_volume_ml or 0
        min_qty = chosen.min_qty_per_year or 0

        raw, final, min_enforced = _packs(annual_ml, usable, min_qty)
        rounded = math.ceil(raw) if raw > 0 else 0

        # ── Build explanation text ────────────────────────────────────────────
        lines = [f"{name} — annual volume calculation:"]
        if fallback_note:
            lines.append(f"  ℹ {fallback_note}")
        for et, count, rate, contrib in contribution_lines:
            lbl  = _EVENT_LABELS.get(et, et)
            unit = _CYCLE_UNIT.get(et, 'test')
            lines.append(
                f"  {lbl:<26s} {count:>10,.0f} {unit}s × {rate:>8.4f} mL"
                f" = {contrib:>12,.2f} mL"
            )
        if not contribution_lines:
            lines.append("  (no consumption in configured test mix)")

        lines.append(f"  {'TOTAL':<26s} {annual_ml:>45,.2f} mL")

        explanation = '\n'.join(lines)
        if annual_ml <= 0 and min_enforced:
            explanation += (
                f"\n  No calculated consumption — smallest pack ({chosen.pack_volume_ml:,.0f} mL)"
                f" with contractual minimum {min_qty}/yr → {final} packs ordered"
            )
        elif min_enforced:
            explanation += (
                f"\n  Volume calc: {raw:.2f} → rounded up to {rounded} pack(s)."
                f"\n  Minimum order: {min_qty}/yr (shelf-life) → {final} packs (minimum applied)"
            )
        else:
            if annual_ml > 0:
                explanation += (
                    f"\n  Rounded up: {rounded} pack(s)  ≥  minimum {min_qty}  → {final} ordered"
                )
            # annual_ml == 0 and min_qty == 0 → final is 0, no explanation needed

        # ── Row suppression ────────────────────────────────────────────────────
        # Minimums only apply when there IS consumption.
        # Zero or negative annual_ml = nothing to order, row suppressed entirely.
        if annual_ml <= 0:
            continue

        results.reagents.append(XNReagentResult(
            reagent_name=name,
            reagent_type=chosen.reagent_type or '',
            pack_volume_ml=chosen.pack_volume_ml,
            utilization_pct=chosen.utilization_pct,
            usable_volume_ml=chosen.usable_volume_ml,
            min_qty_per_year=min_qty,
            annual_usage_ml=round(annual_ml, 2),
            packs_calculated=round(raw, 2),
            packs_recommended=final,
            min_enforced=min_enforced,
            calculation_explanation=explanation,
        ))

    return results
