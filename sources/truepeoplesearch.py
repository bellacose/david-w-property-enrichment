"""
sources/truepeoplesearch.py — Python wrapper that calls the Camoufox scraper.

For each (name, town) pair, runs the scraper as a subprocess and parses
the JSON output. Picks the best match: prefer the one whose name matches
exactly, then the one with the most recent address, then the first.

Returns: dict with {name, age, address, phones, relatives} or None.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

CAMOUFOX_PYTHON = os.environ.get("CAMOUFOX_PYTHON", "/opt/camoufox-venv/bin/python")
SCRAPER = Path(__file__).parent / "truepeoplesearch_scrape.py"


def _parse_name(full_name: str) -> tuple[str, str]:
    """'John Quincy Smith' → ('John', 'Smith'). Drops middle names."""
    parts = full_name.strip().split()
    if len(parts) < 2:
        return (parts[0] if parts else "", "")
    return (parts[0], parts[-1])


def lookup(name: str, town: str, timeout: int = 45) -> Optional[dict]:
    """Search TruePeopleSearch for an officer.

    Args:
        name: Officer's full name (e.g. "John Smith")
        town: City, ST format (e.g. "Fresno, CA") — David pulls this from the
              registered address on the SoI / OpenCorporates.
        timeout: Max seconds to wait for the scraper.

    Returns: dict with phones[] + address + age, or None on failure.
    """
    if not name or not town:
        return None
    if not SCRAPER.exists():
        print(f"[tps] scraper not found at {SCRAPER}", file=sys.stderr)
        return None

    try:
        proc = subprocess.run(
            [CAMOUFOX_PYTHON, str(SCRAPER), name, town],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        print(f"[tps] timeout for {name} in {town}", file=sys.stderr)
        return None
    except FileNotFoundError:
        print(f"[tps] python not found: {CAMOUFOX_PYTHON}", file=sys.stderr)
        return None

    if proc.returncode != 0:
        print(f"[tps] scraper error: {proc.stderr[:200]}", file=sys.stderr)
        return None

    try:
        data = json.loads(proc.stdout.strip().split("\n")[-1])
    except (json.JSONDecodeError, IndexError):
        return None

    if not data.get("ok"):
        print(f"[tps] scraper said: {data.get('error', '?')}", file=sys.stderr)
        return None

    results = data.get("results", [])
    if not results:
        return None

    # Pick best match: exact name match first, then first result
    first, last = _parse_name(name)
    target_norm = f"{first} {last}".lower()

    def name_score(r):
        n = r.get("name", "").lower()
        if n == target_norm:
            return 100
        if n.startswith(target_norm):
            return 50
        if target_norm in n:
            return 25
        return 0

    results.sort(key=lambda r: name_score(r), reverse=True)
    return results[0]


def pick_mobile_phone(phones: list[dict]) -> Optional[str]:
    """From TPS phone list, prefer the mobile number (David's brief: 'Mobile numbers')."""
    if not phones:
        return None
    # First pass: explicit mobile
    for p in phones:
        t = (p.get("type") or "").lower()
        if any(k in t for k in MOBILE_KEYWORDS):
            return p.get("number")
    # Fallback: first phone
    return phones[0].get("number") if phones else None


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("town")
    args = ap.parse_args()
    r = lookup(args.name, args.town)
    print(json.dumps(r, indent=2))
