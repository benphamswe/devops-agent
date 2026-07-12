"""
Enrich parsed findings with CWE details, OWASP Top 10 2021 category, and CVSS score.
Adapted from tienbui/ChatSystem for dict-based findings (no Pydantic FindingCreate).
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# OWASP Top 10 2021 — CWE → category mapping
# ---------------------------------------------------------------------------

_OWASP_2021: dict[int, str] = {
    # A01 – Broken Access Control
    22: "A01:2021 - Broken Access Control",
    23: "A01:2021 - Broken Access Control",
    284: "A01:2021 - Broken Access Control",
    285: "A01:2021 - Broken Access Control",
    352: "A01:2021 - Broken Access Control",
    601: "A01:2021 - Broken Access Control",
    639: "A01:2021 - Broken Access Control",
    862: "A01:2021 - Broken Access Control",
    863: "A01:2021 - Broken Access Control",
    # A02 – Cryptographic Failures
    310: "A02:2021 - Cryptographic Failures",
    319: "A02:2021 - Cryptographic Failures",
    326: "A02:2021 - Cryptographic Failures",
    327: "A02:2021 - Cryptographic Failures",
    328: "A02:2021 - Cryptographic Failures",
    330: "A02:2021 - Cryptographic Failures",
    338: "A02:2021 - Cryptographic Failures",
    916: "A02:2021 - Cryptographic Failures",
    # A03 – Injection
    20: "A03:2021 - Injection",
    77: "A03:2021 - Injection",
    78: "A03:2021 - Injection",
    79: "A03:2021 - Injection",
    89: "A03:2021 - Injection",
    90: "A03:2021 - Injection",
    94: "A03:2021 - Injection",
    95: "A03:2021 - Injection",
    643: "A03:2021 - Injection",
    917: "A03:2021 - Injection",
    # A04 – Insecure Design
    209: "A04:2021 - Insecure Design",
    256: "A04:2021 - Insecure Design",
    501: "A04:2021 - Insecure Design",
    522: "A04:2021 - Insecure Design",
    # A05 – Security Misconfiguration
    16: "A05:2021 - Security Misconfiguration",
    611: "A05:2021 - Security Misconfiguration",
    614: "A05:2021 - Security Misconfiguration",
    942: "A05:2021 - Security Misconfiguration",
    # A06 – Vulnerable and Outdated Components
    1104: "A06:2021 - Vulnerable and Outdated Components",
    # A07 – Identification and Authentication Failures
    259: "A07:2021 - Identification and Authentication Failures",
    287: "A07:2021 - Identification and Authentication Failures",
    295: "A07:2021 - Identification and Authentication Failures",
    306: "A07:2021 - Identification and Authentication Failures",
    307: "A07:2021 - Identification and Authentication Failures",
    521: "A07:2021 - Identification and Authentication Failures",
    613: "A07:2021 - Identification and Authentication Failures",
    798: "A07:2021 - Identification and Authentication Failures",
    # A08 – Software and Data Integrity Failures
    345: "A08:2021 - Software and Data Integrity Failures",
    426: "A08:2021 - Software and Data Integrity Failures",
    494: "A08:2021 - Software and Data Integrity Failures",
    502: "A08:2021 - Software and Data Integrity Failures",
    # A09 – Security Logging and Monitoring Failures
    117: "A09:2021 - Security Logging and Monitoring Failures",
    223: "A09:2021 - Security Logging and Monitoring Failures",
    532: "A09:2021 - Security Logging and Monitoring Failures",
    778: "A09:2021 - Security Logging and Monitoring Failures",
    # A10 – Server-Side Request Forgery
    918: "A10:2021 - Server-Side Request Forgery (SSRF)",
}

_SEVERITY_TO_CVSS: dict[str, float] = {
    "critical": 9.5,
    "high": 7.5,
    "medium": 5.0,
    "low": 2.0,
    "info": 0.0,
}

# Lazy-loaded CWE database — only imported if cwe2 is installed
_CWE_DB = None


def _get_cwe_db():
    global _CWE_DB
    if _CWE_DB is None:
        try:
            from cwe2.database import Database
            _CWE_DB = Database()
        except ImportError:
            logger.debug("cwe2 not installed — CWE name lookup disabled")
            _CWE_DB = False  # sentinel: tried but unavailable
    return _CWE_DB if _CWE_DB is not False else None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def enrich(raw: dict) -> dict:
    """Add/fill cvss_score and owasp_category in a raw finding dict in-place.
    Returns the same dict (mutated).
    """
    cwe_num = _parse_cwe_number(raw.get("cwe_id"))

    # CVSS: keep existing if already set by parser, else infer from severity
    if raw.get("cvss_score") is None:
        raw["cvss_score"] = _SEVERITY_TO_CVSS.get((raw.get("severity") or "").lower())

    # OWASP category
    if raw.get("owasp_category") is None and cwe_num is not None:
        raw["owasp_category"] = _OWASP_2021.get(cwe_num)

    # CWE name — stored inside message or via cwe2 lib (best-effort)
    if cwe_num is not None:
        db = _get_cwe_db()
        if db is not None:
            try:
                weakness = db.get(cwe_num)
                if weakness and raw.get("cwe_name") is None:
                    raw["cwe_name"] = weakness.name
            except Exception:
                pass

    return raw


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_cwe_number(cwe_id: str | None) -> int | None:
    if not cwe_id:
        return None
    part = cwe_id.upper().replace("CWE-", "").strip()
    return int(part) if part.isdigit() else None
