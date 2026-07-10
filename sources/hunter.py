"""
sources/hunter.py — Find email + verify it via Hunter.io.

Two endpoints:
  - /v2/email-finder: given first+last name + domain, returns best-guess email
  - /v2/email-verifier: SMTP-level check that the email is deliverable

For David's use case: best when we have the officer's name + a likely domain
(company website, or the LLC's domain if known). If we don't have a domain,
we can fall back to /v2/domain-search to find common email patterns.

Returns: dict with {email, confidence, sources, mx, smtp_status} or None.
"""
from __future__ import annotations

import os
import json
import urllib.error
import urllib.parse
import urllib.request

HUNTER_API_KEY = os.environ.get("HUNTER_API_KEY", "")
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _request(url: str, timeout: int = 10) -> dict | None:
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        })
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def find_email(first_name: str, last_name: str, domain: str | None = None,
               company: str | None = None) -> dict | None:
    """Hunter.io email-finder: name [+ domain] → best-guess email.

    Returns dict: {email, score, sources, position} or None.
    """
    if not HUNTER_API_KEY or not first_name or not last_name:
        return None

    params = {
        "first_name": first_name.strip(),
        "last_name": last_name.strip(),
        "api_key": HUNTER_API_KEY,
    }
    if domain:
        params["domain"] = domain.strip()
    if company:
        params["company"] = company.strip()

    url = "https://api.hunter.io/v2/email-finder?" + urllib.parse.urlencode(params)
    data = _request(url, timeout=10)
    if not data or "data" not in data:
        return None
    d = data["data"] or {}
    if not d.get("email"):
        return None
    return {
        "email": d.get("email"),
        "score": d.get("score", 0),  # 0-100
        "position": d.get("position"),
        "sources": [s.get("domain") for s in (d.get("sources") or []) if s.get("domain")],
    }


def verify_email(email: str) -> dict | None:
    """Hunter.io email-verifier: SMTP-level deliverability check.

    Returns dict: {status, result, score, mx, smtp, etc.} or None.
    status: "valid" | "invalid" | "accept_all" | "unknown" | "disposable" | "webmail"
    """
    if not HUNTER_API_KEY or not email:
        return None
    url = "https://api.hunter.io/v2/email-verifier?" + urllib.parse.urlencode({
        "email": email.strip(),
        "api_key": HUNTER_API_KEY,
    })
    data = _request(url, timeout=15)
    if not data or "data" not in data:
        return None
    return data["data"]


def find_and_verify(first_name: str, last_name: str, domain: str | None = None,
                    company: str | None = None, verify: bool = True) -> dict | None:
    """One-shot: find email, optionally verify, return combined result."""
    found = find_email(first_name, last_name, domain=domain, company=company)
    if not found:
        return None
    if verify:
        v = verify_email(found["email"])
        if v:
            found["verification"] = v
            # Trust verifications over Hunter's pattern match score
            if v.get("status") == "invalid":
                return None  # don't return emails that fail SMTP check
    return found


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--first", required=True)
    p.add_argument("--last", required=True)
    p.add_argument("--domain")
    p.add_argument("--company")
    p.add_argument("--no-verify", action="store_true")
    args = p.parse_args()
    r = find_and_verify(args.first, args.last, domain=args.domain,
                        company=args.company, verify=not args.no_verify)
    print(json.dumps(r, indent=2))
