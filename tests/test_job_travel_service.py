"""Tests for JobTravelService: travel of Bambu and Moonraker prints from the file."""

import io
import os
import zipfile
from types import SimpleNamespace

import pytest

from octoprint_MaintenanceManagerProPlus.services import (
    JobTravelService as service_module,
)
from octoprint_MaintenanceManagerProPlus.services.JobTravelService import (
    JobTravelService,
)

START = ["G90\n", "M83\n", "G28\n", "G1 X5 E1\n"]
LAYER_1 = ["; CHANGE_LAYER\n", "M73 L1\n", "G1 X10 E1\n", "G1 Y10 E1\n"]
LAYER_2 = ["; CHANGE_LAYER\n", "M73 L2\n", "G1 Z0.4\n", "G1 X0 E1\n"]
END = ["G1 Y0\n"]
LINES = START + LAYER_1 + LAYER_2 + END
GCODE = "".join(LINES).encode()


def offsetAfter(count):
    return sum(len(line.encode()) for line in LINES[:count])


class FakeTracking:
    def __init__(self):
        self.total = [0.0, 0.0, 0.0, 0.0]

    def addTravel(self, x, y, z, extrusion):
        for index, value in enumerate((x, y, z, extrusion)):
            self.total[index] += value


class FakeClock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value


def make(tmp_path, connection, clock=None):
    plugin = SimpleNamespace(_printer=SimpleNamespace(current_connection=connection))
    tracking = FakeTracking()
    folder = str(tmp_path / "jobtravel")
    service = JobTravelService(plugin, tracking, folder, clock=clock or FakeClock())
    # The file is fetched at once and retries do not wait.
    service._spawn = lambda target, *args: target(*args)
    service._sleep = lambda seconds: None
    return service, tracking, folder


def counted(tracking):
    return pytest.approx(tracking.total, abs=1e-9)


# ~~ Moonraker


def moonraker(monkeypatch, pos=0, elapsed=0.0, gcode=GCODE, filename="print.gcode"):
    connection = SimpleNamespace(
        connector="moonraker",
        job_progress=SimpleNamespace(pos=pos, elapsed=elapsed),
    )
    downloads = []

    def query(conn, objects, **kwargs):
        return {"print_stats": {"filename": filename}}

    def download(conn, path, target, **kwargs):
        downloads.append(path)
        with open(target, "wb") as out:
            out.write(gcode)
        return True

    monkeypatch.setattr(service_module.moonraker, "queryObjects", query)
    monkeypatch.setattr(service_module.moonraker, "downloadFile", download)
    return connection, downloads


def test_moonraker_follows_the_file_position(tmp_path, monkeypatch):
    connection, downloads = moonraker(monkeypatch)
    service, tracking, folder = make(tmp_path, connection)

    service.jobStarted()
    assert downloads == ["print.gcode"]
    assert counted(tracking) == [0, 0, 0, 0]

    connection.job_progress.pos = offsetAfter(len(START))
    service.poll()
    assert counted(tracking) == [5, 0, 0, 1]

    connection.job_progress.pos = offsetAfter(len(START) + len(LAYER_1))
    service.poll()
    assert counted(tracking) == [10, 10, 0, 3]

    service.jobDone()
    assert counted(tracking) == [20, 20, 0.4, 4]
    assert service._job is None
    assert os.listdir(folder) == []


def test_moonraker_cancel_counts_up_to_the_last_position(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch)
    service, tracking, _ = make(tmp_path, connection)
    service.jobStarted()
    connection.job_progress.pos = offsetAfter(len(START))
    service.poll()

    # The connector forgets the progress once the print ends.
    connection.job_progress = None
    service.jobStopped()
    service.jobDone()
    assert counted(tracking) == [5, 0, 0, 1]
    assert service._job is None


def test_moonraker_print_found_running_counts_from_its_position(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch, pos=offsetAfter(len(START)), elapsed=600.0)
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted()
    assert counted(tracking) == [0, 0, 0, 0]

    service.jobDone()
    assert counted(tracking) == [15, 20, 0.4, 3]


def test_moonraker_position_of_the_print_before_is_not_taken(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch, pos=len(GCODE))
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted()
    assert counted(tracking) == [0, 0, 0, 0]

    connection.job_progress.pos = offsetAfter(len(START))
    service.poll()
    assert counted(tracking) == [5, 0, 0, 1]


def test_a_failed_download_counts_nothing(tmp_path, monkeypatch, caplog):
    connection, _ = moonraker(monkeypatch)
    monkeypatch.setattr(
        service_module.moonraker, "downloadFile", lambda *args, **kwargs: False
    )
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted()
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]
    assert service._job is None
    assert "Could not fetch the print file" in caplog.text


def test_a_print_that_ends_while_its_file_is_fetched_still_counts(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch)
    service, tracking, _ = make(tmp_path, connection)
    pending = []
    service._spawn = lambda target, *args: pending.append((target, args))

    service.jobStarted()
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]

    target, args = pending[0]
    target(*args)
    assert counted(tracking) == [20, 20, 0.4, 4]
    assert service._job is None


def test_a_new_print_replaces_the_one_before(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch)
    service, tracking, _ = make(tmp_path, connection)
    service.jobStarted()
    first = service._job
    service.jobStarted()
    assert service._job is not first
    assert first.cursor is None


def test_serial_prints_are_left_to_the_gcode_hook(tmp_path):
    service, tracking, _ = make(tmp_path, SimpleNamespace(connector="serial"))
    service.jobStarted()
    assert service._job is None
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]


# ~~ Bambu


def bambu(layer=0, path="print.gcode.3mf", storage="printer", data=None):
    info = SimpleNamespace(current_layer=layer, print_percentage=0)
    downloads = []

    def download(name):
        downloads.append(name)
        return io.BytesIO(data if data is not None else project({1: GCODE}))

    connection = SimpleNamespace(
        connector="bambu",
        current_job=SimpleNamespace(path=path, storage=storage, plate=1),
        _client=SimpleNamespace(active_job_info=info),
        download_printer_file=download,
    )
    return connection, info, downloads


def project(plates):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for plate, gcode in plates.items():
            archive.writestr("Metadata/plate_%d.gcode" % plate, gcode)
    return buffer.getvalue()


def test_bambu_counts_the_layers_it_has_finished(tmp_path):
    connection, info, downloads = bambu()
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted()
    assert downloads == ["print.gcode.3mf"]
    assert counted(tracking) == [0, 0, 0, 0]

    # Layer 1 runs: the start G-code is done.
    info.current_layer = 1
    service.poll()
    assert counted(tracking) == [5, 0, 0, 1]

    info.current_layer = 2
    service.poll()
    assert counted(tracking) == [10, 10, 0, 3]

    service.jobDone()
    assert counted(tracking) == [20, 20, 0.4, 4]


def test_bambu_takes_the_gcode_of_the_printed_plate(tmp_path):
    connection, info, _ = bambu(data=project({1: b"G1 X100\n", 2: GCODE}))
    connection.current_job.plate = 2
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted()
    service.jobDone()
    assert counted(tracking) == [20, 20, 0.4, 4]


def test_bambu_waits_until_the_connector_knows_the_file(tmp_path):
    connection, info, downloads = bambu(path="???")
    service, tracking, _ = make(tmp_path, connection)

    def sleep(seconds):
        connection.current_job.path = "print.gcode.3mf"

    service._sleep = sleep
    service.jobStarted()
    assert downloads == ["print.gcode.3mf"]
    assert service._job.cursor is not None


def test_bambu_layer_of_the_print_before_is_not_taken(tmp_path):
    connection, info, _ = bambu(layer=50)
    clock = FakeClock()
    service, tracking, _ = make(tmp_path, connection, clock)
    clock.value += 3600

    service.jobStarted()
    service.poll()
    assert counted(tracking) == [0, 0, 0, 0]

    info.current_layer = 1
    service.poll()
    assert counted(tracking) == [5, 0, 0, 1]


def test_bambu_print_found_running_after_connecting_counts_from_its_layer(tmp_path):
    connection, info, _ = bambu(layer=2)
    service, tracking, _ = make(tmp_path, connection)
    service.connected()

    service.jobStarted()
    assert counted(tracking) == [0, 0, 0, 0]
    service.jobDone()
    assert counted(tracking) == [10, 10, 0.4, 1]


def test_bambu_print_from_local_storage_reads_the_local_file(tmp_path):
    local = tmp_path / "local.gcode"
    local.write_bytes(GCODE)
    connection, _, downloads = bambu(storage="local", path="local.gcode")
    connection.current_job.path_on_disk = str(local)
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted()
    service.jobDone()
    assert downloads == []
    assert counted(tracking) == [20, 20, 0.4, 4]


def test_shutdown_counts_what_the_printer_reached(tmp_path):
    connection, info, _ = bambu()
    service, tracking, _ = make(tmp_path, connection)
    service.jobStarted()
    info.current_layer = 2

    service.shutdown()
    assert counted(tracking) == [10, 10, 0, 3]
    assert service._job is None


# ~~ Moonraker download


class FakeResponse:
    def __init__(self, chunks):
        self.chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        return iter(self.chunks)


def test_download_asks_moonraker_over_http_with_a_timeout(tmp_path, monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse([b"G1 ", b"X1\n"])

    monkeypatch.setattr(service_module.moonraker.requests, "get", get)
    connection = SimpleNamespace(
        connection_parameters={"host": "u1", "port": 7125, "apikey": "key"}
    )
    target = tmp_path / "out.gcode"

    assert service_module.moonraker.downloadFile(connection, "a b/ä.gcode", str(target))
    assert target.read_bytes() == b"G1 X1\n"
    url, kwargs = calls[0]
    assert url == "http://u1:7125/server/files/gcodes/a%20b/%C3%A4.gcode"
    assert kwargs["headers"] == {"X-Api-Key": "key"}
    assert kwargs["timeout"]
    assert kwargs["stream"] is True


def test_download_without_a_host_takes_the_connectors_stream(tmp_path):
    stream = io.BytesIO(b"G1 X2\n")
    stream.decode_content = False
    connection = SimpleNamespace(
        connection_parameters={}, download_printer_file=lambda path: stream
    )
    target = tmp_path / "out.gcode"

    assert service_module.moonraker.downloadFile(connection, "p.gcode", str(target))
    assert target.read_bytes() == b"G1 X2\n"
    assert stream.decode_content is True
    assert stream.closed


def test_a_failed_download_says_so(tmp_path):
    def broken(path):
        raise OSError("gone")

    connection = SimpleNamespace(connection_parameters={}, download_printer_file=broken)
    assert not service_module.moonraker.downloadFile(
        connection, "p.gcode", str(tmp_path / "out.gcode")
    )
