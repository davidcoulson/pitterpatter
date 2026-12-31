"""Home Assistant with the add-on's entry in it."""
import types

from pitterpatter_vacuums.const import DOMAIN


def own_entry(hass):
    """So that the core yields the vacuums. The test may replace hass.config_entries with what it needs."""
    entry = types.SimpleNamespace(entry_id="vac", domain=DOMAIN)
    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain, *a, **k: [entry] if domain == DOMAIN else [])
