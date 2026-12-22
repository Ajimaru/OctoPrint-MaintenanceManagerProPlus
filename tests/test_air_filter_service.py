import threading
from unittest import mock

import pytest

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services.AirFilterService import (
    AirFilterService,
    FilterNotFound,
    FilterNotManual,
    FiltersReadOnly,
)


class FakeTracking:
    TRACKING_STATE_STOPPED = "stopped"

    def __init__(self):
        self.currentTrackingState = "stopped"
        self.readOnly = False
        self.states = []
        self.added = []
        self.removed = []
        self.forgotten = []
        self.pushes = 0
        self.republishes = 0

    def processFilterStates(self, on, readings=None):
        self.states.append((set(on), dict(readings or {})))

    def addFilter(self, filterId):
        self.added.append(filterId)

    def removeFilter(self, filterId):
        self.removed.append(filterId)

    def forgetFilterBase(self, filterId):
        self.forgotten.append(filterId)

    def requestPush(self):
        self.pushes += 1

    def republish(self):
        self.republishes += 1


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.saved = 0

    def get(self, path):
        return self.values.get(path[0])

    def set(self, path, value):
        self.values[path[0]] = value

    def save(self):
        self.saved += 1


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make(tmp_path, connected=True, apply=True):
    database = DatabaseManager(str(tmp_path), "K9")
    database.initialize()
    tracking = FakeTracking()
    plugin = mock.Mock()
    plugin._printer.current_connection = object() if connected else None
    plugin._settings = FakeSettings()
    plugin.setupService.apply.return_value = apply
    clock = FakeClock()
    service = AirFilterService(plugin, database, tracking, clock=clock)
    service.initialize()
    return service, tracking, plugin, clock


FIELDS = {"name": "HEPA", "place": "lid", "source": "manual", "ref": None}


def test_a_new_filter_is_stored_counted_and_applied(tmp_path):
    service, tracking, plugin, _ = make(tmp_path, apply=False)

    airFilter = service.create(FIELDS)

    assert airFilter["id"] == "1"
    assert tracking.added == ["1"]
    plugin.setupService.apply.assert_called_once_with()
    # The setup counted the same keys, so the browsers and MQTT are told directly.
    assert tracking.pushes == 1
    assert tracking.republishes == 1
    assert service.definitions()[0]["name"] == "HEPA"
    assert service.info() == [
        {
            "id": "1",
            "name": "HEPA",
            "place": "lid",
            "source": "manual",
            "ref": None,
            "manual": False,
            "running": False,
        }
    ]


def test_filters_are_loaded_again_after_a_restart(tmp_path):
    service, _, _, _ = make(tmp_path)
    service.create(FIELDS)

    again, _, _, _ = make(tmp_path)

    assert [entry["id"] for entry in again.definitions()] == ["1"]


def test_a_switched_filter_runs_and_survives_a_restart(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create(FIELDS)
    service.setActive(["filter:1"])

    assert service.setManual("1", True) is True
    assert service.setManual("1", True) is False
    # The switch ticks at once, so the time before it counts with the old state.
    assert tracking.states[-1] == ({"1"}, {})
    assert service.info()[0]["manual"] is True
    assert service.info()[0]["running"] is True

    again, tracking, _, _ = make(tmp_path)
    again.tick()
    assert tracking.states[-1] == ({"1"}, {})


def test_only_filters_switched_by_hand_take_the_switch(tmp_path):
    service, _, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "print"})

    with pytest.raises(FilterNotManual):
        service.setManual("1", True)
    with pytest.raises(FilterNotFound):
        service.setManual("9", True)


def test_the_tick_hands_on_the_running_counted_filters(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "name": "A", "source": "fan", "ref": "exhaust"})
    service.create({**FIELDS, "name": "B", "source": "heater", "ref": "chamber"})
    service.create({**FIELDS, "name": "C", "source": "print"})
    service.setActive(["filter:1", "filter:2"])
    tracking.currentTrackingState = "pause"
    service.noteFanSpeeds({"exhaust": 0.5})
    service.noteTemperatures({"chamber": {"actual": 40, "target": 50}})

    service.tick()

    assert tracking.states[-1] == ({"1", "2"}, {})
    assert tracking.pushes >= 1


def test_a_filter_of_the_print_stops_while_the_printer_is_idle(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "print"})
    service.setActive(["filter:1"])
    tracking.currentTrackingState = "pause"
    service.tick()
    assert tracking.states[-1] == ({"1"}, {})

    tracking.suspended = True
    service.tick()
    assert tracking.states[-1] == (set(), {})


def test_stale_inputs_count_as_missing(tmp_path):
    service, tracking, _, clock = make(tmp_path)
    service.create({**FIELDS, "source": "fan", "ref": "exhaust"})
    service.setActive(["filter:1"])
    service.noteFanSpeeds({"exhaust": 1.0})
    clock.now += AirFilterService.STALE + 1

    service.tick()

    assert tracking.states[-1] == (set(), {})


def test_without_a_printer_only_switched_filters_run(tmp_path):
    service, tracking, plugin, _ = make(tmp_path)
    service.create({**FIELDS, "name": "A", "source": "print"})
    service.create({**FIELDS, "name": "B"})
    service.setActive(["filter:1", "filter:2"])
    service.setManual("2", True)
    tracking.currentTrackingState = "tracking"
    plugin._printer.current_connection = None

    service.tick()

    assert tracking.states[-1] == ({"2"}, {})


def test_a_printer_counter_reading_is_handed_on_once(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "printerCounter"})
    service.setActive(["filter:1"])

    assert service.klipperObjects() == {"purifier": ["inner_fan_work_time"]}
    service.noteKlipperStatus(
        {"Purifier": {"inner_fan_work_time": 50355.7}}, {"purifier": "Purifier"}
    )
    service.tick()
    service.tick()

    assert tracking.states[-2] == (set(), {"1": 50355.7})
    assert tracking.states[-1] == (set(), {})


def test_klipper_objects_and_fans_are_read_only_for_counted_filters(tmp_path):
    service, _, _, _ = make(tmp_path)
    service.create({**FIELDS, "name": "A", "source": "pandaBreath"})
    service.create({**FIELDS, "name": "B", "source": "fan", "ref": "nevermore"})
    service.setActive([])

    assert service.klipperObjects() == {}
    assert service.sourceFanIds() == set()
    service.setActive(["filter:1", "filter:2"])
    assert set(service.klipperObjects()) == {"panda_breath"}
    assert service.sourceFanIds() == {"nevermore"}


def klipperPanda(connected=True, on=True):
    return {
        "panda_breath": {
            "connected": connected,
            "work_on": on,
            "work_mode": 1,
            "auto_filtertemp": 50,
        }
    }


def pluginPanda(on):
    snapshot = {"connected": True, "heater_on": on, "mode": "manual"}
    return {"kind": "status", "snapshot": snapshot}


def makePanda(tmp_path):
    service, tracking, _, clock = make(tmp_path)
    service.create({**FIELDS, "source": "pandaBreath"})
    service.setActive(["filter:1"])
    service.noteTemperatures({"bed": {"actual": 60.0, "target": 60}})
    return service, tracking, clock


@pytest.mark.parametrize("on", [True, False])
def test_klippers_panda_breath_state_wins_over_the_plugins(tmp_path, on):
    service, tracking, _ = makePanda(tmp_path)
    service.noteKlipperStatus(klipperPanda(on=on))
    service.tick()
    assert tracking.states[-1][0] == ({"1"} if on else set())

    # The plugin still reports the state from before Klipper switched.
    service.onPluginMessage("pandabreath", pluginPanda(not on), permissions=["STATUS"])
    service.tick()
    assert tracking.states[-1][0] == ({"1"} if on else set())


@pytest.mark.parametrize(
    "status",
    [
        None,
        {},
        {"panda_breath": dict.fromkeys(klipperPanda()["panda_breath"])},
        klipperPanda(connected=False, on=False),
    ],
    ids=["no answer", "not reported", "no such object", "no link to the device"],
)
def test_the_plugins_panda_breath_state_counts_without_klippers(tmp_path, status):
    service, tracking, _ = makePanda(tmp_path)
    service.noteKlipperStatus(status)
    service.onPluginMessage("pandabreath", pluginPanda(True))
    service.tick()
    assert tracking.states[-1][0] == {"1"}


def test_a_stale_klipper_state_leaves_the_panda_breath_to_the_plugin(tmp_path):
    service, tracking, clock = makePanda(tmp_path)
    service.noteKlipperStatus(klipperPanda(on=False))
    clock.now += AirFilterService.STALE + 1
    service.onPluginMessage("pandabreath", pluginPanda(True))
    service.tick()
    assert tracking.states[-1][0] == {"1"}


def test_the_message_receiver_takes_only_panda_breath_status(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "pandaBreath"})
    service.setActive(["filter:1"])
    running = {
        "kind": "status",
        "snapshot": {"connected": True, "heater_on": True, "mode": "manual"},
    }

    service.onPluginMessage("otherplugin", running)
    service.onPluginMessage(
        "pandabreath", {"kind": "frame", "snapshot": running["snapshot"]}
    )
    service.onPluginMessage("pandabreath", "garbage")
    service.onPluginMessage("pandabreath", {"kind": "status", "snapshot": None})
    service.tick()
    assert tracking.states[-1][0] == set()

    service.onPluginMessage("pandabreath", running)
    service.tick()
    assert tracking.states[-1][0] == {"1"}


def test_start_and_shutdown_register_the_receiver_and_book_the_end(tmp_path):
    service, tracking, plugin, _ = make(tmp_path)

    service.start()
    plugin._plugin_manager.register_message_receiver.assert_called_once_with(
        service.onPluginMessage
    )
    service.shutdown()
    plugin._plugin_manager.unregister_message_receiver.assert_called_once_with(
        service.onPluginMessage
    )
    assert tracking.states[-1] == (set(), {})
    count = len(tracking.states)
    service.tick()
    assert len(tracking.states) == count


def test_a_new_connection_forgets_what_the_printer_reported(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "fan", "ref": "exhaust"})
    service.setActive(["filter:1"])
    service.noteFanSpeeds({"exhaust": 1.0})

    service.connected()
    service.tick()

    assert tracking.states[-1] == (set(), {})


def test_switching_a_filter_off_forgets_its_printer_counter(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "printerCounter"})
    service.setActive(["filter:1"])
    service.setActive([])

    assert tracking.forgotten == ["1"]


def test_an_edit_keeps_the_time_and_a_new_source_forgets_the_counter(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "printerCounter"})

    service.update("1", {**FIELDS, "name": "Carbon", "source": "printerCounter"})
    assert tracking.forgotten == []
    changed = service.update("1", {**FIELDS, "name": "Carbon", "source": "manual"})

    assert changed["name"] == "Carbon"
    assert tracking.forgotten == ["1"]
    with pytest.raises(FilterNotFound):
        service.update("9", FIELDS)


def test_a_filter_left_off_by_hand_is_switched_off_with_another_source(tmp_path):
    service, _, _, _ = make(tmp_path)
    service.create(FIELDS)
    service.setManual("1", True)

    service.update("1", {**FIELDS, "source": "print"})

    assert service.get("1")["manualOn"] is False


def test_a_deleted_filter_goes_with_its_switch_setting(tmp_path):
    service, tracking, plugin, _ = make(tmp_path)
    service.create(FIELDS)
    plugin._settings.values["disabledCounters"] = ["filter:1", "fan:fan"]

    service.delete("1")

    assert service.definitions() == []
    assert tracking.removed == ["1"]
    assert plugin._settings.values["disabledCounters"] == ["fan:fan"]
    assert plugin._settings.saved == 1
    with pytest.raises(FilterNotFound):
        service.delete("1")


def test_nothing_is_stored_while_the_counters_are_read_only(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create(FIELDS)
    tracking.readOnly = True

    with pytest.raises(FiltersReadOnly):
        service.create(FIELDS)
    with pytest.raises(FiltersReadOnly):
        service.setManual("1", True)
    with pytest.raises(FiltersReadOnly):
        service.delete("1")


def test_inputs_and_ticks_from_several_threads(tmp_path):
    service, tracking, _, _ = make(tmp_path)
    service.create({**FIELDS, "source": "fan", "ref": "exhaust"})
    service.setActive(["filter:1"])

    def feed():
        for index in range(200):
            service.noteFanSpeeds({"exhaust": index % 2})
            service.noteTemperatures({"bed": {"actual": index, "target": 0}})
            service.onPluginMessage("pandabreath", {"kind": "status", "snapshot": {}})

    threads = [threading.Thread(target=feed) for _ in range(3)]
    threads += [threading.Thread(target=lambda: [service.tick() for _ in range(200)])]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(tracking.states) == 200
