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

    // ~~ maintenance tasks

    var HEATER_PREFIX = "heater:";
    var STATUS_ORDER = {ok: 0, soon: 1, due: 2};

    // Trigger counters are times (seconds) or distances (millimetres).
    function counterKind(key) {
        if (key === "printTime" || String(key).indexOf(HEATER_PREFIX) === 0) {
            return "time";
        }
        return "distance";
    }

    // Names a trigger counter like the counter rows; tools counts the tool heaters.
    function counterLabel(key, labels, tools) {
        var fixed = {
            printTime: labels.printTime,
            axisX: labels.axisX,
            axisY: labels.axisY,
            axisZ: labels.axisZ,
            extrusion: labels.extruder
        };
        if (Object.prototype.hasOwnProperty.call(fixed, key)) {
            return fixed[key];
        }
        var heater = String(key).indexOf(HEATER_PREFIX) === 0 ? key.slice(HEATER_PREFIX.length) : null;
        if (heater === "bed") {
            return labels.bedHeater;
        }
        if (heater === "chamber") {
            return labels.chamberHeater;
        }
        var index = heater === null ? null : toolIndex(heater);
        if (index !== null) {
            return labels.hotendHeater + (tools > 1 || index > 0 ? " " + (index + 1) : "");
        }
        return String(key);
    }

    function toolHeaterCount(keys) {
        return (keys || []).filter(function (key) {
            return String(key).indexOf(HEATER_PREFIX + "tool") === 0;
        }).length;
    }

    // Intervals are entered and shown in hours, metres and days.
    function toDialogUnits(key, value) {
        if (!isNumber(value)) {
            return null;
        }
        return counterKind(key) === "time" ? value / 3600 : value / 1000;
    }

    function fromDialogUnits(key, value) {
        var number = typeof value === "string" ? parseFloat(value.replace(",", ".")) : value;
        if (!isNumber(number)) {
            return null;
        }
        return counterKind(key) === "time" ? number * 3600 : number * 1000;
    }

    function dialogUnit(key) {
        return counterKind(key) === "time" ? "h" : "m";
    }

    // One decimal below 10, only where it is not zero; used amounts are rounded down,
    // so a part never reads full before it is due.
    function formatAmount(value, unit, locale, roundDown) {
        if (!isNumber(value)) {
            return "-";
        }
        var digits = Math.abs(value) < 10 ? 1 : 0;
        var factor = Math.pow(10, digits);
        var rounded = (roundDown ? Math.floor(value * factor) : Math.round(value * factor)) / factor;
        if (rounded === Math.round(rounded)) {
            digits = 0;
        }
        return numberFormat(locale, digits).format(rounded) + " " + unit;
    }

    // An interval as entered: up to two decimals, trailing zeros dropped.
    function formatInterval(value, unit, locale) {
        if (!isNumber(value)) {
            return "-";
        }
        var rounded = Math.round(value * 100) / 100;
        var digits = 2;
        if (Math.abs(rounded * 10 - Math.round(rounded * 10)) < 1e-9) {
            digits = rounded === Math.round(rounded) ? 0 : 1;
        }
        return numberFormat(locale, digits).format(rounded) + " " + unit;
    }

    // "312 h / 500 h", "2.5 d / 180 d"; an unknown counter reads "- / 500 h".
    function partText(kind, part, locale) {
        var used;
        var interval;
        var unit;
        if (kind === "days") {
            used = isNumber(part.used) ? part.used / 86400 : null;
            interval = part.interval;
            unit = "d";
        } else if (kind === "time") {
            used = isNumber(part.used) ? part.used / 3600 : null;
            interval = part.interval / 3600;
            unit = "h";
        } else {
            used = isNumber(part.used) ? part.used / 1000 : null;
            interval = part.interval / 1000;
            unit = "m";
        }
        return formatAmount(used, unit, locale, true) + " / " + formatInterval(interval, unit, locale);
    }

    function progressPercent(progress) {
        if (!isNumber(progress)) {
            return 0;
        }
        return Math.max(0, Math.min(100, Math.round(progress * 100)));
    }

    function worstStatus(tasks) {
        var worst = "ok";
        (tasks || []).forEach(function (task) {
            var status = task.state && task.state.status;
            if (STATUS_ORDER[status] > STATUS_ORDER[worst]) {
                worst = status;
            }
        });
        return worst;
    }

    function countStatus(tasks, status) {
        return (tasks || []).filter(function (task) {
            return task.state && task.state.status === status;
        }).length;
    }

    function isCompleted(task) {
        return Boolean(task && task.completed);
    }

    // What a task used between two completions: "312 h Hotend heater · 41 d".
    function usedText(entry, options) {
        var parts = [];
        if (entry.counter && isNumber(entry.counterUsed)) {
            var kind = counterKind(entry.counter);
            var value = kind === "time" ? entry.counterUsed / 3600 : entry.counterUsed / 1000;
            var label = counterLabel(entry.counter, options.labels, toolHeaterCount(options.counters));
            parts.push(formatAmount(value, kind === "time" ? "h" : "m", options.locale, true) + " " + label);
        }
        if (isNumber(entry.secondsUsed)) {
            parts.push(formatAmount(entry.secondsUsed / 86400, "d", options.locale, true));
        }
        return parts.length ? parts.join(" · ") : "-";
    }

    // Key of a task in the history; deleted tasks keep theirs by id.
    function historyKey(entry) {
        return entry.taskId !== null && entry.taskId !== undefined ? "id:" + entry.taskId : "name:" + entry.taskName;
    }

    // History rows (entries newest first), optionally only those of one task (a historyKey).
    // The newest entry of a completed one-time task can repeat it; options.tasks are the tasks.
    function historyRows(entries, options, filter) {
        var completed = {};
        (options.tasks || []).forEach(function (task) {
            if (isCompleted(task)) {
                completed[task.id] = true;
            }
        });
        var offered = {};
        return (entries || [])
            .map(function (entry) {
                var canRepeat = false;
                if (entry.recurring === false && completed[entry.taskId] && !offered[entry.taskId]) {
                    offered[entry.taskId] = true;
                    canRepeat = true;
                }
                return {
                    key: historyKey(entry),
                    taskId: entry.taskId,
                    doneAt: entry.doneAt,
                    taskName: entry.taskName,
                    used: usedText(entry, options),
                    note: entry.note || "",
                    recurring: entry.recurring !== false,
                    canRepeat: canRepeat
                };
            })
            .filter(function (row) {
                return !filter || row.key === filter;
            });
    }

    // One filter option per task in the history, by name; the newest name wins.
    function historyFilterOptions(entries) {
        var seen = {};
        var options = [];
        (entries || []).forEach(function (entry) {
            var key = historyKey(entry);
            if (!seen[key]) {
                seen[key] = true;
                options.push({value: key, text: entry.taskName});
            }
        });
        return options.sort(function (a, b) {
            return a.text.localeCompare(b.text);
        });
    }

    // The rows of the task table: one progress bar per trigger, the further one first.
    // Completed one-time tasks are left out.
    function taskRows(tasks, options) {
        var labels = options.labels;
        var tools = toolHeaterCount(options.counters);
        return (tasks || []).filter(function (task) {
            return !isCompleted(task);
        }).map(function (task) {
            var state = task.state || {};
            var parts = [];
            if (state.counter) {
                parts.push({
                    label: counterLabel(task.counter, labels, tools),
                    text: partText(counterKind(task.counter), state.counter, options.locale),
                    percent: progressPercent(state.counter.progress),
                    progress: isNumber(state.counter.progress) ? state.counter.progress : -1,
                    status: state.counter.status || "ok"
                });
            }
            if (state.days) {
                parts.push({
                    label: labels.days,
                    text: partText("days", state.days, options.locale),
                    percent: progressPercent(state.days.progress),
                    progress: isNumber(state.days.progress) ? state.days.progress : -1,
                    status: state.days.status || "ok"
                });
            }
            parts.sort(function (a, b) {
                return b.progress - a.progress;
            });
            return {
                id: task.id,
                name: task.name,
                notes: task.notes || "",
                recurring: task.recurring !== false,
                status: state.status || "ok",
                parts: parts,
                task: task
            };
        });
    }

    // Value of an <input type="date"> for the local day of a Date.
    function dateInputValue(date) {
        return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
    }

    // Unix timestamp of the local start of an <input type="date"> day.
    // Empty or today gives null, so the server takes the current time.
    function dateInputToTimestamp(value, now) {
        var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || "").trim());
        if (!match) {
            return null;
        }
        if (value.trim() === dateInputValue(now)) {
            return null;
        }
        var date = new Date(parseInt(match[1], 10), parseInt(match[2], 10) - 1, parseInt(match[3], 10));
        return date.getTime() / 1000;
    }

    var api = {
        dateInputValue: dateInputValue,
        dateInputToTimestamp: dateInputToTimestamp,
        formatDistance: formatDistance,
        formatPrintTime: formatPrintTime,
        extruderLabels: extruderLabels,
        counterRows: counterRows,
        counterKind: counterKind,
        counterLabel: counterLabel,
        toolHeaterCount: toolHeaterCount,
        toDialogUnits: toDialogUnits,
        fromDialogUnits: fromDialogUnits,
        dialogUnit: dialogUnit,
        partText: partText,
        progressPercent: progressPercent,
        worstStatus: worstStatus,
        countStatus: countStatus,
        taskRows: taskRows,
        usedText: usedText,
        historyKey: historyKey,
        historyRows: historyRows,
        historyFilterOptions: historyFilterOptions
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusFormat = api;
    }
})(typeof window !== "undefined" ? window : null);
