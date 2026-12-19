/**
 * Database of the plugin: the "Database" settings tab (local SQLite or a shared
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
                        "The external database has scheme version %(database)s, this plugin needs %(plugin)s. Open Settings → Maintenance Manager Pro Plus → Database and press 'Upgrade database scheme'. Nothing is saved until then."
                    ),
                    {
                        database: database.databaseScheme,
                        plugin: database.pluginScheme
                    }
                )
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
                        "Another running OctoPrint (%(host)s) uses the instance name %(name)s in the external database. Give this instance its own name under Settings → Maintenance Manager Pro Plus → Database and restart. Nothing is saved until then."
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
     * Return how long ago something happened, as short translated text.
     *
     * @param {?number} seconds - Age in seconds, or null if stopped.
     * @param {Function} [t] - Translation function.
     * @returns {string} Age text.
     */
    function ageText(seconds, t) {
        t = t || identity;
        if (seconds === null || seconds === undefined) {
            return t("stopped");
        }
        if (seconds < 90) {
            return t("just now");
        }
        if (seconds < 5400) {
            return fill(t("%(count)s min ago"), {count: Math.round(seconds / 60)});
        }
        if (seconds < 129600) {
            return fill(t("%(count)s h ago"), {count: Math.round(seconds / 3600)});
        }
        return fill(t("%(count)s days ago"), {count: Math.round(seconds / 86400)});
    }

    /** The instances that use the shared database, for the table. */
    function instanceRows(instances, t) {
        t = t || identity;
        return (instances || []).map(function (instance) {
            return {
                name: instance.name,
                host: instance.host || "",
                version: instance.pluginVersion || "",
                seen: instance.running
                    ? ageText(instance.lastSeenSeconds, t)
                    : t("stopped"),
                running: !!instance.running,
                self: !!instance.self
            };
        });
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

    /** What the local file holds of this instance, for the copy offer. */
    function localText(local, t) {
        t = t || identity;
        if (!local) {
            return "";
        }
        if (!local.exists) {
            return t("There is no local database to copy.");
        }
        if (local.error) {
            return local.error;
        }
        var rows = local.rows || {};
        return fill(
            t(
                "Local data of this instance: tasks %(tasks)s, history entries %(log)s, parts %(parts)s, guides %(guides)s, air filters %(filters)s."
            ),
            {
                tasks: rows.mmpp_maintenancetaskmodel || 0,
                log: rows.mmpp_maintenancelogmodel || 0,
                parts: rows.mmpp_partmodel || 0,
                guides: rows.mmpp_guidemodel || 0,
                filters: rows.mmpp_airfiltermodel || 0
            }
        );
    }

    /** The outcome of the copy at the last start. */
    function copyText(result, t) {
        t = t || identity;
        if (!result) {
            return "";
        }
        if (!result.success) {
            return fill(t("The local data was not copied: %(reason)s"), {
                reason: result.error || ""
            });
        }
        var text = fill(t("The local data was copied: %(count)s rows."), {
            count: sumRows(result.counts)
        });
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

    /** The outcome of a connection test. */
    function testText(result, t) {
        t = t || identity;
        if (!result) {
            return "";
        }
        if (!result.success) {
            return errorText(result.error, t) || t("The connection failed.");
        }
        var parts = [t("Connected.")];
        if (result.serverVersion) {
            parts.push(fill(t("Server %(version)s."), {version: result.serverVersion}));
        }
        if (result.charset && result.charset !== "utf8mb4") {
            parts.push(
                fill(
                    t(
                        "The database uses %(charset)s; the plugin's tables are switched to utf8mb4."
                    ),
                    {charset: result.charset}
                )
            );
        }
        if (result.scheme === null || result.scheme === undefined) {
            parts.push(
                t("No tables of this plugin yet: they are made at the next start.")
            );
        } else {
            parts.push(fill(t("Scheme version %(version)s."), {version: result.scheme}));
        }
        if (result.instances && result.instances.length) {
            parts.push(
                fill(t("Instances: %(names)s."), {names: result.instances.join(", ")})
            );
        }
        if (result.ownRows) {
            parts.push(
                t(
                    "It already holds data of this instance name, so the local data cannot be copied into it."
                )
            );
        }
        return parts.join(" ");
    }

    /** The connection settings in the dialog, for a test before saving. */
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

        self.data = ko.observable(null);
        self.loading = ko.observable(false);
        self.error = ko.observable("");
        self.testing = ko.observable(false);
        self.testResult = ko.observable(null);
        self.upgrading = ko.observable(false);
        self.upgradeText = ko.observable("");
        self.upgradeError = ko.observable("");

        self.useExternal = ko.pureComputed(function () {
            return !!value("external");
        });

        self.database = ko.pureComputed(function () {
            var data = self.data();
            return data ? data.database : null;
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

        self.schemeText = ko.pureComputed(function () {
            var database = self.database();
            if (!database) {
                return "";
            }
            return fill(t("Scheme version %(database)s (plugin %(plugin)s)"), {
                database:
                    database.databaseScheme === null ||
                    database.databaseScheme === undefined
                        ? "–"
                        : database.databaseScheme,
                plugin: database.pluginScheme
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

        self.instances = ko.pureComputed(function () {
            var data = self.data();
            return instanceRows(data ? data.instances : [], t);
        });

        self.localText = ko.pureComputed(function () {
            var data = self.data();
            return localText(data ? data.local : null, t);
        });

        self.copyText = ko.pureComputed(function () {
            var database = self.database();
            return copyText(database ? database.copyResult : null, t);
        });

        self.copyFailed = ko.pureComputed(function () {
            var database = self.database();
            return !!(database && database.copyResult && !database.copyResult.success);
        });

        self.testText = ko.pureComputed(function () {
            return testText(self.testResult(), t);
        });

        self.testOk = ko.pureComputed(function () {
            var result = self.testResult();
            return !!(result && result.success);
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

        /** Loads the state of the database and the instances sharing it. */
        self.refresh = function () {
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
        };

        /** Tries the connection settings in the dialog, saved or not. */
        self.test = function () {
            self.testing(true);
            self.testResult(null);
            var password = setting("password");
            var body = connectionBody({
                host: value("host"),
                port: value("port"),
                name: value("name"),
                user: value("user"),
                password: password === null ? undefined : unwrap(password)
            });
            return Promise.resolve(options.test(body))
                .then(function (result) {
                    self.testResult(result || null);
                })
                .catch(function () {
                    self.testResult({success: false, error: t("The test failed.")});
                })
                .then(function () {
                    self.testing(false);
                });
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
                                t("Upgraded from scheme version %(from)s to %(to)s."),
                                {from: result.from, to: result.to}
                            );
                            if (result.backup) {
                                text +=
                                    " " +
                                    fill(t("A backup is kept on the server: %(file)s"), {
                                        file: result.backup
                                    });
                            }
                            self.upgradeText(text);
                            return self.refresh();
                        })
                        .catch(function (error) {
                            self.upgradeError(
                                (error && error.message) || t("The upgrade failed.")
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
            self.upgradeError("");
            return Promise.resolve(options.downloadDump()).catch(function (error) {
                self.upgradeError(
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
        ageText: ageText,
        instanceRows: instanceRows,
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
