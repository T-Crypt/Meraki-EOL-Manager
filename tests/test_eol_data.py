"""Tests for EOL page parsing against a saved copy of the live page."""

from datetime import date
from pathlib import Path

from meraki_eol.eol_data import (
    EolProduct,
    parse_date,
    parse_eol_html,
    product_skus,
    unique_products,
)

FIXTURE = Path(__file__).parent / "fixtures" / "eol_page.html"


def load_fixture() -> str:
    return FIXTURE.read_text(encoding="utf-8")


class TestParseDate:
    def test_full_month_name(self):
        assert parse_date("April 30, 2026") == "2026-04-30"

    def test_abbreviated_month(self):
        assert parse_date("Oct 30, 2025") == "2025-10-30"

    def test_extra_comma_variant(self):
        # The live page contains "Oct, 29, 2026"
        assert parse_date("Oct, 29, 2026") == "2026-10-29"

    def test_single_digit_day(self):
        assert parse_date("Jan 9, 2018") == "2018-01-09"

    def test_iso_passthrough(self):
        assert parse_date("2026-04-30") == "2026-04-30"

    def test_unparseable_returns_none(self):
        assert parse_date("TBD") is None
        assert parse_date("") is None
        assert parse_date(None) is None


class TestParseEolHtml:
    def test_parses_all_tables(self):
        products = parse_eol_html(load_fixture())
        # The live page has 21 category tables; the old script read only the first.
        assert len(products) > 100
        categories = {p.category for p in products}
        assert len(categories) >= 10

    def test_known_row(self):
        products = parse_eol_html(load_fixture())
        by_raw = {p.product_raw: p for p in products}
        row = by_raw.get("MS450-12-HW")
        assert row is not None
        assert row.announcement == "2026-04-30"
        assert row.end_of_sale == "2026-10-29"
        assert row.end_of_support == "2031-10-31"
        assert row.upgrade_url and "cisco.com" in row.upgrade_url

    def test_category_tracking(self):
        products = parse_eol_html(load_fixture())
        categories = {p.category for p in products}
        assert any("Switch" in c for c in categories)
        assert any("MX" in c or "Router" in c for c in categories)

    def test_no_empty_products(self):
        products = parse_eol_html(load_fixture())
        assert all(p.product_raw.strip() for p in products)


class TestProductSkus:
    def test_comma_separated(self):
        product = EolProduct("MS220-8-HW, MS220-8P-HW", "Switches", None, None, None, None)
        assert product_skus(product) == ["MS220-8-HW", "MS220-8P-HW"]

    def test_series_has_no_exact_skus(self):
        product = EolProduct("MS210 Series", "Switches", None, None, None, None)
        assert product_skus(product) == []


class TestUniqueProducts:
    def test_dedupes(self):
        a = EolProduct("X", "c", None, None, None, None)
        b = EolProduct("X", "c2", None, None, None, None)
        c = EolProduct("Y", "c", None, None, None, None)
        assert len(unique_products([a, b, c])) == 2