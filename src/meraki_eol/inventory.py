"""Meraki Dashboard API inventory fetch with retries."""

from __future__ import annotations

import time
from typing import Callable

import meraki

RETRY_ATTEMPTS = 4
RETRY_BACKOFF_SECONDS = 5.0


def _call_with_retry(fn: Callable, *args, **kwargs):
    """Retry transient Meraki API errors (rate limits, 5xx, timeouts)."""
    last_error: Exception | None = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            return fn(*args, **kwargs)
        except meraki.exceptions.APIError as exc:
            last_error = exc
            status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
            transient = status is None or int(status) in (429, 500, 502, 503, 504)
            if not transient or attempt == RETRY_ATTEMPTS:
                raise
            time.sleep(RETRY_BACKOFF_SECONDS * attempt)
        except (TimeoutError, ConnectionError) as exc:
            last_error = exc
            if attempt == RETRY_ATTEMPTS:
                raise
            time.sleep(RETRY_BACKOFF_SECONDS * attempt)
    raise last_error  # unreachable, keeps type checkers happy


def list_organizations(dashboard: meraki.DashboardAPI) -> list[dict]:
    return _call_with_retry(dashboard.organizations.getOrganizations)


def get_org_devices(dashboard: meraki.DashboardAPI, org_id: str) -> tuple[list[dict], dict]:
    """Return (devices, network_map) for one organization.

    The SDK paginates list endpoints internally. Each device dict gains a
    `networkName` key.
    """
    networks = _call_with_retry(dashboard.organizations.getOrganizationNetworks, org_id)
    network_map = {net["id"]: net["name"] for net in networks}
    devices = _call_with_retry(dashboard.organizations.getOrganizationDevices, org_id)
    for device in devices:
        device["networkName"] = network_map.get(device.get("networkId"), "Unassigned")
    return devices, network_map