"""Integration tests for SalesforceOpExClient that mock the Salesforce
session. Verify that:

  * Each ``load_*`` method issues exactly the expected SOQL.
  * Relationship flattening turns nested dicts into dotted keys.
  * ``load_all`` populates every slice of ``OpExData``.
  * ``derive_pricing_option_lines`` carries the right fields over from
    Option Line records.
  * Writes chunk correctly, honour dry-run mode, hit the composite
    endpoint for small volumes and Bulk API for large ones.
"""
from __future__ import annotations

from unittest.mock import MagicMock, call

import pytest

import queries
from sf_opex_client import (
    BULK_API_THRESHOLD, COMPOSITE_CHUNK_SIZE,
    OpExData, SalesforceOpExClient,
)


# ---------------------------------------------------------------------------
# Read path
# ---------------------------------------------------------------------------

class TestReads:

    def test_load_product_configuration_issues_expected_soql(
        self, client, mock_sf, sample_product_config_record,
    ):
        mock_sf.query_all_iter.return_value = iter([sample_product_config_record])
        result = client.load_product_configuration("a0Z0000000001")

        mock_sf.query_all_iter.assert_called_once()
        issued_soql = mock_sf.query_all_iter.call_args.args[0]
        assert "FROM   Apttus_Config2__ProductConfiguration__c" in issued_soql
        assert "Id = 'a0Z0000000001'" in issued_soql

        assert result == {"Id": "a0Z0000000001", "Name": "OpEx Quote Q1-2026"}
        # attributes must be stripped from the returned dict
        assert "attributes" not in result

    def test_load_product_configuration_raises_when_not_found(
        self, client, mock_sf,
    ):
        mock_sf.query_all_iter.return_value = iter([])
        with pytest.raises(ValueError, match="No Apttus_Config2__ProductConfiguration__c"):
            client.load_product_configuration("a0Z9999999999")

    def test_load_bundle_lines_flattens_relationships(
        self, client, mock_sf, sample_bundle_line_records,
    ):
        mock_sf.query_all_iter.return_value = iter(sample_bundle_line_records)
        result = client.load_bundle_lines("a0Z0000000001")

        assert len(result) == 2
        first = result[0]
        # Nested Product dict got flattened to dotted key
        assert first["Apttus_Config2__ProductId__r.APTS_OpexModelStr__c"] == "XN-L-Series"
        # And the original nested key is gone
        assert "Apttus_Config2__ProductId__r" not in first
        # Null relationship on the second record is preserved as a scalar None
        assert result[1]["Apttus_Config2__ProductId__r"] is None

    def test_load_option_lines_flattens_two_relationships(
        self, client, mock_sf, sample_option_line_records,
    ):
        mock_sf.query_all_iter.return_value = iter(sample_option_line_records)
        result = client.load_option_lines("a0Z0000000001")
        first = result[0]
        assert first["Apttus_Config2__OptionId__r.Name"] == "XN-1000 Reagent Pack"
        assert (first["Apttus_Config2__ProductId__r.Apttus_Config2__ProductType__c"]
                == "Reagent")

    def test_load_all_runs_five_queries_and_derives_pricing(
        self, mock_sf, sample_product_config_record,
        sample_bundle_line_records, sample_option_line_records,
    ):
        # Each read yields a fresh iterator per query.
        mock_sf.query_all_iter.side_effect = [
            iter([sample_product_config_record]),   # Product Configuration
            iter(sample_bundle_line_records),        # Bundle Line
            iter(sample_option_line_records),        # Option Line
            iter([]),                                # Option Line Attributes
            iter([]),                                # Product Attribute Values
        ]
        client = SalesforceOpExClient(mock_sf)

        data = client.load_all("a0Z0000000001")

        assert isinstance(data, OpExData)
        assert data.config_id == "a0Z0000000001"
        assert len(data.bundle_lines) == 2
        assert len(data.option_lines) == 2
        # Pricing Option Lines derive 1-for-1 from Option Lines
        assert len(data.pricing_option_lines) == 2
        # Exactly 5 SOQL calls (PC + 4 lists). Pricing is local.
        assert mock_sf.query_all_iter.call_count == 5

    def test_load_all_query_order_matches_action_flow(
        self, mock_sf, sample_product_config_record,
    ):
        mock_sf.query_all_iter.side_effect = [
            iter([sample_product_config_record]),
            iter([]), iter([]), iter([]), iter([]),
        ]
        client = SalesforceOpExClient(mock_sf)
        client.load_all("a0Z0000000001")

        calls = [c.args[0] for c in mock_sf.query_all_iter.call_args_list]
        # Step 1 (Product Config) must come before steps 2-5.
        assert "ProductConfiguration__c" in calls[0]
        assert "Apttus_Config2__LineItem__c" in calls[1]   # Bundle Line
        assert "Apttus_Config2__LineItem__c" in calls[2]   # Option Line
        assert "ProductAttributeValue__c"   in calls[3]    # Option Line Attrs
        assert "ProductAttributeValue__c"   in calls[4]    # PAV


# ---------------------------------------------------------------------------
# Pricing Option Line derivation (pure logic, no SF)
# ---------------------------------------------------------------------------

class TestDerivePricing:

    def test_empty_in_empty_out(self):
        assert SalesforceOpExClient.derive_pricing_option_lines([]) == []

    def test_each_option_line_yields_one_pricing_row(self, sample_option_line_records):
        # Use the flattening path for realistic input shape
        c = SalesforceOpExClient(MagicMock())
        flat = c._flatten_relationships(sample_option_line_records)
        pricing = c.derive_pricing_option_lines(flat)
        assert len(pricing) == len(flat)

    def test_pricing_row_carries_id_and_quantity(self, sample_option_line_records):
        c = SalesforceOpExClient(MagicMock())
        flat = c._flatten_relationships(sample_option_line_records)
        pricing = c.derive_pricing_option_lines(flat)

        assert pricing[0]["Id"]                          == "a0X000000O001"
        assert pricing[0]["Apttus_Config2__Quantity__c"] == 3.0
        assert pricing[0]["Apttus_Config2__OptionId__r.Name"] == "XN-1000 Reagent Pack"

    def test_pricing_row_has_product_type_via_relationship(
        self, sample_option_line_records,
    ):
        c = SalesforceOpExClient(MagicMock())
        flat = c._flatten_relationships(sample_option_line_records)
        pricing = c.derive_pricing_option_lines(flat)
        key = "Apttus_Config2__ProductId__r.Apttus_Config2__ProductType__c"
        assert pricing[0][key] == "Reagent"
        assert pricing[1][key] == "Calibrator"


# ---------------------------------------------------------------------------
# Write path - small volume (composite)
# ---------------------------------------------------------------------------

class TestWritesComposite:

    def _success_response(self, records):
        return [{"id": r["Id"], "success": True, "errors": []} for r in records]

    def test_save_product_config_calls_update_with_boolean(
        self, client, mock_sf,
    ):
        client.save_product_config("a0Z1", opex_completed=True)
        mock_sf.Apttus_Config2__ProductConfiguration__c.update.assert_called_once_with(
            "a0Z1", {"APTS_OPEX_Completed__c": True},
        )

    def test_save_bundle_lines_uses_composite_for_small_batch(
        self, client, mock_sf,
    ):
        bundles = [
            {"Id": "a0X1", "Apttus_Config2__PricingStatus__c": "Complete"},
            {"Id": "a0X2", "Apttus_Config2__PricingStatus__c": "Complete"},
        ]
        mock_sf.restful.return_value = self._success_response(bundles)

        result = client.save_bundle_lines(bundles)

        # One composite call for 2 records
        mock_sf.restful.assert_called_once()
        endpoint = mock_sf.restful.call_args.args[0]
        method = mock_sf.restful.call_args.kwargs["method"]
        payload = mock_sf.restful.call_args.kwargs["json"]

        assert endpoint == "composite/sobjects"
        assert method == "PATCH"
        assert payload["allOrNone"] is False
        assert len(payload["records"]) == 2
        # Each record must carry the sObject type attribute
        assert all(r["attributes"]["type"] == "Apttus_Config2__LineItem__c"
                   for r in payload["records"])
        # Only the writable field is sent (plus Id)
        assert set(payload["records"][0].keys()) == {
            "attributes", "Id", "Apttus_Config2__PricingStatus__c"
        }
        assert result == {"updated": 2, "failed": 0,
                          "failures": [], "total": 2}

    def test_save_option_lines_sends_qty_and_status(
        self, client, mock_sf,
    ):
        option_lines = [{
            "Id": "a0XO1",
            "Apttus_Config2__Quantity__c": 7,
            "Apttus_Config2__PricingStatus__c": "Complete",
            # Non-writable fields must not be sent.
            "Apttus_Config2__LineNumber__c": 1.0,
            "Apttus_Config2__OptionId__r.Name": "XN-1000",
        }]
        mock_sf.restful.return_value = self._success_response(option_lines)

        client.save_option_lines(option_lines)

        sent = mock_sf.restful.call_args.kwargs["json"]["records"][0]
        assert set(sent.keys()) == {
            "attributes", "Id",
            "Apttus_Config2__Quantity__c",
            "Apttus_Config2__PricingStatus__c",
        }

    def test_composite_chunks_at_200(
        self, client, mock_sf,
    ):
        # Build 450 bundle line records to force chunking (200 + 200 + 50).
        bundles = [
            {"Id": f"a0X{i:04d}", "Apttus_Config2__PricingStatus__c": "Complete"}
            for i in range(450)
        ]
        mock_sf.restful.side_effect = [
            self._success_response(bundles[0:200]),
            self._success_response(bundles[200:400]),
            self._success_response(bundles[400:450]),
        ]

        result = client.save_bundle_lines(bundles)

        assert mock_sf.restful.call_count == 3
        # Chunk sizes respect COMPOSITE_CHUNK_SIZE
        sent_sizes = [
            len(c.kwargs["json"]["records"])
            for c in mock_sf.restful.call_args_list
        ]
        assert sent_sizes == [COMPOSITE_CHUNK_SIZE, COMPOSITE_CHUNK_SIZE, 50]
        assert result["updated"] == 450
        assert result["failed"] == 0

    def test_composite_reports_per_record_failures(
        self, client, mock_sf,
    ):
        bundles = [
            {"Id": "a0X1", "Apttus_Config2__PricingStatus__c": "Complete"},
            {"Id": "a0X2", "Apttus_Config2__PricingStatus__c": "Complete"},
        ]
        mock_sf.restful.return_value = [
            {"id": "a0X1", "success": True, "errors": []},
            {"id": "a0X2", "success": False,
             "errors": [{"statusCode": "FIELD_CUSTOM_VALIDATION_EXCEPTION",
                         "message": "Bad state"}]},
        ]
        result = client.save_bundle_lines(bundles)
        assert result["updated"] == 1
        assert result["failed"] == 1
        assert result["failures"][0]["id"] == "a0X2"

    def test_empty_records_is_a_noop(self, client, mock_sf):
        assert client.save_bundle_lines([]) == {"updated": 0}
        assert mock_sf.restful.call_count == 0


# ---------------------------------------------------------------------------
# Write path - large volume (Bulk API 2.0)
# ---------------------------------------------------------------------------

class TestWritesBulk:

    def test_bulk_triggers_above_threshold(
        self, client, mock_sf,
    ):
        # One record more than the threshold forces the Bulk path.
        n = BULK_API_THRESHOLD + 1
        bundles = [
            {"Id": f"a0X{i:05d}", "Apttus_Config2__PricingStatus__c": "Complete"}
            for i in range(n)
        ]
        # Simulate the full Bulk 2.0 lifecycle:
        #   POST jobs/ingest → returns {id}
        #   PUT  .../batches → OK
        #   PATCH .../       → state UploadComplete
        #   GET  .../        → state JobComplete with counts
        mock_sf.restful.side_effect = [
            {"id": "7501X00000ABC"},                              # create job
            None,                                                  # upload CSV
            None,                                                  # mark UploadComplete
            {"state": "JobComplete",
             "numberRecordsProcessed": n,
             "numberRecordsFailed": 0},                            # poll
        ]
        result = client.save_bundle_lines(bundles)

        # 4 restful calls: create, upload, mark-complete, first poll.
        assert mock_sf.restful.call_count == 4
        assert result["bulk_job_id"] == "7501X00000ABC"
        assert result["bulk_job_state"] == "JobComplete"
        assert result["updated"] == n
        assert result["failed"] == 0

    def test_bulk_reports_partial_failures(
        self, client, mock_sf,
    ):
        n = BULK_API_THRESHOLD + 10
        bundles = [
            {"Id": f"a0X{i:05d}", "Apttus_Config2__PricingStatus__c": "Complete"}
            for i in range(n)
        ]
        mock_sf.restful.side_effect = [
            {"id": "7501X00000DEF"},
            None, None,
            {"state": "JobComplete",
             "numberRecordsProcessed": n,
             "numberRecordsFailed": 3},
        ]
        result = client.save_bundle_lines(bundles)
        assert result["updated"] == n - 3
        assert result["failed"] == 3


# ---------------------------------------------------------------------------
# Dry-run mode
# ---------------------------------------------------------------------------

class TestDryRun:

    def test_save_product_config_does_not_call_update(
        self, dry_client, mock_sf,
    ):
        result = dry_client.save_product_config("a0Z1", opex_completed=True)
        mock_sf.Apttus_Config2__ProductConfiguration__c.update.assert_not_called()
        assert result["dry_run"] is True

    def test_save_bundle_lines_does_not_call_restful(
        self, dry_client, mock_sf,
    ):
        bundles = [
            {"Id": "a0X1", "Apttus_Config2__PricingStatus__c": "Complete"},
        ]
        result = dry_client.save_bundle_lines(bundles)
        mock_sf.restful.assert_not_called()
        assert result["dry_run"] is True
        assert result["count"] == 1


# ---------------------------------------------------------------------------
# save_all() orchestration
# ---------------------------------------------------------------------------

class TestSaveAll:

    def test_dedupes_pricing_option_lines_against_option_lines(
        self, dry_client, sample_opex_data,
    ):
        # Default behaviour: pricing rows share Ids with option lines.
        result = dry_client.save_all(sample_opex_data)
        assert result["pricing_option_lines"]["skipped"] is True
        # But option-lines and bundles are reported.
        assert "option_lines" in result
        assert "bundle_lines" in result
        assert "product_config" in result

    def test_pricing_save_runs_when_ids_diverge(
        self, dry_client, sample_opex_data,
    ):
        # Simulate an org where Pricing LineItems are separate records
        # by giving them different Ids than the Option Lines.
        for i, row in enumerate(sample_opex_data.pricing_option_lines):
            row["Id"] = f"a0XP{i:05d}"        # fresh Pricing-only Ids

        result = dry_client.save_all(sample_opex_data)
        # Now pricing DOES run - won't be the skip sentinel.
        assert result["pricing_option_lines"].get("skipped") is not True

    def test_honours_mark_completed_flag(
        self, dry_client, sample_opex_data,
    ):
        result = dry_client.save_all(sample_opex_data, mark_completed=False)
        assert result["product_config"]["payload"] == {
            "APTS_OPEX_Completed__c": False
        }
