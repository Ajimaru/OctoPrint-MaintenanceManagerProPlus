// Tests for the printer setup settings tab; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const setup = require(
    path.join(
        __dirname,
        "../../octoprint_MaintenanceManagerProPlus/static/js/MaintenanceManagerProPlus-setup.js"
    )
);

const t = (text) => text;

// A minimal Knockout: observables and computeds without dependency tracking.
const ko = {
    observable(value) {
        const observable = function (next) {
            if (arguments.length) {
                value = next;
                return undefined;
            }
            return value;
        };
        return observable;
    },
    pureComputed(spec) {
        const read = typeof spec === "function" ? spec : spec.read;
        const computed = function (value) {
            if (arguments.length) {
                spec.write(value);
                return undefined;
            }
            return read();
        };
        return computed;
    }
};

function counter(key, extra) {
    return Object.assign(
        {
            key: key,
            available: true,
            reason: null,
            note: null,
            defaultOn: true,
            enabled: true,
            tasks: 0
        },
        extra || {}
    );
}

// What the server sends for a Klipper printer with four tool heads.
const U1 = {
    connected: true,
    connector: "moonraker",
    connectorName: "Klipper (Moonraker)",
    firmware: "Klipper (via Moonraker)",
    model: "Snapmaker U1",
    detectedAt: 1764511320,
    profile: {id: "u1", name: "U1", tools: 4, sharedNozzle: false},
    properties: {
        kinematics: {value: "corexy", source: "printer", detail: "corexy", plugin: false},
        filamentChanger: {value: "none", source: "printer", detail: null, plugin: false},
        externalChamberHeater: {
            value: "pandaBreath",
            source: "printer",
            detail: "panda_breath",
            plugin: true
        },
        airFilter: {
            value: "present",
            source: "printer",
            detail: "purifier",
            plugin: false
        }
    },
    chamberHeater: {
        value: "klipper:panda_breath",
        manual: false,
        kind: "klipper",
        name: "panda_breath",
        missing: false,
        external: true,
        override: "auto",
        detected: "klipper:panda_breath",
        choices: ["none", "pandaBreath", "klipper:panda_breath"],
        heaters: {panda_breath: "pandaBreath"}
    },
    fans: [
        {
            id: "fan",
            role: "part",
            tool: 0,
            source: "fan",
            defaultOn: true,
            assumed: false
        },
        {
            id: "cavity_fan",
            role: "other",
            tool: null,
            source: "fan_generic cavity_fan",
            defaultOn: false,
            assumed: false
        }
    ],
    parts: [
        {
            key: "printer",
            source: "profile",
            detail: "Snapmaker U1",
            counters: [counter("printTime")]
        },
        {
            key: "motion",
            source: "profile",
            detail: null,
            counters: ["axisX", "axisY", "axisZ"].map((key) =>
                counter(key, {note: "printFile"})
            )
        },
        {
            key: "tool0",
            index: 0,
            source: "profile",
            detail: null,
            counters: [counter("heater:tool0"), counter("extrusion", {note: "printFile"})]
        },
        {
            key: "tool1",
            index: 1,
            source: "profile",
            detail: null,
            counters: [counter("heater:tool1", {tasks: 2})]
        },
        {key: "bed", source: "profile", detail: null, counters: [counter("heater:bed")]},
        {
            key: "chamber",
            source: "printer",
            detail: "panda_breath",
            heater: "klipper",
            missing: false,
            counters: [counter("heater:chamber")]
        },
        {
            key: "fans",
            source: "printer",
            detail: null,
            counters: [
                counter("fan:fan"),
                counter("fan:cavity_fan", {defaultOn: false, enabled: false})
            ]
        },
        {
            key: "airFilter",
            source: null,
            detail: null,
            counters: [
                counter("filter:1", {
                    filter: {
                        id: "1",
                        name: "Purifier filter",
                        place: "",
                        source: "printerCounter",
                        ref: null
                    }
                }),
                counter("filter:2", {
                    tasks: 1,
                    filter: {
                        id: "2",
                        name: "Exhaust",
                        place: "lid",
                        source: "fan",
                        ref: "cavity_fan"
                    }
                }),
                counter("filter:3", {
                    note: "sourceMissing",
                    filter: {
                        id: "3",
                        name: "Old",
                        place: "",
                        source: "heater",
                        ref: "tool7"
                    }
                })
            ]
        }
    ],
    airFilters: {
        filters: [],
        choices: {
            fans: ["fan", "cavity_fan"],
            heaters: ["tool0", "tool1", "bed", "chamber"],
            print: true,
            manual: true,
            pandaBreath: true,
            printerCounter: true
        },
        suggestions: [
            {
                key: "pandaBreath:",
                kind: "pandaBreath",
                source: "pandaBreath",
                ref: null,
                detail: null
            },
            {
                key: "fan:nevermore",
                kind: "filterFan",
                source: "fan",
                ref: "nevermore",
                detail: "fan_generic nevermore"
            }
        ],
        printerCounterSeconds: 50355.7
    },
    warnings: []
};

const options = {t: t, counterLabel: (key) => "label:" + key};

test("properties offer auto with what was detected", () => {
    const rows = setup.propertyRows(U1, {t: t});

    assert.deepEqual(
        rows.map((row) => row.key),
        [
            "kinematics",
            "filamentChanger",
            "externalChamberHeater",
            "chamberHeater",
            "airFilter"
        ]
    );
    assert.equal(rows[0].choices[0].text, "Auto (detected: CoreXY)");
    assert.deepEqual(
        rows[0].choices.map((choice) => choice.value),
        ["auto", "cartesian", "corexy", "delta", "other"]
    );
    assert.equal(rows[0].source, "Klipper (Moonraker)");
    assert.equal(rows[2].choices[0].text, "Auto (detected: Panda Breath (panda_breath))");
    assert.equal(rows[2].source, "Klipper (Moonraker) + OctoPrint-PandaBreath");
    assert.equal(rows[3].title, "Counted chamber heater");
    assert.equal(rows[3].hint, "Same device as the external chamber heater");
    assert.equal(rows[2].hint, "");
    assert.deepEqual(
        rows[3].choices.map((choice) => [choice.value, choice.text]),
        [
            ["auto", "Auto (detected: Klipper heater panda_breath (Panda Breath))"],
            ["none", "Not present"],
            ["pandaBreath", "Panda Breath (OctoPrint-PandaBreath)"],
            ["klipper:panda_breath", "Klipper heater panda_breath (Panda Breath)"]
        ]
    );
    assert.equal(rows[3].source, "Klipper (Moonraker)");
    assert.equal(rows[4].choices[0].text, "Auto (detected: Present (purifier))");

    const empty = setup.propertyRows({properties: {}}, {t: t});
    assert.equal(empty[0].choices[0].text, "Auto (not detected)");
    assert.equal(empty[0].source, "");

    // A serial printer: kinematics assumed from the profile, nothing else reported.
    const serial = setup.propertyRows(
        {
            properties: {
                kinematics: {value: "cartesian", source: "profile", assumed: true},
                filamentChanger: {value: "none", source: "profile"},
                externalChamberHeater: {value: "none", source: null},
                airFilter: {value: "none", source: null}
            }
        },
        {t: t}
    );
    assert.deepEqual(
        serial.map((row) => row.choices[0].text),
        [
            "Auto (assumed: Cartesian)",
            "Auto (detected: Not present)",
            "Auto (none reported)",
            "Auto (none reported)"
        ]
    );
    assert.deepEqual(
        serial.map((row) => row.source),
        ["Printer profile", "Printer profile", "", ""]
    );
});

test("an override wins over what was detected", () => {
    assert.deepEqual(setup.effectiveValue({value: "corexy"}, "auto"), {
        value: "corexy",
        manual: false
    });
    assert.deepEqual(setup.effectiveValue({value: "corexy"}, "delta"), {
        value: "delta",
        manual: true
    });
    assert.deepEqual(setup.effectiveValue(null, undefined), {value: null, manual: false});
});

test("the parts of a U1 with their counters", () => {
    const rows = setup.partRows(U1, {disabled: ["heater:tool1"], overrides: {}}, options);

    assert.deepEqual(
        rows.map((row) => row.key),
        [
            "printer",
            "motion",
            "tool0",
            "tool1",
            "bed",
            "chamber",
            "fans",
            "externalChamberHeater",
            "airFilter"
        ]
    );
    assert.equal(rows[0].detail, "Snapmaker U1");
    assert.equal(rows[0].source, "Printer profile");
    assert.equal(rows[1].title, "Motion system");
    assert.equal(rows[1].detail, "CoreXY");
    assert.deepEqual(rows[1].counters[0], {
        key: "axisX",
        label: "label:axisX",
        available: true,
        defaultOn: true,
        on: true,
        note: "Counted from the print file; manual moves are not",
        warn: false,
        filter: null
    });
    assert.equal(rows[2].title, "Tool head 1");
    assert.equal(rows[3].title, "Tool head 2");
    assert.equal(rows[3].counters[0].on, false);
    assert.equal(rows[3].counters[0].note, "2 tasks wait on their days only");
    assert.equal(rows[3].counters[0].warn, true);
    assert.equal(rows[5].title, "Chamber heater");
    assert.equal(rows[5].detail, "Klipper heater panda_breath (Panda Breath)");
    assert.equal(rows[5].source, "Klipper (Moonraker)");
    assert.equal(rows[6].title, "Fans");
    assert.equal(rows[6].source, "Klipper (Moonraker)");
    assert.deepEqual(
        rows[6].counters.map((entry) => [entry.key, entry.defaultOn, entry.on]),
        [
            ["fan:fan", true, true],
            ["fan:cavity_fan", false, false]
        ]
    );
    assert.equal(rows[7].title, "Panda Breath");
    assert.equal(rows[7].note, "Counted as the chamber heater");
    assert.equal(rows[8].title, "Air filters");
    assert.equal(rows[8].detail, "Present: purifier");
    assert.equal(rows[8].source, "Klipper (Moonraker)");
    assert.equal(rows[8].filters, true);
});

test("each air filter is a counter row with what it runs on", () => {
    const rows = setup.partRows(U1, {disabled: ["filter:2"], overrides: {}}, options);
    const filters = rows[rows.length - 1].counters;

    assert.deepEqual(
        filters.map((entry) => [entry.key, entry.on, entry.note, entry.warn]),
        [
            ["filter:1", true, "Counted by the printer itself", false],
            ["filter:2", false, "Runs with label:fan:cavity_fan", true],
            ["filter:3", true, "Its source is not available on this printer", true]
        ]
    );
    assert.equal(filters[0].filter.name, "Purifier filter");
});

test("a counted air filter used by a task says so after its source", () => {
    const rows = setup.partRows(U1, {disabled: [], overrides: {}}, options);
    const filter = rows[rows.length - 1].counters[1];

    assert.equal(filter.note, "Runs with label:fan:cavity_fan · Used by 1 task");
});

test("the air filter row stays without filters, with a note", () => {
    const rows = setup.partRows(
        {...U1, parts: [{key: "airFilter", source: null, detail: null, counters: []}]},
        {disabled: [], overrides: {airFilter: "none"}},
        options
    );

    assert.deepEqual(
        rows.map((row) => row.key),
        ["externalChamberHeater", "airFilter"]
    );
    assert.equal(rows[1].detail, "");
    assert.equal(rows[1].source, "");
    assert.equal(rows[1].note, "No air filter yet");
});

test("suggestions are named by their kind", () => {
    const rows = setup.suggestionRows(U1, options);

    assert.deepEqual(
        rows.map((row) => [row.key, row.name, row.text]),
        [
            [
                "pandaBreath:",
                "Panda Breath filter",
                "Runs with the Panda Breath's filter fan"
            ],
            ["fan:nevermore", "nevermore", "Runs with label:fan:nevermore"]
        ]
    );
    assert.equal(setup.suggestionRows(null, options).length, 0);
});

test("the sources offered follow the printer, the current one stays", () => {
    const values = (list) => list.map((entry) => entry.value);
    assert.deepEqual(values(setup.sourceOptions(U1, t)), [
        "fan",
        "heater",
        "print",
        "pandaBreath",
        "printerCounter",
        "manual"
    ]);
    const plain = {
        airFilters: {choices: {fans: [], heaters: ["tool0"], print: true, manual: true}}
    };
    assert.deepEqual(values(setup.sourceOptions(plain, t)), [
        "heater",
        "print",
        "manual"
    ]);
    assert.deepEqual(values(setup.sourceOptions(plain, t, "printerCounter")), [
        "heater",
        "print",
        "printerCounter",
        "manual"
    ]);
});

test("fans and heaters are offered by name, a vanished one stays", () => {
    assert.deepEqual(
        setup.refOptions(U1, "fan", (key) => "label:" + key),
        [
            {value: "fan", text: "label:fan:fan"},
            {value: "cavity_fan", text: "label:fan:cavity_fan"}
        ]
    );
    assert.deepEqual(
        setup.refOptions(U1, "heater", (key) => key, "tool7").map((entry) => entry.value),
        ["tool0", "tool1", "bed", "chamber", "tool7"]
    );
    assert.deepEqual(
        setup.refOptions(U1, "print", (key) => key),
        []
    );
});

test("run times are read with a point or a comma", () => {
    assert.equal(setup.parseAmount(""), null);
    assert.equal(setup.parseAmount(" 12,5 "), 12.5);
    assert.equal(setup.parseAmount("300"), 300);
    assert.equal(setup.parseAmount("-1"), undefined);
    assert.equal(setup.parseAmount("abc"), undefined);
});

test("filter run times follow the picked time unit, automatic means hours", () => {
    assert.equal(setup.filterTimeUnit("dhms"), "h");
    assert.equal(setup.filterTimeUnit("hms"), "h");
    assert.equal(setup.filterTimeUnit(undefined), "h");
    assert.equal(setup.filterTimeUnit("min"), "min");
    assert.equal(setup.filterTimeUnit("d"), "d");
});

test("the editor request converts days and minutes to hours", () => {
    const fields = {
        name: "HEPA",
        source: "manual",
        replaceAfter: "12,5",
        alreadyRan: "2"
    };
    const days = setup.filterRequest(fields, true, t, "d").body;
    assert.equal(days.replaceAfterHours, 300);
    assert.equal(days.alreadyRanHours, 48);
    const minutes = setup.filterRequest(
        {name: "HEPA", source: "manual", replaceAfter: "90", alreadyRan: ""},
        true,
        t,
        "min"
    ).body;
    assert.equal(minutes.replaceAfterHours, 1.5);
    assert.equal(minutes.alreadyRanHours, 0);
});

test("the editor request of a new filter with its replacement task", () => {
    const request = setup.filterRequest(
        {
            name: " HEPA ",
            place: " lid ",
            source: "fan",
            ref: "cavity_fan",
            replaceAfter: "300",
            alreadyRan: "12,5",
            taskName: ""
        },
        true,
        t
    );

    assert.deepEqual(request.errors, []);
    assert.deepEqual(request.body, {
        name: "HEPA",
        place: "lid",
        source: "fan",
        ref: "cavity_fan",
        replaceAfterHours: 300,
        alreadyRanHours: 12.5,
        taskName: "Replace HEPA"
    });
});

test("the editor request checks the name and the hours", () => {
    const request = setup.filterRequest(
        {name: "", source: "manual", ref: "fan", replaceAfter: "0", alreadyRan: "x"},
        true,
        t
    );

    assert.equal(request.errors.length, 3);
    assert.equal(request.body.ref, null);
    const edit = setup.filterRequest(
        {name: "A", source: "print", replaceAfter: "x"},
        false,
        t
    );
    assert.deepEqual(edit, {
        body: {name: "A", place: "", source: "print", ref: null},
        errors: []
    });
});

test("fans off by default count once switched on", () => {
    const rows = setup.partRows(
        U1,
        {disabled: ["fan:fan"], enabled: ["fan:cavity_fan"], overrides: {}},
        options
    );
    const fans = rows.find((row) => row.key === "fans").counters;

    assert.deepEqual(
        fans.map((entry) => entry.on),
        [false, true]
    );
});

test("an assumed fan says so", () => {
    const data = {
        ...U1,
        parts: [
            {
                key: "fans",
                source: "printer",
                counters: [counter("fan:hotend0", {assumed: true})]
            }
        ]
    };
    const fan = setup.partRows(data, {disabled: [], overrides: {}}, options)[0]
        .counters[0];

    assert.equal(fan.note, "Assumed: runs while the hotend is at 50 °C or more");
});

test("a counter the connection cannot feed says so", () => {
    const data = {
        ...U1,
        parts: [
            {
                key: "motion",
                source: "profile",
                counters: [
                    counter("axisX", {
                        available: false,
                        reason: "connector",
                        enabled: false
                    })
                ]
            }
        ]
    };
    const axis = setup.partRows(data, {disabled: [], overrides: {}}, options)[0]
        .counters[0];

    assert.equal(axis.on, false);
    assert.equal(axis.note, "Not reported by this connection");
});

test("a counter from the print file with tasks names the tasks", () => {
    const data = {
        ...U1,
        parts: [
            {
                key: "motion",
                source: "profile",
                counters: [counter("axisX", {note: "printFile", tasks: 1})]
            }
        ]
    };
    const axis = setup.partRows(data, {disabled: [], overrides: {}}, options)[0]
        .counters[0];

    assert.equal(axis.note, "Used by 1 task");
});

test("a serial counter says which SD prints count", () => {
    const data = {
        ...U1,
        connector: "serial",
        parts: [
            {
                key: "motion",
                source: "profile",
                counters: [counter("axisX", {note: "sdUpload"})]
            }
        ]
    };
    const axis = setup.partRows(data, {disabled: [], overrides: {}}, options)[0]
        .counters[0];

    assert.equal(
        axis.note,
        "Prints from the SD card count only files uploaded through OctoPrint"
    );
});

test("tool changes the printer counts itself say so", () => {
    const row = (fields) => {
        const counters = [counter("toolChanges:tool0", fields)];
        const data = {...U1, parts: [{key: "tool0", index: 0, counters}]};
        return setup.partRows(data, {disabled: [], overrides: {}}, options)[0]
            .counters[0];
    };

    assert.equal(row({note: "printerCounter"}).note, "Counted by the printer itself");
    assert.equal(row({note: "printerCounter", tasks: 1}).note, "Used by 1 task");
});

test("overrides add and remove the parts without counters", () => {
    const rows = setup.partRows(
        U1,
        {
            disabled: [],
            overrides: {
                filamentChanger: "mmu",
                externalChamberHeater: "none",
                airFilter: "none",
                kinematics: "delta"
            }
        },
        options
    );
    const keys = rows.map((row) => row.key);

    assert.ok(keys.includes("filamentChanger"));
    assert.ok(!keys.includes("externalChamberHeater"));
    // The air filters stay; set to none, the row only drops what was detected.
    const filters = rows.find((row) => row.key === "airFilter");
    assert.equal(filters.detail, "");
    assert.equal(filters.counters.length, 3);
    const changer = rows.find((row) => row.key === "filamentChanger");
    assert.equal(changer.detail, "MMU");
    assert.equal(changer.source, "Set here");
    assert.equal(rows[1].detail, "Delta");
    // The chamber heater stays the Klipper heater in use, whatever the property says.
    assert.equal(
        rows.find((row) => row.key === "chamber").detail,
        "Klipper heater panda_breath (Panda Breath)"
    );
});

test("filament changes at the nozzle tell what they count", () => {
    const row = (fields) => {
        const counters = [counter("filamentChanges", fields)];
        const data = {
            profile: {tools: 1},
            properties: {},
            parts: [{key: "tool0", counters}]
        };
        return setup.partRows(data, {}, options)[0].counters[0];
    };

    assert.match(row({note: "filamentUnloaded"}).note, /unloads filament/);
    assert.notEqual(
        row({note: "filamentUnloaded", tasks: 1}).note,
        row({note: "filamentUnloaded"}).note
    );
});

test("the filament changer row carries its counter", () => {
    const data = {
        connector: "bambu",
        properties: {
            filamentChanger: {value: "ams", source: "printer", detail: "AMS lite"}
        },
        profile: {tools: 1},
        parts: [
            {key: "tool0", index: 0, source: "profile", counters: [counter("extrusion")]},
            {
                key: "filamentChanger",
                source: "printer",
                counters: [counter("filamentChanges", {note: "printFile"})]
            }
        ]
    };
    const rows = setup.partRows(data, {}, options);

    assert.deepEqual(
        rows.map((row) => row.key),
        ["tool0", "filamentChanger"]
    );
    const changer = rows[1];
    assert.equal(changer.detail, "Bambu AMS: AMS lite");
    assert.deepEqual(
        changer.counters.map((row) => row.key),
        ["filamentChanges"]
    );
    assert.equal(changer.counters[0].on, true);
    assert.equal(changer.note, "");
});

test("a filament changer chosen by hand counts once saved, not on several heads", () => {
    const single = {
        connector: "serial",
        properties: {},
        profile: {tools: 1},
        parts: [{key: "tool0", index: 0, source: "profile", counters: []}]
    };
    const chosen = setup
        .partRows(single, {overrides: {filamentChanger: "mmu"}}, options)
        .find((row) => row.key === "filamentChanger");
    assert.deepEqual(chosen.counters, []);
    assert.equal(chosen.note, "Counted once saved");

    const several = setup
        .partRows(U1, {overrides: {filamentChanger: "mmu"}}, options)
        .find((row) => row.key === "filamentChanger");
    assert.equal(several.note, "Not counted with several tool heads");
});

test("an assumed kinematics says so until it is set by hand", () => {
    const data = {
        properties: {kinematics: {value: "cartesian", source: "profile", assumed: true}},
        parts: [{key: "motion", source: "profile", counters: []}]
    };
    assert.equal(setup.partRows(data, {}, options)[0].detail, "Cartesian (assumed)");
    assert.equal(
        setup.partRows(data, {overrides: {kinematics: "corexy"}}, options)[0].detail,
        "CoreXY"
    );
});

test("a single tool head is not numbered; a used counter says so", () => {
    const data = {
        connectorName: "Serial Connection",
        properties: {},
        profile: {tools: 1, sharedNozzle: true},
        parts: [
            {
                key: "tool0",
                index: 0,
                source: "profile",
                counters: [counter("heater:tool0", {tasks: 1})]
            }
        ]
    };
    const row = setup.partRows(data, {}, options)[0];

    assert.equal(row.title, "Tool head");
    assert.equal(row.detail, "Shared nozzle (printer profile)");
    assert.equal(row.counters[0].note, "Used by 1 task");
    assert.equal(setup.partRows(null, {}, options).length, 0);
});

test("warnings name where printer and profile differ", () => {
    const texts = setup.warningTexts(
        {
            warnings: [
                {kind: "tools", detected: 4, profile: 2},
                {kind: "heatedBed", detected: false, profile: true},
                {kind: "heatedChamber", detected: true, profile: false}
            ]
        },
        t
    );

    assert.equal(
        texts[0],
        "The printer reports 4 tool heads, the printer profile 2. The counters follow the printer profile."
    );
    assert.match(texts[1], /no heated bed/);
    assert.match(texts[2], /chamber heater/);
});

test("the status line", () => {
    const view = setup.statusView(U1, {t: t, formatDate: (value) => "date:" + value});
    assert.deepEqual(view, {
        connected: true,
        state: "ok",
        connection: "Klipper (Moonraker)",
        model: "Snapmaker U1",
        profile: "U1",
        detected: "date:1764511320",
        firmware: "Klipper (via Moonraker)"
    });

    const offline = setup.statusView(
        Object.assign({}, U1, {connected: false, detectedAt: null}),
        {t: t}
    );
    assert.equal(offline.connection, "Not connected (last: Klipper (Moonraker))");
    assert.equal(offline.state, "warn");
    assert.equal(offline.detected, "never");
    assert.equal(setup.statusView(null, {t: t}).connection, "-");
});

test("the switches write the plugin settings", async () => {
    const disabled = ko.observable(["axisZ"]);
    const enabled = ko.observable([]);
    const kinematics = ko.observable("auto");
    const settings = {
        disabledCounters: disabled,
        enabledCounters: enabled,
        setupOverrides: {kinematics: kinematics}
    };
    const tab = setup.createSettings(ko, {
        settings: () => settings,
        fetch: () => Promise.resolve(U1),
        counterLabel: (key) => key,
        gettext: t
    });

    tab.refresh();
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(tab.data(), U1);
    assert.equal(tab.refreshing(), false);

    const tool0 = tab.parts().find((row) => row.key === "tool0").counters[0];
    assert.equal(tool0.checked(), true);
    tool0.checked(false);
    assert.deepEqual(disabled(), ["axisZ", "heater:tool0"]);
    tab.setCounter("axisZ", true);
    assert.deepEqual(disabled(), ["heater:tool0"]);

    // A fan off by default goes to enabledCounters when switched on, and back out.
    const cavity = tab.parts().find((row) => row.key === "fans").counters[1];
    assert.equal(cavity.checked(), false);
    cavity.checked(true);
    assert.deepEqual(enabled(), ["fan:cavity_fan"]);
    assert.deepEqual(disabled(), ["heater:tool0"]);
    tab.parts()
        .find((row) => row.key === "fans")
        .counters[1].checked(false);
    assert.deepEqual(enabled(), []);

    const property = tab.properties()[0];
    assert.equal(property.value(), "auto");
    property.value("delta");
    assert.equal(kinematics(), "delta");
    assert.equal(tab.overrides().filamentChanger, "auto");
});

test("the open dialog forgets the air filters with the deleted data", async () => {
    const disabled = ko.observable(["filter:1", "axisZ", "filter:12"]);
    let loads = 0;
    const tab = setup.createSettings(ko, {
        settings: () => ({disabledCounters: disabled}),
        fetch: () => {
            loads += 1;
            return Promise.resolve(U1);
        },
        gettext: t
    });

    // Not opened yet, so there is nothing to load again.
    tab.forgetFilters();
    assert.deepEqual(disabled(), ["axisZ"]);
    assert.equal(loads, 0);

    tab.refresh();
    await new Promise((resolve) => setImmediate(resolve));
    tab.forgetFilters();
    assert.equal(loads, 2);
});

test("the open dialog takes over the switches of imported air filters", () => {
    const disabled = ko.observable(["filter:1", "axisZ"]);
    const tab = setup.createSettings(ko, {
        settings: () => ({disabledCounters: disabled}),
        fetch: () => Promise.resolve(U1),
        gettext: t
    });

    // Saving the dialog would switch filter 7 on again otherwise.
    tab.forgetFilters(["filter:7"]);
    assert.deepEqual(disabled(), ["axisZ", "filter:7"]);
});

test("the heated bed row comes from the profile, the printer may confirm it", () => {
    assert.equal(setup.heatedBedRow(null, t), null);
    const serial = setup.heatedBedRow({profile: {heatedBed: true}}, t);
    assert.deepEqual(serial, {
        title: "Heated bed",
        text: "Present",
        source: "Printer profile",
        conflict: false
    });
    const klipper = setup.heatedBedRow(
        {
            connectorName: "Klipper (Moonraker)",
            profile: {heatedBed: true},
            heatedBedDetected: true
        },
        t
    );
    assert.equal(klipper.source, "Klipper (Moonraker), Printer profile");
    const wrong = setup.heatedBedRow(
        {profile: {heatedBed: false}, heatedBedDetected: true},
        t
    );
    assert.equal(wrong.text, "Not present");
    assert.equal(wrong.source, "Printer profile (the printer reports: Present)");
    assert.equal(wrong.conflict, true);
});

test("the tool heads row counts the profile's heads, the printer may confirm it", () => {
    assert.deepEqual(setup.toolHeadsRow({profile: {tools: 1, extruders: 1}}, t), {
        title: "Tool heads",
        text: "1",
        source: "Printer profile",
        conflict: false
    });
    const u1 = setup.toolHeadsRow(
        {connectorName: "Klipper (Moonraker)", profile: {tools: 4}, toolsDetected: 4},
        t
    );
    assert.equal(u1.source, "Klipper (Moonraker), Printer profile");
    const shared = setup.toolHeadsRow(
        {profile: {tools: 1, extruders: 4, sharedNozzle: true}, toolsDetected: 2},
        t
    );
    assert.equal(shared.text, "1 (shared nozzle, 4 extruders)");
    assert.equal(shared.source, "Printer profile (the printer reports: 2)");
    assert.equal(shared.conflict, true);
    assert.deepEqual(
        setup
            .profileRows({profile: {tools: 2, heatedBed: false}}, t)
            .map((row) => row.title),
        ["Tool heads", "Heated bed"]
    );
});

test("the build plate check writes its settings", () => {
    const mode = ko.observable("nonsense");
    const slicerType = ko.observable(true);
    const tab = setup.createSettings(ko, {
        settings: () => ({buildPlateMode: mode, buildPlateSlicerType: slicerType}),
        fetch: () => Promise.resolve(U1),
        gettext: t
    });

    // An unknown mode reads as the default.
    assert.equal(tab.buildPlateMode(), "warn");
    tab.buildPlateMode("swap");
    assert.equal(mode(), "swap");
    tab.buildPlateSlicerType(false);
    assert.equal(slicerType(), false);
    assert.equal(tab.buildPlateSlicerType(), false);
    assert.deepEqual(
        tab.buildPlateModes.map((option) => option.value),
        ["off", "warn", "swap"]
    );
});

test("the build plate line names the plates and the last print file", () => {
    assert.deepEqual(setup.buildPlateView(null, t), {
        installed: "No build plate installed",
        last: ""
    });
    const view = setup.buildPlateView(
        {
            buildPlate: {
                installed: [{id: 1, name: "Smooth PEI"}],
                lastDetected: {
                    path: "rocket.gcode",
                    bedType: "Textured PEI Plate",
                    plateRef: "#2",
                    status: "mismatch",
                    partId: 2
                }
            }
        },
        t
    );
    assert.equal(view.installed, "#1 Smooth PEI");
    assert.equal(
        view.last,
        "rocket.gcode: plate type Textured PEI Plate, mark #2, asks for plate #2"
    );
});

test("a failed load shows an error", async () => {
    const tab = setup.createSettings(ko, {
        settings: () => null,
        fetch: () => Promise.reject(new Error("offline")),
        gettext: t
    });
    tab.refresh();
    await new Promise((resolve) => setImmediate(resolve));

    assert.equal(tab.error(), "The printer setup could not be loaded.");
    assert.equal(tab.refreshing(), false);
    assert.deepEqual(tab.disabled(), []);
    assert.equal(tab.overrides().kinematics, "auto");
});

test("a motor counter names the axes it follows", () => {
    const data = {
        ...U1,
        parts: [
            {
                key: "motion",
                source: "profile",
                detail: null,
                counters: [counter("axisX"), counter("motor:a", {formula: "X+Y"})]
            }
        ]
    };
    const rows = setup.partRows(data, {overrides: {}}, options);
    assert.deepEqual(
        rows[0].counters.map((row) => row.label),
        ["label:axisX", "label:motor:a (X+Y)"]
    );
});

test("every part row has every field the template binds", () => {
    // Knockout throws on a missing field, which leaves the tab half drawn.
    const rows = setup.partRows(
        U1,
        {
            disabled: [],
            overrides: {filamentChanger: "mmu", externalChamberHeater: "other"}
        },
        options
    );
    const fields = ["key", "title", "detail", "source", "counters", "note", "filters"];

    assert.ok(rows.some((row) => row.key === "filamentChanger"));
    assert.ok(rows.some((row) => row.key === "externalChamberHeater"));
    rows.forEach((row) => {
        fields.forEach((field) => assert.ok(field in row, row.key + " lacks " + field));
        row.counters.forEach((counter) =>
            ["key", "label", "available", "on", "note", "warn", "filter"].forEach(
                (field) => assert.ok(field in counter, counter.key + " lacks " + field)
            )
        );
    });
});

test("every property row has every field the template binds", () => {
    const rows = setup.propertyRows(U1, {t: t});
    assert.ok(rows.some((row) => row.key === "chamberHeater"));
    rows.forEach((row) =>
        ["key", "title", "choices", "source", "hint"].forEach((field) =>
            assert.ok(field in row, row.key + " lacks " + field)
        )
    );
});

test("a chamber heater picked for another printer stays listed and counts nothing", () => {
    const data = {
        ...U1,
        chamberHeater: {
            ...U1.chamberHeater,
            value: "klipper:dragonbreath",
            manual: true,
            kind: null,
            name: null,
            missing: true,
            external: false,
            override: "klipper:dragonbreath"
        },
        parts: [
            {
                key: "chamber",
                source: "profile",
                detail: null,
                heater: null,
                missing: true,
                counters: []
            }
        ]
    };
    const row = setup
        .propertyRows(data, {t: t})
        .find((entry) => entry.key === "chamberHeater");
    assert.equal(row.hint, "");
    assert.deepEqual(row.choices[row.choices.length - 1], {
        value: "klipper:dragonbreath",
        text: "Klipper heater dragonbreath (not on this printer)"
    });
    assert.equal(row.source, "Set here");

    const part = setup
        .partRows(data, {overrides: {chamberHeater: "klipper:dragonbreath"}}, options)
        .find((entry) => entry.key === "chamber");
    assert.equal(part.detail, "Klipper heater dragonbreath (not on this printer)");
    assert.deepEqual(part.counters, []);
    assert.equal(part.note, "Not counted");
});

test("a Panda Breath of the plugin is the chamber heater; a new pick waits for saving", () => {
    const data = {
        connector: "serial",
        connectorName: "Serial Connection",
        properties: {
            externalChamberHeater: {value: "pandaBreath", source: "plugin", plugin: false}
        },
        chamberHeater: {
            value: "pandaBreath",
            manual: false,
            kind: "pandaBreath",
            name: null,
            missing: false,
            external: true,
            override: "auto",
            detected: "pandaBreath",
            choices: ["none", "printer", "pandaBreath"],
            heaters: {}
        },
        parts: [
            {
                key: "chamber",
                source: "plugin",
                detail: null,
                heater: "pandaBreath",
                missing: false,
                counters: [counter("heater:chamber")]
            }
        ]
    };
    const property = setup
        .propertyRows(data, {t: t})
        .find((entry) => entry.key === "chamberHeater");
    assert.equal(
        property.choices[0].text,
        "Auto (detected: Panda Breath (OctoPrint-PandaBreath))"
    );
    assert.equal(property.choices[2].text, "Reported by the printer");
    assert.equal(property.source, "OctoPrint-PandaBreath");

    const rows = setup.partRows(data, {overrides: {chamberHeater: "auto"}}, options);
    const chamber = rows.find((entry) => entry.key === "chamber");
    assert.equal(chamber.detail, "Panda Breath");
    assert.equal(chamber.source, "OctoPrint-PandaBreath");
    const external = rows.find((entry) => entry.key === "externalChamberHeater");
    assert.equal(external.note, "Counted as the chamber heater");

    const pending = setup
        .partRows(data, {overrides: {chamberHeater: "none"}}, options)
        .find((entry) => entry.key === "chamber");
    assert.equal(pending.detail, "Panda Breath · Changes apply once saved");
});

test("an external heater that is not the chamber heater says so", () => {
    const data = {
        ...U1,
        chamberHeater: {...U1.chamberHeater, value: "none", kind: null, external: false}
    };
    const external = setup
        .partRows(data, {overrides: {}}, options)
        .find((entry) => entry.key === "externalChamberHeater");
    assert.equal(external.note, "Not counted as the chamber heater");
    const counted = setup
        .propertyRows(data, {t: t})
        .find((entry) => entry.key === "chamberHeater");
    assert.equal(counted.hint, "");
    assert.equal(
        setup.chamberChoiceText(
            "klipper:dragonbreath",
            {dragonbreath: "dragonBreath"},
            t
        ),
        "Klipper heater dragonbreath (DragonBreath)"
    );
});

test("a chamber heater counted without the profile's heated chamber is told apart", () => {
    const texts = setup.warningTexts(
        {
            warnings: [
                {kind: "heatedChamber", detected: true, profile: false, counted: true}
            ]
        },
        t
    );
    assert.match(texts[0], /Its on-time is counted; OctoPrint shows its temperature/);
});
