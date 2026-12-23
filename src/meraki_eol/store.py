"""SQLite cache: EOL announcement history and inventory scan snapshots."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .eol_data import EolProduct

SCHEMA = """
CREATE TABLE IF NOT EXISTS eol_fetch (
    id INTEGER PRIMARY KEY,
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS eol_product (
    fetch_id INTEGER NOT NULL REFERENCES eol_fetch(id),
    product_raw TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    announcement TEXT,
    end_of_sale TEXT,
    end_of_support TEXT,
    upgrade_url TEXT,
    PRIMARY KEY (fetch_id, product_raw)
);
CREATE TABLE IF NOT EXISTS scan (
    id INTEGER PRIMARY KEY,
    scanned_at TEXT NOT NULL,
    org_id TEXT NOT NULL,
    org_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS device (
    scan_id INTEGER NOT NULL REFERENCES scan(id),
    serial TEXT NOT NULL,
    network_id TEXT,
    network_name TEXT,
    model TEXT,
    product_type TEXT,
    name TEXT,
    mac TEXT,
    tags TEXT,
    PRIMARY KEY (scan_id, serial)
);
CREATE INDEX IF NOT EXISTS idx_device_model ON device(model);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # --- EOL announcements ---

    def save_eol_fetch(self, products: list[EolProduct]) -> int:
        cur = self.conn.execute(
            "INSERT INTO eol_fetch (fetched_at) VALUES (?)", (_now(),)
        )
        fetch_id = cur.lastrowid
        self.conn.executemany(
            """INSERT INTO eol_product
               (fetch_id, product_raw, category, announcement, end_of_sale,
                end_of_support, upgrade_url)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    fetch_id,
                    p.product_raw,
                    p.category,
                    p.announcement,
                    p.end_of_sale,
                    p.end_of_support,
                    p.upgrade_url,
                )
                for p in products
            ],
        )
        self.conn.commit()
        return fetch_id

    def latest_eol_fetch(self) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM eol_fetch ORDER BY id DESC LIMIT 1"
        ).fetchone()

    def previous_eol_fetch(self) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM eol_fetch ORDER BY id DESC LIMIT 1 OFFSET 1"
        ).fetchone()

    def eol_products(self, fetch_id: int) -> list[EolProduct]:
        rows = self.conn.execute(
            "SELECT * FROM eol_product WHERE fetch_id = ? ORDER BY category, product_raw",
            (fetch_id,),
        ).fetchall()
        return [
            EolProduct(
                product_raw=r["product_raw"],
                category=r["category"],
                announcement=r["announcement"],
                end_of_sale=r["end_of_sale"],
                end_of_support=r["end_of_support"],
                upgrade_url=r["upgrade_url"],
            )
            for r in rows
        ]

    def diff_eol_fetches(self) -> tuple[list[EolProduct], list[tuple[EolProduct, EolProduct]]]:
        """Return (added, changed) between the two latest EOL fetches."""
        new = self.latest_eol_fetch()
        old = self.previous_eol_fetch()
        if new is None or old is None:
            return [], []
        old_products = {p.product_raw: p for p in self.eol_products(old["id"])}
        added: list[EolProduct] = []
        changed: list[tuple[EolProduct, EolProduct]] = []
        date_fields = ("announcement", "end_of_sale", "end_of_support")
        for p in self.eol_products(new["id"]):
            prev = old_products.get(p.product_raw)
            if prev is None:
                added.append(p)
            elif any(getattr(p, f) != getattr(prev, f) for f in date_fields):
                changed.append((prev, p))
        return added, changed

    # --- Inventory scans ---

    def save_scan(self, org_id: str, org_name: str, devices: list[dict]) -> int:
        cur = self.conn.execute(
            "INSERT INTO scan (scanned_at, org_id, org_name) VALUES (?, ?, ?)",
            (_now(), org_id, org_name),
        )
        scan_id = cur.lastrowid
        self.conn.executemany(
            """INSERT OR REPLACE INTO device
               (scan_id, serial, network_id, network_name, model, product_type,
                name, mac, tags)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    scan_id,
                    d.get("serial"),
                    d.get("networkId"),
                    d.get("networkName"),
                    d.get("model"),
                    d.get("productType") or d.get("type"),
                    d.get("name"),
                    d.get("mac"),
                    json.dumps(d.get("tags") or []),
                )
                for d in devices
            ],
        )
        self.conn.commit()
        return scan_id

    def latest_scan(self, org_id: str | None = None) -> sqlite3.Row | None:
        if org_id:
            return self.conn.execute(
                "SELECT * FROM scan WHERE org_id = ? ORDER BY id DESC LIMIT 1",
                (org_id,),
            ).fetchone()
        return self.conn.execute("SELECT * FROM scan ORDER BY id DESC LIMIT 1").fetchone()

    def latest_scan_per_org(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            """SELECT s.* FROM scan s
               JOIN (SELECT org_id, MAX(id) AS max_id FROM scan GROUP BY org_id) t
                 ON t.max_id = s.id
               ORDER BY s.org_name"""
        ).fetchall()

    def scan_devices(self, scan_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM device WHERE scan_id = ?", (scan_id,)
        ).fetchall()
        # Map columns back to the Meraki API's camelCase keys so downstream
        # code sees the same shape live and stored.
        return [
            {
                "serial": r["serial"],
                "networkId": r["network_id"],
                "networkName": r["network_name"],
                "model": r["model"],
                "productType": r["product_type"],
                "name": r["name"],
                "mac": r["mac"],
                "tags": json.loads(r["tags"] or "[]"),
            }
            for r in rows
        ]