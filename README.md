# CardShark Catalog

Public GitHub Pages repository hosting the remote JSON catalogs fetched by the **CardShark** iOS app:

- `card-catalog.json` — credit card reward rules & optional HTTPS `applyURL` links
- `offers-catalog.json` — stackable in-store/online portal offers (Rakuten, Upside, Ibotta) & optional HTTPS `referralURL` links

## Automated PR Updates (GitHub Actions + Gemini Search Grounding)

This repo includes three workflows in `.github/workflows/`:

| Workflow | Schedule | What it does |
|---|---|---|
| `validate.yml` | Every push / PR | Validates both JSON files against CardSharkCore's exact schema, rate bounds, expiry rules, and HTTPS-only URL checks (`scripts/validate.py`). |
| `update-offers.yml` | Weekly (Mondays 09:00 UTC) + manual | Uses Gemini with Google Search grounding to check partner/rate updates, validates the result, and opens a PR if anything changed. |
| `update-cards.yml` | Monthly (1st at 09:00 UTC) + manual | Checks quarterly rotating categories (Freedom Flex, Discover it) and issuer refreshes, validates, and opens a PR if anything changed. |

### One-Time Setup in GitHub Repo Settings

1. **Add API Key Secret:**
   Go to **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `GEMINI_API_KEY`
   - Value: your Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)
2. **Allow Actions to Open PRs:**
   Go to **Settings → Actions → General → Workflow permissions**:
   - Enable **Read and write permissions**
   - Check **Allow GitHub Actions to create and approve pull requests**
3. **Test Manually:**
   Go to the **Actions** tab → select **Update Offers Catalog** or **Update Card Catalog** → click **Run workflow**.

## Local Validation

```bash
python3 scripts/validate.py
```
