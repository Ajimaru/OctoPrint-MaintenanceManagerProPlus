/*
 * View model for MaintenanceManagerProPlus: navbar menu, tab with the maintenance tasks
 * and the optional popup.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */
$(function () {
    function MaintenanceManagerProPlusViewModel(parameters) {
        var PLUGIN_ID = "MaintenanceManagerProPlus"; // from setup.py plugin_identifier
        var TAB_ID = "#tab_plugin_" + PLUGIN_ID;
        // Sub-tabs of the Maintenance tab.
        var TASKS_TAB = "#mmpp_tab_tasks";
        var HISTORY_TAB = "#mmpp_tab_history";
        var format = MaintenanceManagerProPlusFormat;
        var self = this;

        self.settingsViewModel = parameters[0];
        // Checked with loggedIn: isUser only means membership in the "users" group.
        self.loginState = parameters[1];
        self.apiClient = new MaintenanceManagerProPlusAPIClient(PLUGIN_ID, BASEURL);

        // Raw values as sent by the server: seconds, millimetres, Unix timestamp.
        self.counters = ko.observable(null);

        self._pluginSettings = function () {
            var settings = self.settingsViewModel.settings;
            if (!settings || !settings.plugins || !settings.plugins[PLUGIN_ID]) {
                return null;
            }
            return settings.plugins[PLUGIN_ID];
        };

        self._locale = function () {
            return typeof LOCALE !== "undefined" && LOCALE ? LOCALE : undefined;
        };

        self.timeFormat = ko.pureComputed(function () {
            var settings = self._pluginSettings();
            return settings ? settings.timeFormat() : "dhms";
        });

        self.labels = {
            printTime: gettext("Print time"),
            bedHeater: gettext("Bed heater"),
            hotendHeater: gettext("Hotend heater"),
            chamberHeater: gettext("Chamber heater"),
            axisX: gettext("X axis"),
            axisY: gettext("Y axis"),
            axisZ: gettext("Z axis"),
            extruder: gettext("Extruder"),
            days: gettext("Days"),
            noCounter: gettext("None (days only)")
        };

        self.rows = ko.pureComputed(function () {
            return format.counterRows(self.counters(), {
                labels: self.labels,
                locale: self._locale(),
                timeFormat: self.timeFormat()
            });
        });

        self.trackingSince = ko.pureComputed(function () {
            var counters = self.counters();
            if (!counters || !counters.trackingStarted) {
                return "-";
            }
            return formatDate(counters.trackingStarted);
        });

        // ~~ maintenance tasks

        // Tasks as sent by the server, each with its due state.
        self.tasks = ko.observableArray([]);
        self.availableCounters = ko.observableArray([]);
        self.canManage = ko.observable(false);
        // Log entries, newest first; the history sub-tab filters them by task.
        self.history = ko.observableArray([]);
        self.HISTORY_LIMIT = 500;

        self.taskRows = ko.pureComputed(function () {
            var rows = format.taskRows(self.tasks(), {
                labels: self.labels,
                locale: self._locale(),
                counters: self.availableCounters()
            });
            // Most urgent first; tasks without a known progress last.
            return rows.sort(function (a, b) {
                var pa = a.task.state && a.task.state.progress !== null ? a.task.state.progress : -1;
                var pb = b.task.state && b.task.state.progress !== null ? b.task.state.progress : -1;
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
            return count === 1 ? gettext("1 task due") : _.sprintf(gettext("%(count)d tasks due"), {count: count});
        });
        self.soonText = ko.pureComputed(function () {
            var count = self.soonCount();
            return count === 1
                ? gettext("1 task due soon")
                : _.sprintf(gettext("%(count)d tasks due soon"), {count: count});
        });

        self.historyFilter = ko.observable("");
        self.historyFilterOptions = ko.pureComputed(function () {
            return [{value: "", text: gettext("All tasks")}].concat(format.historyFilterOptions(self.history()));
        });
        self.historyRows = ko.pureComputed(function () {
            var options = {
                labels: self.labels,
                locale: self._locale(),
                counters: self.availableCounters(),
                tasks: self.tasks()
            };
            return format.historyRows(self.history(), options, self.historyFilter()).map(function (row) {
                row.date = row.doneAt ? formatDate(row.doneAt) : "-";
                return row;
            });
        });

        self.formatSince = function (timestamp) {
            return timestamp ? formatDate(timestamp) : "-";
        };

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

        self.loadTasks = function () {
            self.apiClient.callTasks().done(self._applyTasks);
        };

        self.loadHistory = function () {
            self.apiClient.callLog(self.HISTORY_LIMIT).done(function (data) {
                if (data && data.log) {
                    self.history(data.log);
                }
            });
        };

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

        // ~~ task dialog (add and edit)

        self.TASK_DIALOG = "#mmpp_task_dialog";
        self.editor = {
            taskId: ko.observable(null),
            name: ko.observable(""),
            counter: ko.observable(""),
            interval: ko.observable(""),
            intervalDays: ko.observable(""),
            durationMinutes: ko.observable(""),
            notes: ko.observable(""),
            recurring: ko.observable(true),
            lastDone: ko.observable(""),
            errors: ko.observableArray([]),
            saving: ko.observable(false)
        };
        self.editor.isNew = ko.pureComputed(function () {
            return self.editor.taskId() === null;
        });
        self.editor.title = ko.pureComputed(function () {
            return self.editor.isNew() ? gettext("Add maintenance task") : gettext("Edit maintenance task");
        });
        self.editor.unit = ko.pureComputed(function () {
            return self.editor.counter() ? format.dialogUnit(self.editor.counter()) : "";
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
                    return {value: key, text: format.counterLabel(key, self.labels, tools)};
                })
            );
        });

        var numberOrNull = function (value) {
            var text = String(value === null || value === undefined ? "" : value).trim().replace(",", ".");
            if (text === "") {
                return null;
            }
            var number = Number(text);
            // Sent as typed, so the server reports a wrong entry.
            return isFinite(number) ? number : text;
        };

        self.showTaskDialog = function (task) {
            var editor = self.editor;
            editor.taskId(task ? task.id : null);
            editor.name(task ? task.name : "");
            editor.counter(task && task.counter ? task.counter : "");
            var interval = task && task.counter ? format.toDialogUnits(task.counter, task.interval) : null;
            editor.interval(interval === null ? "" : String(Math.round(interval * 1000) / 1000));
            editor.intervalDays(task && task.intervalDays ? String(task.intervalDays) : "");
            editor.durationMinutes(task && task.durationMinutes ? String(task.durationMinutes) : "");
            editor.notes(task ? task.notes || "" : "");
            editor.recurring(task ? task.recurring !== false : true);
            editor.lastDone("");
            editor.errors([]);
            editor.saving(false);
            $(self.TASK_DIALOG).modal("show");
        };

        self.editTask = function (row) {
            self.showTaskDialog(row.task);
        };

        self.saveTask = function () {
            var editor = self.editor;
            var counter = editor.counter() || null;
            var interval = null;
            if (counter) {
                interval = numberOrNull(editor.interval());
                if (typeof interval === "number") {
                    interval = format.fromDialogUnits(counter, interval);
                }
            }
            var data = {
                name: editor.name(),
                counter: counter,
                interval: interval,
                intervalDays: numberOrNull(editor.intervalDays()),
                durationMinutes: numberOrNull(editor.durationMinutes()),
                notes: editor.notes(),
                recurring: Boolean(editor.recurring())
            };
            if (editor.isNew()) {
                data.lastDone = format.dateInputToTimestamp(editor.lastDone(), new Date());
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

        // A completed one-time task (a history row) comes back and counts from now.
        self.repeatTask = function (row) {
            self.apiClient
                .repeatTask(row.taskId)
                .done(self._applyTasks)
                .fail(function (jqXHR) {
                    self._notifyError(jqXHR);
                });
        };

        self.deleteTask = function (row) {
            showConfirmationDialog({
                title: gettext("Delete maintenance task"),
                message: _.sprintf(
                    gettext('The task "%(name)s" will be deleted. Its log entries are kept.'),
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

        self._notifyError = function (jqXHR) {
            new PNotify({
                title: gettext("Maintenance tasks"),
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
            note: ko.observable(""),
            date: ko.observable(""),
            today: ko.observable(""),
            errors: ko.observableArray([]),
            saving: ko.observable(false)
        };

        self.showDoneDialog = function (row) {
            var today = format.dateInputValue(new Date());
            self.done.taskId(row.id);
            self.done.name(row.name);
            self.done.recurring(row.recurring !== false);
            self.done.note("");
            self.done.today(today);
            self.done.date(today);
            self.done.errors([]);
            self.done.saving(false);
            $(self.DONE_DIALOG).modal("show");
        };

        self.saveDone = function () {
            var done = self.done;
            done.saving(true);
            done.errors([]);
            self.apiClient
                .markTaskDone(done.taskId(), {
                    note: done.note(),
                    doneAt: format.dateInputToTimestamp(done.date(), new Date())
                })
                .done(function (response) {
                    self._applyTasks(response);
                    self.loadHistory();
                    $(self.DONE_DIALOG).modal("hide");
                })
                .fail(function (jqXHR) {
                    done.errors(self._errorMessages(jqXHR));
                })
                .always(function () {
                    done.saving(false);
                });
        };

        self.loadCounters = function () {
            self.apiClient.callCounters(function (data) {
                if (data && data.counters) {
                    self.counters(data.counters);
                }
            });
        };

        self.openTab = function () {
            $('#tabs a[href="' + TAB_ID + '"]').tab("show");
        };

        self.openTasks = function () {
            self.openTab();
            $('#mmpp_tabs a[href="' + TASKS_TAB + '"]').tab("show");
        };

        self._historyShown = function () {
            return $(TAB_ID).hasClass("active") && $(HISTORY_TAB).hasClass("active");
        };

        // ~~ optional popup

        self.popup = null;

        self.popupHtml = ko.pureComputed(function () {
            var html = '<table class="mmpp-popup-table">';
            self.rows().forEach(function (row) {
                html += "<tr><th>" + _.escape(row.label) + "</th><td>" + _.escape(row.text) + "</td></tr>";
            });
            html += "</table>";
            html += '<div class="mmpp-popup-since">' + _.escape(gettext("Tracking since")) + " " +
                _.escape(self.trackingSince()) + "</div>";
            return html;
        });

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

        self.hidePopup = function () {
            if (!self.popup) {
                return;
            }
            var popup = self.popup;
            self.popup = null;
            popup.remove();
        };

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

        // ~~ OctoPrint hooks

        self.onBeforeBinding = function () {
            var settings = self._pluginSettings();
            if (settings) {
                settings.showPopup.subscribe(self.applyPopupSetting);
            }
        };

        // Bootstrap modals inside the tab pane would sit in its stacking context;
        // moved nodes keep their bindings.
        self.onAfterBinding = function () {
            $(self.TASK_DIALOG).appendTo("body");
            $(self.DONE_DIALOG).appendTo("body");
            // Another browser may have completed a task meanwhile.
            $('#mmpp_tabs a[href="' + HISTORY_TAB + '"]').on("shown", function () {
                if (self.loginState.loggedIn()) {
                    self.loadHistory();
                }
            });
        };

        self._loadAll = function () {
            self.loadCounters();
            self.loadTasks();
            self.loadHistory();
        };

        self.onStartupComplete = function () {
            if (self.loginState.loggedIn()) {
                self._loadAll();
            }
            self.applyPopupSetting();
        };

        // Also reloads the manage permission of the new user.
        self.onUserLoggedIn = function () {
            self._loadAll();
            self.applyPopupSetting();
        };

        self.onUserLoggedOut = function () {
            self.counters(null);
            self.tasks([]);
            self.history([]);
            self.canManage(false);
            self.hidePopup();
        };

        // After an OctoPrint restart the counters may have moved on.
        self.onServerReconnect = function () {
            if (self.loginState.loggedIn()) {
                self._loadAll();
            }
        };

        self.onAfterTabChange = function () {
            if (self._historyShown() && self.loginState.loggedIn()) {
                self.loadHistory();
            }
        };

        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== PLUGIN_ID || !data) {
                return;
            }
            if (data.counters) {
                self.counters(data.counters);
            }
            if (data.tasks && self.loginState.loggedIn()) {
                self.tasks(data.tasks);
            }
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: MaintenanceManagerProPlusViewModel,
        dependencies: ["settingsViewModel", "loginStateViewModel"],
        // The settings dialog is bound by settingsViewModel (custom_bindings=False).
        elements: ["#navbar_plugin_MaintenanceManagerProPlus", "#tab_plugin_MaintenanceManagerProPlus"]
    });
});
