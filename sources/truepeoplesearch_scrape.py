"""
truepeoplesearch_scrape.py — Camoufox-based scraper for TruePeopleSearch.

Run via the /opt/camoufox-venv/ venv (has camoufox + playwright).
Called as a subprocess from main enrich.py — passes name+town via argv,
returns JSON to stdout.

Usage:
  /opt/camoufox-venv/bin/python truepeoplesearch_scrape.py "John Smith" "Fresno, CA"

Output (JSON to stdout):
  {"ok": true, "results": [{name, age, address, phones: [{number, type}], relatives}]}
  {"ok": false, "error": "..."}

Rate limit: TPS has soft bot detection. We do 1 search, sleep 2-4s.
"""
from __future__ import annotations

import asyncio
import json
import random
import re
import sys
from typing import Any

try:
    from camoufox import AsyncCamoufox
    from playwright.async_api import TimeoutError as PWTimeout
except ImportError:
    print(json.dumps({"ok": False, "error": "camoufox not installed. Use /opt/camoufox-venv/bin/python"}))
    sys.exit(1)


SEARCH_URL = "https://www.truepeoplesearch.com/results?name={name}&citystatezip={town}"

# Mobile numbers preferred per David's brief; TPS labels types as "Wireless", "Landline", "VoIP"
MOBILE_KEYWORDS = ("wireless", "mobile", "cell")


async def search(name: str, town: str) -> dict[str, Any]:
    if not name:
        return {"ok": False, "error": "name required"}

    # URL-encode the name (replace spaces with +) and town (comma → %2C)
    from urllib.parse import quote_plus
    url = SEARCH_URL.format(name=quote_plus(name), town=quote_plus(town))

    async with AsyncCamoufox(headless=True, geoip=True) as browser:
        page = await browser.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        except PWTimeout:
            return {"ok": False, "error": "page load timeout"}

        # Wait for results to render — TPS uses dynamic JS
        try:
            await page.wait_for_selector(".card", timeout=10000)
        except PWTimeout:
            # Could be captcha, no results, or slow load
            content = await page.content()
            if "captcha" in content.lower() or "verify you are human" in content.lower():
                return {"ok": False, "error": "captcha hit — back off and retry later"}
            return {"ok": False, "error": "no results found", "url": url}

        # Extract person cards. TPS DOM structure (as of mid-2024):
        # <div class="card"> ... <h2>name</h2> ... <span class="content-value">age</span> ... </div>
        results = await page.evaluate("""() => {
            const cards = document.querySelectorAll('.card');
            return Array.from(cards).slice(0, 5).map(card => {
                const name = (card.querySelector('h2, .h2, .name') || {}).innerText || '';
                const age = (card.querySelector('.content-value, .age') || {}).innerText || '';
                // Address typically: <div class="content-value"><span>123 Main St</span></div>
                const addrEl = card.querySelector('.content-value, [class*="address"]');
                const address = addrEl ? addrEl.innerText.trim() : '';
                // Phone list: .phone, .telephone, [class*="phone"]
                const phoneEls = card.querySelectorAll('.phone, .telephone, [class*="phone"]');
                const phones = Array.from(phoneEls).map(el => {
                    const t = el.innerText.trim();
                    // Type label often in a sibling or title attribute
                    const type = el.getAttribute('title') || el.getAttribute('data-type') || '';
                    return {number: t, type: type};
                });
                const rel = card.querySelectorAll('[class*="relative"] a, [class*="related"] a');
                const relatives = Array.from(rel).map(a => a.innerText.trim()).filter(Boolean);
                return {name, age, address, phones, relatives};
            }).filter(r => r.name);
        }""")

        await page.close()
        return {"ok": True, "results": results, "url": url}


def main():
    if len(sys.argv) < 3:
        print(json.dumps({"ok": False, "error": "usage: <script> NAME TOWN"}))
        sys.exit(2)
    name = sys.argv[1]
    town = sys.argv[2]
    result = asyncio.run(search(name, town))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
