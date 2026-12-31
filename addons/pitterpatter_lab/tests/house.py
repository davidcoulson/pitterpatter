"""The core's own interface, with a look at the commands registered with it."""
from pitterpatter import api


class LabApi(api.PitterPatterApi):
    @property
    def commands(self):
        return {name: handler for name, (_key, handler) in api._registered(self._hass, "commands").items()}
