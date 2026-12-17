"""Tests for the maintenance mode: its state, the blocked print starts and the API."""

import logging
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import flask
import pytest

from octoprint_MaintenanceManagerProPlus import (
    MAINTENANCE_MODE_EVENT,
    MaintenanceManagerProPlusPlugin,
)
from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services.MaintenanceModeService import (
    JobLoaded,
    MaintenanceModeService,
)
from octoprint_MaintenanceManagerProPlus.utils import printstart

NOW = datetime(2026, 12, 7, 14, 2, 0)


class FakeDatabase:
    def __init__(self, state=None, fail=False):
        self.state = state or {"active": False, "since": None, "user": None}
        self.fail = fail
        self.saved = []

    def loadMaintenanceMode(self):
        if self.fail:
            raise RuntimeError("unreadable")
        return dict(self.state)

    def saveMaintenanceMode(self, active, since, user):
        if self.fail:
            raise RuntimeError("read-only")
        self.state = {"active": active, "since": since, "user": user}
        self.saved.append(dict(self.state))


def make_service(database=None, changes=None):
    service = MaintenanceModeService(
        database or FakeDatabase(),
        logging.getLogger("test.maintenance"),
        onChange=(lambda state, source: changes.append((state, source)))
        if changes is not None
        else None,
        clock=lambda: NOW,
    )
    service.initialize()
    return service


# ~~ service


def test_the_mode_is_off_until_switched_on():
    changes = []
    service = make_service(changes=changes)

    assert service.active is False
    assert service.set(True, user="robby") is True
    assert service.active is True
    assert service.state() == {"active": True, "since": NOW, "user": "robby"}
    assert changes == [({"active": True, "since": NOW, "user": "robby"}, "api")]


def test_switching_to_the_same_state_changes_nothing():
    changes = []
    database = FakeDatabase()
    service = make_service(database, changes)

    assert service.set(False) is False
    service.set(True, source="mqtt")
    assert service.set(True) is False
    assert len(database.saved) == 1
    assert changes[0][1] == "mqtt"


def test_the_stored_state_is_loaded():
    database = FakeDatabase({"active": True, "since": NOW, "user": "robby"})

    assert make_service(database).active is True


def test_an_unreadable_state_is_unknown():
    assert make_service(FakeDatabase(fail=True)).active is None


def test_a_state_that_cannot_be_stored_is_not_switched():
    service = make_service(FakeDatabase(fail=True))

    with pytest.raises(RuntimeError):
        service.set(True)
    assert service.active is None


def test_a_failing_listener_does_not_undo_the_switch():
    def failing(state, source):
        raise RuntimeError("boom")

    service = MaintenanceModeService(
        FakeDatabase(), logging.getLogger("test"), onChange=failing
    )

    assert service.set(True) is True
    assert service.active is True


# ~~ which requests start a print


@pytest.mark.parametrize(
    "endpoint, data, values, expected",
    [
        ("api.controlJob", {"command": "start"}, None, True),
        ("api.controlJob", {"command": "restart"}, None, True),
        ("api.controlJob", {"command": "pause"}, None, False),
        ("api.controlJob", {"command": "cancel"}, None, False),
        ("api.controlJob", None, None, False),
        ("api.gcodeFileCommand", {"command": "select", "print": True}, None, True),
        ("api.gcodeFileCommand", {"command": "select", "print": "yes"}, None, True),
        ("api.gcodeFileCommand", {"command": "select", "print": False}, None, False),
        ("api.gcodeFileCommand", {"command": "select"}, None, False),
        ("api.gcodeFileCommand", {"command": "slice", "print": 1}, None, True),
        ("api.gcodeFileCommand", {"command": "copy", "print": True}, None, False),
        ("api.uploadGcodeFile", None, {"print": "true"}, True),
        ("api.uploadGcodeFile", None, {"select": "true"}, False),
        ("api.uploadGcodeFile", None, None, False),
        ("api.printerCommand", {"command": "start"}, None, False),
    ],
)
def test_requests_that_start_a_print(endpoint, data, values, expected):
    assert printstart.startsPrint(endpoint, "POST", data, values) is expected


def test_only_posts_start_a_print():
    assert not printstart.startsPrint("api.controlJob", "GET", {"command": "start"})


@pytest.mark.parametrize(
    "endpoint, data, values, expected",
    [
        ("api.gcodeFileCommand", {"command": "select"}, None, True),
        ("api.gcodeFileCommand", {"command": "select", "print": True}, None, True),
        ("api.gcodeFileCommand", {"command": "unselect"}, None, False),
        ("api.gcodeFileCommand", {"command": "slice"}, None, False),
        ("api.gcodeFileCommand", {"command": "slice", "select": True}, None, True),
        ("api.gcodeFileCommand", {"command": "slice", "print": True}, None, True),
        ("api.gcodeFileCommand", {"command": "copy", "select": True}, None, False),
        ("api.gcodeFileCommand", None, None, False),
        ("api.uploadGcodeFile", None, {"select": "true"}, True),
        ("api.uploadGcodeFile", None, {"print": "true"}, True),
        ("api.uploadGcodeFile", None, {"select": "false"}, False),
        ("api.uploadGcodeFile", None, None, False),
        ("api.controlJob", {"command": "start"}, None, False),
    ],
)
def test_requests_that_load_a_file(endpoint, data, values, expected):
    assert printstart.loadsJob(endpoint, "POST", data, values) is expected


def test_only_posts_load_a_file():
    assert not printstart.loadsJob("api.gcodeFileCommand", "GET", {"command": "select"})


# ~~ plugin


JOB = SimpleNamespace(display="Benchy.gcode", path="benchy.gcode", owner="anna")


class FakePrinter:
    """Like Moonraker's connector, it would unload the job of a running print."""

    def __init__(self, job=None, printing=False, paused=False, stuck=False):
        self.started = []
        self.current_job = job
        self.jobs = []
        self._printing = printing
        self._paused = paused
        # OctoPrint ignores set_job while the printer is not ready.
        self._stuck = stuck

    def is_printing(self):
        return self._printing

    def is_paused(self):
        return self._paused

    def set_job(self, job, print_after_select=False, pos=None, tags=None, user=None):
        self.jobs.append((job, print_after_select))
        if not self._stuck:
            self.current_job = job

    def start_print(self, pos=None, user=None, tags=None, *args, **kwargs):
        self.started.append(user)
        return "started"


def make_plugin(tmp_path=None, active=False, printer=None):
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._logger = logging.getLogger("test.mmpp")
    plugin._plugin_manager = mock.Mock()
    plugin._event_bus = mock.Mock()
    plugin.trackingService = mock.Mock()
    plugin._printer = printer or FakePrinter()
    if tmp_path is not None:
        database = DatabaseManager(str(tmp_path), "test")
        database.initialize()
    else:
        database = FakeDatabase()
    plugin.maintenanceModeService = MaintenanceModeService(
        database,
        plugin._logger,
        onChange=plugin._maintenanceModeChanged,
        beforeOn=plugin._clearJobForMaintenance,
    )
    plugin.maintenanceModeService.initialize()
    if active:
        plugin.maintenanceModeService.set(True, user="robby")
        plugin._plugin_manager.reset_mock()
        plugin._event_bus.reset_mock()
    return plugin


def messages(plugin):
    return [
        call.args[1] for call in plugin._plugin_manager.send_plugin_message.call_args_list
    ]


def test_a_switch_is_pushed_fired_as_event_and_republished():
    plugin = make_plugin()

    plugin.maintenanceModeService.set(True, user="robby")

    [message] = messages(plugin)
    assert message["maintenanceMode"]["active"] is True
    assert message["maintenanceMode"]["user"] == "robby"
    assert isinstance(message["maintenanceMode"]["since"], float)
    plugin._event_bus.fire.assert_called_once()
    (event,) = plugin._event_bus.fire.call_args.args
    assert event == "plugin_MaintenanceManagerProPlus_" + MAINTENANCE_MODE_EVENT
    assert plugin._event_bus.fire.call_args.kwargs["payload"]["source"] == "api"
    plugin.trackingService.requestPush.assert_called_once_with()
    plugin.trackingService.republish.assert_called_once_with()


def test_the_custom_event_is_registered():
    assert MAINTENANCE_MODE_EVENT in MaintenanceManagerProPlusPlugin().get_custom_events()


def test_the_wrapper_lets_prints_start_while_the_mode_is_off():
    plugin = make_plugin()
    plugin._printer = printer = FakePrinter()
    plugin._guardJobs()

    assert printer.start_print(user="robby") == "started"
    assert printer.started == ["robby"]
    assert messages(plugin) == []


def test_the_wrapper_adds_no_tags_of_the_plugin():
    class TaggingProxy:
        """Tags every call, like the printer OctoPrint injects into a plugin."""

        def __init__(self, wrapped):
            object.__setattr__(self, "__wrapped__", wrapped)

        def __getattr__(self, name):
            item = getattr(self.__wrapped__, name)

            def tagged(*args, **kwargs):
                kwargs["tags"] = (kwargs.get("tags") or set()) | {"source:plugin"}
                return item(*args, **kwargs)

            return tagged

        def __setattr__(self, name, value):
            setattr(self.__wrapped__, name, value)

    class TagRecorder(FakePrinter):
        def __init__(self):
            super().__init__()
            self.tags = []

        def set_job(self, job, *args, tags=None, **kwargs):
            self.tags.append(tags)

        def start_print(self, *args, tags=None, **kwargs):
            self.tags.append(tags)

    plugin = make_plugin()
    printer = TagRecorder()
    plugin._printer = TaggingProxy(printer)
    plugin._guardJobs()

    printer.set_job(JOB, tags={"source:api"})
    printer.start_print(user="robby", tags={"source:api"})
    plugin._printer.start_print(user="robby")

    assert printer.tags == [{"source:api"}, {"source:api"}, {"source:plugin"}]


def test_the_wrapper_blocks_every_start_from_octoprint_in_maintenance_mode():
    plugin = make_plugin(active=True)
    plugin._printer = printer = FakePrinter()
    original = printer.start_print
    plugin._guardJobs()

    assert printer.start_print(pos=None, user="anna", tags={"source:plugin"}) is None
    assert printer.started == []
    assert messages(plugin) == [{"printStartBlocked": {"user": "anna"}}]
    assert printer.start_print.__wrapped__ == original

    plugin.maintenanceModeService.set(False)
    assert printer.start_print() == "started"


def test_the_wrapper_loads_no_file_in_maintenance_mode():
    plugin = make_plugin(active=True)
    printer = plugin._printer
    original = printer.set_job
    plugin._guardJobs()

    printer.set_job(JOB)
    printer.set_job(JOB, print_after_select=True, user="robby")
    printer.set_job(JOB, True)

    assert printer.jobs == []
    assert messages(plugin) == [
        {"jobLoadBlocked": {"user": "anna"}},
        {"printStartBlocked": {"user": "robby"}},
        {"printStartBlocked": {"user": "anna"}},
    ]
    assert printer.set_job.__wrapped__ == original

    printer.set_job(None)
    plugin.maintenanceModeService.set(False)
    printer.set_job(job=JOB, print_after_select=True)
    assert printer.jobs == [(None, False), (JOB, True)]


def test_other_wrappers_stay_in_the_chain():
    plugin = make_plugin()
    plugin._printer = printer = FakePrinter()
    seen = []
    first = printer.start_print

    def other(*args, **kwargs):
        seen.append("other")
        return first(*args, **kwargs)

    printer.start_print = other
    plugin._guardJobs()
    printer.start_print(user="robby")

    assert seen == ["other"]
    assert printer.started == ["robby"]


def request_app():
    app = flask.Flask(__name__)
    for rule, endpoint in (
        ("/api/job", "api.controlJob"),
        ("/api/files/<target>", "api.uploadGcodeFile"),
        ("/api/files/<target>/<path:path>", "api.gcodeFileCommand"),
        ("/api/printer/command", "api.printerCommand"),
    ):
        app.add_url_rule(rule, endpoint, lambda **kwargs: "", methods=["GET", "POST"])
    return app


def refuse(plugin, path, json=None, data=None, method="POST"):
    [handler] = plugin.get_before_request_handlers(plugin=plugin)
    with request_app().test_request_context(path, method=method, json=json, data=data):
        return handler()


def test_api_print_starts_get_409_in_maintenance_mode():
    plugin = make_plugin(active=True)

    response = refuse(plugin, "/api/job", json={"command": "start"})

    assert response.status_code == 409
    assert response.get_json() == {"error": printstart.MESSAGE}
    assert messages(plugin)[-1] == {"printStartBlocked": {"user": None}}
    assert (
        refuse(
            plugin, "/api/files/local/a.gcode", json={"command": "select", "print": True}
        ).status_code
        == 409
    )
    assert refuse(plugin, "/api/files/local", data={"print": "true"}).status_code == 409


def test_api_file_loads_get_409_in_maintenance_mode():
    plugin = make_plugin(active=True)

    response = refuse(plugin, "/api/files/local/a.gcode", json={"command": "select"})

    assert response.status_code == 409
    assert response.get_json() == {"error": printstart.LOAD_MESSAGE}
    assert messages(plugin) == [{"jobLoadBlocked": {"user": None}}]
    assert refuse(plugin, "/api/files/local", data={"select": "true"}).status_code == 409


def test_other_requests_pass_in_maintenance_mode():
    plugin = make_plugin(active=True)

    assert refuse(plugin, "/api/job", json={"command": "cancel"}) is None
    assert (
        refuse(plugin, "/api/files/local/a.gcode", json={"command": "unselect"}) is None
    )
    assert refuse(plugin, "/api/files/local", data={"select": "false"}) is None
    assert refuse(plugin, "/api/printer/command", json={"command": "start"}) is None
    assert refuse(plugin, "/api/job", method="GET") is None


def test_api_print_starts_pass_while_the_mode_is_off():
    plugin = make_plugin()

    assert refuse(plugin, "/api/job", json={"command": "start"}) is None


def test_a_print_started_on_the_printer_is_only_noted():
    plugin = make_plugin(active=True)
    plugin.jobTravelService = None
    plugin._settings = mock.Mock()
    plugin._settings.get_boolean.return_value = False

    plugin.on_event("PrintStarted", {})

    plugin.trackingService.startTracking.assert_called_once_with(None)
    assert messages(plugin) == [{"maintenancePrintStarted": True}]


def test_no_note_for_prints_while_the_mode_is_off():
    plugin = make_plugin()
    plugin.jobTravelService = None
    plugin._settings = mock.Mock()
    plugin._settings.get_boolean.return_value = False

    plugin.on_event("PrintStarted", {})

    assert messages(plugin) == []


# ~~ API and MQTT entry


def call(plugin, handler, method="GET", json=None):
    app = flask.Flask(__name__)
    with app.test_request_context("/", method=method, json=json):
        try:
            return getattr(plugin, handler)()
        except Exception as error:
            if hasattr(error, "code"):
                return flask.Response(status=error.code)
            raise


def test_the_api_shows_and_switches_the_mode(tmp_path):
    plugin = make_plugin(tmp_path)
    plugin._canManage = lambda: True
    plugin._currentUserName = lambda: "robby"

    body = call(plugin, "getMaintenanceMode").get_json()
    assert body == {
        "maintenanceMode": {"active": False, "since": None, "user": None},
        "canManage": True,
    }
    response = call(plugin, "switchMaintenanceMode", "POST", {"on": True})
    assert response.get_json()["maintenanceMode"]["active"] is True
    assert response.get_json()["maintenanceMode"]["user"] == "robby"
    assert plugin.maintenanceModeService.active is True


def switch(plugin, **data):
    plugin._canManage = lambda: True
    return call(plugin, "switchMaintenanceMode", "POST", data)


def test_a_loaded_file_keeps_the_mode_off_until_it_is_unloaded():
    plugin = make_plugin(printer=FakePrinter(JOB))
    plugin._canUnload = lambda: True

    response = switch(plugin, on=True)

    assert response.status_code == 409
    assert response.get_json()["job"] == {"printing": False, "file": "Benchy.gcode"}
    assert response.get_json()["errors"]
    assert plugin._printer.current_job is JOB
    assert plugin.maintenanceModeService.active is False
    assert plugin.maintenanceModeService._database.saved == []

    assert switch(plugin, on=True, unload=True).status_code == 200
    assert plugin._printer.current_job is None
    assert plugin.maintenanceModeService.active is True


@pytest.mark.parametrize("state", [{"printing": True}, {"paused": True}])
def test_a_running_print_keeps_the_mode_off_and_its_job(state):
    plugin = make_plugin(printer=FakePrinter(JOB, **state))
    plugin._canUnload = lambda: True

    for unload in (False, True):
        response = switch(plugin, on=True, unload=unload)
        assert response.status_code == 409
        assert response.get_json()["job"]["printing"] is True
    assert plugin.set_maintenance_mode(True) is False

    assert plugin._printer.jobs == []
    assert plugin._printer.current_job is JOB
    assert plugin.maintenanceModeService.active is False


def test_a_file_that_cannot_be_unloaded_keeps_the_mode_off():
    plugin = make_plugin(printer=FakePrinter(JOB, stuck=True))
    plugin._canUnload = lambda: True

    response = switch(plugin, on=True, unload=True)

    assert response.status_code == 409
    assert response.get_json()["job"]["printing"] is False
    assert plugin.maintenanceModeService.active is False


def test_the_mode_goes_off_whatever_is_loaded():
    plugin = make_plugin(active=True)
    plugin._printer = FakePrinter(JOB, printing=True)

    assert switch(plugin, on=False).status_code == 200
    assert plugin.maintenanceModeService.active is False
    assert plugin._printer.current_job is JOB


def test_unloading_needs_the_select_permission_and_a_boolean():
    plugin = make_plugin(printer=FakePrinter(JOB))
    plugin._canUnload = lambda: False

    assert switch(plugin, on=True, unload=True).status_code == 403
    assert switch(plugin, on=True, unload="yes").status_code == 400
    assert plugin._printer.current_job is JOB


def test_mqtt_unloads_an_idle_file():
    plugin = make_plugin(printer=FakePrinter(JOB))

    assert plugin.set_maintenance_mode(True) is True
    assert plugin._printer.current_job is None
    assert plugin.maintenanceModeService.active is True


def test_mqtt_is_told_when_a_print_keeps_the_mode_off():
    plugin = make_plugin(printer=FakePrinter(JOB, printing=True))

    assert plugin.set_maintenance_mode(True) is False
    assert messages(plugin) == [
        {"maintenanceModeRefused": {"printing": True, "file": "Benchy.gcode"}}
    ]
    plugin.trackingService.republish.assert_called_once_with()
    plugin._event_bus.fire.assert_not_called()


def test_the_service_passes_unload_on_only_when_switching_on():
    asked = []

    def beforeOn(unload):
        asked.append(unload)
        if not unload:
            raise JobLoaded(False, "a.gcode")

    service = MaintenanceModeService(FakeDatabase(), beforeOn=beforeOn)
    service.initialize()

    with pytest.raises(JobLoaded):
        service.set(True)
    assert service.active is False
    service.set(True, unload=True)
    service.set(True)
    service.set(False)
    assert asked == [False, True]


def test_switching_needs_manage_and_a_boolean():
    plugin = make_plugin()
    plugin._canManage = lambda: False
    assert call(plugin, "switchMaintenanceMode", "POST", {"on": True}).status_code == 403

    plugin._canManage = lambda: True
    response = call(plugin, "switchMaintenanceMode", "POST", {"on": "yes"})
    assert response.status_code == 400
    assert plugin.maintenanceModeService.active is False


def test_a_switch_that_cannot_be_stored_fails_with_500():
    plugin = make_plugin()
    plugin._canManage = lambda: True
    plugin.maintenanceModeService._database.fail = True

    assert call(plugin, "switchMaintenanceMode", "POST", {"on": True}).status_code == 500


def test_mqtt_switches_go_through_the_service():
    plugin = make_plugin()

    assert plugin.set_maintenance_mode(True) is True
    assert plugin.maintenanceModeInfo()["active"] is True
    assert plugin._event_bus.fire.call_args.kwargs["payload"]["source"] == "mqtt"
    plugin.maintenanceModeService._database.fail = True
    assert plugin.set_maintenance_mode(False) is False
    plugin.maintenanceModeService = None
    assert plugin.set_maintenance_mode(False) is False
    assert plugin.maintenanceModeActive() is False


def test_unverified_mode_blocks_api_and_printer_until_recovered():
    plugin = make_plugin()
    database = FakeDatabase(fail=True)
    plugin.maintenanceModeService = make_service(database)
    plugin._printer = FakePrinter()
    plugin._guardJobs()
    response = refuse(plugin, "/api/job", json={"command": "start"})
    assert response.status_code == 503
    assert "unavailable" in response.get_json()["error"]
    assert plugin._printer.start_print() is None
    assert messages(plugin)[-1]["printStartBlocked"]["unavailable"]
    database.fail = False
    plugin.maintenanceModeService.initialize()
    assert plugin._printer.start_print() == "started"
