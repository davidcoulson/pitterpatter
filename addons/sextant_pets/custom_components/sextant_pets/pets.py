"""What a pet's fix says that a person's does not, and what its motion earns. Pure."""
from .activity import BUCKET_S, FAST_WEIGHT, MAX_STEP_S


def faint_signal(n_prox, nearest_m, max_prox, far_m, near_m):
    """How a dog's fit reads, for _outside_election: ``"out"`` when few
    proxies hear it and the nearest is far (``n_prox <= max_prox`` and
    ``nearest_m >= far_m``), ``"in"`` once one is close (``nearest_m <
    near_m``), ``"between"`` otherwise. Primrose's day: inside, 8-19 proxies
    and the nearest 0.25-1.5 m; in the garden, 1-6 proxies and the nearest
    2.3-10 m. A garden fix lands inside the Garage or Kitchen polygon all
    the same (there is no proxy out there to pull it out), so the distance
    rule alone never fired for her."""
    if not isinstance(nearest_m, (int, float)):
        return "between"
    if nearest_m >= far_m and (n_prox or 0) <= max_prox:
        return "out"
    if nearest_m < near_m:
        return "in"
    return "between"


def earned(before, now, shake, fall):
    """{hour's start: points} for the time since the last framed cycle (``before``) at this cycle's weight, or None."""
    weight = FAST_WEIGHT if fall else 1 if shake else 0
    if before is None or not weight:
        return None
    dt = min(max(0.0, now - before), MAX_STEP_S)
    return {str(int(now // BUCKET_S * BUCKET_S)): weight * dt / 60.0} if dt > 0 else None
