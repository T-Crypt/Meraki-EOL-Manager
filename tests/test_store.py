"""Tests for the SQLite cache and EOL diff."""

from meraki_eol.eol_data import EolProduct
from meraki_eol.store import Store


def product(raw="MS210-8", eos="2027-01-01", eox="2032-01-01") -> EolProduct:
    return EolProduct(raw, "Switches", "2025-01-01", eos, eox, "https://example.com")


class TestStore:
    def test_roundtrip(self, tmp_path):
        store = Store(tmp_path / "test.db")
        fetch_id = store.save_eol_fetch([product()])
        assert fetch_id >= 1
        loaded = store.eol_products(fetch_id)
        assert len(loaded) == 1
        assert loaded[0].product_raw == "MS210-8"
        assert loaded[0].end_of_sale == "2027-01-01"
        store.close()

    def test_diff_detects_new_and_changed(self, tmp_path):
        store = Store(tmp_path / "test.db")
        store.save_eol_fetch([product("MS210-8")])
        store.save_eol_fetch([
            product("MS210-8", eos="2027-06-01"),  # changed EOS date
            product("NEW-SKU"),                     # added
        ])
        added, changed = store.diff_eol_fetches()
        assert [p.product_raw for p in added] == ["NEW-SKU"]
        assert len(changed) == 1
        old, new = changed[0]
        assert old.end_of_sale == "2027-01-01"
        assert new.end_of_sale == "2027-06-01"
        store.close()

    def test_diff_with_single_fetch_is_empty(self, tmp_path):
        store = Store(tmp_path / "test.db")
        store.save_eol_fetch([product()])
        assert store.diff_eol_fetches() == ([], [])
        store.close()

    def test_scan_roundtrip(self, tmp_path):
        store = Store(tmp_path / "test.db")
        devices = [
            {"serial": "Q1", "model": "MS210-8", "networkId": "N1",
             "networkName": "LAN", "name": "edge-1", "mac": "aa:bb", "tags": ["x"]},
        ]
        scan_id = store.save_scan("org1", "Acme", devices)
        latest = store.latest_scan("org1")
        assert latest["id"] == scan_id
        loaded = store.scan_devices(scan_id)
        assert loaded[0]["serial"] == "Q1"
        assert loaded[0]["model"] == "MS210-8"
        store.close()

    def test_latest_scan_per_org(self, tmp_path):
        store = Store(tmp_path / "test.db")
        store.save_scan("org1", "Acme", [])
        store.save_scan("org2", "Beta", [])
        store.save_scan("org1", "Acme", [])  # newer scan for org1
        rows = store.latest_scan_per_org()
        assert len(rows) == 2
        names = {r["org_name"] for r in rows}
        assert names == {"Acme", "Beta"}
        store.close()