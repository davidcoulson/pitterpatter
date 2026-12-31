"""Setup points PitterPatter's dashboard resources at the running version's path."""
import asyncio
import types

import pitterpatter


class _Resources:
    def __init__(self, items):
        self.items = {i["id"]: dict(i) for i in items}
        self.loaded = False   # as Home Assistant's: nothing to list before the first async_get_info

    async def async_get_info(self):
        self.loaded = True
        return {"resources": len(self.items)}

    def async_items(self):
        return list(self.items.values()) if self.loaded else []

    async def async_update_item(self, item_id, updates):
        self.items[item_id].update(updates)

    async def async_delete_item(self, item_id):
        del self.items[item_id]


def test_card_resources_follow_the_running_version(hass, monkeypatch):
    monkeypatch.setattr(pitterpatter, "_CODE_VERSION", "9.9.9")
    res = _Resources([
        {"id": "a", "type": "module", "url": "/pitterpatter/v/1.0/pitterpatter-where-card.js"},
        {"id": "b", "type": "module", "url": "/pitterpatter/pitterpatter-room-chip.js?v=3"},
        {"id": "c", "type": "module", "url": "/pitterpatter/v/1.0/no-such-file.js"},       # not ours: left alone
        {"id": "d", "type": "module", "url": "/hacsfiles/mushroom/mushroom.js"},
        {"id": "e", "type": "module", "url": "/pitterpatter/v/9.9.9/pitterpatter-conditional-card.js"},
    ])
    hass.data["lovelace"] = types.SimpleNamespace(resources=res)
    asyncio.run(pitterpatter._bump_card_resources(hass))
    assert {k: v["url"] for k, v in res.items.items()} == {
        "a": "/pitterpatter/v/9.9.9/pitterpatter-where-card.js",
        "b": "/pitterpatter/v/9.9.9/pitterpatter-room-chip.js",
        "c": "/pitterpatter/v/1.0/no-such-file.js",
        "d": "/hacsfiles/mushroom/mushroom.js",
        "e": "/pitterpatter/v/9.9.9/pitterpatter-conditional-card.js",
    }


def test_a_missing_script_is_not_logged_as_an_error(caplog):
    """The view needs no login: anybody could fill the log with it."""
    async def run(function, *args):
        return function(*args)

    request = types.SimpleNamespace(app={"hass": types.SimpleNamespace(async_add_executor_job=run)})
    answer = asyncio.run(pitterpatter.PitterPatterFrontendView().get(request, "no-such-file.js", "1.0"))
    assert answer.status == 404 and not [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]


def test_yaml_resources_and_no_lovelace_are_left_alone(hass):
    asyncio.run(pitterpatter._bump_card_resources(hass))   # no lovelace data: nothing to do, no error
    hass.data["lovelace"] = types.SimpleNamespace(resources=types.SimpleNamespace(async_items=lambda: []))
    asyncio.run(pitterpatter._bump_card_resources(hass))   # YAML mode has no async_update_item


def test_the_core_s_own_cat_board_resource_goes_with_its_file(hass, monkeypatch):
    """The card is PitterPatter: Pets Toybox's now, which loads it itself: the core's resource would name a file that is gone."""
    monkeypatch.setattr(pitterpatter, "_CODE_VERSION", "9.9.9")
    assert not (pitterpatter.FRONTEND_PATH / "pitterpatter-cat-board.js").exists()
    res = _Resources([
        {"id": "a", "type": "module", "url": "/pitterpatter/v/1.0/pitterpatter-where-card.js"},
        {"id": "b", "type": "module", "url": "/pitterpatter/v/1.0/pitterpatter-cat-board.js"},
        {"id": "c", "type": "module", "url": "/pitterpatter/pitterpatter-cat-board.js?v=2"},
        {"id": "d", "type": "module", "url": "/pitterpatter/v/9.9.9/pitterpatter-room-chip.js"},
        {"id": "e", "type": "module", "url": "/local/pitterpatter-cat-board.js"},                              # not the core's
        {"id": "f", "type": "module", "url": "/pitterpatter_pets_toybox/1.0/pitterpatter-pets-toybox.js"},          # nor this
    ])
    hass.data["lovelace"] = types.SimpleNamespace(resources=res)
    asyncio.run(pitterpatter._bump_card_resources(hass))
    assert {k: v["url"] for k, v in res.items.items()} == {
        "a": "/pitterpatter/v/9.9.9/pitterpatter-where-card.js", "d": "/pitterpatter/v/9.9.9/pitterpatter-room-chip.js",
        "e": "/local/pitterpatter-cat-board.js", "f": "/pitterpatter_pets_toybox/1.0/pitterpatter-pets-toybox.js"}


def test_a_yaml_cat_board_resource_is_left_and_named_in_the_log(hass, caplog):
    items = [{"type": "module", "url": "/pitterpatter/v/1.0/pitterpatter-cat-board.js"}, {"type": "module", "url": "/pitterpatter/v/1.0/pitterpatter-where-card.js"}]
    hass.data["lovelace"] = types.SimpleNamespace(resources=types.SimpleNamespace(async_items=lambda: items))
    with caplog.at_level("WARNING"):
        asyncio.run(pitterpatter._bump_card_resources(hass))
    assert len(items) == 2
    assert [r.levelname for r in caplog.records] == ["WARNING"] and "/pitterpatter/v/1.0/pitterpatter-cat-board.js" in caplog.text
