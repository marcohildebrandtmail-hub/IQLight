"""Combining changes from two open windows."""

from __future__ import annotations

from custom_components.iqlight.merge import merge_edited

BASE = {
    "name": "Abend",
    "items": [1],
    "rooms": {"bad": {"motion_enabled": False}, "flur": {"motion_enabled": False}},
}


def _merge(edited: dict, current: dict) -> tuple[dict, list]:
    return merge_edited(BASE, {**BASE, **edited}, {**BASE, **current}, nested=("rooms",))


def test_changes_of_both_windows_survive() -> None:
    merged, conflicts = _merge({"name": "Besuch"}, {"items": [1, 2]})
    assert (merged["name"], merged["items"], conflicts) == ("Besuch", [1, 2], [])


def test_rules_are_compared_room_by_room() -> None:
    on = {"motion_enabled": True}
    off = {"motion_enabled": False}
    merged, conflicts = _merge(
        {"rooms": {"bad": on, "flur": off}}, {"rooms": {"bad": off, "flur": on}}
    )
    assert merged["rooms"] == {"bad": on, "flur": on}
    assert conflicts == []


def test_same_setting_in_both_windows_is_a_conflict() -> None:
    merged, conflicts = _merge(
        {"name": "Hier", "rooms": {"bad": {"motion_enabled": True}, "flur": BASE["rooms"]["flur"]}},
        {"name": "Dort", "rooms": {"flur": BASE["rooms"]["flur"]}},
    )
    assert conflicts == [("name",), ("rooms", "bad")]
    assert merged["name"] == "Hier"
    assert merged["rooms"]["bad"] == {"motion_enabled": True}


def test_same_change_twice_is_no_conflict() -> None:
    merged, conflicts = _merge({"name": "Besuch"}, {"name": "Besuch"})
    assert (merged["name"], conflicts) == ("Besuch", [])


def test_removed_rules_stay_removed() -> None:
    flur = {"flur": BASE["rooms"]["flur"]}
    assert _merge({"rooms": flur}, {})[0]["rooms"] == flur
    assert _merge({"name": "Neu"}, {"rooms": flur})[0]["rooms"] == flur


def test_tuples_of_the_server_equal_the_lists_of_the_browser() -> None:
    merged, conflicts = _merge({"items": [1, 2]}, {"items": (1,)})
    assert (merged["items"], conflicts) == ([1, 2], [])
