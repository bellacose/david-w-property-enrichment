#!/usr/bin/env python3
"""
test_pipeline.py — End-to-end test of the enrich pipeline against synthetic data.

Mocks all three network sources (OpenCorporates, Hunter, TruePeopleSearch) so
we can verify the full logic — entity → officer → email → phone → confidence —
without hitting any real API or scraping sites.

Run with:
  cd ~/Projects/clients/david-w && source .venv/bin/activate
  python tests/test_pipeline.py
"""
import sys
import os
from pathlib import Path
from unittest.mock import patch, MagicMock

# Make parent dir importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from sheet import Row, now_iso
from score import score
from enrich import extract_town, enrich_row

PASS = "\033[92m✓\033[0m"
FAIL = "\033[91m✗\033[0m"
failures = 0


def check(label, got, want):
    global failures
    if got == want:
        print(f"  {PASS} {label}: {got!r}")
    else:
        print(f"  {FAIL} {label}: got {got!r}, want {want!r}")
        failures += 1


# ── Test 1: extract_town ──────────────────────────────────
print("\n=== extract_town ===")
check("Fresno full", extract_town("4521 W Spruce Ave, Fresno, CA 93722"), "Fresno, CA")
check("LA no comma", extract_town("456 Oak Ave, Los Angeles CA 90001"), "Los Angeles, CA")
check("Calif word", extract_town("789 Pine Rd, San Diego, California"), "San Diego, CA")
check("no state", extract_town("123 Main St"), "")
check("empty", extract_town(""), "")

# ── Test 2: score ────────────────────────────────────────
print("\n=== score ===")
check("HIGH all verified", score("J Smith", "j@x.com", "555-1234", ["oc", "h", "tps"], True, True), "HIGH")
check("MEDIUM officer+email only", score("J Smith", "j@x.com", "", ["oc", "h"], True, False), "MEDIUM")
check("LOW officer only", score("J Smith", "", "", ["oc"], False, False), "LOW")
check("MISS nothing", score("", "", "", []), "MISS")

# ── Test 3: enrich_row with mocked sources ────────────────
print("\n=== enrich_row (mocked sources) ===")

# Mock OpenCorporates to return a fake officer
mock_oc = MagicMock()
mock_oc.find_officers.return_value = [
    {"name": "Jane Doe", "role": "Manager", "active": True,
     "source_url": "https://opencorporates.com/companies/us_ca/12345",
     "status": "Active", "company_name": "Sunset Holdings LLC", "company_number": "12345"}
]

# Mock Hunter to return a verified email
mock_hunter = MagicMock()
mock_hunter.find_and_verify.return_value = {
    "email": "jane.doe@sunset.com", "score": 95, "position": "Manager",
    "sources": ["sunset.com"],
    "verification": {"status": "valid", "result": "deliverable"}
}

# Mock TruePeopleSearch to return a phone with mobile marker
mock_tps = MagicMock()
mock_tps.lookup.return_value = {
    "name": "Jane Doe", "age": "45", "address": "123 Main St, Fresno, CA",
    "phones": [{"number": "(559) 555-1234", "type": "Wireless"}],
    "relatives": []
}
mock_tps.pick_mobile_phone.return_value = "(559) 555-1234"

# Apply all three patches
with patch.object(__import__("enrich"), "opencorporates", mock_oc), \
     patch.object(__import__("enrich"), "hunter", mock_hunter), \
     patch.object(__import__("enrich"), "truepeoplesearch", mock_tps):

    # Test 3a: full pipeline
    row = Row(row_num=2, address="4521 W Spruce Ave, Fresno, CA 93722",
              entity="Sunset Holdings LLC", officer_in="")
    enrich_row(row)
    check("officer found", row.officer_out, "Jane Doe")
    check("officer URL", row.officer_url, "https://opencorporates.com/companies/us_ca/12345")
    check("email found", row.email, "jane.doe@sunset.com")
    check("phone found", row.phone, "(559) 555-1234")
    check("confidence HIGH", row.confidence, "HIGH")
    check("sources list", set(row.sources), {"opencorporates", "hunter", "tps"})
    check("smtp verified", "email_smtp_verified" in " ".join(row.notes), True)
    check("phone mobile", "phone_mobile" in " ".join(row.notes), True)
    check("BV suggested", "spot-check in BV recommended" in " ".join(row.notes), True)

    # Test 3b: row with pre-filled officer
    calls_before = mock_oc.find_officers.call_count
    row2 = Row(row_num=3, address="100 Universal City Plz, Universal City, CA 91608",
               entity="Universal Property Holdings", officer_in="John Smith")
    enrich_row(row2)
    check("pre-filled officer kept", row2.officer_out, "John Smith")
    check("OC skipped for pre-filled", mock_oc.find_officers.call_count - calls_before, 0)
    check("pre-filled has email", row2.email, "jane.doe@sunset.com")  # mocked, gets same response
    check("pre-filled has phone", row2.phone, "(559) 555-1234")

    # Test 3c: row with no entity
    row3 = Row(row_num=4, address="789 Mission St, San Francisco, CA 94103",
               entity="", officer_in="")
    enrich_row(row3)
    check("no entity = MISS", row3.confidence, "MISS")

# ── Test 4: row with hunter failure ──────────────────────
print("\n=== enrich_row (hunter fails) ===")
mock_oc2 = MagicMock()
mock_oc2.find_officers.return_value = [
    {"name": "Bob Brown", "role": "CEO", "active": True,
     "source_url": "https://opencorporates.com/companies/us_ca/99999",
     "status": "Active", "company_name": "Acme LLC", "company_number": "99999"}
]
mock_hunter_fail = MagicMock()
mock_hunter_fail.find_and_verify.return_value = None  # no email found
mock_tps2 = MagicMock()
mock_tps2.lookup.return_value = {
    "name": "Bob Brown", "phones": [{"number": "(415) 555-9999", "type": "Wireless"}], "relatives": []
}
mock_tps2.pick_mobile_phone.return_value = "(415) 555-9999"

with patch.object(__import__("enrich"), "opencorporates", mock_oc2), \
     patch.object(__import__("enrich"), "hunter", mock_hunter_fail), \
     patch.object(__import__("enrich"), "truepeoplesearch", mock_tps2):
    row = Row(row_num=5, address="500 4th St, San Francisco, CA 94107",
              entity="Acme LLC", officer_in="")
    enrich_row(row)
    check("officer found", row.officer_out, "Bob Brown")
    check("no email", row.email, "")
    check("phone found", row.phone, "(415) 555-9999")
    check("confidence MEDIUM (officer+phone)", row.confidence, "MEDIUM")

# ── Test 5: row where OpenCorporates returns nothing ──────
print("\n=== enrich_row (no OC match) ===")
mock_oc_empty = MagicMock()
mock_oc_empty.find_officers.return_value = []
with patch.object(__import__("enrich"), "opencorporates", mock_oc_empty):
    row = Row(row_num=6, address="1 Unknown Pl, Fresno, CA 93720",
              entity="Nonexistent Holdings LLC", officer_in="")
    enrich_row(row)
    check("no officer found", row.officer_out, "")
    check("confidence LOW or MISS", row.confidence in ("LOW", "MISS"), True)

# ── Summary ──────────────────────────────────────────────
print(f"\n{'='*50}")
if failures == 0:
    print(f"{PASS} All tests passed")
else:
    print(f"{FAIL} {failures} test(s) failed")
    sys.exit(1)
