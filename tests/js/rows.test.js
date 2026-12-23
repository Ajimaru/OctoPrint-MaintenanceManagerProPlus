// Tests for the kept table rows; run with `node --test tests/js/*.test.js`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const js = path.join(__dirname, "../../octoprint_MaintenanceManagerProPlus/static/js/");
const rowsModule = require(js + "MaintenanceManagerProPlus-rows.js");

// A minimal Knockout: observables that count their notifications, and computeds.
const ko = {
    observable(value) {
        const observable = function (next) {
            if (arguments.length) {
                value = next;
                observable.writes += 1;
                return undefined;
            }
            return value;
        };
        observable.writes = 0;
        observable.peek = () => value;
        return observable;
    },
    pureComputed(read) {
        return () => read();
    }
};

const SPEC = {
    key: (row) => row.id,
    live: ["text"],
    quiet: ["raw"],
    lists: {parts: {key: (part) => part.kind, live: ["percent"]}}
};

function row(id, values) {
    return Object.assign(
        {id: id, name: "Row " + id, text: "0", raw: 0, parts: []},
        values || {}
    );
}

test("sameValue compares by content", () => {
    const same = rowsModule.sameValue;
    assert.equal(same({a: [1, {b: null}]}, {a: [1, {b: null}]}), true);
    assert.equal(same(NaN, NaN), true);
    assert.equal(same({a: 1}, {a: 2}), false);
    assert.equal(same({a: 1}, {a: 1, b: 2}), false);
    assert.equal(same({a: undefined}, {b: undefined}), false);
    assert.equal(same([], {}), false);
    assert.equal(same(null, {}), false);
    assert.equal(same(1, "1"), false);
});

test("a live field changes in place, the row and the array stay", () => {
    const keep = rowsModule.keepRows(ko, SPEC);
    const first = keep([row(1), row(2)]);
    const kept = first[0];
    const second = keep([row(1, {text: "5", raw: 7}), row(2)]);
    assert.equal(second, first);
    assert.equal(second[0], kept);
    assert.equal(kept.text(), "5");
    assert.equal(kept.raw, 7);
    // The unchanged row is not even written.
    assert.equal(second[1].text.writes, 0);
});

test("a changed fixed field replaces only its row", () => {
    const keep = rowsModule.keepRows(ko, SPEC);
    const first = keep([row(1), row(2)]);
    const second = keep([row(1, {name: "New"}), row(2)]);
    assert.notEqual(second, first);
    assert.notEqual(second[0], first[0]);
    assert.equal(second[0].name, "New");
    assert.equal(second[1], first[1]);
});

test("added, removed and moved rows keep the others", () => {
    const keep = rowsModule.keepRows(ko, SPEC);
    const first = keep([row(1), row(2)]);
    const moved = keep([row(2), row(1), row(3)]);
    assert.equal(moved[0], first[1]);
    assert.equal(moved[1], first[0]);
    assert.equal(moved.length, 3);
    assert.deepEqual(
        keep([row(3)]).map((entry) => entry.id),
        [3]
    );
    assert.deepEqual(keep(null), []);
});

test("rows within a row are kept as well", () => {
    const keep = rowsModule.keepRows(ko, SPEC);
    const parts = (percent) => ({parts: [{kind: "days", percent: percent}]});
    const first = keep([row(1, parts(10))])[0];
    const list = first.parts();
    const part = list[0];
    keep([row(1, parts(11))]);
    assert.equal(first.parts(), list);
    assert.equal(first.parts.writes, 0);
    assert.equal(part.percent(), 11);
    keep([row(1, {parts: []})]);
    assert.deepEqual(first.parts(), []);
});

test("equal keys are told apart by their order", () => {
    const keep = rowsModule.keepRows(ko, SPEC);
    const first = keep([row(1), row(1)]);
    const second = keep([row(1, {text: "a"}), row(1, {text: "b"})]);
    assert.equal(second, first);
    assert.deepEqual(
        second.map((entry) => entry.text()),
        ["a", "b"]
    );
});

test("the built rows are not changed", () => {
    const built = row(1);
    const kept = rowsModule.keepRows(ko, SPEC)([built])[0];
    assert.notEqual(kept, built);
    assert.equal(built.text, "0");
});

test("onlyChanges and keptRows set how Knockout compares", () => {
    const observable = rowsModule.onlyChanges(ko.observable({}));
    assert.equal(observable.equalityComparer({a: 1}, {a: 1}), true);
    const rows = rowsModule.keptRows(ko, SPEC, () => [row(1)]);
    assert.equal(rows.equalityComparer([], []), false);
    assert.equal(rows(), rows());
});

test("a search text matches any text of a row, case ignored", () => {
    const texts = ["#4", "Düse 0.4", null, undefined, "", 12];
    ["", "  ", null, undefined, "#4", " düse ", "DÜSE 0", "12"].forEach((query) => {
        assert.equal(rowsModule.matches(query, texts), true, String(query));
    });
    // The words count as one text, and a match never spans two texts.
    ["0.4 Düse", "#4 Düse", "null", "belt"].forEach((query) => {
        assert.equal(rowsModule.matches(query, texts), false, query);
    });
    assert.equal(rowsModule.matches("a", undefined), false);
    assert.equal(rowsModule.matches("", undefined), true);
});
