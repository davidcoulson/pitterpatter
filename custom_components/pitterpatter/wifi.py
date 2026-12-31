"""What the person cycle reads of a UniFi client's record, whoever serves Wi-Fi (PitterPatter: Wi-Fi).

Pure: no Home Assistant imports.
"""
from __future__ import annotations

import math

ROUTER = "router"
# The word on a person when Wi-Fi could not be read: no word either way, which is not "gone". Text, so that the core and
# the add-on have the same one.
UNREAD = "unread"


def heard_at(raw) -> float | None:
    """When the access point last heard a UniFi client, epoch seconds, or None.
    ``last_seen`` is when the AP last listed the client in a report, and it keeps
    listing one for minutes after the phone has gone; ``idletime`` is how long
    the AP had heard nothing from it by then, so the difference is the true sighting."""
    if not isinstance(raw, dict):
        return None
    seen, idle = raw.get("last_seen"), raw.get("idletime")
    if isinstance(seen, bool) or not isinstance(seen, (int, float)) or not math.isfinite(seen):
        return None
    if isinstance(idle, bool) or not isinstance(idle, (int, float)) or not math.isfinite(idle) or idle < 0:
        return float(seen)
    # Never idle for longer than it has been associated: an idle that is not the seconds of this report is ignored.
    up = raw.get("uptime")
    if not isinstance(up, bool) and isinstance(up, (int, float)) and math.isfinite(up) and 0 <= up < idle:
        return float(seen)
    return float(seen) - float(idle)


# Idle longer than this and the access point has lost the client; under it, the client is just quiet.
# Two days of person log: phones at home idle 18 s at most; watches reach 80 s in 10% of cycles, 90 s in 0.5%.
GONE_IDLE_SECS = 90.0


def seen_for_gps(raw) -> float | None:
    """The time a GPS fix must postdate to overrule this client's home word:
    when the access point last heard it once it has gone quiet for
    GONE_IDLE_SECS (it keeps listing a client for minutes after it left),
    else last_seen (a watch on a desk idles over a minute, and a stray fix
    must not beat a client the access point lists now)."""
    heard = heard_at(raw)
    if heard is None:
        return None
    seen = float(raw["last_seen"])
    return heard if seen - heard >= GONE_IDLE_SECS else seen
