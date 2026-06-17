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
