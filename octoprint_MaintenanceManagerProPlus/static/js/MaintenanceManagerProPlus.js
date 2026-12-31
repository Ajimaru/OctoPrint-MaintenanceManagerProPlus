/**
 * View model for MaintenanceManagerProPlus: navbar menu, tab with the counters, the
 * schedule and the maintenance tasks, the alerts and the optional popup; plus the
 * settings view model that binds the printer setup and MQTT tabs.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */
$(function () {
    /**
     * Navbar menu, Maintenance tab, dialogs, alerts and popup.
     *
     * @constructor
     * @param {Array} parameters - settingsViewModel, loginStateViewModel,
     *     printerStateViewModel and filesViewModel.
     */
    function MaintenanceManagerProPlusViewModel(parameters) {
        var PLUGIN_ID = "MaintenanceManagerProPlus"; // the entry point name in pyproject.toml
        var TAB_ID = "#tab_plugin_" + PLUGIN_ID;
        // Sub-tabs of the Maintenance tab.
        var SCHEDULE_TAB = "#mmpp_tab_schedule";
        var TASKS_TAB = "#mmpp_tab_tasks";
        var PARTS_TAB = "#mmpp_tab_parts";
        var GUIDES_TAB = "#mmpp_tab_guides";
        var HISTORY_TAB = "#mmpp_tab_history";
        var format = MaintenanceManagerProPlusFormat;
        var notes = MaintenanceManagerProPlusNotes;
        var partsModule = MaintenanceManagerProPlusParts;
        var guidesModule = MaintenanceManagerProPlusGuides;
        var rowsModule = MaintenanceManagerProPlusRows;
        var self = this;

        self.settingsViewModel = parameters[0];
        // Checked with loggedIn: isUser only means membership in the "users" group.
        self.loginState = parameters[1];
        self.apiClient = new MaintenanceManagerProPlusAPIClient(PLUGIN_ID, BASEURL);

        // Raw values as sent by the server: seconds, millimetres, Unix timestamp.
        // Pushed every second while printing; only real changes go on to the tables.
        self.counters = rowsModule.onlyChanges(ko.observable(null));
        // The counted keys of the printer setup; null shows every counter.
        self.activeCounters = rowsModule.onlyChanges(ko.observable(null));
        // The fans of the printer setup (id, role, tool, assumed), for their names.
        self.fans = rowsModule.onlyChanges(ko.observableArray([]));
        // The air filters (id, name, place, source, ref, manual, running).
        self.filters = rowsModule.onlyChanges(ko.observableArray([]));

        /**
         * Return this plugin's settings view model.
         *
         * @returns {?Object} Plugin settings, or null before they are loaded.
         */
        self._pluginSettings = function () {
            var settings = self.settingsViewModel.settings;
            if (!settings || !settings.plugins || !settings.plugins[PLUGIN_ID]) {
                return null;
            }
            return settings.plugins[PLUGIN_ID];
        };

        /**
         * Return a plugin setting value.
         *
         * @param {string} name - Setting name.
         * @param {*} fallback - Value used when the setting is missing or empty.
         * @returns {*} The value.
         */
        self._setting = function (name, fallback) {
            var settings = self._pluginSettings();
            return settings && settings[name] ? settings[name]() : fallback;
        };

        /**
         * Return OctoPrint's UI locale, if set.
         *
         * @returns {string|undefined} Locale tag.
         */
        self._locale = function () {
            return typeof LOCALE !== "undefined" && LOCALE ? LOCALE : undefined;
        };

        // The picked display units; "auto" (times: "dhms" or "hms") picks per value.
        // A function, not a computed: read inside the computeds that format, it makes
        // them follow the settings once those are loaded.
        /**
         * Return the unit preferences from the settings.
         *
         * @returns {Object} Units by measure.
         */
        self.units = function () {
            return {
                distance: self._setting("distanceUnit", "auto"),
                extrusion: self._setting("extrusionUnit", "auto"),
                time: self._setting("timeUnit", "dhms")
            };
        };

        self.labels = {
            printTime: gettext("Print time"),
            powerOnTime: gettext("Power-on time"),
            prints: gettext("Prints"),
            bedHeater: gettext("Bed heater"),
            hotendHeater: gettext("Hotend heater"),
            chamberHeater: gettext("Chamber heater"),
            partFan: gettext("Part cooling fan"),
            hotendFan: gettext("Hotend fan"),
            auxFan: gettext("Auxiliary fan"),
            chamberFan: gettext("Chamber fan"),
            fan: gettext("Fan"),
            axisX: gettext("X axis"),
            axisY: gettext("Y axis"),
            axisZ: gettext("Z axis"),
            motor: gettext("Motor"),
            extruder: gettext("Extruder"),
            toolChanges: gettext("Tool changes"),
            filamentChanges: gettext("Filament changes"),
            airFilter: gettext("Air filter"),
            removedFilter: gettext("Deleted air filter"),
            counterOff: gettext("Counter off"),
            days: gettext("Days"),
            noCounter: gettext("None (days only)"),
            rateRecent: gettext("Ø %(amount)s per day, last %(days)s days"),
            rateLifetime: gettext("Ø %(amount)s per day since tracking started"),
            left: gettext("%(amount)s left"),
            removedPart: gettext("Deleted part"),
            metrics: {
                printTime: gettext("Print time"),
                prints: gettext("Prints"),
                heaterTime: gettext("Heater time"),
                extrusion: gettext("Extrusion"),
                travel: gettext("Travel"),
                fanTime: gettext("Fan time"),
                toolChanges: gettext("Tool changes"),
                filamentChanges: gettext("Filament changes")
            },
            places: {
                printer: gettext("Whole printer"),
                toolHead: gettext("Tool head"),
                bed: gettext("Bed"),
                chamber: gettext("Heated chamber"),
                filamentChanger: gettext("Filament changer")
            },
            statuses: {
                installed: gettext("Installed"),
                stock: gettext("In stock"),
                retired: gettext("Retired")
            },
            // Where a part went at the end of an install period.
            history: {
                toStock: gettext("→ stock"),
                toRetired: gettext("→ retired"),
                moved: gettext("→ moved"),
                forPart: gettext("for %(part)s")
            },
            inStock: gettext("%(count)s in stock"),
            // Unused spares of an installed part.
            spares: {
                one: gettext("1 spare in stock"),
                many: gettext("%(count)s spares in stock")
            },
            // Price and expected life of a part.
            cost: {
                each: gettext("%(price)s each"),
                wear: gettext("%(used)s used · %(left)s left")
            }
        };

        // The labels with the fans, air filters and tracked parts, which name their counters.
        self.formatLabels = rowsModule.onlyChanges(
            ko.pureComputed(function () {
                return _.extend({}, self.labels, {
                    fans: self.fans(),
                    filters: self.filters(),
                    parts: self.parts ? self.parts.names() : []
                });
            })
        );

        // Rows of the navbar menu and the popup.
        var NAVBAR_ROWS = {
            key: function (row) {
                return row.label;
            },
            live: ["text"]
        };
        self.rows = rowsModule.keptRows(ko, NAVBAR_ROWS, function () {
            return format.counterRows(self.counters(), {
                labels: self.formatLabels(),
                locale: self._locale(),
                units: self.units(),
                active: self.activeCounters()
            });
        });

        self.trackingSince = ko.pureComputed(function () {
            var counters = self.counters();
            if (!counters || !counters.trackingStarted) {
                return "-";
            }
            return formatDate(counters.trackingStarted);
        });

        // ~~ job and trip counters

        // The job (null before the first print) and the trips "a" and "b", as sent by the server.
        self.trips = rowsModule.onlyChanges(ko.observable(null));

        var COUNTER_ROWS = {
            key: function (row) {
                return row.label;
            },
            lists: {
                cells: {
                    key: function (cell) {
                        return cell.column;
                    },
                    live: ["text"]
                }
            }
        };
        self.tableRows = rowsModule.keptRows(ko, COUNTER_ROWS, function () {
            var rows = format.counterTable(self.counters(), self.trips(), {
                labels: self.formatLabels(),
                locale: self._locale(),
                units: self.units(),
                active: self.activeCounters()
            });
            rows.forEach(function (row) {
                row.cells = row.cells.map(function (text, index) {
                    return {column: index, text: text};
                });
            });
            return rows;
        });

        // Column heads of the counter table: name, since when, and a reset for the trips.
        var COUNTER_COLUMNS = {
            key: function (column) {
                return column.key;
            }
        };
        self.counterColumns = rowsModule.keptRows(ko, COUNTER_COLUMNS, function () {
            return format.counterColumns(self.counters(), self.trips(), {
                texts: {
                    lifetime: gettext("Lifetime"),
                    currentJob: gettext("Current job"),
                    lastJob: gettext("Last job"),
                    tripA: gettext("Trip A"),
                    tripB: gettext("Trip B"),
                    since: gettext("since %(date)s"),
                    ended: gettext("ended %(date)s"),
                    noJob: gettext("No print yet"),
                    reset: gettext("Reset %(name)s")
                },
                sprintf: _.sprintf,
                dateText: self._dateText,
                dateTitle: formatDate
            });
        });

        /**
         * Asks, then starts a trip from zero (permission Manage maintenance).
         *
         * @param {Object} column - Trip column of the counter table.
         */
        self.resetTrip = function (column) {
            showConfirmationDialog({
                title: gettext("Reset trip counter"),
                message: _.escape(
                    _.sprintf(
                        gettext(
                            "%(name)s will count from zero again. The lifetime counters, the job and the maintenance tasks stay as they are."
                        ),
                        {name: column.title}
                    )
                ),
                proceed: gettext("Reset"),
                onproceed: function () {
                    self.apiClient
                        .resetTrip(column.key)
                        .done(function (data) {
                            if (data && data.trips) {
                                self.trips(data.trips);
                            }
                        })
                        .fail(function (jqXHR) {
                            self._notifyError(jqXHR, gettext("Trip counters"));
                        });
                }
            });
        };

        /**
         * Switches an air filter run by hand (permission Manage maintenance).
         *
         * @param {Object} row - Counter row of the filter.
         */
        self.toggleFilter = function (row) {
            if (!row || row.manual === null || !self.canManage()) {
                return;
            }
            self.apiClient
                .setFilterManual(row.filterId, !row.manual)
                .done(function (data) {
                    if (data && data.filters) {
                        self.filters(data.filters);
                    }
                })
                .fail(function (jqXHR) {
                    self._notifyError(jqXHR, gettext("Air filter"));
                });
        };

        /**
         * Return the tooltip of an air filter's switch.
         *
         * @param {Object} row - Counter row of the filter.
         * @returns {string} Tooltip.
         */
        self.filterSwitchTitle = function (row) {
            return row.manual
                ? gettext("Running: click to switch off")
                : gettext("Off: click to switch on");
        };

        // ~~ database

        var DATABASE = MaintenanceManagerProPlusDatabase;
        // Last copy result seen in this browser (its time), so it pops up once.
        var COPY_RESULT_SEEN_KEY = "MaintenanceManagerProPlus.copyResultSeen";
        // As sent by the server: the database in use and its state.
        self.databaseStatus = ko.observable(null);
        self.databaseNotice = ko.pureComputed(function () {
            return DATABASE.statusNotice(self.databaseStatus(), gettext);
        });
        self._databaseNoticeShown = "";
        self._restartNoticeShown = false;

        /**
         * Take the database status from a server response or push.
         *
         * @param {Object} [database] - Database status; ignored when undefined.
         */
        self._applyDatabase = function (database) {
            if (database === undefined) {
                return;
            }
            self.databaseStatus(database || null);
            if (!database || !self.loginState.loggedIn()) {
                return;
            }
            var key = DATABASE.noticeKey(database);
            if (key && key !== self._databaseNoticeShown) {
                var notice = DATABASE.statusNotice(database, gettext);
                new PNotify({
                    title: notice.title,
                    text: _.escape(notice.text),
                    type: notice.level === "error" ? "error" : "notice",
                    hide: false
                });
            }
            self._databaseNoticeShown = key;
            if (database.restartRequired && !self._restartNoticeShown) {
                self._restartNoticeShown = true;
                new PNotify({
                    title: gettext("Restart needed"),
                    text: _.escape(
                        gettext(
                            "The database settings of Maintenance Manager Pro Plus apply after a restart of OctoPrint."
                        )
                    ),
                    type: "notice",
                    hide: false
                });
            }
            self._showCopyResult(database.copyResult);
        };

        /**
         * Show the result of a database copy once per copy.
         *
         * @param {?Object} result - Copy result with its time.
         */
        self._showCopyResult = function (result) {
            if (!result || !result.at) {
                return;
            }
            try {
                if (
                    window.localStorage.getItem(COPY_RESULT_SEEN_KEY) ===
                    String(result.at)
                ) {
                    return;
                }
                window.localStorage.setItem(COPY_RESULT_SEEN_KEY, String(result.at));
            } catch (error) {
                // Without storage it shows on every page load, which is acceptable.
            }
            new PNotify({
                title: gettext("Copy of the local data"),
                text: _.escape(DATABASE.copyText(result, gettext)),
                type: result.success ? "success" : "error",
                hide: !!result.success
            });
        };

        // ~~ maintenance mode

        // As sent by the server: active, since (last switch, Unix time) and user.
        self.maintenanceMode = ko.observable({active: false, since: null, user: null});
        self.maintenanceSwitching = ko.observable(false);
        self.maintenanceActive = ko.pureComputed(function () {
            return self.maintenanceMode().active;
        });

        /**
         * Take a maintenance mode state from the server.
         *
         * @param {?Object} mode - Mode with \`active\`, since and user.
         */
        self._applyMaintenanceMode = function (mode) {
            if (mode && (mode.active === null || typeof mode.active === "boolean")) {
                self.maintenanceMode(mode);
            }
        };

        // "since 7.12.2026 14:02 (robby)"; empty while off.
        self.maintenanceSince = ko.pureComputed(function () {
            var mode = self.maintenanceMode();
            if (!mode.active || !mode.since) {
                return "";
            }
            var since = _.sprintf(gettext("since %(date)s"), {
                date: formatDate(mode.since)
            });
            return mode.user ? since + " (" + mode.user + ")" : since;
        });

        self.maintenanceButtonText = ko.pureComputed(function () {
            return self.maintenanceActive()
                ? gettext("Turn off")
                : gettext("Turn on maintenance mode");
        });

        /**
         * Switches the maintenance mode (permission Manage maintenance).
         *
         * @param {boolean} on - Block loading files and print starts.
         * @param {boolean} [unload] - Take a loaded file out first.
         * @returns {Promise} Request, resolved once the new state is applied.
         */
        self.setMaintenanceMode = function (on, unload) {
            self.maintenanceSwitching(true);
            return self.apiClient
                .setMaintenanceMode(on, unload)
                .done(function (data) {
                    self._applyMaintenanceMode(data && data.maintenanceMode);
                })
                .fail(function (jqXHR) {
                    var job =
                        jqXHR.status === 409 &&
                        jqXHR.responseJSON &&
                        jqXHR.responseJSON.job;
                    if (job) {
                        self._showJobLoadedDialog(job, unload);
                    } else {
                        self._notifyError(jqXHR, gettext("Maintenance mode"));
                    }
                })
                .always(function () {
                    self.maintenanceSwitching(false);
                });
        };

        /** Why a job keeps the maintenance mode off; escaped. */
        self._jobLoadedText = function (job) {
            return job.printing
                ? _.escape(
                      gettext(
                          "A print is running or paused. Finish or cancel it before turning the maintenance mode on."
                      )
                  )
                : _.sprintf(
                      _.escape(gettext('The file "%(file)s" is loaded for printing.')),
                      {file: _.escape(job.file || "?")}
                  );
        };

        // A loaded file can be taken out right here, as OctoPrint has no button for it.
        /**
         * Explain that the maintenance mode stays off while a job is loaded.
         *
         * @param {Object} job - The loaded job.
         * @param {boolean} unloadTried - Whether unloading the job was already tried.
         */
        self._showJobLoadedDialog = function (job, unloadTried) {
            var title = gettext("Maintenance mode stays off");
            var text = self._jobLoadedText(job);
            if (job.printing || unloadTried) {
                if (!job.printing) {
                    text +=
                        " " +
                        _.escape(
                            gettext(
                                "It could not be unloaded. Disconnect the printer, then turn the maintenance mode on."
                            )
                        );
                }
                showMessageDialog({title: title, message: text, nofade: true});
                return;
            }
            showConfirmationDialog({
                title: title,
                html:
                    "<p>" +
                    text +
                    "</p><p>" +
                    _.escape(gettext("Unload it and turn the maintenance mode on?")) +
                    "</p>",
                cancel: gettext("Cancel"),
                proceed: gettext("Unload and turn on"),
                proceedClass: "warning",
                nofade: true,
                onproceed: function () {
                    self.setMaintenanceMode(true, true);
                }
            });
        };

        /** Switch the maintenance mode on or off, if the user may manage it. */
        self.toggleMaintenanceMode = function () {
            if (!self.canManage() || self.maintenanceSwitching()) {
                return;
            }
            self.setMaintenanceMode(!self.maintenanceActive());
        };

        /**
         * Greys out OctoPrint's load and print buttons while the maintenance mode is on.
         * Wrapped before binding, so the buttons bind the wrappers; another plugin's
         * onBeforePrintStart dialog could otherwise come first and hide ours.
         *
         * @param {Object} printerState - OctoPrint's printerStateViewModel.
         * @param {Object} files - OctoPrint's filesViewModel.
         */
        self._guardPrintButtons = function (printerState, files) {
            if (printerState && ko.isObservable(printerState.enablePrint)) {
                var enablePrint = printerState.enablePrint;
                printerState.enablePrint = ko.pureComputed(function () {
                    return enablePrint() && self.maintenanceActive() === false;
                });
            }
            if (printerState && ko.isObservable(printerState.titlePrintButton)) {
                // OctoPrint sets the title itself, so writes go to its observable.
                var title = printerState.titlePrintButton;
                printerState.titlePrintButton = ko.pureComputed({
                    read: function () {
                        if (self.maintenanceActive() === null) {
                            return gettext(
                                "Loading files and print starts are blocked: maintenance mode status is unavailable."
                            );
                        }
                        return self.maintenanceActive()
                            ? gettext(
                                  "Maintenance mode is on: loading files and print starts are blocked."
                              )
                            : title();
                    },
                    write: title
                });
            }
            ["enableSelect", "enablePrint", "enableSelectAndPrint"].forEach(
                function (name) {
                    if (files && typeof files[name] === "function") {
                        var enable = files[name];
                        files[name] = function () {
                            return (
                                self.maintenanceActive() === false &&
                                enable.apply(files, arguments)
                            );
                        };
                    }
                }
            );
        };
        self._guardPrintButtons(parameters[2], parameters[3]);

        // ~~ maintenance tasks

        // Tasks as sent by the server, each with its due state.
        self.tasks = ko.observableArray([]);
        self.availableCounters = ko.observableArray([]);
        self.canManage = ko.observable(false);
        // The latest log entries, newest first: what parts were used, for suggestions.
        self.history = ko.observableArray([]);
        self.HISTORY_LIMIT = 500;

        // Only the task's state moves on by itself; the table shows it as status and parts.
        // What else it shows of the task is in "shown", so a change replaces the row.
        var TASK_ROWS = {
            key: function (row) {
                return row.id;
            },
            quiet: ["task"],
            lists: {
                parts: {
                    key: function (part) {
                        return part.kind;
                    },
                    live: ["text", "percent"],
                    quiet: ["progress"]
                }
            }
        };
        // Search text of the task list.
        self.taskQuery = ko.observable("");
        /**
         * Check a task row against the search text.
         *
         * @param {Object} row - Task row.
         * @returns {boolean} True if the row matches.
         */
        self._taskFound = function (row) {
            var texts = [row.name, row.notes].concat(
                _.map(row.parts, "label"),
                _.map(row.task.parts || [], "name"),
                _.map(row.task.parts || [], "ref"),
                self._guideTitles(row.task.guides)
            );
            return rowsModule.matches(self.taskQuery(), texts);
        };
        self.taskRows = rowsModule.keptRows(ko, TASK_ROWS, function () {
            var rows = format
                .taskRows(self.tasks(), {
                    labels: self.formatLabels(),
                    locale: self._locale(),
                    units: self.units(),
                    counters: self.availableCounters()
                })
                .filter(self._taskFound);
            rows.forEach(function (row) {
                row.shown = [row.task.alerts, row.task.since, row.task.guides];
            });
            // Most urgent first; tasks without a known progress last.
            return rows.sort(function (a, b) {
                var pa =
                    a.task.state && a.task.state.progress !== null
                        ? a.task.state.progress
                        : -1;
                var pb =
                    b.task.state && b.task.state.progress !== null
                        ? b.task.state.progress
                        : -1;
                return pb - pa || a.name.localeCompare(b.name);
            });
        });

        self.taskStatus = ko.pureComputed(function () {
            return format.worstStatus(self.tasks());
        });
        self.dueCount = ko.pureComputed(function () {
            return format.countStatus(self.tasks(), "due");
        });
        self.soonCount = ko.pureComputed(function () {
            return format.countStatus(self.tasks(), "soon");
        });
        self.dueText = ko.pureComputed(function () {
            var count = self.dueCount();
            return count === 1
                ? gettext("1 task due")
                : _.sprintf(gettext("%(count)d tasks due"), {count: count});
        });
        self.soonText = ko.pureComputed(function () {
            var count = self.soonCount();
            return count === 1
                ? gettext("1 task due soon")
                : _.sprintf(gettext("%(count)d tasks due soon"), {count: count});
        });

        // ~~ task history sub-tab: one page of entries, filtered on the server

        // The page size this browser picked; storage may be blocked.
        var HISTORY_PAGE_SIZE_KEY = PLUGIN_ID + ".historyPageSize";
        /**
         * Return the history page size stored in the browser, or the default.
         *
         * @returns {number} Page size.
         */
        self._loadHistoryPageSize = function () {
            try {
                var size = Number(window.localStorage.getItem(HISTORY_PAGE_SIZE_KEY));
                if ([25, 50, 100].indexOf(size) >= 0) {
                    return size;
                }
            } catch (ignored) {
                // The default then.
            }
            return 25;
        };
        /**
         * Store the history page size in the browser.
         *
         * @param {number} size - Page size.
         */
        self._storeHistoryPageSize = function (size) {
            try {
                window.localStorage.setItem(HISTORY_PAGE_SIZE_KEY, String(size));
            } catch (ignored) {
                // Kept for this page only.
            }
        };

        self.historyPage = ko.observableArray([]);
        self.historyTotal = ko.observable(0);
        self.historyOffset = ko.observable(0);
        self.historyLoaded = ko.observable(false);
        // Filter options (one per logged task), entries that can repeat their task,
        // and the counters the whole log names (for the export columns).
        self.historyTasks = ko.observableArray([]);
        self.historyRepeatable = ko.observable({});
        self.historyCounterKeys = ko.observableArray([]);
        self.historyQuery = ko.observable("").extend({
            rateLimit: {timeout: 300, method: "notifyWhenChangesStop"}
        });
        self.historyTask = ko.observable("");
        // Dates as <input type="date"> gives them (yyyy-mm-dd), both days included.
        self.historyFrom = ko.observable("");
        self.historyTo = ko.observable("");
        self.HISTORY_PAGE_SIZES = [25, 50, 100];
        self.historyPageSize = ko.observable(self._loadHistoryPageSize());
        self.historyExporting = ko.observable(false);

        self.historyFilterOptions = ko.pureComputed(function () {
            return [{value: "", text: gettext("All tasks")}].concat(
                self.historyTasks().map(function (task) {
                    return {value: task.key, text: task.name};
                })
            );
        });
        self.historyFiltered = ko.pureComputed(function () {
            return Boolean(
                self.historyQuery().trim() ||
                self.historyTask() ||
                self.historyFrom() ||
                self.historyTo()
            );
        });
        self.historySpanError = ko.pureComputed(function () {
            var span = self._historySpan();
            return span.from !== null && span.to !== null && span.to <= span.from;
        });
        self.historyRangeText = ko.pureComputed(function () {
            var total = self.historyTotal();
            var first = Math.min(total, self.historyOffset() + 1);
            var last = Math.min(total, self.historyOffset() + self.historyPage().length);
            return _.sprintf(gettext("%(first)d–%(last)d of %(total)d"), {
                first: first,
                last: last,
                total: total
            });
        });
        self.historyHasPrevious = ko.pureComputed(function () {
            return self.historyOffset() > 0;
        });
        self.historyHasNext = ko.pureComputed(function () {
            return self.historyOffset() + self.historyPage().length < self.historyTotal();
        });
        // Part names and numbers of the tasks, the history and the tracked parts,
        // offered while typing a part.
        self.partNames = ko.pureComputed(function () {
            return format.partNames(self.tasks(), self.history(), self.parts.parts());
        });
        self.partRefs = ko.pureComputed(function () {
            return format.partRefs(self.tasks(), self.history(), self.parts.parts());
        });
        self.partVendors = ko.pureComputed(function () {
            return format.partSuggestions("vendor", [], [], self.parts.parts());
        });
        /**
         * Return the part reference last used for a part name.
         *
         * @param {string} name - Part name.
         * @returns {string} Reference, or an empty string.
         */
        self._refForName = function (name) {
            return format.refForName(
                name,
                self.tasks(),
                self.history(),
                self.parts.parts()
            );
        };
        self.historyRows = ko.pureComputed(function () {
            var options = {
                labels: self.formatLabels(),
                locale: self._locale(),
                units: self.units(),
                counters: self.availableCounters(),
                tasks: self.tasks()
            };
            options.repeatable = self.historyRepeatable();
            return format.historyRows(self.historyPage(), options).map(function (row) {
                row.date = row.doneAt ? formatDate(row.doneAt) : "-";
                return row;
            });
        });

        /**
         * Date and time of a Unix timestamp, `-` without one.
         *
         * @param {?number} timestamp - Unix timestamp.
         * @returns {string} Text.
         */
        self.formatSince = function (timestamp) {
            return timestamp ? formatDate(timestamp) : "-";
        };

        /**
         * Take tasks and available counters from a server response.
         *
         * @param {Object} data - Response with the tasks.
         */
        self._applyTasks = function (data) {
            if (!data) {
                return;
            }
            if (data.tasks) {
                self.tasks(data.tasks);
            }
            if (data.availableCounters) {
                self.availableCounters(data.availableCounters);
            }
            if (data.canManage !== undefined) {
                self.canManage(data.canManage);
            }
        };

        /** Loads the tasks and shows alerts this browser has not seen yet. */
        self.loadTasks = function () {
            self.apiClient.callTasks().done(function (data) {
                self._applyTasks(data);
                self._catchUpAlerts();
            });
        };

        /** Loads the shown history page and the latest entries for the suggestions. */
        self.loadHistory = function () {
            self.loadHistoryPage();
            self.apiClient.callLog({limit: self.HISTORY_LIMIT}).done(function (data) {
                if (data && data.log) {
                    self.history(data.log);
                }
            });
        };

        /**
         * The day span of the date filter as Unix timestamps (local midnight), the
         * end day included; null where a date is missing.
         *
         * @returns {{from: ?number, to: ?number}} Span.
         */
        self._historySpan = function () {
            /**
             * Return local midnight of a date input value as Unix timestamp.
             *
             * @param {string} text - Date as YYYY-MM-DD.
             * @param {boolean} next - Use the following day.
             * @returns {?number} Timestamp, or null for no valid date.
             */
            var day = function (text, next) {
                var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text || "");
                if (!match) {
                    return null;
                }
                var date = new Date(
                    Number(match[1]),
                    Number(match[2]) - 1,
                    Number(match[3]) + (next ? 1 : 0)
                );
                return date.getTime() / 1000;
            };
            return {
                from: day(self.historyFrom(), false),
                to: day(self.historyTo(), true)
            };
        };

        /** The filter of the history as the server takes it. */
        self._historyFilter = function () {
            var span = self._historySpan();
            var filter = {};
            if (self.historyQuery().trim()) {
                filter.q = self.historyQuery().trim();
            }
            if (self.historyTask()) {
                filter.task = self.historyTask();
            }
            if (span.from !== null) {
                filter.from = span.from;
            }
            if (span.to !== null) {
                filter.to = span.to;
            }
            return filter;
        };

        // Answers to older requests are dropped when the filter changed meanwhile.
        self._historyRequest = 0;

        /** Loads the history page at historyOffset with the current filter. */
        self.loadHistoryPage = function () {
            if (self.historySpanError()) {
                return;
            }
            var request = ++self._historyRequest;
            var params = _.extend(self._historyFilter(), {
                limit: self.historyPageSize(),
                offset: self.historyOffset()
            });
            self.apiClient
                .callLog(params)
                .done(function (data) {
                    if (request !== self._historyRequest || !data || !data.log) {
                        return;
                    }
                    // A page past the end (entries deleted elsewhere) goes back one.
                    if (!data.log.length && data.total && self.historyOffset() > 0) {
                        self.historyOffset(
                            Math.max(0, self.historyOffset() - self.historyPageSize())
                        );
                        self.loadHistoryPage();
                        return;
                    }
                    self.historyPage(data.log);
                    self.historyTotal(data.total || 0);
                    self.historyTasks(data.tasks || []);
                    self.historyRepeatable(data.repeatable || {});
                    self.historyCounterKeys(data.counterKeys || []);
                    self.historyLoaded(true);
                })
                .fail(function (jqXHR) {
                    if (request === self._historyRequest) {
                        self._notifyError(jqXHR, gettext("Task history"));
                    }
                });
        };

        /** Go back to the first history page and reload it. */
        self._historyFilterChanged = function () {
            self.historyOffset(0);
            self.loadHistoryPage();
        };
        [
            self.historyQuery,
            self.historyTask,
            self.historyFrom,
            self.historyTo,
            self.historyPageSize
        ].forEach(function (observable) {
            observable.subscribe(self._historyFilterChanged);
        });
        self.historyPageSize.subscribe(function (size) {
            self._storeHistoryPageSize(size);
        });

        /** Show the previous history page. */
        self.historyPrevious = function () {
            self.historyOffset(
                Math.max(0, self.historyOffset() - self.historyPageSize())
            );
            self.loadHistoryPage();
        };
        /** Show the next history page. */
        self.historyNext = function () {
            self.historyOffset(self.historyOffset() + self.historyPageSize());
            self.loadHistoryPage();
        };
        /** Clear the history filter. */
        self.resetHistoryFilter = function () {
            self.historyQuery("");
            self.historyTask("");
            self.historyFrom("");
            self.historyTo("");
        };

        /** What the history export is filtered by, for the file's subtitle. */
        self._historyFilterText = function () {
            var texts = [];
            var query = self.historyQuery().trim();
            if (query) {
                texts.push(_.sprintf(gettext("Search: %(text)s"), {text: query}));
            }
            var task = self.historyFilterOptions().filter(function (option) {
                return option.value && option.value === self.historyTask();
            })[0];
            if (task) {
                texts.push(_.sprintf(gettext("Task: %(name)s"), {name: task.text}));
            }
            if (self.historyFrom() || self.historyTo()) {
                texts.push(
                    (self.historyFrom() || "…") + " – " + (self.historyTo() || "…")
                );
            }
            return texts.join(" · ");
        };

        /**
         * Downloads the filtered history (all pages) as a CSV, XLSX or PDF file.
         *
         * @param {string} fileFormat - "csv", "xlsx" or "pdf".
         */
        self.exportHistory = function (fileFormat) {
            if (self.historyExporting() || self.historySpanError()) {
                return;
            }
            var body = _.extend(self._historyFilter(), {
                format: fileFormat,
                texts: {
                    date: gettext("Date"),
                    task: gettext("Task"),
                    oneTime: gettext("One-time"),
                    counter: gettext("Counter"),
                    used: gettext("Used"),
                    unit: gettext("Unit"),
                    days: gettext("Days"),
                    parts: gettext("Parts"),
                    swap: gettext("Part swap"),
                    user: gettext("Done by"),
                    note: gettext("Note"),
                    yes: gettext("yes"),
                    no: gettext("no"),
                    title: gettext("Maintenance history"),
                    filter: self._historyFilterText(),
                    generated: gettext("Generated")
                },
                counters: format.exportCounters(self.historyCounterKeys(), {
                    labels: self.formatLabels(),
                    units: self.units(),
                    counters: self.availableCounters()
                })
            });
            self.historyExporting(true);
            self.apiClient
                .exportLog(body)
                .then(function (file) {
                    var link = document.createElement("a");
                    var href = URL.createObjectURL(file.blob);
                    link.href = href;
                    link.download = file.name;
                    document.body.appendChild(link);
                    link.click();
                    link.remove();
                    setTimeout(function () {
                        URL.revokeObjectURL(href);
                    }, 1000);
                })
                .catch(function (error) {
                    new PNotify({
                        title: gettext("Task history"),
                        text: _.escape(
                            (error && error.message) ||
                                gettext("The request failed, please try again.")
                        ),
                        type: "error",
                        hide: true
                    });
                })
                .then(function () {
                    self.historyExporting(false);
                });
        };

        /**
         * Return the error messages of a failed request.
         *
         * @param {Object} jqXHR - Failed request.
         * @returns {Array<string>} Error messages.
         */
        self._errorMessages = function (jqXHR) {
            var body = jqXHR && jqXHR.responseJSON;
            if (body && body.errors && body.errors.length) {
                return body.errors;
            }
            if (jqXHR && jqXHR.status === 403) {
                return [gettext("You are not allowed to manage maintenance tasks.")];
            }
            return [gettext("The request failed, please try again.")];
        };

        // ~~ tracked parts (sub-tab Parts)

        /** Names the first shown date field of a dialog without a usable day, or "". */
        self._dateError = function (dialog) {
            var field = $(dialog)
                .find('input[type="date"]:visible')
                .filter(function () {
                    return format.isBadDateInput(this.value, this.validity.badInput);
                })[0];
            return field
                ? _.sprintf(
                      gettext(
                          "%(field)s: this date is not complete or does not exist. Check day, month and the year with four digits."
                      ),
                      {
                          field: $('label[for="' + field.id + '"]')
                              .text()
                              .trim()
                      }
                  )
                : "";
        };

        var PART_DIALOGS = {
            editor: "#mmpp_part_dialog",
            install: "#mmpp_install_dialog",
            remove: "#mmpp_remove_dialog"
        };

        self.parts = partsModule.createParts(ko, {
            format: format,
            rows: rowsModule,
            gettext: gettext,
            labels: function () {
                return self.formatLabels();
            },
            units: self.units,
            locale: self._locale,
            currency: function () {
                return self._setting("currencySymbol", "");
            },
            // The interval of a task counting on the part, to suggest its expected life.
            taskLife: function (partId) {
                var found = null;
                self.tasks().forEach(function (task) {
                    var key = format.parsePartKey(task.counter);
                    if (
                        !found &&
                        key &&
                        key.id === partId &&
                        typeof task.interval === "number" &&
                        task.interval > 0
                    ) {
                        found = {metric: key.metric, value: task.interval};
                    }
                });
                return found;
            },
            // The day is enough; the table is narrow.
            dateText: function (timestamp) {
                return self._dateText(timestamp);
            },
            dateInput: format.dateInputValue,
            dateToTimestamp: format.dateInputToTimestamp,
            dateError: function (name) {
                return self._dateError(PART_DIALOGS[name]);
            },
            refForName: function (name) {
                return self._refForName(name);
            },
            guideTitles: function (ids) {
                return self._guideTitles(ids);
            },
            errorMessages: function (jqXHR) {
                return self._errorMessages(jqXHR);
            },
            notifyError: function (jqXHR) {
                self._notifyError(jqXHR, gettext("Tracked parts"));
            },
            confirm: showConfirmationDialog,
            modal: function (name, action) {
                $(PART_DIALOGS[name]).modal(action);
            },
            notes: {
                load: function (text, delta) {
                    if (self._partNotes) {
                        notes.load(self._partNotes, text || "", delta || "");
                    }
                },
                read: function () {
                    return self._partNotes
                        ? notes.read(self._partNotes)
                        : {text: "", delta: "", html: ""};
                }
            },
            changed: function () {
                // Part counters come and go with the parts.
                self.loadTasks();
            },
            api: {
                list: function () {
                    return self.apiClient.callParts();
                },
                create: function (data) {
                    return self.apiClient.createPart(data);
                },
                update: function (partId, data) {
                    return self.apiClient.updatePart(partId, data);
                },
                remove: function (partId) {
                    return self.apiClient.deletePart(partId);
                },
                install: function (partId, data) {
                    return self.apiClient.installPart(partId, data);
                },
                take: function (partId, data) {
                    return self.apiClient.removePart(partId, data);
                }
            }
        });

        // ~~ guides (sub-tab Guides)

        var GUIDE_DIALOGS = {
            editor: "#mmpp_guide_dialog"
        };

        self.guides = guidesModule.createGuides(ko, {
            gettext: gettext,
            rows: rowsModule,
            tasks: function () {
                return self.tasks();
            },
            parts: function () {
                return self.parts.parts();
            },
            errorMessages: function (jqXHR) {
                return self._errorMessages(jqXHR);
            },
            notifyError: function (jqXHR) {
                self._notifyError(jqXHR, gettext("Guides"));
            },
            confirm: showConfirmationDialog,
            modal: function (name, action) {
                $(GUIDE_DIALOGS[name]).modal(action);
            },
            notes: {
                load: function (text, delta) {
                    if (self._guideNotes) {
                        notes.load(self._guideNotes, text || "", delta || "");
                    }
                },
                read: function () {
                    return self._guideNotes
                        ? notes.read(self._guideNotes)
                        : {text: "", delta: "", html: ""};
                }
            },
            changed: function () {
                // A deleted guide leaves the tasks and parts that linked to it.
                self.loadTasks();
                self.parts.load();
            },
            api: {
                list: function () {
                    return self.apiClient.callGuides();
                },
                create: function (data) {
                    return self.apiClient.createGuide(data);
                },
                update: function (guideId, data) {
                    return self.apiClient.updateGuide(guideId, data);
                },
                remove: function (guideId) {
                    return self.apiClient.deleteGuide(guideId);
                }
            }
        });

        /** The guide links of a task, a part or an alert entry's task. */
        self.guideLinks = function (ids) {
            return self.guides.linksFor(ids);
        };

        /** The titles of the guides a task or part shows, for the search. */
        self._guideTitles = function (ids) {
            return _.map(self.guides.linksFor(ids), "title");
        };

        /**
         * Return the HTML links to the guides of a task.
         *
         * @param {number} taskId - Task id.
         * @returns {string} HTML.
         */
        self._guideLinksHtml = function (taskId) {
            var task = _.find(self.tasks(), function (item) {
                return item.id === taskId;
            });
            var links = task ? self.guides.linksFor(task.guides) : [];
            return links.length
                ? '<div class="mmpp-guide-links">' +
                      guidesModule.linksHtml(links, _.escape) +
                      "</div>"
                : "";
        };

        // ~~ part lists of the task and done dialogs

        /**
         * One row of a part list; every row has every bound field.
         *
         * @param {Object} [part] - Part with `name`, `quantity` and `ref`.
         * @returns {Object} Row with observables.
         */
        self.partRow = function (part) {
            var row = {
                quantity: ko.observable(
                    part && typeof part.quantity === "number"
                        ? String(Math.round(part.quantity * 1000) / 1000)
                        : "1"
                ),
                name: ko.observable(part ? part.name || "" : ""),
                ref: ko.observable(part ? part.ref || "" : ""),
                used: ko.observable(true)
            };
            row.link = ko.pureComputed(function () {
                return format.partLink(row.ref());
            });
            return row;
        };

        /** The plain values of part rows, as format.cleanParts takes them. */
        self.partValues = function (rows) {
            return rows.map(function (row) {
                return {
                    quantity: row.quantity(),
                    name: row.name(),
                    ref: row.ref(),
                    used: row.used()
                };
            });
        };

        // ~~ task dialog (add and edit)

        self.TASK_DIALOG = "#mmpp_task_dialog";
        self.editor = {
            taskId: ko.observable(null),
            name: ko.observable(""),
            counter: ko.observable(""),
            interval: ko.observable(""),
            intervalDays: ko.observable(""),
            durationMinutes: ko.observable(""),
            parts: ko.observableArray([]),
            guides: ko.observableArray([]),
            recurring: ko.observable(true),
            alerts: ko.observable(true),
            lastDone: ko.observable(""),
            errors: ko.observableArray([]),
            saving: ko.observable(false),
            // The interval as loaded, kept when it is saved unchanged, so converting
            // to a display unit and back never shifts it.
            loaded: null
        };
        self.editor.isNew = ko.pureComputed(function () {
            return self.editor.taskId() === null;
        });
        self.editor.title = ko.pureComputed(function () {
            return self.editor.isNew()
                ? gettext("Add maintenance task")
                : gettext("Edit maintenance task");
        });
        self.editor.unit = ko.pureComputed(function () {
            return self.editor.counter()
                ? format.dialogUnit(self.editor.counter(), self.units())
                : "";
        });
        self.editor.counterOptions = ko.pureComputed(function () {
            var keys = self.availableCounters().slice();
            var current = self.editor.counter();
            if (current && keys.indexOf(current) === -1) {
                keys.push(current);
            }
            var tools = format.toolHeaterCount(keys);
            return [{value: "", text: self.labels.noCounter}].concat(
                keys.map(function (key) {
                    return {
                        value: key,
                        text: format.counterLabel(key, self.formatLabels(), tools)
                    };
                })
            );
        });

        /**
         * Parse an entered number; a comma counts as decimal point.
         *
         * @param {*} value - Entered value.
         * @returns {?number|string} Number, null if empty, else the text as typed.
         */
        var numberOrNull = function (value) {
            var text = String(value === null || value === undefined ? "" : value)
                .trim()
                .replace(",", ".");
            if (text === "") {
                return null;
            }
            var number = Number(text);
            // Sent as typed, so the server reports a wrong entry.
            return isFinite(number) ? number : text;
        };

        /**
         * Opens the task dialog, empty for a new task.
         *
         * @param {Object} [task] - Task to edit.
         */
        self.showTaskDialog = function (task) {
            var editor = self.editor;
            editor.taskId(task ? task.id : null);
            editor.name(task ? task.name : "");
            editor.counter(
                task
                    ? task.counter || ""
                    : format.defaultTaskCounter(self.availableCounters())
            );
            var interval =
                task && task.counter
                    ? format.toDialogUnits(task.counter, task.interval, self.units())
                    : null;
            var text =
                interval === null ? "" : String(Math.round(interval * 1000) / 1000);
            editor.interval(text);
            editor.loaded =
                interval === null
                    ? null
                    : {counter: task.counter, text: text, value: task.interval};
            editor.intervalDays(
                task && task.intervalDays ? String(task.intervalDays) : ""
            );
            editor.durationMinutes(
                task && task.durationMinutes ? String(task.durationMinutes) : ""
            );
            editor.parts(((task && task.parts) || []).map(self.partRow));
            editor.guides(((task && task.guides) || []).slice());
            if (self._taskNotes) {
                notes.load(
                    self._taskNotes,
                    task ? task.notes : "",
                    task ? task.notesDelta : ""
                );
            }
            editor.recurring(task ? task.recurring !== false : true);
            editor.alerts(task ? task.alerts !== false : true);
            editor.lastDone("");
            editor.errors([]);
            editor.saving(false);
            $(self.TASK_DIALOG).modal("show");
        };

        /** Adds an empty part row to the task dialog. */
        self.addTaskPart = function () {
            self.editor.parts.push(self.partRow());
        };

        /**
         * Removes a part row from the task dialog.
         *
         * @param {Object} row - Part row.
         */
        self.removeTaskPart = function (row) {
            self.editor.parts.remove(row);
        };

        /**
         * Opens the task dialog for a row of the task list.
         *
         * @param {Object} row - Task row.
         */
        self.editTask = function (row) {
            self.showTaskDialog(row.task);
        };

        /** Validates the task dialog and creates or updates the task. */
        self.saveTask = function () {
            var editor = self.editor;
            var dateError = self._dateError("#mmpp_task_dialog");
            if (dateError) {
                editor.errors([dateError]);
                return;
            }
            var counter = editor.counter() || null;
            var interval = null;
            var loaded = editor.loaded;
            if (
                counter &&
                loaded &&
                loaded.counter === counter &&
                String(editor.interval()).trim() === loaded.text
            ) {
                interval = loaded.value;
            } else if (counter) {
                interval = numberOrNull(editor.interval());
                if (typeof interval === "number") {
                    interval = format.fromDialogUnits(counter, interval, self.units());
                }
            }
            var note = self._taskNotes
                ? notes.read(self._taskNotes)
                : {text: "", delta: "", html: ""};
            var data = {
                name: editor.name(),
                counter: counter,
                interval: interval,
                intervalDays: numberOrNull(editor.intervalDays()),
                durationMinutes: numberOrNull(editor.durationMinutes()),
                notes: note.text,
                notesDelta: note.delta,
                notesHtml: note.html,
                parts: format.cleanParts(self.partValues(editor.parts())),
                guides: editor.guides().map(Number),
                recurring: Boolean(editor.recurring()),
                alerts: Boolean(editor.alerts())
            };
            if (editor.isNew()) {
                data.lastDone = format.dateInputToTimestamp(
                    editor.lastDone(),
                    new Date()
                );
            }
            var request = editor.isNew()
                ? self.apiClient.createTask(data)
                : self.apiClient.updateTask(editor.taskId(), data);
            editor.saving(true);
            editor.errors([]);
            request
                .done(function (response) {
                    self._applyTasks(response);
                    $(self.TASK_DIALOG).modal("hide");
                })
                .fail(function (jqXHR) {
                    editor.errors(self._errorMessages(jqXHR));
                })
                .always(function () {
                    editor.saving(false);
                });
        };

        /**
         * A completed one-time task (a history row) comes back and counts from now.
         *
         * @param {Object} row - History row.
         */
        self.repeatTask = function (row) {
            self.apiClient
                .repeatTask(row.taskId)
                .done(function (response) {
                    self._applyTasks(response);
                    self.loadHistoryPage();
                })
                .fail(function (jqXHR) {
                    self._notifyError(jqXHR);
                });
        };

        /**
         * Asks, then deletes a task; its history stays.
         *
         * @param {Object} row - Task row.
         */
        self.deleteTask = function (row) {
            showConfirmationDialog({
                title: gettext("Delete maintenance task"),
                message: _.sprintf(
                    gettext(
                        'The task "%(name)s" will be deleted. Its log entries are kept.'
                    ),
                    {name: _.escape(row.name)}
                ),
                proceed: gettext("Delete"),
                onproceed: function () {
                    self.apiClient
                        .deleteTask(row.id)
                        .done(self._applyTasks)
                        .fail(function (jqXHR) {
                            self._notifyError(jqXHR);
                        });
                }
            });
        };

        /**
         * Show a notification with the errors of a failed request.
         *
         * @param {Object} jqXHR - Failed request.
         * @param {string} [title] - Notification title.
         */
        self._notifyError = function (jqXHR, title) {
            new PNotify({
                title: title || gettext("Maintenance tasks"),
                text: self._errorMessages(jqXHR).map(_.escape).join("<br>"),
                type: "error",
                hide: true
            });
        };

        // ~~ done dialog

        self.DONE_DIALOG = "#mmpp_done_dialog";
        self.done = {
            taskId: ko.observable(null),
            name: ko.observable(""),
            recurring: ko.observable(true),
            parts: ko.observableArray([]),
            // Links to the task's guides, for doing the work.
            guideLinks: ko.observableArray([]),
            date: ko.observable(""),
            today: ko.observable(""),
            // Observable: the list of parts to replace starts with the task's own.
            task: ko.observable(null),
            // The tracked part swapped: the one taken out ("" for none), what goes in
            // (a part id or "new") and where the old one goes.
            swapOut: ko.observable(""),
            swapIn: ko.observable(partsModule.NEW_PART),
            swapOutTo: ko.observable("retired"),
            errors: ko.observableArray([]),
            saving: ko.observable(false)
        };
        self.done.swapOutOptions = ko.pureComputed(function () {
            return [{value: "", text: gettext("No part")}].concat(
                partsModule.swapOutOptions(
                    self.parts.parts(),
                    self.done.task(),
                    format,
                    self.formatLabels(),
                    self.parts.tools()
                )
            );
        });
        self.done.canSwap = ko.pureComputed(function () {
            return self.done.swapOutOptions().length > 1;
        });
        self.done.swapInOptions = ko.pureComputed(function () {
            return partsModule.swapInOptions(
                self.parts.parts(),
                self.parts.find(self.done.swapOut()),
                format,
                gettext,
                self.labels
            );
        });
        self.done.swapOutToOptions = [
            {value: "retired", text: gettext("Retire it")},
            {value: "stock", text: gettext("Back to stock")}
        ];
        self.done.swapOut.subscribe(function (value) {
            self.done.swapIn(
                partsModule.defaultSwapIn(self.parts.parts(), self.parts.find(value))
            );
        });

        /**
         * Opens the done dialog with today's date.
         *
         * @param {Object} row - Task row or task with `id`, `name`, `recurring` and `parts`.
         */
        self.showDoneDialog = function (row) {
            var today = format.dateInputValue(new Date());
            var task = row.task || row;
            self.done.taskId(row.id);
            self.done.name(row.name);
            self.done.recurring(row.recurring !== false);
            // The task's parts, ticked; untick what was not used, add what else was.
            self.done.parts((task.parts || []).map(self.partRow));
            self.done.guideLinks(self.guides.linksFor(task.guides));
            // The part a task counts on comes first in the list; swapping it is up to
            // the user, a plate that was only cleaned stays.
            self.done.task(task);
            self.done.swapOut("");
            self.done.swapOutTo("retired");
            if (self._doneNotes) {
                notes.load(self._doneNotes, "", "");
            }
            self.done.today(today);
            self.done.date(today);
            self.done.errors([]);
            self.done.saving(false);
            $(self.DONE_DIALOG).modal("show");
        };

        /** Adds an empty part row to the done dialog. */
        self.addDonePart = function () {
            self.done.parts.push(self.partRow());
        };

        /**
         * Removes a part row the user added to the done dialog.
         *
         * @param {Object} row - Part row.
         */
        self.removeDonePart = function (row) {
            self.done.parts.remove(row);
        };

        /** Marks the task of the done dialog as done. */
        self.saveDone = function () {
            var done = self.done;
            var dateError = self._dateError("#mmpp_done_dialog");
            if (dateError) {
                done.errors([dateError]);
                return;
            }
            var note = self._doneNotes
                ? notes.read(self._doneNotes)
                : {text: "", delta: "", html: ""};
            var data = {
                note: note.text,
                noteDelta: note.delta,
                noteHtml: note.html,
                parts: format.cleanParts(self.partValues(done.parts())),
                doneAt: format.dateInputToTimestamp(done.date(), new Date())
            };
            var swap = partsModule.swapRequest(
                done.swapOut(),
                done.swapIn(),
                done.swapOutTo()
            );
            if (swap) {
                data.swap = swap;
            }
            done.saving(true);
            done.errors([]);
            self.apiClient
                .markTaskDone(done.taskId(), data)
                .done(function (response) {
                    self._applyTasks(response);
                    self.loadHistory();
                    if (swap) {
                        // The tasks offer the counters of the new part now.
                        self.parts.load();
                        self.loadTasks();
                    }
                    $(self.DONE_DIALOG).modal("hide");
                })
                .fail(function (jqXHR) {
                    done.errors(self._errorMessages(jqXHR));
                })
                .always(function () {
                    done.saving(false);
                });
        };

        // ~~ schedule

        self.SCHEDULE_DIALOG = "#mmpp_schedule_dialog";
        // The date part of OctoPrint's date format, for days without a time.
        self._dateFormat = format.dateOnlyFormat(gettext("YYYY-MM-DD HH:mm"));
        var STATUS_TEXT = {
            ok: gettext("Planned"),
            soon: gettext("Due soon"),
            due: gettext("Due"),
            done: gettext("Done")
        };
        var CHIP_ICONS = {
            done: "fas fa-check",
            due: "fas fa-triangle-exclamation",
            soon: "fas fa-clock",
            ok: "fas fa-calendar-day"
        };

        var shownMonth = new Date();
        self.schedule = {
            year: ko.observable(shownMonth.getFullYear()),
            month: ko.observable(shownMonth.getMonth()),
            today: ko.observable(new Date()),
            // As sent by the server for the shown weeks.
            data: ko.observable(null)
        };
        self.schedule.firstDay = ko.pureComputed(function () {
            var settings = self._pluginSettings();
            var setting =
                settings && settings.weekStart ? settings.weekStart() : "locale";
            return format.firstDayOfWeek(setting, moment.localeData().firstDayOfWeek());
        });
        self.schedule.weeks = ko.pureComputed(function () {
            return format.scheduleWeeks(
                self.schedule.year(),
                self.schedule.month(),
                self.schedule.firstDay(),
                self.schedule.today()
            );
        });
        self.schedule.weekdays = ko.pureComputed(function () {
            return format.rotateWeekdays(
                moment.weekdaysShort(),
                self.schedule.firstDay()
            );
        });
        self.schedule.title = ko.pureComputed(function () {
            return moment([self.schedule.year(), self.schedule.month(), 1]).format(
                "MMMM YYYY"
            );
        });
        self.schedule.rows = ko.pureComputed(function () {
            var entries = format.scheduleEntries(
                self.schedule.data(),
                self.schedule.today()
            );
            return self.schedule.weeks().map(function (week) {
                return week.map(function (day) {
                    return {
                        day: day.day,
                        inMonth: day.inMonth,
                        isToday: day.isToday,
                        entries: (entries[day.key] || []).map(self._scheduleChip)
                    };
                });
            });
        });

        /**
         * Format a timestamp with the configured date format.
         *
         * @param {?number} timestamp - Unix timestamp.
         * @returns {string} Date, or "-".
         */
        self._dateText = function (timestamp) {
            return timestamp ? moment.unix(timestamp).format(self._dateFormat) : "-";
        };

        // ~~ job report for other plugins

        var REPORT_TEXTS = {
            file: gettext("File"),
            result: gettext("Result"),
            results: {
                success: gettext("Finished"),
                failed: gettext("Failed"),
                canceled: gettext("Cancelled")
            },
            started: gettext("Started"),
            ended: gettext("Ended"),
            wear: gettext("Wear of this print"),
            noWear: gettext("Nothing counted"),
            tasks: gettext("Maintenance tasks"),
            noTasks: gettext("No task moved by this print"),
            parts: gettext("Tracked parts"),
            buildPlate: gettext("Build plate"),
            partsCost: gettext("Spare parts cost"),
            statuses: STATUS_TEXT
        };

        // Other plugins show the report MMPP fires at the end of a print through this.
        window.MaintenanceManagerProPlusReport = {
            apiVersion: 1,
            text: function (report) {
                return format.jobReportText(report, {
                    labels: self.formatLabels(),
                    locale: self._locale(),
                    units: self.units(),
                    dateText: formatDate,
                    texts: REPORT_TEXTS
                });
            }
        };

        /**
         * Return a timestamp as today, tomorrow, yesterday or a date.
         *
         * @param {number} timestamp - Unix timestamp.
         * @returns {string} Day text.
         */
        self._relativeDay = function (timestamp) {
            var days = format.dayDifference(timestamp, new Date());
            if (days === 0) {
                return gettext("today");
            }
            if (days === 1) {
                return gettext("tomorrow");
            }
            return days > 1 ? _.sprintf(gettext("in %(days)d days"), {days: days}) : "";
        };

        // When a task falls due, as one line: "≈ 2026-12-04, in 5 days", "Due since 2026-11-19".
        /**
         * Return when a task falls due, as text.
         *
         * @param {Object} task - Task with its state and forecast.
         * @returns {string} Due text.
         */
        self._dueText = function (task) {
            var forecast = task.forecast || {};
            if (task.state && task.state.status === "due") {
                return forecast.dueSince
                    ? _.sprintf(gettext("Due since %(date)s"), {
                          date: self._dateText(forecast.dueSince)
                      })
                    : gettext("Due now");
            }
            if (typeof forecast.dueAt !== "number") {
                return gettext("No date yet: its counter has not been used lately");
            }
            var relative = self._relativeDay(forecast.dueAt);
            return (
                (forecast.projected ? "≈ " : "") +
                self._dateText(forecast.dueAt) +
                (relative ? ", " + relative : "")
            );
        };

        /**
         * Build a chip of the schedule calendar.
         *
         * @param {Object} entry - Schedule entry: a done log entry or an open task.
         * @returns {Object} Chip data.
         */
        self._scheduleChip = function (entry) {
            var title =
                entry.kind === "done"
                    ? _.sprintf(gettext("%(name)s, done %(date)s"), {
                          name: entry.name,
                          date: formatDate(entry.entry.doneAt)
                      })
                    : entry.name + ": " + self._dueText(entry.task);
            return {
                entry: entry,
                css:
                    "mmpp-schedule-" +
                    entry.kind +
                    (entry.projected ? " mmpp-schedule-projected" : ""),
                icon: CHIP_ICONS[entry.kind],
                // No break after the ≈.
                label: (entry.projected ? "≈\u00a0" : "") + entry.name,
                title: title
            };
        };

        /**
         * Check whether the schedule tab is visible.
         *
         * @returns {boolean} True if shown.
         */
        self._scheduleShown = function () {
            return $(TAB_ID).hasClass("active") && $(SCHEDULE_TAB).hasClass("active");
        };

        // Answers to an earlier request are dropped, so a fast month change shows the last one.
        self._scheduleRequest = 0;
        /** Loads the done entries and open tasks of the shown month. */
        self.loadSchedule = function () {
            if (!self.loginState.loggedIn()) {
                return;
            }
            self.schedule.today(new Date());
            var range = format.scheduleRange(self.schedule.weeks());
            var request = ++self._scheduleRequest;
            self.apiClient.callSchedule(range.start, range.end).done(function (data) {
                if (request === self._scheduleRequest) {
                    self.schedule.data(data);
                }
            });
        };

        /**
         * Move the schedule by a number of months.
         *
         * @param {number} months - Months to move; negative goes back.
         */
        self.schedule.move = function (months) {
            var date = new Date(self.schedule.year(), self.schedule.month() + months, 1);
            self.schedule.year(date.getFullYear());
            self.schedule.month(date.getMonth());
            self.loadSchedule();
        };
        /** Show the previous month. */
        self.schedule.previous = function () {
            self.schedule.move(-1);
        };
        /** Show the next month. */
        self.schedule.next = function () {
            self.schedule.move(1);
        };
        /** Show the current month. */
        self.schedule.goToday = function () {
            var now = new Date();
            self.schedule.year(now.getFullYear());
            self.schedule.month(now.getMonth());
            self.loadSchedule();
        };

        // Reloads when tasks are added, changed, done or change their state, not on
        // every counter step while printing.
        self._taskSignature = ko.pureComputed(function () {
            return self
                .tasks()
                .map(function (task) {
                    return [
                        task.id,
                        task.name,
                        task.since,
                        task.completed,
                        task.counter,
                        task.interval,
                        task.intervalDays,
                        task.state && task.state.status
                    ].join("|");
                })
                .join(";");
        });
        /** Reload the schedule if it is visible. */
        self._reloadScheduleIfShown = function () {
            if (self._scheduleShown()) {
                self.loadSchedule();
            }
        };
        self._taskSignature.subscribe(self._reloadScheduleIfShown);

        // ~~ schedule details

        self.scheduleDetail = ko.observable(null);

        /**
         * Return the options for formatting counter values.
         *
         * @returns {Object} Labels, locale and units.
         */
        self._formatOptions = function () {
            return {
                labels: self.formatLabels(),
                locale: self._locale(),
                units: self.units(),
                counters: self.availableCounters(),
                tasks: self.tasks()
            };
        };

        /**
         * Build the detail of an open task for the schedule dialog.
         *
         * @param {Object} task - Task.
         * @returns {Object} Detail data.
         */
        self._taskDetail = function (task) {
            var options = self._formatOptions();
            var forecast = task.forecast || {};
            var status = (task.state && task.state.status) || "ok";
            var row = format.taskRows([task], options)[0];
            var help = "";
            if (status !== "due" && forecast.projected) {
                help =
                    format.rateText(task.rate, task.counter, options) +
                    ". " +
                    gettext("The date moves with how much the printer is used.");
            }
            return {
                kind: "task",
                task: task,
                name: task.name,
                status: status,
                statusText: STATUS_TEXT[status],
                due: self._dueText(task),
                dueHelp: help,
                parts: row.parts.map(function (part) {
                    var hint = "";
                    if (part.kind === "counter") {
                        hint = format.leftText(task, options);
                    } else if (forecast.daysDueAt) {
                        hint = _.sprintf(gettext("until %(date)s"), {
                            date: self._dateText(forecast.daysDueAt)
                        });
                    }
                    return _.extend({}, part, {hint: hint});
                }),
                since: formatDate(task.since),
                duration: task.durationMinutes
                    ? _.sprintf(gettext("%(minutes)d min"), {
                          minutes: task.durationMinutes
                      })
                    : "",
                notes: notes.displayHtml(task.notes, task.notesHtml),
                partItems: format.partItems(task.parts, self._locale()),
                guideLinks: self.guides.linksFor(task.guides),
                repeats:
                    task.recurring !== false
                        ? gettext("Recurring: Done starts it again")
                        : gettext("One-time: completed once it is done")
            };
        };

        /**
         * Build the detail of a done log entry for the schedule dialog.
         *
         * @param {Object} entry - Log entry.
         * @returns {Object} Detail data.
         */
        self._doneDetail = function (entry) {
            var data = self.schedule.data();
            var open = _.find((data && data.tasks) || [], function (task) {
                return task.id === entry.taskId;
            });
            return {
                kind: "done",
                name: entry.taskName,
                status: "done",
                statusText: STATUS_TEXT.done,
                date: formatDate(entry.doneAt),
                used: format.usedText(entry, self._formatOptions()),
                note: notes.displayHtml(entry.note, entry.noteHtml),
                partItems: format.partItems(entry.parts, self._locale()),
                user: entry.user || "",
                next: open ? self._dueText(open) : ""
            };
        };

        /**
         * Opens the details of a schedule entry.
         *
         * @param {Object} chip - Schedule entry as bound in the calendar.
         */
        self.showScheduleDetail = function (chip) {
            var entry = chip.entry;
            self.scheduleDetail(
                entry.kind === "done"
                    ? self._doneDetail(entry.entry)
                    : self._taskDetail(entry.task)
            );
            $(self.SCHEDULE_DIALOG).modal("show");
        };

        // Opens the next dialog once this one is gone, so the two never stack.
        /**
         * Close the schedule dialog, then run an action.
         *
         * @param {Function} action - Runs once the dialog is hidden.
         */
        self._afterScheduleDialog = function (action) {
            $(self.SCHEDULE_DIALOG).one("hidden", action).modal("hide");
        };

        /** Opens the done dialog for the task shown in the schedule details. */
        self.scheduleDone = function () {
            var task = self.scheduleDetail().task;
            self._afterScheduleDialog(function () {
                self.showDoneDialog({
                    id: task.id,
                    name: task.name,
                    recurring: task.recurring,
                    parts: task.parts
                });
            });
        };

        /** Opens the task dialog for the task shown in the schedule details. */
        self.scheduleEdit = function () {
            var task = self.scheduleDetail().task;
            self._afterScheduleDialog(function () {
                self.showTaskDialog(task);
            });
        };

        /** Loads the counters, trips, active counters and fans. */
        self.loadCounters = function () {
            self.apiClient.callCounters(function (data) {
                if (data && data.counters) {
                    self.counters(data.counters);
                    self.trips(data.trips || null);
                    self.activeCounters(data.active || null);
                    self.fans(data.fans || []);
                    self.filters(data.filters || []);
                    self.parts.applyLive(data.partMetrics);
                }
                self._applyMaintenanceMode(data && data.maintenanceMode);
                self._applyDatabase(data && data.database);
            });
        };

        /** Shows the Maintenance tab. */
        self.openTab = function () {
            $('#tabs a[href="' + TAB_ID + '"]').tab("show");
        };

        /** Shows the whole task list of the Maintenance tab. */
        self.openTasks = function () {
            self.taskQuery("");
            self.openTab();
            $('#mmpp_tabs a[href="' + TASKS_TAB + '"]').tab("show");
        };

        /** Shows the parts of the Maintenance tab, without a search. */
        self.openParts = function () {
            self.parts.query("");
            self.openTab();
            $('#mmpp_tabs a[href="' + PARTS_TAB + '"]').tab("show");
        };

        // ~~ build plate warning; it stays until the plate is swapped or dismissed

        self.plateNotice = null;
        self._plateNoticeKey = null;
        self._lastBuildPlate = null;

        /** Load the build plate state from the server. */
        self.loadBuildPlate = function () {
            self.apiClient.callBuildPlate().done(function (data) {
                self._applyBuildPlate(data && data.buildPlate);
            });
        };

        /** Close the build plate notification, if open. */
        self._closePlateNotice = function () {
            var notice = self.plateNotice;
            self.plateNotice = null;
            self._plateNoticeKey = null;
            if (notice) {
                notice.remove();
            }
        };

        /**
         * Return the display title of a build plate.
         *
         * @param {?Object} plate - Plate.
         * @returns {string} Title.
         */
        self._plateTitle = function (plate) {
            return plate && plate.id !== null && plate.id !== undefined
                ? format.partTitle(plate)
                : "";
        };

        /**
         * Return the HTML of a build plate mismatch warning.
         *
         * @param {Object} mismatch - What the print asks for; without expected no
         *     plate fits it.
         * @returns {string} HTML.
         */
        self._plateMismatchHtml = function (mismatch) {
            var asked = [];
            if (mismatch.bedType) {
                asked.push(
                    _.sprintf(gettext("plate type %(type)s"), {
                        type: _.escape(mismatch.bedType)
                    })
                );
            }
            if (mismatch.plateRef) {
                asked.push(
                    _.sprintf(gettext("mark %(mark)s"), {
                        mark: _.escape(mismatch.plateRef)
                    })
                );
            }
            var installed = (mismatch.installed || [])
                .map(function (plate) {
                    return _.escape(self._plateTitle(plate));
                })
                .join(", ");
            if (!mismatch.expected) {
                // A mark may also name a part, so only the slicer's type gets the hint.
                var hint = mismatch.bedType
                    ? "<p>" +
                      _.escape(
                          gettext(
                              "If one of them does fit, add the plate type to that part; a plate that is missing can be added as a new part."
                          )
                      ) +
                      "</p>"
                    : "";
                return (
                    "<p>" +
                    _.sprintf(
                        gettext(
                            "%(file)s was sliced for %(asked)s, but none of your build plates fits. Installed: %(installed)s."
                        ),
                        {
                            file:
                                "<strong>" + _.escape(mismatch.path || "") + "</strong>",
                            asked: "<strong>" + asked.join(", ") + "</strong>",
                            installed: installed || _.escape(gettext("no build plate"))
                        }
                    ) +
                    "</p>" +
                    hint
                );
            }
            return (
                "<p>" +
                _.sprintf(
                    gettext(
                        "%(file)s was sliced for %(plate)s (%(asked)s). Installed: %(installed)s."
                    ),
                    {
                        file: "<strong>" + _.escape(mismatch.path || "") + "</strong>",
                        plate:
                            "<strong>" +
                            _.escape(self._plateTitle(mismatch.expected)) +
                            "</strong>",
                        asked: asked.join(", "),
                        installed: installed || _.escape(gettext("no build plate"))
                    }
                ) +
                "</p>"
            );
        };

        /**
         * Take the build plate state and show or close the mismatch warning.
         *
         * @param {?Object} plate - Build plate state.
         */
        self._applyBuildPlate = function (plate) {
            self._lastBuildPlate = plate;
            var mismatch = plate && plate.mismatch;
            if (!mismatch) {
                self._closePlateNotice();
                return;
            }
            // The buttons follow the permission, which may load later.
            var key = [mismatch.startedAt, mismatch.partId, self.canManage()].join(":");
            if (self.plateNotice && self._plateNoticeKey === key) {
                return;
            }
            self._closePlateNotice();
            var buttons = [
                {
                    text: gettext("Open parts"),
                    addClass: "btn-primary",
                    click: function () {
                        self.openParts();
                    }
                }
            ];
            if (self.canManage()) {
                buttons.push({
                    text: gettext("Ignore"),
                    click: function () {
                        self.apiClient.dismissBuildPlate().done(function (data) {
                            self._applyBuildPlate(data && data.buildPlate);
                        });
                    }
                });
            }
            self._plateNoticeKey = key;
            self.plateNotice = new PNotify({
                title: mismatch.expected
                    ? gettext("Other build plate expected")
                    : gettext("No build plate fits the print"),
                text: self._plateMismatchHtml(mismatch),
                type: "error",
                addclass: "mmpp-alert-notice",
                hide: false,
                confirm: {confirm: true, buttons: buttons},
                // Users who can dismiss it do so for everyone; the others may close it.
                buttons: {
                    closer: !self.canManage(),
                    closer_hover: false,
                    sticker: false
                }
            });
        };

        self.canManage.subscribe(function () {
            if (self.plateNotice) {
                self._applyBuildPlate(self._lastBuildPlate);
            }
        });

        /**
         * Show which build plates were swapped.
         *
         * @param {Object} swap - Plates taken out and put in.
         */
        self._showPlateSwap = function (swap) {
            var out = (swap.out || [])
                .map(function (plate) {
                    return _.escape(self._plateTitle(plate));
                })
                .join(", ");
            new PNotify({
                title: gettext("Build plate swapped"),
                text: _.sprintf(
                    out
                        ? gettext(
                              "%(plate)s is installed for the print; %(out)s went to stock."
                          )
                        : gettext("%(plate)s is installed for the print."),
                    {plate: _.escape(self._plateTitle(swap["in"])), out: out}
                ),
                type: "info"
            });
        };

        /**
         * Check whether the history tab is visible.
         *
         * @returns {boolean} True if shown.
         */
        self._historyShown = function () {
            return $(TAB_ID).hasClass("active") && $(HISTORY_TAB).hasClass("active");
        };

        // ~~ optional popup

        self.popup = null;

        self.popupHtml = ko.pureComputed(function () {
            var html = '<table class="mmpp-popup-table">';
            self.rows().forEach(function (row) {
                html +=
                    "<tr><th>" +
                    _.escape(row.label) +
                    "</th><td>" +
                    _.escape(row.text()) +
                    "</td></tr>";
            });
            html += "</table>";
            html +=
                '<div class="mmpp-popup-since">' +
                _.escape(gettext("Tracking since")) +
                " " +
                _.escape(self.trackingSince()) +
                "</div>";
            return html;
        });

        /** Shows the counter popup in the lower right corner. */
        self.showPopup = function () {
            if (self.popup) {
                return;
            }
            self.popup = new PNotify({
                title: gettext("Maintenance counters"),
                text: self.popupHtml(),
                type: "info",
                addclass: "stack-bottomright mmpp-popup",
                stack: {dir1: "left", dir2: "up", push: "top"},
                hide: false,
                after_close: function () {
                    self.popup = null;
                },
                buttons: {
                    closer_hover: false,
                    sticker: false
                }
            });
        };

        /** Removes the counter popup. */
        self.hidePopup = function () {
            if (!self.popup) {
                return;
            }
            var popup = self.popup;
            self.popup = null;
            popup.remove();
        };

        /** Shows or hides the popup as the setting and the login say. */
        self.applyPopupSetting = function () {
            var settings = self._pluginSettings();
            if (settings && settings.showPopup() && self.loginState.loggedIn()) {
                self.showPopup();
            } else {
                self.hidePopup();
            }
        };

        self.popupHtml.subscribe(function (html) {
            if (self.popup) {
                self.popup.update({text: html});
            }
        });

        // ~~ alerts

        var ALERTS_SEEN_KEY = PLUGIN_ID + ".alertsSeen";
        // A print start warning from the server this soon after this browser's own
        // dialog is about the same start.
        var PRINT_START_CONFIRM_WINDOW = 120000;

        /**
         * Check whether due task alerts are on for the logged-in user.
         *
         * @returns {boolean} True if alerts are shown.
         */
        self._alertsOn = function () {
            return self.loginState.loggedIn() && Boolean(self._setting("alerts", false));
        };

        // When this browser last closed an alert notice, as the server's alert time.
        // Storage may be blocked; then it lasts as long as the page.
        self._alertsSeenFallback = null;
        /**
         * Return the alerts already seen, as stored in the browser.
         *
         * @returns {Object} Seen alerts.
         */
        self._loadAlertsSeen = function () {
            try {
                var raw = window.localStorage.getItem(ALERTS_SEEN_KEY);
                if (raw !== null && raw !== "" && isFinite(Number(raw))) {
                    return Number(raw);
                }
            } catch (ignored) {
                // Falls back to the value of this page.
            }
            return self._alertsSeenFallback;
        };
        /**
         * Store the alerts already seen in the browser.
         *
         * @param {Object} value - Seen alerts.
         */
        self._storeAlertsSeen = function (value) {
            self._alertsSeenFallback = value;
            try {
                window.localStorage.setItem(ALERTS_SEEN_KEY, String(value));
            } catch (ignored) {
                // Kept for this page only.
            }
        };

        // One notice at a time; new alerts join it.
        self.alertEntries = [];
        self.alertNotice = null;
        self._alertNoticeRef = null;
        self._alertNoticeSeen = 0;

        /**
         * Return the HTML list of the alert entries.
         *
         * @param {Object} summary - Alert entries.
         * @returns {string} HTML.
         */
        self._alertListHtml = function (summary) {
            /**
             * Return one alert list item.
             *
             * @param {Object} entry - Alert entry.
             * @param {string} css - CSS class.
             * @param {string} icon - Icon class.
             * @param {string} text - Item text.
             * @returns {string} HTML.
             */
            var item = function (entry, css, icon, text) {
                return (
                    '<li><i class="' +
                    icon +
                    " " +
                    css +
                    '"></i> ' +
                    _.escape(entry.name) +
                    ' <span class="muted">(' +
                    _.escape(text) +
                    ")</span>" +
                    self._guideLinksHtml(entry.id) +
                    "</li>"
                );
            };
            return (
                '<ul class="mmpp-alert-list">' +
                summary.due
                    .map(function (entry) {
                        return item(
                            entry,
                            "mmpp-status-due",
                            "fas fa-triangle-exclamation",
                            gettext("due")
                        );
                    })
                    .join("") +
                summary.soon
                    .map(function (entry) {
                        return item(
                            entry,
                            "mmpp-status-soon",
                            "fas fa-clock",
                            gettext("due soon")
                        );
                    })
                    .join("") +
                "</ul>"
            );
        };

        /**
         * Return the buttons of the alert notification.
         *
         * @returns {Object} PNotify confirm options.
         */
        self._noticeButtons = function () {
            return {
                confirm: true,
                buttons: [
                    {
                        text: gettext("Task list"),
                        addClass: "btn-primary",
                        click: function (notice) {
                            self.openTasks();
                            notice.remove();
                        }
                    },
                    {
                        text: gettext("Close"),
                        click: function (notice) {
                            notice.remove();
                        }
                    }
                ]
            };
        };

        /** Show, update or close the alert notification for the current entries. */
        self._renderAlertNotice = function () {
            if (!self.alertEntries.length) {
                self._closeAlertNotice(true);
                return;
            }
            var summary = format.alertSummary(self.alertEntries);
            self._alertNoticeSeen = Math.max(self._alertNoticeSeen, summary.seen);
            var options = {
                title: summary.due.length
                    ? gettext("Maintenance due")
                    : gettext("Maintenance due soon"),
                text: self._alertListHtml(summary),
                type: summary.type
            };
            if (self.alertNotice) {
                self.alertNotice.update(options);
                return;
            }
            // A notice closed from here has been handled already when PNotify reports it.
            var noticeRef = {};
            self._alertNoticeRef = noticeRef;
            self.alertNotice = new PNotify(
                _.extend(options, {
                    addclass: "mmpp-alert-notice",
                    hide: false,
                    confirm: self._noticeButtons(),
                    buttons: {closer_hover: false, sticker: false},
                    after_close: function () {
                        if (self._alertNoticeRef === noticeRef) {
                            self._alertNoticeClosed(true);
                        }
                    }
                })
            );
        };

        /**
         * Clean up after the alert notification closed.
         *
         * @param {boolean} markSeen - Mark the shown alerts as seen.
         */
        self._alertNoticeClosed = function (markSeen) {
            if (markSeen) {
                self._storeAlertsSeen(
                    Math.max(self._loadAlertsSeen() || 0, self._alertNoticeSeen)
                );
            }
            self.alertNotice = null;
            self._alertNoticeRef = null;
            self.alertEntries = [];
            self._alertNoticeSeen = 0;
        };

        // markSeen false (logout, alerts turned off) shows them again next time.
        /**
         * Close the alert notification.
         *
         * @param {boolean} markSeen - Mark the shown alerts as seen.
         */
        self._closeAlertNotice = function (markSeen) {
            var notice = self.alertNotice;
            self._alertNoticeClosed(markSeen && notice !== null);
            if (notice) {
                notice.remove();
            }
        };

        /**
         * Add alert entries and show the notification, if alerts are on.
         *
         * @param {Array<Object>} entries - New alert entries.
         */
        self._showAlerts = function (entries) {
            if (!entries.length || !self._alertsOn()) {
                return;
            }
            self.alertEntries = format.mergeAlerts(self.alertEntries, entries);
            self._renderAlertNotice();
        };

        // What happened while this browser was closed.
        /** Show the alerts of due tasks not seen yet, if alerts are on. */
        self._catchUpAlerts = function () {
            if (self._alertsOn()) {
                self._showAlerts(
                    format.pendingAlerts(self.tasks(), self._loadAlertsSeen())
                );
            }
        };

        // A task done or changed meanwhile leaves the notice.
        self.tasks.subscribe(function (tasks) {
            if (self.alertNotice) {
                self.alertEntries = format.currentAlerts(self.alertEntries, tasks);
                self._renderAlertNotice();
            }
        });

        // ~~ print start warning

        self._printStartConfirmedAt = null;

        /**
         * Return the HTML list of due tasks.
         *
         * @param {Array<Object>} tasks - Due tasks.
         * @returns {string} HTML.
         */
        self._dueListHtml = function (tasks) {
            return (
                '<ul class="mmpp-alert-list">' +
                tasks
                    .map(function (task) {
                        return (
                            '<li><i class="fas fa-triangle-exclamation mmpp-status-due"></i> ' +
                            _.escape(task.name) +
                            self._guideLinksHtml(task.id) +
                            "</li>"
                        );
                    })
                    .join("") +
                "</ul>"
            );
        };

        /**
         * Called by OctoPrint before a print starts from its UI; false holds the start
         * back until a dialog calls callback. The maintenance mode blocks the start,
         * due tasks ask first.
         *
         * @param {function()} callback - Starts the print.
         * @returns {(boolean|undefined)} false while a dialog holds the start.
         */
        self.onBeforePrintStart = function (callback) {
            if (self.maintenanceActive()) {
                self._showMaintenanceStartDialog(callback);
                return false;
            }
            return self._askAboutDueTasks(callback);
        };

        /**
         * Called by OctoPrint before it loads a file from its UI, also to print it;
         * false holds it. Turning the mode off does not go on loading, so the checks
         * before a print start are not skipped.
         *
         * @returns {(boolean|undefined)} false while the maintenance mode is on.
         */
        self.onBeforeFileLoad = function () {
            if (!self.maintenanceActive()) {
                return undefined;
            }
            var title = gettext("Maintenance mode is on");
            var text = _.escape(
                gettext("The printer is being serviced, so no file can be loaded.")
            );
            if (!self.canManage()) {
                showMessageDialog({title: title, message: text, nofade: true});
                return false;
            }
            showConfirmationDialog({
                title: title,
                html:
                    "<p>" +
                    text +
                    "</p><p>" +
                    _.escape(
                        gettext(
                            "Turn the maintenance mode off? Then load the file again."
                        )
                    ) +
                    "</p>",
                cancel: gettext("Cancel"),
                proceed: gettext("Turn off"),
                proceedClass: "warning",
                nofade: true,
                onproceed: function () {
                    self.setMaintenanceMode(false);
                }
            });
            return false;
        };

        // Users who may switch the mode can turn it off and print in one go.
        /**
         * Ask before starting a print while the maintenance mode is on.
         *
         * @param {Function} callback - Starts the print when confirmed.
         */
        self._showMaintenanceStartDialog = function (callback) {
            var title = gettext("Maintenance mode is on");
            var text = gettext(
                "The printer is being serviced, so print starts are blocked."
            );
            if (!self.canManage()) {
                showMessageDialog({
                    title: _.escape(title),
                    message: _.escape(text),
                    nofade: true
                });
                return;
            }
            showConfirmationDialog({
                title: title,
                html:
                    "<p>" +
                    _.escape(text) +
                    "</p><p>" +
                    _.escape(gettext("Turn the maintenance mode off and print?")) +
                    "</p>",
                cancel: gettext("Cancel"),
                proceed: gettext("Turn off and print"),
                proceedClass: "warning",
                nofade: true,
                onproceed: function () {
                    self.setMaintenanceMode(false).done(function () {
                        if (self._askAboutDueTasks(callback) !== false) {
                            callback();
                        }
                    });
                }
            });
        };

        // Asks before a print starts while tasks are due; false while the dialog asks.
        /**
         * Ask before starting a print while maintenance tasks are due.
         *
         * @param {Function} callback - Starts the print when confirmed.
         * @returns {boolean|undefined} False to hold the print start, else undefined.
         */
        self._askAboutDueTasks = function (callback) {
            if (
                !self.loginState.loggedIn() ||
                !self._setting("printStartWarning", false)
            ) {
                return undefined;
            }
            var due = format.dueForPrintStart(self.tasks());
            if (!due.length) {
                return undefined;
            }
            showConfirmationDialog({
                title: gettext("Maintenance due"),
                html:
                    "<p>" +
                    _.escape(gettext("These maintenance tasks are due:")) +
                    "</p>" +
                    self._dueListHtml(due) +
                    "<p>" +
                    _.escape(gettext("Start the print anyway?")) +
                    "</p>",
                cancel: gettext("Cancel"),
                proceed: gettext("Print anyway"),
                proceedClass: "warning",
                nofade: true,
                onproceed: function () {
                    self._printStartConfirmedAt = Date.now();
                    callback();
                }
            });
            return false;
        };

        // A print started elsewhere (printer display, another UI, the API) while tasks are due.
        /**
         * Show the due tasks the server reported at a print start.
         *
         * @param {Object} warning - Warning data.
         */
        self._showPrintStartWarning = function (warning) {
            if (
                !self.loginState.loggedIn() ||
                !warning ||
                !warning.tasks ||
                !warning.tasks.length
            ) {
                return;
            }
            var confirmed = self._printStartConfirmedAt;
            self._printStartConfirmedAt = null;
            if (
                confirmed !== null &&
                Date.now() - confirmed < PRINT_START_CONFIRM_WINDOW
            ) {
                return;
            }
            new PNotify({
                title: gettext("Print started with maintenance due"),
                text: self._dueListHtml(warning.tasks),
                type: "error",
                addclass: "mmpp-alert-notice",
                hide: false,
                confirm: self._noticeButtons(),
                buttons: {closer_hover: false, sticker: false}
            });
        };

        // ~~ OctoPrint hooks

        /** Follows the popup and week start settings once they are loaded. */
        self.onBeforeBinding = function () {
            var settings = self._pluginSettings();
            if (settings) {
                settings.showPopup.subscribe(self.applyPopupSetting);
            }
            // Subscribed only now: evaluated before the settings are loaded, the week
            // start would never see a change of the setting.
            self.schedule.firstDay.subscribe(self._reloadScheduleIfShown);
        };

        /** HTML of a note for the history table. */
        self.noteHtml = notes.displayHtml;

        // The note editors; null where Quill is missing.
        self._taskNotes = null;
        self._doneNotes = null;
        self._partNotes = null;
        self._guideNotes = null;

        /** Create the Quill note editors, if Quill is loaded. */
        self._createNoteEditors = function () {
            if (typeof Quill === "undefined") {
                return;
            }
            /**
             * Create a note editor in an element.
             *
             * @param {string} id - Element id.
             * @returns {Object} Editor.
             */
            var create = function (id) {
                var element = document.getElementById(id);
                return notes.createEditor(Quill, element, element.parentNode);
            };
            self._taskNotes = create("mmpp_task_notes");
            self._doneNotes = create("mmpp_done_note");
            self._partNotes = create("mmpp_part_notes");
            self._guideNotes = create("mmpp_guide_notes");
        };

        /**
         * Bootstrap modals inside the tab pane would sit in its stacking context;
         * moved nodes keep their bindings.
         */
        self.onAfterBinding = function () {
            $(self.TASK_DIALOG).appendTo("body");
            $(self.DONE_DIALOG).appendTo("body");
            $(self.SCHEDULE_DIALOG).appendTo("body");
            _.values(PART_DIALOGS)
                .concat(_.values(GUIDE_DIALOGS))
                .forEach(function (dialog) {
                    $(dialog).appendTo("body");
                });
            self._createNoteEditors();
            $('#mmpp_tabs a[href="' + PARTS_TAB + '"]').on("shown", function () {
                if (self.loginState.loggedIn()) {
                    self.parts.load();
                }
            });
            $('#mmpp_tabs a[href="' + GUIDES_TAB + '"]').on("shown", function () {
                if (self.loginState.loggedIn()) {
                    self.guides.load();
                }
            });
            $('#mmpp_tabs a[href="' + SCHEDULE_TAB + '"]').on("shown", function () {
                self.loadSchedule();
            });
            // Another browser may have completed a task meanwhile.
            $('#mmpp_tabs a[href="' + HISTORY_TAB + '"]').on("shown", function () {
                if (self.loginState.loggedIn()) {
                    self.loadHistory();
                }
            });
        };

        /** Load counters, tasks and all other data from the server. */
        self._loadAll = function () {
            self.loadCounters();
            self.loadTasks();
            self.loadHistory();
            self.parts.load();
            self.guides.load();
            self.loadBuildPlate();
        };

        /** Loads counters, tasks and history once the UI is up. */
        self.onStartupComplete = function () {
            if (self.loginState.loggedIn()) {
                self._loadAll();
            }
            self.applyPopupSetting();
        };

        /** Also reloads the manage permission of the new user. */
        self.onUserLoggedIn = function () {
            self._loadAll();
            self.applyPopupSetting();
            if (self._scheduleShown()) {
                self.loadSchedule();
            }
        };

        /** Clears everything user-specific and closes popup and notices. */
        self.onUserLoggedOut = function () {
            self.counters(null);
            self.tasks([]);
            self.history([]);
            self.historyPage([]);
            self.historyTotal(0);
            self.historyTasks([]);
            self.historyLoaded(false);
            self.parts.clear();
            self.guides.clear();
            self.schedule.data(null);
            self.canManage(false);
            self.hidePopup();
            self._closeAlertNotice(false);
            self._closePlateNotice();
        };

        /**
         * Turning alerts on shows what this browser has not seen yet; the printer setup
         * may offer other counters to the tasks now.
         */
        self.onSettingsSaved = function () {
            if (self.loginState.loggedIn()) {
                self.loadTasks();
            }
            if (self._alertsOn()) {
                self._catchUpAlerts();
            } else {
                self._closeAlertNotice(false);
            }
        };

        /** Load everything again, the schedule only while it is shown. */
        self._reloadAll = function () {
            if (self.loginState.loggedIn()) {
                self._loadAll();
                if (self._scheduleShown()) {
                    self.loadSchedule();
                }
            }
        };

        /** After an OctoPrint restart the counters may have moved on. */
        self.onServerReconnect = self._reloadAll;

        /** Reloads the history or the schedule when their sub-tab is shown. */
        self.onAfterTabChange = function () {
            if (self._historyShown() && self.loginState.loggedIn()) {
                self.loadHistory();
            }
            if (self._scheduleShown()) {
                self.loadSchedule();
            }
        };

        /**
         * Applies pushed counters and tasks and shows alerts and print start warnings.
         *
         * @param {string} plugin - Plugin identifier.
         * @param {Object} data - Message payload.
         */
        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== PLUGIN_ID || !data) {
                return;
            }
            if (data.counters) {
                self.counters(data.counters);
                if (data.trips !== undefined) {
                    self.trips(data.trips);
                }
                if (data.active !== undefined) {
                    self.activeCounters(data.active);
                }
                if (data.fans !== undefined) {
                    self.fans(data.fans || []);
                }
                if (data.filters !== undefined) {
                    self.filters(data.filters || []);
                }
                if (data.partMetrics !== undefined) {
                    self.parts.applyLive(data.partMetrics);
                }
            }
            if (data.tasks && self.loginState.loggedIn()) {
                self.tasks(data.tasks);
            }
            if (data.parts && self.loginState.loggedIn()) {
                self.parts.apply({parts: data.parts});
                // A part change offers other counters to the tasks.
                self.loadTasks();
            }
            if (data.guides && self.loginState.loggedIn()) {
                self.guides.apply({guides: data.guides});
            }
            if (data.alerts) {
                self._showAlerts(data.alerts);
            }
            if (data.printStartWarning) {
                self._showPrintStartWarning(data.printStartWarning);
            }
            if (data.maintenanceMode) {
                self._applyMaintenanceMode(data.maintenanceMode);
            }
            if (data.database !== undefined) {
                self._applyDatabase(data.database);
            }
            if (data.dataDeleted) {
                self._reloadAll();
            }
            if (data.buildPlate !== undefined && self.loginState.loggedIn()) {
                self._applyBuildPlate(data.buildPlate);
            }
            if (data.buildPlateSwapped && self.loginState.loggedIn()) {
                self._showPlateSwap(data.buildPlateSwapped);
            }
            if (data.printStartBlocked && self.loginState.loggedIn()) {
                new PNotify({
                    title: gettext("Print start blocked"),
                    text: _.escape(
                        data.printStartBlocked.unavailable
                            ? gettext(
                                  "Loading files and print starts are blocked: maintenance mode status is unavailable."
                              )
                            : gettext(
                                  "A print was not started: the maintenance mode is on."
                              )
                    ),
                    type: "error"
                });
            }
            if (data.jobLoadBlocked && self.loginState.loggedIn()) {
                new PNotify({
                    title: gettext("File not loaded"),
                    text: _.escape(
                        data.jobLoadBlocked.unavailable
                            ? gettext(
                                  "Loading files and print starts are blocked: maintenance mode status is unavailable."
                              )
                            : gettext(
                                  "A file was not loaded: the maintenance mode is on."
                              )
                    ),
                    type: "error"
                });
            }
            // Switched on through MQTT while a job was in the way.
            if (data.maintenanceModeRefused && self.loginState.loggedIn()) {
                new PNotify({
                    title: gettext("Maintenance mode stays off"),
                    text: self._jobLoadedText(data.maintenanceModeRefused),
                    type: "error"
                });
            }
            if (data.maintenancePrintStarted && self.loginState.loggedIn()) {
                new PNotify({
                    title: gettext("Print started in maintenance mode"),
                    text: _.escape(
                        gettext(
                            "A print was started on the printer itself while the maintenance mode is on."
                        )
                    ),
                    type: "notice"
                });
            }
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: MaintenanceManagerProPlusViewModel,
        dependencies: [
            "settingsViewModel",
            "loginStateViewModel",
            "printerStateViewModel",
            "filesViewModel"
        ],
        elements: [
            "#navbar_plugin_MaintenanceManagerProPlus",
            "#tab_plugin_MaintenanceManagerProPlus"
        ]
    });

    /**
     * The settings dialog: its panes bind settings.plugins.<id>.*, the MQTT tab the adapter.
     *
     * @constructor
     * @param {Array} parameters - settingsViewModel.
     */
    function MaintenanceManagerProPlusSettingsViewModel(parameters) {
        var PLUGIN_ID = "MaintenanceManagerProPlus";
        var self = this;

        self.settingsViewModel = parameters[0];
        self.printerStateViewModel = parameters[1];
        // Set before binding, once the settings are loaded.
        self.settings = undefined;

        self.mqtt = MaintenanceManagerProPlusMqtt.createSettings(ko, {
            settings: function () {
                var settings = self.settingsViewModel.settings;
                if (!settings || !settings.plugins || !settings.plugins[PLUGIN_ID]) {
                    return null;
                }
                return settings.plugins[PLUGIN_ID];
            },
            keys: {
                enabled: "mqttEnabled",
                base: "mqttTopicBase",
                append: "mqttAppendInstance",
                instance: "mqttInstanceName",
                qos: "mqttQos",
                retain: "mqttRetain",
                interval: "mqttInterval",
                discovery: "mqttDiscoveryEnabled",
                prefix: "mqttDiscoveryPrefix"
            },
            topics: function () {
                return [
                    {suffix: "", note: gettext("counters")},
                    {suffix: "tasks", note: gettext("task states, always retained")},
                    {
                        suffix: "alert",
                        note: gettext(
                            "alerts, never retained; switched in the Alerts tab"
                        )
                    },
                    {
                        suffix: "status",
                        note: gettext("online / offline, always retained")
                    },
                    {
                        suffix: "filter/+/set",
                        note: gettext(
                            "subscribed: ON or OFF switches an air filter run by hand (+ is its id)"
                        )
                    },
                    {
                        suffix: "maintenance_mode/set",
                        note: gettext(
                            "subscribed: ON or OFF switches the maintenance mode"
                        )
                    }
                ];
            },
            fetchStatus: function () {
                return OctoPrint.get(
                    OctoPrint.getBlueprintUrl(PLUGIN_ID) + "mqtt/status"
                );
            },
            product: "MaintenanceManagerProPlus",
            defaults: {
                base: "octoprint/plugin/MaintenanceManagerProPlus",
                prefix: "homeassistant"
            },
            interval: {min: 1, max: 3600, step: 1},
            gettext: gettext
        });

        var format = MaintenanceManagerProPlusFormat;
        var counterLabels = {
            printTime: gettext("Print time"),
            powerOnTime: gettext("Power-on time"),
            prints: gettext("Prints"),
            bedHeater: gettext("Bed heater"),
            hotendHeater: gettext("Hotend heater"),
            chamberHeater: gettext("Chamber heater"),
            partFan: gettext("Part cooling fan"),
            hotendFan: gettext("Hotend fan"),
            auxFan: gettext("Auxiliary fan"),
            chamberFan: gettext("Chamber fan"),
            fan: gettext("Fan"),
            axisX: gettext("X axis"),
            axisY: gettext("Y axis"),
            axisZ: gettext("Z axis"),
            motor: gettext("Motor"),
            extruder: gettext("Extruder"),
            toolChanges: gettext("Tool changes"),
            filamentChanges: gettext("Filament changes"),
            airFilter: gettext("Air filter"),
            removedFilter: gettext("Deleted air filter")
        };
        /**
         * Return the full URL of a plugin blueprint route.
         *
         * @param {string} path - Route path.
         * @returns {string} URL.
         */
        var blueprint = function (path) {
            return OctoPrint.getBlueprintUrl(PLUGIN_ID) + path;
        };

        self.setup = MaintenanceManagerProPlusSetup.createSettings(ko, {
            settings: function () {
                var settings = self.settingsViewModel.settings;
                if (!settings || !settings.plugins || !settings.plugins[PLUGIN_ID]) {
                    return null;
                }
                return settings.plugins[PLUGIN_ID];
            },
            fetch: function () {
                return OctoPrint.get(
                    OctoPrint.getBlueprintUrl(PLUGIN_ID) + "printersetup"
                );
            },
            detect: function () {
                return OctoPrint.postJson(
                    OctoPrint.getBlueprintUrl(PLUGIN_ID) + "printersetup/detect",
                    {}
                );
            },
            counterLabel: function (key) {
                var data = self.setup ? self.setup.data() : null;
                var tools = data && data.profile ? data.profile.tools : 1;
                var labels = _.extend({}, counterLabels, {
                    fans: (data && data.fans) || [],
                    filters: (data && data.airFilters && data.airFilters.filters) || []
                });
                return format.counterLabel(key, labels, tools);
            },
            createFilter: function (body) {
                return OctoPrint.postJson(blueprint("filters"), body);
            },
            updateFilter: function (id, body) {
                return OctoPrint.putJson(
                    blueprint("filters/" + encodeURIComponent(id)),
                    body
                );
            },
            deleteFilter: function (id) {
                return OctoPrint.delete(blueprint("filters/" + encodeURIComponent(id)));
            },
            confirm: function (message, onProceed) {
                showConfirmationDialog({
                    title: gettext("Delete air filter"),
                    message: _.escape(message),
                    proceed: gettext("Delete"),
                    onproceed: onProceed
                });
            },
            formatDate: function (timestamp) {
                return formatDate(timestamp);
            },
            gettext: gettext
        });

        /** A jQuery request as a promise; a failure carries the server's message. */
        var request = function (jqXHR) {
            return new Promise(function (resolve, reject) {
                jqXHR
                    .done(function (data) {
                        resolve(data);
                    })
                    .fail(function (xhr) {
                        var errors = xhr && xhr.responseJSON && xhr.responseJSON.errors;
                        reject(
                            new Error(
                                errors && errors.length
                                    ? errors.join("; ")
                                    : gettext("The request failed.")
                            )
                        );
                    });
            });
        };

        /** A paragraph of a question: a text, or one with names, which are shown bold. */
        var paragraphHtml = function (paragraph) {
            if (_.isString(paragraph)) {
                return _.escape(paragraph);
            }
            return _.sprintf(
                _.escape(paragraph.text),
                _.mapValues(paragraph.names, function (name) {
                    return "<b>" + _.escape(name) + "</b>";
                })
            );
        };

        self.database = MaintenanceManagerProPlusDatabase.createSettings(ko, {
            settings: function () {
                var settings = self.settingsViewModel.settings;
                if (!settings || !settings.plugins || !settings.plugins[PLUGIN_ID]) {
                    return null;
                }
                return settings.plugins[PLUGIN_ID];
            },
            fetch: function () {
                return request(OctoPrint.get(blueprint("database")));
            },
            test: function (body) {
                return request(OctoPrint.postJson(blueprint("database/test"), body));
            },
            deleteData: function (body) {
                return request(OctoPrint.postJson(blueprint("database/delete"), body));
            },
            upgrade: function () {
                return request(OctoPrint.postJson(blueprint("database/upgrade"), {}));
            },
            downloadDump: function () {
                return MaintenanceManagerProPlusTransfer.download(
                    blueprint("database/dump"),
                    {gettext: gettext}
                );
            },
            confirm: function (texts, onProceed) {
                showConfirmationDialog(
                    _.extend({}, texts, {
                        // One paragraph, or several.
                        message: _.map([].concat(texts.message), paragraphHtml).join(
                            "<br><br>"
                        ),
                        onproceed: onProceed
                    })
                );
            },
            gettext: gettext
        });

        // ~~ Export / Import tab; it works on the database in use

        // What a CSV file holds: "tasks", "parts" or "history".
        self.transferKind = ko.observable("tasks");
        // What the tab offers to download.
        self.transferUrls = {
            csv: function () {
                return blueprint("export/" + self.transferKind());
            },
            example: function () {
                return blueprint("export/" + self.transferKind() + "/example");
            },
            database: function () {
                return blueprint("export/database");
            },
            dump: function () {
                return blueprint("database/dump");
            }
        };

        /** What this printer has in the database in use, by kind. */
        var ownCounts = function () {
            var data = self.database.data();
            return (data && data.own) || {tasks: "?", parts: "?", history: "?"};
        };

        /**
         * Asks before data is replaced.
         *
         * @param {string} text - What is lost.
         * @param {Object} counts - Its numbers by placeholder.
         * @param {File} file - The file to import.
         * @returns {Promise<boolean>} Whether to go on.
         */
        var confirmReplace = function (text, counts, file) {
            var message = _.sprintf(text, _.extend({file: _.escape(file.name)}, counts));
            if (self.transfer.hasDump()) {
                message += " " + gettext("The data of other printers stays as it is.");
            }
            return new Promise(function (resolve) {
                showConfirmationDialog({
                    title: gettext("Replace data"),
                    message: message + " " + gettext("A backup is made first."),
                    question: gettext("Do you really want to replace it?"),
                    cancel: gettext("Keep data"),
                    proceed: gettext("Replace data"),
                    proceedClass: "danger",
                    nofade: true,
                    onproceed: function () {
                        resolve(true);
                    },
                    onclose: function () {
                        resolve(false);
                    }
                });
            });
        };

        /** Asks before a CSV file replaces the tasks, the parts or the history. */
        var confirmReplaceCsv = function (file) {
            var kind = self.transferKind();
            var texts = {
                tasks: gettext(
                    "All %(count)s task(s) of this printer are deleted and replaced by those in %(file)s. The task history stays as it is."
                ),
                parts: gettext(
                    "All %(count)s part(s) of this printer are deleted and replaced by those in %(file)s."
                ),
                history: gettext(
                    "All %(count)s entries in the task history of this printer are deleted and replaced by those in %(file)s."
                )
            };
            return confirmReplace(texts[kind], {count: ownCounts()[kind]}, file);
        };

        /** Asks before a database file or a dump replaces everything. */
        var confirmReplaceAll = function (file) {
            return confirmReplace(
                gettext(
                    "All data of this printer is deleted and replaced by that in %(file)s: %(tasks)s task(s), %(parts)s part(s), %(history)s entries in the task history, and all counters, guides and air filters."
                ),
                ownCounts(),
                file
            );
        };

        /**
         * Sends a file to an import route.
         *
         * @param {string} path - Route.
         * @param {File} file - The file.
         * @param {Object} fields - Further form fields.
         * @param {function(Object): string} describe - Puts the answer into words.
         * @returns {Promise<string>} The result.
         */
        var importFile = function (path, file, fields, describe) {
            return MaintenanceManagerProPlusTransfer.upload(
                blueprint(path),
                file,
                fields,
                {gettext: gettext, headers: OctoPrint.getRequestHeaders("POST")}
            ).then(function (answer) {
                self.database.refresh();
                return describe(answer);
            });
        };

        /** The result of a CSV import. */
        var csvResult = function (answer) {
            var text = _.sprintf(gettext("%(count)s row(s) were imported."), {
                count: answer.imported
            });
            if (answer.skipped > 0) {
                text +=
                    " " +
                    _.sprintf(gettext("%(count)s were already there."), {
                        count: answer.skipped
                    });
            }
            return [text].concat(answer.warnings || []).join("\n");
        };

        /** The import of a whole database: only administrators, only replacing. */
        var databaseImport = function (path) {
            return {
                mode: "replace",
                confirm: confirmReplaceAll,
                send: function (file) {
                    return importFile(path, file, {}, function (answer) {
                        return _.sprintf(
                            gettext(
                                "The data was replaced: %(tasks)s task(s), %(parts)s part(s), %(history)s entries in the task history."
                            ),
                            answer
                        );
                    });
                }
            };
        };

        self.transfer = MaintenanceManagerProPlusTransfer.create(ko, {
            gettext: gettext,
            database: function () {
                var database = self.database.database();
                if (!database || database.status !== "ok") {
                    return "";
                }
                return database.external ? "mysql" : "local";
            },
            printing: function () {
                return self.printerStateViewModel.isBusy();
            },
            backup: function () {
                return MaintenanceManagerProPlusTransfer.request(
                    blueprint("import/backup"),
                    {method: "POST", headers: OctoPrint.getRequestHeaders("POST")},
                    {gettext: gettext}
                ).then(function (answer) {
                    var url = blueprint(
                        "import/backup/" + encodeURIComponent(answer.fileName)
                    );
                    return [{url: answer.downloadable ? url : ""}];
                });
            },
            imports: {
                csv: {
                    confirm: confirmReplaceCsv,
                    send: function (file, mode) {
                        return importFile(
                            "import/csv",
                            file,
                            {kind: self.transferKind(), mode: mode},
                            csvResult
                        );
                    }
                },
                database: databaseImport("import/database"),
                dump: databaseImport("import/dump")
            }
        });
        // A file chosen for one kind does not fit another.
        self.transferKind.subscribe(self.transfer.reset);

        /**
         * Handle a plugin message: apply pushed counters, tasks, status and alerts.
         *
         * @param {string} plugin - Plugin identifier.
         * @param {Object} data - Message payload.
         */
        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== PLUGIN_ID || !data) {
                return;
            }
            if (data.database !== undefined) {
                self.database.applyStatus(data.database);
            }
            if (data.dataDeleted) {
                self.setup.forgetFilters(data.disabledFilters);
            }
        };

        /** Binds the plugin's settings once they are loaded. */
        self.onBeforeBinding = function () {
            self.settings = self.settingsViewModel.settings;
        };

        /** Refreshes the MQTT status line, the printer setup and the database state. */
        self.onSettingsShown = function () {
            self.mqtt.refresh();
            self.setup.refresh();
            self.database.refresh();
            self.transfer.reset();
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: MaintenanceManagerProPlusSettingsViewModel,
        dependencies: ["settingsViewModel", "printerStateViewModel"],
        elements: ["#settings_plugin_MaintenanceManagerProPlus"]
    });
});
