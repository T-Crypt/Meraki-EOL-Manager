"""Report rendering: self-contained HTML, PDF via headless Chromium, CSV, XLSX."""

from __future__ import annotations

import csv
import html
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from .sales import URGENCY_LABELS, SalesRow

URGENCY_COLORS = {
    "expired": "#b00020",
    "act-now": "#d84315",
    "soon": "#ef6c00",
    "planned": "#f9a825",
    "monitor": "#2e7d32",
    "unknown": "#616161",
}

_CSS = """
body { font-family: Inter, 'Segoe UI', Arial, sans-serif; margin: 24px; color: #1a1a1a; }
h1 { font-size: 22px; margin-bottom: 4px; }
.meta { color: #666; font-size: 13px; margin-bottom: 20px; }
table { border-collapse: collapse; width: 100%; margin: 12px 0 28px; font-size: 13px; }
th { text-align: left; background: #0e7a5b; color: #fff; padding: 8px 10px; }
td { padding: 7px 10px; border-bottom: 1px solid #e0e0e0; }
tr:nth-child(even) td { background: #f4f6f5; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 10px; color: #fff;
         font-size: 12px; font-weight: 600; }
.money { text-align: right; font-variant-numeric: tabular-nums; }
.summary { display: flex; gap: 16px; flex-wrap: wrap; margin: 16px 0 24px; }
.card { border: 1px solid #ddd; border-radius: 8px; padding: 12px 18px; min-width: 140px; }
.card .num { font-size: 24px; font-weight: 700; }
.card .label { font-size: 12px; color: #666; }
a { color: #0e7a5b; }
.org { margin-top: 28px; }
"""


def _badge(urgency_key: str) -> str:
    color = URGENCY_COLORS.get(urgency_key, "#616161")
    label = URGENCY_LABELS.get(urgency_key, urgency_key)
    return f'<span class="badge" style="background:{color}">{html.escape(label)}</span>'


def _money(value: float | None) -> str:
    return f"${value:,.0f}" if value else "-"


def _row_html(row: SalesRow) -> str:
    eol = row.end_of_sale or "-"
    if row.days_to_eol is not None:
        eol += f" ({row.days_to_eol}d)"
    upgrade = (
        f'<a href="{html.escape(row.upgrade_url)}">Upgrade path</a>'
        if row.upgrade_url
        else "-"
    )
    return (
        "<tr>"
        f"<td>{html.escape(row.model)}</td>"
        f"<td>{html.escape(row.category)}</td>"
        f"<td class='money'>{row.units}</td>"
        f"<td>{html.escape(eol)}</td>"
        f"<td>{html.escape(row.end_of_support or '-')}</td>"
        f"<td>{_badge(row.urgency)}</td>"
        f"<td class='money'>{_money(row.est_revenue)}</td>"
        f"<td>{upgrade}</td>"
        "</tr>"
    )


_TABLE_HEADER = (
    "<tr><th>Model</th><th>Category</th><th>Units</th><th>End of Sale</th>"
    "<th>End of Support</th><th>Urgency</th><th>Est. revenue</th>"
    "<th>Upgrade path</th></tr>"
)


def _summary_cards(rows: list[SalesRow]) -> str:
    total_units = sum(r.units for r in rows)
    total_revenue = sum(r.est_revenue or 0 for r in rows)
    act_now = sum(r.units for r in rows if r.urgency in ("expired", "act-now"))
    return (
        "<div class='summary'>"
        f"<div class='card'><div class='num'>{len(rows)}</div><div class='label'>EOL product lines</div></div>"
        f"<div class='card'><div class='num'>{total_units}</div><div class='label'>Units affected</div></div>"
        f"<div class='card'><div class='num'>{act_now}</div><div class='label'>Units past EOL or under 90 days</div></div>"
        f"<div class='card'><div class='num'>{_money(total_revenue)}</div><div class='label'>Estimated pipeline</div></div>"
        "</div>"
    )


def render_org_report(rows: list[SalesRow], org_name: str, generated_at: datetime) -> str:
    body = _summary_cards(rows)
    if rows:
        body += f"<table>{_TABLE_HEADER}" + "".join(_row_html(r) for r in rows) + "</table>"
    else:
        body += "<p>No end-of-life products found in this organization's inventory.</p>"
    return _page(f"{org_name} - Meraki Lifecycle Report", generated_at,
                 f"<h1>{html.escape(org_name)}</h1>"
                 "<p class='meta'>Equipment with published Cisco Meraki end-of-life "
                 "announcements, ordered by urgency then unit count. Revenue estimates "
                 "need a price list (prices/prices.csv).</p>" + body)


def render_rollup(all_rows: dict[str, list[SalesRow]], generated_at: datetime) -> str:
    flat = [row for rows in all_rows.values() for row in rows]
    body = _summary_cards(flat)
    body += "<table>" + _TABLE_HEADER.replace("<th>Model</th>", "<th>Organization</th><th>Model</th>")
    for row in flat:
        body += _row_html(row).replace(
            "<tr>", f"<tr><td><b>{html.escape(row.org_name)}</b></td>", 1
        )
    body += "</table>"
    return _page("Meraki Lifecycle Rollup", generated_at,
                 "<h1>Meraki Lifecycle Rollup</h1>"
                 "<p class='meta'>All scanned organizations, ordered by urgency then unit "
                 "count. One table, one pipeline number.</p>" + body)


def _page(title: str, generated_at: datetime, body: str) -> str:
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title><style>{_CSS}</style></head><body>"
        f"{body}"
        f"<p class='meta'>Generated {generated_at:%Y-%m-%d %H:%M} by meraki-eol-manager. "
        "Sources: Cisco Meraki EOL documentation and Meraki Dashboard inventory.</p>"
        "</body></html>"
    )


def html_to_pdf(html_text: str, out_path: Path, chromium: str | None) -> bool:
    """Print HTML to PDF with headless Chromium. Returns True on success."""
    if not chromium or not Path(chromium).exists():
        return False
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(html_text)
        tmp_path = tmp.name
    try:
        result = subprocess.run(
            [
                chromium, "--headless", "--disable-gpu", "--no-sandbox",
                f"--print-to-pdf={out_path}", "--no-pdf-header-footer",
                f"file://{tmp_path}",
            ],
            capture_output=True, timeout=120,
        )
        return result.returncode == 0 and out_path.exists()
    except (subprocess.TimeoutExpired, OSError):
        return False
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def write_csv(rows: list[SalesRow], out_path: Path) -> None:
    fields = [
        "org_name", "org_id", "model", "units", "assigned_units", "category",
        "eol_product", "match_kind", "announcement", "end_of_sale",
        "end_of_support", "days_to_eol", "urgency", "upgrade_url",
        "unit_price", "est_revenue",
    ]
    with open(out_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for row in rows:
            writer.writerow([getattr(row, f) for f in fields])


def write_xlsx(rows: list[SalesRow], summary_rows: list[SalesRow], out_path: Path) -> bool:
    """Two-sheet workbook: per-org rows plus a cross-org summary. Needs openpyxl."""
    try:
        from openpyxl import Workbook
    except ImportError:
        return False
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Summary"
    _write_xlsx_rows(sheet, summary_rows, with_org=True)
    per_org: dict[str, list[SalesRow]] = {}
    for row in rows:
        per_org.setdefault(row.org_name, []).append(row)
    for org_name, org_rows in per_org.items():
        org_sheet = workbook.create_sheet(org_name[:31])
        _write_xlsx_rows(org_sheet, org_rows, with_org=False)
    workbook.save(out_path)
    return True


def _write_xlsx_rows(sheet, rows: list[SalesRow], with_org: bool) -> None:
    from openpyxl.styles import Font

    header = (["Organization"] if with_org else []) + [
        "Model", "Category", "Units", "Assigned units", "End of Sale",
        "End of Support", "Days to EOL", "Urgency", "Unit price", "Est. revenue",
        "Upgrade path",
    ]
    sheet.append(header)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        values = [row.org_name] if with_org else []
        values += [
            row.model, row.category, row.units, row.assigned_units,
            row.end_of_sale, row.end_of_support, row.days_to_eol,
            URGENCY_LABELS.get(row.urgency, row.urgency), row.unit_price,
            row.est_revenue, row.upgrade_url,
        ]
        sheet.append(values)
    for column in sheet.columns:
        width = max(len(str(cell.value or "")) for cell in column) + 2
        sheet.column_dimensions[column[0].column_letter].width = min(width, 50)