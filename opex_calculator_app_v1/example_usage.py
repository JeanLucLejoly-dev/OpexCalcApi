"""
Runnable examples for the Sysmex OpEx Salesforce client.

Two styles shown:

  1. Plain script (for scheduled jobs, one-offs, CLI smoke tests).
  2. Flask route snippet (drop-in for your existing app).

Prerequisites
-------------
    pip install simple-salesforce

Run the script example:
    python example_usage.py <configuration_id>

Environment variables expected:
    SF_USERNAME, SF_PASSWORD, SF_SECURITY_TOKEN
    SF_DOMAIN  (optional, "login" for prod / "test" for sandbox; default "login")
"""
from __future__ import annotations

import logging
import os
import sys

from simple_salesforce import Salesforce

from sf_opex_client import SalesforceOpExClient, OpExData


def make_sf_session() -> Salesforce:
    return Salesforce(
        username=os.environ["SF_USERNAME"],
        password=os.environ["SF_PASSWORD"],
        security_token=os.environ["SF_SECURITY_TOKEN"],
        domain=os.environ.get("SF_DOMAIN", "login"),
    )


# ---------------------------------------------------------------------------
# 1. CLI example
# ---------------------------------------------------------------------------

def cli_load_and_echo(config_id: str) -> None:
    """Load the whole configuration and print a summary."""
    sf = make_sf_session()
    client = SalesforceOpExClient(sf)

    data = client.load_all(config_id)

    print(f"\nProduct Configuration: {data.product_configuration.get('Name')} "
          f"({data.product_configuration.get('Id')})")
    print("Row counts:")
    for sheet, n in data.summary().items():
        print(f"  {sheet:<28} {n:>6}")

    # Example transformation: force all bundle lines' PricingStatus to "Complete"
    # and option-line Quantities to something meaningful before writing back.
    # (Your Flask UI would set these based on user input.)
    for bl in data.bundle_lines:
        bl["Apttus_Config2__PricingStatus__c"] = "Complete"
    for ol in data.option_lines:
        ol["Apttus_Config2__Quantity__c"] = 1  # placeholder
        ol["Apttus_Config2__PricingStatus__c"] = "Complete"

    # Derived pricing option lines need their Quantity kept in sync
    # (save_all will skip re-PATCHing the same Ids that Option Line SM
    # already handled, but we still update the in-memory objects for
    # consumers that serialise OpExData to JSON).
    data.pricing_option_lines = client.derive_pricing_option_lines(data.option_lines)


def cli_save_demo(config_id: str) -> None:
    """Full round-trip: load, no-op modify, save. Uses dry_run=True
    so nothing actually gets written."""
    sf = make_sf_session()
    client = SalesforceOpExClient(sf, dry_run=True)

    data = client.load_all(config_id)
    result = client.save_all(data, mark_completed=True)
    print("\nSave result (dry_run):")
    for section, payload in result.items():
        print(f"  {section}: {payload}")


# ---------------------------------------------------------------------------
# 2. Flask route snippet (paste into your existing Flask app)
# ---------------------------------------------------------------------------
"""
from flask import Blueprint, current_app, jsonify, request, session
from simple_salesforce import Salesforce
from sf_opex_client import SalesforceOpExClient, OpExData
from dataclasses import asdict

opex_bp = Blueprint("opex", __name__, url_prefix="/opex")


def _get_sf() -> Salesforce:
    # Cache on flask.g if you prefer; shown simple here.
    return Salesforce(
        username=current_app.config["SF_USERNAME"],
        password=current_app.config["SF_PASSWORD"],
        security_token=current_app.config["SF_SECURITY_TOKEN"],
        domain=current_app.config.get("SF_DOMAIN", "login"),
    )


@opex_bp.get("/load/<config_id>")
def load_opex(config_id: str):
    client = SalesforceOpExClient(_get_sf())
    data = client.load_all(config_id)
    return jsonify(asdict(data))


@opex_bp.post("/save/<config_id>")
def save_opex(config_id: str):
    body = request.get_json(force=True)
    data = OpExData(
        config_id              = config_id,
        product_configuration  = body.get("product_configuration", {}),
        bundle_lines           = body.get("bundle_lines", []),
        option_lines           = body.get("option_lines", []),
        option_line_attributes = body.get("option_line_attributes", []),
        product_attribute_values = body.get("product_attribute_values", []),
        pricing_option_lines   = body.get("pricing_option_lines", []),
    )
    client = SalesforceOpExClient(_get_sf())
    return jsonify(client.save_all(data, mark_completed=True))
"""


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if len(sys.argv) < 2:
        print("Usage: python example_usage.py <configuration_id> [--save-demo]")
        sys.exit(1)
    cfg_id = sys.argv[1]
    if "--save-demo" in sys.argv:
        cli_save_demo(cfg_id)
    else:
        cli_load_and_echo(cfg_id)
