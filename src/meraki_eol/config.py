"""Configuration from environment variables and an optional .env file."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=*** lines from a .env file into os.environ (no override)."""
    env_file = path or Path.cwd() / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _default_db_path() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "meraki-eol" / "meraki_eol.db"


def _find_chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


@dataclass(frozen=True)
class Config:
    api_key: str | None
    db_path: Path
    out_dir: Path
    prices_path: Path | None
    chromium: str | None

    @classmethod
    def load(cls) -> "Config":
        load_dotenv()
        api_key = os.environ.get("MERAKI_API_KEY") or None
        if api_key and api_key == "MERAKI_API_KEY_HERE":
            api_key = None
        prices = Path(os.environ["MERAKI_EOL_PRICES"]) if os.environ.get("MERAKI_EOL_PRICES") else None
        if prices is None:
            candidate = Path.cwd() / "prices" / "prices.csv"
            prices = candidate if candidate.is_file() else None
        return cls(
            api_key=api_key,
            db_path=Path(os.environ.get("MERAKI_EOL_DB", _default_db_path())),
            out_dir=Path(os.environ.get("MERAKI_EOL_OUT", "reports")),
            prices_path=prices,
            chromium=os.environ.get("MERAKI_EOL_CHROMIUM") or _find_chromium(),
        )