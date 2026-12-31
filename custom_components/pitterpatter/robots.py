"""Which things are robot vacuums, read from the layout's "robots" map. PitterPatter: Vacuums lines them up and places them;
their sensors, their names and the clean-up are the core's, with that add-on running or not."""


def robot_thing(vacuum_entity_id):
    """The thing a robot is published as: vacuum.rocky -> vacuum_rocky."""
    return str(vacuum_entity_id).replace(".", "_")


def _robots(layout):
    robots = layout.get("robots") if isinstance(layout, dict) else None
    return robots if isinstance(robots, dict) else {}


def robot_vacuums(layout):
    """(thing, vacuum entity id) of every robot that has been lined up with a floor."""
    return [(robot_thing(v), v) for v, cfg in _robots(layout).items()
            if isinstance(cfg, dict) and (cfg.get("fit") or {}).get("transform") and cfg.get("floor")]


def robot_things(layout):
    """The things of every robot that has been lined up with a floor."""
    return [t for t, _v in robot_vacuums(layout)]


def _vacuum_things(layout):
    """Every robot's thing, and whether it is lined up with a floor (hooks.things)."""
    lined_up = set(robot_things(layout))
    return {thing: thing in lined_up for thing in map(robot_thing, _robots(layout))}
