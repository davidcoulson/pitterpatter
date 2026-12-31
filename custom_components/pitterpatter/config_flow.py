from homeassistant import config_entries
from homeassistant.core import callback
import logging
import voluptuous as vol
# Import DOMAIN from the lightweight const module, NOT from the package root:
# `from . import DOMAIN` executes __init__.py (numpy/shapely/watchdog) just
# to load the config flow, and couples config-flow loading to those heavy deps.
from .const import DOMAIN, DEFAULT_UPDATE_INTERVAL, OPTION_SHOW_SIDEBAR_PANEL, OPTION_UPDATE_INTERVAL

_LOGGER = logging.getLogger(__name__)

class PitterPatterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """The manifest's single_config_entry refuses a second one."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        return self.async_create_entry(title="PitterPatter", data={})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Create the options flow."""
        return PitterPatterOptionsFlow(config_entry)


class PitterPatterOptionsFlow(config_entries.OptionsFlow):
    """Handle PitterPatter options."""

    def __init__(self, config_entry):
        self._config_entry = config_entry

    async def async_step_init(self, user_input=None):
        """Manage the PitterPatter options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_value = self._config_entry.options.get(OPTION_SHOW_SIDEBAR_PANEL, True)
        current_interval = self._config_entry.options.get(OPTION_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        schema = vol.Schema({
            vol.Required(OPTION_SHOW_SIDEBAR_PANEL, default=current_value): bool,
            # Seconds between trilateration recomputes per thing. Lower this only
            # if you need faster-than-15s position updates and can spare the CPU.
            vol.Required(OPTION_UPDATE_INTERVAL, default=current_interval): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=300)
            ),
        })
        return self.async_show_form(step_id="init", data_schema=schema)
