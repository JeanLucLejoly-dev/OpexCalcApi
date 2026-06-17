"""
OpEx Calculator — SQLAlchemy Models
=====================================
Consumable replaces InstrumentPack (hematology) + CoagProduct (coag accessory).
CoagAssay retains only calculation-behaviour flags; product info is in Consumable.
"""
from . import db


class Instrument(db.Model):
    """
    Unified instrument table covering both hematology and coagulation analysers.

    instrument_category  'hematology' | 'coagulation'
    product_line         'XN' | 'CA' | 'CN' | 'CS' | ...
    Coag-specific fields (None for hematology instruments):
      clean1_base        annual Clean I packs at full menu (base for scaling)
      clean2_base        annual Clean II packs at full menu
      uses_5l_clean2     True for CS-5100 which uses 5L jugs not 500mL
      uses_cuvettes      True for CN-series (cuvette-based photometry)
      clean_sku          primary cleaning SKU (SAI_BT565104 for CA, SAI_96406119 for CN/CS)
      clean_vol_per_pack mL per pack of clean_sku
    """
    __tablename__ = 'instruments'
    id                  = db.Column(db.Integer, primary_key=True)
    code                = db.Column(db.String(50), unique=True, nullable=False)
    name                = db.Column(db.String(100), nullable=False)
    category            = db.Column(db.String(50))          # display category (e.g. 'Hematology', 'Hemostasis')
    instrument_category = db.Column(db.String(20), default='hematology')  # 'hematology' | 'coagulation'
    product_line        = db.Column(db.String(20))          # 'XN' | 'CA' | 'CN' | 'CS' etc.
    active              = db.Column(db.Boolean, default=True)
    sort_order          = db.Column(db.Integer, default=0)
    # Coagulation-specific
    clean1_base         = db.Column(db.Integer)
    clean2_base         = db.Column(db.Integer)
    uses_5l_clean2      = db.Column(db.Boolean, default=False)
    uses_cuvettes       = db.Column(db.Boolean, default=False)
    clean_sku           = db.Column(db.String(30))
    clean_vol_per_pack  = db.Column(db.Integer)
    stability_group     = db.Column(db.Integer)  # coag only: 1-9 from RM rows 363-374
    market              = db.Column(db.String(10), default='BOTH')  # 'US'|'OUS'|'BOTH'

    def __repr__(self): return f'<Instrument {self.code}>'

    @property
    def is_coag(self): return self.instrument_category == 'coagulation'
    @property
    def is_hema(self): return self.instrument_category == 'hematology'


class Consumable(db.Model):
    """
    One row = one pack-size variant of a consumable for any instrument family.

    instrument_category  'hematology' | 'coagulation'
    consumable_type      'reagent_liquid' | 'qc_material'          — hematology
                         'reagent_kit' | 'qc_control' |
                         'calibrator' | 'cleaning' |
                         'cuvette'    | 'accessory'                 — coagulation

    Hematology volume model (consumable_type = reagent_liquid)
      pack_volume_ml    total volume per container (mL)
      utilization_pct   usable fraction (0.0-1.0) after dead-vol / waste
      usable_volume_ml  pack_volume_ml x utilization_pct (pre-computed)
      min_qty_per_year  contractual minimum annual order

    Coagulation kit model (consumable_type = reagent_kit)
      tests_per_kit     number of tests per physical kit
      assay_key         → CoagAssay.assay_key  ('fvl', 'at', 'heparin', ...)
      Multiple rows per assay_key = size variants (AT Small / Medium / Large)

    Coagulation accessory / control model
      role              engine lookup key ('ctrl_n', 'clean2_500ml', 'cuvette', ...)
      sku / mat_number  SAI catalogue identifiers

    Common
      is_primary    True for preferred / default size when multiple sizes exist
      source_row    workbook row (coag traceability)
    """
    __tablename__ = 'consumables'

    id                  = db.Column(db.Integer, primary_key=True)
    instrument_family   = db.Column(db.String(50), nullable=False, index=True)
    instrument_category = db.Column(db.String(20), nullable=False, index=True)
    consumable_type     = db.Column(db.String(30), nullable=False)
    product_name        = db.Column(db.String(120), nullable=False)
    sku                 = db.Column(db.String(30))
    mat_number          = db.Column(db.String(20))
    # Volume model — hematology
    pack_volume_ml      = db.Column(db.Float)
    utilization_pct     = db.Column(db.Float)
    usable_volume_ml    = db.Column(db.Float)
    min_qty_per_year    = db.Column(db.Integer)
    # Kit model — coag reagent kits
    tests_per_kit       = db.Column(db.Integer)
    # Calibrator model
    cal_runs_per_year   = db.Column(db.Integer)   # N from MIN(N,CA) in Test Protocols col BZ
    vials_per_run       = db.Column(db.Integer)   # Reagent Master col CD: SLD vials per Cal run
    vials_per_pack      = db.Column(db.Integer)   # Reagent Master col BZ: vials per pack/box
    # Cross-reference fields
    sai_mat_number      = db.Column(db.String(30))  # raw mat# from SAI X-Ref col A (no SAI_ prefix)
    product_description = db.Column(db.String(200)) # human-readable name from Usage & Output or X-Ref
    # QC scaling
    vials_per_qc_run    = db.Column(db.Float)     # SAI/SUK ratio from X-Ref col D: vials consumed per QC event
    qc_frequency        = db.Column(db.String(20))  # 'daily'|'per_run'|'per_week' — how QC events are counted
    # Accessory scaling
    scaling_rule        = db.Column(db.String(20))  # 'tests'|'weekly'|'daily'|'cal_runs'|'fixed'
    vol_per_pack_units  = db.Column(db.Integer)   # pack capacity in the unit matching scaling_rule
    # Linking keys
    assay_key           = db.Column(db.String(40), index=True)
    role                = db.Column(db.String(40), index=True)
    # Ordering
    is_primary          = db.Column(db.Boolean, default=False)
    sort_order          = db.Column(db.Integer, default=0)
    notes               = db.Column(db.Text)
    market              = db.Column(db.String(10), default='BOTH')  # 'US' | 'OUS' | 'BOTH'
    source_row          = db.Column(db.Integer)

    __table_args__ = (
        db.Index('ix_cons_family_name', 'instrument_family', 'product_name'),
    )

    # Backward-compat alias so XN engine can still reference .reagent_type
    @property
    def reagent_type(self): return self.consumable_type

    def __repr__(self):
        return f'<Consumable [{self.instrument_family}] {self.product_name}>'


class ConsumptionRate(db.Model):
    """mL per event per reagent per family — hematology engine input."""
    __tablename__ = 'consumption_rates'
    id                = db.Column(db.Integer, primary_key=True)
    instrument_family = db.Column(db.String(50), nullable=False, index=True)
    event_type        = db.Column(db.String(80), nullable=False)
    event_label       = db.Column(db.String(100))
    mode_context      = db.Column(db.String(100))
    reagent_name      = db.Column(db.String(100), nullable=False)
    volume_ml         = db.Column(db.Float, nullable=False, default=0.0)
    notes             = db.Column(db.Text)
    sort_order        = db.Column(db.Integer, default=0)

    __table_args__ = (
        db.UniqueConstraint('instrument_family', 'event_type', 'reagent_name',
                            name='uq_consumption_rate'),
    )

    def __repr__(self):
        return f'<ConsumptionRate {self.instrument_family}/{self.event_type}/{self.reagent_name}>'


class SystemConfig(db.Model):
    """System model code → XN module + SP counts. Hematology line definitions."""
    __tablename__ = 'system_configs'
    id                = db.Column(db.Integer, primary_key=True)
    model_code        = db.Column(db.String(80), nullable=False)
    instrument_family = db.Column(db.String(50), nullable=False, index=True)
    xn10_modules      = db.Column(db.Integer, default=0)
    xn20_count        = db.Column(db.Integer, default=0)
    sp_count          = db.Column(db.Integer, default=0)
    total_analyzers   = db.Column(db.Integer, default=1)
    qc_sets_3         = db.Column(db.Integer, default=0)
    qc_sets_6         = db.Column(db.Integer, default=0)
    qc_sets_9         = db.Column(db.Integer, default=0)
    notes             = db.Column(db.Text)

    __table_args__ = (
        db.UniqueConstraint('model_code', 'instrument_family', name='uq_system_config'),
    )

    def __repr__(self):
        return f'<SystemConfig {self.instrument_family}/{self.model_code}>'


class A1CProduct(db.Model):
    __tablename__ = 'a1c_products'
    id           = db.Column(db.Integer, primary_key=True)
    part_number  = db.Column(db.String(50))
    product_name = db.Column(db.String(150), nullable=False)
    pack_size    = db.Column(db.Integer)
    product_type = db.Column(db.String(30))
    tier_min     = db.Column(db.Integer)
    tier_max     = db.Column(db.Integer)
    fixed_qty    = db.Column(db.Integer)
    sort_order   = db.Column(db.Integer, default=0)


class DC1LookupRow(db.Model):
    __tablename__ = 'dc1_lookup'
    id             = db.Column(db.Integer, primary_key=True)
    volume_from    = db.Column(db.Integer, nullable=False)
    volume_to      = db.Column(db.Integer, nullable=False)
    smart_card_300 = db.Column(db.Integer, default=0)
    smart_card_900 = db.Column(db.Integer, default=0)


class DC1Product(db.Model):
    __tablename__ = 'dc1_products'
    id           = db.Column(db.Integer, primary_key=True)
    part_number  = db.Column(db.String(30))
    product_name = db.Column(db.String(100), nullable=False)
    fixed_qty    = db.Column(db.Integer)
    product_type = db.Column(db.String(30))
    sort_order   = db.Column(db.Integer, default=0)


class SP50LookupRow(db.Model):
    __tablename__ = 'sp50_lookup'
    id                              = db.Column(db.Integer, primary_key=True)
    config_type                     = db.Column(db.String(20), nullable=False)
    slides_per_day                  = db.Column(db.Integer, nullable=False)
    dcl_containers                  = db.Column(db.Integer, default=0)
    methanol_containers             = db.Column(db.Integer, default=0)
    stain1_containers               = db.Column(db.Integer, default=0)
    conc_buffer_containers          = db.Column(db.Integer, default=0)
    phosphate_buffer_containers     = db.Column(db.Integer, default=0)
    deionized_water_containers      = db.Column(db.Integer, default=0)
    deionized_water_conc_containers = db.Column(db.Integer, default=0)


class GloCyteReagent(db.Model):
    __tablename__ = 'glocyte_reagents'
    id                   = db.Column(db.Integer, primary_key=True)
    part_number          = db.Column(db.String(20))
    product_name         = db.Column(db.String(100), nullable=False)
    product_type         = db.Column(db.String(30))
    pack_size            = db.Column(db.Integer)
    tests_per_pack       = db.Column(db.Integer)
    min_qty_per_year     = db.Column(db.Integer, default=0)
    csf_analysis_qty     = db.Column(db.Float, default=0)
    qc_test_qty          = db.Column(db.Float, default=0)
    background_check_qty = db.Column(db.Float, default=0)
    sort_order           = db.Column(db.Integer, default=0)


class SENTiFITProduct(db.Model):
    __tablename__ = 'sentifit_products'
    id                  = db.Column(db.Integer, primary_key=True)
    analyzer_model      = db.Column(db.String(20), nullable=False)
    item_number         = db.Column(db.Integer)
    item_name           = db.Column(db.String(100), nullable=False)
    ref_code            = db.Column(db.String(20))
    package_description = db.Column(db.String(100))
    product_type        = db.Column(db.String(30))
    tests_per_kit       = db.Column(db.Float)
    sort_order          = db.Column(db.Integer, default=0)
    notes               = db.Column(db.Text)


# ─── COAGULATION ──────────────────────────────────────────────────────────────

# CoagAnalyser is now merged into Instrument (instrument_category='coagulation').
# This alias lets existing code continue to work during the transition.
CoagAnalyser = None  # replaced by Instrument — see instrument_category='coagulation'


class CoagAssay(db.Model):
    """
    Calculation-behaviour flags for each coag assay.
    Product info (SKU, mat#, name, tests/kit) lives in Consumable.assay_key rows.

    include_factor   1=FVL/AT (E27/E28 = 1), 2=others, 0=combined (Apixaban)
    ctrl_* flags     QC group membership — drives shared control calculations
    clean_fraction   % contribution to Clean I/II demand (0.03 / 0.01 / 0.00)
    needs_ovb/shp    drives Owren's Veronal Buffer / Std Human Plasma demand
    uses_cuvettes    counted in cuvette calculation (FVL through Plasminogen)
    """
    __tablename__ = 'coag_assays'
    id                = db.Column(db.Integer, primary_key=True)
    assay_key         = db.Column(db.String(40), unique=True, nullable=False)
    display_name      = db.Column(db.String(100), nullable=False)
    include_factor    = db.Column(db.Integer, default=2)
    ctrl_n_applies    = db.Column(db.Boolean, default=False)
    ctrl_p_applies    = db.Column(db.Boolean, default=False)
    hep_ctrl_applies  = db.Column(db.Boolean, default=False)
    proc_ctrl_applies = db.Column(db.Boolean, default=False)
    apix_ctrl_applies = db.Column(db.Boolean, default=False)
    clean_fraction    = db.Column(db.Float, default=0.01)
    needs_ovb         = db.Column(db.Boolean, default=False)
    needs_shp         = db.Column(db.Boolean, default=False)
    uses_cuvettes     = db.Column(db.Boolean, default=False)
    sort_order        = db.Column(db.Integer, default=0)

    def __repr__(self): return f'<CoagAssay {self.assay_key}>'


class CoagProtocol(db.Model):
    """Volume specs from Test Protocols (Coag) rows 10-133. Reference data."""
    __tablename__ = 'coag_protocols'
    id                = db.Column(db.Integer, primary_key=True)
    source_row        = db.Column(db.Integer)
    assay_name        = db.Column(db.String(80), nullable=False)
    protocol_name     = db.Column(db.String(120))
    replications      = db.Column(db.Integer, default=1)
    r1_sku            = db.Column(db.String(30))
    r1_vol_ul         = db.Column(db.Float)
    r1_vial_ul        = db.Column(db.Float)
    r1_dead_ul        = db.Column(db.Float)
    r1_tests_per_vial = db.Column(db.Float)
    r1_vials_per_kit  = db.Column(db.Float)
    r1_tests_per_kit  = db.Column(db.Float)
    r2_sku            = db.Column(db.String(30))
    r2_tests_per_kit  = db.Column(db.Float)
    r3_sku            = db.Column(db.String(30))
    r3_tests_per_kit  = db.Column(db.Float)
    is_default        = db.Column(db.Boolean, default=False)
    bundle_mat_number    = db.Column(db.String(30))    # X-Ref col C=DEFAULT preferred output mat#

    # ── Calibrator (TP cols AX/AY/AZ/BA) ─────────────────────────────────────
    cal_sku              = db.Column(db.String(30))    # TP col AX
    cal_vials_per_run    = db.Column(db.Float)         # TP col AY
    cal_vials_per_kit    = db.Column(db.Float)         # TP col AZ
    default_cal_runs_yr  = db.Column(db.Float)         # TP col BA

    # ── QC levels (count of distinct QC materials BU+BV) ─────────────────────
    n_qc_levels          = db.Column(db.Integer, default=1)
    market               = db.Column(db.String(10), default='BOTH')  # 'US' | 'OUS' | 'BOTH'

    def __repr__(self):
        return f'<CoagProtocol row={self.source_row} {self.assay_name}>'



class CoagProductStability(db.Model):
    """
    Per-product stability data from Reagent Master (Coag).
    One row per SKU — stores on-board stability per analyser group,
    refrigerated/frozen stability, and batch work parameters.

    onboard_hrs_g1..g9   On-board stability hours for each analyser group (RM cols H-P)
    refrigerated_hrs     Refrigerated stability (RM col R)
    routine_storage      Default storage mode for routine work (RM col T)
    batch_storage        Default storage mode for batch work (RM col U)
    vials_per_batch      Vials consumed per batch run (RM col BH)
    default_batches_yr   Default annual batches from Test Protocols col CA (26 if #N/A)
    """
    __tablename__ = 'coag_product_stability'
    id                  = db.Column(db.Integer, primary_key=True)
    sku                 = db.Column(db.String(30), unique=True, nullable=False)
    onboard_hrs_g1      = db.Column(db.Float)
    onboard_hrs_g2      = db.Column(db.Float)
    onboard_hrs_g3      = db.Column(db.Float)
    onboard_hrs_g4      = db.Column(db.Float)
    onboard_hrs_g5      = db.Column(db.Float)
    onboard_hrs_g6      = db.Column(db.Float)
    onboard_hrs_g7      = db.Column(db.Float)
    onboard_hrs_g8      = db.Column(db.Float)
    onboard_hrs_g9      = db.Column(db.Float)
    refrigerated_hrs    = db.Column(db.Float)
    frozen_hrs          = db.Column(db.Float)
    routine_storage     = db.Column(db.String(20))  # 'On-Board' | 'Refrigerated'
    batch_storage       = db.Column(db.String(20))  # 'On-Board' | 'Refrigerated'
    vials_per_batch     = db.Column(db.Integer)     # RM col BH
    default_batches_yr  = db.Column(db.Integer)     # TP col CA (default 26)

    def onboard_hrs_for_group(self, group: int) -> float:
        """Return on-board stability hours for the given analyser group."""
        return getattr(self, f'onboard_hrs_g{group}', None)

    def __repr__(self):
        return f'<CoagProductStability {self.sku}>'

class AppSettings(db.Model):
    """
    Global application settings — one singleton row (id=1).
    Editable in Admin → General Settings.
    Covers defaults for all instrument groups (coag, hema, etc.)
    """
    __tablename__ = 'coag_settings'   # keep existing table name — no migration needed

    id              = db.Column(db.Integer, primary_key=True)

    # ── Coag defaults ────────────────────────────────────────────────────────
    hours_per_day   = db.Column(db.Integer, default=8,
                        doc="Working hours per day. <12 → Refrigerated storage mode.")
    default_batches = db.Column(db.Integer, default=26,
                        doc="Default annual batch runs when not specified by assay.")
    repeat_rate_pct = db.Column(db.Float, default=5.0,
                        doc="Default repeat rate % when not provided by user.")

    # ── XLSM bridge ──────────────────────────────────────────────────────────
    xlsm_enabled    = db.Column(db.Boolean, default=False,
                        doc="Enable XLSM side-by-side comparison. "
                            "Requires OPEX_XLSM_PATH env var to be set.")

    @classmethod
    def get(cls):
        """Return the singleton settings row, creating it if absent."""
        row = cls.query.get(1)
        if row is None:
            row = cls(id=1)
            from app import db as _db
            _db.session.add(row)
            _db.session.commit()
        return row

    def __repr__(self):
        return f'<AppSettings hours={self.hours_per_day} xlsm={self.xlsm_enabled}>'

# Keep backward-compatible alias so existing imports don't break during transition
CoagSettings = AppSettings


class CoagReagentConsumable(db.Model):
    """
    Per-protocol, per-analyser reagent consumable (Owren's Veronal Buffer,
    Clean I/II, Coagwasher, etc.) from Test Protocols (Coag) cols HH-HY.

    protocol_name  matches CoagProtocol.protocol_name  (join key)
    analyser_code  e.g. 'CN-3000', 'CS-5100', 'CA-600' — use 'CA-600' for CA-660
    consumable_no  1 or 2 (Consumable 1 Matrix / Consumable 2 Matrix)
    sku            SAI SKU of the consumable (e.g. SAI_B4234-25, SAI_96406313)
    vol_per_test_ul µL of this consumable consumed per test run
    vol_per_pack_ml mL per pack (from Reagent Master col CO)
    """
    __tablename__ = 'coag_reagent_consumables'
    id              = db.Column(db.Integer, primary_key=True)
    protocol_name   = db.Column(db.String(120), nullable=False, index=True)
    analyser_code   = db.Column(db.String(20),  nullable=False)
    consumable_no   = db.Column(db.Integer, default=1)  # 1 or 2
    sku             = db.Column(db.String(30),  nullable=False)
    vol_per_test_ul        = db.Column(db.Float, default=0.0)
    vol_per_pack_ml        = db.Column(db.Float)
    annual_base_rinse_ul   = db.Column(db.Float, default=0.0,
        doc='Annual vol µL from rinse+shutdown events (instrument-level, independent of assay count)')
    startup_ul_per_assay_yr = db.Column(db.Float, default=0.0,
        doc='Annual vol µL from startup events PER active assay (multiply by n_active_assays)')

    __table_args__ = (
        db.UniqueConstraint('protocol_name', 'analyser_code', 'consumable_no',
                            name='uq_reagent_consumable'),
    )

    def __repr__(self):
        return (f'<CoagReagentConsumable {self.protocol_name}/'
                f'{self.analyser_code}/{self.sku}>')


class CoagAssayAvailability(db.Model):
    """
    Which assays are available on each instrument series.
    Sourced from Assay Details HU37:HY81.

    instrument_series  'CN-Series' | 'CS-Series' | 'CA-Series'
    assay_name         name as it appears in the Reagent Master
    slot_number        1-44 (position in the assay selection list)
    """
    __tablename__ = 'coag_assay_availability'
    id                = db.Column(db.Integer, primary_key=True)
    instrument_series = db.Column(db.String(20), nullable=False, index=True)
    slot_number       = db.Column(db.Integer, nullable=False)
    assay_name        = db.Column(db.String(100), nullable=False)

    __table_args__ = (
        db.UniqueConstraint('instrument_series', 'slot_number',
                            name='uq_coag_assay_avail'),
    )

    def __repr__(self):
        return f'<CoagAssayAvailability {self.instrument_series} #{self.slot_number} {self.assay_name}>'


class CoagCs5100BaseItem(db.Model):
    """Base INNOVANCE kit items emitted on all CS-5100 bundles >= min_assay_count."""
    __tablename__ = 'coag_cs5100_base_items'
    id              = db.Column(db.Integer, primary_key=True)
    sku             = db.Column(db.String)
    mat_number      = db.Column(db.String)
    description     = db.Column(db.String)
    qty             = db.Column(db.Integer, default=1)
    min_assay_count = db.Column(db.Integer, default=2)
    active          = db.Column(db.Integer, default=1)


class CoagProtocolOverride(db.Model):
    """When trigger_assay is active (or analyser_code matches), use override_proto instead."""
    __tablename__ = 'coag_protocol_overrides'
    id             = db.Column(db.Integer, primary_key=True)
    assay_name     = db.Column(db.String)
    trigger_assay  = db.Column(db.String)
    override_proto = db.Column(db.String)
    active         = db.Column(db.Integer, default=1)
    analyser_code  = db.Column(db.String, nullable=True)
    market         = db.Column(db.String(10), default='BOTH')  # 'US','OUS','BOTH'

# =====================================================================
# APPEND TO THE END OF app/models.py
# =====================================================================
# Three new tables that persist Salesforce sessions for the OpEx
# calculator's GetData / Writeback / Revert flow.
# =====================================================================
import json
from datetime import datetime
from . import db


class SfSession(db.Model):
    """
    One row per "user clicked GetData on Q-xxx".

    Lifecycle: status moves through:
        loaded     -> data fetched, awaiting calc
        written    -> writeback succeeded
        partial    -> writeback partially succeeded
        reverted   -> writeback was reverted
        failed     -> auth/load/calc failed
    """
    __tablename__ = 'sf_sessions'
    id                  = db.Column(db.Integer, primary_key=True)

    # Source identifiers
    proposal_name       = db.Column(db.String(40), index=True)   # Q-00057915
    proposal_id         = db.Column(db.String(20), index=True)   # a6B...
    account_name        = db.Column(db.String(255))
    approval_stage      = db.Column(db.String(40))

    # ProductConfiguration identifiers
    write_config_id     = db.Column(db.String(20))               # Saved cart we'll write to
    write_config_status = db.Column(db.String(40))
    read_config_id      = db.Column(db.String(20))               # may equal write_config_id; differs for recalc
    is_recalculation    = db.Column(db.Boolean, default=False)

    # Calculator
    calculator_type     = db.Column(db.String(20), default='hemo')   # 'hemo' | 'xn'

    # Workflow
    status              = db.Column(db.String(20), default='loaded')
    retrieved_at        = db.Column(db.DateTime, default=datetime.utcnow)
    written_at          = db.Column(db.DateTime)
    reverted_at         = db.Column(db.DateTime)

    # Relationships
    lines     = db.relationship(
        'SfSessionLine', backref='session',
        cascade='all, delete-orphan', lazy='select')
    artifact  = db.relationship(
        'SfSessionArtifact', backref='session', uselist=False,
        cascade='all, delete-orphan')

    def __repr__(self):
        return f'<SfSession {self.id} {self.proposal_name} status={self.status}>'


class SfSessionLine(db.Model):
    """
    One row per LineItem returned from Salesforce. Includes the writeback
    target (line_id) and the PAVs as a JSON blob so we can re-derive the
    calculator inputs without re-querying Salesforce.

    All meaningful denormalised fields are pulled out for SQL filtering;
    pav_json holds anything we don't promote to a column.
    """
    __tablename__ = 'sf_session_lines'
    id                = db.Column(db.Integer, primary_key=True)
    session_id        = db.Column(db.Integer,
                                  db.ForeignKey('sf_sessions.id'),
                                  nullable=False, index=True)

    # SF identifiers
    line_id           = db.Column(db.String(20), index=True)     # a2A... — writeback target
    product_type      = db.Column(db.String(40))                  # APTS_ProductType__c
    custom_line_item  = db.Column(db.String(255))                 # APTS_CustomLineItem__c
    product_code      = db.Column(db.String(80))                  # Product2.ProductCode
    product_name      = db.Column(db.String(255))                 # Product2.Name
    description       = db.Column(db.String(1000))                # Product2.Description
    line_number       = db.Column(db.String(20))
    parent_bundle_num = db.Column(db.String(20))

    # Quantities through the lifecycle
    current_qty       = db.Column(db.Float)                       # whatever SF said when we loaded
    calc_qty          = db.Column(db.Float)                       # calculator's verdict (may be 0)
    written_qty       = db.Column(db.Float)                       # what we successfully wrote

    # All PAV fields, JSON-encoded
    pav_json          = db.Column(db.Text)

    @property
    def pav(self):
        """JSON-decoded PAV dict; returns {} if pav_json is null."""
        if not self.pav_json:
            return {}
        try:
            return json.loads(self.pav_json)
        except (ValueError, TypeError):
            return {}

    def __repr__(self):
        return f'<SfSessionLine {self.line_id} type={self.product_type} item={self.custom_line_item}>'


class SfSessionArtifact(db.Model):
    """
    Bulky JSON blobs for one session — separate table so SfSessionLine
    rows stay light. Each blob is stored as TEXT (nullable):

        raw_load_json             — full SF response from the load step
        calc_input_json           — what was fed to the calculator
        calc_output_json          — raw engine output
        writeback_request_json    — the records list sent to SF
        writeback_response_json   — SF's response (with per-record status)
        audit_json                — old/new pairs — used by execute_revert()
    """
    __tablename__ = 'sf_session_artifacts'
    session_id              = db.Column(db.Integer,
                                        db.ForeignKey('sf_sessions.id'),
                                        primary_key=True)
    raw_load_json           = db.Column(db.Text)
    calc_input_json         = db.Column(db.Text)
    calc_output_json        = db.Column(db.Text)
    writeback_request_json  = db.Column(db.Text)
    writeback_response_json = db.Column(db.Text)
    audit_json              = db.Column(db.Text)

    def __repr__(self):
        return f'<SfSessionArtifact session_id={self.session_id}>'
