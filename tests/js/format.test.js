// Tests for the display formatting; run with `node --test tests/js/`.
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const format = require(path.join(
    __dirname,
    "../../octoprint_MaintenanceManagerProPlus/static/js/MaintenanceManagerProPlus-format.js"
));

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

test("extruder labels are numbered only for several extruders", () => {
    assert.deepEqual(format.extruderLabels(0, "Extruder"), ["Extruder"]);
    assert.deepEqual(format.extruderLabels(1, "Extruder"), ["Extruder"]);
    assert.deepEqual(format.extruderLabels(3, "Extruder"), ["Extruder 1", "Extruder 2", "Extruder 3"]);
});
