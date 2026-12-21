"""Exercise the runtime's atomic room-order update without a running HA instance."""

import ast
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from tests._ha_stub import load_submodule

models = load_submodule("models")
room_models = load_submodule("room_models")


def runtime_method(name, extra_globals=None):
    path = Path(__file__).resolve().parent.parent / "custom_components/iqlight/runtime.py"
    module = ast.parse(path.read_text(encoding="utf-8"))
    runtime = next(
        n for n in module.body if isinstance(n, ast.ClassDef) and n.name == "IQLightRuntime"
    )
    method = next(
        n
        for n in runtime.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    namespace = dict(extra_globals or {})
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


def reorder_method():
    path = Path(__file__).resolve().parent.parent / "custom_components/iqlight/runtime.py"
    module = ast.parse(path.read_text(encoding="utf-8"))
    runtime = next(
        n for n in module.body if isinstance(n, ast.ClassDef) and n.name == "IQLightRuntime"
    )
    method = next(
        n for n in runtime.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "reorder_rooms"
    )
    namespace = {}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)
    return namespace["reorder_rooms"]


class TestRoomSorting(IsolatedAsyncioTestCase):
    async def test_save_reload_and_concurrent_conflict(self):
        config = models.Configuration.from_dict(None)
        for name in ("Küche", "Flur", "HWR"):
            room = room_models.Room.from_dict({"name": name})
            config.rooms[room.id] = room
        initial = [r.id for r in config.ordered_rooms()]
        state = SimpleNamespace(
            config=config, store=SimpleNamespace(async_save=AsyncMock()), publish=lambda: None
        )
        reorder = reorder_method()
        await reorder(state, initial[::-1], initial)
        self.assertEqual([r.id for r in config.ordered_rooms()], initial[::-1])
        reloaded = models.Configuration.from_dict(config.to_dict())
        self.assertEqual([r.id for r in reloaded.ordered_rooms()], initial[::-1])
        with self.assertRaises(ValueError):
            await reorder(state, initial, initial)
        with self.assertRaises(ValueError):
            await reorder(state, initial[:1] * 3, initial[::-1])
        state.store.async_save.assert_awaited_once()

    async def test_failed_save_restores_order(self):
        config = models.Configuration.from_dict(None)
        for name in ("Küche", "Flur"):
            room = room_models.Room.from_dict({"name": name})
            config.rooms[room.id] = room
        initial = [r.id for r in config.ordered_rooms()]
        state = SimpleNamespace(
            config=config,
            store=SimpleNamespace(async_save=AsyncMock(side_effect=OSError())),
            publish=lambda: None,
        )
        with self.assertRaises(OSError):
            await reorder_method()(state, initial[::-1], initial)
        self.assertEqual([r.id for r in config.ordered_rooms()], initial)


class TestPartialModeFilter(IsolatedAsyncioTestCase):
    async def test_profile_items_limited_to_enabled_rooms(self):
        config = models.Configuration.from_dict(None)
        kueche = room_models.Room.from_dict(
            {"name": "Küche", "lights": ["light.kueche"], "area_id": "kueche"}
        )
        flur = room_models.Room.from_dict({"name": "Flur", "lights": ["light.flur"]})
        config.rooms[kueche.id] = kueche
        config.rooms[flur.id] = flur
        items = [
            models.ProfileItem(entity_id=eid, state="on")
            for eid in ("light.kueche", "light.flur", "light.kueche_spot", "light.garten")
        ]
        areas = {"light.kueche_spot": "kueche", "light.garten": "garten"}
        fake_reg = SimpleNamespace(async_get=lambda hass: None)
        flt = runtime_method(
            "_enabled_room_filter",
            {
                "ProfileItem": models.ProfileItem,
                "er": fake_reg,
                "dr": fake_reg,
                "_resolve_area_id": lambda eid, ent, dev: areas.get(eid),
                "expand_targets": lambda hass, lights: list(lights),
            },
        )
        state = SimpleNamespace(
            enabled=False,
            config=config,
            hass=None,
            rooms=SimpleNamespace(is_enabled=lambda rid: rid == kueche.id),
        )
        kept = [i.entity_id for i in flt(state, items)]
        self.assertEqual(kept, ["light.kueche", "light.kueche_spot"])
        state.enabled = True
        self.assertEqual(len(flt(state, items)), 4)
        state.enabled = False
        state.rooms = SimpleNamespace(is_enabled=lambda rid: False)
        self.assertEqual(flt(state, items), [])
