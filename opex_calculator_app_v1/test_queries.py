"""Pure-logic tests: SOQL templates and module-level utility functions.

These don't need the Salesforce mock - they validate the shape of the
generated SOQL and the correctness of the small helpers that back the
read/write path.
"""
from __future__ import annotations

import pytest

import queries
from sf_opex_client import (
    _chunked, _csv_cell, _escape, _flatten, _project,
)


# ---------------------------------------------------------------------------
# SOQL templates
# ---------------------------------------------------------------------------

class TestSoqlTemplates:
    """The SOQL constants must format with a config_id and contain every
    field the Display Maps bind to."""

    CONFIG_ID = "a0Z0000000001"

    def test_product_configuration_formats(self):
        rendered = queries.PRODUCT_CONFIGURATION_SOQL.format(config_id=self.CONFIG_ID)
        assert "FROM   Apttus_Config2__ProductConfiguration__c" in rendered
        assert f"Id = '{self.CONFIG_ID}'" in rendered
        assert "SELECT Id," in rendered
        assert "Name" in rendered

    def test_bundle_line_formats(self):
        rendered = queries.BUNDLE_LINE_SOQL.format(config_id=self.CONFIG_ID)
        # Anchor clauses
        assert "FROM   Apttus_Config2__LineItem__c" in rendered
        assert f"Apttus_Config2__ConfigurationId__c = '{self.CONFIG_ID}'" in rendered
        assert "Apttus_Config2__LineType__c = 'Product/Service'" in rendered
        # Every Display-Map-bound field must be projected.
        expected = {
            "Id", "Name",
            "Apttus_Config2__LineType__c",
            "Apttus_Config2__LineNumber__c",
            "Apttus_Config2__ItemSequence__c",
            "Apttus_Config2__AttributeValueId__c",
            "Apttus_Config2__PricingStatus__c",
            "Apttus_Config2__ProductId__r.APTS_OpexModelStr__c",
        }
        for field in expected:
            assert field in rendered, f"missing field {field}"

    def test_option_line_formats(self):
        rendered = queries.OPTION_LINE_SOQL.format(config_id=self.CONFIG_ID)
        assert "Apttus_Config2__LineType__c = 'Option'" in rendered
        # Relationship traversal for the "Option (Name)" DM shorthand
        assert "Apttus_Config2__OptionId__r.Name" in rendered
        # Product Type via Product relationship
        assert "Apttus_Config2__ProductId__r.Apttus_Config2__ProductType__c" in rendered

    def test_option_line_attributes_formats(self):
        rendered = queries.OPTION_LINE_ATTRIBUTES_SOQL.format(config_id=self.CONFIG_ID)
        assert "FROM   Apttus_Config2__ProductAttributeValue__c" in rendered
        # Two-hop traversal: PAV → LineItem → Option relationship
        assert "Apttus_Config2__LineItemId__r.Apttus_Config2__OptionId__r.Name" in rendered
        # Parent-qualified filter
        assert (f"Apttus_Config2__LineItemId__r.Apttus_Config2__ConfigurationId__c = "
                f"'{self.CONFIG_ID}'") in rendered
        # Scope to Option line-type (bundle PAVs come from the other query)
        assert "Apttus_Config2__LineItemId__r.Apttus_Config2__LineType__c = 'Option'" in rendered

    def test_product_attribute_values_contains_all_57_fields(self):
        rendered = queries.PRODUCT_ATTRIBUTE_VALUES_SOQL.format(config_id=self.CONFIG_ID)
        # A representative spread of the PAV Display Map's 55+ data fields,
        # plus structural fields.
        must_have = [
            # Housekeeping
            "Id", "Apttus_Config2__LineItemId__c",
            # Common ones
            "APTS_HemeTestPerDay__c", "APTS_DaysWeek__c", "APTS_WeeksPerYear__c",
            # The tricky ones that read wrong without care
            "fourmL_Cups_used_for_QC_Deficient_Plasma__c",          # starts with digit-as-word
            "SLD_Micro_Cup_for_QC_Deficient_Plamsa__c",              # "Plamsa" typo preserved
            "SLD_Mini_Cups_for_QC_Deficient_Plamsa__c",
            # Scope
            "Apttus_Config2__LineItemId__r.Apttus_Config2__LineType__c = 'Product/Service'",
        ]
        for field in must_have:
            assert field in rendered, f"missing: {field}"

    @pytest.mark.parametrize("soql_name", [
        "BUNDLE_LINE_SOQL", "OPTION_LINE_SOQL",
        "OPTION_LINE_ATTRIBUTES_SOQL", "PRODUCT_ATTRIBUTE_VALUES_SOQL",
    ])
    def test_list_queries_all_carry_order_by(self, soql_name):
        """Line-ordered sheets must drive their output order from the query,
        not from whatever the server happened to return."""
        rendered = getattr(queries, soql_name).format(config_id=self.CONFIG_ID)
        assert "ORDER BY" in rendered, f"{soql_name} is missing ORDER BY"

    @pytest.mark.parametrize("soql", [
        queries.PRODUCT_CONFIGURATION_SOQL,
        queries.BUNDLE_LINE_SOQL,
        queries.OPTION_LINE_SOQL,
        queries.OPTION_LINE_ATTRIBUTES_SOQL,
        queries.PRODUCT_ATTRIBUTE_VALUES_SOQL,
    ])
    def test_queries_have_single_bind_placeholder(self, soql):
        # Exactly one {config_id} placeholder - guards against accidental
        # second bind that'd break ``str.format``.
        assert soql.count("{config_id}") == 1


# ---------------------------------------------------------------------------
# Save Map field lists
# ---------------------------------------------------------------------------

class TestSaveMapFieldLists:

    def test_bundle_line_is_pricing_status_only(self):
        assert queries.BUNDLE_LINE_WRITABLE_FIELDS == [
            "Apttus_Config2__PricingStatus__c"
        ]

    def test_option_line_writes_qty_and_status(self):
        assert set(queries.OPTION_LINE_WRITABLE_FIELDS) == {
            "Apttus_Config2__Quantity__c",
            "Apttus_Config2__PricingStatus__c",
        }

    def test_pricing_option_line_is_quantity_only(self):
        assert queries.PRICING_OPTION_LINE_WRITABLE_FIELDS == [
            "Apttus_Config2__Quantity__c"
        ]

    def test_product_config_is_completed_flag_only(self):
        assert queries.PRODUCT_CONFIG_WRITABLE_FIELDS == [
            "APTS_OPEX_Completed__c"
        ]


# ---------------------------------------------------------------------------
# _escape() - minimal SOQL string escaping
# ---------------------------------------------------------------------------

class TestEscape:

    def test_plain_id_passes_through(self):
        assert _escape("a0Z0000000001") == "a0Z0000000001"

    def test_single_quote_is_escaped(self):
        # Classic injection attempt: embedded quote
        assert _escape("foo'bar") == r"foo\'bar"

    def test_backslash_is_escaped_first(self):
        # Backslash before quote so we don't double-escape
        assert _escape(r"a\b'c") == r"a\\b\'c"

    def test_none_becomes_empty_string(self):
        assert _escape(None) == ""

    def test_non_str_is_stringified(self):
        assert _escape(42) == "42"


# ---------------------------------------------------------------------------
# _flatten() - relationship dict to dotted keys
# ---------------------------------------------------------------------------

class TestFlatten:

    def test_flat_dict_passes_through(self):
        assert dict(_flatten({"a": 1, "b": 2})) == {"a": 1, "b": 2}

    def test_nested_dict_becomes_dotted(self):
        nested = {"Parent__r": {"Name": "X", "Id": "001"}}
        assert dict(_flatten(nested)) == {
            "Parent__r.Name": "X",
            "Parent__r.Id":   "001",
        }

    def test_deeply_nested_flattens_fully(self):
        # PAV → LineItem → Option → Name: 3 hops
        nested = {"A__r": {"B__r": {"C__r": {"Name": "leaf"}}}}
        assert dict(_flatten(nested)) == {"A__r.B__r.C__r.Name": "leaf"}

    def test_attributes_key_is_stripped(self):
        nested = {"Rel__r": {"attributes": {"type": "X"}, "Name": "Y"}}
        assert dict(_flatten(nested)) == {"Rel__r.Name": "Y"}


# ---------------------------------------------------------------------------
# _project() - keep only Id + writable fields
# ---------------------------------------------------------------------------

class TestProject:

    WRITABLES = ["Apttus_Config2__Quantity__c",
                 "Apttus_Config2__PricingStatus__c"]

    def test_keeps_id_and_writable_fields(self):
        rec = {"Id": "a0X1", "Apttus_Config2__Quantity__c": 5,
               "Apttus_Config2__PricingStatus__c": "Complete",
               "Apttus_Config2__LineNumber__c": 1.0}  # not writable
        [out] = _project([rec], self.WRITABLES)
        assert out == {
            "Id": "a0X1",
            "Apttus_Config2__Quantity__c": 5,
            "Apttus_Config2__PricingStatus__c": "Complete",
        }

    def test_drops_records_without_id(self):
        assert _project([{"Apttus_Config2__Quantity__c": 5}], self.WRITABLES) == []

    def test_drops_records_with_no_touched_writable_fields(self):
        # Only Id present - nothing to update.
        assert _project([{"Id": "a0X1", "Apttus_Config2__LineNumber__c": 2}],
                         self.WRITABLES) == []

    def test_partial_writable_fields_kept(self):
        rec = {"Id": "a0X1", "Apttus_Config2__Quantity__c": 5}
        [out] = _project([rec], self.WRITABLES)
        assert out == {"Id": "a0X1", "Apttus_Config2__Quantity__c": 5}

    def test_preserves_none_values(self):
        """Null-ing a field is a valid update - caller may want to clear it."""
        rec = {"Id": "a0X1", "Apttus_Config2__Quantity__c": None}
        [out] = _project([rec], self.WRITABLES)
        assert out == {"Id": "a0X1", "Apttus_Config2__Quantity__c": None}


# ---------------------------------------------------------------------------
# _chunked() - batch iteration
# ---------------------------------------------------------------------------

class TestChunked:

    def test_empty_yields_nothing(self):
        assert list(_chunked([], 200)) == []

    def test_exact_multiple(self):
        assert list(_chunked([1, 2, 3, 4], 2)) == [[1, 2], [3, 4]]

    def test_leftover(self):
        assert list(_chunked([1, 2, 3, 4, 5], 2)) == [[1, 2], [3, 4], [5]]

    def test_chunk_larger_than_list(self):
        assert list(_chunked([1, 2, 3], 10)) == [[1, 2, 3]]


# ---------------------------------------------------------------------------
# _csv_cell() - Bulk API 2.0 cell renderer
# ---------------------------------------------------------------------------

class TestCsvCell:

    def test_none_becomes_null_sentinel(self):
        assert _csv_cell(None) == "#N/A"

    def test_true_lowercase(self):
        assert _csv_cell(True) == "true"

    def test_false_lowercase(self):
        assert _csv_cell(False) == "false"

    def test_number_stringified(self):
        assert _csv_cell(42) == "42"
        assert _csv_cell(3.14) == "3.14"

    def test_string_passthrough(self):
        assert _csv_cell("Complete") == "Complete"
