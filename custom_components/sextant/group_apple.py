"""What Apple devices say of themselves in their advertisements, read by watch_adverts.py: a watch worn or locked, an iPhone,
iPad or Mac in use."""
import types

from . import hooks as hooks_mod
from . import watch_adverts

TUNING = []

_watch_worn: dict = {}      # watch ent -> [worn, since, partial, restored] (watch_adverts.since)
_phone_use: dict = {}       # phone ent -> [in use, since, partial, restored] (the same)


def attributes(watches, phones, screens, now, before) -> dict:
    """The location sensor's attributes. ``before``: those it has now, or None."""
    return {"watches": watches, "phones": phones, "screens": screens,
            "watches_since": watch_adverts.since(_watch_worn, watches, now, before),
            # When each iPhone went into use or locked: "in use for 5 minutes" (a sleep rule) needs it.
            "phones_since": watch_adverts.since(_phone_use, phones, now, before, key="phones")}


def disown() -> None:
    """An add-on has the group: a watch may be taken off and put on again before it is the core's once more."""
    _watch_worn.clear()
    _phone_use.clear()


def setup(hass):
    """Start hearing them, and their log; returns what stops it, or None."""
    return watch_adverts.setup(hass)


# Looked up as they are called, as the presence source's are.
SOURCE = types.SimpleNamespace(worn=lambda *args: watch_adverts.worn_now(*args), in_use=lambda *args: watch_adverts.in_use_now(*args),
                               attributes=lambda *args: attributes(*args))


def attach(hooks):
    hooks_mod.add(hooks, "adverts", "apple", SOURCE)
