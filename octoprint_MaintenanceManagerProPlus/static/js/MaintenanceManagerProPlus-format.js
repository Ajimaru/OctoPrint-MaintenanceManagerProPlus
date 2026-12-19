/**
 * Display formatting for MaintenanceManagerProPlus, shared by navbar, tab and popup.
 * Pure functions, so they also run under Node for the tests; exported as
 * `MaintenanceManagerProPlusFormat` in the browser and as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var formats = {};

    // OctoPrint locales use "_" ("zh_TW"), Intl expects "-".
    /**
     * Return a cached number format with a fixed number of decimals.
     *
     * @param {string} [locale] - Locale tag; underscores are allowed.
     * @param {number} digits - Number of decimals.
     * @returns {Intl.NumberFormat} The format.
     */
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

    // Two significant digits, for small amounts per day.
    /**
     * Return a cached number format with at most two significant digits.
     *
     * @param {string} [locale] - Locale tag; underscores are allowed.
     * @returns {Intl.NumberFormat} The format.
     */
    function significantFormat(locale) {
        var tag = locale ? String(locale).replace(/_/g, "-") : undefined;
        var key = tag + "|sig";
        if (!formats[key]) {
            var options = {maximumSignificantDigits: 2};
            try {
                formats[key] = new Intl.NumberFormat(tag, options);
            } catch (e) {
                formats[key] = new Intl.NumberFormat(undefined, options);
            }
        }
        return formats[key];
    }

    /**
     * Check for a finite number.
     *
     * @param {*} value - Value to check.
     * @returns {boolean} True for a finite number.
     */
    function isNumber(value) {
        return typeof value === "number" && isFinite(value);
    }

    // Display units the user can pick: factor from the raw value (mm or s) and decimals.
    var UNITS = {
        mm: {factor: 1, digits: 0},
        cm: {factor: 10, digits: 1},
        m: {factor: 1000, digits: 3},
        km: {factor: 1000000, digits: 3},
        min: {factor: 60, digits: 0},
        h: {factor: 3600, digits: 1},
        d: {factor: 86400, digits: 2}
    };
    var MEASURE_UNITS = {
        distance: ["mm", "cm", "m", "km"],
        extrusion: ["mm", "cm", "m", "km"],
        time: ["min", "h", "d"]
    };

    /**
     * The unit picked for a measure in options.units ({distance, extrusion, time}),
     * null where the unit is chosen automatically.
     */
    function fixedUnit(measure, units) {
        var unit = units ? units[measure] : null;
        var allowed = MEASURE_UNITS[measure] || [];
        return allowed.indexOf(unit) !== -1 ? unit : null;
    }

    /** A value in a picked unit: "1,234.5 h", "12.345 km". */
    function formatFixed(value, unit, locale) {
        if (!isNumber(value)) {
            return "-";
        }
        var spec = UNITS[unit];
        return numberFormat(locale, spec.digits).format(value / spec.factor) + " " + unit;
    }

    /**
     * Pad a number below ten with a leading zero.
     *
     * @param {number} value - Number to pad.
     * @returns {string} Two-digit number.
     */
    function pad(value) {
        return (value < 10 ? "0" : "") + value;
    }

    /**
     * Whole millimetres below 1 m, then metres or kilometres with three decimals.
     * The unit is picked on the rounded value, so 999.6 mm reads 1.000 m.
     */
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

    /**
     * "dhms": 1d 04h 05m 09s, units after the first one zero-padded.
     * "hms": 28:05:09, the hours keep counting past a day.
     */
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

    /** The two leading units of formatPrintTime's "dhms": 12d 08h, 4h 05m, 5m 09s. */
    function formatShortTime(seconds) {
        if (!isNumber(seconds) || seconds < 0) {
            return "-";
        }
        var total = Math.floor(seconds);
        var d = Math.floor(total / 86400);
        var h = Math.floor(total / 3600) % 24;
        var m = Math.floor(total / 60) % 60;
        if (d > 0) {
            return d + "d " + pad(h) + "h";
        }
        if (h > 0) {
            return h + "h " + pad(m) + "m";
        }
        if (m > 0) {
            return m + "m " + pad(total % 60) + "s";
        }
        return total + "s";
    }

    // Number of an OctoPrint tool heater ("tool2" -> 2), null for other names.
    /**
     * Return the index of a `toolN` heater name.
     *
     * @param {string} name - Heater name.
     * @returns {?number} Tool index, or null for other heaters.
     */
    function toolIndex(name) {
        var match = /^tool(\d+)$/.exec(name);
        return match ? parseInt(match[1], 10) : null;
    }

    /**
     * Check whether a heater name is in a heater map.
     *
     * @param {Object} heaters - Heaters by name.
     * @param {string} name - Heater name.
     * @returns {boolean} True if the heater exists.
     */
    function hasHeater(heaters, name) {
        return Object.prototype.hasOwnProperty.call(heaters, name);
    }

    var FAN_PREFIX = "fan:";
    var MOTOR_PREFIX = "motor:";
    var FILTER_PREFIX = "filter:";
    var EXTRUSION_PREFIX = "extrusion:";
    var TOOL_CHANGES_PREFIX = "toolChanges:";
    var FILAMENT_CHANGES = "filamentChanges";
    var PRINTS = "prints";
    // How long the printer was connected, printing or not.
    var POWER_ON = "powerOnTime";
    // What a tracked part counts, in display order (utils/parts.py METRICS).
    var PART_METRICS = [
        "printTime",
        "prints",
        "heaterTime",
        "extrusion",
        "travel",
        "fanTime",
        "toolChanges",
        "filamentChanges"
    ];
    var PART_STATUS_ORDER = {installed: 0, stock: 1, retired: 2};

    /** Part id and metric of a part counter ("part:3:extrusion"), else null. */
    function parsePartKey(key) {
        var match = /^part:([1-9]\d*):(\w+)$/.exec(String(key));
        if (!match || PART_METRICS.indexOf(match[2]) === -1) {
            return null;
        }
        return {id: parseInt(match[1], 10), metric: match[2]};
    }

    /** Part metrics are times (seconds), distances (millimetres) or counts. */
    function metricKind(metric) {
        if (
            metric === "toolChanges" ||
            metric === "filamentChanges" ||
            metric === PRINTS
        ) {
            return "count";
        }
        if (metric === "extrusion" || metric === "travel") {
            return "distance";
        }
        return "time";
    }

    /** Which display unit setting a part metric follows: extrusion has its own. */
    function metricMeasure(metric) {
        return metric === "extrusion" ? "extrusion" : metricKind(metric);
    }

    // Head number of a per-head key ("extrusion:tool2" -> 2), null for other keys.
    /**
     * Return the tool head index of a per-head counter key.
     *
     * @param {string} key - Counter key.
     * @param {string} prefix - Prefix of the per-head counter.
     * @returns {?number} Head index, or null if the key does not match.
     */
    function headIndex(key, prefix) {
        var text = String(key);
        if (text.indexOf(prefix) !== 0) {
            return null;
        }
        return toolIndex(text.slice(prefix.length));
    }

    /** The tool head of an extrusion counter: "extrusion" is the first one. */
    function extrusionIndex(key) {
        if (key === "extrusion") {
            return 0;
        }
        var index = headIndex(key, EXTRUSION_PREFIX);
        return index ? index : null;
    }

    /**
     * Return the tool head index of a tool changes counter key.
     *
     * @param {string} key - Counter key.
     * @returns {?number} Head index, or null.
     */
    function toolChangesIndex(key) {
        return headIndex(key, TOOL_CHANGES_PREFIX);
    }

    /**
     * Return the extrusion counter key of a tool head.
     *
     * @param {number} index - Head index.
     * @returns {string} Counter key.
     */
    function extrusionKey(index) {
        return index === 0 ? "extrusion" : EXTRUSION_PREFIX + "tool" + index;
    }

    /**
     * Return the tool changes counter key of a tool head.
     *
     * @param {number} index - Head index.
     * @returns {string} Counter key.
     */
    function toolChangesKey(index) {
        return TOOL_CHANGES_PREFIX + "tool" + index;
    }

    // Numbered from 1 when there are several heads or it is not the first one.
    /**
     * Append a 1-based number to a label when there are several heads.
     *
     * @param {string} label - Base label.
     * @param {number} index - Head index.
     * @param {number} count - Number of heads.
     * @returns {string} Label, numbered if needed.
     */
    function numbered(label, index, count) {
        return count > 1 || index > 0 ? label + " " + (index + 1) : label;
    }

    // The heads a per-head counter is shown for: those counted (active), else those
    // with a value. Tool changes exist only between several heads.
    /**
     * Return the head indices to show: the active ones, else those with values.
     *
     * @param {Array} values - Per-head values.
     * @param {?Array<string>} active - Active counter keys, or null for all.
     * @param {Function} indexOf - Maps a counter key to a head index or null.
     * @param {number} minimum - Number of heads shown at least.
     * @returns {Array<number>} Head indices.
     */
    function headIndices(values, active, indexOf, minimum) {
        var indices = [];
        if (Array.isArray(active)) {
            active.forEach(function (key) {
                var index = indexOf(key);
                if (index !== null && indices.indexOf(index) === -1) {
                    indices.push(index);
                }
            });
        } else if (Array.isArray(values) && values.length >= minimum) {
            values.forEach(function (_, index) {
                indices.push(index);
            });
        }
        return indices.sort(function (a, b) {
            return a - b;
        });
    }

    /** The number of tools the fans belong to. */
    function fanToolCount(fans) {
        var tools = {};
        (fans || []).forEach(function (fan) {
            if (typeof fan.tool === "number") {
                tools[fan.tool] = true;
            }
        });
        return Object.keys(tools).length;
    }

    /** Names a fan of the printer setup; tool fans are numbered when there are several. */
    function fanLabel(fan, labels, tools) {
        var number = "";
        if (typeof fan.tool === "number" && (tools > 1 || fan.tool > 0)) {
            number = " " + (fan.tool + 1);
        }
        if (fan.role === "part") {
            return labels.partFan + number;
        }
        if (fan.role === "hotend") {
            return labels.hotendFan + number;
        }
        if (fan.role === "aux") {
            return labels.auxFan;
        }
        if (fan.role === "chamber") {
            return labels.chamberFan;
        }
        var serial = /^fan(\d+)$/.exec(String(fan.id));
        return serial ? labels.fan + " " + serial[1] : String(fan.id);
    }

    // The motor ids to show: the counted ones (active) or, without a setup, those the
    // counters know.
    /**
     * Return the motor ids to show: the active ones, else those with travel.
     *
     * @param {Object} counters - Counter values.
     * @param {?Array<string>} active - Active counter keys, or null for all.
     * @returns {Array<string>} Motor ids.
     */
    function motorIds(counters, active) {
        var ids = {};
        if (Array.isArray(active)) {
            active.forEach(function (key) {
                if (String(key).indexOf(MOTOR_PREFIX) === 0) {
                    ids[key.slice(MOTOR_PREFIX.length)] = true;
                }
            });
        } else {
            Object.keys((counters && counters.motorTravel) || {}).forEach(function (id) {
                ids[id] = true;
            });
        }
        return Object.keys(ids).sort();
    }

    /** Names a motor that drives several axes: "Motor A". */
    function motorLabel(id, labels) {
        return labels.motor + " " + String(id).toUpperCase();
    }

    // The fans of the printer setup (labels.fans) in their order, then fans that only
    // the counters know.
    /**
     * Return the labelled fans plus fans that only appear in the counters.
     *
     * @param {Object} counters - Counter values.
     * @param {Object} labels - Labels with a `fans` list.
     * @returns {Array<Object>} Fans with id and label.
     */
    function fanList(counters, labels) {
        var fans = Array.isArray(labels.fans) ? labels.fans.slice() : [];
        var known = {};
        fans.forEach(function (fan) {
            known[fan.id] = true;
        });
        Object.keys((counters && counters.fanTime) || {})
            .sort()
            .forEach(function (id) {
                if (!known[id]) {
                    fans.push({id: id});
                }
            });
        return fans;
    }

    // The air filters (labels.filters) in their order, then filters that only the
    // counters know.
    /**
     * Return the labelled air filters plus filters that only appear in the counters.
     *
     * @param {Object} counters - Counter values.
     * @param {Object} labels - Labels with a `filters` list.
     * @returns {Array<Object>} Air filters.
     */
    function filterList(counters, labels) {
        var filters = Array.isArray(labels.filters) ? labels.filters.slice() : [];
        var known = {};
        filters.forEach(function (entry) {
            known[String(entry.id)] = true;
        });
        Object.keys((counters && counters.filterTime) || {})
            .sort(function (a, b) {
                return Number(a) - Number(b);
            })
            .forEach(function (id) {
                if (!known[id]) {
                    filters.push({id: id});
                }
            });
        return filters;
    }

    /** Names an air filter: its name and, if given, its place. */
    function filterLabel(entry, labels) {
        if (!entry || !entry.name) {
            return labels.removedFilter || labels.airFilter || "";
        }
        return entry.place ? entry.name + " (" + entry.place + ")" : entry.name;
    }

    // The counters to show, times first, then distances and counts, the prints last;
    // each with its key
    // and how to read its value. active lists the counted keys (printer setup): only
    // those show, heaters included before they are reported. Without it heaters appear
    // once the printer has reported them. Hotends and extruders are numbered from 1
    // unless the first one is the only one. Fans (labels.fans), motors and the tool
    // and filament changes are only listed with withFans (the counter table); air
    // filters everywhere.
    /**
     * Build the specs of all counters to show: key, label, kind and value getter.
     *
     * @param {Object} counters - Counter values.
     * @param {Object} labels - Translated labels.
     * @param {?Array<string>} active - Active counter keys, or null for all.
     * @param {boolean} withFans - Whether to include the fans.
     * @returns {Array<Object>} Counter specs.
     */
    function counterSpecs(counters, labels, active, withFans) {
        var heaters = {};
        Object.keys(counters.heaterTime || {}).forEach(function (name) {
            heaters[name] = true;
        });
        /**
         * Count every counter while no active list is given.
         *
         * @returns {boolean} Always true.
         */
        var counted = function () {
            return true;
        };
        if (Array.isArray(active)) {
            /**
             * Check whether a counter is in the active list.
             *
             * @param {string} key - Counter key.
             * @returns {boolean} True if the counter is active.
             */
            counted = function (key) {
                return active.indexOf(key) !== -1;
            };
            active.forEach(function (key) {
                if (String(key).indexOf("heater:") === 0) {
                    heaters[key.slice("heater:".length)] = true;
                }
            });
        }
        /**
         * Return a getter for the on-time of a heater.
         *
         * @param {string} name - Heater name.
         * @returns {Function} Getter that takes the counter values.
         */
        var heater = function (name) {
            return function (values) {
                return (values.heaterTime || {})[name];
            };
        };
        /**
         * Return a getter for a counter field.
         *
         * @param {string} name - Field name.
         * @returns {Function} Getter that takes the counter values.
         */
        var field = function (name) {
            return function (values) {
                return values[name];
            };
        };

        var specs = [
            {
                key: "printTime",
                label: labels.printTime,
                kind: "time",
                value: field("printTime")
            }
        ];
        if (Array.isArray(active) || counters[POWER_ON] !== undefined) {
            specs.push({
                key: POWER_ON,
                label: labels.powerOnTime,
                kind: "time",
                value: function (values) {
                    return values[POWER_ON] || 0;
                }
            });
        }
        if (hasHeater(heaters, "bed")) {
            specs.push({
                key: "heater:bed",
                label: labels.bedHeater,
                kind: "time",
                value: heater("bed")
            });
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
            specs.push({
                key: "heater:tool" + index,
                label: label,
                kind: "time",
                value: heater("tool" + index)
            });
        });
        if (hasHeater(heaters, "chamber")) {
            specs.push({
                key: "heater:chamber",
                label: labels.chamberHeater,
                kind: "time",
                value: heater("chamber")
            });
        }
        if (withFans) {
            var fans = fanList(counters, labels);
            var fanTools = fanToolCount(fans);
            fans.forEach(function (fan) {
                specs.push({
                    key: FAN_PREFIX + fan.id,
                    label: fanLabel(fan, labels, fanTools),
                    kind: "time",
                    value: function (values) {
                        return (values.fanTime || {})[fan.id];
                    }
                });
            });
        }
        filterList(counters, labels).forEach(function (entry) {
            var id = String(entry.id);
            specs.push({
                key: FILTER_PREFIX + id,
                label: filterLabel(entry, labels),
                kind: "time",
                filter: entry,
                value: function (values) {
                    return (values.filterTime || {})[id];
                }
            });
        });

        specs.push({
            key: "axisX",
            label: labels.axisX,
            kind: "distance",
            value: field("axisX")
        });
        specs.push({
            key: "axisY",
            label: labels.axisY,
            kind: "distance",
            value: field("axisY")
        });
        specs.push({
            key: "axisZ",
            label: labels.axisZ,
            kind: "distance",
            value: field("axisZ")
        });
        if (withFans) {
            motorIds(counters, active).forEach(function (id) {
                specs.push({
                    key: MOTOR_PREFIX + id,
                    label: motorLabel(id, labels),
                    kind: "distance",
                    value: function (values) {
                        return (values.motorTravel || {})[id] || 0;
                    }
                });
            });
        }
        var heads = headIndices(counters.extrusion, active, extrusionIndex, 1);
        if (!heads.length) {
            heads = [0];
        }
        var headCount = Math.max(heads.length, heads[heads.length - 1] + 1);
        heads.forEach(function (index) {
            specs.push({
                key: extrusionKey(index),
                label: numbered(labels.extruder, index, headCount),
                kind: "distance",
                measure: "extrusion",
                value: function (values) {
                    return (values.extrusion || [])[index] || 0;
                }
            });
        });
        if (withFans) {
            var changes = headIndices(counters.toolChanges, active, toolChangesIndex, 2);
            changes.forEach(function (index) {
                specs.push({
                    key: toolChangesKey(index),
                    label: numbered(labels.toolChanges, index, changes.length),
                    kind: "count",
                    value: function (values) {
                        return (values.toolChanges || [])[index] || 0;
                    }
                });
            });
            if (Array.isArray(active) || counters.filamentChanges) {
                specs.push({
                    key: FILAMENT_CHANGES,
                    label: labels.filamentChanges,
                    kind: "count",
                    value: field(FILAMENT_CHANGES)
                });
            }
        }
        if (Array.isArray(active) || counters.prints !== undefined) {
            specs.push({
                key: PRINTS,
                label: labels.prints,
                kind: "count",
                value: function (values) {
                    return values.prints || 0;
                }
            });
        }
        return specs.filter(function (spec) {
            return counted(spec.key);
        });
    }

    /**
     * Format a count without decimals.
     *
     * @param {number} value - Count; rounded down.
     * @param {string} [locale] - Locale tag.
     * @returns {string} Formatted count.
     */
    function formatCount(value, locale) {
        return numberFormat(locale, 0).format(Math.floor(value));
    }

    // options.units holds the picked units; an automatic time is "dhms" or "hms".
    /**
     * Format a counter value according to its spec kind (count, time, length, ...).
     *
     * @param {Object} spec - Counter spec.
     * @param {number} value - Counter value.
     * @param {Object} options - Formatting options such as `locale` and units.
     * @returns {string} Formatted value.
     */
    function specText(spec, value, options) {
        if (spec.kind === "count") {
            return formatCount(value, options.locale);
        }
        var units = options.units || {};
        var unit = fixedUnit(spec.measure || spec.kind, units);
        if (unit) {
            return formatFixed(value, unit, options.locale);
        }
        if (spec.kind === "time") {
            return formatPrintTime(value, units.time);
        }
        return formatDistance(value, options.locale);
    }

    // What a table row knows of its air filter: id, whether it is switched by hand
    // (true or false, null for other sources) and whether it runs. Every row has the
    // fields, as the bindings read them all.
    /**
     * Return the air filter fields of a counter spec for the UI.
     *
     * @param {Object} spec - Counter spec.
     * @returns {Object} `filterId`, `manual` and `running`.
     */
    function filterFields(spec) {
        var entry = spec.filter;
        return {
            filterId: entry ? String(entry.id) : null,
            manual: entry && typeof entry.manual === "boolean" ? entry.manual : null,
            running: Boolean(entry && entry.running)
        };
    }

    /** The rows shown in navbar and popup: the lifetime counters. */
    function counterRows(counters, options) {
        if (!counters) {
            return [];
        }
        return counterSpecs(counters, options.labels, options.active).map(
            function (spec) {
                var value = spec.value(counters);
                return {
                    label: spec.label,
                    text: specText(spec, isNumber(value) ? value : 0, options)
                };
            }
        );
    }

    // The order of the columns after the lifetime counters.
    var TRIP_COLUMNS = ["job", "a", "b"];

    /**
     * The rows of the counter table: lifetime, job, trip A and trip B per counter.
     * The rows follow the lifetime counters; a counter a job or trip lacks (a heater
     * reported later) shows 0, and "-" stands for no job yet. Only here fans show.
     */
    function counterTable(counters, trips, options) {
        if (!counters) {
            return [];
        }
        trips = trips || {};
        var sets = [counters].concat(
            TRIP_COLUMNS.map(function (key) {
                return trips[key] ? trips[key].counters : null;
            })
        );
        return counterSpecs(counters, options.labels, options.active, true).map(
            function (spec) {
                var row = filterFields(spec);
                row.label = spec.label;
                row.cells = sets.map(function (values) {
                    if (!values) {
                        return "-";
                    }
                    var value = spec.value(values);
                    return specText(spec, isNumber(value) ? value : 0, options);
                });
                return row;
            }
        );
    }

    /**
     * The heads of the counter table: lifetime, job, trip A and trip B, each with its
     * title, since when (the date, the full time as tooltip) and whether it can be reset.
     * Every column has every field, as the bindings read them all. options holds the
     * texts, sprintf and the date formatters (Unix timestamp -> text).
     */
    function counterColumns(counters, trips, options) {
        var texts = options.texts;
        // text names the date with %(date)s; without a timestamp it stands alone or is "".
        /**
         * Build a column of the counter table header.
         *
         * @param {string} key - Counter key.
         * @param {string} title - Column title.
         * @param {string} text - Detail text; may contain a `%(date)s` placeholder.
         * @param {?number} timestamp - Date shown in the detail, if any.
         * @param {boolean} resettable - Whether the counter can be reset.
         * @returns {Object} Column data.
         */
        var column = function (key, title, text, timestamp, resettable) {
            return {
                key: key,
                title: title,
                detail: timestamp
                    ? options.sprintf(text, {date: options.dateText(timestamp)})
                    : text,
                detailTitle: timestamp ? options.dateTitle(timestamp) : "",
                resettable: resettable,
                resetTitle: resettable ? options.sprintf(texts.reset, {name: title}) : ""
            };
        };
        trips = trips || {};
        var job = trips.job;
        var started = counters ? counters.trackingStarted : null;
        var columns = [
            column("lifetime", texts.lifetime, started ? texts.since : "", started, false)
        ];
        if (!job) {
            columns.push(column("job", texts.lastJob, texts.noJob, null, false));
        } else if (job.running) {
            columns.push(
                column("job", texts.currentJob, texts.since, job.startedAt, false)
            );
        } else {
            columns.push(
                column(
                    "job",
                    texts.lastJob,
                    texts.ended,
                    job.endedAt || job.startedAt,
                    false
                )
            );
        }
        [
            ["a", texts.tripA],
            ["b", texts.tripB]
        ].forEach(function (trip) {
            var state = trips[trip[0]];
            columns.push(
                column(
                    trip[0],
                    trip[1],
                    state ? texts.since : "",
                    state ? state.startedAt : null,
                    true
                )
            );
        });
        return columns;
    }

    // ~~ maintenance tasks

    var HEATER_PREFIX = "heater:";
    var STATUS_ORDER = {ok: 0, soon: 1, due: 2};

    /** Trigger counters are times (seconds), distances (millimetres) or counts. */
    function counterKind(key) {
        var part = parsePartKey(key);
        if (part) {
            return metricKind(part.metric);
        }
        if (
            key === "printTime" ||
            key === POWER_ON ||
            String(key).indexOf(HEATER_PREFIX) === 0 ||
            String(key).indexOf(FAN_PREFIX) === 0 ||
            String(key).indexOf(FILTER_PREFIX) === 0
        ) {
            return "time";
        }
        if (
            key === FILAMENT_CHANGES ||
            key === PRINTS ||
            toolChangesIndex(key) !== null
        ) {
            return "count";
        }
        return "distance";
    }

    /** Which display unit setting a counter follows: extrusion has its own. */
    function counterMeasure(key) {
        var part = parsePartKey(key);
        if (part) {
            return metricMeasure(part.metric);
        }
        var kind = counterKind(key);
        return kind === "distance" && extrusionIndex(key) !== null ? "extrusion" : kind;
    }

    // Tasks show the picked unit, else times in hours and distances in metres; counts
    // as they are.
    var TASK_UNITS = {time: "h", distance: "m", extrusion: "m"};

    /**
     * Return the display factor and unit of a measure.
     *
     * @param {string} measure - Measure such as time or length.
     * @param {Object} units - Unit preferences.
     * @returns {{factor: number, unit: string}} Factor and unit.
     */
    function measureUnit(measure, units) {
        if (!Object.prototype.hasOwnProperty.call(TASK_UNITS, measure)) {
            return {factor: 1, unit: "×"};
        }
        var unit = fixedUnit(measure, units) || TASK_UNITS[measure];
        return {factor: UNITS[unit].factor, unit: unit};
    }

    /**
     * The counter a new task starts with: the power-on time, which stands still while
     * the printer is off. None when it is not counted.
     */
    function defaultTaskCounter(available) {
        return (available || []).indexOf(POWER_ON) !== -1 ? POWER_ON : "";
    }

    /**
     * Return the display factor and unit of a counter used by a task.
     *
     * @param {string} key - Counter key.
     * @param {Object} units - Unit preferences.
     * @returns {{factor: number, unit: string}} Factor and unit.
     */
    function taskUnit(key, units) {
        return measureUnit(counterMeasure(key), units);
    }

    /**
     * Names a trigger counter like the counter rows; tools counts the tool heaters,
     * labels.fans lists the fans of the printer setup, labels.filters the air filters.
     */
    function counterLabel(key, labels, tools) {
        var fixed = {
            printTime: labels.printTime,
            powerOnTime: labels.powerOnTime,
            prints: labels.prints,
            axisX: labels.axisX,
            axisY: labels.axisY,
            axisZ: labels.axisZ,
            filamentChanges: labels.filamentChanges
        };
        if (Object.prototype.hasOwnProperty.call(fixed, key)) {
            return fixed[key];
        }
        var part = parsePartKey(key);
        if (part) {
            var known = (Array.isArray(labels.parts) ? labels.parts : []).filter(
                function (entry) {
                    return entry.id === part.id;
                }
            )[0];
            return (
                partTitle(known || {id: part.id, name: labels.removedPart || ""}) +
                ": " +
                metricLabel(part.metric, labels)
            );
        }
        var head = extrusionIndex(key);
        if (head !== null) {
            return numbered(labels.extruder, head, tools);
        }
        head = toolChangesIndex(key);
        if (head !== null) {
            return numbered(labels.toolChanges, head, tools);
        }
        if (String(key).indexOf(MOTOR_PREFIX) === 0) {
            return motorLabel(key.slice(MOTOR_PREFIX.length), labels);
        }
        if (String(key).indexOf(FAN_PREFIX) === 0) {
            var id = key.slice(FAN_PREFIX.length);
            var fans = Array.isArray(labels.fans) ? labels.fans : [];
            var fan = fans.filter(function (entry) {
                return entry.id === id;
            })[0];
            return fanLabel(fan || {id: id}, labels, fanToolCount(fans));
        }
        if (String(key).indexOf(FILTER_PREFIX) === 0) {
            var filterId = key.slice(FILTER_PREFIX.length);
            var filters = Array.isArray(labels.filters) ? labels.filters : [];
            return filterLabel(
                filters.filter(function (entry) {
                    return String(entry.id) === filterId;
                })[0],
                labels
            );
        }
        var heater =
            String(key).indexOf(HEATER_PREFIX) === 0
                ? key.slice(HEATER_PREFIX.length)
                : null;
        if (heater === "bed") {
            return labels.bedHeater;
        }
        if (heater === "chamber") {
            return labels.chamberHeater;
        }
        var index = heater === null ? null : toolIndex(heater);
        if (index !== null) {
            return (
                labels.hotendHeater + (tools > 1 || index > 0 ? " " + (index + 1) : "")
            );
        }
        return String(key);
    }

    /**
     * Counts the tool heads among counter keys: their heaters, extruders and changes.
     *
     * @param {string[]} keys - Counter keys.
     * @returns {number} Number of tool heads.
     */
    function toolHeaterCount(keys) {
        var heads = {};
        (keys || []).forEach(function (key) {
            var index = headIndex(key, HEATER_PREFIX);
            if (index === null) {
                index = extrusionIndex(key);
            }
            if (index === null) {
                index = toolChangesIndex(key);
            }
            if (index !== null) {
                heads[index] = true;
            }
        });
        return Object.keys(heads).length;
    }

    /**
     * Intervals are entered in the picked units (options.units), else in hours and
     * metres; counts as they are.
     */
    function toDialogUnits(key, value, units) {
        if (!isNumber(value)) {
            return null;
        }
        return value / taskUnit(key, units).factor;
    }

    /**
     * Converts a dialog value (comma allowed) back to seconds, millimetres or the count.
     *
     * @param {string} key - Counter key.
     * @param {(string|number)} value - Value as entered.
     * @param {Object} [units] - Picked display units.
     * @returns {?number} Value in the counter's unit, null when not a number.
     */
    function fromDialogUnits(key, value, units) {
        var number =
            typeof value === "string" ? parseFloat(value.replace(",", ".")) : value;
        if (!isNumber(number)) {
            return null;
        }
        return number * taskUnit(key, units).factor;
    }

    /**
     * Unit shown in the task dialog for a counter.
     *
     * @param {string} key - Counter key.
     * @param {Object} [units] - Picked display units.
     * @returns {string} The picked unit, else `h` for times, `m` for distances, `×` for counts.
     */
    function dialogUnit(key, units) {
        return taskUnit(key, units).unit;
    }

    // One decimal below 10, only where it is not zero; used amounts are rounded down,
    // so a part never reads full before it is due.
    /**
     * Format an amount with a unit: one decimal below 10, else none.
     *
     * @param {number} value - Amount.
     * @param {string} unit - Unit suffix.
     * @param {string} [locale] - Locale tag.
     * @param {boolean} roundDown - Round down instead of to the nearest value.
     * @returns {string} Formatted amount, or "-" if it is not a number.
     */
    function formatAmount(value, unit, locale, roundDown) {
        if (!isNumber(value)) {
            return "-";
        }
        var digits = Math.abs(value) < 10 ? 1 : 0;
        var factor = Math.pow(10, digits);
        var rounded =
            (roundDown ? Math.floor(value * factor) : Math.round(value * factor)) /
            factor;
        if (rounded === Math.round(rounded)) {
            digits = 0;
        }
        return numberFormat(locale, digits).format(rounded) + " " + unit;
    }

    // An interval as entered: up to two decimals, trailing zeros dropped.
    /**
     * Format an interval as entered: up to two decimals, trailing zeros dropped.
     *
     * @param {number} value - Interval.
     * @param {string} unit - Unit suffix.
     * @param {string} [locale] - Locale tag.
     * @returns {string} Formatted interval, or "-" if it is not a number.
     */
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

    /**
     * "312 h / 500 h", "2.5 d / 180 d"; an unknown counter reads "- / 500 h". measure
     * is "days" or what counterMeasure gives; units holds the picked display units.
     */
    function partText(measure, part, locale, units) {
        var used;
        var interval;
        var unit;
        if (measure === "days") {
            used = isNumber(part.used) ? part.used / 86400 : null;
            interval = part.interval;
            unit = "d";
        } else {
            var picked = measureUnit(measure, units);
            used = isNumber(part.used) ? part.used / picked.factor : null;
            interval = part.interval / picked.factor;
            unit = picked.unit;
        }
        return (
            formatAmount(used, unit, locale, true) +
            " / " +
            formatInterval(interval, unit, locale)
        );
    }

    /**
     * Progress as a whole percentage for a progress bar, clamped to 0–100.
     *
     * @param {?number} progress - Share of the interval used.
     * @returns {number} Percentage.
     */
    function progressPercent(progress) {
        if (!isNumber(progress)) {
            return 0;
        }
        return Math.max(0, Math.min(100, Math.round(progress * 100)));
    }

    /**
     * The most urgent status among tasks.
     *
     * @param {Object[]} tasks - Tasks with their state.
     * @returns {string} `ok`, `soon` or `due`.
     */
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

    /**
     * Counts the tasks with a given status.
     *
     * @param {Object[]} tasks - Tasks with their state.
     * @param {string} status - `ok`, `soon` or `due`.
     * @returns {number} Number of tasks.
     */
    function countStatus(tasks, status) {
        return (tasks || []).filter(function (task) {
            return task.state && task.state.status === status;
        }).length;
    }

    /**
     * Check whether a task is completed.
     *
     * @param {Object} task - Task.
     * @returns {boolean} True if completed.
     */
    function isCompleted(task) {
        return Boolean(task && task.completed);
    }

    // ~~ alerts

    /**
     * Return the alert status of a task.
     *
     * @param {Object} task - Task.
     * @returns {?string} "soon" or "due", or null if the task does not alert.
     */
    function alertStatus(task) {
        var status = task && task.state && task.state.status;
        if (!task || isCompleted(task) || task.alerts === false) {
            return null;
        }
        return status === "soon" || status === "due" ? status : null;
    }

    /**
     * Compare two items by name, for sorting.
     *
     * @param {Object} a - First item.
     * @param {Object} b - Second item.
     * @returns {number} Sort order.
     */
    function byName(a, b) {
        return String(a.name).localeCompare(String(b.name));
    }

    /**
     * Tasks this browser has not been told about: alerted after lastSeen (a Unix
     * timestamp). Without lastSeen, on a browser's first visit, every task that is due
     * soon or due counts.
     */
    function pendingAlerts(tasks, lastSeen) {
        return (tasks || [])
            .filter(function (task) {
                if (!alertStatus(task)) {
                    return false;
                }
                if (!isNumber(lastSeen)) {
                    return true;
                }
                return isNumber(task.alertedAt) && task.alertedAt > lastSeen;
            })
            .map(function (task) {
                return {
                    id: task.id,
                    name: task.name,
                    status: alertStatus(task),
                    alertedAt: task.alertedAt
                };
            });
    }

    /** Adds new alerts to the shown ones; a task that climbs again replaces its entry. */
    function mergeAlerts(shown, incoming) {
        var merged = {};
        (shown || []).concat(incoming || []).forEach(function (entry) {
            merged[entry.id] = entry;
        });
        return Object.keys(merged)
            .map(function (id) {
                return merged[id];
            })
            .sort(byName);
    }

    /** Keeps the shown alerts whose task is still due soon or due, with its current state. */
    function currentAlerts(shown, tasks) {
        var byId = {};
        (tasks || []).forEach(function (task) {
            byId[task.id] = task;
        });
        return (shown || [])
            .filter(function (entry) {
                return alertStatus(byId[entry.id]) !== null;
            })
            .map(function (entry) {
                var task = byId[entry.id];
                return {
                    id: entry.id,
                    name: task.name,
                    status: alertStatus(task),
                    alertedAt: entry.alertedAt
                };
            });
    }

    /** What the notice shows: due tasks first; seen is what the browser keeps once it is closed. */
    function alertSummary(entries) {
        var due = [];
        var soon = [];
        var seen = 0;
        (entries || []).forEach(function (entry) {
            (entry.status === "due" ? due : soon).push(entry);
            if (isNumber(entry.alertedAt) && entry.alertedAt > seen) {
                seen = entry.alertedAt;
            }
        });
        return {
            type: due.length ? "error" : "notice",
            due: due.sort(byName),
            soon: soon.sort(byName),
            seen: seen
        };
    }

    /** Open tasks with alerts on that are due now, for the print start warning. */
    function dueForPrintStart(tasks) {
        return (tasks || [])
            .filter(function (task) {
                return alertStatus(task) === "due";
            })
            .sort(byName);
    }

    /** What a task used between two completions: "312 h Hotend heater · 41 d". */
    function usedText(entry, options) {
        var parts = [];
        if (entry.counter && isNumber(entry.counterUsed)) {
            var units = taskUnit(entry.counter, options.units);
            var label = counterLabel(
                entry.counter,
                options.labels,
                toolHeaterCount(options.counters)
            );
            parts.push(
                formatAmount(
                    entry.counterUsed / units.factor,
                    units.unit,
                    options.locale,
                    true
                ) +
                    " " +
                    label
            );
        }
        if (isNumber(entry.secondsUsed)) {
            parts.push(
                formatAmount(entry.secondsUsed / 86400, "d", options.locale, true)
            );
        }
        return parts.length ? parts.join(" · ") : "-";
    }

    /** A part quantity as typed: up to three decimals, no trailing zeros. */
    function formatQuantity(quantity, locale) {
        var tag = locale ? String(locale).replace(/_/g, "-") : undefined;
        var key = tag + "|qty";
        if (!formats[key]) {
            var options = {maximumFractionDigits: 3};
            try {
                formats[key] = new Intl.NumberFormat(tag, options);
            } catch (e) {
                formats[key] = new Intl.NumberFormat(undefined, options);
            }
        }
        return formats[key].format(isNumber(quantity) ? quantity : 1);
    }

    /** The web address of a part number or link, or null when it is no http(s) link. */
    function partLink(ref) {
        var text = String(ref || "").trim();
        return /^https?:\/\/[^\s]+$/i.test(text) ? text : null;
    }

    /** Parts for display: "2× Nozzle 0.4" with the part number or link beside it. */
    function partItems(parts, locale) {
        return (parts || []).map(function (part) {
            var ref = String(part.ref || "");
            return {
                text: formatQuantity(part.quantity, locale) + "× " + part.name,
                ref: ref,
                link: partLink(ref)
            };
        });
    }

    /** All parts in one line: "1× Nozzle 0.4, 2× M3 screw"; empty without parts. */
    function partsText(parts, locale) {
        return partItems(parts, locale)
            .map(function (item) {
                return item.text;
            })
            .join(", ");
    }

    /**
     * The parts of a dialog as the server takes them. Rows without name and part
     * number are left out, as are rows not ticked as used; a quantity that is no
     * number is sent as typed, so the server reports it.
     */
    function cleanParts(rows) {
        var parts = [];
        (rows || []).forEach(function (row) {
            if (row.used === false) {
                return;
            }
            var name = String(row.name || "").trim();
            var ref = String(row.ref || "").trim();
            if (!name && !ref) {
                return;
            }
            var text = String(
                row.quantity === null || row.quantity === undefined ? "" : row.quantity
            )
                .trim()
                .replace(",", ".");
            var quantity = text === "" ? 1 : Number(text);
            parts.push({
                name: name,
                quantity: text !== "" && isFinite(quantity) ? quantity : text || 1,
                ref: ref
            });
        });
        return parts;
    }

    // Every distinct text a field of the parts holds, sorted, for suggestions.
    /**
     * Collect distinct values of a part field from tasks, log entries and parts.
     *
     * @param {string} field - Part field such as name or ref.
     * @param {Array} tasks - Tasks.
     * @param {Array} entries - Log entries.
     * @param {Array} tracked - Tracked parts.
     * @returns {Array<string>} Suggestions.
     */
    function partSuggestions(field, tasks, entries, tracked) {
        var seen = {};
        var values = [];
        /**
         * Add a value once, ignoring case and blanks.
         *
         * @param {*} value - Value to add.
         */
        var add = function (value) {
            var text = String(value || "").trim();
            if (text && !seen[text.toLowerCase()]) {
                seen[text.toLowerCase()] = true;
                values.push(text);
            }
        };
        (tasks || []).concat(entries || []).forEach(function (item) {
            (item.parts || []).forEach(function (part) {
                add(part[field]);
            });
        });
        (tracked || []).forEach(function (part) {
            add(part[field]);
        });
        return values.sort(function (a, b) {
            return a.localeCompare(b);
        });
    }

    /**
     * Every part name of the tasks, the history and the tracked parts, sorted, for
     * name suggestions.
     */
    function partNames(tasks, entries, tracked) {
        return partSuggestions("name", tasks, entries, tracked);
    }

    /** Every part number or link, likewise. */
    function partRefs(tasks, entries, tracked) {
        return partSuggestions("ref", tasks, entries, tracked);
    }

    /** The part number or link that goes with a part name, the latest one first. */
    function refForName(name, tasks, entries, tracked) {
        var wanted = String(name || "")
            .trim()
            .toLowerCase();
        if (!wanted) {
            return "";
        }
        var found = "";
        /**
         * Take the reference of the first part whose name matches.
         *
         * @param {Object} part - Part to check.
         */
        var look = function (part) {
            var ref = String(part.ref || "").trim();
            if (
                !found &&
                ref &&
                String(part.name || "")
                    .trim()
                    .toLowerCase() === wanted
            ) {
                found = ref;
            }
        };
        (tracked || []).slice().reverse().forEach(look);
        (tasks || []).concat(entries || []).forEach(function (item) {
            (item.parts || []).forEach(look);
        });
        return found;
    }

    // ~~ tracked parts

    /** "#3 Nozzle 0.4". */
    function partTitle(part) {
        return ("#" + part.id + " " + String(part.name || "")).trim();
    }

    /** The pieces of a part entry, at least one. */
    function partQuantity(part) {
        var quantity = part ? Number(part.quantity) : 1;
        return quantity > 1 ? Math.floor(quantity) : 1;
    }

    /** Never installed: such parts are alike and can share an entry. */
    function isUnusedPart(part) {
        return part.status !== "installed" && !(part.periods || []).length;
    }

    /** Names a part's kind: equal for the same name and part number, whatever the case. */
    function partKind(part) {
        return JSON.stringify(
            [part.name, part.ref].map(function (text) {
                return String(text || "")
                    .trim()
                    .toLowerCase();
            })
        );
    }

    /** A spare in stock that is like any other of its kind; a build plate never is. */
    function isSpare(part) {
        return (
            part.status === "stock" && isUnusedPart(part) && !(part.bedTypes || []).length
        );
    }

    /** The stock entries with unused spares of a part's kind: {entries, count}. */
    function sparesOf(parts, part) {
        var kind = partKind(part);
        var entries = (parts || []).filter(function (spare) {
            return isSpare(spare) && partKind(spare) === kind;
        });
        return {
            entries: entries,
            count: entries.reduce(function (sum, spare) {
                return sum + partQuantity(spare);
            }, 0)
        };
    }

    /** The installed parts of a part's kind, itself included. */
    function installedOf(parts, part) {
        var kind = partKind(part);
        return (parts || []).filter(function (other) {
            return other.status === "installed" && partKind(other) === kind;
        });
    }

    /** "3 spares in stock" for an installed part, empty without any. */
    function sparesText(parts, part, labels) {
        if (part.status !== "installed" || (part.bedTypes || []).length) {
            return "";
        }
        var count = sparesOf(parts, part).count;
        var texts = (labels && labels.spares) || {};
        if (count === 0) {
            return "";
        }
        return count === 1
            ? texts.one || "1 spare in stock"
            : fill(texts.many || "%(count)s spares in stock", {count: count});
    }

    /** "#3 Nozzle 0.4 (5 in stock)"; the pieces only when there are several. */
    function stockTitle(part, labels) {
        var quantity = partQuantity(part);
        if (quantity === 1) {
            return partTitle(part);
        }
        return (
            partTitle(part) +
            " (" +
            fill((labels && labels.inStock) || "%(count)s in stock", {count: quantity}) +
            ")"
        );
    }

    /**
     * Return the label of a part metric.
     *
     * @param {string} metric - Metric key.
     * @param {Object} labels - Labels with a `metrics` map.
     * @returns {string} Label, or the key if there is none.
     */
    function metricLabel(metric, labels) {
        var metrics = (labels && labels.metrics) || {};
        return metrics[metric] || metric;
    }

    /** How many tool heads the places hold. */
    function placeToolCount(places) {
        return (places || []).filter(function (place) {
            return toolIndex(typeof place === "string" ? place : place.key) !== null;
        }).length;
    }

    /**
     * Names a place like the counters: "Tool head 2", "Bed", "Y axis", "Motor A" or a
     * fan; tools is the number of tool heads.
     */
    function placeLabel(place, labels, tools) {
        var places = labels.places || {};
        if (!place) {
            return "";
        }
        var index = toolIndex(place);
        if (index !== null) {
            return numbered(places.toolHead, index, tools);
        }
        if (Object.prototype.hasOwnProperty.call(places, place)) {
            return places[place];
        }
        if (place === "axisX" || place === "axisY" || place === "axisZ") {
            return labels[place];
        }
        if (
            String(place).indexOf(MOTOR_PREFIX) === 0 ||
            String(place).indexOf(FAN_PREFIX) === 0
        ) {
            return counterLabel(place, labels, tools);
        }
        return String(place);
    }

    /** A metric value in the picked units: "12.4 h", "1.250 m", "3". */
    function metricText(metric, value, options) {
        if (!isNumber(value)) {
            return "-";
        }
        return specText(
            {kind: metricKind(metric), measure: metricMeasure(metric)},
            value,
            options
        );
    }

    /**
     * The rows of the parts table: installed first, then stocked, then retired.
     * live holds totals pushed since the parts were loaded, by part id; filter is
     * a status ("installed", "stock", "retired") or "all". options holds labels,
     * locale, units, tools and dateText (Unix timestamp -> text).
     */
    function partRows(parts, live, options, filter) {
        var labels = options.labels;
        var statuses = labels.statuses || {};
        return (parts || [])
            .filter(function (part) {
                return filter === "all" || part.status === filter;
            })
            .slice()
            .sort(function (a, b) {
                return (
                    (PART_STATUS_ORDER[a.status] || 0) -
                        (PART_STATUS_ORDER[b.status] || 0) || a.id - b.id
                );
            })
            .map(function (part) {
                var totals = (live && live[String(part.id)]) || part.totals || {};
                var installed = part.status === "installed";
                var place = installed ? part.place : part.lastPlace;
                var since = installed ? part.installedAt : null;
                var quantity = partQuantity(part);
                return {
                    group: false,
                    member: false,
                    id: part.id,
                    quantity: quantity,
                    quantityText: quantity > 1 ? quantity + "×" : "",
                    number: "#" + part.id,
                    title: partTitle(part),
                    name: part.name,
                    ref: String(part.ref || ""),
                    link: partLink(part.ref),
                    notes: part.notes || "",
                    plateText: (part.bedTypes || []).join(", "),
                    status: part.status,
                    statusText: statuses[part.status] || part.status,
                    installed: installed,
                    stocked: part.status === "stock",
                    retired: part.status === "retired",
                    placeText: placeLabel(place, labels, options.tools),
                    sinceText: since && options.dateText ? options.dateText(since) : "",
                    historyCount: (part.periods || []).length,
                    purchaseText: purchaseText(part, options),
                    sparesText: sparesText(parts, part, labels),
                    wearText: quantity > 1 ? "" : wearText(part, totals, options),
                    metrics: (part.metrics || []).map(function (metric) {
                        return {
                            metric: metric,
                            label: metricLabel(metric, labels),
                            text: metricText(metric, totals[metric], options)
                        };
                    }),
                    part: part
                };
            });
    }

    /** What unused spares of one kind share, or null for a row that stands alone. */
    function spareKey(row) {
        return isSpare(row.part) ? partKind(row.part) : null;
    }

    /**
     * partRows with several entries of one spare (same name and part number) under a
     * group row {group: true, key, name, ref, quantityText, numbers, open, first};
     * open says by key which groups show their entries.
     */
    function groupPartRows(rows, open) {
        var members = {};
        (rows || []).forEach(function (row) {
            var key = spareKey(row);
            if (key !== null) {
                (members[key] = members[key] || []).push(row);
            }
        });
        var result = [];
        (rows || []).forEach(function (row) {
            var key = spareKey(row);
            var same = key === null ? [row] : members[key];
            if (same.length === 1) {
                result.push(row);
                return;
            }
            if (same[0] !== row) {
                return;
            }
            var isOpen = Boolean(open && open[key]);
            var total = same.reduce(function (sum, entry) {
                return sum + entry.quantity;
            }, 0);
            result.push({
                group: true,
                key: key,
                name: row.name,
                ref: row.ref,
                link: row.link,
                statusText: row.statusText,
                quantity: total,
                quantityText: total + "×",
                numbers: same
                    .map(function (entry) {
                        return entry.number;
                    })
                    .join(", "),
                open: isOpen,
                first: row
            });
            if (isOpen) {
                same.forEach(function (entry) {
                    result.push(Object.assign({}, entry, {member: true}));
                });
            }
        });
        return result;
    }

    /** "Vendor · 12.03.2026 · 24.90 €": what is known of a part's purchase. */
    function purchaseText(part, options) {
        var items = [];
        if (part.vendor) {
            items.push(String(part.vendor));
        }
        if (isNumber(part.purchasedAt) && options.dateText) {
            items.push(options.dateText(part.purchasedAt));
        }
        if (isNumber(part.price)) {
            var price = moneyText(part.price, options.currency, options.locale);
            var texts = (options.labels && options.labels.cost) || {};
            items.push(
                partQuantity(part) > 1
                    ? fill(texts.each || "%(price)s each", {price: price})
                    : price
            );
        }
        return items.join(" · ");
    }

    /** "35 % used · 16.18 € left" for a part with a price and an expected life. */
    function wearText(part, totals, options) {
        var wear = partWear(part, totals);
        if (!wear) {
            return "";
        }
        var texts = (options.labels && options.labels.cost) || {};
        return fill(texts.wear || "%(used)s used · %(left)s left", {
            used: reportPercent(wear.share, options.locale),
            left: moneyText(wear.left, options.currency, options.locale)
        });
    }

    var DAY_SECONDS = 86400;

    /** A metric in the install history: times as formatShortTime unless a unit is picked. */
    function historyText(metric, value, options) {
        var units = options.units || {};
        if (
            isNumber(value) &&
            metricKind(metric) === "time" &&
            !fixedUnit(metricMeasure(metric), units) &&
            units.time !== "hms"
        ) {
            return formatShortTime(value);
        }
        return metricText(metric, value, options);
    }

    /** "→ stock, for #7": where an install period ended and which part came instead. */
    function periodOutText(period, labels) {
        var texts = labels.history || {};
        var outs = {stock: texts.toStock, retired: texts.toRetired, moved: texts.moved};
        var parts = [];
        if (period.out && outs[period.out]) {
            parts.push(outs[period.out]);
        }
        if (period.replacedBy !== null && period.replacedBy !== undefined) {
            parts.push(
                fill(texts.forPart || "for %(part)s", {part: "#" + period.replacedBy})
            );
        }
        return parts.join(", ");
    }

    /**
     * The install history of a part: every period, newest first, with what it counted
     * there, and a total row. live holds the part's pushed totals (or nothing); the
     * open period then gets what they add over the closed ones. options as for
     * partRows, plus now (Unix seconds).
     */
    function partHistory(part, live, options) {
        var labels = options.labels;
        var now = isNumber(options.now) ? options.now : Date.now() / 1000;
        var columns = (part.metrics || []).map(function (metric) {
            return {metric: metric, label: metricLabel(metric, labels)};
        });
        var closed = {};
        (part.periods || []).forEach(function (period) {
            if (period.to !== null && period.to !== undefined) {
                Object.keys(period.metrics || {}).forEach(function (metric) {
                    var value = period.metrics[metric];
                    if (isNumber(value)) {
                        closed[metric] = (closed[metric] || 0) + value;
                    }
                });
            }
        });
        var totals = live || part.totals || {};
        var totalDays = 0;
        var rows = (part.periods || []).map(function (period) {
            var open = period.to === null || period.to === undefined;
            var values = period.metrics || {};
            if (open && live) {
                values = {};
                columns.forEach(function (column) {
                    if (isNumber(live[column.metric])) {
                        values[column.metric] = Math.max(
                            live[column.metric] - (closed[column.metric] || 0),
                            0
                        );
                    }
                });
            }
            var days = isNumber(period.from)
                ? Math.max(
                      Math.round(((open ? now : period.to) - period.from) / DAY_SECONDS),
                      0
                  )
                : 0;
            totalDays += days;
            return {
                placeText: placeLabel(period.place, labels, options.tools),
                fromText: options.dateText ? options.dateText(period.from) : "",
                toText: !open && options.dateText ? options.dateText(period.to) : "",
                open: open,
                outText: open ? "" : periodOutText(period, labels),
                daysText: String(days),
                cells: columns.map(function (column) {
                    return {
                        metric: column.metric,
                        text: isNumber(values[column.metric])
                            ? historyText(column.metric, values[column.metric], options)
                            : ""
                    };
                })
            };
        });
        return {
            columns: columns,
            rows: rows.reverse(),
            total: {
                daysText: String(totalDays),
                cells: columns.map(function (column) {
                    return {
                        metric: column.metric,
                        text: historyText(column.metric, totals[column.metric], options)
                    };
                })
            }
        };
    }

    /** "#1 Nozzle 0.4 → #2 Nozzle 0.4" for a part swapped when a task was done. */
    function partSwapText(swap) {
        if (!swap || !swap.out || !swap["in"]) {
            return "";
        }
        return partTitle(swap.out) + " → " + partTitle(swap["in"]);
    }

    /**
     * History rows of log entries (newest first, one page as the server filtered it).
     * options.repeatable maps a completed one-time task's id to its newest entry's
     * id: that entry can repeat the task.
     */
    function historyRows(entries, options) {
        var repeatable = options.repeatable || {};
        return (entries || []).map(function (entry) {
            var newest = repeatable[String(entry.taskId)];
            return {
                id: entry.id,
                taskId: entry.taskId,
                doneAt: entry.doneAt,
                taskName: entry.taskName,
                used: usedText(entry, options),
                note: entry.note || "",
                noteHtml: entry.noteHtml || "",
                partItems: partItems(entry.parts, options.locale),
                swapText: partSwapText(entry.partSwap),
                user: entry.user || "",
                recurring: entry.recurring !== false,
                canRepeat:
                    entry.recurring === false &&
                    newest !== undefined &&
                    newest === entry.id
            };
        });
    }

    /**
     * Label, unit and divisor of each counter key, for the history export: the
     * same names and display units as the task list. Counts have no unit.
     */
    function exportCounters(keys, options) {
        var tools = toolHeaterCount(options.counters);
        var columns = {};
        (keys || []).forEach(function (key) {
            var units = taskUnit(key, options.units);
            columns[key] = {
                label: counterLabel(key, options.labels, tools),
                unit: units.unit === "×" ? "" : units.unit,
                factor: units.factor
            };
        });
        return columns;
    }

    /**
     * The rows of the task table: one progress bar per trigger, the further one first.
     * Completed one-time tasks are left out.
     */
    function taskRows(tasks, options) {
        var labels = options.labels;
        var tools = toolHeaterCount(options.counters);
        return (tasks || [])
            .filter(function (task) {
                return !isCompleted(task);
            })
            .map(function (task) {
                var state = task.state || {};
                var parts = [];
                if (state.counter) {
                    // A counter switched off in the printer setup: no progress, shown grey.
                    var off = Boolean(state.counter.disabled);
                    parts.push({
                        kind: "counter",
                        label: counterLabel(task.counter, labels, tools),
                        text: partText(
                            counterMeasure(task.counter),
                            state.counter,
                            options.locale,
                            options.units
                        ),
                        percent: off ? 100 : progressPercent(state.counter.progress),
                        progress: isNumber(state.counter.progress)
                            ? state.counter.progress
                            : -1,
                        status: off ? "off" : state.counter.status || "ok",
                        off: off
                    });
                }
                if (state.days) {
                    parts.push({
                        kind: "days",
                        label: labels.days,
                        text: partText("days", state.days, options.locale),
                        percent: progressPercent(state.days.progress),
                        progress: isNumber(state.days.progress)
                            ? state.days.progress
                            : -1,
                        status: state.days.status || "ok",
                        off: false
                    });
                }
                parts.sort(function (a, b) {
                    return b.progress - a.progress;
                });
                return {
                    id: task.id,
                    name: task.name,
                    notes: task.notes || "",
                    partsText: partsText(task.parts, options.locale),
                    recurring: task.recurring !== false,
                    status: state.status || "ok",
                    parts: parts,
                    task: task
                };
            });
    }

    /** Value of an <input type="date"> for the local day of a Date. */
    function dateInputValue(date) {
        return (
            date.getFullYear() +
            "-" +
            pad(date.getMonth() + 1) +
            "-" +
            pad(date.getDate())
        );
    }

    /**
     * Whether a date field holds no usable day: typed in part or one that does not
     * exist (badInput, its value is empty then), or with a year such as 26, which
     * browsers take as year 26.
     */
    function isBadDateInput(value, badInput) {
        return Boolean(badInput) || Boolean(value && value < "1970-01-02");
    }

    /**
     * Unix timestamp of the local start of an <input type="date"> day.
     * Empty or today gives null, so the server takes the current time.
     */
    function dateInputToTimestamp(value, now) {
        var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || "").trim());
        if (!match) {
            return null;
        }
        if (value.trim() === dateInputValue(now)) {
            return null;
        }
        var date = new Date(
            parseInt(match[1], 10),
            parseInt(match[2], 10) - 1,
            parseInt(match[3], 10)
        );
        return date.getTime() / 1000;
    }

    // ~~ schedule

    var KIND_ORDER = {due: 0, soon: 1, ok: 2, done: 3};
    var DAY_MS = 86400000;

    /** Fills "%(name)s" placeholders like _.sprintf, which the tests do not have. */
    function fill(template, values) {
        return String(template).replace(/%\((\w+)\)[sd]/g, function (match, name) {
            return Object.prototype.hasOwnProperty.call(values, name)
                ? String(values[name])
                : match;
        });
    }

    /** 0 = Sunday ... 6 = Saturday; "locale" takes the first day of the language. */
    function firstDayOfWeek(setting, localeFirstDay) {
        if (setting === "monday") {
            return 1;
        }
        if (setting === "sunday") {
            return 0;
        }
        return isNumber(localeFirstDay) && localeFirstDay >= 0 && localeFirstDay <= 6
            ? localeFirstDay
            : 1;
    }

    /** Weekday names given Sunday first (as moment has them), starting at firstDay. */
    function rotateWeekdays(names, firstDay) {
        return names.slice(firstDay).concat(names.slice(0, firstDay));
    }

    /**
     * The whole weeks a month (0-11) touches; each day with its key and day number,
     * and whether it lies in the month and is today.
     */
    function scheduleWeeks(year, month, firstDay, today) {
        var offset = (new Date(year, month, 1).getDay() - firstDay + 7) % 7;
        var length = new Date(year, month + 1, 0).getDate();
        var todayKey = today ? dateInputValue(today) : null;
        var weeks = [];
        for (var w = 0; w < Math.ceil((offset + length) / 7); w++) {
            var week = [];
            for (var d = 0; d < 7; d++) {
                // Built from the calendar date, so a daylight saving change never shifts a day.
                var date = new Date(year, month, 1 - offset + w * 7 + d);
                var key = dateInputValue(date);
                week.push({
                    key: key,
                    day: date.getDate(),
                    inMonth: date.getMonth() === month,
                    isToday: key === todayKey,
                    date: date
                });
            }
            weeks.push(week);
        }
        return weeks;
    }

    /** Unix timestamps from the first shown day to the end of the last one. */
    function scheduleRange(weeks) {
        var first = weeks[0][0].date;
        var last = weeks[weeks.length - 1][6].date;
        var end = new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1);
        return {start: first.getTime() / 1000, end: end.getTime() / 1000};
    }

    /**
     * Entries by day key: log entries on the day they were done, open tasks on the
     * day they fall due; a due task stays on today. Most urgent first.
     */
    function scheduleEntries(data, today) {
        var days = {};
        var todayKey = dateInputValue(today);
        /**
         * Add an entry to a day.
         *
         * @param {string} key - Day key.
         * @param {Object} entry - Schedule entry.
         */
        var add = function (key, entry) {
            (days[key] = days[key] || []).push(entry);
        };
        ((data && data.done) || []).forEach(function (entry) {
            if (isNumber(entry.doneAt)) {
                add(dateInputValue(new Date(entry.doneAt * 1000)), {
                    kind: "done",
                    projected: false,
                    name: entry.taskName,
                    entry: entry
                });
            }
        });
        ((data && data.tasks) || []).forEach(function (task) {
            var status = (task.state && task.state.status) || "ok";
            var forecast = task.forecast || {};
            var key = null;
            if (status === "due") {
                key = todayKey;
            } else if (isNumber(forecast.dueAt)) {
                key = dateInputValue(new Date(forecast.dueAt * 1000));
            }
            if (key) {
                add(key, {
                    kind: status,
                    projected: status !== "due" && forecast.projected === true,
                    name: task.name,
                    task: task
                });
            }
        });
        Object.keys(days).forEach(function (key) {
            days[key].sort(function (a, b) {
                return (
                    KIND_ORDER[a.kind] - KIND_ORDER[b.kind] ||
                    a.name.localeCompare(b.name)
                );
            });
        });
        return days;
    }

    // An amount per day of a trigger counter in the picked unit; times picked
    // automatically below an hour in minutes. Small amounts keep two digits.
    /**
     * Format a counter's average use per day; short times in minutes.
     *
     * @param {string} key - Counter key.
     * @param {number} value - Use per day.
     * @param {string} [locale] - Locale tag.
     * @param {Object} units - Unit preferences.
     * @returns {string} Formatted amount.
     */
    function perDayAmount(key, value, locale, units) {
        var measure = counterMeasure(key);
        var picked = taskUnit(key, units);
        if (measure === "time" && !fixedUnit("time", units) && value < 3600) {
            picked = {factor: 60, unit: "min"};
        }
        var amount = value / picked.factor;
        if (amount > 0 && amount < 0.1) {
            return significantFormat(locale).format(amount) + " " + picked.unit;
        }
        return formatAmount(amount, picked.unit, locale, false);
    }

    /** "Ø 1.6 h per day, last 30 days"; options.labels has the two templates. */
    function rateText(rate, key, options) {
        if (!rate || !isNumber(rate.perDay) || !key) {
            return "";
        }
        var template =
            rate.basis === "lifetime"
                ? options.labels.rateLifetime
                : options.labels.rateRecent;
        return fill(template, {
            amount: perDayAmount(key, rate.perDay, options.locale, options.units),
            // Whole days covered; today has only just begun.
            days: Math.max(1, Math.floor(rate.days))
        });
    }

    /** What the counter trigger of a task has left: "8 h left". */
    function leftText(task, options) {
        var part = task && task.state && task.state.counter;
        if (
            !task ||
            !task.counter ||
            !part ||
            !isNumber(part.used) ||
            !isNumber(task.interval)
        ) {
            return "";
        }
        var left = Math.max(0, task.interval - part.used);
        var units = taskUnit(task.counter, options.units);
        return fill(options.labels.left, {
            amount: formatAmount(left / units.factor, units.unit, options.locale, false)
        });
    }

    /** Calendar days from today to the local day of a Unix timestamp. */
    function dayDifference(timestamp, today) {
        var date = new Date(timestamp * 1000);
        var day = Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
        var base = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
        return Math.round((day - base) / DAY_MS);
    }

    /** The date part of a moment date and time format: "YYYY-MM-DD HH:mm" -> "YYYY-MM-DD". */
    function dateOnlyFormat(format) {
        var date = String(format || "")
            .replace(/[\s,T]*[Hhk]{1,2}[:.]mm.*$/, "")
            .trim();
        return date || "YYYY-MM-DD";
    }

    /**
     * Format a progress fraction as whole percent.
     *
     * @param {number} progress - Progress from 0 to 1.
     * @param {string} [locale] - Locale tag.
     * @returns {string} Formatted percent, or "-".
     */
    function reportPercent(progress, locale) {
        if (!isNumber(progress)) {
            return "-";
        }
        return numberFormat(locale, 0).format(progress * 100) + " %";
    }

    /**
     * The maintenance report of one print as plain text, for other plugins to show:
     * the file and its end, what the print wore and the tasks it moved. options holds
     * labels, locale, units, the texts and dateText (Unix timestamp -> text).
     */
    function jobReportText(report, options) {
        if (!report) {
            return "";
        }
        var texts = options.texts;
        var statuses = texts.statuses || {};
        var job = report.job || {};
        var lines = [];
        if (job.path) {
            lines.push(texts.file + ": " + job.path);
        }
        if (job.status) {
            lines.push(texts.result + ": " + (texts.results[job.status] || job.status));
        }
        if (report.startedAt) {
            lines.push(texts.started + ": " + options.dateText(report.startedAt));
        }
        if (report.endedAt) {
            lines.push(texts.ended + ": " + options.dateText(report.endedAt));
        }
        // The plate the print file asked for; older reports have none.
        var plate = report.buildPlate || {};
        var asked = [plate.bedType, plate.plateRef].filter(Boolean);
        if (asked.length && texts.buildPlate) {
            lines.push(texts.buildPlate + ": " + asked.join(", "));
        }

        var counters = report.counters || {};
        var worn = counterSpecs(counters, options.labels, null, true).filter(
            function (spec) {
                var value = spec.value(counters);
                return isNumber(value) && value > 0;
            }
        );
        lines.push("", texts.wear);
        if (!worn.length) {
            lines.push("  " + texts.noWear);
        }
        worn.forEach(function (spec) {
            lines.push(
                "  " + spec.label + ": " + specText(spec, spec.value(counters), options)
            );
        });

        var tasks = report.tasks || [];
        lines.push("", texts.tasks);
        if (!tasks.length) {
            lines.push("  " + texts.noTasks);
        }
        tasks.forEach(function (task) {
            var before = task.before || {};
            var after = task.after || {};
            var status = statuses[after.status] || after.status || "";
            if (before.status !== after.status) {
                status = (statuses[before.status] || before.status) + " → " + status;
            }
            lines.push(
                "  " +
                    task.name +
                    ": " +
                    reportPercent(before.progress, options.locale) +
                    " → " +
                    reportPercent(after.progress, options.locale) +
                    (status ? ", " + status : "")
            );
        });

        // Reports from before the parts were tracked have none.
        var parts = report.parts || [];
        if (parts.length) {
            var tools = placeToolCount(
                parts.map(function (part) {
                    return part.place;
                })
            );
            lines.push("", texts.parts);
            parts.forEach(function (part) {
                var metrics = PART_METRICS.filter(function (metric) {
                    return isNumber((part.metrics || {})[metric]);
                }).map(function (metric) {
                    return (
                        metricLabel(metric, options.labels) +
                        " " +
                        metricText(metric, part.metrics[metric], options)
                    );
                });
                var place = placeLabel(part.place, options.labels, tools);
                var cost = isNumber(part.cost)
                    ? " · " + moneyText(part.cost, report.currency, options.locale)
                    : "";
                lines.push(
                    "  " +
                        partTitle(part) +
                        (place ? " (" + place + ")" : "") +
                        ": " +
                        metrics.join(", ") +
                        cost
                );
            });
            // Only parts with a price and an expected life have costs.
            if (isNumber(report.partsCost) && texts.partsCost) {
                lines.push(
                    "  " +
                        texts.partsCost +
                        ": " +
                        moneyText(report.partsCost, report.currency, options.locale)
                );
            }
        }
        return lines.join("\n");
    }

    // ~~ prices and costs

    /** A sum with two decimals and the currency symbol after it: "24.90 €". */
    function moneyText(value, currency, locale) {
        if (!isNumber(value)) {
            return "-";
        }
        var symbol = String(currency || "").trim();
        var number = numberFormat(locale, 2).format(value);
        return symbol ? number + " " + symbol : number;
    }

    /** A price as typed (comma allowed); empty gives null, anything else NaN. */
    function parseMoney(text) {
        var value = String(text === null || text === undefined ? "" : text).trim();
        if (!value) {
            return null;
        }
        return Number(value.replace(",", "."));
    }

    /** Unix timestamp of the local start of an <input type="date"> day, else null. */
    function dayInputToTimestamp(value) {
        var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || "").trim());
        if (!match) {
            return null;
        }
        return (
            new Date(
                parseInt(match[1], 10),
                parseInt(match[2], 10) - 1,
                parseInt(match[3], 10)
            ).getTime() / 1000
        );
    }

    /** The expected life of a part in the dialog's unit (as for task intervals). */
    function lifetimeToDialog(metric, value, units) {
        if (!isNumber(value)) {
            return null;
        }
        return value / measureUnit(metricMeasure(metric), units).factor;
    }

    /** An expected life as typed back to seconds, millimetres or the count. */
    function lifetimeFromDialog(metric, value, units) {
        var number =
            typeof value === "string" ? parseFloat(value.replace(",", ".")) : value;
        if (!isNumber(number)) {
            return null;
        }
        return number * measureUnit(metricMeasure(metric), units).factor;
    }

    /** The unit the expected life is entered in for a metric. */
    function lifetimeUnit(metric, units) {
        return measureUnit(metricMeasure(metric), units).unit;
    }

    /** The metric that wears a part most among the ones it counted (utils/parts.py). */
    function partPrimaryMetric(metrics) {
        var list = metrics || [];
        var order = ["extrusion", "travel", "fanTime", "filamentChanges", "heaterTime"];
        for (var i = 0; i < order.length; i++) {
            if (list.indexOf(order[i]) !== -1) {
                return order[i];
            }
        }
        return "printTime";
    }

    /**
     * How far a part is used up by its expected life: {share 0..1, left}, else null.
     */
    function partWear(part, totals) {
        if (
            !part ||
            !isNumber(part.price) ||
            !isNumber(part.lifetime) ||
            part.lifetime <= 0 ||
            PART_METRICS.indexOf(part.lifetimeMetric) === -1
        ) {
            return null;
        }
        var used = (totals || {})[part.lifetimeMetric];
        var share = Math.min(Math.max((isNumber(used) ? used : 0) / part.lifetime, 0), 1);
        return {share: share, left: part.price * (1 - share)};
    }

    var api = {
        dateInputValue: dateInputValue,
        defaultTaskCounter: defaultTaskCounter,
        dateInputToTimestamp: dateInputToTimestamp,
        isBadDateInput: isBadDateInput,
        formatDistance: formatDistance,
        formatPrintTime: formatPrintTime,
        formatShortTime: formatShortTime,
        counterRows: counterRows,
        counterTable: counterTable,
        jobReportText: jobReportText,
        counterColumns: counterColumns,
        counterKind: counterKind,
        counterMeasure: counterMeasure,
        formatFixed: formatFixed,
        fixedUnit: fixedUnit,
        counterLabel: counterLabel,
        fanLabel: fanLabel,
        fanToolCount: fanToolCount,
        filterLabel: filterLabel,
        toolHeaterCount: toolHeaterCount,
        toDialogUnits: toDialogUnits,
        fromDialogUnits: fromDialogUnits,
        dialogUnit: dialogUnit,
        partText: partText,
        progressPercent: progressPercent,
        worstStatus: worstStatus,
        countStatus: countStatus,
        pendingAlerts: pendingAlerts,
        mergeAlerts: mergeAlerts,
        currentAlerts: currentAlerts,
        alertSummary: alertSummary,
        dueForPrintStart: dueForPrintStart,
        taskRows: taskRows,
        usedText: usedText,
        formatQuantity: formatQuantity,
        partLink: partLink,
        partItems: partItems,
        partsText: partsText,
        cleanParts: cleanParts,
        partNames: partNames,
        partSuggestions: partSuggestions,
        partRefs: partRefs,
        refForName: refForName,
        parsePartKey: parsePartKey,
        metricKind: metricKind,
        metricMeasure: metricMeasure,
        metricLabel: metricLabel,
        metricText: metricText,
        partTitle: partTitle,
        partQuantity: partQuantity,
        sparesOf: sparesOf,
        installedOf: installedOf,
        isUnusedPart: isUnusedPart,
        stockTitle: stockTitle,
        groupPartRows: groupPartRows,
        placeLabel: placeLabel,
        placeToolCount: placeToolCount,
        partRows: partRows,
        PART_METRICS: PART_METRICS,
        moneyText: moneyText,
        parseMoney: parseMoney,
        dayInputToTimestamp: dayInputToTimestamp,
        lifetimeToDialog: lifetimeToDialog,
        lifetimeFromDialog: lifetimeFromDialog,
        lifetimeUnit: lifetimeUnit,
        partPrimaryMetric: partPrimaryMetric,
        partWear: partWear,
        partHistory: partHistory,
        partSwapText: partSwapText,
        historyRows: historyRows,
        exportCounters: exportCounters,
        fill: fill,
        firstDayOfWeek: firstDayOfWeek,
        rotateWeekdays: rotateWeekdays,
        scheduleWeeks: scheduleWeeks,
        scheduleRange: scheduleRange,
        scheduleEntries: scheduleEntries,
        rateText: rateText,
        leftText: leftText,
        dayDifference: dayDifference,
        dateOnlyFormat: dateOnlyFormat
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusFormat = api;
    }
})(typeof window !== "undefined" ? window : null);
