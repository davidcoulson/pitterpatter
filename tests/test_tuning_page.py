"""The table behind the Tuning page (tuning_page.PAGE) and what the panel is sent of it."""
import pytest

import sextant
from sextant import ws
from sextant.tuning_page import PAGE, add

ROWS = {key: row for rows in PAGE.values() for key, row in rows.items()}
UNGROUPED = {"median_window_class_secs", "floor_switch_class_secs", "floor_switch_class_margin", "floor_smoothing_class",
             "motion_hold_secs", "habit_margin_gain", "door_let_in_secs"}


def test_every_row_is_a_setting_and_in_one_group():
    assert len(ROWS) == sum(len(rows) for rows in PAGE.values())
    assert not set(ROWS) - set(sextant.TUNING_SPEC)
    for key, row in ROWS.items():
        assert row is None or (len(row) == 2 and all(isinstance(text, str) and text for text in row)), key


def test_a_setting_without_a_group_is_a_known_one():
    assert set(sextant.TUNING_SPEC) - set(ROWS) == UNGROUPED


def test_the_answer_is_in_the_page_order():
    sent = list(ws._tuning_spec_json(sextant.TUNING_SPEC))
    assert sent == list(ROWS) + [key for key in sextant.TUNING_SPEC if key not in ROWS]
    assert set(sent) == set(sextant.TUNING_SPEC)


def test_texts_are_sent_only_where_there_are_any():
    sent = ws._tuning_spec_json(sextant.TUNING_SPEC)
    default, _, low, high = sextant.TUNING_SPEC["zone_switch_secs"]
    assert sent["zone_switch_secs"] == {"default": default, "type": "float", "min": low, "max": high, "group": "Rooms",
                                        "label": "Room switch dwell (s)", "help": "held that long before the room changes"}
    assert sent["room_hold_secs"]["group"] == "Occupancy" and not {"label", "help"} & set(sent["room_hold_secs"])
    assert not {"group", "label", "help"} & set(sent["door_let_in_secs"])


def test_only_these_settings_have_no_text_yet():
    # A second row for a key in one group wins unseen: with None it would take the text away.
    assert {key for rows in PAGE.values() for key, text in rows.items() if text is None} == set("""
        wifi_confirm_secs person_log_hours room_hold_secs room_extended_secs room_sleep_hold_secs
        room_extended_hold_secs room_force_max_secs sleep_start_hour sleep_end_hour door_hold_max_secs
        door_settle_secs door_entry_grace_secs door_arrival_secs door_leave_secs door_floor_margin
        sensor_gone_secs sensor_stuck_secs""".split())


def _block(group, follows, *keys):
    return group, follows, {key: ((1.0, float, 0.0, 2.0), f"{key} label", f"{key} help") for key in keys}


@pytest.mark.parametrize("follows, order", [("a", ["a", "x", "y", "b"]), ("", ["x", "y", "a", "b"]), (None, ["a", "b", "x", "y"]), ("gone", ["a", "b", "x", "y"])])
def test_a_block_goes_after_the_setting_it_names_or_at_the_end(follows, order):
    spec, page = {"a": (True, bool), "b": (True, bool)}, {"One": {"a": None, "b": ("B", "b help")}, "Two": {}}
    add(spec, [_block("One", follows, "x", "y")], page)
    assert list(page["One"]) == order and list(page) == ["One", "Two"]
    assert page["One"]["x"] == ("x label", "x help") and page["One"]["b"] == ("B", "b help")
    assert spec == {"a": (True, bool), "b": (True, bool), "x": (1.0, float, 0.0, 2.0), "y": (1.0, float, 0.0, 2.0)}


def test_a_setting_may_come_without_a_text():
    page = {"One": {}}
    add({}, [("One", None, {"x": ((1.0, float, 0.0, 2.0), None, None)})], page)
    assert page == {"One": {"x": None}}


def test_a_group_not_in_the_table_comes_after_the_others():
    page = {"One": {"a": None}}
    add({}, [_block("New", None, "x")], page)
    assert page == {"One": {"a": None}, "New": {"x": ("x label", "x help")}} and list(page) == ["One", "New"]


def test_a_setting_there_already_is_refused_and_nothing_is_added():
    spec, page = {"a": (True, bool)}, {"One": {"a": None}}
    with pytest.raises(ValueError, match="'a'"):
        add(spec, [_block("One", None, "x"), _block("One", None, "a")], page)
    assert spec == {"a": (True, bool)} and page == {"One": {"a": None}}


def test_a_setting_declared_by_two_blocks_is_refused_and_nothing_is_added():
    spec, page = {}, {"One": {}, "Two": {}}
    with pytest.raises(ValueError, match="'x'"):
        add(spec, [_block("One", None, "x"), _block("Two", None, "x")], page)
    assert spec == {} and page == {"One": {}, "Two": {}}


def test_the_package_executed_again_over_the_same_table_changes_nothing():
    """A failed import leaves tuning_page loaded, and the next one starts with a new TUNING_SPEC."""
    page = {"One": {"a": None, "b": None}}
    blocks = [_block("One", None, "v"), _block("One", None, "r", "s"), _block("One", "a", "w")]
    for _ in range(2):
        spec = {"a": (True, bool), "b": (True, bool)}
        add(spec, blocks, page)
        assert list(page["One"]) == ["a", "w", "b", "v", "r", "s"] and set(spec) == set(page["One"])


def test_the_groups_settings_keep_their_place_and_range():
    floors = list(PAGE["Floors"])
    assert floors[floors.index("wifi_floor_weight") - 1] == "floor_proximity_near_m"
    ranges = {key: sextant.TUNING_SPEC[key] for key in ["wifi_floor_weight", *PAGE["Robots and mmWave"]]}
    assert list(ranges.items()) == [
        ("wifi_floor_weight", (0.25, float, 0.0, 1.0)),
        ("robot_poll_secs", (30.0, float, 10.0, 600.0)),
        ("mmwave_fusion", (True, bool)),
        ("mmwave_auto_pins", (True, bool)),
        ("mmwave_rooms", (True, bool)),
        ("mmwave_pair_m", (1.5, float, 0.3, 5.0)),
        ("mmwave_merge_m", (0.8, float, 0.2, 2.0)),
        ("mmwave_tick_s", (0.5, float, 0.2, 15.0)),
        ("mmwave_verify_s", (2.0, float, 0.0, 30.0)),
        ("mmwave_hold_s", (10.0, float, 0.0, 3600.0))]
