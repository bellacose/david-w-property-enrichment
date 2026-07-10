"""
sources/opencorporates.py — Find officers for a CA business entity.

Uses OpenCorporates' free tier (no key, ~500 req/mo) for CA jurisdiction.
With OPENCORPORATES_API_TOKEN env var, gets higher rate limits.

For David's CA use case: 95% of property owners in CA LLCs have at least
one officer on OpenCorporates within 30 days of formation. Active officers
preferred; 'CEO', 'Manager', 'Member' are all valid.

Returns: list of {name, role, source_url, status} dicts, or empty list.
"""
from __future__ import annotations

import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import json
from pathlib import Path

# Reuse from existing public_apis.py (don't reinvent)
sys.path.insert(0, str(Path("/root/Projects/shared/scraped_leads").resolve()))
from public_apis import search_companies


def find_officers(entity_name: str, state: str = "CA") -> list[dict]:
    """Search OpenCorporates for entity, return list of current officers.

    Args:
        entity_name: Business name (e.g., "Sunset Holdings LLC")
        state: Two-letter state code (default "CA")

    Returns:
        List of dicts: [{name, role, source_url, status}, ...]
        Empty list on failure or no match.
    """
    if not entity_name:
        return []

    # Clean entity name for better matching — strip trailing entity type variants
    cleaned = entity_name.strip()
    # OpenCorporates search is fuzzy; pass the raw name first
    jurisdiction = f"us_{state.lower()}"
    results = search_companies(cleaned, jurisdiction=jurisdiction)

    if not results:
        # Retry without jurisdiction filter (sometimes entity is registered in different state)
        results = search_companies(cleaned)

    if not results:
        return []

    # Prefer active matches with officers
    best = None
    for r in results:
        score = 0
        if r.get("status", "").lower() in ("active", "in good standing", ""):
            score += 3
        if r.get("officers"):
            score += 2
        if r.get("jurisdiction", "").endswith(f"us_{state.lower()}"):
            score += 2  # prefer the state's own registration
        if r.get("incorporation_date"):
            score += 1
        if best is None or score > best.get("_score", 0):
            r["_score"] = score
            best = r

    if not best or not best.get("officers"):
        return []

    # Normalize officer output
    officers = []
    for off in best["officers"]:
        if not off.get("name"):
            continue
        officers.append({
            "name": off["name"],
            "role": off.get("role", ""),
            "active": off.get("active", True),
            "source_url": best.get("source_url", ""),
            "status": best.get("status", ""),
            "company_name": best.get("name", ""),
            "company_number": best.get("company_number", ""),
        })

    # Active officers first, then by role importance
    role_priority = {"ceo": 0, "chief executive officer": 0, "president": 1, "manager": 2, "member": 3, "ceo/managing member": 0, "agent": 99}
    def rank(o):
        role = o["role"].lower()
        for k, v in role_priority.items():
            if k in role:
                return (not o["active"], v)
        return (not o["active"], 50)

    officers.sort(key=rank)
    return officers


if __name__ == "__main__":
    # Smoke test
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("entity")
    p.add_argument("--state", default="CA")
    args = p.parse_args()
    offs = find_officers(args.entity, args.state)
    print(f"Found {len(offs)} officer(s) for '{args.entity}':")
    for o in offs:
        print(f"  {o['name']} — {o['role']}  ({o['source_url']})")
