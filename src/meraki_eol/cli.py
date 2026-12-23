"""meraki-eol command line interface."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .config import Config
from .eol_data import fetch_eol_products
from .inventory import get_org_devices, list_organizations
from .reports import (
    html_to_pdf,
    render_org_report,
    render_rollup,
    write_csv,
    write_xlsx,
)
from .sales import build_sales_rows, load_prices
from .store import Store

app = typer.Typer(help="Meraki end-of-life lifecycle reports for sales teams.", no_args_is_help=True)
console = Console()


def _dashboard(config: Config):
    if not config.api_key:
        console.print("[red]MERAKI_API_KEY is not set. Copy .env.example to .env and add your key.[/red]")
        raise typer.Exit(code=1)
    import meraki

    return meraki.DashboardAPI(config.api_key, suppress_logging=True)


@app.command()
def version() -> None:
    """Print the version."""
    console.print(f"meraki-eol-manager {__version__}")


@app.command()
def orgs() -> None:
    """List organizations the API key can see."""
    config = Config.load()
    dashboard = _dashboard(config)
    table = Table(title="Organizations")
    table.add_column("#", justify="right")
    table.add_column("Name")
    table.add_column("ID", style="dim")
    for i, org in enumerate(list_organizations(dashboard), start=1):
        table.add_row(str(i), org["name"], org["id"])
    console.print(table)


@app.command()
def scan(
    org: Optional[list[str]] = typer.Option(None, "--org", "-o", help="Organization ID or name. Repeatable."),
    all_orgs: bool = typer.Option(False, "--all", "-a", help="Scan every organization."),
    eol_only: bool = typer.Option(False, "--eol-only", help="Only refresh the EOL announcement cache."),
) -> None:
    """Fetch EOL announcements and inventory, store a snapshot."""
    config = Config.load()
    store = Store(config.db_path)

    console.print("Fetching EOL announcements...")
    products = fetch_eol_products()
    fetch_id = store.save_eol_fetch(products)
    console.print(f"  [green]{len(products)}[/green] EOL products cached (fetch #{fetch_id})")

    added, changed = store.diff_eol_fetches()
    if added or changed:
        console.print(f"  [yellow]Since last fetch: {len(added)} new, {len(changed)} changed[/yellow]")

    if eol_only:
        return

    dashboard = _dashboard(config)
    organizations = list_organizations(dashboard)
    if org:
        selected = [
            o for o in organizations
            if o["id"] in org or o["name"].lower() in [x.lower() for x in org]
        ]
        missing = set(org) - {o["id"] for o in selected} - {o["name"] for o in selected}
        if missing:
            console.print(f"[red]Not found: {', '.join(sorted(missing))}[/red]")
    else:
        selected = organizations if all_orgs else organizations[:1]

    if not selected:
        console.print("[yellow]No organizations selected. Use --all or --org.[/yellow]")
        return

    for organization in selected:
        console.print(f"Scanning {organization['name']}...")
        try:
            devices, _ = get_org_devices(dashboard, organization["id"])
        except Exception as exc:  # APIError and network errors
            console.print(f"  [red]failed: {exc}[/red]")
            continue
        scan_id = store.save_scan(organization["id"], organization["name"], devices)
        console.print(f"  [green]{len(devices)} devices[/green] (scan #{scan_id})")


@app.command()
def report(
    org: Optional[list[str]] = typer.Option(None, "--org", "-o", help="Organization ID or name. Repeatable."),
    all_orgs: bool = typer.Option(False, "--all", "-a", help="Report on every scanned organization."),
    formats: str = typer.Option("html", "--format", "-f", help="Comma list: html, pdf, csv, xlsx."),
    out: Optional[Path] = typer.Option(None, "--out", help="Output directory (default: ./reports)."),
) -> None:
    """Generate lifecycle reports from the latest stored scans."""
    config = Config.load()
    store = Store(config.db_path)
    out_dir = out or config.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now()
    stamp = generated_at.strftime("%Y%m%d-%H%M")
    prices = load_prices(config.prices_path)
    if not prices:
        console.print("[dim]No price list loaded; revenue estimates will be empty "
                      "(see prices/example-prices.csv).[/dim]")

    latest_eol = store.latest_eol_fetch()
    if latest_eol is None:
        console.print("[red]No EOL data cached. Run `meraki-eol scan` first.[/red]")
        raise typer.Exit(code=1)
    products = store.eol_products(latest_eol["id"])

    if all_orgs:
        scans = store.latest_scan_per_org()
    elif org:
        scans = []
        for name in org:
            row = store.latest_scan(name)
            if row is None:
                console.print(f"[yellow]No scan stored for {name}; run scan first.[/yellow]")
            else:
                scans.append(row)
    else:
        row = store.latest_scan()
        scans = [row] if row else []

    if not scans:
        console.print("[red]No scans stored. Run `meraki-eol scan` first.[/red]")
        raise typer.Exit(code=1)

    wanted = {f.strip().lower() for f in formats.split(",")}
    all_rows: dict[str, list] = {}
    for scan_row in scans:
        devices = store.scan_devices(scan_row["id"])
        rows = build_sales_rows(
            scan_row["org_name"], scan_row["org_id"], devices, products, prices,
            today=generated_at.date(),
        )
        all_rows[scan_row["org_name"]] = rows
        html_text = render_org_report(rows, scan_row["org_name"], generated_at)
        base = out_dir / f"{scan_row['org_name'].replace(' ', '_')}-{stamp}"
        if "html" in wanted:
            (base.with_suffix(".html")).write_text(html_text, encoding="utf-8")
            console.print(f"Wrote {base.with_suffix('.html')}")
        if "pdf" in wanted:
            pdf_path = base.with_suffix(".pdf")
            if html_to_pdf(html_text, pdf_path, config.chromium):
                console.print(f"Wrote {pdf_path}")
            else:
                console.print("[yellow]PDF skipped: no Chromium found.[/yellow]")

    flat = [row for rows in all_rows.values() for row in rows]
    if "csv" in wanted and flat:
        csv_path = out_dir / f"meraki-lifecycle-rollup-{stamp}.csv"
        write_csv(flat, csv_path)
        console.print(f"Wrote {csv_path}")
    if "xlsx" in wanted and flat:
        xlsx_path = out_dir / f"meraki-lifecycle-rollup-{stamp}.xlsx"
        if write_xlsx(flat, flat, xlsx_path):
            console.print(f"Wrote {xlsx_path}")
        else:
            console.print("[yellow]XLSX skipped: pip install openpyxl.[/yellow]")

    if all_orgs or len(all_rows) > 1:
        rollup_html = render_rollup(all_rows, generated_at)
        rollup_path = out_dir / f"rollup-{stamp}.html"
        rollup_path.write_text(rollup_html, encoding="utf-8")
        console.print(f"Wrote {rollup_path}")
        if "pdf" in wanted:
            pdf_path = rollup_path.with_suffix(".pdf")
            if html_to_pdf(rollup_html, pdf_path, config.chromium):
                console.print(f"Wrote {pdf_path}")


@app.command()
def diff() -> None:
    """Show EOL announcements added or changed since the last fetch."""
    config = Config.load()
    store = Store(config.db_path)
    added, changed = store.diff_eol_fetches()
    if not added and not changed:
        console.print("No changes since the last EOL fetch.")
        return
    if added:
        table = Table(title=f"New EOL announcements ({len(added)})")
        table.add_column("Product")
        table.add_column("Category")
        table.add_column("End of Sale")
        table.add_column("End of Support")
        for p in added:
            table.add_row(p.product_raw, p.category, p.end_of_sale or "-", p.end_of_support or "-")
        console.print(table)
    if changed:
        table = Table(title=f"Changed ({len(changed)})")
        table.add_column("Product")
        table.add_column("Field")
        table.add_column("Old")
        table.add_column("New")
        for old, new in changed:
            for field in ("announcement", "end_of_sale", "end_of_support"):
                old_value, new_value = getattr(old, field), getattr(new, field)
                if old_value != new_value:
                    table.add_row(new.product_raw, field, old_value or "-", new_value or "-")
        console.print(table)


@app.command()
def watch(
    interval_hours: float = typer.Option(24, "--interval", "-i", help="Hours between checks."),
    notify_org: Optional[list[str]] = typer.Option(None, "--org", "-o", help="Rescan these orgs each cycle."),
) -> None:
    """Poll for new EOL announcements forever (for cron-less automation)."""
    config = Config.load()
    store = Store(config.db_path)
    while True:
        try:
            products = fetch_eol_products()
            before = store.latest_eol_fetch()
            fetch_id = store.save_eol_fetch(products)
            added, changed = store.diff_eol_fetches()
            console.print(
                f"[{datetime.now():%H:%M}] fetch #{fetch_id}: "
                f"{len(added)} new, {len(changed)} changed announcements"
            )
            if added:
                for p in added:
                    console.print(f"  [yellow]NEW[/yellow] {p.product_raw} ({p.category}) EOS {p.end_of_sale}")
        except Exception as exc:
            console.print(f"[red]watch error: {exc}[/red]")
        time.sleep(interval_hours * 3600)


if __name__ == "__main__":
    app()