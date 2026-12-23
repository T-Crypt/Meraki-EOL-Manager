# Meraki EOL Manager

Lifecycle reports for Cisco Meraki estates, built for sales teams: which customer devices have published end-of-life announcements, how urgent each one is, and what the replacement pipeline is worth.

The v1 single-script version lives in `legacy/` and in the git history.

## What it does

1. **Scans** the Cisco Meraki EOL documentation page (all 21 product tables, ~170 SKUs and series) and caches every fetch in SQLite.
2. **Inventories** your Meraki organizations through the Dashboard API, with retries and pagination handled.
3. **Matches** every device model against the EOL data. Exact SKUs and series names both match (a `MS210-8` device matches the `MS210 Series` announcement).
4. **Buckets urgency** by the End-of-Sale date (End-of-Support as fallback): Past EOL, Act now (under 90 days), Soon (under 180), Planned (under 365), Monitor.
5. **Estimates pipeline value** from a price list you maintain: units x list price, per customer and across the whole book.
6. **Reports** as self-contained HTML, PDF (via headless Chromium), CSV and XLSX: one file per customer plus a cross-org rollup.
7. **Watches** for new or changed EOL announcements so the team hears about them the day Cisco publishes them.

## Install

Requires Python 3.10+ and, for PDF output, a Chromium-based browser.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"        # add [xlsx] extras for Excel output
cp .env.example .env           # put your MERAKI_API_KEY in .env
```

The API key needs read access to the organizations you want to scan. Never commit `.env`.

## Usage

```bash
meraki-eol orgs                          # list organizations your key can see
meraki-eol scan --all                    # refresh EOL data + inventory for every org
meraki-eol scan -o "Acme Corp" -o 12345  # or specific orgs by name or ID
meraki-eol report --all -f html,pdf,csv,xlsx   # build reports from latest scans
meraki-eol diff                          # new/changed EOL announcements since last fetch
meraki-eol watch -i 24                   # poll daily for new announcements (long-running)
```

Reports land in `./reports` by default (`MERAKI_EOL_OUT` overrides). The cache lives at `~/.local/share/meraki-eol/meraki_eol.db` (`MERAKI_EOL_DB` overrides).

### Automation

`watch` is the simplest automation: run it under systemd, cron `@reboot`, or a screen session and it re-checks the EOL page on an interval, logging every new announcement. For scheduled scans, a cron line like:

```
0 6 * * 1 /path/to/.venv/bin/meraki-eol scan --all && /path/to/.venv/bin/meraki-eol report --all -f html,pdf
```

produces fresh customer reports every Monday morning.

### Price list

Copy `prices/example-prices.csv` to `prices/prices.csv` and add your list prices. Rows match exact SKUs (case-insensitive, `-HW` suffix ignored) or series prefixes. Without it, reports still work; the revenue column is just empty.

## Development

```bash
pytest                # 38 tests, no network needed
```

The EOL parser is tested against a saved copy of the live documentation page in `tests/fixtures/`.

## Data sources

- [Meraki End-of-Life (EOL) Products and Dates](https://documentation.meraki.com/General_Administration/Other_Topics/Meraki_End-of-Life_(EOL)_Products_and_Dates)
- [Meraki Dashboard API](https://developer.cisco.com/meraki/api-v1/)