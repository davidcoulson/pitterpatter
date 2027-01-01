"""A floor goes by a new name: what is kept under the old one follows it. These are the pure rewrites;
__init__.async_rename_floor makes them in one step with the save of the layout."""
import copy

MAX_NAME = 100


def name_problem(name: str) -> str | None:
    """Why ``name`` cannot name a floor (its plan's file goes by it), or None. A name another floor has is
    layout_check's to refuse."""
    if not name:
        return "the floor needs a name"
    if len(name) > MAX_NAME:
        return f"the name is longer than {MAX_NAME} characters"
    if name.startswith(".") or "/" in name or "\\" in name or any(ord(c) < 32 for c in name):
        return "the name cannot start with a dot or hold a slash"
    return None


def renamed(value, old: str, new: str):
    """A copy of stored data with the new name wherever it says the floor: under "floor", or as a key of "floors"."""
    if isinstance(value, list):
        return [renamed(v, old, new) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, v in value.items():
        if key == "floor" and v == old:
            out[key] = new
            continue
        if key == "floors" and isinstance(v, dict):
            v = {new if floor == old else floor: x for floor, x in v.items()}
        out[key] = renamed(v, old, new)
    return out


def layout(data: dict, old: str, new: str) -> dict:
    """The layout with floor ``old`` called ``new``, and everything that names it (a vacuum's floor)."""
    out = renamed(data, old, new)
    for floor in out.get("floor") or []:
        if floor.get("name") == old:
            floor["name"] = new
    return out


def habits(store: dict, old: str, new: str, floors) -> None:
    """habits.py's rooms are "floor|room", its spots that and more. ``floors`` is every floor's name before."""
    from .habits import _floor_of  # noqa: PLC0415

    for slots in store.values():
        for row in slots.values():
            for field in ("z", "s"):
                if table := row.get(field):
                    row[field] = {new + key[len(old):] if _floor_of(key, floors) == old else key: v for key, v in table.items()}


def night(tally, old: str, new: str):
    """A "slept in" tally (sleep.sleep_tally): rooms by "Room (Floor)", places as [room, floor]."""
    if not isinstance(tally, dict):
        return tally
    out, places = copy.deepcopy(tally), tally.get("places") or {}
    keys = {key: f"{room} ({new})" for key, (room, floor) in places.items() if floor == old}
    out["places"] = {keys.get(key, key): [room, new if floor == old else floor] for key, (room, floor) in places.items()}
    out["rooms"] = {keys.get(key, key): secs for key, secs in (tally.get("rooms") or {}).items()}
    if tally.get("place") and tally["place"][1] == old:
        out["place"] = [tally["place"][0], new]
    return out


def engine(state, old: str, new: str, floors) -> None:
    """The election's tables (engine_state.EngineState), in place: what is held on the floor stays held."""
    def swap(floor):
        return new if floor == old else floor

    for thing, floor in state.last_floor.items():
        state.last_floor[thing] = swap(floor)
    for table in (state.floor_probability, state.floor_probability_at):
        for thing, odds in table.items():
            if isinstance(odds, dict):
                table[thing] = {swap(floor): p for floor, p in odds.items()}
    for table in (state.floor_challenge, state.kf_position_state, state.subzone_state, state.anchor_state, state.outside_state,
                  state.still_spot, state.zone_state, state.arrivals):
        for held in table.values():
            if isinstance(held, dict) and held.get("floor") == old:
                held["floor"] = new
    for table in (state.shut_in, state.let_out, state.behind_since):
        for thing, held in table.items():
            table[thing] = (swap(held[0]), *held[1:])
    for held in state.held_out.values():
        held[0] = swap(held[0])
    for thing, (shut, *rest) in state.door_out.items():
        state.door_out[thing] = ((swap(shut[0]), *shut[1:]), *rest)
    for thing, (when, since, key) in state.habits_step.items():
        if key.startswith(f"{old}|"):
            state.habits_step[thing] = (when, since, new + key[len(old):])
    habits(state.habits, old, new, floors)
    state.shadow.clear()   # an experiment beside the election: it starts again from the floor elected
