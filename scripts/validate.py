#!/usr/bin/env python3
"""
Validates card-catalog.json and offers-catalog.json against CardSharkCore's
exact schema and safety bounds (CatalogValidator + OffersValidator).
Zero external dependencies — runs cleanly in GitHub Actions and locally.
"""

from __future__ import annotations

import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent

VALID_NETWORKS = {"visa", "mc", "mastercard", "amex", "discover"}
VALID_CURRENCIES = {"cashback", "chaseUR", "amexMR", "capitalOneMiles", "citiTYP", "other"}
VALID_CATEGORIES = {
    "dining", "grocery", "gas", "travel", "drugstore",
    "transit", "streaming", "online", "other",
}
VALID_OFFER_SOURCES = {
    "amexOffer", "chaseOffer", "bankOffer", "rakuten",
    "upside", "ibotta", "shoppingPortal", "custom",
}
VALID_OFFER_CHANNELS = {"inStore", "online", "both"}
VALID_REWARD_TYPES = {
    "percentback", "percent_back", "percent",
    "statementcredit", "statement_credit", "credit",
    "bonuspoints", "bonus_points", "points",
}
HEX_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")


def is_https_url(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urlparse(value.strip())
    return parsed.scheme.lower() == "https" and bool(parsed.netloc)


def is_sane_rate(rate: object, is_points: bool, allow_zero: bool = True) -> bool:
    if isinstance(rate, bool) or not isinstance(rate, (int, float)):
        return False
    if not math.isfinite(rate):
        return False
    if allow_zero:
        if rate < 0:
            return False
    else:
        if rate <= 0:
            return False
    return rate <= (100.0 if is_points else 1.0)


def parse_iso8601(value: str) -> datetime | None:
    try:
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def validate_cards(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{path.name}: invalid JSON ({exc})"]

    if not isinstance(data, dict):
        return [f"{path.name}: top-level value must be an object"]
    if not isinstance(data.get("version"), int):
        errors.append(f"{path.name}: missing integer 'version'")

    cards = data.get("cards")
    if not isinstance(cards, list) or not cards:
        return errors + [f"{path.name}: 'cards' must be a non-empty list"]

    seen_names: set[str] = set()
    for idx, card in enumerate(cards):
        ctx = f"{path.name} cards[{idx}]"
        if not isinstance(card, dict):
            errors.append(f"{ctx}: must be an object")
            continue

        name = card.get("displayName")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{ctx}: missing non-empty 'displayName'")
        else:
            key = name.strip().lower()
            if key in seen_names:
                errors.append(f"{ctx} ({name}): duplicate displayName")
            seen_names.add(key)

        ctx = f"{path.name} [{name or idx}]"

        network = card.get("network")
        if not isinstance(network, str) or network.lower() not in VALID_NETWORKS:
            errors.append(f"{ctx}: invalid network {network!r}")

        currency = card.get("currency")
        if currency not in VALID_CURRENCIES:
            errors.append(f"{ctx}: invalid currency {currency!r}")

        is_points_base = card.get("isPointsBase")
        if not isinstance(is_points_base, bool):
            errors.append(f"{ctx}: 'isPointsBase' must be boolean")
        elif not is_sane_rate(card.get("baseRate"), is_points=is_points_base):
            errors.append(f"{ctx}: invalid baseRate {card.get('baseRate')!r}")

        tint = card.get("tintColorHex")
        if tint is not None and (not isinstance(tint, str) or not HEX_RE.match(tint)):
            errors.append(f"{ctx}: invalid tintColorHex {tint!r}")

        apply_url = card.get("applyURL")
        if apply_url is not None and not is_https_url(apply_url):
            errors.append(f"{ctx}: applyURL must be a valid https:// URL ({apply_url!r})")

        rules = card.get("rules")
        if not isinstance(rules, list):
            errors.append(f"{ctx}: 'rules' must be a list")
            continue

        for r_idx, rule in enumerate(rules):
            rctx = f"{ctx} rules[{r_idx}]"
            if not isinstance(rule, dict):
                errors.append(f"{rctx}: must be an object")
                continue
            if rule.get("category") not in VALID_CATEGORIES:
                errors.append(f"{rctx}: invalid category {rule.get('category')!r}")
            is_pts = rule.get("isPoints")
            if not isinstance(is_pts, bool):
                errors.append(f"{rctx}: 'isPoints' must be boolean")
            elif not is_sane_rate(rule.get("rate"), is_points=is_pts):
                errors.append(f"{rctx}: invalid rate {rule.get('rate')!r}")

    return errors


def validate_offers(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{path.name}: invalid JSON ({exc})"]

    if not isinstance(data, dict):
        return [f"{path.name}: top-level value must be an object"]
    if not isinstance(data.get("version"), int):
        errors.append(f"{path.name}: missing integer 'version'")

    offers = data.get("offers")
    if not isinstance(offers, list) or not offers:
        return errors + [f"{path.name}: 'offers' must be a non-empty list"]

    now = datetime.now(timezone.utc)
    for idx, offer in enumerate(offers):
        ctx = f"{path.name} offers[{idx}]"
        if not isinstance(offer, dict):
            errors.append(f"{ctx}: must be an object")
            continue

        merchant = offer.get("merchantMatch")
        title = offer.get("title")
        if not isinstance(merchant, str) or not merchant.strip():
            errors.append(f"{ctx}: missing non-empty 'merchantMatch'")
        if not isinstance(title, str) or not title.strip():
            errors.append(f"{ctx}: missing non-empty 'title'")

        ctx = f"{path.name} [{merchant or idx}]"

        if offer.get("source") not in VALID_OFFER_SOURCES:
            errors.append(f"{ctx}: invalid source {offer.get('source')!r}")

        channel = offer.get("channel")
        if channel is not None and channel not in VALID_OFFER_CHANNELS:
            errors.append(f"{ctx}: invalid channel {channel!r}")

        category = offer.get("category")
        if category is not None and category not in VALID_CATEGORIES:
            errors.append(f"{ctx}: invalid category {category!r}")

        req_net = offer.get("requiredNetwork")
        if req_net is not None and (not isinstance(req_net, str) or req_net.lower() not in VALID_NETWORKS):
            errors.append(f"{ctx}: invalid requiredNetwork {req_net!r}")

        rtype = offer.get("rewardType")
        if not isinstance(rtype, str) or rtype.lower() not in VALID_REWARD_TYPES:
            errors.append(f"{ctx}: invalid rewardType {rtype!r}")
        else:
            low = rtype.lower()
            if low in {"percentback", "percent_back", "percent"}:
                if not is_sane_rate(offer.get("rate"), is_points=False, allow_zero=False):
                    errors.append(f"{ctx}: invalid percentBack rate {offer.get('rate')!r}")
                max_rew = offer.get("maxReward")
                if max_rew is not None and (
                    isinstance(max_rew, bool)
                    or not isinstance(max_rew, (int, float))
                    or not math.isfinite(max_rew)
                    or max_rew <= 0
                    or max_rew > 10_000
                ):
                    errors.append(f"{ctx}: invalid maxReward {max_rew!r}")
            elif low in {"statementcredit", "statement_credit", "credit"}:
                amt = offer.get("amount")
                ms = offer.get("minSpend")
                if (
                    isinstance(amt, bool) or not isinstance(amt, (int, float))
                    or isinstance(ms, bool) or not isinstance(ms, (int, float))
                    or not math.isfinite(amt) or not math.isfinite(ms)
                    or amt <= 0 or ms <= 0 or amt > 10_000 or amt > ms
                ):
                    errors.append(f"{ctx}: invalid statementCredit amount={amt!r}, minSpend={ms!r}")
            else:
                if not is_sane_rate(offer.get("rate"), is_points=True, allow_zero=False):
                    errors.append(f"{ctx}: invalid bonusPoints rate {offer.get('rate')!r}")
                curr = offer.get("currency")
                if curr is not None and curr not in VALID_CURRENCIES:
                    errors.append(f"{ctx}: invalid bonusPoints currency {curr!r}")

        expires = offer.get("expiresAt")
        if expires is not None:
            if not isinstance(expires, str):
                errors.append(f"{ctx}: expiresAt must be an ISO-8601 string")
            else:
                dt = parse_iso8601(expires)
                if dt is None:
                    errors.append(f"{ctx}: invalid ISO-8601 expiresAt {expires!r}")
                elif dt <= now:
                    errors.append(f"{ctx}: expired offer (expiresAt={expires})")

        for url_field in ("actionURL", "referralURL"):
            url_val = offer.get(url_field)
            if url_val is not None and not is_https_url(url_val):
                errors.append(f"{ctx}: {url_field} must be a valid https:// URL ({url_val!r})")

    return errors


def main(argv: list[str]) -> int:
    targets = argv[1:] or ["cards", "offers"]
    all_errors: list[str] = []

    if "cards" in targets:
        cards_path = ROOT / "card-catalog.json"
        errs = validate_cards(cards_path)
        all_errors.extend(errs)
        if not errs:
            count = len(json.loads(cards_path.read_text(encoding="utf-8"))["cards"])
            print(f"OK: card-catalog.json ({count} cards)")

    if "offers" in targets:
        offers_path = ROOT / "offers-catalog.json"
        errs = validate_offers(offers_path)
        all_errors.extend(errs)
        if not errs:
            count = len(json.loads(offers_path.read_text(encoding="utf-8"))["offers"])
            print(f"OK: offers-catalog.json ({count} offers)")

    if all_errors:
        print("VALIDATION FAILED:", file=sys.stderr)
        for err in all_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
