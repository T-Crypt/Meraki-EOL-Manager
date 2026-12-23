"""Fetch and parse the Cisco Meraki EOL documentation page.

The page holds one table per product category (Switches, Wireless, Routers,
Cameras, ...). Each row lists a product (one or more comma-separated SKUs or a
series name), the announcement date, the End-of-Sale date and the
End-of-Support date, usually with a link to the upgrade-path announcement.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Iterable

import requests
from bs4 import BeautifulSoup

EOL_PAGE_URL = (
    "https://documentation.meraki.com/General_Administration/"
    "Other_Topics/Meraki_End-of-Life_(EOL)_Products_and_Dates"
)

USER_AGENT = "Mozilla/5.0 (Meraki-EOL-Manager/2.0)"

_DATE_FORMATS = (
    "%B %d, %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%b %d %Y",
    "%Y-%m-%d",
)


@dataclass(frozen=True)
class EolProduct:
    product_raw: str  # exactly as listed, e.g. "MS220-8-HW, MS220-8P-HW"
    category: str
    announcement: str | None  # ISO date or None
    end_of_sale: str | None
    end_of_support: str | None
    upgrade_url: str | None


def parse_date(text: str | None) -> str | None:
    """Normalize a Meraki doc date to ISO YYYY-MM-DD, or None if unparseable."""
    if not text:
        return None
    cleaned = re.sub(r"\s+", " ", text).strip()
    # "Oct, 29, 2026" -> "Oct 29, 2026"
    cleaned = re.sub(r"^([A-Za-z]+),\s*", r"\1 ", cleaned)
    for fmt in _DATE_FORMATS:
        try:
            from datetime import datetime

            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    # Quarter-style values like "Q3 2026": keep raw, no usable date.
    return None


def _extract_links(cell) -> str | None:
    for a in cell.find_all("a"):
        href = a.get("href", "")
        if href:
            return href
    return None


def parse_eol_html(html: str) -> list[EolProduct]:
    """Parse every EOL table on the page, tracking the category heading."""
    soup = BeautifulSoup(html, "lxml" if _has_lxml() else "html.parser")
    products: list[EolProduct] = []
    category = ""

    for element in soup.find_all(["h2", "h3", "table"]):
        if element.name in ("h2", "h3"):
            text = element.get_text(" ", strip=True)
            if text and text.lower() not in ("overview", "end-of-life products",
                                              "recommended articles"):
                category = text
            continue
        # table: first row is the header (Product | Announcement | ...)
        rows = element.find_all("tr")
        if not rows:
            continue
        header = [th.get_text(" ", strip=True).lower() for th in rows[0].find_all(["th", "td"])]
        if not any("product" in h for h in header):
            continue
        for tr in rows[1:]:
            cells = tr.find_all(["td", "th"])
            if len(cells) < 2:
                continue
            product_raw = cells[0].get_text(" ", strip=True)
            if not product_raw:
                continue
            values = [c.get_text(" ", strip=True) for c in cells[1:]]

            def col(index: int) -> str | None:
                return values[index] if index < len(values) else None

            products.append(
                EolProduct(
                    product_raw=product_raw,
                    category=category,
                    announcement=parse_date(col(0)),
                    end_of_sale=parse_date(col(1)),
                    end_of_support=parse_date(col(2)),
                    upgrade_url=_extract_links(cells[0]),
                )
            )
    return products


def _has_lxml() -> bool:
    try:
        import lxml  # noqa: F401

        return True
    except ImportError:
        return False


def fetch_eol_page(url: str = EOL_PAGE_URL) -> str:
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
    response.raise_for_status()
    return response.text


def fetch_eol_products(url: str = EOL_PAGE_URL) -> list[EolProduct]:
    return parse_eol_html(fetch_eol_page(url))


def product_skus(product: EolProduct) -> list[str]:
    """SKU list for a product row. Comma-separated exact SKUs, or [] for series."""
    if "series" in product.product_raw.lower():
        return []
    return [s.strip() for s in product.product_raw.split(",") if s.strip()]


def unique_products(products: Iterable[EolProduct]) -> list[EolProduct]:
    """Dedupe by product_raw, keeping the first occurrence."""
    seen: set[str] = set()
    out: list[EolProduct] = []
    for p in products:
        if p.product_raw not in seen:
            seen.add(p.product_raw)
            out.append(p)
    return out