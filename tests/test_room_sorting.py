"""Exercise the runtime's atomic room-order update without a running HA instance."""

import ast
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from tests._ha_stub import load_submodule

models = load_submodule("models")
room_models = load_submodule("room_models")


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
