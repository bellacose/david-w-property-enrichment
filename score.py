"""
score.py — Confidence scoring for officer enrichment.

Combines outputs from OpenCorporates, Hunter.io, and TruePeopleSearch into
a single confidence label (HIGH / MEDIUM / LOW / MISS) that David can
filter on in the spreadsheet.

Rules (initial version — refine with real data):
  HIGH:    officer from OpenCorporates + email verified by Hunter + phone found
  MEDIUM:  officer + (email OR phone), OR all three sources agree on officer name
  LOW:     officer from one source only, no contact info
  MISS:    nothing found
"""
from __future__ import annotations


def score(officer_name: str = "", email: str = "", phone: str = "",
          sources: list[str] | None = None,
          email_verified: bool = False,
          phone_is_mobile: bool = False) -> str:
    """Returns confidence label."""
    sources = sources or []
    has_officer = bool(officer_name)
    has_email = bool(email)
    has_phone = bool(phone)

    if not has_officer and not has_email and not has_phone:
        return "MISS"

    if has_officer and has_email and has_phone:
        # Everything found — bumped up if email is SMTP-verified and phone is mobile
        if email_verified and phone_is_mobile:
            return "HIGH"
        if email_verified or phone_is_mobile:
            return "HIGH"
        return "MEDIUM"

    if has_officer and (has_email or has_phone):
        return "MEDIUM"

    if has_officer and len(sources) >= 2:
        return "MEDIUM"

    if has_officer:
        return "LOW"

    # No officer but some contact info
    if has_email and has_phone:
        return "LOW"

    return "LOW"


def should_suggest_bv_check(confidence: str, sources: list[str] | None = None) -> bool:
    """David's brief: even high-confidence rows should get a BV spot-check.
    We mark this in the notes column."""
    return True  # always suggest — that's the whole point of the workflow


if __name__ == "__main__":
    # Smoke tests
    cases = [
        ("John Smith", "j@x.com", "555-1234", ["opencorporates", "hunter", "tps"], True, True),
        ("John Smith", "j@x.com", "555-1234", ["opencorporates"], False, False),
        ("John Smith", "", "", ["opencorporates"], False, False),
        ("John Smith", "j@x.com", "", ["opencorporates", "hunter"], True, False),
        ("", "", "", [], False, False),
    ]
    for c in cases:
        print(f"{c} → {score(*c)}")
