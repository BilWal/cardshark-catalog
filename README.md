# CardShark Catalog

Public GitHub Pages repository hosting the remote JSON catalogs fetched by the **CardShark** iOS app:

- `card-catalog.json` — credit card reward rules & optional HTTPS `applyURL` links
- `offers-catalog.json` — stackable in-store/online portal offers (Rakuten, Upside, Ibotta) & optional HTTPS `referralURL` links

## Validation & Updates

- **CI Gate (`.github/workflows/validate.yml`):** Automatically runs `python3 scripts/validate.py` on every push and Pull Request to enforce CardSharkCore's exact schema, rate bounds, non-expired dates, and `https://`-only URL checks.
- **Scheduled Updates:** Run locally on a recurring schedule (weekly for `offers-catalog.json`, monthly on the 1st for `card-catalog.json`), pushing update branches for PR review before merging to `main` / GitHub Pages.

## Local Validation

```bash
python3 scripts/validate.py
```
