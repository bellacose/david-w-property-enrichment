"""
sheet.py — Google Sheets I/O for the David W property-owner enrichment project.

Reads a spreadsheet where each row is a property:
  Column A: Property address (e.g. "123 Main St, Fresno, CA 93720")
  Column B: Entity / owner name on the deed (e.g. "Sunset Holdings LLC")
  Column C: (optional) Officer name if client already has it
  Column D: (output) Officer name (hyperlinked to LinkedIn or public source URL)
  Column E: (output) Officer email
  Column F: (output) Officer phone
  Column G: (output) Confidence level (HIGH / MEDIUM / LOW / MISS)
  Column H: (output) Sources used (comma-separated, e.g. "opencorporates,hunter,tps")
  Column I: (output) Notes (e.g. "manual BV review suggested")
  Column J: (output) Last run timestamp (ISO 8601)

Configurable: pass column letters or 1-indexed numbers as overrides.

Auth: service account JSON (preferred for client deliverable) OR OAuth user creds
for prototyping. Set GOOGLE_SERVICE_ACCOUNT_JSON in .env, or use --oauth flag
to fall back to the OAuth flow in ~/.hermes/google_token.json.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import gspread
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials
from google.oauth2.credentials import Credentials as UserCredentials
from google.auth.transport.requests import Request

load_dotenv()

# Default column layout for David's sheet. Override with env vars if his layout differs.
COL_ADDRESS = os.environ.get("COL_ADDRESS", "A")
COL_ENTITY = os.environ.get("COL_ENTITY", "B")
COL_OFFICER_IN = os.environ.get("COL_OFFICER_IN", "C")
COL_OFFICER_OUT = os.environ.get("COL_OFFICER_OUT", "D")
COL_EMAIL = os.environ.get("COL_EMAIL", "E")
COL_PHONE = os.environ.get("COL_PHONE", "F")
COL_CONFIDENCE = os.environ.get("COL_CONFIDENCE", "G")
COL_SOURCES = os.environ.get("COL_SOURCES", "H")
COL_NOTES = os.environ.get("COL_NOTES", "I")
COL_RUN_AT = os.environ.get("COL_RUN_AT", "J")

HEADER_ROW = 1

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]


@dataclass
class Row:
    """One row from the input sheet, with the row number for write-back."""
    row_num: int
    address: str = ""
    entity: str = ""
    officer_in: str = ""  # pre-filled by client
    officer_out: str = ""  # we'll fill this
    officer_url: str = ""  # for hyperlinking
    email: str = ""
    phone: str = ""
    confidence: str = ""
    sources: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    last_run: str = ""

    def to_writeback(self) -> dict[str, str]:
        """Returns dict of column_letter -> value to write."""
        return {
            COL_OFFICER_OUT: _hyperlink(self.officer_out, self.officer_url) if self.officer_url else self.officer_out,
            COL_EMAIL: self.email,
            COL_PHONE: self.phone,
            COL_CONFIDENCE: self.confidence,
            COL_SOURCES: ",".join(self.sources),
            COL_NOTES: "; ".join(self.notes),
            COL_RUN_AT: self.last_run,
        }


def _hyperlink(text: str, url: str) -> str:
    """gspread uses =HYPERLINK() formula syntax for clickable links."""
    if not text or not url:
        return text or ""
    # Escape any quotes in the link/text
    safe_text = text.replace('"', '""')
    safe_url = url.replace('"', '""')
    return f'=HYPERLINK("{safe_url}","{safe_text}")'


def _open_sheet(sheet_id: str, tab: str, oauth: bool = False):
    """Returns a gspread Worksheet object."""
    if oauth:
        # OAuth path — uses the same token as google-workspace skill
        token_path = Path.home() / ".hermes" / "google_token.json"
        if not token_path.exists():
            raise RuntimeError(
                f"OAuth token not found at {token_path}. "
                f"Run `python ~/.hermes/skills/productivity/google-workspace/scripts/setup.py --check` "
                f"to set up, or use GOOGLE_SERVICE_ACCOUNT_JSON in .env."
            )
        creds = UserCredentials.from_authorized_user_file(str(token_path), SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
    else:
        sa_path = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        if not sa_path or not Path(sa_path).exists():
            raise RuntimeError(
                f"Service account JSON not found at '{sa_path}'. "
                f"Set GOOGLE_SERVICE_ACCOUNT_JSON in .env, or pass --oauth for prototype mode."
            )
        creds = Credentials.from_service_account_file(sa_path, scopes=SCOPES)

    gc = gspread.authorize(creds)
    sh = gc.open_by_key(sheet_id)
    return sh.worksheet(tab)


def read_rows(sheet_id: str, tab: str, oauth: bool = False) -> list[Row]:
    """Reads all data rows (skipping header) and returns Row objects."""
    ws = _open_sheet(sheet_id, tab, oauth=oauth)
    all_values = ws.get_all_values()
    if not all_values:
        return []

    rows = []
    for i, vals in enumerate(all_values[HEADER_ROW:], start=HEADER_ROW + 1):
        # Pad with empty strings to avoid index errors
        vals = vals + [""] * (10 - len(vals))
        rows.append(Row(
            row_num=i,
            address=vals[0].strip(),
            entity=vals[1].strip(),
            officer_in=vals[2].strip(),
        ))
    return rows


def writeback_row(ws, row: Row):
    """Writes a single Row's outputs to the sheet. Uses batch update for atomicity."""
    updates = row.to_writeback()
    cells = []
    for col_letter, value in updates.items():
        cells.append((f"{col_letter}{row.row_num}", value))
    if cells:
        ws.update_cells([gspread.Cell.from_address(c, v) for c, v in cells])


def writeback_rows(sheet_id: str, tab: str, rows: list[Row], oauth: bool = False):
    """Writes back all rows in a single batched call (much faster than row-by-row)."""
    if not rows:
        return
    ws = _open_sheet(sheet_id, tab, oauth=oauth)
    body = []
    for row in rows:
        updates = row.to_writeback()
        # Order matters: must match the order we'll send cells
        ordered_cols = [COL_OFFICER_OUT, COL_EMAIL, COL_PHONE, COL_CONFIDENCE, COL_SOURCES, COL_NOTES, COL_RUN_AT]
        for col in ordered_cols:
            body.append(gspread.Cell(row.row_num, _col_to_index(col), updates.get(col, "")))
    ws.update_cells(body)


def _col_to_index(col_letter: str) -> int:
    """A=1, B=2, ... Z=26, AA=27, etc."""
    result = 0
    for c in col_letter.upper():
        result = result * 26 + (ord(c) - ord('A') + 1)
    return result


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    # CLI smoke test: read and print rows
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--sheet-id", required=True)
    p.add_argument("--tab", default="Sheet1")
    p.add_argument("--oauth", action="store_true")
    args = p.parse_args()
    rows = read_rows(args.sheet_id, args.tab, oauth=args.oauth)
    print(f"Read {len(rows)} rows from {args.tab}")
    for r in rows[:5]:
        print(f"  Row {r.row_num}: addr={r.address!r} entity={r.entity!r} officer={r.officer_in!r}")
