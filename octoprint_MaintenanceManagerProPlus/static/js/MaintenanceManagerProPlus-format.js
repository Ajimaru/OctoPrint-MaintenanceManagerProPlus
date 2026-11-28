/*
 * Display formatting for MaintenanceManagerProPlus, shared by navbar, tab and popup.
 * Pure functions, so they also run under Node for the tests.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var formats = {};

    // OctoPrint locales use "_" ("zh_TW"), Intl expects "-".
    function numberFormat(locale, digits) {
        var options = {minimumFractionDigits: digits, maximumFractionDigits: digits};
        var tag = locale ? String(locale).replace(/_/g, "-") : undefined;
        var key = tag + "|" + digits;
        if (!formats[key]) {
            try {
                formats[key] = new Intl.NumberFormat(tag, options);
            } catch (e) {
                formats[key] = new Intl.NumberFormat(undefined, options);
            }
        }
        return formats[key];
    }

    function isNumber(value) {
        return typeof value === "number" && isFinite(value);
    }

    function pad(value) {
        return (value < 10 ? "0" : "") + value;
    }

    // Whole millimetres below 1 m, then metres or kilometres with three decimals.
    // The unit is picked on the rounded value, so 999.6 mm reads 1.000 m.
    function formatDistance(mm, locale) {
        if (!isNumber(mm)) {
            return "-";
        }
        if (Math.round(Math.abs(mm)) < 1000) {
            return numberFormat(locale, 0).format(mm) + " mm";
        }
        if (Math.round(Math.abs(mm)) < 1000000) {
            return numberFormat(locale, 3).format(mm / 1000) + " m";
        }
        return numberFormat(locale, 3).format(mm / 1000000) + " km";
    }

    // "dhms": 1d 04h 05m 09s, units after the first one zero-padded.
    // "hms": 28:05:09, the hours keep counting past a day.
    function formatPrintTime(seconds, format) {
        if (!isNumber(seconds) || seconds < 0) {
            return "-";
        }
        var total = Math.floor(seconds);
        var s = total % 60;
        var m = Math.floor(total / 60) % 60;
        var hours = Math.floor(total / 3600);

        if (format === "hms") {
            return pad(hours) + ":" + pad(m) + ":" + pad(s);
        }

        var d = Math.floor(total / 86400);
        var h = hours % 24;
        if (d > 0) {
            return d + "d " + pad(h) + "h " + pad(m) + "m " + pad(s) + "s";
        }
        if (h > 0) {
            return h + "h " + pad(m) + "m " + pad(s) + "s";
        }
        if (m > 0) {
            return m + "m " + pad(s) + "s";
        }
        return s + "s";
    }

    // One extruder is just "Extruder", several are numbered from 1.
    function extruderLabels(count, label) {
        if (count <= 1) {
            return [label];
        }
        var labels = [];
        for (var i = 1; i <= count; i++) {
            labels.push(label + " " + i);
        }
        return labels;
    }

    // Number of an OctoPrint tool heater ("tool2" -> 2), null for other names.
    function toolIndex(name) {
        var match = /^tool(\d+)$/.exec(name);
        return match ? parseInt(match[1], 10) : null;
    }

    function hasHeater(heaters, name) {
        return Object.prototype.hasOwnProperty.call(heaters, name);
    }

    // The rows shown in navbar, tab and popup: times first, then distances.
    // Heaters appear once the printer has reported them; hotends are numbered from 1
    // unless the first one is the only one.
    function counterRows(counters, options) {
        if (!counters) {
            return [];
        }
        var labels = options.labels;
        var time = function (seconds) {
            return formatPrintTime(seconds, options.timeFormat);
        };
        var distance = function (mm) {
            return formatDistance(mm, options.locale);
        };
        var heaters = counters.heaterTime || {};

        var rows = [{label: labels.printTime, text: time(counters.printTime)}];
        if (hasHeater(heaters, "bed")) {
            rows.push({label: labels.bedHeater, text: time(heaters.bed)});
        }
        var tools = Object.keys(heaters)
            .map(toolIndex)
            .filter(function (index) {
                return index !== null;
            })
            .sort(function (a, b) {
                return a - b;
            });
        tools.forEach(function (index) {
            var label = labels.hotendHeater;
            if (tools.length > 1 || index > 0) {
                label += " " + (index + 1);
            }
            rows.push({label: label, text: time(heaters["tool" + index])});
        });
        if (hasHeater(heaters, "chamber")) {
            rows.push({label: labels.chamberHeater, text: time(heaters.chamber)});
        }

        rows.push({label: labels.axisX, text: distance(counters.axisX)});
        rows.push({label: labels.axisY, text: distance(counters.axisY)});
        rows.push({label: labels.axisZ, text: distance(counters.axisZ)});
        var extrusion = counters.extrusion && counters.extrusion.length ? counters.extrusion : [0];
        var extruders = extruderLabels(extrusion.length, labels.extruder);
        extrusion.forEach(function (mm, index) {
            rows.push({label: extruders[index], text: distance(mm)});
        });
        return rows;
    }

    var api = {
        formatDistance: formatDistance,
        formatPrintTime: formatPrintTime,
        extruderLabels: extruderLabels,
        counterRows: counterRows
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusFormat = api;
    }
})(typeof window !== "undefined" ? window : null);
