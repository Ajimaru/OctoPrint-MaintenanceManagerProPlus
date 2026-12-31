// Tests for the Parts sub-tab; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const js = path.join(__dirname, "../../octoprint_MaintenanceManagerProPlus/static/js/");
const partsModule = require(js + "MaintenanceManagerProPlus-parts.js");
const rowsModule = require(js + "MaintenanceManagerProPlus-rows.js");
const format = require(js + "MaintenanceManagerProPlus-format.js");

const t = (text) => text;

// A minimal Knockout: observables, arrays, computeds and subscriptions.
const ko = {
    observable(value) {
        const subscribers = [];
        const observable = function (next) {
            if (arguments.length) {
                value = next;
                subscribers.forEach((callback) => callback(next));
                return undefined;
            }
            return value;
        };
        observable.peek = () => value;
        observable.subscribe = (callback) => subscribers.push(callback);
        return observable;
    },
    observableArray(value) {
        return ko.observable(value || []);
    },
    pureComputed(spec) {
        const read = typeof spec === "function" ? spec : spec.read;
        return function () {
            return read();
        };
    }
};

const LABELS = {
    axisX: "X axis",
    metrics: {printTime: "Print time", extrusion: "Extrusion", travel: "Travel"},
    places: {printer: "Whole printer", toolHead: "Tool head", bed: "Heated bed"},
    statuses: {installed: "Installed", stock: "In stock", retired: "Retired"}
};

const PARTS = [
    {
        id: 1,
        name: "Nozzle 0.4",
        ref: "E3D",
        status: "installed",
        place: "tool0",
        metrics: ["printTime", "extrusion"],
        totals: {printTime: 60, extrusion: 10}
    },
    {id: 2, name: "nozzle 0.4", ref: "", status: "stock", metrics: [], totals: {}},
    {id: 3, name: "Belt", ref: "", status: "stock", metrics: [], totals: {}},
    {id: 4, name: "Sheet", ref: "", status: "installed", place: "bed", metrics: []}
];
const PLACES = [
    {key: "printer", metrics: ["printTime"]},
    {key: "tool0", metrics: ["printTime", "extrusion"]},
    {key: "bed", metrics: ["printTime"]}
];

// A thenable that settles at once, like a jQuery request that already answered.
function answered(data) {
    return {then: (done) => Promise.resolve(done(data))};
}

function failed(error) {
    return {then: (done, fail) => Promise.resolve(fail(error))};
}

function make(overrides) {
    const calls = [];
    const modals = [];
    const record =
        (name, answer) =>
        (...args) => {
            calls.push([name, ...args]);
            return answer ? answer(...args) : answered({parts: PARTS, places: PLACES});
        };
    const options = Object.assign(
        {
            format: format,
            rows: rowsModule,
            gettext: t,
            labels: () => LABELS,
            units: () => ({}),
            locale: () => "en",
            dateText: (timestamp) => "T" + timestamp,
            dateInput: () => "2026-12-09",
            dateToTimestamp: (value) => (value === "2026-12-09" ? null : 1000),
            refForName: (name) => (name === "Belt" ? "GT2" : ""),
            errorMessages: (error) => [error],
            notifyError: (error) => calls.push(["notify", error]),
            confirm: (dialog) => dialog.onproceed(),
            modal: (name, action) => modals.push([name, action]),
            notes: {
                load: (text, delta) => calls.push(["notes", text, delta]),
                read: () => ({text: "n", delta: "d", html: "h"})
            },
            changed: () => calls.push(["changed"]),
            api: {
                list: record("list"),
                create: record("create"),
                update: record("update"),
                remove: record("remove"),
                install: record("install"),
                take: record("take")
            }
        },
        overrides || {}
    );
    const parts = partsModule.createParts(ko, options);
    parts.apply({parts: PARTS, places: PLACES});
    return {parts, calls, modals};
}

test("loaded parts give rows, places and the names for the counter labels", () => {
    const {parts} = make();

    assert.deepEqual(
        parts.rows().map((row) => row.number),
        ["#1", "#4", "#2", "#3"]
    );
    assert.deepEqual(parts.placeOptions(), [
        {value: "printer", text: "Whole printer"},
        {value: "tool0", text: "Tool head"},
        {value: "bed", text: "Heated bed"}
    ]);
    assert.deepEqual(parts.names()[0], {id: 1, name: "Nozzle 0.4"});
    parts.applyLive({1: {printTime: 60, extrusion: 2000}});
    assert.equal(parts.rows()[0].metrics[1].text, "2.000 m");
});

test("the list shows all parts, or those of one status", () => {
    const {parts} = make();
    assert.equal(parts.filter(), "all");
    assert.deepEqual(
        parts.filterOptions.map((option) => option.text),
        ["Installed", "In stock", "Retired", "All parts"]
    );
    const count = (filter) => {
        parts.filter(filter);
        return parts.rows().length;
    };
    assert.deepEqual(
        parts.filterOptions.map((option) => count(option.value)),
        [2, 2, 0, 4]
    );
});

test("the search narrows down the parts the status filter shows", () => {
    const {parts} = make({
        guideTitles: (ids) => (ids || []).map((id) => "Guide " + id)
    });
    parts.apply({
        parts: PARTS.map((part) =>
            part.id === 3
                ? Object.assign({}, part, {vendor: "Gates", notes: "2 m", guides: [7]})
                : part
        )
    });
    const found = (query) => {
        parts.query(query);
        return parts.rows().map((row) => row.number);
    };

    assert.deepEqual(found("NOZZLE"), ["#1", "#2"]);
    assert.deepEqual(found("e3d"), ["#1"]);
    assert.deepEqual(found("heated bed"), ["#4"]);
    ["#3", "gates", "2 M", "guide 7"].forEach((query) => {
        assert.deepEqual(found(query), ["#3"], query);
    });
    assert.deepEqual(found("fan"), []);
    parts.filter("stock");
    assert.deepEqual(found("nozzle"), ["#2"]);
    assert.deepEqual(found(""), ["#2", "#3"]);
});

test("a group of equal spares shows only the entries found", () => {
    const {parts} = make();
    const spare = {name: "Belt", ref: "GT2", status: "stock", metrics: [], totals: {}};
    parts.apply({
        parts: [
            Object.assign({id: 5, notes: "old"}, spare),
            Object.assign({id: 6, notes: "new"}, spare),
            Object.assign({id: 7, notes: "new"}, spare)
        ]
    });
    const shown = () =>
        parts.groupedRows().map((row) => (row.group ? row.numbers : row.number));

    assert.deepEqual(shown(), ["#5, #6, #7"]);
    parts.query("new");
    assert.deepEqual(shown(), ["#6, #7"]);
    parts.query("old");
    assert.deepEqual(shown(), ["#5"]);
});

test("the install history opens per part and stays open over a reload", () => {
    const {parts} = make();
    const nozzle = parts.rows()[0];

    assert.equal(parts.isExpanded(nozzle), false);
    parts.toggleHistory(nozzle);
    assert.equal(parts.isExpanded(nozzle), true);
    assert.equal(parts.isExpanded(parts.rows()[1]), false);
    parts.apply({parts: PARTS});
    assert.equal(parts.isExpanded(parts.rows()[0]), true);
    parts.toggleHistory(nozzle);
    assert.equal(parts.isExpanded(nozzle), false);
});

test("the install history takes the pushed totals", () => {
    const {parts} = make();
    const nozzle = parts.rows()[0];
    assert.equal(parts.historyFor(nozzle).total.cells[1].text, "10 mm");
    parts.applyLive({1: {printTime: 60, extrusion: 2000}});
    assert.equal(parts.historyFor(nozzle).total.cells[1].text, "2.000 m");
});

test("a new part goes to stock or is installed since a date", async () => {
    const {parts, calls, modals} = make();

    parts.showEditor(null);
    assert.deepEqual(modals.pop(), ["editor", "show"]);
    assert.equal(parts.editor.title(), "Add part");
    parts.editor.name("Belt");
    parts.suggestRef();
    assert.equal(parts.editor.ref(), "GT2");
    assert.deepEqual(parts.editorRequest(), {
        name: "Belt",
        ref: "GT2",
        notes: "n",
        notesDelta: "d",
        notesHtml: "h",
        bedTypes: [],
        guides: [],
        vendor: "",
        purchasedAt: null,
        price: null,
        lifetime: null,
        lifetimeMetric: null
    });
    parts.editor.installed(true);
    parts.editor.place("tool0");
    parts.editor.installedOn("2026-11-01");
    await parts.saveEditor();

    const create = calls.filter((call) => call[0] === "create")[0];
    assert.equal(create[1].place, "tool0");
    assert.equal(create[1].installedAt, 1000);
    assert.deepEqual(modals.pop(), ["editor", "hide"]);
    assert.ok(calls.some((call) => call[0] === "changed"));
});

test("a quantity goes with new spares and with a changed one", () => {
    const {parts, calls} = make();
    const spares = {id: 5, name: "Wiper", ref: "", status: "stock", quantity: 5};
    parts.apply({parts: [spares, PARTS[0]]});

    parts.showEditor(null);
    assert.equal(parts.editor.takesQuantity(), true);
    parts.editor.quantity("4");
    assert.equal(parts.editorRequest().quantity, 4);
    parts.editor.quantity("1.5");
    assert.equal(parts.editorRequest().quantity, "1.5");
    parts.editor.installed(true);
    assert.equal(parts.editor.takesQuantity(), false);
    assert.ok(!("quantity" in parts.editorRequest()));
    parts.editor.installed(false);
    parts.editor.plate(true);
    assert.ok(!("quantity" in parts.editorRequest()));

    // Unchanged it is not sent: another browser may have installed one meanwhile.
    parts.showEditor(spares);
    assert.equal(parts.editor.quantity(), "5");
    assert.ok(!("quantity" in parts.editorRequest()));
    parts.editor.quantity("6");
    assert.equal(parts.editorRequest().quantity, 6);
    // Made a plate, the pieces stay in sight to be lowered.
    parts.editor.plate(true);
    assert.equal(parts.editor.takesQuantity(), true);

    parts.showEditor(PARTS[0]);
    assert.equal(parts.editor.takesQuantity(), false);

    parts.deletePart(spares);
    assert.ok(calls.some((call) => call[0] === "remove" && call[1] === 5));
});

test("an installed part sets the number of its spares", () => {
    const {parts} = make();
    const installed = {
        id: 1,
        name: "Cutter",
        ref: "",
        status: "installed",
        place: "tool0",
        periods: [{place: "tool0"}]
    };
    const spares = {id: 2, name: "cutter", ref: "", status: "stock", quantity: 2};
    const open = (part, all) => {
        parts.apply({parts: all});
        parts.showEditor(part);
        return parts.editor;
    };

    let editor = open(installed, [installed]);
    assert.equal(editor.takesSpares(), true);
    assert.equal(editor.takesQuantity(), false);
    assert.equal(editor.spares(), "0");
    assert.ok(!("spares" in parts.editorRequest()));
    editor.spares("3");
    assert.equal(parts.editorRequest().spares, 3);
    editor.spares("1.5");
    assert.equal(parts.editorRequest().spares, "1.5");
    editor.plate(true);
    assert.equal(editor.takesSpares(), false);
    assert.ok(!("spares" in parts.editorRequest()));

    editor = open(installed, [installed, spares]);
    assert.equal(editor.spares(), "2");
    assert.equal(editor.sparesLocked(), false);
    editor.spares("0");
    assert.equal(parts.editorRequest().spares, 0);

    // Several entries are changed one by one in the list.
    editor = open(installed, [installed, spares, {...spares, id: 3, quantity: 1}]);
    assert.equal(editor.spares(), "3");
    assert.equal(editor.sparesLocked(), true);
    editor.spares("9");
    assert.ok(!("spares" in parts.editorRequest()));

    editor = open(spares, [installed, spares]);
    assert.equal(editor.takesSpares(), false);
    parts.showCopy(installed);
    assert.equal(editor.takesSpares(), false);
    parts.showEditor(null);
    assert.equal(editor.takesSpares(), false);
    assert.ok(!("spares" in parts.editorRequest()));
});

test("a part added as installed takes the number of its spares", () => {
    const {parts} = make();
    const spares = {id: 2, name: "Cutter", ref: "", status: "stock", quantity: 2};
    parts.apply({parts: [spares, {...spares, id: 3, name: "Cutter X"}]});
    const editor = parts.editor;

    parts.showEditor(null);
    editor.installed(true);
    assert.equal(editor.takesSpares(), true);
    assert.equal(editor.takesQuantity(), false);
    assert.equal(editor.spares(), "0");
    editor.name("Sock");
    editor.spares("3");
    const data = parts.editorRequest();
    assert.equal(data.spares, 3);
    assert.ok(!("quantity" in data));
    editor.plate(true);
    assert.ok(!("spares" in parts.editorRequest()));

    // The spares there are of the typed name show until a number is typed.
    parts.showEditor(null);
    editor.installed(true);
    editor.name("cutter");
    assert.equal(editor.spares(), "2");
    assert.ok(!("spares" in parts.editorRequest()));
    editor.ref("X1");
    assert.equal(editor.spares(), "0");
    editor.spares("2");
    editor.ref("");
    assert.equal(editor.spares(), "2");
    editor.ref("X1");
    assert.equal(parts.editorRequest().spares, 2);

    // In several entries: locked, and the typed number is back with another name.
    parts.apply({parts: [spares, {...spares, id: 3}]});
    editor.ref("");
    assert.equal(editor.spares(), "4");
    assert.equal(editor.sparesLocked(), true);
    assert.ok(!("spares" in parts.editorRequest()));
    editor.name("Sock");
    assert.equal(editor.spares(), "2");
    assert.equal(editor.sparesLocked(), false);

    // In stock it is a quantity instead.
    editor.installed(false);
    assert.equal(editor.takesSpares(), false);
    assert.ok(!("spares" in parts.editorRequest()));
});

test("a further piece goes to the next free tool head", () => {
    const places = ["printer", "tool0", "tool1", "tool2", "bed"].map((value) => ({
        value
    }));
    const next = partsModule.nextPlace;
    assert.equal(next("tool0", ["tool0"], places), "tool1");
    assert.equal(next("tool1", ["tool1", "tool2"], places), "tool0");
    assert.equal(next("tool0", ["tool0", "tool1", "tool2"], places), "tool0");
    assert.equal(next("printer", ["printer"], places), "printer");
    assert.equal(next("bed", ["bed"], []), "bed");
});

test("several pieces are added installed, each at its place", async () => {
    const {parts, calls} = make();
    const places = ["printer", "tool0", "tool1", "tool2", "bed"].map((key) => ({key}));
    parts.apply({parts: [], places});
    const editor = parts.editor;
    const more = () => editor.morePlaces().map((row) => row.place());

    parts.showEditor(null);
    assert.equal(editor.takesPieces(), false);
    editor.installed(true);
    editor.name("Sock");
    assert.equal(editor.takesPieces(), true);
    assert.equal(editor.placesMore(), false);
    assert.ok(!("morePlaces" in parts.editorRequest()));
    editor.pieces("3");
    assert.deepEqual(more(), ["printer", "printer"]);
    editor.place("tool0");
    assert.deepEqual(more(), ["tool1", "tool2"]);
    // A picked place stays while the number changes.
    editor.morePlaces()[0].place("bed");
    editor.pieces("");
    editor.pieces("4");
    assert.deepEqual(more(), ["bed", "tool2", "tool1"]);
    editor.pieces("2");
    const data = parts.editorRequest();
    assert.equal(data.place, "tool0");
    assert.deepEqual(data.morePlaces, ["bed"]);

    for (const value of ["0", "21", "1.5", ""]) {
        editor.pieces(value);
        assert.equal(parts.saveEditor(), null);
        assert.equal(
            editor.errors()[0],
            "The installed pieces must be a whole number from 1 to 20."
        );
    }
    assert.ok(!calls.some((call) => call[0] === "create"));
    editor.plate(true);
    assert.ok(!("morePlaces" in parts.editorRequest()));
    await parts.saveEditor();
    assert.ok(calls.some((call) => call[0] === "create"));
});

test("an installed part shows its pieces and takes further ones", () => {
    const {parts} = make();
    const places = ["tool0", "tool1", "tool2"].map((key) => ({key}));
    const sock = {id: 1, name: "Sock", ref: "", status: "installed", place: "tool0"};
    const other = {...sock, id: 2, name: "sock", place: "tool1"};
    const stock = {id: 3, name: "Sock", ref: "", status: "stock"};
    parts.apply({parts: [sock, other, stock], places});
    const editor = parts.editor;

    parts.showEditor(sock);
    assert.equal(editor.pieces(), "2");
    assert.equal(editor.leastPieces(), 2);
    assert.equal(editor.takesMoreDate(), false);
    let data = parts.editorRequest();
    assert.ok(!("morePlaces" in data) && !("installedAt" in data) && !("place" in data));

    editor.name("Silicone sock");
    editor.pieces("3");
    assert.equal(editor.takesMoreDate(), true);
    editor.moreInstalledOn("2026-11-01");
    data = parts.editorRequest();
    assert.deepEqual(data.morePlaces, ["tool2"]);
    assert.equal(data.moreInstalledAt, 1000);
    assert.ok(!("installedAt" in data));
    assert.ok(!("place" in data));
    editor.pieces("1");
    assert.equal(parts.saveEditor(), null);
    assert.match(editor.errors()[0], /from 2 to 21/);

    parts.showEditor(stock);
    assert.equal(editor.takesPieces(), false);
    parts.showCopy(sock);
    assert.equal(editor.takesPieces(), false);
    assert.equal(editor.pieces(), "1");
});

test("the installation day of an installed part is sent when changed", () => {
    const {parts} = make({dateInput: format.dateInputValue});
    const installedAt = new Date(2026, 4, 14, 15, 30).getTime() / 1000;
    const sock = {id: 1, name: "Sock", status: "installed", place: "tool0", installedAt};
    parts.apply({parts: [sock, {id: 2, name: "Belt", status: "stock"}]});

    parts.showEditor(sock);
    assert.equal(parts.editor.installedOn(), "2026-05-14");
    assert.ok(!("installedAt" in parts.editorRequest()));
    parts.editor.installedOn("2026-05-01");
    assert.equal(
        parts.editorRequest().installedAt,
        new Date(2026, 4, 1).getTime() / 1000
    );
    parts.showEditor(parts.parts()[1]);
    parts.editor.installedOn("2026-05-01");
    assert.ok(!("installedAt" in parts.editorRequest()));
});

test("a date filled in part is not saved as empty", () => {
    let message = "Purchased on: not complete";
    const {parts, calls} = make({dateError: () => message});
    parts.apply({parts: PARTS, places: PLACES});
    parts.showEditor(null);
    assert.equal(parts.saveEditor(), null);
    assert.deepEqual(parts.editor.errors(), [message]);
    parts.showInstall(PARTS[1]);
    assert.equal(parts.saveInstall(), null);
    assert.deepEqual(parts.install.errors(), [message]);
    assert.ok(!calls.some((call) => call[0] === "create" || call[0] === "install"));
    message = "";
    parts.showEditor(null);
    parts.saveEditor();
    assert.ok(calls.some((call) => call[0] === "create"));
});

test("a copy is a new part with the data of the old one", async () => {
    const {parts, calls} = make();
    const source = {
        id: 7,
        name: "Nozzle 0.6",
        ref: "E3D",
        status: "installed",
        place: "tool0",
        notes: "hard",
        notesDelta: "delta",
        guides: [2],
        vendor: "Shop",
        purchasedAt: 1700000000,
        price: 24.9,
        lifetime: 5000.4,
        lifetimeMetric: "extrusion",
        metrics: ["extrusion"],
        periods: [{place: "tool0"}]
    };
    parts.apply({parts: [source]});

    parts.showCopy(parts.rows()[0]);

    assert.equal(parts.editor.title(), "Copy #7 Nozzle 0.6");
    assert.equal(parts.editor.isNew(), true);
    assert.equal(parts.editor.takesQuantity(), true);
    assert.ok(calls.some((call) => call[0] === "notes" && call[2] === "delta"));
    const data = parts.editorRequest();
    assert.equal(data.name, "Nozzle 0.6");
    assert.equal(data.ref, "E3D");
    assert.deepEqual(data.guides, [2]);
    assert.equal(data.vendor, "Shop");
    assert.equal(data.price, 24.9);
    assert.equal(data.lifetime, 5000.4);
    assert.equal(data.purchasedAt, null);
    assert.ok(!("place" in data));
    await parts.saveEditor();
    assert.ok(calls.some((call) => call[0] === "create"));

    // The next empty dialog is no copy.
    parts.showEditor(null);
    assert.equal(parts.editor.title(), "Add part");
    assert.equal(parts.editor.name(), "");
});

test("a group of equal spares opens and installs from its oldest entry", () => {
    const {parts, modals} = make();
    parts.apply({
        parts: [
            {id: 5, name: "Wiper", ref: "", status: "stock", quantity: 5},
            {id: 6, name: "Wiper", ref: "", status: "stock", quantity: 2}
        ]
    });
    assert.equal(parts.groupedRows().length, 1);
    parts.toggleGroup(parts.groupedRows()[0]);
    assert.equal(parts.groupedRows().length, 3);

    parts.installFromGroup(parts.groupedRows()[0]);
    assert.equal(parts.install.partId(), 5);
    assert.deepEqual(modals.pop(), ["install", "show"]);
    assert.deepEqual(
        parts.install.spareOptions().map((option) => option.text),
        ["#5 Wiper (5 in stock)", "#6 Wiper (2 in stock)"]
    );
    parts.toggleGroup(parts.groupedRows()[0]);
    assert.equal(parts.groupedRows().length, 1);
});

test("a build plate sends its plate types, known ones first", () => {
    const {parts} = make();
    parts.apply({knownBedTypes: ["Cool Plate", "Textured PEI Plate"]});

    parts.showEditor({
        id: 7,
        name: "Satin",
        ref: "",
        bedTypes: ["textured pei plate", "Satin"]
    });
    assert.equal(parts.editor.plate(), true);
    assert.deepEqual(parts.editor.bedTypes(), ["Textured PEI Plate"]);
    assert.equal(parts.editor.otherBedTypes(), "Satin");
    assert.equal(parts.editor.plateMark(), "; mmpp_plate = #7");

    parts.editor.otherBedTypes("Satin, satin , Smooth,");
    assert.deepEqual(parts.editorRequest().bedTypes, [
        "Textured PEI Plate",
        "Satin",
        "Smooth"
    ]);
    // No longer a plate: its types go.
    parts.editor.plate(false);
    assert.deepEqual(parts.editorRequest().bedTypes, []);

    parts.showEditor(null);
    assert.equal(parts.editor.plate(), false);
    assert.equal(parts.editor.plateMark(), "");
});

test("a build plate goes on the bed and replaces the plate lying there", () => {
    const {parts} = make();

    parts.showEditor(null);
    assert.equal(parts.editor.place(), "printer");
    parts.editor.plate(true);
    assert.equal(parts.editor.place(), "bed");

    const places = [{value: "printer"}, {value: "bed"}];
    const plate = {id: 9, name: "Glass", bedTypes: ["Glass"], status: "stock"};
    assert.equal(partsModule.defaultPlace(plate, places), "bed");
    assert.equal(partsModule.defaultPlace({id: 8, name: "Belt"}, places), "printer");
    assert.equal(
        partsModule.defaultPlace(Object.assign({lastPlace: "printer"}, plate), places),
        "printer"
    );
    const lying = {
        id: 4,
        name: "PEI",
        status: "installed",
        place: "bed",
        bedTypes: ["x"]
    };
    assert.equal(partsModule.defaultReplaces([lying], "bed", "Glass", 9, true), 4);
    assert.equal(partsModule.defaultReplaces([lying], "bed", "Glass", 9, false), null);
});

test("a spare can be installed since a past day, a move cannot", () => {
    const {parts} = make();

    parts.showInstall(parts.find(2));
    assert.equal(parts.install.fromStock(), true);
    assert.equal(parts.install.installedOn(), "2026-12-09");
    parts.install.place("tool0");
    // Today means now: no date is sent.
    assert.equal(parts.installRequest().installedAt, undefined);
    parts.install.installedOn("2026-11-01");
    assert.equal(parts.installRequest().installedAt, 1000);

    parts.showInstall(parts.find(1));
    assert.equal(parts.install.fromStock(), false);
    parts.install.installedOn("2026-11-01");
    assert.equal(parts.installRequest().installedAt, undefined);
});

test("plate types split into known and own ones and join without doubles", () => {
    const known = ["Cool Plate", "High Temp Plate"];

    assert.deepEqual(partsModule.splitBedTypes(["high temp plate", "Glass"], known), {
        known: ["High Temp Plate"],
        other: ["Glass"]
    });
    assert.deepEqual(partsModule.joinBedTypes(["Cool Plate"], " glass, COOL PLATE,"), [
        "Cool Plate",
        "glass"
    ]);
});

test("an edit sends no place and keeps the dialog open on errors", async () => {
    const {parts, calls, modals} = make({
        api: {
            update: () => failed("A name is required"),
            list: () => answered({})
        }
    });

    parts.showEditor(parts.rows()[0]);
    assert.equal(parts.editor.title(), "Edit part");
    assert.deepEqual(calls.pop(), ["notes", undefined, undefined]);
    parts.editor.name("");
    await parts.saveEditor();

    assert.deepEqual(parts.editor.errors(), ["A name is required"]);
    assert.equal(parts.editor.saving(), false);
    assert.deepEqual(modals.pop(), ["editor", "show"]);
});

test("installing a spare suggests the part of the same name to replace", () => {
    const {parts} = make();

    parts.showInstall(parts.find(2));
    // A spare without a last place goes to the first place.
    assert.equal(parts.install.place(), "printer");
    parts.install.place("tool0");
    assert.deepEqual(
        parts.install.replaceOptions().map((option) => option.value),
        [null, 1]
    );
    assert.equal(partsModule.defaultReplaces(PARTS, "tool0", "NOZZLE 0.4", 2), 1);
    assert.deepEqual(parts.installRequest(), {place: "tool0", replaces: null});
});

test("replacing an installed part picks a spare and moves its tasks", async () => {
    const {parts, calls} = make();

    parts.showReplace(parts.rows()[0]);
    assert.equal(parts.install.pickPart(), true);
    assert.equal(parts.install.title(), "Replace part");
    // The spare named like the old part.
    assert.equal(parts.install.partId(), 2);
    assert.deepEqual(parts.installRequest(), {
        place: "tool0",
        replaces: 1,
        replacedTo: "retired",
        moveTasks: true
    });
    parts.install.replacedTo("stock");
    assert.equal(parts.install.moveTasks(), false);
    await parts.saveInstall();

    assert.deepEqual(calls.filter((call) => call[0] === "install")[0], [
        "install",
        2,
        {place: "tool0", replaces: 1, replacedTo: "stock", moveTasks: false}
    ]);
});

test("without a spare nothing is sent", () => {
    const {parts, calls} = make();
    parts.apply({parts: [PARTS[0]]});

    parts.showReplace(parts.rows()[0]);

    assert.equal(parts.saveInstall(), null);
    assert.deepEqual(parts.install.errors(), ["Add a spare part first."]);
    assert.ok(!calls.some((call) => call[0] === "install"));
});

test("remove, retire, restock and delete", async () => {
    const {parts, calls} = make();

    parts.showRemove(parts.rows()[0]);
    assert.equal(parts.removal.title(), "Remove #1 Nozzle 0.4");
    parts.removal.to("retired");
    await parts.saveRemove();
    await parts.retire(parts.find(3));
    await parts.restock(parts.find(3));
    parts.deletePart(parts.find(3));

    assert.deepEqual(
        calls.filter((call) => ["take", "remove"].includes(call[0])),
        [
            ["take", 1, {to: "retired"}],
            ["take", 3, {to: "retired"}],
            ["take", 3, {to: "stock"}],
            ["remove", 3]
        ]
    );
});

test("an error without a dialog is notified", async () => {
    const {parts, calls} = make({
        api: {take: () => failed("busy"), list: () => answered({})}
    });

    await parts.retire(parts.find(3));

    assert.deepEqual(calls.pop(), ["notify", "busy"]);
});

test("the done dialog offers the part the task counts on first", () => {
    const task = {counter: "part:4:printTime"};

    assert.equal(partsModule.taskPartId(task, format), 4);
    assert.equal(partsModule.taskPartId({counter: "printTime"}, format), null);
    assert.deepEqual(
        partsModule
            .swapOutOptions(PARTS, task, format, LABELS, 1)
            .map((option) => option.text),
        ["#4 Sheet (Heated bed)", "#1 Nozzle 0.4 (Tool head)"]
    );
    assert.deepEqual(partsModule.swapInOptions(PARTS, PARTS[0], format, t), [
        {value: 2, text: "#2 nozzle 0.4"},
        {value: 3, text: "#3 Belt"},
        {value: "new", text: "New part: Nozzle 0.4"}
    ]);
    assert.equal(partsModule.defaultSwapIn(PARTS, PARTS[0]), 2);
    assert.equal(partsModule.defaultSwapIn(PARTS, PARTS[3]), "new");
});

// An installed plate and nozzle, and in stock a nozzle entered before the plates.
const plate = (id, name, status) => ({
    id,
    name,
    ref: "",
    status,
    place: status === "installed" ? "bed" : null,
    bedTypes: ["Textured PEI Plate"],
    metrics: []
});
const MIXED = [
    plate(7, "Build Plate", "installed"),
    {id: 8, name: "Nozzle 0.6", ref: "", status: "stock", bedTypes: [], metrics: []},
    {
        id: 9,
        name: "Nozzle 0.4",
        ref: "",
        status: "installed",
        place: "tool0",
        bedTypes: [],
        metrics: []
    },
    plate(10, "Glass Plate", "stock")
];

test("a build plate is only replaced by a plate, another part never by one", () => {
    const values = (parts, out) =>
        partsModule.swapInOptions(parts, out, format, t).map((option) => option.value);

    assert.deepEqual(values(MIXED, MIXED[0]), [10, "new"]);
    assert.deepEqual(values(MIXED, MIXED[2]), [8, "new"]);
    assert.deepEqual(values(MIXED.slice(0, 3), MIXED[0]), ["new"]);
    // Neither is named like the old part, so nothing is assumed.
    assert.equal(partsModule.defaultSwapIn(MIXED, MIXED[0]), "new");
    assert.equal(partsModule.defaultSwapIn(MIXED, MIXED[2]), "new");
});

test("a spare named like the old part is offered first", () => {
    const parts = MIXED.concat([
        {id: 11, name: "nozzle 0.4", ref: "", status: "stock", metrics: []}
    ]);

    assert.deepEqual(
        partsModule
            .swapInOptions(parts, parts[2], format, t)
            .map((option) => option.value),
        [11, 8, "new"]
    );
    assert.equal(partsModule.defaultSwapIn(parts, parts[2]), 11);
});

test("replacing a part offers fitting spares and preselects only its namesake", () => {
    const {parts, calls} = make();
    parts.apply({parts: MIXED});
    const offered = () => parts.install.spareOptions().map((option) => option.value);

    parts.showReplace(parts.find(7));
    assert.deepEqual(offered(), [null, 10]);
    assert.equal(parts.install.partId(), null);
    // Nothing picked, nothing sent.
    assert.equal(parts.saveInstall(), null);
    assert.deepEqual(parts.install.errors(), ["Pick a spare part"]);
    assert.ok(!calls.some((call) => call[0] === "install"));

    parts.showReplace(parts.find(9));
    assert.deepEqual(offered(), [null, 8]);
    assert.equal(parts.install.partId(), null);

    // Only a nozzle in stock is no spare for a plate.
    parts.apply({parts: MIXED.slice(0, 3)});
    parts.showReplace(parts.find(7));
    assert.deepEqual(offered(), []);
    parts.saveInstall();
    assert.deepEqual(parts.install.errors(), ["Add a spare part first."]);
});

test("the swap of a done request", () => {
    assert.equal(partsModule.swapRequest("", "new", "retired"), null);
    assert.deepEqual(partsModule.swapRequest("1", "new", "stock"), {
        out: 1,
        in: "new",
        outTo: "stock"
    });
    assert.deepEqual(partsModule.swapRequest(1, "2", "bin"), {
        out: 1,
        in: 2,
        outTo: "retired"
    });
});

test("the delete confirmation escapes the part name", () => {
    const dialogs = [];
    const {parts} = make({confirm: (dialog) => dialogs.push(dialog)});

    parts.deletePart({id: 9, name: "<img src=x onerror=alert(1)>"});

    assert.ok(dialogs[0].message.includes("&#60;img src=x onerror=alert(1)&#62;"));
    assert.ok(!dialogs[0].message.includes("<img"));
});

test("purchase data and the expected life go out in raw units", () => {
    const {parts} = make({currency: () => "€"});
    parts.showEditor({
        id: 1,
        name: "Nozzle 0.4",
        ref: "",
        metrics: ["printTime", "extrusion"],
        vendor: "Shop",
        purchasedAt: null,
        price: 24.9,
        lifetime: 1800000,
        lifetimeMetric: "printTime"
    });
    assert.equal(parts.editor.vendor(), "Shop");
    assert.equal(parts.editor.price(), "24.9");
    // Times default to hours in the dialog.
    assert.equal(parts.editor.lifetime(), "500");
    assert.equal(parts.editor.lifetimeUnit(), "h");
    let request = parts.editorRequest();
    assert.equal(request.lifetime, 1800000);
    assert.equal(request.lifetimeMetric, "printTime");
    assert.equal(request.price, 24.9);

    parts.editor.price("19,5");
    parts.editor.lifetime("2");
    parts.editor.lifetimeMetric("extrusion");
    parts.editor.purchasedOn("2026-12-01");
    request = parts.editorRequest();
    assert.equal(request.price, 19.5);
    assert.equal(request.lifetime, 2000);
    assert.equal(request.lifetimeMetric, "extrusion");
    assert.equal(request.purchasedAt, new Date(2026, 11, 1).getTime() / 1000);

    parts.editor.price("cheap");
    parts.editor.lifetime("");
    request = parts.editorRequest();
    assert.equal(request.price, "cheap");
    assert.equal(request.lifetime, null);
    assert.equal(request.lifetimeMetric, null);
});

test("a part without a life suggests a task's interval on it", () => {
    const {parts} = make({
        taskLife: (id) => (id === 1 ? {metric: "extrusion", value: 500000} : null)
    });
    parts.showEditor(PARTS[0]);
    assert.equal(parts.editor.lifetimeMetric(), "extrusion");
    assert.equal(parts.editor.lifetime(), "500");
    parts.showEditor(PARTS[2]);
    assert.equal(parts.editor.lifetimeMetric(), "printTime");
    assert.equal(parts.editor.lifetime(), "");
});

test("rows show the purchase and how far a part is used up", () => {
    const {parts} = make({currency: () => "€"});
    parts.apply({
        parts: [
            Object.assign({}, PARTS[0], {
                vendor: "Shop",
                purchasedAt: 100,
                price: 20,
                lifetime: 240,
                lifetimeMetric: "printTime"
            })
        ]
    });
    const row = parts.rows()[0];
    assert.equal(row.purchaseText, "Shop · T100 · 20.00 €");
    assert.equal(row.wearText, "25 % used · 15.00 € left");
});

test("a place offers its counters, no place those of all", () => {
    assert.deepEqual(partsModule.metricsAt(PLACES, "bed"), ["printTime"]);
    assert.deepEqual(partsModule.metricsAt(PLACES, "none"), []);
    assert.deepEqual(partsModule.metricsAt(PLACES, null), ["printTime", "extrusion"]);
    assert.deepEqual(partsModule.metricsAt(undefined, "bed"), []);
});

test("the expected life offers only what the place of the part counts", () => {
    const {parts} = make();
    const offered = () => parts.editor.lifetimeOptions().map((option) => option.value);
    parts.load();
    parts.showEditor(null);
    // In stock, any place may follow.
    assert.deepEqual(offered(), ["printTime", "extrusion"]);

    parts.editor.installed(true);
    parts.editor.place("tool0");
    parts.editor.lifetimeMetric("extrusion");
    parts.editor.place("bed");

    assert.deepEqual(offered(), ["printTime"]);
    assert.equal(parts.editor.lifetimeMetric(), "printTime");
});

test("an expected life goes with its counter when the place does not count it", () => {
    const {parts} = make();
    parts.load();
    parts.showEditor(null);
    parts.editor.installed(true);
    parts.editor.place("tool0");
    parts.editor.lifetimeMetric("extrusion");
    parts.editor.lifetime("500");
    parts.editor.place("bed");

    assert.equal(parts.editor.lifetimeMetric(), "printTime");
    assert.equal(parts.editor.lifetime(), "");
    assert.equal(parts.editorRequest().lifetime, null);

    // A counter the next place has as well keeps its life.
    parts.editor.lifetime("300");
    parts.editor.place("tool0");
    assert.equal(parts.editor.lifetimeMetric(), "printTime");
    assert.equal(parts.editor.lifetime(), "300");
});

test("a saved counter the place does not count stays, marked", () => {
    const sheet = {...PARTS[3], lifetime: 5, lifetimeMetric: "extrusion"};
    const {parts} = make();
    parts.load();
    parts.showEditor(sheet);

    assert.equal(parts.editor.lifetimeMetric(), "extrusion");
    assert.deepEqual(parts.editor.lifetimeOptions(), [
        {value: "printTime", text: "Print time"},
        {value: "extrusion", text: "Extrusion (not counted there)"}
    ]);
});
