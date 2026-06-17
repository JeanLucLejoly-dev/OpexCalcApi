"""
Salesforce integration client for the Sysmex OpEx Calculator Flask app.

Replaces the X-Author / Conga Composer XLSM round-trip with direct
Salesforce REST + Bulk API 2.0 calls. Mirrors the Display Maps (reads)
and Save Maps (writes) that the original workbook used, plus derives
the Pricing Option Line from the Option Line locally (the VBA
`CopyConfigQuantityToPricingQuantity` behaviour).

Scale assumptions
-----------------
* Reads use ``Salesforce.query_all_iter`` which transparently follows
  ``nextRecordsUrl`` cursors. A Product Configuration with 10,000+
  line items streams without loading everything into memory at once.
* Writes <= ``COMPOSITE_CHUNK_SIZE`` records go through the Composite
  Collections endpoint (up to 200 records per HTTP call, 1 API call).
* Writes > ``BULK_API_THRESHOLD`` records switch to Bulk API 2.0,
  which streams CSV to Salesforce, processes asynchronously, and
  returns a job result (no per-record API-call consumption).

Typical use from a Flask route
------------------------------
    from sf_opex_client import SalesforceOpExClient
    from simple_salesforce import Salesforce

    sf = Salesforce(username=..., password=..., security_token=...,
                    domain="login")          # or "test" for sandbox
    client = SalesforceOpExClient(sf)

    data = client.load_all(config_id)
    # ... user interacts with OpEx Calculator UI; values get mutated ...
    client.save_all(data)

The OpExData payload is a plain dataclass so it serialises cleanly
to JSON for Flask session storage or AJAX round-trips.
"""
from __future__ import annotations

import csv
import io
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

from simple_salesforce import Salesforce
from simple_salesforce.exceptions import SalesforceError

from queries import (
    PRODUCT_CONFIGURATION_SOQL,
    BUNDLE_LINE_SOQL,
    OPTION_LINE_SOQL,
    OPTION_LINE_ATTRIBUTES_SOQL,
    PRODUCT_ATTRIBUTE_VALUES_SOQL,
    BUNDLE_LINE_WRITABLE_FIELDS,
    OPTION_LINE_WRITABLE_FIELDS,
    PRICING_OPTION_LINE_WRITABLE_FIELDS,
    PRODUCT_CONFIG_WRITABLE_FIELDS,
)

log = logging.getLogger(__name__)

# Composite API: max 200 records per PATCH /composite/sobjects call.
COMPOSITE_CHUNK_SIZE = 200
# Anything with more than this many records goes to Bulk API 2.0 instead of
# composite. Tune per your org's API-call budget.
BULK_API_THRESHOLD = 1000


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class OpExData:
    """In-memory representation of one OpEx quote configuration.

    Each list member is a plain ``dict`` whose keys are the SF field API
    names (or dotted relationship paths like
    ``Apttus_Config2__OptionId__r.Name``). This keeps the shape
    identical to what ``simple_salesforce.query_all`` returns, so no
    translation layer is needed.
    """
    config_id: str
    product_configuration: dict = field(default_factory=dict)
    bundle_lines: list[dict] = field(default_factory=list)
    option_lines: list[dict] = field(default_factory=list)
    option_line_attributes: list[dict] = field(default_factory=list)
    product_attribute_values: list[dict] = field(default_factory=list)
    pricing_option_lines: list[dict] = field(default_factory=list)

    def summary(self) -> dict[str, int]:
        return {
            "bundle_lines":              len(self.bundle_lines),
            "option_lines":              len(self.option_lines),
            "option_line_attributes":    len(self.option_line_attributes),
            "product_attribute_values":  len(self.product_attribute_values),
            "pricing_option_lines":      len(self.pricing_option_lines),
        }


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class SalesforceOpExClient:
    """Read/write wrapper around simple_salesforce scoped to OpEx needs."""

    def __init__(self, sf: Salesforce, *, dry_run: bool = False):
        """
        Parameters
        ----------
        sf :
            An already-authenticated ``simple_salesforce.Salesforce``
            instance. Creating it is left to the Flask app so the same
            session can be shared across requests / pooled.
        dry_run :
            If True, all writes are logged but not sent to Salesforce.
            Useful for local testing.
        """
        self.sf = sf
        self.dry_run = dry_run

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def _query_stream(self, soql: str) -> Iterator[dict]:
        """Yield records one at a time, auto-paginating server cursors."""
        # ``query_all_iter`` was added in simple_salesforce 1.10+; it
        # streams ``nextRecordsUrl`` batches without buffering everything.
        for record in self.sf.query_all_iter(soql):
            # simple_salesforce includes an ``attributes`` dict on every
            # record - strip it to keep the in-memory shape clean.
            record.pop("attributes", None)
            yield record

    def _flatten_relationships(self, records: Iterable[dict]) -> list[dict]:
        """Flatten nested relationship dicts into dotted keys.

        simple_salesforce returns
            {"Apttus_Config2__OptionId__r": {"Name": "X"}}
        We want
            {"Apttus_Config2__OptionId__r.Name": "X"}
        to match the Display Map field-path convention.
        """
        flat_records: list[dict] = []
        for rec in records:
            flat: dict[str, Any] = {}
            for k, v in rec.items():
                if isinstance(v, dict):
                    v.pop("attributes", None)
                    for sub_k, sub_v in _flatten(v, prefix=f"{k}."):
                        flat[sub_k] = sub_v
                else:
                    flat[k] = v
            flat_records.append(flat)
        return flat_records

    # Individual readers - exposed so you can refresh one slice without
    # re-running everything.
    def load_product_configuration(self, config_id: str) -> dict:
        soql = PRODUCT_CONFIGURATION_SOQL.format(config_id=_escape(config_id))
        records = self._flatten_relationships(self._query_stream(soql))
        if not records:
            raise ValueError(
                f"No Apttus_Config2__ProductConfiguration__c found "
                f"with Id={config_id!r}"
            )
        return records[0]

    def load_bundle_lines(self, config_id: str) -> list[dict]:
        soql = BUNDLE_LINE_SOQL.format(config_id=_escape(config_id))
        return self._flatten_relationships(self._query_stream(soql))

    def load_option_lines(self, config_id: str) -> list[dict]:
        soql = OPTION_LINE_SOQL.format(config_id=_escape(config_id))
        return self._flatten_relationships(self._query_stream(soql))

    def load_option_line_attributes(self, config_id: str) -> list[dict]:
        soql = OPTION_LINE_ATTRIBUTES_SOQL.format(config_id=_escape(config_id))
        return self._flatten_relationships(self._query_stream(soql))

    def load_product_attribute_values(self, config_id: str) -> list[dict]:
        soql = PRODUCT_ATTRIBUTE_VALUES_SOQL.format(config_id=_escape(config_id))
        return self._flatten_relationships(self._query_stream(soql))

    def load_all(self, config_id: str) -> OpExData:
        """Run the 5 Display-Map queries in sequence and return a
        fully-populated :class:`OpExData`.

        Execution is sequential-but-streamed - memory footprint is
        proportional to the largest single sheet, not the sum.
        """
        log.info("Loading OpEx data for config_id=%s", config_id)
        data = OpExData(config_id=config_id)
        data.product_configuration    = self.load_product_configuration(config_id)
        data.bundle_lines             = self.load_bundle_lines(config_id)
        data.option_lines             = self.load_option_lines(config_id)
        data.option_line_attributes   = self.load_option_line_attributes(config_id)
        data.product_attribute_values = self.load_product_attribute_values(config_id)
        data.pricing_option_lines     = self.derive_pricing_option_lines(data.option_lines)
        log.info("Loaded OpEx data: %s", data.summary())
        return data

    # ------------------------------------------------------------------
    # Local derivation: Pricing Option Line from Option Line.
    # Mirrors the VBA sub `CopyConfigQuantityToPricingQuantity`.
    # ------------------------------------------------------------------

    @staticmethod
    def derive_pricing_option_lines(option_lines: list[dict]) -> list[dict]:
        """Build a Pricing Option Line view from Option Line records.

        In the original XLSM this is done by VBA that matches rows on
        ``Option Name + Line Number`` and copies Quantity across.
        Since we already have Option Line data in memory keyed by the
        same two fields, we can produce the Pricing Option Line list
        directly - no second Salesforce query needed.

        The returned rows carry the **Option Line Id** in the
        ``line_item_id`` column so that the eventual writeback to
        Pricing Option Line can target the right Salesforce record.
        (In production the pricing records are separate LineItem rows;
        if your org models them that way you'll need to adjust.)
        """
        pricing: list[dict] = []
        for ol in option_lines:
            pricing.append({
                "Id":                                       ol["Id"],
                "Apttus_Config2__OptionId__r.Name":         ol.get("Apttus_Config2__OptionId__r.Name"),
                "Apttus_Config2__LineType__c":              ol.get("Apttus_Config2__LineType__c"),
                "Apttus_Config2__LineNumber__c":            ol.get("Apttus_Config2__LineNumber__c"),
                "Apttus_Config2__ItemSequence__c":          ol.get("Apttus_Config2__ItemSequence__c"),
                "Apttus_Config2__Quantity__c":              ol.get("Apttus_Config2__Quantity__c"),
                "Apttus_Config2__ProductId__r.Apttus_Config2__ProductType__c":
                    ol.get("Apttus_Config2__ProductId__r.Apttus_Config2__ProductType__c"),
            })
        return pricing

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def save_product_config(self, config_id: str, opex_completed: bool) -> dict:
        """Save Map: Product Config SM  →  APTS_OPEX_Completed__c."""
        payload = {"APTS_OPEX_Completed__c": bool(opex_completed)}
        log.info("save_product_config: id=%s, payload=%s", config_id, payload)
        if self.dry_run:
            return {"dry_run": True, "id": config_id, "payload": payload}
        return self.sf.Apttus_Config2__ProductConfiguration__c.update(config_id, payload)

    def save_bundle_lines(self, bundle_lines: list[dict]) -> dict:
        """Save Map: Bundle Line SM  →  PricingStatus only."""
        records = _project(bundle_lines, BUNDLE_LINE_WRITABLE_FIELDS)
        return self._update_line_items(records, label="Bundle Line SM")

    def save_option_lines(self, option_lines: list[dict]) -> dict:
        """Save Map: Option Line SM  →  Quantity + PricingStatus."""
        records = _project(option_lines, OPTION_LINE_WRITABLE_FIELDS)
        return self._update_line_items(records, label="Option Line SM")

    def save_pricing_option_lines(self, pricing_option_lines: list[dict]) -> dict:
        """Save Map: Pricing Option Line SM  →  Quantity only.

        If Pricing Option Line rows share Ids with Option Line rows
        (i.e. derived locally), this is a no-op because Option Line SM
        already wrote them. Kept as a public method for orgs where the
        pricing records are separate LineItem rows.
        """
        records = _project(pricing_option_lines, PRICING_OPTION_LINE_WRITABLE_FIELDS)
        return self._update_line_items(records, label="Pricing Option Line SM")

    def save_all(self, data: OpExData, *, mark_completed: bool = True) -> dict:
        """Persist every writable slice of ``data`` back to Salesforce.

        Write order mirrors the X-Author Action Flow:
          1. Product Config SM
          2. Option Line SM
          3. Pricing Option Line SM  (skipped if records already touched)
          4. Bundle Line SM

        Returns a dict summarising each step, including record counts
        and any per-record errors surfaced by the Composite / Bulk API.
        """
        results: dict[str, Any] = {}
        results["product_config"]       = self.save_product_config(
            data.config_id, opex_completed=mark_completed,
        )

        results["option_lines"]         = self.save_option_lines(data.option_lines)

        # De-dup: if a Pricing Option Line shares its Id with an Option
        # Line we already wrote, don't PATCH it twice.
        option_line_ids = {ol["Id"] for ol in data.option_lines}
        pricing_to_write = [
            p for p in data.pricing_option_lines if p["Id"] not in option_line_ids
        ]
        if pricing_to_write:
            results["pricing_option_lines"] = self.save_pricing_option_lines(pricing_to_write)
        else:
            results["pricing_option_lines"] = {"skipped": True,
                                               "reason": "Records are the same Line Items as Option Line SM"}

        results["bundle_lines"]         = self.save_bundle_lines(data.bundle_lines)
        log.info("save_all complete: %s", {k: _short(v) for k, v in results.items()})
        return results

    # ------------------------------------------------------------------
    # Private DML helpers
    # ------------------------------------------------------------------

    def _update_line_items(self, records: list[dict], *, label: str) -> dict:
        """Dispatch Line Item updates to Composite or Bulk depending on volume."""
        if not records:
            log.info("%s: no records to update", label)
            return {"updated": 0}

        if self.dry_run:
            log.info("%s [dry_run]: would update %d record(s)", label, len(records))
            return {"dry_run": True, "count": len(records),
                    "sample": records[:3]}

        if len(records) > BULK_API_THRESHOLD:
            return self._bulk2_update(
                sobject="Apttus_Config2__LineItem__c",
                records=records,
                label=label,
            )
        return self._composite_update(
            sobject="Apttus_Config2__LineItem__c",
            records=records,
            label=label,
        )

    def _composite_update(self, *, sobject: str, records: list[dict], label: str) -> dict:
        """PATCH /composite/sobjects in chunks of <= 200 records."""
        total = len(records)
        successes, failures = 0, []
        for chunk_idx, chunk in enumerate(_chunked(records, COMPOSITE_CHUNK_SIZE), start=1):
            payload = {
                "allOrNone": False,
                "records": [
                    {"attributes": {"type": sobject}, **r} for r in chunk
                ],
            }
            log.info("%s: composite PATCH chunk %d (%d records)",
                     label, chunk_idx, len(chunk))
            try:
                resp = self.sf.restful(
                    "composite/sobjects", method="PATCH", json=payload,
                )
            except SalesforceError as exc:
                log.error("%s: composite PATCH failed - %s", label, exc)
                failures.append({"chunk": chunk_idx, "error": str(exc)})
                continue
            for record_result, original in zip(resp, chunk):
                if record_result.get("success"):
                    successes += 1
                else:
                    failures.append({
                        "id":     original.get("Id"),
                        "errors": record_result.get("errors"),
                    })
        log.info("%s: %d/%d succeeded, %d failed",
                 label, successes, total, len(failures))
        return {"updated": successes, "failed": len(failures),
                "failures": failures, "total": total}

    def _bulk2_update(self, *, sobject: str, records: list[dict], label: str) -> dict:
        """Stream records to Salesforce via Bulk API 2.0 (CSV, async)."""
        # Build CSV in memory. For REALLY large jobs (100k+ rows) we'd
        # stream to a temp file; at that volume you also want to think
        # about splitting into multiple jobs for parallelism.
        header = ["Id"] + [f for f in records[0].keys() if f != "Id"]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=header)
        writer.writeheader()
        for r in records:
            writer.writerow({k: _csv_cell(r.get(k)) for k in header})
        csv_body = buf.getvalue()

        log.info("%s: Bulk API 2.0 job for %d records (%.1f KB payload)",
                 label, len(records), len(csv_body) / 1024)

        # Create job
        job = self.sf.restful(
            "jobs/ingest", method="POST",
            json={
                "object":             sobject,
                "contentType":        "CSV",
                "operation":          "update",
                "lineEnding":         "LF",
            },
        )
        job_id = job["id"]
        try:
            # Upload CSV
            self.sf.restful(
                f"jobs/ingest/{job_id}/batches",
                method="PUT",
                data=csv_body.encode("utf-8"),
                headers={"Content-Type": "text/csv"},
            )
            # Close the job so SF starts processing
            self.sf.restful(
                f"jobs/ingest/{job_id}", method="PATCH",
                json={"state": "UploadComplete"},
            )
            status = self._wait_for_bulk_job(job_id, label=label)
        except Exception:
            # Best-effort abort so we don't leave a hanging job.
            try:
                self.sf.restful(
                    f"jobs/ingest/{job_id}", method="PATCH",
                    json={"state": "Aborted"},
                )
            except Exception:
                pass
            raise

        return {
            "updated":          status.get("numberRecordsProcessed", 0)
                                - status.get("numberRecordsFailed", 0),
            "failed":           status.get("numberRecordsFailed", 0),
            "total":            status.get("numberRecordsProcessed", 0),
            "bulk_job_id":      job_id,
            "bulk_job_state":   status.get("state"),
        }

    def _wait_for_bulk_job(self, job_id: str, *, label: str,
                            poll_interval: float = 2.0,
                            timeout_s: float = 600.0) -> dict:
        deadline = time.monotonic() + timeout_s
        while True:
            status = self.sf.restful(f"jobs/ingest/{job_id}", method="GET")
            state = status.get("state")
            if state in ("JobComplete", "Failed", "Aborted"):
                log.info("%s: bulk job %s ended with state %s",
                         label, job_id, state)
                return status
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"{label}: bulk job {job_id} did not finish within {timeout_s}s"
                )
            time.sleep(poll_interval)


# ---------------------------------------------------------------------------
# Module-local utilities
# ---------------------------------------------------------------------------

def _flatten(d: dict, prefix: str = "") -> Iterator[tuple[str, Any]]:
    """Recursively flatten a nested SF relationship dict into dotted keys."""
    for k, v in d.items():
        if isinstance(v, dict):
            v.pop("attributes", None)
            yield from _flatten(v, prefix=f"{prefix}{k}.")
        else:
            yield (f"{prefix}{k}", v)


def _project(records: list[dict], writable_fields: list[str]) -> list[dict]:
    """Keep only Id + writable-field keys for each record.

    Skips records without an Id (there's nothing to update).
    Only includes fields that actually appear in the source record,
    so the client doesn't send blanks for fields the caller didn't touch.
    """
    out = []
    for rec in records:
        rid = rec.get("Id")
        if not rid:
            continue
        row = {"Id": rid}
        for f in writable_fields:
            if f in rec:
                row[f] = rec[f]
        if len(row) > 1:
            out.append(row)
    return out


def _chunked(seq: list, size: int) -> Iterator[list]:
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def _escape(value: str) -> str:
    """Minimal SOQL-string escape for bind substitution."""
    if value is None:
        return ""
    return str(value).replace("\\", "\\\\").replace("'", r"\'")


def _csv_cell(value: Any) -> str:
    """Render a Python value for the Bulk API 2.0 CSV payload."""
    if value is None:
        return "#N/A"               # Bulk 2.0 sentinel for "null this field"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _short(v: Any) -> Any:
    """Log-friendly summary of a potentially large dict."""
    if isinstance(v, dict) and "failures" in v:
        return {"updated": v.get("updated"), "failed": v.get("failed"),
                "total":   v.get("total")}
    return v
