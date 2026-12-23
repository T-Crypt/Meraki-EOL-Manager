"""Tests for the sales layer: matching, urgency, pricing, rollup rows."""

from datetime import date

from meraki_eol.eol_data import EolProduct
from meraki_eol.sales import (
    build_sales_rows,
    load_prices,
    match_model,
    normalize_sku,
    price_for,
    urgency,
)

TODAY = date(2026, 12, 23)


def product(**kwargs) -> EolProduct:
    defaults = dict(
        product_raw="TEST-1",
        category="Test",
        announcement="2025-01-01",
        end_of_sale="2027-06-30",
        end_of_support="2032-06-30",
        upgrade_url="https://example.com/eol",
    )
    defaults.update(kwargs)
    return EolProduct(**defaults)


class TestNormalizeSku:
    def test_strips_hw_suffix(self):
        assert normalize_sku("MS220-8-HW") == "MS220-8"

    def test_uppercases(self):
        assert normalize_sku("mr33") == "MR33"

    def test_empty(self):
        assert normalize_sku(None) == ""


class TestMatchModel:
    def test_exact_sku(self):
        match = match_model("MS220-8", [product(product_raw="MS220-8-HW, MS220-8P-HW")])
        assert match.exact is True
        assert match.product is not None

    def test_hw_suffix_tolerated(self):
        match = match_model("MS220-8-HW", [product(product_raw="MS220-8")])
        assert match.exact is True

    def test_series_match(self):
        match = match_model("MS210-8", [product(product_raw="MS210 Series")])
        assert match.exact is False
        assert match.product is not None

    def test_exact_wins_over_series(self):
        products = [
            product(product_raw="MS210 Series"),
            product(product_raw="MS210-8"),
        ]
        match = match_model("MS210-8", products)
        assert match.exact is True

    def test_no_match(self):
        match = match_model("MR999", [product(product_raw="MS210 Series")])
        assert match.product is None

    def test_series_prefix_not_confused(self):
        # MS2100-8 must not match the MS210 series
        match = match_model("MS2100-8", [product(product_raw="MS210 Series")])
        assert match.product is None


class TestUrgency:
    def test_expired(self):
        assert urgency(product(end_of_sale="2026-01-01"), TODAY) == "expired"

    def test_act_now(self):
        assert urgency(product(end_of_sale="2027-02-01"), TODAY) == "act-now"

    def test_soon(self):
        assert urgency(product(end_of_sale="2027-05-01"), TODAY) == "soon"

    def test_planned(self):
        assert urgency(product(end_of_sale="2027-12-01"), TODAY) == "planned"

    def test_monitor(self):
        assert urgency(product(end_of_sale="2030-01-01"), TODAY) == "monitor"

    def test_falls_back_to_eox(self):
        assert urgency(product(end_of_sale=None, end_of_support="2027-01-15"), TODAY) == "act-now"

    def test_unknown(self):
        assert urgency(product(end_of_sale=None, end_of_support=None), TODAY) == "unknown"


class TestPrices:
    def test_load_and_lookup(self, tmp_path):
        csv_path = tmp_path / "prices.csv"
        csv_path.write_text(
            "# comment line\nmodel_pattern,list_price_usd,notes\nMS210-8,349,example\n",
            encoding="utf-8",
        )
        prices = load_prices(csv_path)
        assert price_for("MS210-8", prices) == 349.0
        assert price_for("ms210-8-hw", prices) == 349.0
        assert price_for("MR33", prices) is None

    def test_missing_file(self):
        assert load_prices(None) == {}


class TestBuildSalesRows:
    def test_groups_and_estimates(self):
        devices = [
            {"model": "MS210-8", "networkId": "N1", "serial": "Q1"},
            {"model": "MS210-8", "networkId": "N1", "serial": "Q2"},
            {"model": "MS210-8", "networkId": None, "serial": "Q3"},
            {"model": "MR33", "networkId": "N2", "serial": "Q4"},
            {"model": "MX84", "networkId": "N2", "serial": "Q5"},  # no EOL entry
        ]
        products = [
            product(product_raw="MS210 Series", end_of_sale="2027-02-01"),
            product(product_raw="MR33", end_of_sale="2026-06-30"),  # already past
        ]
        rows = build_sales_rows("Acme", "org1", devices, products, {"MS210-8": 349.0}, TODAY)
        assert len(rows) == 2
        # Expired MR33 sorts first
        assert rows[0].model == "MR33"
        assert rows[0].urgency == "expired"
        ms = next(r for r in rows if r.model == "MS210-8")
        assert ms.units == 3
        assert ms.assigned_units == 2
        assert ms.est_revenue == 3 * 349.0
        assert ms.match_kind == "series"

    def test_empty_inventory(self):
        rows = build_sales_rows("Acme", "org1", [], [product()], {}, TODAY)
        assert rows == []