#!/usr/bin/env python3
"""
Automated catalog updater powered by the Gemini API with Google Search grounding.
Fetches up-to-date credit card reward terms or portal offers, validates the output
against scripts/validate.py, and writes changes ONLY if validation succeeds and the
meaningful catalog content actually changed (so GitHub Actions only opens real PRs).

Usage:
  GEMINI_API_KEY=... python3 scripts/update_catalog.py --target cards
  GEMINI_API_KEY=... python3 scripts/update_catalog.py --target offers
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from validate import validate_cards, validate_offers

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = "gemini-3.5-flash-lite"

CARDS_PROMPT = """\
You maintain `card-catalog.json` for the CardShark iOS app (a U.S. credit card rewards optimizer).
Today's UTC date is {today}.

Use Google Search to verify current U.S. credit card earning rates, quarterly rotating 5% categories
(especially Chase Freedom Flex and Discover it Cash Back for the current quarter), and any recent
issuer changes for the cards below.

Strict rules:
1. Keep the EXACT JSON schema: `{{"version": 1, "generatedAt": "<ISO-8601>", "cards": [...]}}`.
2. Preserve all existing cards' `tintColorHex`, `shortName`, and any existing `applyURL` values untouched.
3. For in-person `travel` rules, use DIRECT booking rates (NOT portal-only multipliers like Venture X 10x or Sapphire 5x/8x portal rates — mention portal rates in `capNote` only).
4. For rotating categories (Chase Freedom Flex, Discover it) and pick-your-category cards (Citi Custom Cash, BofA Customized Cash), set `"requiresActivation": true, "isActiveThisQuarter": false`.
5. For supermarket/grocery rules that exclude superstores & warehouse clubs (Amex Gold, Amex BCP/BCE, Capital One Savor), keep `"excludesSuperstores": true`.
6. For partner-only merchant bonuses (e.g. Apple Card 3% at Walgreens/Exxon/Mobil/Panera), keep `"merchantNameMatch"`.
7. Rate bounds: when `isPoints`/`isPointsBase` is true, rate is points/$ (0..100). When false, rate is a cashback fraction (0..1, e.g. 0.03 for 3%).
8. Valid enums:
   - network: "visa", "mc", "amex", "discover"
   - currency: "cashback", "chaseUR", "amexMR", "capitalOneMiles", "citiTYP", "other"
   - category: "dining", "grocery", "gas", "travel", "drugstore", "transit", "streaming", "online", "other"
9. Do NOT invent unverified changes. Only modify entries where you verified an actual change via search.

Return ONLY a single valid JSON object (no surrounding prose) with this shape:
{{
  "summary": "Markdown bullet list of verified changes made (or 'No changes needed.' if unchanged).",
  "catalog": {{ ...the complete updated card-catalog.json object... }}
}}

Current `card-catalog.json`:
```json
{current_json}
```
"""

OFFERS_PROMPT = """\
You maintain `offers-catalog.json` for the CardShark iOS app (in-store & online stackable cashback offers).
Today's UTC date is {today}.

Use Google Search to verify currently participating U.S. brick-and-mortar retail, fuel, dining,
grocery, and pharmacy partners for Rakuten In-Store (`rakuten`), Upside (`upside`), and Ibotta (`ibotta`).

Strict rules:
1. Keep the EXACT JSON schema: `{{"version": 1, "generatedAt": "<ISO-8601>", "offers": [...]}}`.
2. Preserve any existing `referralURL` and `referralBonusText` values on every offer — NEVER delete or invent referral URLs.
3. Remove any expired offers (`expiresAt` <= today) or partners confirmed to have left a program.
4. Keep conservative baseline rates (e.g. 0.02–0.05) and honest `notes` reminding users to check the live rate in the portal app before checkout.
5. Every `actionURL` and `referralURL` MUST be a valid `https://` URL (or omitted).
6. Valid enums:
   - source: "rakuten", "upside", "ibotta", "shoppingPortal", "amexOffer", "chaseOffer", "bankOffer", "custom"
   - channel: "inStore", "online", "both"
   - category (optional): "dining", "grocery", "gas", "travel", "drugstore", "transit", "streaming", "online", "other"
   - rewardType: "percentBack" (0 < rate <= 1.0), "statementCredit" (0 < amount <= minSpend), "bonusPoints" (0 < rate <= 100)
7. Do NOT make gratuitous wording churn; only update entries when partners, rates, or expirations genuinely changed.

Return ONLY a single valid JSON object (no surrounding prose) with this shape:
{{
  "summary": "Markdown bullet list of verified changes made (or 'No changes needed.' if unchanged).",
  "catalog": {{ ...the complete updated offers-catalog.json object... }}
}}

Current `offers-catalog.json`:
```json
{current_json}
```
"""


def call_gemini(prompt: str, api_key: str, model: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.2},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {detail}") from exc

    candidates = body.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini API returned no candidates: {body}")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    if not text.strip():
        raise RuntimeError(f"Gemini API returned empty text: {body}")
    return text


def extract_json_object(raw: str) -> dict:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def strip_generated_at(doc: dict) -> dict:
    copy = dict(doc)
    copy.pop("generatedAt", None)
    return copy


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=["cards", "offers"], required=True)
    parser.add_argument("--summary-file", default="/tmp/catalog_update_summary.md")
    args = parser.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("Error: GEMINI_API_KEY environment variable is not set.", file=sys.stderr)
        return 1

    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    target_path = ROOT / ("card-catalog.json" if args.target == "cards" else "offers-catalog.json")
    current_text = target_path.read_text(encoding="utf-8")
    current_doc = json.loads(current_text)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = now_iso[:10]
    template = CARDS_PROMPT if args.target == "cards" else OFFERS_PROMPT
    prompt = template.format(today=today, current_json=current_text)

    print(f"Querying Gemini ({model}) with Google Search grounding for {target_path.name}...")
    raw = call_gemini(prompt, api_key=api_key, model=model)
    result = extract_json_object(raw)

    summary = str(result.get("summary") or "Automated catalog refresh.").strip()
    new_doc = result.get("catalog")
    if not isinstance(new_doc, dict):
        print("Error: response missing 'catalog' object.", file=sys.stderr)
        return 1

    # Skip writing if only generatedAt would change (avoids noisy empty PRs).
    if strip_generated_at(new_doc) == strip_generated_at(current_doc):
        print(f"No substantive changes detected for {target_path.name}.")
        Path(args.summary_file).write_text("No changes needed.\n", encoding="utf-8")
        return 0

    new_doc["generatedAt"] = now_iso
    rendered = json.dumps(new_doc, indent=2, ensure_ascii=False) + "\n"

    # Validate candidate before touching the real file.
    with tempfile.TemporaryDirectory() as tmpdir:
        candidate = Path(tmpdir) / target_path.name
        candidate.write_text(rendered, encoding="utf-8")
        errors = validate_cards(candidate) if args.target == "cards" else validate_offers(candidate)
        if errors:
            print("Candidate failed validation; aborting write:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1

    target_path.write_text(rendered, encoding="utf-8")
    Path(args.summary_file).write_text(summary + "\n", encoding="utf-8")
    print(f"Updated {target_path.name} and passed validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
