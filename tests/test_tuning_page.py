"""The table behind the Tuning page (tuning_page.PAGE) and what the panel is sent of it."""
import pytest

import pitterpatter
from pitterpatter import ws
from pitterpatter.tuning_page import PAGE, add

ROWS = {key: row for rows in PAGE.values() for key, row in rows.items()}


def test_every_row_is_a_setting_and_in_one_group():
    assert len(ROWS) == sum(len(rows) for rows in PAGE.values())
    assert not set(ROWS) - set(pitterpatter.TUNING_SPEC)
    for key, row in ROWS.items():
        assert row is not None and (len(row) == 2 and all(isinstance(text, str) and text for text in row)), key


def test_every_setting_is_in_a_group():
    assert set(pitterpatter.TUNING_SPEC) == set(ROWS)


def test_the_answer_is_in_the_page_order():
    sent = list(ws._tuning_spec_json(pitterpatter.TUNING_SPEC))
    assert sent == list(ROWS) + [key for key in pitterpatter.TUNING_SPEC if key not in ROWS]
    assert set(sent) == set(pitterpatter.TUNING_SPEC)


def test_texts_are_sent_with_the_setting():
    sent = ws._tuning_spec_json(pitterpatter.TUNING_SPEC)
    default, _, low, high = pitterpatter.TUNING_SPEC["zone_switch_secs"]
    assert sent["zone_switch_secs"] == {"default": default, "type": "float", "min": low, "max": high, "group": "Rooms",
                                        "label": "Room switch dwell (s)", "help": "held that long before the room changes"}


def test_a_list_of_classes_is_sent_as_one():
    sent = ws._tuning_spec_json(pitterpatter.TUNING_SPEC)["shadow_classes"]
    assert sent["type"] == "list" and sent["default"] == ["cat", "dog", "phone", "watch", "robot"] and not {"min", "choices"} & set(sent)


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
