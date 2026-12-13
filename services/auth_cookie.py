"""
Shared cookie utilities for authentication (Prompt 1).
Single source of truth for session cookie name and attributes.
"""

from __future__ import annotations

from config import COOKIE_SECURE


def session_cookie_name() -> str:
    """Cookie name: __Host-fw_session when Secure, fw_session when not."""
    return "__Host-fw_session" if COOKIE_SECURE else "fw_session"


def session_cookie_attrs() -> dict:
    """Common cookie attributes for session cookie."""
    return {
        "httponly": True,
        "secure": COOKIE_SECURE,
        "samesite": "strict",
        "path": "/",
    }


def delete_session_cookie_attrs() -> dict:
    """Cookie attributes for deleting the session cookie."""
    return {
        "path": "/",
        "secure": COOKIE_SECURE,
        "httponly": True,
        "samesite": "strict",
    }
