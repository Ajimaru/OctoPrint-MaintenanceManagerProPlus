// Tests for the display formatting; run with `node --test tests/js/`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const format = require(
    path.join(
        __dirname,
        "../../octoprint_MaintenanceManagerProPlus/static/js/MaintenanceManagerProPlus-format.js"
    )
);

test("distances below one metre are whole millimetres", () => {
    assert.equal(format.formatDistance(0, "en"), "0 mm");
    assert.equal(format.formatDistance(5.4, "en"), "5 mm");
    assert.equal(format.formatDistance(999, "en"), "999 mm");
});

test("the unit follows the rounded value", () => {
    assert.equal(format.formatDistance(999.6, "en"), "1.000 m");
    assert.equal(format.formatDistance(999999.6, "en"), "1.000 km");
});

test("metres and kilometres have three decimals", () => {
    assert.equal(format.formatDistance(1000, "en"), "1.000 m");
    assert.equal(format.formatDistance(54729, "en"), "54.729 m");
    assert.equal(format.formatDistance(53, "en"), "53 mm");
    assert.equal(format.formatDistance(1005003, "en"), "1.005 km");
    assert.equal(format.formatDistance(1234567890, "en"), "1,234.568 km");
});

test("separators follow the locale", () => {
    assert.equal(format.formatDistance(54729, "de"), "54,729 m");
    assert.equal(format.formatDistance(1234567890, "de"), "1.234,568 km");
    assert.equal(format.formatDistance(54729, "zh_TW"), "54.729 m");
});

test("an unknown locale falls back instead of failing", () => {
    assert.match(format.formatDistance(54729, "not a locale!"), /^54.729 m$/);
});

test("missing values show a dash", () => {
    assert.equal(format.formatDistance(undefined, "en"), "-");
    assert.equal(format.formatDistance(NaN, "en"), "-");
    assert.equal(format.formatPrintTime(null, "dhms"), "-");
    assert.equal(format.formatPrintTime(-1, "hms"), "-");
});

test("print time in days, hours, minutes and seconds", () => {
    assert.equal(format.formatPrintTime(0, "dhms"), "0s");
    assert.equal(format.formatPrintTime(9, "dhms"), "9s");
    assert.equal(format.formatPrintTime(185, "dhms"), "3m 05s");
    assert.equal(format.formatPrintTime(3600, "dhms"), "1h 00m 00s");
    assert.equal(format.formatPrintTime(101109, "dhms"), "1d 04h 05m 09s");
    assert.equal(format.formatPrintTime(9.9, "dhms"), "9s");
});

test("an unknown time format falls back to days, hours, minutes and seconds", () => {
    assert.equal(format.formatPrintTime(185, undefined), "3m 05s");
});

test("print time as HH:MM:SS keeps counting past a day", () => {
    assert.equal(format.formatPrintTime(0, "hms"), "00:00:00");
    assert.equal(format.formatPrintTime(185, "hms"), "00:03:05");
    assert.equal(format.formatPrintTime(101109, "hms"), "28:05:09");
    assert.equal(format.formatPrintTime(360000, "hms"), "100:00:00");
});

const LABELS = {
    printTime: "Print time",
    bedHeater: "Bed heater",
    hotendHeater: "Hotend heater",
    chamberHeater: "Chamber heater",
    axisX: "X axis",
    axisY: "Y axis",
    axisZ: "Z axis",
    extruder: "Extruder",
    toolChanges: "Tool changes",
    filamentChanges: "Filament changes",
    prints: "Prints"
};

function rows(counters, timeFormat) {
    return format.counterRows(counters, {
        labels: LABELS,
        locale: "en",
        units: {time: timeFormat || "dhms"}
    });
}

const COUNTERS = {
    trackingStarted: 1764347000.0,
    printTime: 3600,
    axisX: 1110.0,
    axisY: 670.0,
    axisZ: 12.4,
    extrusion: [152.3],
    heaterTime: {tool0: 4000, bed: 5400}
};

test("no counters, no rows", () => {
    assert.deepEqual(rows(null), []);
});

test("times come first, then the distances", () => {
    assert.deepEqual(rows(COUNTERS), [
        {label: "Print time", text: "1h 00m 00s"},
        {label: "Bed heater", text: "1h 30m 00s"},
        {label: "Hotend heater", text: "1h 06m 40s"},
        {label: "X axis", text: "1.110 m"},
        {label: "Y axis", text: "670 mm"},
        {label: "Z axis", text: "12 mm"},
        {label: "Extruder", text: "152 mm"}
    ]);
});

test("heater times follow the time format", () => {
    assert.equal(rows(COUNTERS, "hms")[1].text, "01:30:00");
});

test("only reported heaters are shown", () => {
    const labels = rows({...COUNTERS, heaterTime: {tool0: 10}}).map((row) => row.label);
    assert.deepEqual(labels, [
        "Print time",
        "Hotend heater",
        "X axis",
        "Y axis",
        "Z axis",
        "Extruder"
    ]);
    assert.equal(rows({...COUNTERS, heaterTime: undefined}).length, 5);
});

test("several hotends are numbered from 1 in tool order, the chamber comes last", () => {
    const heaterTime = {tool10: 1, chamber: 4, tool2: 3, bed: 5, tool0: 2};
    const labels = rows({...COUNTERS, heaterTime})
        .slice(1, 6)
        .map((row) => row.label);
    assert.deepEqual(labels, [
        "Bed heater",
        "Hotend heater 1",
        "Hotend heater 3",
        "Hotend heater 11",
        "Chamber heater"
    ]);
});

test("a single hotend other than the first keeps its number", () => {
    const labels = rows({...COUNTERS, heaterTime: {tool1: 1}}).map((row) => row.label);
    assert.ok(labels.includes("Hotend heater 2"));
});

test("names that are no heaters are left out", () => {
    const labels = rows({...COUNTERS, heaterTime: {W: 1, toolX: 2}}).map(
        (row) => row.label
    );
    assert.deepEqual(labels, ["Print time", "X axis", "Y axis", "Z axis", "Extruder"]);
});

// ~~ counter table: lifetime, job, trip A, trip B

function table(counters, trips) {
    return format.counterTable(counters, trips, {
        labels: LABELS,
        locale: "en",
        units: {time: "dhms"}
    });
}

const JOB_COUNTERS = {
    printTime: 600,
    axisX: 110.0,
    axisY: 70.0,
    axisZ: 2.4,
    extrusion: [52.3],
    heaterTime: {bed: 700, tool0: 650}
};

const TRIPS = {
    job: {
        startedAt: 1764421320,
        endedAt: 1764421920,
        running: false,
        counters: JOB_COUNTERS
    },
    a: {startedAt: 1764403200, counters: {...JOB_COUNTERS, printTime: 1200}},
    b: {startedAt: 1764347000, counters: COUNTERS}
};

test("no counters, no table", () => {
    assert.deepEqual(table(null, TRIPS), []);
});

test("each row has the lifetime, job and trip values", () => {
    assert.deepEqual(table(COUNTERS, TRIPS)[0], {
        filterId: null,
        manual: null,
        running: false,
        label: "Print time",
        cells: ["1h 00m 00s", "10m 00s", "20m 00s", "1h 00m 00s"]
    });
    assert.deepEqual(table(COUNTERS, TRIPS)[3].cells, [
        "1.110 m",
        "110 mm",
        "110 mm",
        "1.110 m"
    ]);
});

test("the table has the rows of the lifetime counters", () => {
    const labels = table(COUNTERS, TRIPS).map((row) => row.label);
    assert.deepEqual(
        labels,
        rows(COUNTERS).map((row) => row.label)
    );
});

test("without a job the job cells are a dash", () => {
    const cells = table(COUNTERS, {...TRIPS, job: null}).map((row) => row.cells[1]);
    assert.ok(cells.every((cell) => cell === "-"));
});

test("without trips only the lifetime cells have values", () => {
    assert.deepEqual(table(COUNTERS, null)[0].cells, ["1h 00m 00s", "-", "-", "-"]);
});

test("a heater a job lacks shows zero", () => {
    const counters = {...COUNTERS, heaterTime: {...COUNTERS.heaterTime, chamber: 90}};
    const chamber = table(counters, TRIPS).find((row) => row.label === "Chamber heater");
    assert.deepEqual(chamber.cells, ["1m 30s", "0s", "0s", "0s"]);
});

// The fans of a printer with two tool heads, as the printer setup lists them.
const FAN_LABELS = {
    ...LABELS,
    partFan: "Part cooling fan",
    hotendFan: "Hotend fan",
    auxFan: "Auxiliary fan",
    chamberFan: "Chamber fan",
    fan: "Fan",
    fans: [
        {id: "fan", role: "part", tool: 0},
        {id: "e0_nozzle_fan", role: "hotend", tool: 0},
        {id: "e1_fan", role: "part", tool: 1},
        {id: "cavity_fan", role: "other", tool: null}
    ]
};

test("fans show in the table only, after the heaters", () => {
    const counters = {
        ...COUNTERS,
        fanTime: {fan: 3600, e0_nozzle_fan: 60, e1_fan: 0, fan2: 5}
    };
    const trips = {
        ...TRIPS,
        a: {startedAt: 1, counters: {...JOB_COUNTERS, fanTime: {fan: 600}}}
    };
    const options = {labels: FAN_LABELS, locale: "en", units: {time: "dhms"}};
    const tableRows = format.counterTable(counters, trips, options);

    assert.deepEqual(tableRows.map((row) => row.label).slice(3, 9), [
        "Part cooling fan 1",
        "Hotend fan 1",
        "Part cooling fan 2",
        "cavity_fan",
        "Fan 2",
        "X axis"
    ]);
    assert.deepEqual(tableRows[3].cells, ["1h 00m 00s", "0s", "10m 00s", "0s"]);
    assert.ok(
        format
            .counterRows(counters, options)
            .every((row) => row.label.indexOf("fan") === -1)
    );
});

test("only the counted fans show", () => {
    const rowsShown = format.counterTable({...COUNTERS, fanTime: {fan: 1}}, null, {
        labels: FAN_LABELS,
        locale: "en",
        units: {time: "dhms"},
        active: ["printTime", "fan:e0_nozzle_fan"]
    });
    assert.deepEqual(
        rowsShown.map((row) => row.label),
        ["Print time", "Hotend fan 1"]
    );
});

test("several extruders get a row each in every column", () => {
    const counters = {...COUNTERS, extrusion: [152.3, 20]};
    const trips = {
        ...TRIPS,
        a: {startedAt: 1, counters: {...JOB_COUNTERS, extrusion: [1, 2]}}
    };
    const extruders = table(counters, trips).slice(-2);
    assert.deepEqual(
        extruders.map((row) => row.label),
        ["Extruder 1", "Extruder 2"]
    );
    assert.deepEqual(extruders[1].cells, ["20 mm", "0 mm", "2 mm", "0 mm"]);
});

// ~~ tool heads

const U1_COUNTERS = {
    ...COUNTERS,
    extrusion: [152.3, 20, 0, 4],
    toolChanges: [3, 4, 0, 1200],
    filamentChanges: 0
};
const U1_ACTIVE = [
    "extrusion",
    "toolChanges:tool0",
    "extrusion:tool1",
    "toolChanges:tool1",
    "extrusion:tool3",
    "toolChanges:tool3"
];

function headTable(counters, trips, active) {
    return format.counterTable(counters, trips, {
        labels: LABELS,
        locale: "en",
        units: {time: "dhms"},
        active: active
    });
}

test("one extruder is just the extruder, several are numbered", () => {
    assert.deepEqual(
        rows(COUNTERS)
            .map((row) => row.label)
            .filter((label) => label.indexOf("Extruder") === 0),
        ["Extruder"]
    );
    assert.deepEqual(
        rows({...COUNTERS, extrusion: [1, 2, 3]})
            .map((row) => row.label)
            .filter((label) => label.indexOf("Extruder") === 0),
        ["Extruder 1", "Extruder 2", "Extruder 3"]
    );
});

test("each counted tool head has its extruder and tool change rows", () => {
    const trips = {
        ...TRIPS,
        job: {...TRIPS.job, counters: {...JOB_COUNTERS, toolChanges: [1, 2]}}
    };
    const shown = headTable(U1_COUNTERS, trips, U1_ACTIVE);
    assert.deepEqual(
        shown.map((row) => row.label),
        [
            "Extruder 1",
            "Extruder 2",
            "Extruder 4",
            "Tool changes 1",
            "Tool changes 2",
            "Tool changes 4"
        ]
    );
    // Trip B counted before the other heads were there.
    assert.deepEqual(shown[2].cells, ["4 mm", "0 mm", "0 mm", "0 mm"]);
    assert.deepEqual(shown[4].cells, ["4", "2", "0", "0"]);
    assert.deepEqual(shown[5].cells[0], "1,200");
});

test("the navbar leaves the tool and filament changes to the tab", () => {
    const shown = format.counterRows(U1_COUNTERS, {
        labels: LABELS,
        locale: "en",
        units: {time: "dhms"},
        active: U1_ACTIVE.concat(["filamentChanges"])
    });
    assert.deepEqual(
        shown.map((row) => row.label),
        ["Extruder 1", "Extruder 2", "Extruder 4"]
    );
});

test("tool changes show without a printer setup only for several heads", () => {
    const labels = (counters) =>
        headTable(counters, TRIPS)
            .map((row) => row.label)
            .filter((label) => label.indexOf("changes") !== -1);
    assert.deepEqual(labels({...COUNTERS, toolChanges: [0]}), []);
    assert.deepEqual(labels({...COUNTERS, extrusion: [1, 2], toolChanges: [1, 2]}), [
        "Tool changes 1",
        "Tool changes 2"
    ]);
    assert.deepEqual(labels({...COUNTERS, filamentChanges: 3}), ["Filament changes"]);
});

test("a filament changer has its own row", () => {
    const shown = headTable({...COUNTERS, filamentChanges: 12}, TRIPS, [
        "extrusion",
        "filamentChanges"
    ]);
    assert.deepEqual(
        shown.map((row) => [row.label, row.cells[0]]),
        [
            ["Extruder", "152 mm"],
            ["Filament changes", "12"]
        ]
    );
});

// ~~ maintenance tasks

const TASK_LABELS = {
    printTime: "Print time",
    bedHeater: "Bed heater",
    hotendHeater: "Hotend heater",
    chamberHeater: "Chamber heater",
    axisX: "X axis",
    axisY: "Y axis",
    axisZ: "Z axis",
    extruder: "Extruder",
    toolChanges: "Tool changes",
    filamentChanges: "Filament changes",
    days: "Days"
};

test("trigger counters are times or distances", () => {
    assert.equal(format.counterKind("printTime"), "time");
    assert.equal(format.counterKind("heater:tool0"), "time");
    assert.equal(format.counterKind("fan:e1_fan"), "time");
    assert.equal(format.counterKind("axisX"), "distance");
    assert.equal(format.counterKind("extrusion"), "distance");
});

test("the prints are a count, shown last once counted", () => {
    assert.equal(format.counterKind("prints"), "count");
    assert.equal(format.counterKind("part:3:prints"), "count");
    assert.equal(format.counterLabel("prints", {prints: "Prints"}), "Prints");
    const plain = rows(COUNTERS);
    const shown = rows(Object.assign({prints: 12}, COUNTERS));
    assert.equal(shown.length, plain.length + 1);
    assert.deepEqual(shown[shown.length - 1], {label: "Prints", text: "12"});
});

test("the power-on time is a time, shown after the print time once counted", () => {
    assert.equal(format.counterKind("powerOnTime"), "time");
    assert.equal(format.dialogUnit("powerOnTime"), "h");
    const labels = {powerOnTime: "Power-on time"};
    assert.equal(format.counterLabel("powerOnTime", labels), "Power-on time");
    const plain = rows(COUNTERS);
    const shown = rows(Object.assign({powerOnTime: 185}, COUNTERS));
    assert.equal(shown.length, plain.length + 1);
    assert.equal(shown[1].text, "3m 05s");
});

test("a new task starts on the power-on time if it is counted", () => {
    assert.equal(format.defaultTaskCounter(["printTime", "powerOnTime"]), "powerOnTime");
    assert.equal(format.defaultTaskCounter(["printTime"]), "");
    assert.equal(format.defaultTaskCounter(null), "");
});

test("tool and filament changes are counts", () => {
    assert.equal(format.counterKind("toolChanges:tool2"), "count");
    assert.equal(format.counterKind("filamentChanges"), "count");
    assert.equal(format.counterKind("extrusion:tool2"), "distance");
    assert.equal(format.toDialogUnits("toolChanges:tool0", 500), 500);
    assert.equal(format.fromDialogUnits("filamentChanges", "250"), 250);
    assert.equal(format.dialogUnit("toolChanges:tool1"), "×");
    assert.equal(
        format.partText("count", {used: 312, interval: 500}, "en"),
        "312 × / 500 ×"
    );
});

test("tool head counters are named and numbered like the counter rows", () => {
    assert.equal(format.counterLabel("extrusion", TASK_LABELS, 4), "Extruder 1");
    assert.equal(format.counterLabel("extrusion:tool2", TASK_LABELS, 4), "Extruder 3");
    assert.equal(format.counterLabel("extrusion:tool1", TASK_LABELS, 1), "Extruder 2");
    assert.equal(
        format.counterLabel("toolChanges:tool0", TASK_LABELS, 4),
        "Tool changes 1"
    );
    assert.equal(
        format.counterLabel("filamentChanges", TASK_LABELS, 1),
        "Filament changes"
    );
    assert.equal(
        format.counterLabel("extrusion:tool0", TASK_LABELS, 4),
        "extrusion:tool0"
    );
    assert.equal(
        format.toolHeaterCount(["extrusion", "extrusion:tool1", "toolChanges:tool2"]),
        3
    );
});

test("trigger counters are named like the counter rows", () => {
    assert.equal(format.counterLabel("printTime", TASK_LABELS, 1), "Print time");
    assert.equal(format.counterLabel("extrusion", TASK_LABELS, 1), "Extruder");
    assert.equal(format.counterLabel("heater:bed", TASK_LABELS, 1), "Bed heater");
    assert.equal(format.counterLabel("heater:chamber", TASK_LABELS, 1), "Chamber heater");
    assert.equal(format.counterLabel("heater:tool0", TASK_LABELS, 1), "Hotend heater");
    assert.equal(format.counterLabel("heater:tool0", TASK_LABELS, 4), "Hotend heater 1");
    assert.equal(format.counterLabel("heater:tool3", TASK_LABELS, 4), "Hotend heater 4");
    assert.equal(format.counterLabel("heater:tool1", TASK_LABELS, 1), "Hotend heater 2");
    assert.equal(format.counterLabel("fan:e1_fan", FAN_LABELS, 1), "Part cooling fan 2");
    assert.equal(format.counterLabel("fan:cavity_fan", FAN_LABELS, 1), "cavity_fan");
    assert.equal(format.counterLabel("fan:fan3", FAN_LABELS, 1), "Fan 3");
    const single = {
        ...FAN_LABELS,
        fans: [
            {id: "part", role: "part", tool: 0},
            {id: "chamber", role: "chamber"}
        ]
    };
    assert.equal(format.counterLabel("fan:part", single, 1), "Part cooling fan");
    assert.equal(format.counterLabel("fan:chamber", single, 1), "Chamber fan");
    assert.equal(format.counterLabel("odd", TASK_LABELS, 1), "odd");
});

test("tool heaters are counted from the offered counters", () => {
    assert.equal(
        format.toolHeaterCount([
            "printTime",
            "heater:bed",
            "heater:tool0",
            "heater:tool1"
        ]),
        2
    );
    assert.equal(format.toolHeaterCount(undefined), 0);
});

test("intervals are entered in hours and metres", () => {
    assert.equal(format.toDialogUnits("printTime", 1800000), 500);
    assert.equal(format.toDialogUnits("axisX", 2500), 2.5);
    assert.equal(format.toDialogUnits("axisX", null), null);
    assert.equal(format.fromDialogUnits("heater:bed", "500"), 1800000);
    assert.equal(format.fromDialogUnits("extrusion", "2,5"), 2500);
    assert.equal(format.fromDialogUnits("extrusion", ""), null);
    assert.equal(format.dialogUnit("heater:tool0"), "h");
    assert.equal(format.dialogUnit("axisZ"), "m");
});

test("task amounts read used / interval in hours, metres or days", () => {
    assert.equal(
        format.partText("time", {used: 1123200, interval: 1800000}, "en"),
        "312 h / 500 h"
    );
    assert.equal(
        format.partText("time", {used: 5400, interval: 36000}, "en"),
        "1.5 h / 10 h"
    );
    assert.equal(
        format.partText("distance", {used: 54729, interval: 100000}, "en"),
        "54 m / 100 m"
    );
    assert.equal(
        format.partText("days", {used: 216000, interval: 180}, "en"),
        "2.5 d / 180 d"
    );
    assert.equal(
        format.partText("time", {used: null, interval: 1800000}, "en"),
        "- / 500 h"
    );
    assert.equal(
        format.partText("days", {used: 216000, interval: 180}, "de"),
        "2,5 d / 180 d"
    );
});

test("intervals show up to two decimals, without trailing zeros", () => {
    const time = (seconds) => format.partText("time", {used: 0, interval: seconds}, "en");
    assert.equal(time(1800), "0 h / 0.5 h");
    assert.equal(time(900), "0 h / 0.25 h");
    assert.equal(time(6300), "0 h / 1.75 h");
    assert.equal(time(45000), "0 h / 12.5 h");
    assert.equal(time(1800000), "0 h / 500 h");
    // 1/3 h is stored exactly but shown rounded.
    assert.equal(time(1200), "0 h / 0.33 h");
    assert.equal(
        format.partText("distance", {used: 0, interval: 1234567}, "en"),
        "0 m / 1,234.57 m"
    );
    assert.equal(
        format.partText("distance", {used: 0, interval: 1234567}, "de"),
        "0 m / 1.234,57 m"
    );
    assert.equal(format.partText("time", {used: 0, interval: 900}, "de"), "0 h / 0,25 h");
});

test("used amounts round down and drop a zero decimal", () => {
    // 96 % of a day must not read as the full day.
    assert.equal(
        format.partText("days", {used: 82800, interval: 1}, "en"),
        "0.9 d / 1 d"
    );
    assert.equal(format.partText("time", {used: 106, interval: 3600}, "en"), "0 h / 1 h");
    assert.equal(
        format.partText("time", {used: 35999, interval: 36000}, "en"),
        "9.9 h / 10 h"
    );
    assert.equal(
        format.partText("days", {used: 3542400, interval: 180}, "en"),
        "41 d / 180 d"
    );
    assert.equal(
        format.partText("time", {used: 7200, interval: 9000}, "en"),
        "2 h / 2.5 h"
    );
});

test("progress bars stay between 0 and 100 percent", () => {
    assert.equal(format.progressPercent(0.624), 62);
    assert.equal(format.progressPercent(2.2), 100);
    assert.equal(format.progressPercent(-1), 0);
    assert.equal(format.progressPercent(null), 0);
});

function stateTask(id, status, extra) {
    return Object.assign(
        {id: id, name: "Task " + id, state: {status: status}},
        extra || {}
    );
}

test("the worst status wins", () => {
    assert.equal(format.worstStatus([]), "ok");
    assert.equal(format.worstStatus([stateTask(1, "ok"), stateTask(2, "soon")]), "soon");
    assert.equal(format.worstStatus([stateTask(1, "due"), stateTask(2, "soon")]), "due");
    assert.equal(
        format.countStatus(
            [stateTask(1, "due"), stateTask(2, "due"), stateTask(3, "ok")],
            "due"
        ),
        2
    );
});

test("task rows put the further trigger first", () => {
    const task = {
        id: 1,
        name: "Nozzle",
        counter: "heater:tool0",
        notes: "brass",
        state: {
            counter: {used: 360000, interval: 3600000, progress: 0.1, status: "ok"},
            days: {used: 820800, interval: 10, progress: 0.95, status: "soon"},
            progress: 0.95,
            status: "soon"
        }
    };
    const rows = format.taskRows([task], {
        labels: TASK_LABELS,
        locale: "en",
        counters: ["heater:tool0"]
    });

    assert.equal(rows.length, 1);
    assert.equal(rows[0].status, "soon");
    assert.equal(rows[0].notes, "brass");
    assert.deepEqual(
        rows[0].parts.map((part) => [part.label, part.text, part.percent, part.status]),
        [
            ["Days", "9.5 d / 10 d", 95, "soon"],
            ["Hotend heater", "100 h / 1,000 h", 10, "ok"]
        ]
    );
});

test("a task on days only has one bar", () => {
    const rows = format.taskRows(
        [
            {
                id: 2,
                name: "Belts",
                counter: null,
                state: {
                    counter: null,
                    days: {used: 0, interval: 30, progress: 0, status: "ok"},
                    progress: 0,
                    status: "ok"
                }
            }
        ],
        {labels: TASK_LABELS, locale: "en", counters: []}
    );
    assert.deepEqual(
        rows[0].parts.map((part) => part.label),
        ["Days"]
    );
    assert.equal(rows[0].notes, "");
});

test("date inputs give the local start of the day, today gives null", () => {
    const now = new Date(2026, 10, 29, 15, 30);
    assert.equal(format.dateInputValue(now), "2026-11-29");
    assert.equal(format.dateInputToTimestamp("2026-11-29", now), null);
    assert.equal(format.dateInputToTimestamp("", now), null);
    assert.equal(format.dateInputToTimestamp("29.11.2026", now), null);
    assert.equal(
        format.dateInputToTimestamp("2026-06-01", now),
        new Date(2026, 5, 1).getTime() / 1000
    );
});

// ~~ one-time tasks and history

test("completed one-time tasks leave the task rows", () => {
    const tasks = [
        {
            id: 1,
            name: "Nozzle",
            recurring: true,
            completed: null,
            state: {counter: null, days: null, status: "ok"}
        },
        {id: 2, name: "PTFE", recurring: false, completed: 1764000000, state: null},
        {id: 3, name: "Hotend", recurring: false, completed: 1765000000, state: null},
        {
            id: 4,
            name: "Fan",
            recurring: false,
            completed: null,
            state: {counter: null, days: null, status: "due"}
        }
    ];
    const rows = format.taskRows(tasks, {
        labels: TASK_LABELS,
        locale: "en",
        counters: []
    });
    assert.deepEqual(
        rows.map((row) => [row.name, row.recurring]),
        [
            ["Nozzle", true],
            ["Fan", false]
        ]
    );
    assert.equal(format.worstStatus(tasks), "due");
    assert.equal(format.countStatus(tasks, "due"), 1);
});

test("the history says what was used since the last time", () => {
    const options = {labels: TASK_LABELS, locale: "en", counters: ["heater:tool0"]};
    assert.equal(
        format.usedText(
            {counter: "heater:tool0", counterUsed: 1123200, secondsUsed: 3542400},
            options
        ),
        "312 h Hotend heater · 41 d"
    );
    assert.equal(
        format.usedText(
            {counter: "axisX", counterUsed: 54729, secondsUsed: 216000},
            options
        ),
        "54 m X axis · 2.5 d"
    );
    assert.equal(
        format.usedText(
            {counter: null, counterUsed: null, secondsUsed: 2592000},
            options
        ),
        "30 d"
    );
    assert.equal(
        format.usedText(
            {counter: "heater:bed", counterUsed: null, secondsUsed: null},
            options
        ),
        "-"
    );
});

test("history rows keep the page as given, with note and user", () => {
    const entries = [
        {
            id: 3,
            taskId: 2,
            taskName: "Belts",
            doneAt: 2,
            note: "tight",
            noteHtml: "<p><strong>tight</strong></p>",
            counter: null,
            secondsUsed: 86400,
            recurring: true,
            user: "alice"
        },
        {
            id: 1,
            taskId: 9,
            taskName: "PTFE",
            doneAt: 0,
            note: "",
            counter: null,
            secondsUsed: null,
            recurring: false
        }
    ];
    const rows = format.historyRows(entries, {
        labels: TASK_LABELS,
        locale: "en",
        counters: []
    });
    assert.deepEqual(
        rows.map((row) => [row.id, row.taskName, row.user]),
        [
            [3, "Belts", "alice"],
            [1, "PTFE", ""]
        ]
    );
    assert.equal(rows[0].note, "tight");
    assert.equal(rows[0].noteHtml, "<p><strong>tight</strong></p>");
    assert.equal(rows[1].recurring, false);
    assert.equal(rows[1].used, "-");
});

test("only the entry the server names repeats its one-time task", () => {
    const entries = [
        {id: 5, taskId: 5, taskName: "PTFE", doneAt: 4, recurring: false},
        {id: 4, taskId: 1, taskName: "Belts", doneAt: 3, recurring: true},
        {id: 3, taskId: 5, taskName: "PTFE", doneAt: 2, recurring: false},
        {id: 2, taskId: 6, taskName: "Fan", doneAt: 1, recurring: false}
    ];
    const options = {
        labels: TASK_LABELS,
        locale: "en",
        counters: [],
        // Task 1 is recurring: never repeated, whatever the server sends.
        repeatable: {5: 5, 1: 4}
    };
    assert.deepEqual(
        format
            .historyRows(entries, options)
            .map((row) => [row.taskName, row.doneAt, row.canRepeat]),
        [
            ["PTFE", 4, true],
            ["Belts", 3, false],
            ["PTFE", 2, false],
            ["Fan", 1, false]
        ]
    );
    // A later page without the newest entry offers no Repeat.
    assert.deepEqual(
        format.historyRows(entries.slice(2), options).map((row) => row.canRepeat),
        [false, false]
    );
    assert.equal(
        format.historyRows(entries, {labels: TASK_LABELS, locale: "en", counters: []})[0]
            .canRepeat,
        false
    );
});

test("the export names counters like the task list, in its units", () => {
    const columns = format.exportCounters(
        ["heater:tool0", "printTime", "axisX", "prints", "fan:gone"],
        {
            labels: Object.assign({}, TASK_LABELS, {prints: "Prints"}),
            units: {distance: "m", extrusion: "auto", time: "h"},
            counters: ["heater:tool0"]
        }
    );
    assert.deepEqual(columns["heater:tool0"], {
        label: TASK_LABELS.hotendHeater,
        unit: "h",
        factor: 3600
    });
    assert.equal(columns.printTime.unit, "h");
    assert.deepEqual(columns.axisX, {label: TASK_LABELS.axisX, unit: "m", factor: 1000});
    assert.deepEqual(columns.prints, {label: "Prints", unit: "", factor: 1});
    assert.equal(typeof columns["fan:gone"].label, "string");
    assert.deepEqual(format.exportCounters([], {labels: TASK_LABELS}), {});
});

// ~~ schedule

const SCHEDULE_LABELS = {
    rateRecent: "Ø %(amount)s per day, last %(days)s days",
    rateLifetime: "Ø %(amount)s per day since tracking started",
    left: "%(amount)s left"
};

function ts(year, month, day, hour = 12) {
    return new Date(year, month, day, hour).getTime() / 1000;
}

test("the week start follows the setting or the language", () => {
    assert.equal(format.firstDayOfWeek("monday", 0), 1);
    assert.equal(format.firstDayOfWeek("sunday", 1), 0);
    assert.equal(format.firstDayOfWeek("locale", 6), 6);
    assert.equal(format.firstDayOfWeek("locale", undefined), 1);
    assert.deepEqual(
        format.rotateWeekdays(["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"], 1),
        ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
    );
});

test("a month is shown in whole weeks from the chosen first day", () => {
    // November 2026 starts on a Sunday.
    const monday = format.scheduleWeeks(2026, 10, 1, new Date(2026, 10, 29));
    assert.equal(monday.length, 6);
    assert.deepEqual(
        monday[0].map((d) => d.key),
        [
            "2026-10-26",
            "2026-10-27",
            "2026-10-28",
            "2026-10-29",
            "2026-10-30",
            "2026-10-31",
            "2026-11-01"
        ]
    );
    assert.equal(monday[0][6].inMonth, true);
    assert.equal(monday[0][0].inMonth, false);
    assert.equal(monday[5][6].key, "2026-12-06");
    assert.equal(monday[4][6].isToday, true);

    const sunday = format.scheduleWeeks(2026, 10, 0, new Date(2026, 10, 29));
    assert.equal(sunday.length, 5);
    assert.equal(sunday[0][0].key, "2026-11-01");
    assert.equal(sunday[4][6].key, "2026-12-05");
});

test("weeks cross the year and keep every day once", () => {
    const weeks = format.scheduleWeeks(2027, 0, 1, null);
    const keys = weeks.flat().map((d) => d.key);
    assert.equal(keys[0], "2026-12-28");
    assert.equal(new Set(keys).size, keys.length);
    assert.equal(weeks.flat().filter((d) => d.inMonth).length, 31);
});

test("the range runs from the first shown day to the end of the last", () => {
    const range = format.scheduleRange(format.scheduleWeeks(2026, 10, 1, null));
    assert.equal(range.start, new Date(2026, 9, 26).getTime() / 1000);
    assert.equal(range.end, new Date(2026, 11, 7).getTime() / 1000);
});

test("entries go on their day, due tasks on today, the most urgent first", () => {
    const today = new Date(2026, 10, 29, 9);
    const days = format.scheduleEntries(
        {
            done: [{taskName: "Clean bed", doneAt: ts(2026, 10, 21, 18)}],
            tasks: [
                {
                    name: "Nozzle",
                    state: {status: "due"},
                    forecast: {dueAt: ts(2026, 10, 19), dueSince: ts(2026, 10, 19)}
                },
                {
                    name: "Grease",
                    state: {status: "soon"},
                    forecast: {dueAt: ts(2026, 11, 4), projected: true}
                },
                {
                    name: "Belts",
                    state: {status: "ok"},
                    forecast: {dueAt: ts(2026, 10, 29, 20), projected: false}
                },
                {name: "Rail", state: {status: "ok"}, forecast: {dueAt: null}}
            ]
        },
        today
    );

    assert.deepEqual(Object.keys(days).sort(), [
        "2026-11-21",
        "2026-11-29",
        "2026-12-04"
    ]);
    assert.deepEqual(
        days["2026-11-29"].map((e) => [e.name, e.kind]),
        [
            ["Nozzle", "due"],
            ["Belts", "ok"]
        ]
    );
    assert.equal(days["2026-11-29"][0].projected, false);
    assert.equal(days["2026-12-04"][0].projected, true);
    assert.equal(days["2026-11-21"][0].kind, "done");
});

test("the rate says how much is used per day and over what time", () => {
    const options = {labels: SCHEDULE_LABELS, locale: "en"};
    assert.equal(
        format.rateText(
            {perDay: 1.6 * 3600, days: 30, basis: "recent"},
            "printTime",
            options
        ),
        "Ø 1.6 h per day, last 30 days"
    );
    assert.equal(
        format.rateText(
            {perDay: 25 * 60, days: 12.4, basis: "recent"},
            "heater:bed",
            options
        ),
        "Ø 25 min per day, last 12 days"
    );
    assert.equal(
        format.rateText(
            {perDay: 12000, days: 4, basis: "lifetime"},
            "extrusion",
            options
        ),
        "Ø 12 m per day since tracking started"
    );
    assert.equal(format.rateText(null, "printTime", options), "");
});

test("counts read as they are in the history, the rate and what is left", () => {
    const options = {labels: {...TASK_LABELS, ...SCHEDULE_LABELS}, locale: "en"};
    assert.equal(
        format.usedText(
            {counter: "toolChanges:tool1", counterUsed: 42, secondsUsed: null},
            {...options, counters: ["toolChanges:tool0", "toolChanges:tool1"]}
        ),
        "42 × Tool changes 2"
    );
    assert.equal(
        format.rateText(
            {perDay: 2.5, days: 30, basis: "recent"},
            "filamentChanges",
            options
        ),
        "Ø 2.5 × per day, last 30 days"
    );
    assert.equal(
        format.leftText(
            {counter: "filamentChanges", interval: 500, state: {counter: {used: 380}}},
            options
        ),
        "120 × left"
    );
});

test("the counter trigger says what is left", () => {
    const options = {labels: SCHEDULE_LABELS, locale: "en"};
    const task = {
        counter: "printTime",
        interval: 100 * 3600,
        state: {counter: {used: 92 * 3600}}
    };
    assert.equal(format.leftText(task, options), "8 h left");
    assert.equal(
        format.leftText({...task, state: {counter: {used: 120 * 3600}}}, options),
        "0 h left"
    );
    assert.equal(format.leftText({counter: null}, options), "");
});

test("day differences count calendar days", () => {
    const today = new Date(2026, 10, 29, 23, 30);
    assert.equal(format.dayDifference(ts(2026, 10, 29, 1), today), 0);
    assert.equal(format.dayDifference(ts(2026, 10, 30, 0), today), 1);
    assert.equal(format.dayDifference(ts(2026, 11, 4), today), 5);
});

test("the date part of a date and time format is kept", () => {
    assert.equal(format.dateOnlyFormat("YYYY-MM-DD HH:mm"), "YYYY-MM-DD");
    assert.equal(format.dateOnlyFormat("DD.MM.YYYY HH:mm"), "DD.MM.YYYY");
    assert.equal(format.dateOnlyFormat("MM/DD/YYYY h:mm A"), "MM/DD/YYYY");
    assert.equal(format.dateOnlyFormat(""), "YYYY-MM-DD");
    assert.equal(format.fill("%(a)s and %(b)d", {a: "x", b: 2}), "x and 2");
});

// ~~ alerts

function alertTask(id, name, status, alertedAt, extra) {
    return Object.assign(
        {
            id: id,
            name: name,
            alerts: true,
            alertedAt: alertedAt,
            completed: null,
            state: {status: status}
        },
        extra
    );
}

const ALERT_TASKS = [
    alertTask(1, "Nozzle", "due", 200),
    alertTask(2, "Belts", "soon", 100),
    alertTask(3, "Rods", "ok", 50),
    alertTask(4, "Quiet", "due", 300, {alerts: false}),
    alertTask(5, "Once", "due", 300, {completed: 400, state: null}),
    alertTask(6, "Fresh", "due", null)
];

test("a first visit shows every task due soon or due with alerts on", () => {
    assert.deepEqual(
        format.pendingAlerts(ALERT_TASKS, null).map((entry) => entry.name),
        ["Nozzle", "Belts", "Fresh"]
    );
});

test("a later visit shows only what was alerted since", () => {
    assert.deepEqual(format.pendingAlerts(ALERT_TASKS, 100), [
        {id: 1, name: "Nozzle", status: "due", alertedAt: 200}
    ]);
    assert.deepEqual(format.pendingAlerts(ALERT_TASKS, 200), []);
});

test("an alert that climbs again replaces its entry", () => {
    const shown = [{id: 2, name: "Belts", status: "soon", alertedAt: 100}];
    const merged = format.mergeAlerts(shown, [
        {id: 2, name: "Belts", status: "due", alertedAt: 150},
        {id: 1, name: "Nozzle", status: "due", alertedAt: 150}
    ]);
    assert.deepEqual(
        merged.map((entry) => [entry.name, entry.status]),
        [
            ["Belts", "due"],
            ["Nozzle", "due"]
        ]
    );
});

test("alerts drop out once their task is done, deleted or quiet", () => {
    const shown = [
        {id: 1, name: "Nozzle", status: "soon", alertedAt: 100},
        {id: 3, name: "Rods", status: "soon", alertedAt: 100},
        {id: 4, name: "Quiet", status: "due", alertedAt: 100},
        {id: 9, name: "Gone", status: "due", alertedAt: 100}
    ];
    assert.deepEqual(format.currentAlerts(shown, ALERT_TASKS), [
        {id: 1, name: "Nozzle", status: "due", alertedAt: 100}
    ]);
});

test("the notice puts due tasks first and keeps the latest alert time", () => {
    const summary = format.alertSummary([
        {id: 2, name: "Belts", status: "soon", alertedAt: 100},
        {id: 1, name: "Nozzle", status: "due", alertedAt: 200},
        {id: 6, name: "Fresh", status: "due", alertedAt: null}
    ]);
    assert.equal(summary.type, "error");
    assert.deepEqual(
        summary.due.map((entry) => entry.name),
        ["Fresh", "Nozzle"]
    );
    assert.deepEqual(
        summary.soon.map((entry) => entry.name),
        ["Belts"]
    );
    assert.equal(summary.seen, 200);
    assert.equal(
        format.alertSummary([{id: 2, name: "Belts", status: "soon", alertedAt: null}])
            .type,
        "notice"
    );
    assert.equal(format.alertSummary([]).seen, 0);
});

test("the print start warning lists due tasks with alerts on", () => {
    assert.deepEqual(
        format.dueForPrintStart(ALERT_TASKS).map((task) => task.name),
        ["Fresh", "Nozzle"]
    );
});

// ~~ counter table heads

const COLUMN_OPTIONS = {
    texts: {
        lifetime: "Lifetime",
        currentJob: "Current job",
        lastJob: "Last job",
        tripA: "Trip A",
        tripB: "Trip B",
        since: "since %(date)s",
        ended: "ended %(date)s",
        noJob: "No print yet",
        reset: "Reset %(name)s"
    },
    sprintf: (text, values) => text.replace(/%\((\w+)\)s/g, (match, key) => values[key]),
    dateText: (timestamp) => "D" + timestamp,
    dateTitle: (timestamp) => "T" + timestamp
};

function columns(counters, trips) {
    return format.counterColumns(counters, trips, COLUMN_OPTIONS);
}

test("every column head has every field the bindings read", () => {
    const fields = ["key", "title", "detail", "detailTitle", "resettable", "resetTitle"];
    for (const trips of [TRIPS, null, {...TRIPS, job: null}]) {
        for (const column of columns(COUNTERS, trips)) {
            assert.deepEqual(Object.keys(column).sort(), [...fields].sort());
        }
    }
});

test("the heads say since when each column counts", () => {
    assert.deepEqual(
        columns(COUNTERS, TRIPS).map((column) => [
            column.key,
            column.title,
            column.detail,
            column.detailTitle
        ]),
        [
            ["lifetime", "Lifetime", "since D1764347000", "T1764347000"],
            ["job", "Last job", "ended D1764421920", "T1764421920"],
            ["a", "Trip A", "since D1764403200", "T1764403200"],
            ["b", "Trip B", "since D1764347000", "T1764347000"]
        ]
    );
});

test("a running job counts since its start", () => {
    const job = {...TRIPS.job, running: true, endedAt: null};
    const head = columns(COUNTERS, {...TRIPS, job})[1];
    assert.equal(head.title, "Current job");
    assert.equal(head.detail, "since D1764421320");
});

test("before the first print the job says so", () => {
    const head = columns(COUNTERS, {...TRIPS, job: null})[1];
    assert.deepEqual(
        [head.title, head.detail, head.detailTitle],
        ["Last job", "No print yet", ""]
    );
});

test("only the trips can be reset", () => {
    const heads = columns(COUNTERS, TRIPS);
    assert.deepEqual(
        heads.map((column) => column.resettable),
        [false, false, true, true]
    );
    assert.deepEqual(
        heads.map((column) => column.resetTitle),
        ["", "", "Reset Trip A", "Reset Trip B"]
    );
});

test("without counters and trips the heads have no dates", () => {
    assert.deepEqual(
        columns(null, null).map((column) => column.detail),
        ["", "No print yet", "", ""]
    );
});

test("the printer setup decides which counters show", () => {
    const counters = {
        printTime: 3600,
        axisX: 1000,
        axisY: 2000,
        axisZ: 300,
        extrusion: [5000],
        heaterTime: {bed: 60, tool0: 120}
    };
    const options = {labels: LABELS, locale: "en", units: {time: "hms"}};

    const all = format.counterRows(counters, options).map((row) => row.label);
    assert.ok(all.includes("X axis"));

    const active = ["printTime", "heater:tool0", "heater:tool1", "heater:chamber"];
    const rows = format.counterRows(counters, Object.assign({active: active}, options));
    assert.deepEqual(
        rows.map((row) => row.label),
        ["Print time", "Hotend heater 1", "Hotend heater 2", "Chamber heater"]
    );
    // A heater of the setup shows before it is reported.
    assert.equal(rows[2].text, "00:00:00");

    const table = format.counterTable(
        counters,
        null,
        Object.assign({active: ["axisZ"]}, options)
    );
    assert.deepEqual(
        table.map((row) => row.label),
        ["Z axis"]
    );
});

test("a task on a switched off counter shows it off", () => {
    const tasks = [
        {
            id: 1,
            name: "Nozzle",
            counter: "printTime",
            state: {
                status: "ok",
                progress: 0.2,
                counter: {
                    used: 7200,
                    interval: 36000,
                    progress: null,
                    status: "ok",
                    disabled: true
                },
                days: {used: 86400, interval: 5, progress: 0.2, status: "ok"}
            }
        }
    ];
    const rows = format.taskRows(tasks, {labels: LABELS, locale: "en", counters: []});
    const counterPart = rows[0].parts.find((part) => part.kind === "counter");
    const daysPart = rows[0].parts.find((part) => part.kind === "days");

    assert.equal(counterPart.off, true);
    assert.equal(counterPart.status, "off");
    assert.equal(counterPart.percent, 100);
    assert.equal(daysPart.off, false);
    assert.equal(rows[0].parts[0].kind, "days");
});

// ~~ motors of CoreXY and the like

const MOTOR_LABELS = {...LABELS, motor: "Motor"};

test("motors show in the table only, after the axes", () => {
    const counters = {...COUNTERS, motorTravel: {b: 400, a: 1200}};
    const trips = {
        ...TRIPS,
        a: {startedAt: 1, counters: {...JOB_COUNTERS, motorTravel: {a: 20}}}
    };
    const options = {labels: MOTOR_LABELS, locale: "en", units: {time: "dhms"}};
    const tableRows = format.counterTable(counters, trips, options);
    const labels = tableRows.map((row) => row.label);

    assert.deepEqual(
        labels.slice(labels.indexOf("Z axis"), labels.indexOf("Z axis") + 3),
        ["Z axis", "Motor A", "Motor B"]
    );
    assert.deepEqual(tableRows[labels.indexOf("Motor A")].cells, [
        "1.200 m",
        "0 mm",
        "20 mm",
        "0 mm"
    ]);
    assert.ok(
        format
            .counterRows(counters, options)
            .every((row) => row.label.indexOf("Motor") === -1)
    );
});

test("only the counted motors show and name the task counters", () => {
    const rowsShown = format.counterTable(
        {...COUNTERS, motorTravel: {a: 1, b: 2}},
        null,
        {
            labels: MOTOR_LABELS,
            locale: "en",
            units: {time: "dhms"},
            active: ["printTime", "motor:b"]
        }
    );
    assert.deepEqual(
        rowsShown.map((row) => row.label),
        ["Print time", "Motor B"]
    );
    assert.equal(format.counterLabel("motor:a", MOTOR_LABELS, 1), "Motor A");
    assert.equal(format.counterKind("motor:a"), "distance");
    assert.equal(format.dialogUnit("motor:b"), "m");
});

// Air filters as the plugin sends them: one switched by hand, one on a fan.
const FILTER_LABELS = {
    ...LABELS,
    airFilter: "Air filter",
    removedFilter: "Deleted air filter",
    filters: [
        {
            id: "2",
            name: "HEPA",
            place: "lid",
            source: "manual",
            manual: true,
            running: true
        },
        {id: "10", name: "Carbon", place: "", source: "fan", manual: null, running: false}
    ]
};

test("air filters show in the navbar and the table, after the times", () => {
    const counters = {...COUNTERS, filterTime: {2: 7200, 10: 60, 7: 30}};
    const trips = {
        ...TRIPS,
        a: {startedAt: 1, counters: {...JOB_COUNTERS, filterTime: {2: 600}}}
    };
    const options = {labels: FILTER_LABELS, locale: "en", units: {time: "dhms"}};

    const navbar = format.counterRows(counters, options).map((row) => row.label);
    assert.deepEqual(navbar.slice(3, 7), [
        "HEPA (lid)",
        "Carbon",
        "Deleted air filter",
        "X axis"
    ]);
    const tableRows = format.counterTable(counters, trips, options);
    const hepa = tableRows.find((row) => row.label === "HEPA (lid)");
    assert.deepEqual(hepa, {
        filterId: "2",
        manual: true,
        running: true,
        label: "HEPA (lid)",
        cells: ["2h 00m 00s", "0s", "10m 00s", "0s"]
    });
    const carbon = tableRows.find((row) => row.label === "Carbon");
    assert.equal(carbon.manual, null);
    assert.equal(carbon.running, false);
});

test("only the counted air filters show", () => {
    const counters = {...COUNTERS, filterTime: {2: 7200, 10: 60}};
    const labels = format
        .counterRows(counters, {
            labels: FILTER_LABELS,
            locale: "en",
            units: {time: "dhms"},
            active: ["printTime", "filter:10"]
        })
        .map((row) => row.label);
    assert.deepEqual(labels, ["Print time", "Carbon"]);
});

test("air filter counters are times named like their rows", () => {
    assert.equal(format.counterKind("filter:2"), "time");
    assert.equal(format.counterLabel("filter:2", FILTER_LABELS, 1), "HEPA (lid)");
    assert.equal(
        format.counterLabel("filter:99", FILTER_LABELS, 1),
        "Deleted air filter"
    );
    assert.equal(format.toDialogUnits("filter:2", 7200), 2);
});

// ~~ display units

const PICKED = {distance: "km", extrusion: "m", time: "h"};

test("counters show in the picked units, extrusion in its own", () => {
    const picked = format.counterRows(COUNTERS, {
        labels: LABELS,
        locale: "en",
        units: PICKED
    });
    assert.deepEqual(picked, [
        {label: "Print time", text: "1.0 h"},
        {label: "Bed heater", text: "1.5 h"},
        {label: "Hotend heater", text: "1.1 h"},
        {label: "X axis", text: "0.001 km"},
        {label: "Y axis", text: "0.001 km"},
        {label: "Z axis", text: "0.000 km"},
        {label: "Extruder", text: "0.152 m"}
    ]);
});

test("every unit has its decimals and the locale's separators", () => {
    assert.equal(format.formatFixed(1234567, "mm", "en"), "1,234,567 mm");
    assert.equal(format.formatFixed(1234567, "cm", "de"), "123.456,7 cm");
    assert.equal(format.formatFixed(1234567, "m", "en"), "1,234.567 m");
    assert.equal(format.formatFixed(1234567, "km", "en"), "1.235 km");
    assert.equal(format.formatFixed(5430, "min", "en"), "91 min");
    assert.equal(format.formatFixed(5430, "h", "en"), "1.5 h");
    assert.equal(format.formatFixed(129600, "d", "en"), "1.50 d");
    assert.equal(format.formatFixed(null, "h", "en"), "-");
});

test("a unit that does not fit the measure counts as automatic", () => {
    assert.equal(format.fixedUnit("distance", {distance: "h"}), null);
    assert.equal(format.fixedUnit("time", {time: "dhms"}), null);
    assert.equal(format.fixedUnit("time", {time: "d"}), "d");
    assert.equal(format.fixedUnit("extrusion", {distance: "km"}), null);
    assert.equal(format.fixedUnit("distance", undefined), null);
});

test("the counter table uses the picked units in every column", () => {
    const table = format.counterTable(
        COUNTERS,
        {job: {counters: {...COUNTERS, printTime: 1800, axisX: 50}}},
        {labels: LABELS, locale: "en", units: {...PICKED, time: "min"}}
    );
    assert.deepEqual(table[0].cells, ["60 min", "30 min", "-", "-"]);
    const axisX = table.find((row) => row.label === "X axis");
    assert.deepEqual(axisX.cells, ["0.001 km", "0.000 km", "-", "-"]);
});

test("extrusion keys follow the extrusion unit, motors the distance unit", () => {
    assert.equal(format.counterMeasure("extrusion"), "extrusion");
    assert.equal(format.counterMeasure("extrusion:tool2"), "extrusion");
    assert.equal(format.counterMeasure("motor:a"), "distance");
    assert.equal(format.counterMeasure("axisZ"), "distance");
    assert.equal(format.counterMeasure("fan:fan"), "time");
    assert.equal(format.counterMeasure("filamentChanges"), "count");
});

test("the task dialog takes intervals in the picked units", () => {
    assert.equal(format.dialogUnit("printTime", PICKED), "h");
    assert.equal(format.dialogUnit("axisX", PICKED), "km");
    assert.equal(format.dialogUnit("extrusion:tool1", PICKED), "m");
    assert.equal(format.dialogUnit("heater:bed", {time: "d"}), "d");
    assert.equal(format.dialogUnit("heater:bed", {time: "hms"}), "h");
    assert.equal(format.dialogUnit("filamentChanges", PICKED), "×");
    assert.equal(format.toDialogUnits("axisX", 2500000, PICKED), 2.5);
    assert.equal(format.toDialogUnits("heater:bed", 172800, {time: "d"}), 2);
    assert.equal(format.fromDialogUnits("axisY", "1,5", PICKED), 1500000);
    assert.equal(format.fromDialogUnits("printTime", "90", {time: "min"}), 5400);
    assert.equal(format.fromDialogUnits("extrusion", "250", {extrusion: "cm"}), 2500);
});

test("task bars, history, rate and what is left use the picked units", () => {
    assert.equal(
        format.partText("time", {used: 1123200, interval: 1800000}, "en", {time: "d"}),
        "13 d / 20.83 d"
    );
    assert.equal(
        format.partText("distance", {used: 2500000, interval: 30000000}, "en", PICKED),
        "2.5 km / 30 km"
    );
    assert.equal(
        format.partText("extrusion", {used: 54729, interval: 100000}, "en", {
            extrusion: "cm"
        }),
        "5,472 cm / 10,000 cm"
    );
    const options = {
        labels: {...TASK_LABELS, ...SCHEDULE_LABELS},
        locale: "en",
        units: {distance: "km", time: "min"},
        counters: []
    };
    assert.equal(
        format.usedText(
            {counter: "printTime", counterUsed: 5400, secondsUsed: null},
            options
        ),
        "90 min Print time"
    );
    assert.equal(
        format.rateText(
            {perDay: 2 * 3600, days: 30, basis: "recent"},
            "printTime",
            options
        ),
        "Ø 120 min per day, last 30 days"
    );
    assert.equal(
        format.rateText({perDay: 4500, days: 30, basis: "recent"}, "axisX", options),
        "Ø 0.0045 km per day, last 30 days"
    );
    assert.equal(
        format.leftText(
            {counter: "axisX", interval: 30000000, state: {counter: {used: 27500000}}},
            options
        ),
        "2.5 km left"
    );
});

test("task rows show the picked unit of their counter", () => {
    const rows = format.taskRows(
        [
            {
                id: 1,
                name: "Belts",
                counter: "motor:a",
                interval: 30000000,
                state: {
                    status: "ok",
                    counter: {used: 3000000, interval: 30000000, progress: 0.1}
                }
            }
        ],
        {labels: TASK_LABELS, locale: "en", units: PICKED, counters: []}
    );
    assert.equal(rows[0].parts[0].text, "3 km / 30 km");
});

const REPORT_OPTIONS = {
    labels: {
        printTime: "Print time",
        bedHeater: "Bed heater",
        hotendHeater: "Hotend heater",
        axisX: "X axis",
        axisY: "Y axis",
        axisZ: "Z axis",
        extruder: "Extruder",
        toolChanges: "Tool changes",
        filamentChanges: "Filament changes"
    },
    locale: "en",
    units: {},
    dateText: (timestamp) => "T" + timestamp,
    texts: {
        file: "File",
        result: "Result",
        results: {success: "Finished", canceled: "Cancelled"},
        started: "Started",
        ended: "Ended",
        wear: "Wear",
        noWear: "Nothing counted",
        tasks: "Maintenance tasks",
        noTasks: "No task moved",
        buildPlate: "Build plate",
        statuses: {ok: "Planned", soon: "Due soon", due: "Due"}
    }
};

test("the job report lists only what the print counted", () => {
    const text = format.jobReportText(
        {
            apiVersion: 1,
            job: {path: "part.gcode", origin: "local", status: "success"},
            startedAt: 100,
            endedAt: 200,
            counters: {
                printTime: 3725,
                axisX: 1500,
                axisY: 0,
                axisZ: 12,
                extrusion: [30],
                heaterTime: {bed: 3600, tool0: 0}
            },
            tasks: [
                {
                    name: "Clean nozzle",
                    before: {progress: 0.45, status: "ok"},
                    after: {progress: 0.9, status: "soon"}
                },
                {
                    name: "Lube rods",
                    before: {progress: 0.2, status: "ok"},
                    after: {progress: 0.25, status: "ok"}
                }
            ]
        },
        REPORT_OPTIONS
    );

    assert.equal(
        text,
        [
            "File: part.gcode",
            "Result: Finished",
            "Started: T100",
            "Ended: T200",
            "",
            "Wear",
            "  Print time: 1h 02m 05s",
            "  Bed heater: 1h 00m 00s",
            "  X axis: 1.500 m",
            "  Z axis: 12 mm",
            "  Extruder: 30 mm",
            "",
            "Maintenance tasks",
            "  Clean nozzle: 45 % → 90 %, Planned → Due soon",
            "  Lube rods: 20 % → 25 %, Planned"
        ].join("\n")
    );
});

test("the job report names the plate and the print it counted", () => {
    const options = Object.assign({}, REPORT_OPTIONS, {
        labels: Object.assign({prints: "Prints"}, REPORT_OPTIONS.labels)
    });
    const text = format.jobReportText(
        {
            job: {status: "success"},
            counters: {printTime: 0, prints: 1, extrusion: [0]},
            tasks: [],
            buildPlate: {bedType: "Textured PEI Plate", plateRef: "#2", status: "match"}
        },
        options
    );

    assert.equal(
        text,
        [
            "Result: Finished",
            "Build plate: Textured PEI Plate, #2",
            "",
            "Wear",
            "  Prints: 1",
            "",
            "Maintenance tasks",
            "  No task moved"
        ].join("\n")
    );
});

test("an empty job report says that nothing was counted", () => {
    const text = format.jobReportText(
        {job: {status: "canceled"}, counters: {printTime: 0, extrusion: [0]}, tasks: []},
        REPORT_OPTIONS
    );

    assert.equal(
        text,
        [
            "Result: Cancelled",
            "",
            "Wear",
            "  Nothing counted",
            "",
            "Maintenance tasks",
            "  No task moved"
        ].join("\n")
    );
    assert.equal(format.jobReportText(null, REPORT_OPTIONS), "");
});

test("part quantities show up to three decimals in the locale", () => {
    assert.equal(format.formatQuantity(1, "en"), "1");
    assert.equal(format.formatQuantity(0.5, "de"), "0,5");
    assert.equal(format.formatQuantity(1.23456, "en"), "1.235");
    assert.equal(format.formatQuantity(undefined, "en"), "1");
});

test("only http and https part references become links", () => {
    assert.equal(
        format.partLink(" https://example.com/nozzle "),
        "https://example.com/nozzle"
    );
    assert.equal(format.partLink("HTTP://example.com"), "HTTP://example.com");
    assert.equal(format.partLink("E3D-V6-04"), null);
    assert.equal(format.partLink("javascript:alert(1)"), null);
    assert.equal(format.partLink("www.example.com"), null);
    assert.equal(format.partLink("https://exa mple.com"), null);
    assert.equal(format.partLink(""), null);
});

test("parts read as one line and as items", () => {
    const parts = [
        {name: "Nozzle 0.4", quantity: 2, ref: "https://example.com/n"},
        {name: "PTFE tube", quantity: 0.5, ref: "PT-50"}
    ];
    assert.equal(format.partsText(parts, "en"), "2× Nozzle 0.4, 0.5× PTFE tube");
    assert.equal(format.partsText([], "en"), "");
    assert.equal(format.partsText(undefined, "en"), "");
    assert.deepEqual(format.partItems(parts, "de"), [
        {
            text: "2× Nozzle 0.4",
            ref: "https://example.com/n",
            link: "https://example.com/n"
        },
        {text: "0,5× PTFE tube", ref: "PT-50", link: null}
    ]);
});

test("dialog part rows are cleaned up for the server", () => {
    assert.deepEqual(
        format.cleanParts([
            {quantity: " 2 ", name: " Nozzle ", ref: " N-1 ", used: true},
            {quantity: "0,5", name: "PTFE", ref: ""},
            {quantity: "", name: "Grease", ref: ""},
            {quantity: "1", name: " ", ref: " "},
            {quantity: "1", name: "Belt", ref: "", used: false},
            {quantity: "two", name: "Screw", ref: ""},
            {quantity: "1", name: "", ref: "only a number"}
        ]),
        [
            {name: "Nozzle", quantity: 2, ref: "N-1"},
            {name: "PTFE", quantity: 0.5, ref: ""},
            {name: "Grease", quantity: 1, ref: ""},
            {name: "Screw", quantity: "two", ref: ""},
            {name: "", quantity: 1, ref: "only a number"}
        ]
    );
    assert.deepEqual(format.cleanParts(undefined), []);
});

test("part names come from tasks and history once, sorted", () => {
    assert.deepEqual(
        format.partNames(
            [{parts: [{name: "Nozzle"}, {name: "belt"}]}, {}],
            [{parts: [{name: " nozzle "}, {name: "Grease"}]}]
        ),
        ["belt", "Grease", "Nozzle"]
    );
});

test("task and history rows carry their parts", () => {
    const parts = [{name: "Nozzle", quantity: 1, ref: ""}];
    const rows = format.taskRows([{id: 1, name: "Swap", parts: parts, state: {}}], {
        labels: {},
        locale: "en"
    });
    assert.equal(rows[0].partsText, "1× Nozzle");
    const history = format.historyRows(
        [
            {id: 1, taskId: 1, taskName: "Swap", parts: parts},
            {id: 2, taskId: 1, taskName: "Swap"}
        ],
        {labels: {}, locale: "en", tasks: []}
    );
    assert.deepEqual(history[0].partItems, [{text: "1× Nozzle", ref: "", link: null}]);
    assert.deepEqual(history[1].partItems, []);
});

// ~~ tracked parts

const PART_LABELS = Object.assign({}, LABELS, {
    motor: "Motor",
    removedPart: "Deleted part",
    metrics: {
        printTime: "Print time",
        heaterTime: "Heater time",
        extrusion: "Extrusion",
        travel: "Travel",
        fanTime: "Fan time",
        toolChanges: "Tool changes",
        filamentChanges: "Filament changes"
    },
    places: {
        printer: "Whole printer",
        toolHead: "Tool head",
        bed: "Heated bed",
        chamber: "Heated chamber",
        filamentChanger: "Filament changer"
    },
    statuses: {installed: "Installed", stock: "In stock", retired: "Retired"},
    parts: [{id: 3, name: "Nozzle 0.4"}]
});

test("part counters are parsed, labelled and measured by their metric", () => {
    assert.deepEqual(format.parsePartKey("part:3:extrusion"), {
        id: 3,
        metric: "extrusion"
    });
    assert.equal(format.parsePartKey("part:03:extrusion"), null);
    assert.equal(format.parsePartKey("part:3:colour"), null);
    assert.equal(
        format.counterLabel("part:3:extrusion", PART_LABELS, 1),
        "#3 Nozzle 0.4: Extrusion"
    );
    assert.equal(
        format.counterLabel("part:9:printTime", PART_LABELS, 1),
        "#9 Deleted part: Print time"
    );
    assert.equal(format.counterKind("part:3:extrusion"), "distance");
    assert.equal(format.counterMeasure("part:3:extrusion"), "extrusion");
    assert.equal(format.counterKind("part:3:heaterTime"), "time");
    assert.equal(format.counterKind("part:3:toolChanges"), "count");
    assert.equal(format.dialogUnit("part:3:travel", {}), "m");
});

test("places are named like the counters", () => {
    assert.equal(format.placeLabel("tool0", PART_LABELS, 1), "Tool head");
    assert.equal(format.placeLabel("tool1", PART_LABELS, 2), "Tool head 2");
    assert.equal(format.placeLabel("bed", PART_LABELS, 1), "Heated bed");
    assert.equal(format.placeLabel("axisY", PART_LABELS, 1), "Y axis");
    assert.equal(format.placeLabel("motor:a", PART_LABELS, 1), "Motor A");
    assert.equal(format.placeLabel(null, PART_LABELS, 1), "");
    assert.equal(format.placeToolCount([{key: "tool0"}, {key: "bed"}, "tool1"]), 2);
});

const PARTS = [
    {
        id: 2,
        name: "Spare",
        ref: "",
        status: "stock",
        place: null,
        lastPlace: null,
        metrics: [],
        totals: {}
    },
    {
        id: 3,
        name: "Nozzle 0.4",
        ref: "https://example.com/n",
        notes: "hardened",
        status: "installed",
        place: "tool0",
        installedAt: 1000,
        metrics: ["printTime", "extrusion"],
        totals: {printTime: 3600, extrusion: 1500}
    },
    {
        id: 1,
        name: "Old belt",
        ref: "GT2",
        status: "retired",
        place: null,
        lastPlace: "axisX",
        metrics: ["travel"],
        totals: {travel: 12000000}
    }
];

function partRows(filter, live) {
    return format.partRows(
        PARTS,
        live || {},
        {
            labels: PART_LABELS,
            locale: "en",
            units: {},
            tools: 1,
            dateText: (timestamp) => "T" + timestamp
        },
        filter
    );
}

test("the parts table lists installed parts, then spares, then retired ones", () => {
    const rows = partRows("all");
    assert.deepEqual(
        rows.map((row) => row.number),
        ["#3", "#2", "#1"]
    );
    const nozzle = rows[0];
    assert.equal(nozzle.statusText, "Installed");
    assert.equal(nozzle.placeText, "Tool head");
    assert.equal(nozzle.sinceText, "T1000");
    assert.equal(nozzle.link, "https://example.com/n");
    assert.deepEqual(nozzle.metrics, [
        {metric: "printTime", label: "Print time", text: "1h 00m 00s"},
        {metric: "extrusion", label: "Extrusion", text: "1.500 m"}
    ]);
    const retired = partRows("retired");
    assert.deepEqual(
        retired.map((row) => [row.number, row.placeText, row.sinceText]),
        [["#1", "X axis", ""]]
    );
    const numbers = (filter) => partRows(filter).map((row) => row.number);
    assert.deepEqual(numbers("installed"), ["#3"]);
    assert.deepEqual(numbers("stock"), ["#2"]);
});

const SPARES = [
    {id: 4, name: "Nozzle 0.4", ref: "E3D", status: "installed", place: "tool0"},
    {id: 5, name: "Nozzle 0.4", ref: "E3D", status: "stock", quantity: 4, price: 12.9},
    {id: 6, name: "Belt", ref: "", status: "stock", quantity: 2},
    {id: 7, name: "nozzle 0.4 ", ref: "e3d", status: "stock"},
    // Used, another part number, a plate and a retired one: rows of their own.
    {id: 8, name: "Nozzle 0.4", ref: "E3D", status: "stock", periods: [{to: 1}]},
    {id: 9, name: "Nozzle 0.4", ref: "CHT", status: "stock"},
    {id: 10, name: "Belt", ref: "", status: "stock", bedTypes: ["Cool Plate"]},
    {id: 11, name: "Belt", ref: "", status: "retired"}
];

function spareRows(open) {
    const options = {labels: PART_LABELS, locale: "en", units: {}, currency: "€"};
    return format.groupPartRows(format.partRows(SPARES, {}, options, "all"), open);
}

test("equal unused spares share a group row that opens", () => {
    const rows = spareRows({});
    assert.deepEqual(
        rows.map((row) => (row.group ? row.numbers : row.number)),
        ["#4", "#5, #7", "#6", "#8", "#9", "#10", "#11"]
    );
    const group = rows[1];
    assert.equal(group.quantityText, "5×");
    assert.equal(group.first.id, 5);
    assert.equal(group.open, false);

    const open = spareRows({[group.key]: true});
    assert.equal(open[1].open, true);
    assert.deepEqual(
        open.slice(2, 4).map((row) => [row.number, row.member, row.quantityText]),
        [
            ["#5", true, "4×"],
            ["#7", true, ""]
        ]
    );
    assert.deepEqual(format.groupPartRows([], {}), []);
});

test("an entry with several pieces shows them and its price per piece", () => {
    const options = {labels: PART_LABELS, locale: "en", units: {}, currency: "€"};
    const row = format.partRows([SPARES[1]], {}, options, "all")[0];
    assert.equal(row.quantityText, "4×");
    assert.match(row.purchaseText, /12\.90.* each$/);
    assert.equal(format.stockTitle(SPARES[1], {}), "#5 Nozzle 0.4 (4 in stock)");
    assert.equal(format.stockTitle(SPARES[0], {}), "#4 Nozzle 0.4");
    assert.equal(format.partQuantity({quantity: null}), 1);
});

test("an installed part names its unused spares in stock", () => {
    const options = {labels: PART_LABELS, locale: "en", units: {}};
    // The filter of the list does not hide the spares from the count.
    const row = format.partRows(SPARES, {}, options, "installed")[0];
    assert.equal(row.sparesText, "5 spares in stock");
    const found = format.sparesOf(SPARES, SPARES[0]);
    assert.deepEqual(
        found.entries.map((part) => part.id),
        [5, 7]
    );
    assert.equal(found.count, 5);

    const texts = (parts) =>
        format.partRows(parts, {}, options, "all").map((entry) => entry.sparesText);
    assert.deepEqual(texts([SPARES[0], SPARES[3]]), ["1 spare in stock", ""]);
    assert.deepEqual(texts([SPARES[0]]), [""]);
    const plate = {...SPARES[0], bedTypes: ["Cool Plate"]};
    assert.deepEqual(texts([plate, SPARES[3]]), ["", ""]);
});

test("pushed totals replace the loaded ones", () => {
    const rows = partRows("installed", {3: {printTime: 7200, extrusion: 2000}});
    assert.equal(rows[0].metrics[1].text, "2.000 m");
});

test("every part row has every field the template binds", () => {
    const fields = [
        "group",
        "member",
        "quantityText",
        "number",
        "name",
        "notes",
        "ref",
        "link",
        "status",
        "statusText",
        "installed",
        "stocked",
        "retired",
        "placeText",
        "sinceText",
        "historyCount",
        "purchaseText",
        "wearText",
        "sparesText",
        "metrics"
    ];
    partRows("all").forEach((row) => {
        fields.forEach((field) => {
            assert.ok(field in row, field);
        });
    });
});

const HISTORY_LABELS = Object.assign({}, PART_LABELS, {
    history: {
        toStock: "→ stock",
        toRetired: "→ retired",
        moved: "→ moved",
        forPart: "for %(part)s"
    }
});

const PLATE = {
    id: 3,
    name: "PEI sheet",
    status: "installed",
    place: "bed",
    metrics: ["printTime", "heaterTime"],
    totals: {printTime: 7200, heaterTime: 9000},
    periods: [
        {
            place: "bed",
            from: 0,
            to: 10 * 86400,
            out: "stock",
            replacedBy: 7,
            metrics: {printTime: 3600, heaterTime: 4000}
        },
        {
            place: "printer",
            from: 20 * 86400,
            to: 1848960,
            out: null,
            replacedBy: null,
            metrics: {printTime: 0}
        },
        {
            place: "bed",
            from: 30 * 86400,
            to: null,
            metrics: {printTime: 3600, heaterTime: 5000}
        }
    ]
};

function history(live) {
    return format.partHistory(PLATE, live || null, {
        labels: HISTORY_LABELS,
        locale: "en",
        units: {},
        tools: 1,
        dateText: (timestamp) => "T" + timestamp,
        now: 37.4 * 86400
    });
}

test("the install history lists every install, newest first, with a total", () => {
    const result = history();

    assert.deepEqual(
        result.columns.map((column) => column.label),
        ["Print time", "Heater time"]
    );
    assert.deepEqual(
        result.rows.map((row) => [
            row.placeText,
            row.fromText,
            row.toText,
            row.open,
            row.outText,
            row.daysText
        ]),
        [
            ["Heated bed", "T2592000", "", true, "", "7"],
            ["Whole printer", "T1728000", "T1848960", false, "", "1"],
            ["Heated bed", "T0", "T864000", false, "→ stock, for #7", "10"]
        ]
    );
    assert.deepEqual(
        result.rows[1].cells.map((cell) => cell.text),
        ["0s", ""]
    );
    assert.equal(result.rows[2].cells[0].text, "1h 00m");
    assert.equal(result.total.daysText, "18");
    assert.deepEqual(
        result.total.cells.map((cell) => cell.text),
        ["2h 00m", "2h 30m"]
    );
});

test("the open install takes what pushed totals add over the closed ones", () => {
    const result = history({printTime: 10800, heaterTime: 9000});
    assert.deepEqual(
        result.rows[0].cells.map((cell) => cell.text),
        ["2h 00m", "1h 23m"]
    );
    assert.equal(result.total.cells[0].text, "3h 00m");
});

test("install history times are short unless a unit is picked", () => {
    assert.equal(format.formatShortTime(12 * 86400 + 8 * 3600 + 59), "12d 08h");
    assert.equal(format.formatShortTime(4 * 3600 + 5 * 60), "4h 05m");
    assert.equal(format.formatShortTime(309), "5m 09s");
    assert.equal(format.formatShortTime(9), "9s");
    const total = (units) =>
        format.partHistory(PLATE, null, {
            labels: HISTORY_LABELS,
            locale: "en",
            units: units,
            tools: 1,
            now: 0
        }).total.cells[0].text;
    assert.equal(total({}), "2h 00m");
    assert.equal(total({time: "hms"}), "02:00:00");
    assert.equal(
        total({time: "h"}),
        format.metricText("printTime", 7200, {units: {time: "h"}, locale: "en"})
    );
});

test("a removed install says where the part went", () => {
    const labels = HISTORY_LABELS;
    const text = (period) =>
        format.partHistory(
            {
                metrics: [],
                periods: [Object.assign({place: "bed", from: 0, to: 1}, period)]
            },
            null,
            {labels: labels, tools: 1, now: 2}
        ).rows[0].outText;
    assert.equal(text({out: "retired"}), "→ retired");
    assert.equal(text({out: "moved"}), "→ moved");
    assert.equal(text({replacedBy: 4}), "for #4");
    assert.equal(text({}), "");
});

test("names and part numbers are suggested from tasks, history and parts", () => {
    const tasks = [{parts: [{name: "PTFE tube", ref: "CAP-1"}]}];
    const entries = [{parts: [{name: "nozzle 0.4", ref: ""}]}];
    assert.deepEqual(format.partNames(tasks, entries, PARTS), [
        "nozzle 0.4",
        "Old belt",
        "PTFE tube",
        "Spare"
    ]);
    assert.deepEqual(format.partRefs(tasks, entries, PARTS), [
        "CAP-1",
        "GT2",
        "https://example.com/n"
    ]);
    assert.equal(format.refForName("Old Belt", tasks, entries, PARTS), "GT2");
    assert.equal(format.refForName("ptfe tube", tasks, entries, PARTS), "CAP-1");
    assert.equal(format.refForName("", tasks, entries, PARTS), "");
});

test("the history shows a part swap", () => {
    const rows = format.historyRows(
        [
            {
                taskId: 1,
                taskName: "Swap nozzle",
                doneAt: 100,
                parts: [],
                partSwap: {
                    out: {id: 3, name: "Nozzle 0.4"},
                    in: {id: 4, name: "Nozzle 0.4"}
                }
            },
            {taskId: 2, taskName: "Clean", doneAt: 50, parts: []}
        ],
        {labels: TASK_LABELS, locale: "en", units: {}, counters: [], tasks: []}
    );
    assert.equal(rows[0].swapText, "#3 Nozzle 0.4 → #4 Nozzle 0.4");
    assert.equal(rows[1].swapText, "");
});

test("the job report lists what the print added to the parts", () => {
    const options = Object.assign({}, REPORT_OPTIONS, {
        labels: Object.assign({}, REPORT_OPTIONS.labels, PART_LABELS),
        texts: Object.assign({}, REPORT_OPTIONS.texts, {parts: "Tracked parts"})
    });
    const text = format.jobReportText(
        {
            job: {},
            counters: {printTime: 0, extrusion: [0]},
            tasks: [],
            parts: [
                {
                    id: 3,
                    name: "Nozzle 0.4",
                    place: "tool0",
                    metrics: {printTime: 600, extrusion: 250}
                }
            ]
        },
        options
    );
    assert.ok(
        text.endsWith(
            "Tracked parts\n  #3 Nozzle 0.4 (Tool head): Print time 10m 00s, Extrusion 250 mm"
        ),
        text
    );
});

test("the job report names the cost of each part and their sum", () => {
    const options = Object.assign({}, REPORT_OPTIONS, {
        labels: Object.assign({}, REPORT_OPTIONS.labels, PART_LABELS),
        texts: Object.assign({}, REPORT_OPTIONS.texts, {
            parts: "Tracked parts",
            partsCost: "Spare parts cost"
        })
    });
    const text = format.jobReportText(
        {
            job: {},
            counters: {printTime: 0},
            tasks: [],
            parts: [
                {
                    id: 3,
                    name: "Nozzle",
                    place: "tool0",
                    metrics: {printTime: 600},
                    cost: 0.1
                },
                {id: 4, name: "Belt", place: "axisX", metrics: {printTime: 600}}
            ],
            partsCost: 0.1,
            currency: "€"
        },
        options
    );
    assert.ok(text.includes("#3 Nozzle (Tool head): Print time 10m 00s · 0.10 €"), text);
    assert.ok(text.endsWith("  Spare parts cost: 0.10 €"), text);
});

test("money is shown with two decimals and the symbol", () => {
    assert.equal(format.moneyText(24.9, "€", "de"), "24,90 €");
    assert.equal(format.moneyText(3, "", "en"), "3.00");
    assert.equal(format.moneyText(null, "€", "en"), "-");
    assert.equal(format.parseMoney("19,5"), 19.5);
    assert.equal(format.parseMoney(" "), null);
    assert.ok(isNaN(format.parseMoney("cheap")));
});

test("the expected life is entered in the units of its counter", () => {
    assert.equal(format.lifetimeToDialog("printTime", 7200, {}), 2);
    assert.equal(format.lifetimeFromDialog("extrusion", "1,5", {}), 1500);
    assert.equal(format.lifetimeUnit("travel", {distance: "km"}), "km");
    assert.equal(format.lifetimeUnit("prints", {}), "×");
    assert.equal(format.partPrimaryMetric(["printTime", "extrusion"]), "extrusion");
    assert.equal(format.partPrimaryMetric([]), "printTime");
    assert.deepEqual(
        format.partWear(
            {price: 10, lifetime: 100, lifetimeMetric: "printTime"},
            {printTime: 150}
        ),
        {share: 1, left: 0}
    );
    assert.equal(format.partWear({price: 10}, {}), null);
});

test("a date field typed in part or with a short year is no usable day", () => {
    assert.equal(format.isBadDateInput("", true), true);
    assert.equal(format.isBadDateInput("0026-05-14", false), true);
    assert.equal(format.isBadDateInput("", false), false);
    assert.equal(format.isBadDateInput("2026-05-14", false), false);
});
