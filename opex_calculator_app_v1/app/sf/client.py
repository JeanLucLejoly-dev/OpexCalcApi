"""
app/sf/client.py
~~~~~~~~~~~~~~~~

Thin wrapper that constructs an authenticated `simple_salesforce.Salesforce`
instance from .env credentials. Mirrors the working logic in sf_test.py.

Environment variables (loaded from .env at app startup by app/__init__.py):
    SF_USERNAME            sandbox username (e.g. user@sysmex.com.syssfdev)
    SF_PASSWORD            sandbox password
    SF_SECURITY_TOKEN      from sandbox UI -> Reset My Security Token
    SF_DOMAIN              'test' (sandbox) | 'login' (prod)   default: test
"""
import os
from typing import Tuple


class SfAuthError(RuntimeError):
    """Raised when SF authentication or credential validation fails."""


def get_sf():
    """
    Build and return a Salesforce client. Raises SfAuthError on any failure
    (missing creds, invalid creds, simple_salesforce import error).
    """
    try:
        from simple_salesforce import Salesforce
        from simple_salesforce.exceptions import SalesforceAuthenticationFailed
    except ImportError as e:
        raise SfAuthError(
            "simple_salesforce is not installed. "
            "Run: pip install -r requirements.txt"
        ) from e

    username = os.getenv('SF_USERNAME')
    password = os.getenv('SF_PASSWORD')
    token    = os.getenv('SF_SECURITY_TOKEN')
    domain   = os.getenv('SF_DOMAIN', 'test')

    missing = [k for k, v in (
        ('SF_USERNAME',       username),
        ('SF_PASSWORD',       password),
        ('SF_SECURITY_TOKEN', token),
    ) if not v]
    if missing:
        raise SfAuthError(
            f"Salesforce credentials missing in environment: {', '.join(missing)}. "
            "Check that .env exists at the project root and has been loaded."
        )

    try:
        return Salesforce(
            username=username,
            password=password,
            security_token=token,
            domain=domain,
        )
    except SalesforceAuthenticationFailed as e:
        raise SfAuthError(f"Salesforce authentication failed: {e}") from e


def describe_environment() -> Tuple[str, str]:
    """
    Return (username, domain_label) for display in the UI without needing
    a live SF connection. Used by the panel to show "Connected as X".
    """
    return (
        os.getenv('SF_USERNAME', '(not configured)'),
        os.getenv('SF_DOMAIN', 'test'),
    )
