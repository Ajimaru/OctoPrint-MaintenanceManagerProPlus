/**
 * Sub-tab "Parts" of the Maintenance tab: the tracked parts, their dialogs and the
 * part swap of the done dialog. Built on Knockout passed in, so it also runs under
 * Node for the tests; exported as `MaintenanceManagerProPlusParts` in the browser
 * and as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var INSTALLED = "installed";
    var STOCK = "stock";
    var RETIRED = "retired";
    var NEW_PART = "new";
    // Pieces installed in one go; the server takes no more.
    var MORE_PIECES_MAX = 19;

    /**
     * Return the text unchanged; fallback when no translation function is given.
     *
     * @param {string} text - Text.
     * @returns {string} The same text.
     */
    function identity(text) {
        return text;
    }

    /** Text for HTML: OctoPrint's confirmation dialog takes its message as HTML. */
    function escapeHtml(text) {
        return String(text).replace(/[&<>"']/g, function (c) {
            return "&#" + c.charCodeAt(0) + ";";
        });
    }

    /**
     * Fill `%(name)s` placeholders of a template with values.
     *
     * @param {string} template - Template text.
     * @param {Object} values - Values by placeholder name.
     * @returns {string} Filled text; unknown placeholders stay.
     */
    function fill(template, values) {
        return String(template).replace(/%\((\w+)\)[sd]/g, function (match, name) {
            return Object.prototype.hasOwnProperty.call(values, name)
                ? String(values[name])
                : match;
        });
    }

    /** The installed part a task counts on, or null: its counter is "part:<id>:…". */
    function taskPartId(task, format) {
        var parsed = task && task.counter ? format.parsePartKey(task.counter) : null;
        return parsed ? parsed.id : null;
    }

    /** The installed parts a done task can swap, the one it counts on first. */
    function swapOutOptions(parts, task, format, labels, tools) {
        var own = taskPartId(task, format);
        return (parts || [])
            .filter(function (part) {
                return part.status === "installed";
            })
            .sort(function (a, b) {
                return (b.id === own) - (a.id === own) || a.id - b.id;
            })
            .map(function (part) {
                return {
                    value: part.id,
                    text:
                        format.partTitle(part) +
                        " (" +
                        format.placeLabel(part.place, labels, tools) +
                        ")"
                };
            });
    }

    /** Whether two parts have the same name, upper and lower case being equal. */
    function isNamesake(a, b) {
        return String(a.name || "").toLowerCase() === String(b.name || "").toLowerCase();
    }

    /**
     * The parts in stock that can take the place of a part, its namesakes first. A
     * build plate is replaced by a plate only and no other part by one; what else a
     * part is, is not known.
     *
     * @param {Object[]} parts - Parts as sent by the server.
     * @param {?Object} out - Part taken out; without one every part in stock.
     * @returns {Object[]} Parts in stock.
     */
    function sparesFor(parts, out) {
        var stock = (parts || []).filter(function (part) {
            return part.status === STOCK && (!out || isPlate(part) === isPlate(out));
        });
        if (!out) {
            return stock;
        }
        return stock
            .filter(function (part) {
                return isNamesake(part, out);
            })
            .concat(
                stock.filter(function (part) {
                    return !isNamesake(part, out);
                })
            );
    }

    /** What replaces it: a part in stock, or a new part named like the old one. */
    function swapInOptions(parts, out, format, t, labels) {
        var options = sparesFor(parts, out).map(function (part) {
            return {value: part.id, text: format.stockTitle(part, labels)};
        });
        if (out) {
            options.push({
                value: NEW_PART,
                text: fill(t("New part: %(name)s"), {name: out.name})
            });
        }
        return options;
    }

    /** The spare named like the old part, or null: no other one is assumed to fit. */
    function namesakeSpare(parts, out) {
        var first = out ? sparesFor(parts, out)[0] : null;
        return first && isNamesake(first, out) ? first.id : null;
    }

    /** A spare named like the old part comes first, else a new part. */
    function defaultSwapIn(parts, out) {
        var same = namesakeSpare(parts, out);
        return same === null ? NEW_PART : same;
    }

    /**
     * The metrics a place counts, without a place those of every place.
     *
     * @param {Object[]} places - Places with their metrics, as sent by the server.
     * @param {?string} key - Place key.
     * @returns {string[]} Metrics.
     */
    function metricsAt(places, key) {
        var result = [];
        (places || []).forEach(function (place) {
            if (key && place.key !== key) {
                return;
            }
            (place.metrics || []).forEach(function (metric) {
                if (result.indexOf(metric) === -1) {
                    result.push(metric);
                }
            });
        });
        return result;
    }

    /** The part a newly installed one most likely replaces: same name, else none. */
    function defaultReplaces(parts, place, name, ownId, plate) {
        var wanted = String(name || "").toLowerCase();
        var there = (parts || []).filter(function (part) {
            return (
                part.status === "installed" && part.place === place && part.id !== ownId
            );
        });
        var same = there.filter(function (part) {
            return String(part.name).toLowerCase() === wanted;
        })[0];
        // A build plate replaces the plate lying there.
        if (!same && plate) {
            same = there.filter(isPlate)[0];
        }
        return same ? same.id : null;
    }

    /**
     * Check whether a part is a build plate.
     *
     * @param {Object} part - Part.
     * @returns {boolean} True if the part has bed types.
     */
    function isPlate(part) {
        return Boolean(part && part.bedTypes && part.bedTypes.length);
    }

    /** Where a part goes first: its last place; a build plate on the bed. */
    function defaultPlace(part, places) {
        var values = (places || []).map(function (option) {
            return option.value;
        });
        if (part && part.lastPlace && values.indexOf(part.lastPlace) !== -1) {
            return part.lastPlace;
        }
        if (isPlate(part) && values.indexOf("bed") !== -1) {
            return "bed";
        }
        return values[0] || "";
    }

    /**
     * Where the next piece of a part goes: pieces at a tool head take the following
     * heads, around to the first, that have none yet; others go where the first is.
     */
    function nextPlace(first, taken, places) {
        var heads = (places || [])
            .map(function (option) {
                return option.value;
            })
            .filter(isToolHead);
        var start = heads.indexOf(first) + 1;
        var free = heads
            .slice(start)
            .concat(heads.slice(0, start))
            .filter(function (head) {
                return taken.indexOf(head) === -1;
            });
        return isToolHead(first) && free.length ? free[0] : first;
    }

    /**
     * Check whether a place is a tool head (`toolN`).
     *
     * @param {string} place - Place key.
     * @returns {boolean} True for a tool head.
     */
    function isToolHead(place) {
        return /^tool\d+$/.test(String(place));
    }

    // Plate types of OrcaSlicer and Bambu Studio, until the server sends its list.
    var KNOWN_BED_TYPES = [
        "Cool Plate",
        "Engineering Plate",
        "High Temp Plate",
        "Textured PEI Plate",
        "Textured Cool Plate",
        "Supertack Plate"
    ];

    /** Splits a part's plate types into the known ones and the user's own. */
    function splitBedTypes(bedTypes, known) {
        var folded = (known || []).map(function (type) {
            return type.toLowerCase();
        });
        var result = {known: [], other: []};
        (bedTypes || []).forEach(function (type) {
            var index = folded.indexOf(String(type).toLowerCase());
            if (index === -1) {
                result.other.push(type);
            } else {
                result.known.push(known[index]);
            }
        });
        return result;
    }

    /** The plate types to send: the checked known ones, then the typed ones. */
    function joinBedTypes(known, otherText) {
        var result = [];
        var seen = {};
        (known || []).concat(String(otherText || "").split(",")).forEach(function (type) {
            var text = String(type).trim();
            if (text && !seen[text.toLowerCase()]) {
                seen[text.toLowerCase()] = true;
                result.push(text);
            }
        });
        return result;
    }

    /** The body of a done request's part swap, null without one. */
    function swapRequest(outId, inValue, outTo) {
        if (outId === null || outId === undefined || outId === "") {
            return null;
        }
        return {
            out: Number(outId),
            in: inValue === NEW_PART ? NEW_PART : Number(inValue),
            outTo: outTo === STOCK ? STOCK : RETIRED
        };
    }

    /**
     * The Parts sub-tab. options: api (list, create, update, remove, install, take:
     * each returns a thenable), format, rows (the rows module), gettext,
     * labels() (format labels), units(),
     * locale(), dateText, dateInput (format.dateInputValue), dateToTimestamp,
     * errorMessages(error), notifyError(error), refForName(name),
     * guideTitles(ids) (optional, for the search),
     * confirm({title, message, proceed, onproceed}),
     * modal(name, "show"|"hide"), notes ({load(text, delta), read()} or null) and
     * changed() (after every change, to reload the tasks).
     */
    function createParts(ko, options) {
        var t = options.gettext || identity;
        var format = options.format;
        var self = {};

        self.parts = ko.observableArray([]);
        // Places as sent by the server: {key, metrics}.
        self.places = ko.observableArray([]);
        // Totals pushed with the counters, by part id; newer than parts().
        self.live = options.rows.onlyChanges(ko.observable({}));
        self.filter = ko.observable("all");
        self.filterOptions = [
            {value: INSTALLED, text: t("Installed")},
            {value: STOCK, text: t("In stock")},
            {value: RETIRED, text: t("Retired")},
            {value: "all", text: t("All parts")}
        ];
        // Search text of the list; it narrows down what the status filter shows.
        self.query = ko.observable("");
        self.loaded = ko.observable(false);
        self.knownBedTypes = ko.observableArray(KNOWN_BED_TYPES.slice());

        self.tools = ko.pureComputed(function () {
            return format.placeToolCount(self.places());
        });

        /**
         * Return the translated labels.
         *
         * @returns {Object} Labels.
         */
        function labels() {
            return options.labels();
        }

        /**
         * Return the configured currency, or an empty string.
         *
         * @returns {string} Currency.
         */
        function currency() {
            return options.currency ? options.currency() : "";
        }

        self.currency = ko.pureComputed(currency);

        /**
         * Return the display label of a place.
         *
         * @param {string} place - Place key.
         * @returns {string} Label.
         */
        self.placeText = function (place) {
            return format.placeLabel(place, labels(), self.tools());
        };

        self.placeOptions = ko.pureComputed(function () {
            return self.places().map(function (place) {
                return {value: place.key, text: self.placeText(place.key)};
            });
        });

        /**
         * Check a part row against the search text.
         *
         * @param {Object} row - Part row.
         * @returns {boolean} True if the row matches.
         */
        function found(row) {
            var guides = options.guideTitles ? options.guideTitles(row.part.guides) : [];
            return options.rows.matches(
                self.query(),
                [
                    row.number,
                    row.name,
                    row.ref,
                    row.notes,
                    row.plateText,
                    row.placeText,
                    row.purchaseText
                ].concat(guides)
            );
        }

        self.rows = ko.pureComputed(function () {
            return format
                .partRows(
                    self.parts(),
                    self.live(),
                    {
                        labels: labels(),
                        locale: options.locale(),
                        units: options.units(),
                        tools: self.tools(),
                        dateText: options.dateText,
                        currency: currency()
                    },
                    self.filter()
                )
                .filter(found);
        });

        // Groups of equal spares that show their entries; kept while the parts reload.
        self.openGroups = ko.observable({});

        var TABLE_ROWS = {
            key: function (row) {
                return row.group ? "group:" + row.key : row.id;
            },
            live: ["wearText"],
            lists: {
                metrics: {
                    key: function (metric) {
                        return metric.metric;
                    },
                    live: ["text"]
                }
            }
        };
        self.groupedRows = options.rows.keptRows(ko, TABLE_ROWS, function () {
            return format.groupPartRows(self.rows(), self.openGroups());
        });

        /**
         * Open or close a group of parts in the table.
         *
         * @param {Object} row - Group row.
         */
        self.toggleGroup = function (row) {
            var next = Object.assign({}, self.openGroups());
            if (next[row.key]) {
                delete next[row.key];
            } else {
                next[row.key] = true;
            }
            self.openGroups(next);
        };

        /** Installs a piece of the oldest entry of a group. */
        self.installFromGroup = function (row) {
            self.showInstall(row.first);
        };

        // Part ids whose install history is open; kept while the parts reload.
        self.expanded = ko.observable({});

        /**
         * Check whether a part's history is shown.
         *
         * @param {Object} row - Part row.
         * @returns {boolean} True if expanded.
         */
        self.isExpanded = function (row) {
            return Boolean(self.expanded()[String(row.id)]);
        };

        /**
         * Show or hide a part's history.
         *
         * @param {Object} row - Part row.
         */
        self.toggleHistory = function (row) {
            var next = Object.assign({}, self.expanded());
            if (next[String(row.id)]) {
                delete next[String(row.id)];
            } else {
                next[String(row.id)] = true;
            }
            self.expanded(next);
        };

        // The shown histories by part id; each notifies only when its own values change.
        var histories = {};

        /** The install history of a row's part, with the newest pushed totals. */
        self.historyFor = function (row) {
            var id = String(row.id);
            if (!histories[id] || histories[id].part !== row.part) {
                histories[id] = {
                    part: row.part,
                    view: options.rows.onlyChanges(
                        ko.pureComputed(function () {
                            return format.partHistory(row.part, self.live()[id] || null, {
                                labels: labels(),
                                locale: options.locale(),
                                units: options.units(),
                                tools: self.tools(),
                                dateText: options.dateText
                            });
                        })
                    )
                };
            }
            return histories[id].view();
        };

        self.hasParts = ko.pureComputed(function () {
            return self.parts().length > 0;
        });

        /** The parts as the format labels name them: {id, name}. */
        self.names = ko.pureComputed(function () {
            return self.parts().map(function (part) {
                return {id: part.id, name: part.name};
            });
        });

        /**
         * Return a part by id.
         *
         * @param {number|string} id - Part id.
         * @returns {?Object} The part, or null.
         */
        self.find = function (id) {
            return (
                self.parts().filter(function (part) {
                    return part.id === Number(id);
                })[0] || null
            );
        };

        /**
         * Take parts, places and known bed types from a server response.
         *
         * @param {Object} data - Response with the parts.
         */
        self.apply = function (data) {
            if (!data) {
                return;
            }
            if (Array.isArray(data.parts)) {
                self.parts(data.parts);
                // The loaded totals are the newest now.
                self.live({});
                self.loaded(true);
            }
            if (Array.isArray(data.places)) {
                self.places(data.places);
            }
            if (Array.isArray(data.knownBedTypes) && data.knownBedTypes.length) {
                self.knownBedTypes(data.knownBedTypes);
            }
        };

        /**
         * Take the live metrics of the installed parts.
         *
         * @param {Object} metrics - Metrics by part.
         */
        self.applyLive = function (metrics) {
            if (metrics && typeof metrics === "object") {
                self.live(metrics);
            }
        };

        /**
         * Load the parts from the server.
         *
         * @returns {Promise} Resolves once the parts are applied.
         */
        self.load = function () {
            return options.api.list().then(self.apply);
        };

        /** Forget the loaded parts and live metrics. */
        self.clear = function () {
            self.parts([]);
            self.live({});
            self.loaded(false);
        };

        // state holds a dialog's saving and errors; without one an error is notified.
        /**
         * Run a part request: show saving state, apply the result, close the dialog.
         *
         * On failure the errors go to the dialog state, else to a notification.
         *
         * @param {Promise} promise - The API request.
         * @param {?Object} state - Dialog state with `saving` and `errors`.
         * @param {?string} modal - Dialog to close on success.
         * @returns {Promise} The request.
         */
        function request(promise, state, modal) {
            if (state) {
                state.saving(true);
                state.errors([]);
            }
            return promise.then(
                function (data) {
                    if (state) {
                        state.saving(false);
                    }
                    self.apply(data);
                    if (modal) {
                        options.modal(modal, "hide");
                    }
                    if (options.changed) {
                        options.changed();
                    }
                    return data;
                },
                function (error) {
                    if (!state) {
                        options.notifyError(error);
                        return;
                    }
                    state.saving(false);
                    state.errors(options.errorMessages(error));
                }
            );
        }

        // ~~ add and edit

        self.EDITOR = "editor";
        self.editor = {
            partId: ko.observable(null),
            // The part this new one is a copy of, by title; empty for an empty dialog.
            copyOf: ko.observable(""),
            name: ko.observable(""),
            // Pieces in stock; only unused parts take more than one.
            quantity: ko.observable("1"),
            unused: ko.observable(true),
            // Unused spares in stock of an installed or used part, also of a new one
            // that is added installed; locked when they
            // are in several entries.
            spares: ko.observable("0"),
            sparesLocked: ko.observable(false),
            ref: ko.observable(""),
            // A build plate: the slicer plate types it stands for.
            plate: ko.observable(false),
            bedTypes: ko.observableArray([]),
            otherBedTypes: ko.observable(""),
            // Ids of the guides for this part.
            guides: ko.observableArray([]),
            // Purchase data and expected life; the life is typed in the dialog unit.
            vendor: ko.observable(""),
            purchasedOn: ko.observable(""),
            price: ko.observable(""),
            lifetime: ko.observable(""),
            lifetimeMetric: ko.observable("printTime"),
            // The counter of the saved life, null without one.
            loadedMetric: ko.observable(null),
            installed: ko.observable(false),
            place: ko.observable(""),
            // How many pieces are installed; each is a part. Those there are cannot
            // get fewer here, the further ones have their places in morePlaces.
            pieces: ko.observable("1"),
            leastPieces: ko.observable(1),
            morePlaces: ko.observableArray([]),
            installedOn: ko.observable(""),
            moreInstalledOn: ko.observable(""),
            today: ko.observable(""),
            errors: ko.observableArray([]),
            saving: ko.observable(false)
        };
        self.editor.isNew = ko.pureComputed(function () {
            return self.editor.partId() === null;
        });
        self.editor.title = ko.pureComputed(function () {
            if (self.editor.copyOf()) {
                return fill(t("Copy %(part)s"), {part: self.editor.copyOf()});
            }
            return self.editor.isNew() ? t("Add part") : t("Edit part");
        });
        // A build plate is one piece; an entry with more shows them, to be lowered.
        self.editor.takesQuantity = ko.pureComputed(function () {
            var editor = self.editor;
            if (editor.isNew()) {
                return !editor.installed() && !editor.plate();
            }
            return editor.unused() && (!editor.plate() || loadedQuantity() !== "1");
        });
        self.editor.takesSpares = ko.pureComputed(function () {
            var editor = self.editor;
            return (
                !editor.plate() &&
                (editor.isNew() ? editor.installed() : !editor.unused())
            );
        });
        self.editor.takesPieces = ko.pureComputed(function () {
            return self.editor.installed() && !self.editor.plate();
        });
        self.editor.placesMore = ko.pureComputed(function () {
            return self.editor.takesPieces() && self.editor.morePlaces().length > 0;
        });
        // A new part and its further pieces share a date; later ones have their own.
        self.editor.takesMoreDate = ko.pureComputed(function () {
            return !self.editor.isNew() && self.editor.placesMore();
        });
        // A new build plate goes on the bed.
        self.editor.plate.subscribe(function (plate) {
            var hasBed = self.placeOptions().some(function (option) {
                return option.value === "bed";
            });
            if (plate && self.editor.isNew() && hasBed) {
                self.editor.place("bed");
            }
        });

        // The pieces as a number, null when it is none that can be saved.
        /**
         * Return the number of pieces entered in the editor, if it is in range.
         *
         * @returns {?number} Pieces, or null if invalid.
         */
        function piecesWanted() {
            var editor = self.editor;
            var text = String(editor.pieces()).trim();
            var count = /^\d+$/.test(text) ? Number(text) : 0;
            var least = editor.leastPieces();
            return count >= least && count <= least + MORE_PIECES_MAX ? count : null;
        }

        // One place for each further piece; those picked stay unless restart is set.
        /**
         * Offer one place for each further piece; picked ones stay unless `restart`.
         *
         * @param {boolean} restart - Start the list over.
         */
        function fillPlaces(restart) {
            var editor = self.editor;
            var count = piecesWanted();
            if (count === null) {
                return;
            }
            var wanted = count - editor.leastPieces();
            var rows = restart ? [] : editor.morePlaces().slice(0, wanted);
            // A part renamed in the dialog still is of its kind as loaded.
            var kind = self.find(editor.partId()) || {
                name: editor.name(),
                ref: editor.ref()
            };
            var taken = format.installedOf(self.parts(), kind).map(function (part) {
                return part.place;
            });
            taken.push(editor.place());
            rows.forEach(function (row) {
                taken.push(row.place());
            });
            while (rows.length < wanted) {
                var place = nextPlace(editor.place(), taken, self.placeOptions());
                taken.push(place);
                rows.push({place: ko.observable(place)});
            }
            editor.morePlaces(rows);
        }

        self.editor.pieces.subscribe(function () {
            fillPlaces(false);
        });
        self.editor.place.subscribe(function () {
            fillPlaces(true);
        });

        // The life as loaded, kept when saved unchanged, so converting units does not
        // drift it.
        var loadedLife = null;

        // The quantity as loaded: sent only when changed, so an install in another
        // browser meanwhile is not undone.
        var loadedQuantity = ko.observable("1");
        // The installation day as loaded, likewise.
        var loadedInstalledOn = "";
        // The number of spares as loaded, likewise.
        var loadedSpares = "0";
        // The number as typed, null until then.
        var typedSpares = null;
        var fillingSpares = false;

        // Fills in the spares there are of a kind of part; a typed number stays.
        /**
         * Show the number of spares of a part's kind in the editor.
         *
         * The field is locked when the spares are spread over several entries.
         *
         * @param {Object} part - Part.
         */
        function showSpares(part) {
            var found = format.sparesOf(self.parts(), part);
            var locked = found.entries.length > 1;
            loadedSpares = String(found.count);
            self.editor.sparesLocked(locked);
            fillingSpares = true;
            self.editor.spares(
                locked || typedSpares === null ? loadedSpares : typedSpares
            );
            fillingSpares = false;
        }

        self.editor.spares.subscribe(function (value) {
            if (!fillingSpares) {
                typedSpares = value;
            }
        });

        // A new part is of the kind typed so far; a renamed one keeps its spares.
        [self.editor.name, self.editor.ref].forEach(function (field) {
            field.subscribe(function () {
                if (self.editor.isNew()) {
                    showSpares({name: self.editor.name(), ref: self.editor.ref()});
                }
            });
        });

        /**
         * The counters the expected life can use: those of the part's place, in stock
         * those of any place.
         *
         * @returns {string[]} Metrics; all of them while none is known.
         */
        function countedMetrics() {
            var place = self.editor.installed() ? self.editor.place() : null;
            var metrics = metricsAt(self.places(), place);
            return metrics.length ? metrics : format.PART_METRICS;
        }

        // The counter as loaded stays on offer, so opening a part never changes it.
        self.editor.lifetimeOptions = ko.pureComputed(function () {
            var metrics = (labels() || {}).metrics || {};
            var counted = countedMetrics();
            var loaded = self.editor.loadedMetric();
            return format.PART_METRICS.filter(function (metric) {
                return metric === loaded || counted.indexOf(metric) !== -1;
            }).map(function (metric) {
                var text = metrics[metric] || metric;
                return {
                    value: metric,
                    text:
                        counted.indexOf(metric) === -1
                            ? fill(t("%(counter)s (not counted there)"), {counter: text})
                            : text
                };
            });
        });

        /**
         * The counter if it is on offer, else the one to start with at the place.
         *
         * @param {string} metric - Metric.
         * @returns {string} Metric.
         */
        function offeredMetric(metric) {
            var counted = countedMetrics();
            if (metric === self.editor.loadedMetric() || counted.indexOf(metric) !== -1) {
                return metric;
            }
            return counted.indexOf("printTime") !== -1
                ? "printTime"
                : format.partPrimaryMetric(counted);
        }

        // Another place may not count the picked counter. A life entered for that one
        // does not fit the next, so it has to be entered again.
        [self.editor.installed, self.editor.place].forEach(function (field) {
            field.subscribe(function () {
                var picked = self.editor.lifetimeMetric();
                var metric = offeredMetric(picked);
                if (metric !== picked) {
                    self.editor.lifetime("");
                    self.editor.lifetimeMetric(metric);
                }
            });
        });

        self.editor.lifetimeUnit = ko.pureComputed(function () {
            return format.lifetimeUnit(self.editor.lifetimeMetric(), options.units());
        });

        // The mark that names this plate in a print file.
        self.editor.plateMark = ko.pureComputed(function () {
            var id = self.editor.partId();
            return id === null ? "" : "; mmpp_plate = #" + id;
        });

        /**
         * Open the part editor for a part, or for a new part.
         *
         * @param {?Object} row - Part row, or null for a new part.
         */
        self.showEditor = function (row) {
            openEditor(row ? row.part || row : null, false);
        };

        /** A new part that starts with the data of another one; what that one counted
         * and when it was bought stay behind. */
        self.showCopy = function (row) {
            openEditor(row.part || row, true);
        };

        /**
         * Fill the part editor and open it.
         *
         * @param {?Object} part - Part to edit or copy, or null for a new part.
         * @param {boolean} copy - Create a copy instead of editing.
         */
        function openEditor(part, copy) {
            var editor = self.editor;
            var today = options.dateInput(new Date());
            editor.partId(part && !copy ? part.id : null);
            editor.copyOf(copy ? format.partTitle(part) : "");
            loadedQuantity(part && !copy ? String(format.partQuantity(part)) : "1");
            editor.quantity(loadedQuantity());
            editor.unused(!part || copy || format.isUnusedPart(part));
            typedSpares = null;
            showSpares(part || {});
            editor.name(part ? part.name : "");
            editor.ref(part ? part.ref || "" : "");
            var plateTypes = splitBedTypes(
                part ? part.bedTypes : [],
                self.knownBedTypes()
            );
            editor.plate(plateTypes.known.length + plateTypes.other.length > 0);
            editor.bedTypes(plateTypes.known);
            editor.otherBedTypes(plateTypes.other.join(", "));
            editor.guides(((part && part.guides) || []).slice());
            editor.vendor(part ? part.vendor || "" : "");
            editor.purchasedOn(
                part && !copy && typeof part.purchasedAt === "number"
                    ? options.dateInput(new Date(part.purchasedAt * 1000))
                    : ""
            );
            editor.price(
                part && typeof part.price === "number" ? String(part.price) : ""
            );
            var inPrinter = Boolean(part && !copy && part.status === INSTALLED);
            editor.installed(inPrinter);
            editor.leastPieces(
                inPrinter ? format.installedOf(self.parts(), part).length || 1 : 1
            );
            var places = self.placeOptions();
            editor.place(inPrinter ? part.place : places.length ? places[0].value : "");
            // After the place, which decides the counters on offer.
            showLife(part);
            editor.pieces(String(editor.leastPieces()));
            editor.morePlaces([]);
            loadedInstalledOn =
                inPrinter && typeof part.installedAt === "number"
                    ? options.dateInput(new Date(part.installedAt * 1000))
                    : today;
            editor.installedOn(loadedInstalledOn);
            editor.moreInstalledOn(today);
            editor.today(today);
            editor.errors([]);
            editor.saving(false);
            if (options.notes) {
                options.notes.load(part ? part.notes : "", part ? part.notesDelta : "");
            }
            options.modal(self.EDITOR, "show");
        }

        // The part's expected life, else the interval of a task on it as a suggestion,
        // else empty on the metric that wears the part most.
        /**
         * Show a part's lifetime in the editor: its own, else the one of its task.
         *
         * @param {?Object} part - Part.
         */
        function showLife(part) {
            var editor = self.editor;
            var life = null;
            if (part && typeof part.lifetime === "number" && part.lifetimeMetric) {
                life = {metric: part.lifetimeMetric, value: part.lifetime, saved: true};
            } else if (part && options.taskLife) {
                life = options.taskLife(part.id);
            }
            editor.loadedMetric(life ? life.metric : null);
            var metric = life
                ? life.metric
                : offeredMetric(format.partPrimaryMetric(part ? part.metrics : []));
            var value = life
                ? format.lifetimeToDialog(metric, life.value, options.units())
                : null;
            var text = value === null ? "" : String(Math.round(value * 1000) / 1000);
            editor.lifetimeMetric(metric);
            editor.lifetime(text);
            loadedLife =
                life && life.saved
                    ? {metric: metric, text: text, value: life.value}
                    : null;
        }

        /**
         * Return the lifetime fields to send; an unchanged value is sent as loaded.
         *
         * @returns {Object} `lifetime` and `lifetimeMetric`.
         */
        function lifeRequest() {
            var editor = self.editor;
            var metric = editor.lifetimeMetric();
            var text = String(editor.lifetime() || "").trim();
            if (!text) {
                return {lifetime: null, lifetimeMetric: null};
            }
            if (loadedLife && loadedLife.metric === metric && loadedLife.text === text) {
                return {lifetime: loadedLife.value, lifetimeMetric: metric};
            }
            var value = format.lifetimeFromDialog(metric, text, options.units());
            // Not a number: sent as typed, the server names the error.
            return {lifetime: value === null ? text : value, lifetimeMetric: metric};
        }

        /** Typing a known name fills in its part number, if none is given yet. */
        self.suggestRef = function () {
            if (!self.editor.ref() && options.refForName) {
                self.editor.ref(options.refForName(self.editor.name()));
            }
        };

        /**
         * Build the request body from the part editor.
         *
         * @returns {Object} Part fields.
         */
        self.editorRequest = function () {
            var editor = self.editor;
            var note = options.notes
                ? options.notes.read()
                : {text: "", delta: "", html: ""};
            var data = {
                name: editor.name(),
                ref: editor.ref(),
                notes: note.text,
                notesDelta: note.delta,
                notesHtml: note.html,
                bedTypes: editor.plate()
                    ? joinBedTypes(editor.bedTypes(), editor.otherBedTypes())
                    : [],
                guides: editor.guides().map(Number),
                vendor: editor.vendor(),
                purchasedAt: format.dayInputToTimestamp(editor.purchasedOn()),
                price: moneyRequest(editor.price())
            };
            var quantity = String(editor.quantity()).trim();
            if (editor.takesQuantity() && quantity !== loadedQuantity()) {
                data.quantity = countRequest(quantity);
            }
            var spares = String(editor.spares()).trim();
            if (
                editor.takesSpares() &&
                !editor.sparesLocked() &&
                spares !== loadedSpares
            ) {
                data.spares = countRequest(spares);
            }
            Object.assign(data, lifeRequest());
            if (editor.isNew() && editor.installed()) {
                data.place = editor.place();
            }
            if (editor.placesMore()) {
                data.morePlaces = editor.morePlaces().map(function (row) {
                    return row.place();
                });
            }
            if (editor.isNew() && editor.installed()) {
                data.installedAt = options.dateToTimestamp(
                    editor.installedOn(),
                    new Date()
                );
            } else if (
                editor.installed() &&
                editor.installedOn() &&
                editor.installedOn() !== loadedInstalledOn
            ) {
                data.installedAt = format.dayInputToTimestamp(editor.installedOn());
            }
            if (editor.takesMoreDate()) {
                data.moreInstalledAt = options.dateToTimestamp(
                    editor.moreInstalledOn(),
                    new Date()
                );
            }
            return data;
        };

        // A whole number; anything else goes as typed, the server names the error.
        /**
         * Return a whole number as number, anything else as text for the server to
         * reject.
         *
         * @param {string} text - Entered text.
         * @returns {number|string} Value to send.
         */
        function countRequest(text) {
            return /^\d+$/.test(text) ? Number(text) : text;
        }

        // A price as a number; text that is none goes as typed, the server names it.
        /**
         * Return a parsed price, or the text if it cannot be parsed.
         *
         * @param {string} text - Entered text.
         * @returns {?number|string} Value to send.
         */
        function moneyRequest(text) {
            var value = format.parseMoney(text);
            return typeof value === "number" && isNaN(value) ? String(text) : value;
        }

        // Shows a date field that is filled in part, which would be saved as empty.
        /**
         * Show a date error in the dialog, if there is one.
         *
         * @param {Object} state - Dialog state.
         * @param {string} modal - Dialog id.
         * @returns {boolean} True if a date is invalid.
         */
        function hasBadDate(state, modal) {
            var message = options.dateError ? options.dateError(modal) : "";
            if (message) {
                state.errors([message]);
            }
            return Boolean(message);
        }

        /**
         * Save the part from the editor.
         *
         * @returns {?Promise} The request, or null if the input is invalid.
         */
        self.saveEditor = function () {
            if (hasBadDate(self.editor, self.EDITOR)) {
                return null;
            }
            if (self.editor.takesPieces() && piecesWanted() === null) {
                var least = self.editor.leastPieces();
                self.editor.errors([
                    fill(
                        t(
                            "The installed pieces must be a whole number from %(least)s to %(most)s."
                        ),
                        {least: least, most: least + MORE_PIECES_MAX}
                    )
                ]);
                return null;
            }
            var data = self.editorRequest();
            var promise = self.editor.isNew()
                ? options.api.create(data)
                : options.api.update(self.editor.partId(), data);
            return request(promise, self.editor, self.EDITOR);
        };

        // ~~ install, replace and move

        self.INSTALL = "install";
        self.install = {
            partId: ko.observable(null),
            // Opened from an installed part: pick the spare that replaces it.
            pickPart: ko.observable(false),
            place: ko.observable(""),
            replaces: ko.observable(null),
            replacedTo: ko.observable(RETIRED),
            moveTasks: ko.observable(true),
            // A part from stock may have been installed on a past day.
            installedOn: ko.observable(""),
            today: ko.observable(""),
            errors: ko.observableArray([]),
            saving: ko.observable(false)
        };
        self.install.part = ko.pureComputed(function () {
            return self.find(self.install.partId());
        });
        self.install.fromStock = ko.pureComputed(function () {
            var part = self.install.part();
            return Boolean(part && part.status === STOCK);
        });
        self.install.title = ko.pureComputed(function () {
            var part = self.install.part();
            if (self.install.pickPart() || !part) {
                return t("Replace part");
            }
            return fill(
                part.status === "installed" ? t("Move %(part)s") : t("Install %(part)s"),
                {part: format.partTitle(part)}
            );
        });
        self.install.spareOptions = ko.pureComputed(function () {
            // Only the spares that fit the part being replaced.
            var out = self.install.pickPart() ? self.find(self.install.replaces()) : null;
            var spares = sparesFor(self.parts(), out).map(function (part) {
                return {value: part.id, text: format.stockTitle(part, labels())};
            });
            return out && spares.length
                ? [{value: null, text: t("Pick a spare part")}].concat(spares)
                : spares;
        });
        self.install.replaceOptions = ko.pureComputed(function () {
            var place = self.install.place();
            var own = self.install.partId();
            return [{value: null, text: t("Nothing, add it")}].concat(
                self
                    .parts()
                    .filter(function (part) {
                        return (
                            part.status === "installed" &&
                            part.place === place &&
                            part.id !== own
                        );
                    })
                    .map(function (part) {
                        return {value: part.id, text: format.partTitle(part)};
                    })
            );
        });
        self.install.replacedOptions = [
            {value: RETIRED, text: t("Retire it")},
            {value: STOCK, text: t("Back to stock")}
        ];
        // Tasks follow a retired part's replacement; a part back in stock keeps them.
        self.install.replacedTo.subscribe(function (value) {
            self.install.moveTasks(value === RETIRED);
        });

        /**
         * Fill the install dialog and open it.
         *
         * @param {?number} partId - Part to install.
         * @param {string} place - Place to install it at.
         * @param {?Object} replaces - Part it replaces, if any.
         * @param {boolean} pickPart - Whether the user picks the part.
         */
        function openInstall(partId, place, replaces, pickPart) {
            var install = self.install;
            install.pickPart(pickPart);
            install.partId(partId);
            install.place(place);
            install.replaces(replaces);
            install.replacedTo(RETIRED);
            install.moveTasks(true);
            var today = options.dateInput(new Date());
            install.installedOn(today);
            install.today(today);
            install.errors([]);
            install.saving(false);
            options.modal(self.INSTALL, "show");
        }

        /** Installs a stocked part, or moves an installed one. */
        self.showInstall = function (row) {
            var part = row.part || row;
            var places = self.placeOptions();
            var place =
                part.status === "installed"
                    ? (
                          places.filter(function (option) {
                              return option.value !== part.place;
                          })[0] || {}
                      ).value || ""
                    : defaultPlace(part, places);
            openInstall(
                part.id,
                place,
                part.status === "installed"
                    ? null
                    : defaultReplaces(
                          self.parts(),
                          place,
                          part.name,
                          part.id,
                          isPlate(part)
                      ),
                false
            );
        };

        /** Replaces an installed part with a spare from stock. */
        self.showReplace = function (row) {
            var part = row.part || row;
            openInstall(namesakeSpare(self.parts(), part), part.place, part.id, true);
        };

        /**
         * Build the request body from the install dialog.
         *
         * @returns {Object} Install fields.
         */
        self.installRequest = function () {
            var install = self.install;
            var replaces = install.replaces();
            var data = {
                place: install.place(),
                replaces: replaces === null || replaces === undefined ? null : replaces
            };
            if (data.replaces !== null) {
                data.replacedTo = install.replacedTo();
                data.moveTasks = Boolean(install.moveTasks());
            }
            // Today is now; only a part from stock takes a past day.
            var since = install.fromStock()
                ? options.dateToTimestamp(install.installedOn(), new Date())
                : null;
            if (since !== null && since !== undefined) {
                data.installedAt = since;
            }
            return data;
        };

        /**
         * Install the part from the install dialog.
         *
         * @returns {?Promise} The request, or null if the input is invalid.
         */
        self.saveInstall = function () {
            if (self.install.partId() === null) {
                self.install.errors([
                    self.install.spareOptions().length
                        ? t("Pick a spare part")
                        : t("Add a spare part first.")
                ]);
                return null;
            }
            if (hasBadDate(self.install, self.INSTALL)) {
                return null;
            }
            return request(
                options.api.install(self.install.partId(), self.installRequest()),
                self.install,
                self.INSTALL
            );
        };

        // ~~ remove, retire and back to stock

        self.REMOVE = "remove";
        self.removal = {
            partId: ko.observable(null),
            to: ko.observable(STOCK),
            errors: ko.observableArray([]),
            saving: ko.observable(false)
        };
        self.removal.part = ko.pureComputed(function () {
            return self.find(self.removal.partId());
        });
        self.removal.title = ko.pureComputed(function () {
            var part = self.removal.part();
            return part ? fill(t("Remove %(part)s"), {part: format.partTitle(part)}) : "";
        });

        /**
         * Open the remove dialog for a part.
         *
         * @param {Object} row - Part row.
         */
        self.showRemove = function (row) {
            var part = row.part || row;
            self.removal.partId(part.id);
            self.removal.to(STOCK);
            self.removal.errors([]);
            self.removal.saving(false);
            options.modal(self.REMOVE, "show");
        };

        /**
         * Remove the part as chosen in the remove dialog.
         *
         * @returns {Promise} The request.
         */
        self.saveRemove = function () {
            return request(
                options.api.take(self.removal.partId(), {to: self.removal.to()}),
                self.removal,
                self.REMOVE
            );
        };

        // Retiring a spare or bringing a retired part back needs no dialog.
        /**
         * Retire a part.
         *
         * @param {Object} row - Part row.
         * @returns {Promise} The request.
         */
        self.retire = function (row) {
            var part = row.part || row;
            return request(options.api.take(part.id, {to: RETIRED}), null, null);
        };

        /**
         * Put a part back into stock.
         *
         * @param {Object} row - Part row.
         * @returns {Promise} The request.
         */
        self.restock = function (row) {
            var part = row.part || row;
            return request(options.api.take(part.id, {to: STOCK}), null, null);
        };

        /**
         * Ask for confirmation and delete a part.
         *
         * @param {Object} row - Part row.
         */
        self.deletePart = function (row) {
            var part = row.part || row;
            options.confirm({
                title: t("Delete part"),
                message: fill(
                    t(
                        "%(part)s will be deleted with what it counted. Its number is not given again; tasks on its counters stop."
                    ),
                    {part: escapeHtml(format.stockTitle(part, labels()))}
                ),
                proceed: t("Delete"),
                onproceed: function () {
                    request(options.api.remove(part.id), null, null);
                }
            });
        };

        return self;
    }

    var api = {
        NEW_PART: NEW_PART,
        taskPartId: taskPartId,
        swapOutOptions: swapOutOptions,
        swapInOptions: swapInOptions,
        defaultSwapIn: defaultSwapIn,
        defaultReplaces: defaultReplaces,
        metricsAt: metricsAt,
        defaultPlace: defaultPlace,
        nextPlace: nextPlace,
        swapRequest: swapRequest,
        splitBedTypes: splitBedTypes,
        joinBedTypes: joinBedTypes,
        createParts: createParts
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusParts = api;
    }
})(typeof window !== "undefined" ? window : null);
