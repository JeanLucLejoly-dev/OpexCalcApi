"""
Salesforce integration for the OpEx Calculator.

Modules:
    client         — Salesforce auth helper (.env-driven)
    loader         — load Proposal/Config/Lines/PAVs from SF, persist to DB
    writeback      — write calc results back to SF, with audit trail
    field_mapping  — map SF data to calculator form fields
    routes         — Flask Blueprint exposing /sf/get-data, /sf/writeback, /sf/revert
"""
