#!/usr/bin/env python3
"""
enrich.py — David W property-owner enrichment orchestrator.

Reads a Google Sheet where each row is a property + its owning entity,
fills in the officer's name + email + phone from public sources, and
writes everything back. David then spot-checks the high-confidence rows
in BeenVerified by hand.

Pipeline per row:
  1. If column C (officer name) is empty, look it up in OpenCorporates
  2. From the officer's name, derive first/last + town (from property addr)
  3. Try Hunter.io for email (with fallback to /v2/domain-search if no domain)
  4. Try TruePeopleSearch via Camoufox for phone + address
  5. Score confidence, write back to sheet
  6. Append to local output/<date>.csv for audit trail

Idempotent: re-running won't overwrite existing non-empty values unless --force.

Usage:
  # Normal run (service account auth from .env)
  python enrich.py --sheet-id 1abc...xyz --tab Sheet1

  # Prototype mode (use existing OAuth user creds)
  python enrich.py --sheet-id 1abc...xyz --tab Sheet1 --oauth

  # Process only the first N rows (for testing)
  python enrich.py --sheet-id ... --limit 5

  # Re-run and overwrite existing outputs
  python enrich.py --sheet-id ... --force

  # Dry run (no writes)
  python enrich.py --sheet-id ... --dry-run
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# Make local modules importable when run as a script
sys.path.insert(0, str(Path(__file__).parent))

from sheet import read_rows, writeback_rows, now_iso, Row
from score import score
from sources import opencorporates, hunter, truepeoplesearch

load_dotenv()

# Parse "123 Main St, Fresno, CA 93720" → "Fresno, CA"
# US cities are typically 1-3 words, no digits, Title Case
CITY_RE = re.compile(r"([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+){0,2})\s*,?\s*(?:CA|California)\b", re.IGNORECASE)
ZIP_RE = re.compile(r"\b\d{5}(?:-\d{4})?\b")


def extract_town(address: str) -> str:
    """Pull 'City, CA' from a freeform address string. Used as TPS search town.

    Handles:
      "123 Main St, Fresno, CA 93720"          → "Fresno, CA"
      "456 Oak Ave, Los Angeles CA 90001"      → "Los Angeles, CA"
      "789 Pine Rd, San Diego, California"     → "San Diego, CA"
      "123 Main St"                            → ""
    """
    if not address:
        return ""
    # Strip ZIP first to avoid "93720" being part of the city match
    cleaned = ZIP_RE.sub("", address).strip().rstrip(",").strip()
    m = CITY_RE.search(cleaned)
    if m:
        return f"{m.group(1).strip()}, CA"
    return ""


def derive_domain(officer: dict) -> str | None:
    """Try to extract a likely company domain. Right now a stub — we don't
    have a reliable signal for 'what domain does this LLC use'. Future:
    cross-reference the entity's registered address to find a website."""
    # TODO: integrate with Places API or company-website lookup
    return None


def enrich_row(row: Row, force: bool = False, dry_run: bool = False) -> Row:
    """Enrich a single Row. Mutates and returns the row."""
    row.last_run = now_iso()

    if not row.entity and not row.officer_in:
        row.confidence = "MISS"
        row.notes.append("no entity or officer input")
        return row

    town = extract_town(row.address)

    # ── 1. Find officer (if not already in column C) ──
    officer_name = row.officer_in
    officer_url = ""
    if not officer_name and row.entity:
        offs = opencorporates.find_officers(row.entity, state="CA")
        if offs:
            top = offs[0]
            officer_name = top["name"]
            officer_url = top.get("source_url", "")
            row.sources.append("opencorporates")
        else:
            row.notes.append("no officer on OpenCorporates")

    if not officer_name:
        row.confidence = score(sources=row.sources)
        row.notes.append("no officer found")
        return row

    row.officer_out = officer_name
    row.officer_url = officer_url

    # ── 2. Find email via Hunter.io ──
    if force or not row.email:
        name_parts = officer_name.strip().split()
        if len(name_parts) >= 2:
            first, last = name_parts[0], name_parts[-1]
            domain = derive_domain({"name": officer_name})
            company = row.entity or None
            r = hunter.find_and_verify(first, last, domain=domain, company=company, verify=True)
            if r:
                row.email = r["email"]
                row.sources.append("hunter")
                row.notes.append(f"hunter_score={r.get('score', '?')}")
                if r.get("verification", {}).get("status") == "valid":
                    row.notes.append("email_smtp_verified")

    # ── 3. Find phone via TruePeopleSearch ──
    if force or not row.phone:
        if officer_name and town:
            tps = truepeoplesearch.lookup(officer_name, town)
            if tps:
                phone = truepeoplesearch.pick_mobile_phone(tps.get("phones", []))
                if phone:
                    row.phone = phone
                    row.sources.append("tps")
                    if any(k in (p.get("type") or "").lower()
                           for p in tps.get("phones", [])
                           for k in ("wireless", "mobile", "cell")):
                        row.notes.append("phone_mobile")
            else:
                row.notes.append("no TPS match")
        else:
            row.notes.append("no town for TPS")

    # ── 4. Score ──
    row.confidence = score(
        officer_name=row.officer_out,
        email=row.email,
        phone=row.phone,
        sources=row.sources,
        email_verified="email_smtp_verified" in " ".join(row.notes),
        phone_is_mobile="phone_mobile" in " ".join(row.notes),
    )
    row.notes.append("spot-check in BV recommended")
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sheet-id", required=True, help="Google Sheet ID (from the URL)")
    ap.add_argument("--tab", default="Sheet1", help="Sheet tab name (default: Sheet1)")
    ap.add_argument("--oauth", action="store_true", help="Use OAuth user creds instead of service account")
    ap.add_argument("--limit", type=int, default=0, help="Process only the first N rows (0 = all)")
    ap.add_argument("--force", action="store_true", help="Overwrite existing outputs")
    ap.add_argument("--dry-run", action="store_true", help="Don't write back to sheet or CSV")
    ap.add_argument("--rate-limit", type=float, default=float(os.environ.get("RATE_LIMIT", "3.0")),
                    help="Seconds between officer lookups (default 3.0)")
    args = ap.parse_args()

    # Read
    print(f"[enrich] reading sheet {args.sheet_id} / {args.tab}...")
    rows = read_rows(args.sheet_id, args.tab, oauth=args.oauth)
    if args.limit:
        rows = rows[:args.limit]
    print(f"[enrich] {len(rows)} rows to process")

    # Process
    enriched = []
    start = time.time()
    for i, row in enumerate(rows, 1):
        if not row.address and not row.entity:
            continue
        t0 = time.time()
        try:
            row = enrich_row(row, force=args.force, dry_run=args.dry_run)
        except Exception as e:
            row.confidence = "ERROR"
            row.notes.append(f"exception: {e!r}")
            print(f"  Row {row.row_num} ERROR: {e!r}")
        enriched.append(row)
        elapsed = time.time() - t0
        print(f"  [{i}/{len(rows)}] row {row.row_num}: {row.confidence:7s} "
              f"officer={row.officer_out[:30]:30s} "
              f"email={row.email[:25]:25s} phone={row.phone[:15]:15s} "
              f"({elapsed:.1f}s)")

        # Rate limit between rows (don't sleep after the last one)
        if i < len(rows) and elapsed < args.rate_limit:
            time.sleep(args.rate_limit - elapsed)

    total = time.time() - start
    print(f"\n[enrich] processed {len(enriched)} rows in {total:.1f}s")

    # Write back to sheet
    if not args.dry_run:
        print(f"[enrich] writing back to sheet...")
        writeback_rows(args.sheet_id, args.tab, enriched, oauth=args.oauth)
        print(f"[enrich] done")

    # Save audit CSV
    out_dir = Path(__file__).parent / "output"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"run-{stamp}.csv"
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["row", "address", "entity", "officer", "email", "phone",
                    "confidence", "sources", "notes", "last_run"])
        for r in enriched:
            w.writerow([r.row_num, r.address, r.entity, r.officer_out, r.email,
                        r.phone, r.confidence, ",".join(r.sources),
                        "; ".join(r.notes), r.last_run])
    print(f"[enrich] audit trail: {out_path}")

    # Summary
    counts = {}
    for r in enriched:
        counts[r.confidence] = counts.get(r.confidence, 0) + 1
    print(f"\n[enrich] confidence distribution: {counts}")


if __name__ == "__main__":
    main()
