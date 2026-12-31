"""A "Release" button on each tracked thing's device: lets the thing go from a
room or floor it is wrongly held in (release_thing), the same as the Live
page's Release and the pitterpatter.release action."""
from importlib import import_module

from homeassistant.components.button import ButtonEntity
from homeassistant.core import callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.entity import DeviceInfo

PARALLEL_UPDATES = 0  # nothing here is polled

RELEASE_PREFIX = "pitterpatter_release_"


class PitterPatterReleaseButton(ButtonEntity):
    _attr_should_poll = False
    _attr_icon = "mdi:lock-open-variant-outline"

    def __init__(self, thing):
        self.thing = thing
        self._attr_name = f"{thing} PitterPatter Release"
        self._attr_unique_id = f"{RELEASE_PREFIX}{thing}"
        self.entity_id = f"button.{thing}_pitterpatter_release"
        # The thing's own PitterPatter device, as sensor.CustomDistanceSensor describes it.
        self._attr_device_info = DeviceInfo(identifiers={("pitterpatter", thing)}, name=thing, manufacturer="PitterPatter",
                                            model="Tracked thing", configuration_url="homeassistant://pitterpatter")

    async def async_press(self):
        # Changes are for administrators (the action and the Live page's Release check too); an
        # automation, with no user, may.
        user_id = getattr(self._context, "user_id", None) if getattr(self, "_context", None) else None
        if user_id is not None:
            user = await self.hass.auth.async_get_user(user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(context=self._context)
        import_module(__package__).release_thing(self.hass, self.thing)


@callback
def ensure_release_buttons(hass, things):
    """A button for each thing in ``things`` that has none yet; O(things) lookups in steady state."""
    cache, add = hass.data.get("pitterpatter_buttons"), hass.data.get("pitterpatter_button_add")
    if cache is None or add is None:
        return
    new = [cache.setdefault(t, PitterPatterReleaseButton(t)) for t in things if t and t not in cache]
    if new:
        add(new, update_before_add=False)


async def async_setup_entry(hass, config_entry, async_add_entities):
    hass.data.setdefault("pitterpatter_buttons", {})
    hass.data["pitterpatter_button_add"] = async_add_entities
    from .sensor import things_with_sensors  # noqa: PLC0415
    ensure_release_buttons(hass, things_with_sensors(hass))
    return True
