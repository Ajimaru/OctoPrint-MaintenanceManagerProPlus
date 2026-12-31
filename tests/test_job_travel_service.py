"""Tests for JobTravelService: travel of Bambu and Moonraker prints from the file."""

import ftplib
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
    def __init__(self, tools=1, changer=False, motorModel=None):
        self.total = [0.0, 0.0, 0.0, 0.0]
        self.extrusion = []
        self.toolChanges = []
        self.filamentChanges = 0
        self.motors = {}
        self.tools = (tools, changer)
        self.model = motorModel

    def toolConfig(self):
        return self.tools

    def motorModel(self):
        return self.model

    def addTravel(
        self, x, y, z, extrusion=(), toolChanges=(), filamentChanges=0, motors=None
    ):
        for index, value in enumerate((x, y, z, sum(extrusion))):
            self.total[index] += value
        for name, values in (("extrusion", extrusion), ("toolChanges", toolChanges)):
            totals = getattr(self, name)
            totals.extend([0] * (len(values) - len(totals)))
            for index, value in enumerate(values):
                totals[index] += value
        self.filamentChanges += filamentChanges
        for motor, mm in (motors or {}).items():
            self.motors[motor] = self.motors.get(motor, 0.0) + mm


class FakeClock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value


def make(
    tmp_path,
    connection,
    clock=None,
    tools=1,
    changer=False,
    motorModel=None,
    toolChanges=None,
):
    plugin = SimpleNamespace(_printer=SimpleNamespace(current_connection=connection))
    tracking = FakeTracking(tools, changer, motorModel)
    folder = str(tmp_path / "jobtravel")
    service = JobTravelService(
        plugin,
        tracking,
        folder,
        clock=clock or FakeClock(),
        toolChanges=toolChanges,
    )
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


class FakePlates:
    def __init__(self):
        self.files = []
        self.infos = []

    def noteFile(self, path):
        with open(path, "rb") as source:
            self.files.append(source.read())

    def plateInfo(self, info):
        self.infos.append(info)


def test_the_fetched_file_goes_to_the_build_plate_check(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch)
    service, _, _ = make(tmp_path, connection)
    service._buildPlates = plates = FakePlates()

    service.jobStarted()

    assert plates.files == [GCODE]


def test_a_failing_build_plate_check_keeps_the_travel(tmp_path, monkeypatch, caplog):
    connection, _ = moonraker(monkeypatch)
    service, tracking, _ = make(tmp_path, connection)
    service._buildPlates = SimpleNamespace(noteFile=mock_raise)

    service.jobStarted()
    service.jobDone()

    assert counted(tracking) == [20, 20, 0.4, 4]
    assert "Checking the build plate of the print failed" in caplog.text


def mock_raise(*args):
    raise RuntimeError("broken")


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


TOOLHEAD_GCODE = "".join(
    [
        "M83\n",
        "T0\n",
        "G1 X5 E1\n",
        "T2\n",
        "G1 X10 E2\n",
        "T0\n",
        "G1 E0.5\n",
        "T2\n",
        "G1 E3\n",
    ]
).encode()


def test_moonraker_books_extrusion_and_changes_on_each_tool_head(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch, gcode=TOOLHEAD_GCODE)
    service, tracking, _ = make(tmp_path, connection, tools=4)

    service.jobStarted()
    service.jobDone()

    assert tracking.extrusion == pytest.approx([1.5, 0, 5, 0])
    # The first T0 only sets the head.
    assert tracking.toolChanges == [1, 0, 2, 0]
    assert tracking.filamentChanges == 0


class FakePrinterCounter:
    """ToolChangeService: whether the printer of a connection counts itself."""

    def __init__(self, connection=None):
        self.connection = connection

    def isCounting(self, connection):
        return connection is not None and connection is self.connection


def test_changes_the_printer_counts_itself_are_not_counted_from_the_file(
    tmp_path, monkeypatch
):
    connection, _ = moonraker(monkeypatch, gcode=TOOLHEAD_GCODE)
    service, tracking, _ = make(
        tmp_path, connection, tools=4, toolChanges=FakePrinterCounter(connection)
    )

    service.jobStarted()
    service.jobDone()

    assert tracking.toolChanges == []
    # The file still tells which head extruded.
    assert tracking.extrusion == pytest.approx([1.5, 0, 5, 0])
    assert counted(tracking) == [10, 0, 0, 6.5]


def test_the_file_counts_the_changes_until_the_printer_does(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch, gcode=TOOLHEAD_GCODE)
    counter = FakePrinterCounter()
    service, tracking, _ = make(tmp_path, connection, tools=4, toolChanges=counter)

    service.jobStarted()
    connection.job_progress.pos = TOOLHEAD_GCODE.index(b"T0\nG1 E0.5")
    service.poll()
    assert tracking.toolChanges == [0, 0, 1, 0]

    counter.connection = connection
    service.jobDone()
    assert tracking.toolChanges == [0, 0, 1, 0]


def test_a_print_whose_connection_is_lost_asks_for_its_own_printer(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch, gcode=TOOLHEAD_GCODE)
    service, tracking, _ = make(
        tmp_path, connection, tools=4, toolChanges=FakePrinterCounter(connection)
    )
    service.jobStarted()
    connection.job_progress.pos = len(TOOLHEAD_GCODE)

    service._plugin._printer.current_connection = None
    service.jobStopped()

    # The printer's number has them after the reconnect.
    assert tracking.toolChanges == []
    assert tracking.extrusion == pytest.approx([1.5, 0, 5, 0])


def test_bambu_tool_commands_select_filament_slots(tmp_path):
    gcode = "".join(
        ["M83\n", "T0\n", "G1 E1\n", "T1000\n", "T1\n", "G1 E2\n", "T255\n"]
    ).encode()
    connection, info, _ = bambu(data=project({1: gcode}))
    # Two nozzles in the profile do not make the slots tool heads.
    service, tracking, _ = make(tmp_path, connection, tools=2, changer=True)

    service.jobStarted()
    service.jobDone()

    assert tracking.extrusion == pytest.approx([3])
    assert tracking.toolChanges == [0]
    assert tracking.filamentChanges == 1


def test_serial_prints_are_left_to_the_gcode_hook(tmp_path):
    service, tracking, _ = make(tmp_path, SimpleNamespace(connector="serial"))
    service.jobStarted()
    assert service._job is None
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]


# ~~ Bambu


def bambu(layer=0, path="print.gcode.3mf", storage="printer", data=None, files=None):
    """A Bambu connection; files ({path: data}) are all the printer has, if given."""
    info = SimpleNamespace(current_layer=layer, print_percentage=0)
    downloads = []

    def download(name):
        downloads.append(name)
        if files is not None and name not in files:
            raise RuntimeError("no download") from ftplib.error_perm("550 ")
        content = data if files is None else files[name]
        return io.BytesIO(content if content is not None else project({1: GCODE}))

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


def test_bambu_is_left_alone_right_after_the_start(tmp_path):
    connection, info, downloads = bambu()
    service, tracking, _ = make(tmp_path, connection)
    waits = []

    def sleep(seconds):
        waits.append((seconds, len(downloads)))

    service._sleep = sleep
    service.jobStarted()
    assert waits == [(service.BAMBU_START_DELAY, 0)]
    assert downloads == ["print.gcode.3mf"]


def test_bambu_file_of_a_replaced_print_is_not_fetched(tmp_path):
    # The dialog for the print options: started, ended, started again.
    connection, info, downloads = bambu()
    service, tracking, _ = make(tmp_path, connection)
    waiting = []
    service._spawn = lambda target, *args: waiting.append((target, args))

    service.jobStarted()
    service.jobStopped()
    service.jobStarted()
    for target, args in waiting:
        target(*args)
    assert downloads == ["print.gcode.3mf"]


def listed(connection, *paths):
    """What the connector lists, the newest first; it may be outdated."""
    files = [
        SimpleNamespace(path=path, date=1000 - index) for index, path in enumerate(paths)
    ]
    connection.get_printer_files = lambda: files


def test_bambu_file_comes_from_the_folder_the_print_was_started_from(tmp_path):
    archived = "archive/print.gcode.3mf"
    other = project({1: b"G1 X100\n"})
    connection, _, downloads = bambu(files={archived: None, "print.gcode.3mf": other})
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted(archived)
    service.jobDone()

    assert downloads == [archived]
    assert counted(tracking) == [20, 20, 0.4, 4]


def test_bambu_print_of_another_name_takes_what_the_connector_says(tmp_path):
    # Started at the printer: the start still named the print before.
    connection, _, downloads = bambu(files={"print.gcode.3mf": None})
    service, _, _ = make(tmp_path, connection)

    service.jobStarted("archive/before.gcode.3mf")

    assert downloads == ["print.gcode.3mf"]


@pytest.mark.parametrize(
    "started, files, asked",
    [
        # Started at the printer from a folder.
        (None, ["b/print.gcode.3mf"], ["print.gcode.3mf", "b/print.gcode.3mf"]),
        # The newest one, unless it is gone as well.
        (
            None,
            ["c/print.gcode.3mf"],
            ["print.gcode.3mf", "b/print.gcode.3mf", "c/print.gcode.3mf"],
        ),
        # Moved while it was printed.
        (
            "a/print.gcode.3mf",
            ["b/print.gcode.3mf"],
            ["a/print.gcode.3mf", "b/print.gcode.3mf"],
        ),
        # A plain G-code file.
        (None, ["print.gcode"], ["print.gcode.3mf", "print.gcode"]),
    ],
)
def test_bambu_file_the_printer_refuses_is_looked_up(tmp_path, started, files, asked):
    connection, _, downloads = bambu(files=dict.fromkeys(files))
    listed(connection, "b/other.gcode.3mf", *asked)
    service, tracking, _ = make(tmp_path, connection)

    service.jobStarted(started)
    service.jobDone()

    assert downloads == asked
    assert counted(tracking) == [20, 20, 0.4, 4]


@pytest.mark.parametrize("path", ["print.gcode.3mf", "/data/Metadata/plate_1.gcode"])
def test_bambu_printer_is_asked_once_for_a_file_it_does_not_have(tmp_path, path, caplog):
    connection, _, downloads = bambu(path=path, files={})
    listed(connection, "other.gcode.3mf", "archive/plate_1.gcode")
    service, _, _ = make(tmp_path, connection)

    service.jobStarted()

    assert downloads == [path]
    assert "Could not fetch the print file" in caplog.text


def test_bambu_file_that_shows_up_later_is_fetched(tmp_path):
    connection, _, downloads = bambu(files={"new.gcode.3mf": None})
    listed(connection)
    service, _, _ = make(tmp_path, connection)

    def sleep(seconds):
        if len(downloads) == 1:
            connection.current_job.path = "new.gcode.3mf"

    service._sleep = sleep
    service.jobStarted()

    assert downloads == ["print.gcode.3mf", "new.gcode.3mf"]


@pytest.mark.parametrize(
    "error", [ftplib.error_temp("425 "), ftplib.error_perm("530 "), TimeoutError()]
)
def test_bambu_file_is_tried_again_after_a_failed_transfer(tmp_path, error):
    connection, _, downloads = bambu()
    listed(connection, "archive/print.gcode.3mf")
    service, _, _ = make(tmp_path, connection)
    download = connection.download_printer_file

    def flaky(name):
        data = download(name)
        if len(downloads) < 3:
            raise RuntimeError("no download") from error
        return data

    connection.download_printer_file = flaky
    service.jobStarted()

    assert downloads == ["print.gcode.3mf"] * 3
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


# ~~ SD card of a serial printer


class FakeUploads:
    def __init__(self, analyses=None, pending=()):
        self.analyses = dict(analyses or {})
        self.pending = set(pending)

    def lookup(self, path):
        return self.analyses.get(path)

    def isPending(self, path):
        return path in self.pending


def cardSize(lines=LINES):
    """Bytes on the card: lines as streamed, each ended with "\\r\\n"."""
    sent = [service_module.sdprint.streamedLine(line) for line in lines]
    return sum(len(line.encode()) + 2 for line in sent if line)


def sdCard(tmp_path, pos=0, elapsed=0.0, size=None, storage="printer", uploads=None):
    upload = tmp_path / "upload.gcode"
    upload.write_bytes(GCODE)
    analysis = service_module.sdprint.analyse(str(upload))
    connection = SimpleNamespace(
        connector="serial",
        current_job=SimpleNamespace(
            storage=storage, path="print.gco", size=cardSize() if size is None else size
        ),
        job_progress=SimpleNamespace(pos=pos, elapsed=elapsed),
    )
    if uploads is None:
        uploads = FakeUploads({"print.gco": analysis})
    return connection, uploads


def makeSd(tmp_path, connection, uploads, clock=None):
    service, tracking, folder = make(tmp_path, connection, clock)
    service._sdUploads = uploads
    return service, tracking


def test_sd_card_print_hands_on_the_plate_read_at_the_upload(tmp_path):
    connection, uploads = sdCard(tmp_path)
    uploads.analyses["print.gco"]["plate"] = {"bedType": "Cool Plate"}
    service, _ = makeSd(tmp_path, connection, uploads)
    service._buildPlates = plates = FakePlates()

    service.jobStarted()

    assert plates.infos == [{"bedType": "Cool Plate"}]


def test_sd_card_print_follows_the_position_on_the_card(tmp_path):
    connection, uploads = sdCard(tmp_path)
    service, tracking = makeSd(tmp_path, connection, uploads)

    service.jobStarted()
    assert service._job.cursor is not None
    assert counted(tracking) == [0, 0, 0, 0]

    connection.job_progress.pos = cardSize(START)
    service.poll()
    assert counted(tracking) == [5, 0, 0, 1]

    connection.job_progress.pos = cardSize(START + LAYER_1)
    service.poll()
    assert counted(tracking) == [10, 10, 0, 3]

    service.jobDone()
    assert counted(tracking) == [20, 20, 0.4, 4]
    assert service._job is None


def test_sd_card_cancel_counts_up_to_the_last_position(tmp_path):
    connection, uploads = sdCard(tmp_path)
    service, tracking = makeSd(tmp_path, connection, uploads)
    service.jobStarted()
    connection.job_progress.pos = cardSize(START)
    service.poll()

    # OctoPrint deselects the job once the print ends.
    connection.job_progress = None
    connection.current_job = None
    service.jobStopped()
    assert counted(tracking) == [5, 0, 0, 1]
    assert service._job is None


def test_sd_card_print_found_running_counts_from_its_position(tmp_path):
    connection, uploads = sdCard(tmp_path, pos=cardSize(START), elapsed=600.0)
    service, tracking = makeSd(tmp_path, connection, uploads)

    service.jobStarted()
    service.jobDone()
    assert counted(tracking) == [15, 20, 0.4, 3]


def test_sd_card_file_not_uploaded_through_octoprint_counts_nothing(tmp_path, caplog):
    connection, _ = sdCard(tmp_path)
    service, tracking = makeSd(tmp_path, connection, FakeUploads())

    with caplog.at_level("INFO"):
        service.jobStarted()
    connection.job_progress.pos = cardSize()
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]
    assert service._job is None
    assert "was not uploaded through OctoPrint" in caplog.text


def test_sd_card_file_of_another_size_counts_nothing(tmp_path, caplog):
    connection, uploads = sdCard(tmp_path, size=10 * cardSize())
    service, tracking = makeSd(tmp_path, connection, uploads)

    service.jobStarted()
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]
    assert "is not the one uploaded through OctoPrint" in caplog.text


def test_sd_card_print_waits_for_the_analysis_of_its_upload(tmp_path):
    connection, ready = sdCard(tmp_path)
    uploads = FakeUploads(pending={"print.gco"})
    service, tracking = makeSd(tmp_path, connection, uploads)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        uploads.analyses = ready.analyses
        uploads.pending = set()

    service._sleep = sleep
    service.jobStarted()
    assert waits == [service.FETCH_DELAY]
    service.jobDone()
    assert counted(tracking) == [20, 20, 0.4, 4]


def test_serial_print_from_local_storage_is_left_to_the_gcode_hook(tmp_path):
    connection, uploads = sdCard(tmp_path, storage="local")
    service, tracking = makeSd(tmp_path, connection, uploads)
    service.jobStarted()
    assert service._job is None
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]


def test_sd_card_print_without_the_upload_service_counts_nothing(tmp_path):
    connection, _ = sdCard(tmp_path)
    service, tracking = makeSd(tmp_path, connection, None)
    service.jobStarted()
    service.jobDone()
    assert counted(tracking) == [0, 0, 0, 0]
    assert service._job is None


# ~~ fans of SD card prints

FAN_ON = ["G28\n", "M106 S255\n"]
FAN_MOVES = ["G1 X5\n", "G1 X10\n"]
FAN_LINES = FAN_ON + FAN_MOVES + ["M107\n"]


class FakeFans:
    def __init__(self, error=None):
        self.speeds = []
        self.error = error

    def noteFans(self, speeds):
        self.speeds.append(dict(speeds))
        if self.error is not None:
            raise self.error


def makeFans(tmp_path, pos=0, elapsed=0.0, fans=None, change=None):
    """An SD print of FAN_LINES; change(analysis) alters what the upload left."""
    connection, _ = sdCard(tmp_path, pos, elapsed, size=cardSize(FAN_LINES))
    upload = tmp_path / "fans.gcode"
    upload.write_text("".join(FAN_LINES))
    analysis = service_module.sdprint.analyse(str(upload))
    if change is not None:
        change(analysis)
    uploads = FakeUploads({"print.gco": analysis})
    service, tracking = makeSd(tmp_path, connection, uploads)
    service._fans = fans or FakeFans()
    return service, tracking, connection, service._fans


def test_sd_card_print_switches_the_fans_of_its_file(tmp_path):
    service, _, connection, fans = makeFans(tmp_path)
    service.jobStarted()
    assert fans.speeds == []

    connection.job_progress.pos = cardSize(FAN_ON)
    service.poll()
    connection.job_progress.pos = cardSize(FAN_ON + FAN_MOVES)
    service.poll()
    assert fans.speeds == [{"fan0": 1.0}]

    service.jobDone()
    assert fans.speeds == [{"fan0": 1.0}, {"fan0": 0.0}]


def test_cancelling_an_sd_card_print_stops_its_fans(tmp_path):
    service, _, connection, fans = makeFans(tmp_path)
    service.jobStarted()
    connection.job_progress.pos = cardSize(FAN_ON)
    service.poll()

    service.jobStopped()
    assert fans.speeds == [{"fan0": 1.0}, {"fan0": 0.0}]


def test_cancelling_an_sd_card_print_starts_no_fan(tmp_path):
    service, _, connection, fans = makeFans(tmp_path)
    service.jobStarted()

    # Passed after the last poll; the cancel script has stopped the fan already.
    connection.job_progress.pos = cardSize(FAN_ON)
    service.jobStopped()
    assert fans.speeds == []


def test_sd_card_print_found_running_takes_the_fans_that_run(tmp_path):
    service, _, _, fans = makeFans(tmp_path, pos=cardSize(FAN_ON), elapsed=600.0)
    service.jobStarted()
    assert fans.speeds == [{"fan0": 1.0}]


def test_an_upload_analysed_without_fans_still_counts_the_travel(tmp_path, caplog):
    service, tracking, _, fans = makeFans(tmp_path, change=lambda a: a.pop("fans"))
    with caplog.at_level("INFO"):
        service.jobStarted()
    service.jobDone()
    assert fans.speeds == []
    assert counted(tracking) == [10, 0, 0, 0]
    assert "upload it again to count the fan run time" in caplog.text


def test_failing_fans_keep_the_travel(tmp_path, caplog):
    service, tracking, connection, _ = makeFans(
        tmp_path, fans=FakeFans(RuntimeError("broken"))
    )
    service.jobStarted()
    connection.job_progress.pos = cardSize(FAN_ON)
    service.poll()
    service.jobDone()
    assert counted(tracking) == [10, 0, 0, 0]
    assert "Counting the fans of the SD print failed" in caplog.text


# ~~ motors of CoreXY and the like


def test_moonraker_counts_the_motors_of_a_corexy(tmp_path, monkeypatch):
    connection, _ = moonraker(monkeypatch)
    service, tracking, _ = make(tmp_path, connection, motorModel="corexy")

    service.jobStarted()
    connection.job_progress.pos = offsetAfter(len(START) + len(LAYER_1))
    service.poll()
    assert tracking.motors == pytest.approx({"a": 20, "b": 20})

    service.jobDone()
    assert tracking.motors == pytest.approx({"a": 40, "b": 40})


def test_sd_card_print_counts_the_motors_analysed_with_the_upload(tmp_path):
    upload = tmp_path / "upload.gcode"
    upload.write_bytes(GCODE)
    analysis = service_module.sdprint.analyse(str(upload), motorModel="corexy")
    connection, uploads = sdCard(tmp_path, uploads=FakeUploads({"print.gco": analysis}))
    service, tracking = makeSd(tmp_path, connection, uploads)

    service.jobStarted()
    service.jobDone()
    assert tracking.motors == pytest.approx({"a": 40, "b": 40}, abs=1e-3)
