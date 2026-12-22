"""Modes and rooms in the IQLight actions: dropdowns in the editor, names as input."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase

from tests._ha_stub import load_submodule

models = load_submodule("models")
room_models = load_submodule("room_models")
service_fields = load_submodule("service_fields")


class FakeHass:
    def __init__(self) -> None:
        self.service_schemas: dict = {}
        self.events: list[str] = []
        self.bus = SimpleNamespace(
            async_fire=lambda _event, data: self.events.append(data["service"])
        )

    async def async_add_executor_job(self, func, *args):
        return func(*args)

    def field(self, service: str, field: str) -> dict:
        return self.service_schemas[("iqlight", service)]["fields"][field]

    def labels(self, service: str, field: str) -> list[str]:
        select = self.field(service, field)["selector"]["select"]
        return [option["label"] for option in select["options"]]


class ServiceFieldTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.config = models.Configuration.from_dict(None)
        self.hass = FakeHass()
        self.listeners: list = []

    async def _setup(self) -> None:
        await service_fields.async_setup_service_fields(
            self.hass, lambda: self.config, self._subscribe
        )

    def _subscribe(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    def _publish(self) -> None:
        self.hass.events.clear()
        for listener in self.listeners:
            listener()

    def _add_room(self, name: str, **raw) -> None:
        room = room_models.Room.from_dict({"name": name, **raw})
        self.config.rooms[room.id] = room

    async def test_modes_are_offered_by_name_in_iqlight_order(self) -> None:
        await self._setup()
        options = self.hass.field("activate_profile", "profile_id")["selector"]["select"]
        self.assertEqual(options["mode"], "dropdown")
        self.assertEqual(
            options["options"],
            [{"value": p.id, "label": p.name} for p in self.config.ordered_profiles()],
        )
        # The rest of the action stays as services.yaml describes it.
        schema = self.hass.service_schemas[("iqlight", "activate_profile")]
        self.assertEqual(schema["name"], "Modus aktivieren")
        self.assertIn("number", schema["fields"]["transition"]["selector"])

    async def test_new_renamed_and_deleted_modes_reach_the_dropdown(self) -> None:
        await self._setup()
        self.config.profiles["alles_aus"] = models.LightProfile.from_dict(
            {"id": "alles_aus", "name": "Alles aus", "sort_order": 999}
        )
        self._publish()
        self.assertEqual(self.hass.events, ["activate_profile"])
        self.assertEqual(self.hass.labels("activate_profile", "profile_id")[-1], "Alles aus")

        self.config.profiles["alles_aus"].name = "Haus verlassen"
        self._publish()
        self.assertEqual(self.hass.labels("activate_profile", "profile_id")[-1], "Haus verlassen")

        del self.config.profiles["alles_aus"]
        self._publish()
        self.assertNotIn("Haus verlassen", self.hass.labels("activate_profile", "profile_id"))

    async def test_publish_without_changes_does_nothing(self) -> None:
        await self._setup()
        self._publish()
        self.assertEqual(self.hass.events, [])

    async def test_rooms_stay_a_text_field_until_there_is_one(self) -> None:
        await self._setup()
        self.assertIn("text", self.hass.field("pause_room", "room_id")["selector"])
        self._add_room("Küche")
        self._add_room("Nur Automationen", automation_room=True)
        self._publish()
        self.assertEqual(self.hass.events, ["pause_room", "resume_room"])
        for service in ("pause_room", "resume_room"):
            self.assertEqual(self.hass.labels(service, "room_id"), ["Küche"])


class IdFromInputTests(TestCase):
    def setUp(self) -> None:
        self.modes = {
            pid: models.LightProfile.from_dict({"id": pid, "name": name})
            for pid, name in {
                "iqalarm": "IQAlarm kein Licht",
                "party": "Party",
                "party_2": "party",
            }.items()
        }

    def test_id_name_and_name_typed_differently(self) -> None:
        for text in ("iqalarm", "IQAlarm kein Licht", "IQ Alarm kein Licht", "iqalarm keinlicht "):
            self.assertEqual(service_fields.id_from_input(self.modes, text), "iqalarm")

    def test_exact_name_wins_and_an_ambiguous_one_is_refused(self) -> None:
        self.assertEqual(service_fields.id_from_input(self.modes, "Party"), "party")
        with self.assertRaisesRegex(ValueError, "nicht eindeutig"):
            service_fields.id_from_input(self.modes, "PARTY")

    def test_unknown_name_is_left_for_the_caller(self) -> None:
        self.assertEqual(service_fields.id_from_input(self.modes, "Urlaub"), "Urlaub")
