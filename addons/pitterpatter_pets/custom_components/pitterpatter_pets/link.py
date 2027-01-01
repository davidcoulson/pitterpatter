"""The only module that reaches PitterPatter: hass.data["pitterpatter"]["api"], fetched anew at every use, so a reload of
PitterPatter's code never leaves this holding the old one."""

# What the api must have for this add-on to run.
NEEDS = ("tuning", "state", "register_hook", "register_tuning")

_hass = None


def bind(hass) -> None:
    global _hass
    _hass = hass


def api():
    """PitterPatter's interface while it is set up, else None."""
    return ((_hass.data.get("pitterpatter") if _hass is not None else None) or {}).get("api")


def ready(found) -> bool:
    return all(callable(getattr(found, name, None)) for name in NEEDS)


def tuning(name):
    """The setting as the stored layout has it."""
    return api().tuning(name)


def state(hass, entity_id):
    return api().state(entity_id)
