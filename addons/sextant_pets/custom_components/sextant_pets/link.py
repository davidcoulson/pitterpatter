"""The only module that reaches Sextant: hass.data["sextant"]["api"], fetched anew at every use, so a reload of
Sextant's code never leaves this holding the old one."""

# What the api must have for this add-on to run.
NEEDS = ("tuning", "register_hook", "register_tuning")

_hass = None


def bind(hass) -> None:
    global _hass
    _hass = hass


def api():
    """Sextant's interface while it is set up, else None."""
    return ((_hass.data.get("sextant") if _hass is not None else None) or {}).get("api")


def ready(found) -> bool:
    return all(callable(getattr(found, name, None)) for name in NEEDS)


def tuning(name):
    """The setting as the stored layout has it."""
    return api().tuning(name)
