"""The core's own interface, with a look at the commands registered with it."""
from sextant import api


class LabApi(api.SextantApi):
    @property
    def commands(self):
        return {name: handler for name, (_key, handler) in api._registered(self._hass, "commands").items()}
