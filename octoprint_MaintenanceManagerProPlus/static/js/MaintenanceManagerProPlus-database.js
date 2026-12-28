/**
 * Database of the plugin: the "Storage" settings tab (local SQLite or a shared
 * MySQL/MariaDB), and the notice shown when the database is not usable. Built on
 * Knockout passed in, so it also runs under Node for the tests; exported as
 * `MaintenanceManagerProPlusDatabase` in the browser and as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var KEYS = {
        external: "databaseUseExternal",
        host: "databaseHost",
        port: "databasePort",
        name: "databaseName",
        user: "databaseUser",
        password: "databasePassword",
        copy: "databaseCopyOnStart",
        source: "databaseCopySourceName",
        instance: "instanceName"
    };

    /**
     * Return the text unchanged; fallback when no translation function is given.
     *
     * @param {string} text - Text.
     * @returns {string} The same text.
     */
    function identity(text) {
        return text;
    }

    /**
     * Return the value of an observable, or the value itself.
     *
     * @param {*} value - Observable or plain value.
     * @returns {*} The value.
     */
    function unwrap(value) {
        return typeof value === "function" ? value() : value;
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

    /** A reason sent by the server in the viewer's language; unknown ones as they are. */
    function errorText(error, t) {
        t = t || identity;
        var known = {
            "Access denied. Check the user name and password.": t(
                "Access denied. Check the user name and password."
            ),
            "The database does not exist on the server. Create it first.": t(
                "The database does not exist on the server. Create it first."
            ),
            "The database host is unknown. Check the host name.": t(
                "The database host is unknown. Check the host name."
            ),
            "Could not reach the database server. Check host and port.": t(
                "Could not reach the database server. Check host and port."
            ),
            "The database server did not answer in time.": t(
                "The database server did not answer in time."
            ),
            "The database server refused the connection.": t(
                "The database server refused the connection."
            ),
            "The secure connection to the database server failed.": t(
                "The secure connection to the database server failed."
            ),
            "The Python package cryptography is needed for this server.": t(
                "The Python package cryptography is needed for this server."
            ),
            "The MySQL driver (PyMySQL) is not installed.": t(
                "The MySQL driver (PyMySQL) is not installed."
            ),
            "Could not connect to the database. See the OctoPrint log for details.": t(
                "Could not connect to the database. See the OctoPrint log for details."
            ),
            "The local database could not be read": t(
                "The local database could not be read"
            ),
            "The local database scheme could not be upgraded; see the OctoPrint log": t(
                "The local database scheme could not be upgraded; see the OctoPrint log"
            ),
            "The backup before the scheme upgrade failed.": t(
                "The backup before the scheme upgrade failed."
            ),
            "The scheme upgrade failed.": t("The scheme upgrade failed."),
            "Another running OctoPrint uses this instance name in the external database":
                t(
                    "Another running OctoPrint uses this instance name in the external database"
                ),
            "The external database scheme is outdated; upgrade it in the settings": t(
                "The external database scheme is outdated; upgrade it in the settings"
            ),
            "The external database scheme is newer than this plugin; update the plugin":
                t(
                    "The external database scheme is newer than this plugin; update the plugin"
                ),
            "A print is running or paused: finish or cancel it first": t(
                "A print is running or paused: finish or cancel it first"
            ),
            "The database in use is not reachable: try again later or restart OctoPrint first":
                t(
                    "The database in use is not reachable: try again later or restart OctoPrint first"
                )
        };
        if (!error) {
            return "";
        }
        return Object.prototype.hasOwnProperty.call(known, error) ? known[error] : error;
    }

    /**
     * What to tell about the database state: {level, title, text}, or null when
     * all is well. level is "error" or "warning".
     */
    function statusNotice(database, t) {
        t = t || identity;
        if (!database) {
            return null;
        }
        var status = database.status;
        if (status === "connecting") {
            return {
                level: "error",
                title: t("External database not reachable"),
                text: fill(
                    t(
                        "Nothing is saved until it is reachable; it is tried again every 30 seconds. %(reason)s"
                    ),
                    {reason: errorText(database.error, t)}
                ).trim()
            };
        }
        if (status === "upgradeNeeded") {
            return {
                level: "error",
                title: t("Database scheme is outdated"),
                text: fill(
                    t(
                        "The external database has scheme version %(database)s, this plugin needs %(plugin)s. Open Settings → Maintenance Manager Pro Plus → Storage and press 'Upgrade database scheme'. Nothing is saved until then."
                    ),
                    {
                        database: database.databaseScheme,
                        plugin: database.pluginScheme
                    }
                )
            };
        }
        if (status === "upgradeFailed") {
            return {
                level: "error",
                title: t("Database scheme could not be upgraded"),
                text: fill(
                    t(
                        "%(reason)s The local database still has scheme version %(database)s, this plugin needs %(plugin)s. Nothing is saved until the upgrade works, and counters may show zero; the stored data is kept. The OctoPrint log tells the cause; a restart of OctoPrint tries again."
                    ),
                    {
                        reason: errorText(database.error, t),
                        database: database.databaseScheme,
                        plugin: database.pluginScheme
                    }
                ).trim()
            };
        }
        if (status === "newer") {
            return {
                level: "warning",
                title: t("Database scheme is newer than this plugin"),
                text: fill(
                    t(
                        "Another instance upgraded the external database to scheme version %(database)s. Update Maintenance Manager Pro Plus on this instance; until then nothing is saved."
                    ),
                    {database: database.databaseScheme}
                )
            };
        }
        if (status === "nameInUse") {
            return {
                level: "error",
                title: t("Instance name in use"),
                text: fill(
                    t(
                        "Another running OctoPrint (%(host)s) uses the instance name %(name)s in the external database. Give this instance its own name under Settings → Maintenance Manager Pro Plus → Storage and restart. Nothing is saved until then."
                    ),
                    {name: database.instanceName, host: database.error || "?"}
                )
            };
        }
        return null;
    }

    /** A key per notice, so the same notice pops up once per page. */
    function noticeKey(database) {
        var notice = statusNotice(database);
        return notice ? database.status + ":" + (database.databaseScheme || "") : "";
    }

    /**
     * Rows of the scheme table: the local file and, when selected, the external database
     * as last tested or else as in use.
     *
     * @param {?Object} data - Answer of `GET /database`.
     * @param {boolean} external - Whether the external database is selected.
     * @param {?Object} result - Answer of the connection test, if there is one.
     * @param {Function} [t] - Translation function.
     * @returns {Array} Title, scheme version and row counts of this instance.
     */
    function schemeRows(data, external, result, t) {
        t = t || identity;
        if (!data || !data.database) {
            return [];
        }

        /** One table row; what is not known shows as a dash. */
        function row(title, scheme, summary) {
            var rows = (summary && summary.rows) || {};
            /** Row count of a table. */
            function count(table) {
                return rows[table] === undefined ? "-" : rows[table];
            }
            return {
                title: title,
                scheme: scheme === null || scheme === undefined ? "-" : scheme,
                tasks: count("mmpp_maintenancetaskmodel"),
                log: count("mmpp_maintenancelogmodel")
            };
        }

        var local = data.local;
        var list = [row(t("Local SQLite"), local ? local.scheme : null, local)];
        if (external && result && result.success) {
            list.push(row(t("External"), result.scheme, result));
        } else if (external) {
            var inUse = data.database.external;
            list.push(
                row(
                    t("External"),
                    inUse ? data.database.databaseScheme : null,
                    data.external
                )
            );
        }
        return list;
    }

    /**
     * Add up row counts.
     *
     * @param {Object} rows - Row counts by table.
     * @returns {number} Total.
     */
    function sumRows(rows) {
        var total = 0;
        Object.keys(rows || {}).forEach(function (key) {
            total += Number(rows[key]) || 0;
        });
        return total;
    }

    /** What a copy would take from the local file. */
    function localText(local, t) {
        t = t || identity;
        if (!local) {
            return "";
        }
        if (!local.exists) {
            return t("There is no local database to copy.");
        }
        if (local.error) {
            return errorText(local.error, t);
        }
        var rows = local.rows || {};
        return fill(
            t(
                "Local data of %(name)s: tasks %(tasks)s, history entries %(log)s, parts %(parts)s, guides %(guides)s, air filters %(filters)s."
            ),
            {
                name: local.instanceName,
                tasks: rows.mmpp_maintenancetaskmodel || 0,
                log: rows.mmpp_maintenancelogmodel || 0,
                parts: rows.mmpp_partmodel || 0,
                guides: rows.mmpp_guidemodel || 0,
                filters: rows.mmpp_airfiltermodel || 0
            }
        );
    }

    /**
     * Why the start would refuse to copy the local data, as far as it is known before.
     *
     * @param {?Object} data - Answer of `GET /database`.
     * @param {?Object} result - Answer of the connection test, if there is one.
     * @param {Function} [t] - Translation function.
     * @returns {string} The reason, empty without one.
     */
    function copyProblem(data, result, t) {
        t = t || identity;
        if (!data || !data.database || !data.local) {
            return "";
        }
        var local = data.local;
        var pluginScheme = data.database.pluginScheme;
        var target = result || {};
        if (target.nameInUse) {
            return fill(
                t(
                    "Another running OctoPrint uses the name %(name)s in the external database: enter a different name above and test again."
                ),
                {name: target.instanceName}
            );
        }
        if (!local.exists || local.error) {
            return localText(local, t);
        }
        if (!sumRows(local.rows)) {
            return fill(t("There is no local data of %(name)s to copy."), {
                name: local.instanceName
            });
        }
        if (local.scheme > pluginScheme) {
            return t("The local database has a newer scheme than this plugin.");
        }
        if (sumRows(target.rows)) {
            var text = fill(
                t(
                    "The external database already holds data of %(name)s, so the local data cannot be copied into it."
                ),
                {name: target.instanceName}
            );
            // An instance using the external database finds its own data there.
            return data.database.external
                ? text
                : text +
                      " " +
                      t(
                          "If that is another OctoPrint, enter a different name above and test again."
                      );
        }
        if (typeof target.scheme === "number" && target.scheme !== pluginScheme) {
            return fill(
                t("The local data can only be copied into scheme version %(version)s."),
                {version: pluginScheme}
            );
        }
        return "";
    }

    /** The outcome of the copy at the last start. */
    function copyText(result, t) {
        t = t || identity;
        if (!result) {
            return "";
        }
        if (!result.success) {
            return fill(t("Copying failed: %(reason)s"), {reason: result.error || ""});
        }
        var text = fill(t("Copied %(count)s rows."), {count: sumRows(result.counts)});
        var parts = result.parts || {};
        var changed = Object.keys(parts).filter(function (old) {
            return String(parts[old]) !== String(old);
        });
        if (changed.length) {
            text +=
                " " +
                fill(t("New part numbers: %(list)s."), {
                    list: changed
                        .map(function (old) {
                            return "#" + old + " → #" + parts[old];
                        })
                        .join(", ")
                });
        }
        return text;
    }

    /** Why the data was not deleted. */
    function deleteProblem(error, t) {
        var logged = "Deleting failed. See octoprint.log for details.";
        var reason = (error && error.message) || logged;
        return reason === logged
            ? t("Deleting failed. See octoprint.log for details.")
            : fill(t("Deleting failed: %(error)s"), {error: errorText(reason, t)});
    }

    /** The outcome of a connection test. */
    function testText(result, t) {
        t = t || identity;
        if (!result) {
            return "";
        }
        if (!result.success) {
            return errorText(result.error, t) || t("The connection failed.");
        }
        return t("Database connection successful");
    }

    /** The settings in the dialog a connection test depends on, for one before saving. */
    function connectionBody(values) {
        var body = {
            databaseHost: String(values.host || "").trim(),
            databasePort: Number(values.port) || 3306,
            databaseName: String(values.name || "").trim(),
            databaseUser: String(values.user || "").trim()
        };
        if (typeof values.password === "string") {
            body.databasePassword = values.password;
        }
        if (typeof values.instance === "string") {
            body.instanceName = values.instance.trim();
        }
        return body;
    }

    /**
     * Create the view model of the database settings.
     *
     * @param {Object} ko - Knockout.
     * @param {Object} options - Settings, API and translation options.
     * @returns {Object} View model.
     */
    function createSettings(ko, options) {
        var t = options.gettext || identity;
        var self = {};

        /**
         * Return the observable of a database setting.
         *
         * @param {string} key - Logical setting key.
         * @returns {?Function} The observable, or null.
         */
        function setting(key) {
            var settings = options.settings();
            return settings && settings[KEYS[key]] ? settings[KEYS[key]] : null;
        }

        /**
         * Return the value of a database setting.
         *
         * @param {string} key - Logical setting key.
         * @returns {*} The value.
         */
        function value(key) {
            return unwrap(setting(key));
        }

        /** The connection settings in the dialog, saved or not. */
        function dialogConnection() {
            var password = setting("password");
            return connectionBody({
                host: value("host"),
                port: value("port"),
                name: value("name"),
                user: value("user"),
                password: password === null ? undefined : unwrap(password),
                instance: value("instance")
            });
        }

        self.data = ko.observable(null);
        self.loading = ko.observable(false);
        self.error = ko.observable("");
        self.testing = ko.observable(false);
        // The last test, the connection settings it was made with and whether it was quiet.
        var lastTest = ko.observable(null);
        self.dumpError = ko.observable("");
        self.deleting = ko.observable(false);
        self.deleteText = ko.observable("");
        self.deleteFailed = ko.observable(false);
        self.upgrading = ko.observable(false);
        self.upgradeText = ko.observable("");
        self.upgradeError = ko.observable("");

        self.useExternal = ko.pureComputed(function () {
            return !!value("external");
        });

        self.localBusy = ko.pureComputed(function () {
            return self.loading() && !self.useExternal();
        });

        self.externalBusy = ko.pureComputed(function () {
            return (
                (self.loading() || self.testing() || self.deleting()) &&
                self.useExternal()
            );
        });

        self.database = ko.pureComputed(function () {
            var data = self.data();
            return data ? data.database : null;
        });

        self.fileLocation = ko.pureComputed(function () {
            var database = self.database();
            return database ? database.fileLocation : "";
        });

        self.canAdmin = ko.pureComputed(function () {
            var data = self.data();
            return !!(data && data.canAdmin);
        });

        self.inUseText = ko.pureComputed(function () {
            var database = self.database();
            if (!database) {
                return "";
            }
            if (!database.external) {
                return fill(t("Local SQLite file %(file)s"), {
                    file: database.fileLocation || ""
                });
            }
            return fill(t("External database %(name)s on %(host)s"), {
                name: database.name || "",
                host: database.host || ""
            });
        });

        self.notice = ko.pureComputed(function () {
            return statusNotice(self.database(), t);
        });

        self.restartRequired = ko.pureComputed(function () {
            var database = self.database();
            return !!(database && database.restartRequired);
        });

        self.upgradeAvailable = ko.pureComputed(function () {
            var database = self.database();
            return !!(
                database &&
                database.external &&
                database.status === "upgradeNeeded"
            );
        });

        self.dumpAvailable = ko.pureComputed(function () {
            var database = self.database();
            return !!(
                database &&
                database.external &&
                database.status !== "connecting" &&
                self.canAdmin()
            );
        });

        self.schemeRows = ko.pureComputed(function () {
            return schemeRows(self.data(), self.useExternal(), self.testResult(), t);
        });

        self.pluginScheme = ko.pureComputed(function () {
            var database = self.database();
            return database ? database.pluginScheme : "";
        });

        self.copyText = ko.pureComputed(function () {
            var database = self.database();
            return copyText(database ? database.copyResult : null, t);
        });

        self.copyFailed = ko.pureComputed(function () {
            var database = self.database();
            return !!(database && database.copyResult && !database.copyResult.success);
        });

        // Nothing once the settings in the dialog are not the tested ones.
        self.testResult = ko.pureComputed(function () {
            var last = lastTest();
            return last && last.connection === JSON.stringify(dialogConnection())
                ? last.result
                : null;
        });

        self.testText = ko.pureComputed(function () {
            return self.testOk() && lastTest().quiet
                ? ""
                : testText(self.testResult(), t);
        });

        self.testOk = ko.pureComputed(function () {
            var result = self.testResult();
            return !!(result && result.success);
        });

        // The local data is copied at the next start.
        self.copyPending = ko.pureComputed(function () {
            return !!value("copy");
        });

        // Taken back here only: the server still copies until the settings are saved.
        self.undoUnsaved = ko.pureComputed(function () {
            var database = self.database();
            return !!(database && database.copyRequested) && !self.copyPending();
        });

        /** What the database in use holds, or null if the dialog describes another one. */
        function inUseResult() {
            var data = self.data();
            var database = self.database();
            if (!data || !data.external || !database || !database.external) {
                return null;
            }
            var dialog = dialogConnection();
            return dialog.databaseHost === database.host &&
                dialog.databaseName === database.name &&
                dialog.instanceName === database.instanceName
                ? {rows: data.external.rows, instanceName: database.instanceName}
                : null;
        }

        // Data in the database in use are a reason without a test as well.
        self.copyProblem = ko.pureComputed(function () {
            var target = self.testOk() ? self.testResult() : inUseResult();
            var isKnown = self.testOk() || !!(target && sumRows(target.rows));
            if (!self.copyPending() && !(self.useExternal() && isKnown)) {
                return "";
            }
            return copyProblem(self.data(), target, t);
        });

        self.canCopy = ko.pureComputed(function () {
            var data = self.data();
            return (
                !!(data && data.local) &&
                self.testOk() &&
                !self.copyPending() &&
                !self.copyProblem()
            );
        });

        var statusRevision = 0;
        /**
         * Take a pushed database status.
         *
         * @param {Object} database - Database status.
         */
        self.applyStatus = function (database) {
            statusRevision += 1;
            self.data(Object.assign({}, self.data(), {database: database}));
        };

        /** Drops the outcomes shown so far. */
        function resetOutcomes() {
            self.dumpError("");
            self.deleteText("");
            lastTest(null);
        }

        /** Opens the settings anew: without old outcomes and with the current state. */
        self.refresh = function () {
            resetOutcomes();
            return load();
        };

        /** Loads the state of the database and what it holds of this instance. */
        function load() {
            var revision = statusRevision;
            self.loading(true);
            self.error("");
            return Promise.resolve(options.fetch())
                .then(function (data) {
                    if (revision !== statusRevision) {
                        data = Object.assign({}, data, {database: self.database()});
                    }
                    self.data(data || null);
                })
                .catch(function () {
                    self.error(t("Could not load the database state."));
                })
                .then(function () {
                    self.loading(false);
                });
        }

        /** Tries the connection settings in the dialog, saved or not. */
        self.test = function () {
            self.deleteText("");
            return runTest(false);
        };

        /**
         * Try the connection settings in the dialog.
         *
         * @param {boolean} quiet - Take over the numbers, but do not tell that it worked.
         * @returns {Promise} Settled when the result is shown.
         */
        function runTest(quiet) {
            var connection = dialogConnection();
            self.testing(true);
            lastTest(null);
            return Promise.resolve(options.test(connection))
                .catch(function () {
                    return {success: false, error: t("The test failed.")};
                })
                .then(function (result) {
                    lastTest({
                        connection: JSON.stringify(connection),
                        result: result,
                        quiet: quiet
                    });
                    self.testing(false);
                });
        }

        /** Asks, then deletes the data of this instance in the external database. */
        self.deleteData = function () {
            options.confirm(
                {
                    title: t("Delete maintenance data"),
                    message: [
                        {
                            text: t(
                                "All maintenance data of %(instance)s in the external database %(database)s will be deleted, also that of another OctoPrint with the same name. Data of other names is kept. This cannot be undone."
                            ),
                            names: {
                                instance: self.database().instanceName,
                                database: value("name")
                            }
                        },
                        t(
                            "This covers counters, tasks, history, parts, guides and air filters. If this database is in use, counting starts again at zero."
                        )
                    ],
                    question: t("Do you really want to delete it?"),
                    cancel: t("Keep data"),
                    proceed: t("Delete data"),
                    proceedClass: "danger"
                },
                function () {
                    resetOutcomes();
                    self.deleting(true);
                    return Promise.resolve(options.deleteData(dialogConnection()))
                        .then(function (result) {
                            self.deleteFailed(false);
                            self.deleteText(
                                fill(t("Deleted %(count)s rows."), {
                                    count: result.deletedRowCount
                                })
                            );
                            return load().then(function () {
                                return runTest(true);
                            });
                        })
                        .catch(function (error) {
                            self.deleteFailed(true);
                            self.deleteText(deleteProblem(error, t));
                        })
                        .then(function () {
                            self.deleting(false);
                        });
                }
            );
        };

        /** Asks, then marks the local data to be copied at the next start. */
        self.copy = function () {
            var local = self.data().local;
            options.confirm(
                {
                    title: t("Copy data from internal database"),
                    message: [
                        localText(local, t),
                        t(
                            "The counters in the external database are replaced. Copied rows get new numbers: Home Assistant entities of parts, air filters and tasks are made anew, and build plate marks with a part number (mmpp_plate = #12) must be changed to the new number."
                        )
                    ],
                    proceed: t("Copy at the next start")
                },
                function () {
                    // The name the data has now: another one may apply at the next start.
                    if (!value("source")) {
                        setting("source")(local.instanceName);
                    }
                    setting("copy")(true);
                }
            );
        };

        /** Takes the copy at the next start back. */
        self.undoCopy = function () {
            var database = self.database();
            setting("copy")(false);
            // A name set by hand in config.yaml stays.
            if (database && value("source") === database.instanceName) {
                setting("source")("");
            }
        };

        /** Downloads a dump of the database first, then upgrades its scheme. */
        self.upgrade = function () {
            options.confirm(
                {
                    title: t("Upgrade database scheme"),
                    message: t(
                        "This changes the shared database for every instance using it. Instances with an older version of this plugin can only read it afterwards. A backup (SQL dump) is downloaded first."
                    ),
                    proceed: t("Download backup and upgrade")
                },
                function () {
                    self.upgrading(true);
                    self.upgradeText("");
                    self.upgradeError("");
                    Promise.resolve(options.downloadDump())
                        .then(function () {
                            return options.upgrade();
                        })
                        .then(function (result) {
                            var text = fill(
                                t(
                                    "Database scheme upgraded to version %(version)s. The backup was downloaded."
                                ),
                                {version: result.to}
                            );
                            if (result.backup) {
                                text +=
                                    " " +
                                    fill(
                                        t("Another one is kept on the server: %(file)s"),
                                        {file: result.backup}
                                    );
                            }
                            self.upgradeText(text);
                            return self.refresh();
                        })
                        .catch(function (error) {
                            self.upgradeError(
                                (error && error.message) ||
                                    t(
                                        "Scheme upgrade failed. See octoprint.log for details."
                                    )
                            );
                        })
                        .then(function () {
                            self.upgrading(false);
                        });
                }
            );
        };

        /** Downloads a dump of the plugin's tables in the external database. */
        self.dump = function () {
            // The test still counts for copying, only its message goes.
            var test = self.testOk()
                ? Object.assign({}, lastTest(), {quiet: true})
                : null;
            resetOutcomes();
            lastTest(test);
            return Promise.resolve(options.downloadDump()).catch(function (error) {
                self.dumpError(
                    (error && error.message) || t("The dump could not be downloaded.")
                );
            });
        };

        return self;
    }

    var api = {
        KEYS: KEYS,
        errorText: errorText,
        statusNotice: statusNotice,
        noticeKey: noticeKey,
        schemeRows: schemeRows,
        localText: localText,
        copyText: copyText,
        testText: testText,
        connectionBody: connectionBody,
        createSettings: createSettings
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusDatabase = api;
    }
})(typeof window !== "undefined" ? window : null);
