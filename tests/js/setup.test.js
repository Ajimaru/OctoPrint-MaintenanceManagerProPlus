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
            plugin: true,
            counter: "heater:chamber"
        },
        airFilter: {
            value: "present",
            source: "printer",
            detail: "purifier",
            plugin: false
        }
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
            source: "profile",
            detail: "panda_breath",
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
        }
    ],
    warnings: []
};

const options = {t: t, counterLabel: (key) => "label:" + key};

test("properties offer auto with what was detected", () => {
    const rows = setup.propertyRows(U1, {t: t});

    assert.deepEqual(
        rows.map((row) => row.key),
        setup.PROPERTIES
    );
    assert.equal(rows[0].choices[0].text, "Auto (detected: CoreXY)");
    assert.deepEqual(
        rows[0].choices.map((choice) => choice.value),
        ["auto", "cartesian", "corexy", "delta", "other"]
    );
    assert.equal(rows[0].source, "Klipper (Moonraker)");
    assert.equal(rows[2].choices[0].text, "Auto (detected: Panda Breath (panda_breath))");
    assert.equal(rows[2].source, "Klipper (Moonraker) + OctoPrint-PandaBreath");
    assert.equal(rows[3].choices[0].text, "Auto (detected: Present (purifier))");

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
        warn: false
    });
    assert.equal(rows[2].title, "Tool head 1");
    assert.equal(rows[3].title, "Tool head 2");
    assert.equal(rows[3].counters[0].on, false);
    assert.equal(rows[3].counters[0].note, "2 tasks wait on their days only");
    assert.equal(rows[3].counters[0].warn, true);
    assert.equal(rows[5].title, "Chamber heater");
    assert.equal(rows[5].detail, "Panda Breath");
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
    assert.equal(rows[8].detail, "purifier");
    assert.equal(rows[8].note, "No counter yet");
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
    assert.ok(!keys.includes("airFilter"));
    const changer = rows.find((row) => row.key === "filamentChanger");
    assert.equal(changer.detail, "MMU");
    assert.equal(changer.source, "Set here");
    assert.equal(rows[1].detail, "Delta");
    // Without its Panda Breath the chamber heater shows Klipper's name.
    assert.equal(
        rows.find((row) => row.key === "chamber").detail,
        "Klipper heater panda_breath"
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
