"""Tests for ChamberHeaterService: a chamber heater read by the plugin itself."""

from types import SimpleNamespace
from unittest import mock

from octoprint_MaintenanceManagerProPlus.services.ChamberHeaterService import (
    ChamberHeaterService,
)


class FakeTracking:
    def __init__(self):
        self.states = []

    def processChamber(self, on):
        self.states.append(on)


class Clock:
    def __init__(self):
        self.time = 1000.0

    def __call__(self):
        return self.time

    def advance(self, seconds):
        self.time += seconds


KLIPPER = {"kind": "klipper", "name": "chamber_heater"}
PANDA = {"kind": "pandaBreath", "name": None}


def make(source):
    current = {"source": source}
    plugin = SimpleNamespace(_plugin_manager=mock.Mock())
    tracking = FakeTracking()
    clock = Clock()
    service = ChamberHeaterService(
        plugin, tracking, lambda: current["source"], clock=clock
    )
    return service, tracking, clock, current, plugin


def status(on, **extra):
    return {"kind": "status", "snapshot": {"connected": True, "heater_on": on, **extra}}


# ~~ Klipper


def test_a_klipper_heater_is_queried_by_name():
    service, _, _, current, _ = make(KLIPPER)
    assert service.klipperObjects() == {"heater_generic chamber_heater": ["target"]}

    current["source"] = PANDA
    assert service.klipperObjects() == {}
    current["source"] = {"kind": "printer"}
    assert service.klipperObjects() == {}


def test_a_klipper_heater_is_on_while_its_target_is_above_zero():
    service, tracking, _, _, _ = make(KLIPPER)

    service.noteKlipperStatus({"heater_generic chamber_heater": {"target": 45.0}})
    service.tick()
    service.noteKlipperStatus({"heater_generic chamber_heater": {"target": 0.0}})
    service.tick()

    assert tracking.states == [True, False]


def test_klippers_own_spelling_of_the_name_is_used():
    service, tracking, _, _, _ = make(KLIPPER)

    service.noteKlipperStatus(
        {"heater_generic Chamber_Heater": {"target": 45.0}},
        {"heater_generic chamber_heater": "heater_generic Chamber_Heater"},
    )
    service.tick()

    assert tracking.states == [True]


def test_a_missing_or_stale_klipper_status_is_unknown():
    service, tracking, clock, current, _ = make(KLIPPER)

    service.noteKlipperStatus({"heater_generic other": {"target": 45.0}})
    service.tick()
    service.noteKlipperStatus({"heater_generic chamber_heater": {"target": 45.0}})
    clock.advance(ChamberHeaterService.STALE + 1)
    service.tick()
    service.noteKlipperStatus({"heater_generic chamber_heater": {"target": 45.0}})
    service.noteKlipperStatus(None)
    service.tick()
    # A status read for another heater does not count for the one picked now.
    service.noteKlipperStatus({"heater_generic chamber_heater": {"target": 45.0}})
    current["source"] = {"kind": "klipper", "name": "dryer"}
    service.tick()

    assert tracking.states == [None, None, None, None]


def test_a_new_connection_forgets_klippers_status():
    service, tracking, _, _, _ = make(KLIPPER)
    service.noteKlipperStatus({"heater_generic chamber_heater": {"target": 45.0}})

    service.connected()
    service.tick()

    assert tracking.states == [None]


# ~~ Panda Breath plugin


def test_the_panda_breath_counts_while_it_works():
    service, tracking, _, _, _ = make(PANDA)

    service.onPluginMessage("pandabreath", status(True, mode="manual"))
    service.tick()
    service.onPluginMessage("pandabreath", status(True, mode="standby"))
    service.tick()
    service.onPluginMessage("pandabreath", status(False, mode="dry"))
    service.tick()

    assert tracking.states == [True, False, False]


def test_the_panda_breaths_auto_mode_follows_the_bed():
    service, tracking, _, _, _ = make(PANDA)
    service.onPluginMessage("pandabreath", status(True, mode="auto", filter_threshold=50))

    service.tick()
    service.noteTemperatures({"bed": {"actual": 40.0, "target": 60.0}})
    service.tick()
    service.noteTemperatures({"bed": {"actual": 55.0, "target": 60.0}})
    service.tick()

    assert tracking.states == [False, False, True]


def test_only_the_panda_breaths_status_messages_count():
    service, tracking, _, _, _ = make(PANDA)

    service.onPluginMessage("otherplugin", status(True, mode="manual"))
    service.onPluginMessage("pandabreath", {"kind": "frame", "frame": "x"})
    service.onPluginMessage("pandabreath", "garbage")
    service.onPluginMessage("pandabreath", {"kind": "status", "snapshot": None})
    service.tick()

    assert tracking.states == [None]


def test_a_stale_panda_breath_status_is_unknown():
    service, tracking, clock, _, _ = make(PANDA)
    service.onPluginMessage("pandabreath", status(True, mode="manual"))

    clock.advance(ChamberHeaterService.STALE + 1)
    service.tick()

    assert tracking.states == [None]


# ~~ sources


def test_a_chamber_heater_of_the_printer_is_not_handed_on_here():
    service, tracking, _, current, _ = make({"kind": "printer"})
    service.tick()
    assert tracking.states == []

    # Switching from a source read here closes its interval once.
    current["source"] = PANDA
    service.tick()
    current["source"] = {"kind": None}
    service.tick()
    service.tick()
    assert tracking.states == [None, None]


def test_a_failing_source_reads_as_none():
    service, tracking, _, _, _ = make(None)
    service._chamberHeater = mock.Mock(side_effect=RuntimeError("boom"))

    service.tick()

    assert service.klipperObjects() == {}
    assert tracking.states == []


def test_start_and_shutdown_register_the_receiver_and_book_the_end():
    service, tracking, _, _, plugin = make(PANDA)

    service.start()
    plugin._plugin_manager.register_message_receiver.assert_called_once_with(
        service.onPluginMessage
    )
    service.shutdown()
    plugin._plugin_manager.unregister_message_receiver.assert_called_once()
    assert tracking.states == [None]
    service.tick()
    assert tracking.states == [None]
