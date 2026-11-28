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

    var api = {
        formatDistance: formatDistance,
        formatPrintTime: formatPrintTime,
        extruderLabels: extruderLabels
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusFormat = api;
    }
})(typeof window !== "undefined" ? window : null);
