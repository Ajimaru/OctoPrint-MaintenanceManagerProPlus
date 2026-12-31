"""Tests for PrinterSetupService: reading the connectors, storing and applying the
setup."""

import dataclasses
import enum
import logging
from concurrent.futures import Future
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from test_printer_setup import A1MINI_PROFILE, K9_PROFILE, U1_PROFILE, U1_SETTINGS

from octoprint_MaintenanceManagerProPlus.services.PrinterSetupService import (
    PrinterSetupService,
)
from octoprint_MaintenanceManagerProPlus.utils import moonraker as moonraker_module


class FakeSettings:
    def __init__(self, values=None, globals_=None):
        self.values = values or {}
        self.globals = globals_ or {}

    def get(self, path):
        return self.values.get(path[0])

    def global_get(self, path):
        return self.globals.get(tuple(path))


class FakeDatabase:
    def __init__(self, stored=None):
        self.stored = stored
        self.saved = []

    def loadPrinterSetup(self):
        return self.stored

    def savePrinterSetup(self, facts, detectedAt):
        self.saved.append((facts, detectedAt))


class FakePlugin:
    def __init__(
        self, profile, connection=None, firmware=None, settings=None, plugins=None
    ):
        self._printer = SimpleNamespace(
            current_connection=connection, firmware_info=firmware
        )
        self._printer_profile_manager = mock.Mock()
        self._printer_profile_manager.get_current_or_default.return_value = profile
        self._settings = settings or FakeSettings()
        self._plugin_manager = mock.Mock()
        self._plugin_manager.get_plugin_info.side_effect = lambda key: (
            plugins or {}
        ).get(key)
        self.changes = []

    def on_counters_changed(self, active):
        self.changes.append(active)


def moonraker(settings=U1_SETTINGS):
    configfile = SimpleNamespace(settings=settings)
    return SimpleNamespace(
        connector="moonraker",
        name="Klipper (Moonraker)",
        _client=SimpleNamespace(_current_configfile=configfile),
        connection_parameters={"host": "192.0.2.10", "port": 7125, "apikey": "key"},
    )


class PrinterModel(enum.Enum):
    A1_MINI = "a1_mini"


class AMSModel(enum.IntEnum):
    AMS_LITE = 2


@dataclasses.dataclass
class Capabilities:
    has_ams: bool = False
    has_air_filtration: bool = False
    has_dual_extruder: bool = False


def bambu(ams=(), hasAms=None, existBits=None):
    state = SimpleNamespace(ams_units=[SimpleNamespace(model=model) for model in ams])
    if existBits is not None:
        state.ams_exist_bits = existBits
    client = SimpleNamespace(
        config=SimpleNamespace(
            printer_model=PrinterModel.A1_MINI,
            capabilities=Capabilities(has_ams=bool(ams) if hasAms is None else hasAms),
        ),
        printer_state=state,
    )
    return SimpleNamespace(connector="bambu", name="Bambu (local)", _client=client)


def make(profile=U1_PROFILE, connection=None, **kwargs):
    database = kwargs.pop("database", FakeDatabase())
    countsToolChanges = kwargs.pop("countsToolChanges", None)
    plugin = FakePlugin(profile, connection, **kwargs)
    service = PrinterSetupService(
        plugin,
        database,
        logging.getLogger("test.setup"),
        sleep=lambda seconds: None,
        countsToolChanges=countsToolChanges,
    )
    return service, plugin, database


def test_initialize_applies_the_stored_setup():
    stored = {
        "facts": {"connector": "bambu"},
        "detectedAt": datetime(2026, 11, 30, 12, 0),
    }
    service, plugin, _ = make(A1MINI_PROFILE, database=FakeDatabase(stored))

    service.initialize()

    assert service.facts() == {"connector": "bambu"}
    assert plugin.changes == [
        [
            "printTime",
            "powerOnTime",
            "prints",
            "axisX",
            "axisY",
            "axisZ",
            "heater:tool0",
            "extrusion",
            "heater:bed",
        ]
    ]
    assert service.countedHeaters() == {"tool0", "bed"}


def test_without_a_stored_setup_everything_of_the_profile_counts():
    service, plugin, _ = make(K9_PROFILE)

    service.initialize()

    assert "axisX" in plugin.changes[0]
    assert service.activeCounters() == plugin.changes[0]


def test_apply_tells_the_plugin_only_about_changes():
    service, plugin, _ = make(K9_PROFILE)
    service.initialize()

    assert service.apply() is False
    plugin._settings.values["disabledCounters"] = ["axisZ"]
    assert service.apply() is True
    assert "axisZ" not in plugin.changes[-1]
    assert len(plugin.changes) == 2


def test_detect_reads_klipper_from_the_moonraker_connector():
    service, plugin, database = make(U1_PROFILE, moonraker())
    service.initialize()

    facts = service.detect()

    assert facts["connector"] == "moonraker"
    assert facts["connectorName"] == "Klipper (Moonraker)"
    assert facts["kinematics"]["value"] == "corexy"
    assert facts["tools"] == 4
    assert facts["complete"] is True
    assert database.saved[-1][0] == facts
    # The payload says what the printer reports about its heated bed.
    assert service.payload()["heatedBedDetected"] is facts.get("heatedBed")
    assert service.payload()["toolsDetected"] == 4
    assert plugin.changes[-1] == [
        "printTime",
        "powerOnTime",
        "prints",
        "axisX",
        "axisY",
        "axisZ",
        "motor:a",
        "motor:b",
        "heater:tool0",
        "extrusion",
        "toolChanges:tool0",
        "heater:tool1",
        "extrusion:tool1",
        "toolChanges:tool1",
        "heater:tool2",
        "extrusion:tool2",
        "toolChanges:tool2",
        "heater:tool3",
        "extrusion:tool3",
        "toolChanges:tool3",
        "heater:bed",
        "heater:chamber",
        "fan:fan",
        "fan:e0_nozzle_fan",
        "fan:e1_fan",
        "fan:e1_nozzle_fan",
    ]
    assert [fan["id"] for fan in service.countedFans()] == [
        "fan",
        "e0_nozzle_fan",
        "e1_fan",
        "e1_nozzle_fan",
    ]


def test_the_tool_changes_say_whether_the_connected_printer_counts_them():
    def note(service):
        parts = service.payload()["parts"]
        counters = {entry["key"]: entry for part in parts for entry in part["counters"]}
        return counters["toolChanges:tool0"]["note"]

    connection = moonraker()
    counting = []
    service, _, database = make(
        connection=connection, countsToolChanges=lambda printer: printer in counting
    )
    service.detect()
    assert note(service) == "printFile"

    counting.append(connection)
    assert note(service) == "printerCounter"
    # It is asked for anew each time and not part of what is stored.
    assert "toolChangeCounter" not in service.facts()
    assert "toolChangeCounter" not in database.saved[-1][0]

    service, _, _ = make(connection=connection)
    service.detect()
    assert note(service) == "printFile"


def test_detect_asks_moonraker_when_the_connector_has_no_configuration(monkeypatch):
    connection = moonraker(settings={})
    response = mock.Mock()
    response.json.return_value = {
        "result": {"status": {"configfile": {"settings": U1_SETTINGS}}}
    }
    request = mock.Mock(return_value=response)
    monkeypatch.setattr(moonraker_module.requests, "request", request)
    service, _, _ = make(U1_PROFILE, connection)

    facts = service.detect()

    assert facts["tools"] == 4
    assert request.call_args.args == (
        "post",
        "http://192.0.2.10:7125/printer/objects/query",
    )
    assert request.call_args.kwargs["headers"] == {"X-Api-Key": "key"}
    assert request.call_args.kwargs["json"] == {"objects": {"configfile": ["settings"]}}


def test_a_failing_moonraker_query_leaves_the_facts_incomplete(monkeypatch):
    monkeypatch.setattr(
        moonraker_module.requests, "request", mock.Mock(side_effect=OSError("down"))
    )
    service, _, _ = make(U1_PROFILE, moonraker(settings={}))

    facts = service.detect()

    assert facts["connector"] == "moonraker"
    assert not facts.get("complete")
    assert facts["kinematics"]["assumed"] is True


def test_detect_reads_the_bambu_connector():
    service, plugin, _ = make(A1MINI_PROFILE, bambu(ams=[AMSModel.AMS_LITE]))
    service.initialize()

    facts = service.detect()

    assert facts["model"] == "Bambu Lab A1 mini"
    assert facts["kinematics"]["value"] == "cartesian"
    assert facts["filamentChanger"] == {
        "value": "ams",
        "source": "printer",
        "detail": "AMS lite",
    }
    assert plugin.changes[-1] == [
        "printTime",
        "powerOnTime",
        "prints",
        "axisX",
        "axisY",
        "axisZ",
        "heater:tool0",
        "extrusion",
        "heater:bed",
        "filamentChanges",
        "fan:part",
        "fan:heatbreak",
    ]
    assert service.toolConfig() == (1, True)


def test_bambu_falls_back_to_the_firmware_model():
    connection = SimpleNamespace(connector="bambu", name="Bambu (local)")
    firmware = {"name": "Bambu", "data": {"model": "A1_MINI"}}
    service, _, _ = make(A1MINI_PROFILE, connection, firmware=firmware)

    facts = service.detect()

    assert facts["model"] == "Bambu Lab A1 mini"
    assert facts["firmware"] == "Bambu"


def test_serial_is_complete_once_the_firmware_reported_its_capabilities():
    connection = SimpleNamespace(connector="serial", name="Serial Connection")
    service, _, _ = make(K9_PROFILE, connection)
    assert service.detect()["complete"] is False

    service._plugin._printer.firmware_info = {
        "name": "Marlin 2.0.9",
        "data": {"MACHINE_TYPE": "3D Printer", "EXTRUDER_COUNT": "1"},
    }
    assert service.detect()["complete"] is False

    service._capabilities = {"CHAMBER_TEMPERATURE": False}
    facts = service.detect()
    assert facts["complete"] is True
    assert facts["firmware"] == "Marlin 2.0.9"
    assert facts["tools"] == 1
    assert facts["kinematics"]["value"] == "cartesian"
    assert facts["filamentChanger"]["value"] == "none"


def test_the_capability_report_reads_the_setup_again():
    service, _, _ = make(K9_PROFILE)
    service.detectSoon = mock.Mock()

    service.noteCapabilities({"CHAMBER_TEMPERATURE": 1, "EEPROM": 0})

    assert service._capabilities == {"CHAMBER_TEMPERATURE": True, "EEPROM": False}
    service.detectSoon.assert_called_once_with()


def test_detect_without_a_connection_keeps_the_stored_facts():
    stored = {
        "facts": {"connector": "bambu"},
        "detectedAt": datetime(2026, 11, 30, 12, 0),
    }
    service, _, database = make(A1MINI_PROFILE, database=FakeDatabase(stored))
    service.initialize()

    assert service.detect() is None
    assert service.facts() == {"connector": "bambu"}
    assert database.saved == []


def test_a_configured_panda_breath_plugin_is_found():
    plugins = {"pandabreath": SimpleNamespace(loaded=True)}
    settings = FakeSettings(
        globals_={("plugins", "pandabreath", "client_host"): "192.0.2.20"}
    )
    connection = SimpleNamespace(connector="serial", name="Serial Connection")
    service, _, _ = make(K9_PROFILE, connection, settings=settings, plugins=plugins)

    assert service.detect()["externalChamberHeater"]["source"] == "plugin"

    settings.globals = {}
    assert "externalChamberHeater" not in service.detect()
    settings.globals = {("plugins", "pandabreath", "transport"): "server"}
    assert service.detect()["externalChamberHeater"]["value"] == "pandaBreath"


def test_detect_soon_reads_until_the_facts_are_complete():
    connection = SimpleNamespace(connector="serial", name="Serial Connection")
    service, plugin, database = make(K9_PROFILE, connection)
    reads = []

    def sleep(seconds):
        reads.append(seconds)
        if len(reads) == 3:
            plugin._printer.firmware_info = {"name": "Marlin", "data": {}}
            service._capabilities = {}

    service._sleep = sleep
    service.detectSoon().join(5)

    assert len(reads) == 3
    assert database.saved[-1][0]["complete"] is True


def test_a_new_connect_stops_the_reads_of_the_last_one():
    connection = SimpleNamespace(connector="serial", name="Serial Connection")
    service, _, database = make(K9_PROFILE, connection)

    def sleep(seconds):
        # Another connect while this one waits.
        service._generation += 1

    service._sleep = sleep
    service.detectSoon().join(5)

    assert database.saved == []


def test_payload_for_the_settings_tab(monkeypatch):
    # The purifier count is asked for over HTTP here, which is down.
    monkeypatch.setattr(
        moonraker_module.requests, "request", mock.Mock(side_effect=OSError("down"))
    )
    plugins = {"pandabreath": SimpleNamespace(loaded=True)}
    settings = FakeSettings(
        {"disabledCounters": ["heater:tool3"]},
        {("plugins", "pandabreath", "client_host"): "192.0.2.20"},
    )
    service, _, _ = make(U1_PROFILE, moonraker(), settings=settings, plugins=plugins)
    service.detect()

    payload = service.payload({"heater:tool3": 1})

    assert payload["connected"] is True
    assert payload["connector"] == "moonraker"
    assert payload["model"] == "Snapmaker U1"
    assert payload["profile"]["name"] == "U1"
    assert payload["profile"]["tools"] == 4
    assert isinstance(payload["detectedAt"], float)
    assert payload["chamberHeater"]["value"] == "klipper:panda_breath"
    assert payload["chamberHeater"]["external"] is True
    assert payload["properties"]["externalChamberHeater"]["plugin"] is True
    assert payload["fans"][0]["id"] == "fan"
    assert payload["fans"][0]["role"] == "part"
    tool3 = [part for part in payload["parts"] if part["key"] == "tool3"][0]
    assert tool3["counters"][0] == {
        "key": "heater:tool3",
        "available": True,
        "reason": None,
        "note": None,
        "defaultOn": True,
        "enabled": False,
        "tasks": 1,
    }
    assert payload["warnings"] == []


def test_a_further_serial_fan_is_detected_and_kept(monkeypatch):
    import threading

    connection = SimpleNamespace(connector="serial", name="Serial Connection")
    database = FakeDatabase()
    service, plugin, _ = make(
        K9_PROFILE, connection, firmware={"name": "Marlin", "data": {}}, database=database
    )
    started = []
    monkeypatch.setattr(
        threading.Thread, "start", lambda thread: started.append(thread) or thread.run()
    )

    assert service.noteSerialFan(2) is True
    assert service.noteSerialFan(2) is False
    assert service.noteSerialFan(0) is False

    assert len(started) == 1
    facts = database.saved[-1][0]
    assert facts["fanIndices"] == [2]
    assert [fan["id"] for fan in service.fans()] == ["fan0", "hotend0", "fan2"]
    # Off by default: listed, not counted.
    assert [fan["id"] for fan in service.countedFans()] == ["fan0", "hotend0"]

    stored = FakeDatabase({"facts": facts, "detectedAt": None})
    restarted, _, _ = make(K9_PROFILE, connection, database=stored)
    restarted.initialize()
    assert [fan["id"] for fan in restarted.fans()] == ["fan0", "hotend0", "fan2"]


def test_switched_on_fans_come_from_the_settings():
    connection = SimpleNamespace(connector="serial", name="Serial Connection")
    settings = FakeSettings(
        {"enabledCounters": ["fan:fan2"], "disabledCounters": ["fan:hotend0"]}
    )
    stored = {"facts": {"connector": "serial", "fanIndices": [2]}, "detectedAt": None}
    service, _, _ = make(
        K9_PROFILE, connection, settings=settings, database=FakeDatabase(stored)
    )
    service.initialize()

    assert [fan["id"] for fan in service.countedFans()] == ["fan0", "fan2"]


def test_a_new_motor_model_alone_is_handed_on():
    service, plugin, _ = make(U1_PROFILE, moonraker())
    service.initialize()
    service.detect()
    assert service.motorModel() == "corexy"
    changes = len(plugin.changes)

    # Same counters, other motors: CoreXZ instead of CoreXY.
    with service._lock:
        service._facts["kinematics"] = {
            **service._facts["kinematics"],
            "detail": "corexz",
        }
    assert service.apply() is True
    assert service.motorModel() == "corexz"
    assert len(plugin.changes) == changes + 1


# ~~ air filters


FILTERS = [
    {"id": "1", "name": "Purifier", "place": "", "source": "printerCounter", "ref": None},
]


def test_the_air_filters_are_counted_with_the_setup():
    service, plugin, _ = make(K9_PROFILE)
    filters = []
    service._filters = lambda: list(filters)
    service.apply()

    filters.extend(FILTERS)
    assert service.apply() is True
    assert "filter:1" in plugin.changes[-1]


def test_a_failing_filter_list_counts_no_filters():
    service, plugin, _ = make(K9_PROFILE)

    def fail():
        raise RuntimeError("boom")

    service._filters = fail
    service.apply()

    assert not any(key.startswith("filter:") for key in plugin.changes[-1])


def test_the_payload_offers_sources_suggestions_and_the_purifier_count(monkeypatch):
    def call_method(method, params=None):
        future = Future()
        future.set_result({"status": {"purifier": {"inner_fan_work_time": 50355.7}}})
        return future

    connection = moonraker()
    connection._client.call_method = call_method
    service, _, _ = make(U1_PROFILE, connection)
    service._filters = lambda: list(FILTERS)
    service.detect()

    payload = service.payload()

    filters = payload["airFilters"]
    assert filters["filters"] == FILTERS
    assert filters["choices"]["printerCounter"] is True
    assert [entry["kind"] for entry in filters["suggestions"]] == ["pandaBreath"]
    assert filters["printerCounterSeconds"] == 50355.7
    assert payload["parts"][-1]["key"] == "airFilter"
    assert payload["parts"][-1]["counters"][0]["key"] == "filter:1"


def test_without_a_purifier_its_count_is_not_asked_for():
    service, _, _ = make(K9_PROFILE, SimpleNamespace(connector="serial"))

    assert service.payload()["airFilters"]["printerCounterSeconds"] is None


def test_a_chamber_heater_read_by_name_is_left_out_of_the_temperatures():
    service, _, _ = make(U1_PROFILE, moonraker())
    service.initialize()
    service.detect()

    assert service.chamberHeater()["kind"] == "klipper"
    assert service.chamberHeater()["name"] == "panda_breath"
    assert "heater:chamber" in service.activeCounters()
    assert "chamber" not in service.countedHeaters()
    assert "bed" in service.countedHeaters()


def test_the_printers_own_chamber_heater_counts_from_the_temperatures():
    connection = SimpleNamespace(connector="serial", name="Serial Connection")
    service, _, _ = make({**K9_PROFILE, "heatedChamber": True}, connection)
    service.initialize()
    service.detect()

    assert service.chamberHeater()["kind"] == "printer"
    assert "chamber" in service.countedHeaters()


def test_a_switched_off_chamber_counter_is_read_nowhere():
    settings = FakeSettings({"disabledCounters": ["heater:chamber"]})
    service, _, _ = make(U1_PROFILE, moonraker(), settings=settings)
    service.initialize()
    service.detect()

    assert service.chamberHeater()["kind"] is None
    assert "chamber" not in service.countedHeaters()


def test_picking_another_chamber_heater_applies_the_setup_anew():
    settings = FakeSettings({"setupOverrides": {"chamberHeater": "auto"}})
    service, plugin, _ = make(K9_PROFILE, None, settings=settings)
    service.initialize()
    before = len(plugin.changes)
    assert service.chamberHeater()["kind"] is None

    settings.values["setupOverrides"] = {"chamberHeater": "printer"}
    assert service.apply() is True
    assert len(plugin.changes) == before + 1
    assert service.chamberHeater()["kind"] == "printer"
    assert "chamber" in service.countedHeaters()


def test_bambu_ams_data_without_an_attached_unit_is_no_filament_changer():
    # The printer sends its AMS block without an AMS too, which sets has_ams.
    service, plugin, _ = make(A1MINI_PROFILE, bambu(hasAms=True, existBits=0))
    service.initialize()

    facts = service.detect()

    assert facts["filamentChanger"] == {
        "value": "none",
        "source": "printer",
        "detail": None,
    }
    assert "filamentChanger" not in {part["key"] for part in service.payload()["parts"]}
    assert service.hasFilamentChanger() is False
    # Without one, each unloading is a filament change.
    assert service.countsUnloading() is True
    assert "filamentChanges" in plugin.changes[-1]


def test_bambu_counts_attached_units_from_their_mask():
    service, _, _ = make(A1MINI_PROFILE, bambu(hasAms=True, existBits="1"))
    service.initialize()

    assert service.detect()["filamentChanger"]["value"] == "ams"
    for bits, expected in (
        (0, 0),
        (5, 2),
        ("3", 2),
        ("zz", None),
        (-1, None),
        (True, None),
    ):
        state = SimpleNamespace(ams_exist_bits=bits)
        assert PrinterSetupService._amsConnected(state) == expected
    assert PrinterSetupService._amsConnected(SimpleNamespace()) is None
