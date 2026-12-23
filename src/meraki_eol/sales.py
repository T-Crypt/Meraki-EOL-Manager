"""Sales layer: match inventory against EOL data, bucket urgency, estimate revenue."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .eol_data import EolProduct

# Urgency buckets, in days until the driving date (End-of-Sale preferred,
# End-of-Support as fallback).
URGENCY_ORDER = ("expired", "act-now", "soon", "planned", "monitor", "unknown")
URGENCY_THRESHOLDS = (
    ("expired", 0),      # date already passed
    ("act-now", 90),     # within a quarter
    ("soon", 180),       # within two quarters
    ("planned", 365),    # within a year
)
URGENCY_LABELS = {
    "expired": "Past EOL",
    "act-now": "Act now",
    "soon": "Soon",
    "planned": "Planned",
    "monitor": "Monitor",
    "unknown": "No date",
}


def normalize_sku(model: str | None) -> str:
    """Uppercase, drop the -HW packaging suffix and stray spaces."""
    if not model:
        return ""
    normalized = re.sub(r"\s+", "", model.upper())
    return re.sub(r"-HW$", "", normalized)


def series_prefix(product: EolProduct) -> str | None:
    """For 'MS210 Series' rows, return 'MS210'; None for exact-SKU rows."""
    if "series" not in product.product_raw.lower():
        return None
    prefix = re.split(r"series", product.product_raw, flags=re.IGNORECASE)[0]
    prefix = normalize_sku(prefix)
    return prefix or None


@dataclass(frozen=True)
class MatchResult:
    product: EolProduct | None
    exact: bool  # True: SKU listed explicitly, False: series match


def match_model(model: str | None, products: list[EolProduct]) -> MatchResult:
    """Find the EOL entry covering a device model. Exact SKU wins over series."""
    sku = normalize_sku(model)
    if not sku:
        return MatchResult(None, False)
    series_fallback: EolProduct | None = None
    for product in products:
        listed = [normalize_sku(s) for s in product.product_raw.split(",")]
        if sku in listed:
            return MatchResult(product, True)
        prefix = series_prefix(product)
        if prefix and (sku == prefix or sku.startswith(prefix + "-")):
            series_fallback = series_fallback or product
    return MatchResult(series_fallback, False)


def driving_date(product: EolProduct | None) -> date | None:
    """The date that drives urgency: End-of-Sale, else End-of-Support."""
    if product is None:
        return None
    for value in (product.end_of_sale, product.end_of_support):
        if value:
            try:
                return date.fromisoformat(value)
            except ValueError:
                continue
    return None


def urgency(product: EolProduct | None, today: date | None = None) -> str:
    today = today or date.today()
    target = driving_date(product)
    if target is None:
        return "unknown"
    days = (target - today).days
    if days < 0:
        return "expired"
    for label, limit in URGENCY_THRESHOLDS:
        if days <= limit:
            return label
    return "monitor"


def load_prices(path: Path | None) -> dict[str, float]:
    """Load a SKU -> list price map from CSV (model_pattern,list_price_usd[,notes])."""
    prices: dict[str, float] = {}
    if path is None or not Path(path).is_file():
        return prices
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(
            line for line in handle if not line.lstrip().startswith("#")
        ):
            pattern = (row.get("model_pattern") or "").strip()
            try:
                price = float((row.get("list_price_usd") or "").strip())
            except ValueError:
                continue
            if pattern:
                prices[normalize_sku(pattern)] = price
    return prices


def price_for(model: str | None, prices: dict[str, float]) -> float | None:
    return prices.get(normalize_sku(model)) if prices else None


@dataclass(frozen=True)
class SalesRow:
    org_name: str
    org_id: str
    model: str
    units: int
    assigned_units: int
    category: str
    eol_product: str
    match_kind: str  # "exact" | "series" | ""
    announcement: str | None
    end_of_sale: str | None
    end_of_support: str | None
    days_to_eol: int | None
    urgency: str
    upgrade_url: str | None
    unit_price: float | None
    est_revenue: float | None


def build_sales_rows(
    org_name: str,
    org_id: str,
    devices: list[dict],
    products: list[EolProduct],
    prices: dict[str, float],
    today: date | None = None,
) -> list[SalesRow]:
    """One row per (org, EOL-matched model), sorted by urgency then units."""
    today = today or date.today()
    grouped: dict[str, list[dict]] = {}
    for device in devices:
        model = device.get("model")
        if model:
            grouped.setdefault(model, []).append(device)

    rows: list[SalesRow] = []
    for model, units in grouped.items():
        match = match_model(model, products)
        if match.product is None:
            continue
        product = match.product
        target = driving_date(product)
        days = (target - today).days if target else None
        assigned = sum(1 for d in units if d.get("networkId"))
        unit_price = price_for(model, prices)
        rows.append(
            SalesRow(
                org_name=org_name,
                org_id=org_id,
                model=model,
                units=len(units),
                assigned_units=assigned,
                category=product.category,
                eol_product=product.product_raw,
                match_kind="exact" if match.exact else "series",
                announcement=product.announcement,
                end_of_sale=product.end_of_sale,
                end_of_support=product.end_of_support,
                days_to_eol=days,
                urgency=urgency(product, today),
                upgrade_url=product.upgrade_url,
                unit_price=unit_price,
                est_revenue=round(unit_price * len(units), 2) if unit_price else None,
            )
        )
    rows.sort(key=lambda r: (URGENCY_ORDER.index(r.urgency), -r.units))
    return rows