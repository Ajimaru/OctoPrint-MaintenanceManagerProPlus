/*
 * View model for MaintenanceManagerProPlus: navbar menu, tab and the optional popup.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */
$(function () {
    function MaintenanceManagerProPlusViewModel(parameters) {
        var PLUGIN_ID = "MaintenanceManagerProPlus"; // from setup.py plugin_identifier
        var TAB_ID = "#tab_plugin_" + PLUGIN_ID;
        var format = MaintenanceManagerProPlusFormat;
        var self = this;

        self.settingsViewModel = parameters[0];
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

        self.rows = ko.pureComputed(function () {
            var counters = self.counters();
            if (!counters) {
                return [];
            }
            var locale = self._locale();
            var rows = [
                {
                    label: gettext("Print time"),
                    text: format.formatPrintTime(counters.printTime, self.timeFormat())
                },
                {label: gettext("X axis"), text: format.formatDistance(counters.axisX, locale)},
                {label: gettext("Y axis"), text: format.formatDistance(counters.axisY, locale)},
                {label: gettext("Z axis"), text: format.formatDistance(counters.axisZ, locale)}
            ];
            var extrusion = counters.extrusion && counters.extrusion.length ? counters.extrusion : [0];
            var labels = format.extruderLabels(extrusion.length, gettext("Extruder"));
            extrusion.forEach(function (mm, index) {
                rows.push({label: labels[index], text: format.formatDistance(mm, locale)});
            });
            return rows;
        });

        self.trackingSince = ko.pureComputed(function () {
            var counters = self.counters();
            if (!counters || !counters.trackingStarted) {
                return "-";
            }
            return formatDate(counters.trackingStarted);
        });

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
            if (settings && settings.showPopup() && self.loginState.isUser()) {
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

        self.onStartupComplete = function () {
            if (self.loginState.isUser()) {
                self.loadCounters();
            }
            self.applyPopupSetting();
        };

        self.onUserLoggedIn = function () {
            self.loadCounters();
            self.applyPopupSetting();
        };

        self.onUserLoggedOut = function () {
            self.counters(null);
            self.hidePopup();
        };

        // After an OctoPrint restart the counters may have moved on.
        self.onServerReconnect = function () {
            if (self.loginState.isUser()) {
                self.loadCounters();
            }
        };

        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== PLUGIN_ID || !data || !data.counters) {
                return;
            }
            self.counters(data.counters);
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: MaintenanceManagerProPlusViewModel,
        dependencies: ["settingsViewModel", "loginStateViewModel"],
        // The settings dialog is bound by settingsViewModel (custom_bindings=False).
        elements: ["#navbar_plugin_MaintenanceManagerProPlus", "#tab_plugin_MaintenanceManagerProPlus"]
    });
});
