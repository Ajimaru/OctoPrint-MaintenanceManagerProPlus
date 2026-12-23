/**
 * Keeps the row objects of a table over its updates. Knockout's `foreach` builds a new
 * table row for every new object, so rows rebuilt with each pushed counter would throw
 * the whole table away every time. Built on Knockout passed in, so it also runs under
 * Node for the tests; exported as `MaintenanceManagerProPlusRows` in the browser and
 * as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    /**
     * Compare two values as sent by the server: plain objects, arrays and primitives.
     *
     * @param {*} a - First value.
     * @param {*} b - Second value.
     * @returns {boolean} True if both hold the same.
     */
    function sameValue(a, b) {
        if (Object.is(a, b)) {
            return true;
        }
        if (!a || !b || typeof a !== "object" || typeof b !== "object") {
            return false;
        }
        var keys = Object.keys(a);
        return (
            Array.isArray(a) === Array.isArray(b) &&
            keys.length === Object.keys(b).length &&
            keys.every(function (key) {
                return (
                    Object.prototype.hasOwnProperty.call(b, key) &&
                    sameValue(a[key], b[key])
                );
            })
        );
    }

    /**
     * Let an observable or computed notify only when its value really changed.
     *
     * By default Knockout takes every object as changed, also an equal one.
     *
     * @param {Function} observable - Observable or computed.
     * @returns {Function} The same observable.
     */
    function onlyChanges(observable) {
        observable.equalityComparer = sameValue;
        return observable;
    }

    /**
     * Create a function that takes the newly built rows and returns the kept ones.
     *
     * A row is kept while its key and its fixed fields stay the same; its live fields
     * become observables and are updated in place. A row with another fixed field is
     * replaced. Without any added, removed, moved or replaced row the very same array
     * is returned.
     *
     * @param {Object} ko - Knockout.
     * @param {Object} spec - How to keep the rows.
     * @param {Function} spec.key - Returns the key of a row.
     * @param {string[]} [spec.live] - Fields that become observables.
     * @param {Object} [spec.lists] - Fields with rows of their own, by name: their spec.
     * @param {string[]} [spec.quiet] - Plain fields updated without a new row; the
     *     table must not show them.
     * @returns {Function} Takes an array of rows and returns the kept rows.
     */
    function keepRows(ko, spec) {
        var live = spec.live || [];
        var lists = spec.lists || {};
        var quiet = spec.quiet || [];
        var kept = {};
        var result = [];

        /** The fields that a kept row must have in common with the new one. */
        function fixedFields(row) {
            return Object.keys(row).filter(function (name) {
                return (
                    live.indexOf(name) === -1 &&
                    quiet.indexOf(name) === -1 &&
                    !Object.prototype.hasOwnProperty.call(lists, name)
                );
            });
        }

        /** Wraps a new row: a copy with observables for the live fields. */
        function wrap(row) {
            var entry = {source: row, lists: {}, row: Object.assign({}, row)};
            live.forEach(function (name) {
                entry.row[name] = ko.observable(row[name]);
            });
            Object.keys(lists).forEach(function (name) {
                entry.lists[name] = keepRows(ko, lists[name]);
                entry.row[name] = ko.observable(entry.lists[name](row[name]));
            });
            return entry;
        }

        /** Writes only a changed value: Knockout takes every array as changed. */
        function write(observable, value) {
            if (!sameValue(observable.peek(), value)) {
                observable(value);
            }
        }

        /** Takes the new values into a kept row. */
        function update(entry, row) {
            entry.source = row;
            fixedFields(row)
                .concat(quiet)
                .forEach(function (name) {
                    entry.row[name] = row[name];
                });
            live.forEach(function (name) {
                write(entry.row[name], row[name]);
            });
            Object.keys(lists).forEach(function (name) {
                write(entry.row[name], entry.lists[name](row[name]));
            });
        }

        /** Whether a kept row can show the new one without being replaced. */
        function fits(entry, row) {
            var names = fixedFields(row);
            return (
                names.length === fixedFields(entry.source).length &&
                names.every(function (name) {
                    return sameValue(entry.source[name], row[name]);
                })
            );
        }

        return function (rows) {
            var next = {};
            var seen = {};
            var list = (rows || []).map(function (row) {
                // Equal keys are told apart by their order.
                var key = String(spec.key(row));
                seen[key] = (seen[key] || 0) + 1;
                key += "#" + seen[key];
                var entry = kept[key];
                if (entry && fits(entry, row)) {
                    update(entry, row);
                } else {
                    entry = wrap(row);
                }
                next[key] = entry;
                return entry.row;
            });
            kept = next;
            var same =
                list.length === result.length &&
                list.every(function (row, index) {
                    return row === result[index];
                });
            if (!same) {
                result = list;
            }
            return result;
        };
    }

    /**
     * Create a computed of kept rows, see keepRows.
     *
     * @param {Object} ko - Knockout.
     * @param {Object} spec - How to keep the rows.
     * @param {Function} read - Builds the rows.
     * @returns {Function} Computed that notifies only when a row is added, removed,
     *     moved or replaced.
     */
    function keptRows(ko, spec, read) {
        var keep = keepRows(ko, spec);
        var computed = ko.pureComputed(function () {
            return keep(read());
        });
        computed.equalityComparer = Object.is;
        return computed;
    }

    /**
     * Check a row against a search text: one of its texts contains it, case ignored.
     * The history search on the server follows the same rule.
     *
     * @param {string} query - Search text; empty matches every row.
     * @param {Array} texts - Texts of the row; missing ones are skipped.
     * @returns {boolean} True if the row matches.
     */
    function matches(query, texts) {
        var needle = String(query || "")
            .trim()
            .toLowerCase();
        return (
            !needle ||
            (texts || []).some(function (text) {
                return Boolean(text) && String(text).toLowerCase().indexOf(needle) !== -1;
            })
        );
    }

    var api = {
        sameValue: sameValue,
        onlyChanges: onlyChanges,
        keepRows: keepRows,
        keptRows: keptRows,
        matches: matches
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusRows = api;
    }
})(typeof window !== "undefined" ? window : null);
