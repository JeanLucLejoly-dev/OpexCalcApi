"""
Core calculation engine — annual volume formulas.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class UserInputs:
    # ── Instrument & system ───────────────────────────────────────────────────
    instrument_code:      str   = 'XN'
    model_code:           str   = ''       # optional — used to look up SystemConfig

    # ── Volume & schedule ─────────────────────────────────────────────────────
    daily_volume:         float = 0.0
    days_per_week:        int   = 7
    repeat_rate:          float = 0.05     # fraction: 0.05 = 5 %

    # ── Test-mix percentages  (must sum to 1.0 for XN) ───────────────────────
    pct_cbc_only:         float = 0.0
    pct_cbc_diff:         float = 1.0
    pct_cbc_diff_ret:     float = 0.0
    pct_plt_f:            float = 0.0
    pct_wpc:              float = 0.0
    pct_low_wbc:          float = 0.0
    pct_hpc:              float = 0.0
    pct_review_rate:      float = 0.0

    # ── Body fluid / special channels ────────────────────────────────────────
    bf_monthly:           float = 0.0
    hpc_monthly:          float = 0.0
    a1c_daily:            float = 0.0

    # ── System / equipment counts ─────────────────────────────────────────────
    num_analyzers:        int   = 1        # total XN-10 + XN-20 modules
    num_sp50:             int   = 0        # number of SP-50 stainer units
    num_sp10:             int   = 0        # number of SP-10 stainer units
    sp50_slides_per_day:  float = 0.0     # average slides/day through SP-50
    sp10_slides_per_day:  float = 0.0     # average slides/day through SP-10

    # ── Operational parameters ────────────────────────────────────────────────
    startup_shutdown_cycles: int  = 1      # startup+shutdown events per analyzer per day
    controls_per_day:        int  = 2      # QC runs per day (total across all analyzers)

    # ── Other instrument inputs ───────────────────────────────────────────────
    sp50_present:          bool  = False
    sp50_double_stain:     bool  = False
    glocyte_csf_monthly:      float = 0.0
    glocyte_qc_per_day:       float = 0.0
    glocyte_bg_check_per_day: float = 0.0
    glocyte_days_per_month:   float = 0.0
    sentifit_model:        str   = '800'
    sentifit_daily:        float = 0.0
    dc1_review_rate_pct:   float = 0.0


@dataclass
class AnnualVolumes:
    # ── Totals ────────────────────────────────────────────────────────────────
    working_days_per_year:      float = 0.0
    annual_total:               float = 0.0   # all tests including repeats
    annual_base_tests:          float = 0.0   # unique patients (before repeats)
    annual_repeats:             float = 0.0   # repeat count = total - base

    # ── Test-mix annuals ──────────────────────────────────────────────────────
    annual_cbc_only:            float = 0.0
    annual_cbc_diff:            float = 0.0
    annual_cbc_diff_ret:        float = 0.0
    annual_plt_f:               float = 0.0
    annual_wpc:                 float = 0.0
    annual_low_wbc:             float = 0.0
    annual_hpc:                 float = 0.0
    annual_bf:                  float = 0.0
    annual_review:              float = 0.0

    # ── Operational event counts ──────────────────────────────────────────────
    annual_startup_cycles:      float = 0.0   # per single analyzer
    annual_qc_samples:          float = 0.0

    # ── SP event counts ───────────────────────────────────────────────────────
    annual_sp50_startup_daily:  float = 0.0   # sp50 × working_days
    annual_sp50_per_slide:      float = 0.0   # sp50 × slides/day × working_days
    annual_sp50_shutdown_daily: float = 0.0
    annual_sp10_startup_daily:  float = 0.0
    annual_sp10_per_slide:      float = 0.0
    annual_sp10_shutdown_daily: float = 0.0

    # ── Reference to inputs ───────────────────────────────────────────────────
    inputs: Optional[object] = field(default=None, repr=False)


def calculate_annual_volumes(inputs: UserInputs) -> AnnualVolumes:
    """Compute all annual event counts from user inputs."""
    v = AnnualVolumes(inputs=inputs)

    # Working days  (7-day labs operate 365 days/year = 7×52 + 1)
    sunday_adj        = 1 if inputs.days_per_week == 7 else 0
    working_days      = inputs.days_per_week * 52 + sunday_adj
    v.working_days_per_year = working_days

    # Annual test volume (with repeats)
    v.annual_base_tests = inputs.daily_volume * working_days
    v.annual_total      = inputs.daily_volume * (1 + inputs.repeat_rate) * working_days
    v.annual_repeats    = v.annual_total - v.annual_base_tests

    # Test-mix breakdown
    total = v.annual_total
    v.annual_cbc_only     = total * inputs.pct_cbc_only
    v.annual_cbc_diff     = total * inputs.pct_cbc_diff
    v.annual_cbc_diff_ret = total * inputs.pct_cbc_diff_ret
    v.annual_plt_f        = total * inputs.pct_plt_f
    v.annual_wpc          = total * inputs.pct_wpc
    v.annual_low_wbc      = total * inputs.pct_low_wbc
    v.annual_hpc          = inputs.hpc_monthly * 12

    # Body fluid
    v.annual_bf           = inputs.bf_monthly * 12

    # Review
    v.annual_review       = total * inputs.pct_review_rate

    # Operational events — per single analyzer
    v.annual_startup_cycles = inputs.startup_shutdown_cycles * working_days

    # QC samples (controls_per_day spans ALL analyzers already as entered by user)
    v.annual_qc_samples   = inputs.controls_per_day * 2 * working_days

    # SP-50 events
    if inputs.num_sp50 > 0:
        v.annual_sp50_startup_daily  = inputs.num_sp50 * working_days
        v.annual_sp50_shutdown_daily = inputs.num_sp50 * working_days
        v.annual_sp50_per_slide      = (inputs.num_sp50
                                        * inputs.sp50_slides_per_day
                                        * working_days)
    # SP-10 events
    if inputs.num_sp10 > 0:
        v.annual_sp10_startup_daily  = inputs.num_sp10 * working_days
        v.annual_sp10_shutdown_daily = inputs.num_sp10 * working_days
        v.annual_sp10_per_slide      = (inputs.num_sp10
                                        * inputs.sp10_slides_per_day
                                        * working_days)
    return v
