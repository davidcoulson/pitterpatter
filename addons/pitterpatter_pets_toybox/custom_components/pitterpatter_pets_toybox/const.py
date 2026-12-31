"""Names and versions; imports nothing, so the config flow loads quickly."""
DOMAIN = "pitterpatter_pets_toybox"

# The integration this one adds to, and the oldest release and the interface versions (its api.py) it works with.
PARENT = "pitterpatter"
PARENT_NAME = "PitterPatter"
PARENT_URL = "https://github.com/davidcoulson/pitterpatter"
MIN_PITTERPATTER = "2026.12.25.1"
INTERFACES = (1,)
# The identifier of the core's own device, which the sensors sit on.
CORE_DEVICE = ("pitterpatter", "pitterpatter_system")
