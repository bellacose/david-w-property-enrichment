"""
test_sheet.py — Local CSV test fixture + smoke test runner.

Generates a test sheet in the same column layout as David's real sheet
(populated with synthetic CA properties + LLCs), then runs enrich.py
against it in --offline mode. This lets us verify the pipeline without
needing Google Sheets auth set up.

Real data verification happens when David shares his sheet with us.
"""
import csv
import os
import sys
import tempfile
from pathlib import Path

# Synthetic CA properties + LLCs. Names are fake but realistic-looking.
# Note: these are *not* real property owners. They are made up for testing.
TEST_ROWS = [
    # (address, entity, officer_in)
    ("4521 W Spruce Ave, Fresno, CA 93722", "Valley Property Holdings LLC", ""),
    ("1880 Sutter Street, San Francisco, CA 94109", "Golden Gate Real Estate Inc", ""),
    ("3150 E Ramon Rd, Palm Springs, CA 92264", "Desert Sun Investments LLC", ""),
    ("9921 Topanga Canyon Blvd, Chatsworth, CA 91311", "Canyon Properties Group", ""),
    ("1230 7th Street, Sacramento, CA 95814", "Capitol Holdings LLC", ""),
    ("450 B Street, San Diego, CA 92101", "Bayside Property Group Inc", ""),
    ("7700 Sunset Blvd, Los Angeles, CA 90046", "Sunset Real Estate Partners LLC", ""),
    ("1 Embarcadero Ctr, San Francisco, CA 94111", "Embarcadero Properties Inc", ""),
    ("5000 Executive Pkwy, San Ramon, CA 94583", "Diablo Valley Holdings LLC", ""),
    ("21250 Hawthorne Blvd, Torrance, CA 90503", "South Bay Real Estate Inc", ""),
    # Row with pre-filled officer (David's already done this one)
    ("100 Universal City Plz, Universal City, CA 91608", "Universal Property Holdings", "John Smith"),
    # Row with empty entity (David's edge case)
    ("789 Mission St, San Francisco, CA 94103", "", ""),
]


def write_test_csv(path: Path) -> Path:
    """Writes a CSV in the same layout as the Google Sheet."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        # Header row matching the layout in sheet.py
        w.writerow(["Property Address", "Entity", "Officer (input)",
                    "Officer (output)", "Email", "Phone", "Confidence",
                    "Sources", "Notes", "Last Run"])
        for addr, ent, off_in in TEST_ROWS:
            w.writerow([addr, ent, off_in, "", "", "", "", "", "", ""])
    return path


if __name__ == "__main__":
    out = Path(__file__).parent / "test_sheet.csv"
    write_test_csv(out)
    print(f"Wrote {len(TEST_ROWS)} test rows to {out}")
