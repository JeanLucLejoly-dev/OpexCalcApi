"""
Shared fixtures for the Sysmex OpEx Salesforce client tests.

Running the suite:
    cd /path/to/project
    pytest tests/

With a Flask project layout, put this file and its siblings under
``tests/`` at your project root and ensure ``sf_opex_client.py`` and
``queries.py`` are importable (either because they live next to
``tests/`` or because you ``pip install -e .`` the package).
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Let tests import sf_opex_client / queries when the files live one
# directory up from tests/. Harmless if they're already on sys.path.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


# ---------------------------------------------------------------------------
# Mock Salesforce session
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_sf():
    """A MagicMock that stands in for a simple_salesforce.Salesforce.

    Default behaviour:
      * ``query_all_iter`` returns an empty iterator.
      * ``restful`` returns an empty dict.
      * sObject accessors (e.g. ``sf.Apttus_Config2__ProductConfiguration__c``)
        return MagicMocks whose ``.update()`` returns 204.
    Individual tests override as needed.
    """
    sf = MagicMock(name="Salesforce")
    sf.query_all_iter = MagicMock(return_value=iter([]))
    sf.restful = MagicMock(return_value={})
    return sf


@pytest.fixture
def client(mock_sf):
    from sf_opex_client import SalesforceOpExClient
    return SalesforceOpExClient(mock_sf)


@pytest.fixture
def dry_client(mock_sf):
    from sf_opex_client import SalesforceOpExClient
    return SalesforceOpExClient(mock_sf, dry_run=True)


# ---------------------------------------------------------------------------
# Sample data mirroring what simple_salesforce returns from the real org.
# ``attributes`` keys are included on every record so we test that the
# client strips them.
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_product_config_record():
    return {
        "attributes": {"type": "Apttus_Config2__ProductConfiguration__c",
                       "url": "/services/data/v60.0/sobjects/.../a0Z001"},
        "Id":   "a0Z0000000001",
        "Name": "OpEx Quote Q1-2026",
    }


@pytest.fixture
def sample_bundle_line_records():
    return [
        {
            "attributes": {"type": "Apttus_Config2__LineItem__c"},
            "Id":                                 "a0X000000B001",
            "Name":                               "LI-B-0001",
            "Apttus_Config2__LineType__c":        "Product/Service",
            "Apttus_Config2__LineNumber__c":       1.0,
            "Apttus_Config2__ItemSequence__c":     1.0,
            "Apttus_Config2__AttributeValueId__c": "a0Y000000AV01",
            "Apttus_Config2__PricingStatus__c":    "Pending",
            "Apttus_Config2__ProductId__r": {
                "attributes": {"type": "Product2"},
                "APTS_OpexModelStr__c": "XN-L-Series",
            },
        },
        {
            "attributes": {"type": "Apttus_Config2__LineItem__c"},
            "Id":                                 "a0X000000B002",
            "Name":                               "LI-B-0002",
            "Apttus_Config2__LineType__c":        "Product/Service",
            "Apttus_Config2__LineNumber__c":       2.0,
            "Apttus_Config2__ItemSequence__c":     1.0,
            "Apttus_Config2__AttributeValueId__c":  None,
            "Apttus_Config2__PricingStatus__c":    "Pending",
            "Apttus_Config2__ProductId__r":        None,  # no product relationship
        },
    ]


@pytest.fixture
def sample_option_line_records():
    return [
        {
            "attributes": {"type": "Apttus_Config2__LineItem__c"},
            "Id":                                  "a0X000000O001",
            "Name":                                "LI-O-0001",
            "Apttus_Config2__LineType__c":         "Option",
            "Apttus_Config2__LineNumber__c":        1.0,
            "Apttus_Config2__ItemSequence__c":      1.0,
            "Apttus_Config2__Quantity__c":          3.0,
            "Apttus_Config2__PricingStatus__c":     "Pending",
            "Apttus_Config2__OptionId__r": {
                "attributes": {"type": "Product2"},
                "Name": "XN-1000 Reagent Pack",
            },
            "Apttus_Config2__ProductId__r": {
                "attributes": {"type": "Product2"},
                "Apttus_Config2__ProductType__c": "Reagent",
            },
        },
        {
            "attributes": {"type": "Apttus_Config2__LineItem__c"},
            "Id":                                  "a0X000000O002",
            "Name":                                "LI-O-0002",
            "Apttus_Config2__LineType__c":         "Option",
            "Apttus_Config2__LineNumber__c":        2.0,
            "Apttus_Config2__ItemSequence__c":      1.0,
            "Apttus_Config2__Quantity__c":          5.0,
            "Apttus_Config2__PricingStatus__c":     "Pending",
            "Apttus_Config2__OptionId__r": {
                "attributes": {"type": "Product2"},
                "Name": "XN-1000 Calibrator",
            },
            "Apttus_Config2__ProductId__r": {
                "attributes": {"type": "Product2"},
                "Apttus_Config2__ProductType__c": "Calibrator",
            },
        },
    ]


@pytest.fixture
def sample_opex_data(sample_product_config_record,
                     sample_bundle_line_records,
                     sample_option_line_records):
    """Pre-built OpExData with flattened records, as if load_all had run."""
    from sf_opex_client import OpExData, SalesforceOpExClient
    data = OpExData(config_id=sample_product_config_record["Id"])
    # Exercise the real flatten path so fixtures match runtime shape.
    c = SalesforceOpExClient(MagicMock())
    data.product_configuration = c._flatten_relationships(
        [sample_product_config_record])[0]
    data.bundle_lines           = c._flatten_relationships(sample_bundle_line_records)
    data.option_lines           = c._flatten_relationships(sample_option_line_records)
    data.pricing_option_lines   = c.derive_pricing_option_lines(data.option_lines)
    return data
