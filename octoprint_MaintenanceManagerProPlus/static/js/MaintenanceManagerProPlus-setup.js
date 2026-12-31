/**
 * Settings tab "Printer setup": the detected parts, the counter each one feeds and
 * the switches. The view builders are pure, so they also run under Node for the tests;
 * exported as `MaintenanceManagerProPlusSetup` in the browser and as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var AUTO = "auto";
    var PROPERTIES = [
        "kinematics",
        "filamentChanger",
        "externalChamberHeater",
        "airFilter"
    ];
    var TOOL = /^tool(\d+)$/;
    // The chamber heater choice: its choices depend on the printer (see chamberRow).
    var CHAMBER_HEATER = "chamberHeater";
    var KLIPPER_PREFIX = "klipper:";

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
     * Fills "%(name)s" and "%(name)d" placeholders.
     *
     * @param {string} template - Text with placeholders.
     * @param {Object} values - Values by name.
     * @returns {string} Filled text.
     */
    function fill(template, values) {
        return String(template).replace(/%\((\w+)\)[sd]/g, function (match, name) {
            return Object.prototype.hasOwnProperty.call(values, name)
                ? String(values[name])
                : match;
        });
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
     * Return the translated labels of the setup property values.
     *
     * @param {Function} t - Translation function.
     * @returns {Object} Labels by property and value.
     */
    function valueLabels(t) {
        return {
            kinematics: {
                cartesian: t("Cartesian"),
                corexy: t("CoreXY"),
                delta: t("Delta"),
                other: t("Other")
            },
            filamentChanger: {
                none: t("Not present"),
                ams: t("Bambu AMS"),
                mmu: t("MMU"),
                other: t("Other")
            },
            externalChamberHeater: {
                none: t("Not present"),
                pandaBreath: t("Panda Breath"),
                dragonBreath: t("DragonBreath"),
                other: t("Other")
            },
            airFilter: {none: t("Not present"), present: t("Present")}
        };
    }

    /**
     * Return the translated titles of the setup properties.
     *
     * @param {Function} t - Translation function.
     * @returns {Object} Titles by property.
     */
    function propertyTitles(t) {
        return {
            kinematics: t("Kinematics"),
            filamentChanger: t("Filament changer"),
            externalChamberHeater: t("External chamber heater"),
            airFilter: t("Air filter")
        };
    }

    /**
     * The value in use: the one set here, else the detected one (null if unknown).
     *
     * @param {Object} detected - Detected property with its value.
     * @param {string} override - Setting, `auto` for the detected value.
     * @returns {{value: *, manual: boolean}} Value in use and whether it was set here.
     */
    function effectiveValue(detected, override) {
        if (override && override !== AUTO) {
            return {value: override, manual: true};
        }
        return {value: detected && detected.value ? detected.value : null, manual: false};
    }

    /**
     * Return the display text of where a setup value came from.
     *
     * @param {string} source - Source such as profile, printer, plugin or manual.
     * @param {Object} data - Setup data, for the connector name.
     * @param {Function} t - Translation function.
     * @returns {string} Source text.
     */
    function sourceText(source, data, t) {
        if (source === "profile") {
            return t("Printer profile");
        }
        if (source === "printer") {
            return (data && data.connectorName) || t("Printer connection");
        }
        if (source === "plugin") {
            return "OctoPrint-PandaBreath";
        }
        if (source === "manual") {
            return t("Set here");
        }
        return "";
    }

    // The value, with the model the printer named, if any.
    /**
     * Return the display text of a detected property value, with its detail.
     *
     * @param {string} name - Property name.
     * @param {?Object} detected - Detected value and detail.
     * @param {Object} labels - Value labels.
     * @returns {?string} Text, or null if nothing was detected.
     */
    function detectedText(name, detected, labels) {
        if (!detected || !detected.value) {
            return null;
        }
        var text = labels[name][detected.value] || detected.value;
        if (detected.detail && name !== "kinematics") {
            text += " (" + detected.detail + ")";
        }
        return text;
    }

    /**
     * The text of a chamber heater choice.
     *
     * @param {string} value - none, printer, pandaBreath or klipper:<name>.
     * @param {Object} heaters - Klipper heater kinds by name.
     * @param {Function} t - gettext.
     * @returns {string} Text.
     */
    function chamberChoiceText(value, heaters, t) {
        if (value === "none") {
            return t("Not present");
        }
        if (value === "printer") {
            return t("Reported by the printer");
        }
        if (value === "pandaBreath") {
            return t("Panda Breath (OctoPrint-PandaBreath)");
        }
        if (typeof value === "string" && value.indexOf(KLIPPER_PREFIX) === 0) {
            var name = value.slice(KLIPPER_PREFIX.length);
            var text = fill(t("Klipper heater %(name)s"), {name: name});
            var kind = (heaters || {})[name];
            if (kind === "pandaBreath") {
                text += " (" + t("Panda Breath") + ")";
            } else if (kind === "dragonBreath") {
                text += " (" + t("DragonBreath") + ")";
            }
            return text;
        }
        return String(value);
    }

    /**
     * Return the chamber entry of the setup parts.
     *
     * @param {Object} data - Setup data.
     * @returns {?Object} The chamber part, or null.
     */
    function chamberPart(data) {
        return (
            ((data && data.parts) || []).filter(function (part) {
                return part.key === "chamber";
            })[0] || null
        );
    }

    /**
     * The counted chamber heater row: Auto, none and what this printer offers. A
     * choice stored for another printer stays listed, marked as not on this printer.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Function} t - gettext.
     * @returns {Object|null} Row, null without chamber heater data.
     */
    function chamberRow(data, t) {
        var info = data && data.chamberHeater;
        if (!info) {
            return null;
        }
        var heaters = info.heaters || {};
        var auto =
            !info.detected || info.detected === "none"
                ? t("Auto (none reported)")
                : fill(t("Auto (detected: %(value)s)"), {
                      value: chamberChoiceText(info.detected, heaters, t)
                  });
        var choices = [{value: AUTO, text: auto}];
        (info.choices || []).forEach(function (value) {
            choices.push({value: value, text: chamberChoiceText(value, heaters, t)});
        });
        var stored = info.override;
        if (stored && stored !== AUTO && (info.choices || []).indexOf(stored) === -1) {
            choices.push({
                value: stored,
                text: fill(t("%(value)s (not on this printer)"), {
                    value: chamberChoiceText(stored, heaters, t)
                })
            });
        }
        var part = chamberPart(data);
        var source = "";
        if (info.manual) {
            source = sourceText("manual", data, t);
        } else if (part && info.kind) {
            source = sourceText(part.source, data, t);
        }
        // The counted heater may be the external heater listed above: one device.
        var hint =
            info.external && info.kind && !info.missing
                ? t("Same device as the external chamber heater")
                : "";
        return {
            key: CHAMBER_HEATER,
            title: t("Counted chamber heater"),
            choices: choices,
            source: source,
            hint: hint
        };
    }

    /**
     * One row per property: the choices with "Auto (detected: ...)" first.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Object} options - Overrides, labels and texts.
     * @returns {Object[]} Rows.
     */
    function propertyRows(data, options) {
        var t = (options && options.t) || identity;
        var labels = valueLabels(t);
        var titles = propertyTitles(t);
        var properties = (data && data.properties) || {};
        var rows = PROPERTIES.map(function (name) {
            var detected = properties[name] || {};
            var text = detectedText(name, detected, labels);
            var auto;
            if (!text) {
                auto = t("Auto (not detected)");
            } else if (!detected.source) {
                // Nothing reported such a part: taken as not present.
                auto = t("Auto (none reported)");
            } else if (detected.assumed) {
                auto = fill(t("Auto (assumed: %(value)s)"), {value: text});
            } else {
                auto = fill(t("Auto (detected: %(value)s)"), {value: text});
            }
            var choices = [{value: AUTO, text: auto}];
            Object.keys(labels[name]).forEach(function (value) {
                choices.push({value: value, text: labels[name][value]});
            });
            var source = detected.value ? sourceText(detected.source, data, t) : "";
            if (source && detected.plugin && detected.source !== "plugin") {
                source += " + OctoPrint-PandaBreath";
            }
            return {
                key: name,
                title: titles[name],
                choices: choices,
                source: source,
                hint: ""
            };
        });
        var chamber = chamberRow(data, t);
        if (chamber) {
            rows.splice(PROPERTIES.indexOf("externalChamberHeater") + 1, 0, chamber);
        }
        return rows;
    }

    /**
     * The heated bed, shown with the properties but not set here: it comes from the
     * printer profile; a printer that reports its own (Klipper) confirms it.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Function} t - gettext.
     * @returns {Object|null} title, text, source and whether the printer disagrees.
     */
    function heatedBedRow(data, t) {
        t = t || identity;
        if (!data || !data.profile) {
            return null;
        }
        var inProfile = Boolean(data.profile.heatedBed);
        var detected = data.heatedBedDetected;
        var known = detected === true || detected === false;
        var source = t("Printer profile");
        if (known && detected === inProfile) {
            source = sourceText("printer", data, t) + ", " + source;
        } else if (known) {
            source += fill(t(" (the printer reports: %(value)s)"), {
                value: detected ? t("Present") : t("Not present")
            });
        }
        return {
            title: t("Heated bed"),
            text: inProfile ? t("Present") : t("Not present"),
            source: source,
            conflict: known && detected !== inProfile
        };
    }

    /**
     * The tool heads, shown with the properties but not set here: their number comes
     * from the printer profile (one for a shared nozzle); Klipper and Bambu confirm it.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Function} t - gettext.
     * @returns {Object|null} title, text, source and whether the printer disagrees.
     */
    function toolHeadsRow(data, t) {
        t = t || identity;
        if (!data || !data.profile) {
            return null;
        }
        var profile = data.profile;
        var count = Number(profile.tools) || 1;
        var detected = data.toolsDetected;
        var known = typeof detected === "number" && detected > 0;
        var text = String(count);
        if (profile.sharedNozzle && Number(profile.extruders) > 1) {
            text = fill(t("%(count)s (shared nozzle, %(extruders)s extruders)"), {
                count: count,
                extruders: profile.extruders
            });
        }
        var source = t("Printer profile");
        if (known && detected === count) {
            source = sourceText("printer", data, t) + ", " + source;
        } else if (known) {
            source += fill(t(" (the printer reports: %(value)s)"), {value: detected});
        }
        return {
            title: t("Tool heads"),
            text: text,
            source: source,
            conflict: known && detected !== count
        };
    }

    /** The rows the printer profile decides: tool heads and heated bed. */
    function profileRows(data, t) {
        return [toolHeadsRow(data, t), heatedBedRow(data, t)].filter(Boolean);
    }

    // Whether a counter is switched on: one that is on by default unless switched off
    // (disabled), one that is off by default only once switched on (enabled).
    /**
     * Check whether a counter is on, given the user's switches and its default.
     *
     * @param {Object} counter - Counter.
     * @param {Array<string>} disabled - Keys switched off.
     * @param {Array<string>} enabled - Keys switched on.
     * @returns {boolean} True if the counter counts.
     */
    function isSwitchedOn(counter, disabled, enabled) {
        if (counter.defaultOn === false) {
            return enabled.indexOf(counter.key) !== -1;
        }
        return disabled.indexOf(counter.key) === -1;
    }

    // Air filter sources a filter can run on, in the order offered.
    var FILTER_SOURCES = [
        "fan",
        "heater",
        "print",
        "pandaBreath",
        "printerCounter",
        "manual"
    ];

    /**
     * Return the translated labels of the counter sources.
     *
     * @param {Function} t - Translation function.
     * @returns {Object} Labels by source.
     */
    function sourceLabels(t) {
        return {
            fan: t("While a fan runs"),
            heater: t("While a heater is on"),
            print: t("While printing (pauses included)"),
            pandaBreath: t("While the Panda Breath runs its filter fan"),
            printerCounter: t("The printer's own counter (purifier)"),
            manual: t("Switched by hand")
        };
    }

    /**
     * What an air filter runs on, as told under its counter.
     *
     * @param {Object} filter - Air filter (source, ref).
     * @param {function(string): string} t - gettext.
     * @param {function(string): string} counterLabel - Names a counter key.
     * @returns {string} Text.
     */
    function filterSourceText(filter, t, counterLabel) {
        var label = counterLabel || identity;
        switch (filter && filter.source) {
            case "fan":
                return fill(t("Runs with %(name)s"), {name: label("fan:" + filter.ref)});
            case "heater":
                return fill(t("Runs while %(name)s is on"), {
                    name: label("heater:" + filter.ref)
                });
            case "print":
                return t("Runs while printing");
            case "pandaBreath":
                return t("Runs with the Panda Breath's filter fan");
            case "printerCounter":
                return t("Counted by the printer itself");
            case "manual":
                return t("Switched by hand in the Maintenance tab");
            default:
                return "";
        }
    }

    /**
     * Build the table row of a counter: state, notes and switch.
     *
     * @param {Object} counter - Counter.
     * @param {Object} state - Disabled and enabled counter keys.
     * @param {Object} options - Translation and label options.
     * @returns {Object} Row.
     */
    function counterRow(counter, state, options) {
        var t = options.t;
        var on =
            counter.available && isSwitchedOn(counter, state.disabled, state.enabled);
        var note = "";
        var taskNote = "";
        if (counter.tasks && on) {
            taskNote =
                counter.tasks === 1
                    ? t("Used by 1 task")
                    : fill(t("Used by %(count)d tasks"), {count: counter.tasks});
        }
        if (counter.filter) {
            note =
                counter.note === "sourceMissing"
                    ? t("Its source is not available on this printer")
                    : [
                          filterSourceText(counter.filter, t, options.counterLabel),
                          taskNote
                      ]
                          .filter(Boolean)
                          .join(" · ");
        } else if (!counter.available) {
            note = t("Not reported by this connection");
        } else if (counter.assumed && !counter.tasks) {
            note = t("Assumed: runs while the hotend is at 50 °C or more");
        } else if (counter.note === "printFile" && !counter.tasks) {
            note = t("Counted from the print file; manual moves are not");
        } else if (counter.note === "printerCounter" && !counter.tasks) {
            note = t("Counted by the printer itself");
        } else if (counter.note === "filamentUnloaded" && !counter.tasks) {
            note = t("Counted each time the printer unloads filament");
        } else if (counter.note === "sdUpload" && !counter.tasks) {
            note = t(
                "Prints from the SD card count only files uploaded through OctoPrint"
            );
        } else if (counter.tasks && on) {
            note = taskNote;
        } else if (counter.tasks) {
            note =
                counter.tasks === 1
                    ? t("1 task waits on its days only")
                    : fill(t("%(count)d tasks wait on their days only"), {
                          count: counter.tasks
                      });
        }
        var label = options.counterLabel
            ? options.counterLabel(counter.key)
            : counter.key;
        // A motor that drives several axes names them: "Motor A (X+Y)".
        if (counter.formula) {
            label += " (" + counter.formula + ")";
        }
        return {
            key: counter.key,
            label: label,
            available: Boolean(counter.available),
            defaultOn: counter.defaultOn !== false,
            on: on,
            note: note,
            warn:
                (!on && counter.available && counter.tasks > 0) ||
                counter.note === "sourceMissing",
            filter: counter.filter || null
        };
    }

    /**
     * One row per part: the counted ones from the server (the fans last), then the
     * parts the properties add.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Object} state - Switched counters and overrides.
     * @param {Object} options - `t` (gettext) and `counterLabel`.
     * @returns {Object[]} Rows.
     */
    function partRows(data, state, options) {
        if (!data) {
            return [];
        }
        var t = options.t || identity;
        options = {t: t, counterLabel: options.counterLabel};
        state = state || {};
        var switches = {disabled: state.disabled || [], enabled: state.enabled || []};
        var overrides = state.overrides || {};
        var labels = valueLabels(t);
        var properties = data.properties || {};
        /**
         * Return the effective value of a property: the override, else the detected one.
         *
         * @param {string} name - Property name.
         * @returns {Object} Effective value.
         */
        var effective = function (name) {
            return effectiveValue(properties[name], overrides[name]);
        };
        /**
         * Return the source text of a property's effective value.
         *
         * @param {string} name - Property name.
         * @param {Object} value - Effective value.
         * @returns {string} Source text.
         */
        var sourceOf = function (name, value) {
            if (value.manual) {
                return sourceText("manual", data, t);
            }
            var detected = properties[name] || {};
            return sourceText(detected.source, data, t);
        };
        /**
         * Return the detail of a property's effective value, if it was detected.
         *
         * @param {string} name - Property name.
         * @param {Object} value - Effective value.
         * @returns {string} Detail.
         */
        var detailOf = function (name, value) {
            var detected = properties[name] || {};
            if (detected.value === value.value && detected.detail) {
                return detected.detail;
            }
            return "";
        };

        // The filament changer's counter joins its property row below; the air
        // filters come last.
        var changerPart = null;
        var filterPart = null;
        var parts = (data.parts || []).filter(function (part) {
            if (part.key === "filamentChanger") {
                changerPart = part;
                return false;
            }
            if (part.key === "airFilter") {
                filterPart = part;
                return false;
            }
            return true;
        });
        var tools = parts.filter(function (part) {
            return TOOL.test(part.key);
        }).length;
        var heater = effective("externalChamberHeater");
        var chamberInfo = data.chamberHeater || {};
        var heaterIsChamber = Boolean(chamberInfo.external && chamberInfo.kind);
        // A chamber heater picked here counts once the settings are saved.
        var chamberPending =
            overrides[CHAMBER_HEATER] !== undefined &&
            chamberInfo.override !== undefined &&
            overrides[CHAMBER_HEATER] !== chamberInfo.override;

        /**
         * Build the table row of a setup part.
         *
         * @param {Object} part - Setup part.
         * @returns {Object} Row.
         */
        var partRow = function (part) {
            var title = part.key;
            var detail = part.detail || "";
            var match = TOOL.exec(part.key);
            if (part.key === "printer") {
                title = t("Whole printer");
            } else if (part.key === "motion") {
                title = t("Motion system");
                var kinematics = effective("kinematics");
                detail = kinematics.value
                    ? labels.kinematics[kinematics.value]
                    : t("Kinematics unknown");
                if (
                    kinematics.value &&
                    !kinematics.manual &&
                    (properties.kinematics || {}).assumed
                ) {
                    detail = fill(t("%(value)s (assumed)"), {value: detail});
                }
            } else if (match) {
                var index = parseInt(match[1], 10);
                title =
                    tools > 1 || index > 0
                        ? fill(t("Tool head %(number)d"), {number: index + 1})
                        : t("Tool head");
                detail =
                    data.profile && data.profile.sharedNozzle
                        ? t("Shared nozzle (printer profile)")
                        : "";
            } else if (part.key === "fans") {
                title = t("Fans");
            } else if (part.key === "airFilter") {
                title = t("Air filters");
                var filter = effective("airFilter");
                if (filter.value === "present") {
                    detail = [labels.airFilter.present, detailOf("airFilter", filter)]
                        .filter(Boolean)
                        .join(": ");
                }
            } else if (part.key === "bed") {
                title = t("Heated bed");
            } else if (part.key === "chamber") {
                title = t("Chamber heater");
                if (part.missing) {
                    detail = fill(t("%(value)s (not on this printer)"), {
                        value: chamberChoiceText(
                            chamberInfo.value,
                            chamberInfo.heaters,
                            t
                        )
                    });
                } else if (part.heater === "pandaBreath") {
                    detail = t("Panda Breath");
                } else if (part.detail) {
                    detail = chamberChoiceText(
                        KLIPPER_PREFIX + part.detail,
                        chamberInfo.heaters,
                        t
                    );
                }
                if (chamberPending) {
                    detail = [detail, t("Changes apply once saved")]
                        .filter(Boolean)
                        .join(" · ");
                }
            }
            var source = sourceText(part.source, data, t);
            if (part.key === "airFilter") {
                var airFilter = effective("airFilter");
                source =
                    airFilter.value === "present" ? sourceOf("airFilter", airFilter) : "";
            }
            return {
                key: part.key,
                title: title,
                detail: detail,
                source: source,
                counters: (part.counters || []).map(function (counter) {
                    return counterRow(counter, switches, options);
                }),
                note:
                    part.key === "airFilter"
                        ? t("No air filter yet")
                        : part.key === "chamber" && part.missing
                          ? t("Not counted")
                          : "",
                filters: part.key === "airFilter"
            };
        };
        var rows = parts.map(partRow);

        var changer = effective("filamentChanger");
        if (changer.value && changer.value !== "none") {
            rows.push({
                key: "filamentChanger",
                title: t("Filament changer"),
                detail: [
                    labels.filamentChanger[changer.value],
                    detailOf("filamentChanger", changer)
                ]
                    .filter(Boolean)
                    .join(": "),
                source: sourceOf("filamentChanger", changer),
                counters: changerPart
                    ? (changerPart.counters || []).map(function (counter) {
                          return counterRow(counter, switches, options);
                      })
                    : [],
                // Several heads take their filament themselves; otherwise a changer
                // chosen by hand counts once the settings are saved.
                note: changerPart
                    ? ""
                    : tools > 1 && data.connector !== "bambu"
                      ? t("Not counted with several tool heads")
                      : t("Counted once saved"),
                filters: false
            });
        }
        if (heater.value && heater.value !== "none") {
            rows.push({
                key: "externalChamberHeater",
                title:
                    labels.externalChamberHeater[heater.value] ||
                    t("External chamber heater"),
                detail: heater.value === "other" ? t("External chamber heater") : "",
                source: sourceOf("externalChamberHeater", heater),
                counters: [],
                note: heaterIsChamber
                    ? t("Counted as the chamber heater")
                    : t("Not counted as the chamber heater"),
                filters: false
            });
        }
        if (filterPart) {
            rows.push(partRow(filterPart));
        }
        return rows;
    }

    /**
     * The air filters the printer reports that are not counted yet, each with a name.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Object} options - `t` (gettext) and `counterLabel`.
     * @returns {Object[]} Rows: key, name, text and the suggestion itself.
     */
    function suggestionRows(data, options) {
        var t = (options && options.t) || identity;
        var label = (options && options.counterLabel) || identity;
        var suggestions = (data && data.airFilters && data.airFilters.suggestions) || [];
        return suggestions.map(function (suggestion) {
            var name;
            if (suggestion.kind === "purifier") {
                name = t("Purifier filter");
            } else if (suggestion.kind === "exhaust") {
                name = t("Exhaust filter");
            } else if (suggestion.kind === "pandaBreath") {
                name = t("Panda Breath filter");
            } else {
                name = String(suggestion.ref || t("Air filter"));
            }
            return {
                key: suggestion.key,
                name: name,
                text: filterSourceText(suggestion, t, label),
                suggestion: suggestion
            };
        });
    }

    /**
     * The sources an air filter can run on with this printer; the current one of an
     * edited filter stays offered.
     *
     * @param {Object} data - /printersetup payload.
     * @param {function(string): string} t - gettext.
     * @param {string} current - Source of the filter being edited.
     * @returns {Object[]} Options: value and text.
     */
    function sourceOptions(data, t, current) {
        t = t || identity;
        var choices = (data && data.airFilters && data.airFilters.choices) || {};
        var labels = sourceLabels(t);
        return FILTER_SOURCES.filter(function (source) {
            if (source === current) {
                return true;
            }
            if (source === "fan") {
                return (choices.fans || []).length > 0;
            }
            if (source === "heater") {
                return (choices.heaters || []).length > 0;
            }
            return Boolean(choices[source]);
        }).map(function (source) {
            return {value: source, text: labels[source]};
        });
    }

    /**
     * The fans or heaters a fan or heater source can name; the current one stays.
     *
     * @param {Object} data - /printersetup payload.
     * @param {string} source - fan or heater.
     * @param {function(string): string} counterLabel - Names a counter key.
     * @param {string} current - Ref of the filter being edited.
     * @returns {Object[]} Options: value and text.
     */
    function refOptions(data, source, counterLabel, current) {
        var label = counterLabel || identity;
        var choices = (data && data.airFilters && data.airFilters.choices) || {};
        var prefix = source === "fan" ? "fan:" : source === "heater" ? "heater:" : null;
        if (!prefix) {
            return [];
        }
        var values = (source === "fan" ? choices.fans : choices.heaters) || [];
        if (current && values.indexOf(current) === -1) {
            values = values.concat([current]);
        }
        return values.map(function (value) {
            return {value: value, text: label(prefix + value)};
        });
    }

    // Air filter run times are entered in the picked time unit; automatic is hours.
    var HOURS_PER_UNIT = {min: 1 / 60, h: 1, d: 24};

    /**
     * The unit of the air filter run times for the time unit setting.
     *
     * @param {string} setting - Time unit setting ("dhms", "hms", "min", "h", "d").
     * @returns {string} `min`, `h` or `d`.
     */
    function filterTimeUnit(setting) {
        return Object.prototype.hasOwnProperty.call(HOURS_PER_UNIT, setting)
            ? setting
            : "h";
    }

    /**
     * Reads a run time as typed; a decimal comma is taken as well.
     *
     * @param {*} value - Input.
     * @returns {number|null|undefined} Number, null when empty, undefined when invalid.
     */
    function parseAmount(value) {
        if (value === null || value === undefined || String(value).trim() === "") {
            return null;
        }
        var number = Number(String(value).trim().replace(",", "."));
        return isFinite(number) && number >= 0 ? number : undefined;
    }

    /**
     * The request of the air filter editor, or the problems with it.
     *
     * @param {Object} fields - name, place, source, ref and, for a new filter,
     *     replaceAfter, alreadyRan (in unit) and taskName.
     * @param {boolean} isNew - Whether the filter is added.
     * @param {function(string): string} t - gettext.
     * @param {string} [unit] - Unit of the run times: `min`, `h` (default) or `d`.
     * @returns {{body: Object, errors: string[]}} Request body and problems.
     */
    function filterRequest(fields, isNew, t, unit) {
        t = t || identity;
        var errors = [];
        var name = String(fields.name || "").trim();
        if (!name) {
            errors.push(t("A name is required"));
        }
        var body = {
            name: name,
            place: String(fields.place || "").trim(),
            source: fields.source,
            ref: fields.source === "fan" || fields.source === "heater" ? fields.ref : null
        };
        if (isNew) {
            var hours = HOURS_PER_UNIT[filterTimeUnit(unit)];
            var replace = parseAmount(fields.replaceAfter);
            var ran = parseAmount(fields.alreadyRan);
            if (replace === undefined || replace === 0) {
                errors.push(t("Replace after: enter a number above 0"));
            }
            if (ran === undefined) {
                errors.push(t("Already ran: enter a number"));
            }
            if (replace) {
                body.replaceAfterHours = replace * hours;
                body.alreadyRanHours = (ran || 0) * hours;
                body.taskName =
                    String(fields.taskName || "").trim() ||
                    fill(t("Replace %(name)s"), {name: name});
            }
        }
        return {body: body, errors: errors};
    }

    /**
     * Where the printer reports other parts than the printer profile declares.
     *
     * @param {Object} data - /printersetup payload.
     * @param {function(string): string} t - gettext.
     * @returns {string[]} Warnings.
     */
    function warningTexts(data, t) {
        t = t || identity;
        return ((data && data.warnings) || []).map(function (warning) {
            if (warning.kind === "tools") {
                return fill(
                    t(
                        "The printer reports %(detected)d tool heads, the printer profile %(profile)d. The counters follow the printer profile."
                    ),
                    warning
                );
            }
            if (warning.kind === "heatedBed" && warning.detected) {
                return t(
                    "The printer reports a heated bed, the printer profile has none. Its on-time is counted once the printer profile has one."
                );
            }
            if (warning.kind === "heatedBed") {
                return t(
                    "The printer reports no heated bed, but the printer profile has one."
                );
            }
            if (warning.kind === "heatedChamber" && warning.counted) {
                return t(
                    "The printer reports a chamber heater, the printer profile has none. Its on-time is counted; OctoPrint shows its temperature once the printer profile has a heated chamber."
                );
            }
            if (warning.kind === "heatedChamber") {
                return t(
                    "The printer reports a chamber heater, the printer profile has none. Its on-time is counted once the printer profile has a heated chamber."
                );
            }
            return String(warning.kind);
        });
    }

    /**
     * The status line: connection, model, printer profile and when it was detected.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Object} options - Date formatter and texts.
     * @returns {Object} Fields of the status line.
     */
    function statusView(data, options) {
        var t = (options && options.t) || identity;
        var formatDate = (options && options.formatDate) || String;
        if (!data) {
            return {
                connected: false,
                state: "",
                connection: "-",
                model: "-",
                profile: "-",
                detected: "-",
                firmware: ""
            };
        }
        var name = data.connectorName || data.connector;
        var connection;
        if (data.connected) {
            connection = name || t("Connected");
        } else if (name) {
            connection = fill(t("Not connected (last: %(name)s)"), {name: name});
        } else {
            connection = t("Not connected");
        }
        return {
            connected: Boolean(data.connected),
            state: data.connected ? "ok" : "warn",
            connection: connection,
            model: data.model || "-",
            profile: (data.profile && (data.profile.name || data.profile.id)) || "-",
            detected: data.detectedAt ? formatDate(data.detectedAt) : t("never"),
            firmware: data.firmware || ""
        };
    }

    var BUILD_PLATE_MODES = ["off", "warn", "swap"];

    /** "#3 Satin". */
    function plateTitle(plate) {
        return ("#" + plate.id + " " + String(plate.name || "")).trim();
    }

    /**
     * The build plate line of the setup: the plates at the bed and what the last
     * print file asked for.
     *
     * @param {Object} data - /printersetup payload.
     * @param {Function} t - gettext.
     * @returns {Object} installed and last (texts; last is "" before any print).
     */
    function buildPlateView(data, t) {
        t = t || identity;
        var plate = (data && data.buildPlate) || {};
        var installed = (plate.installed || []).map(plateTitle).join(", ");
        var last = plate.lastDetected;
        var lastText = "";
        if (last) {
            var asked = [];
            if (last.bedType) {
                asked.push(fill(t("plate type %(type)s"), {type: last.bedType}));
            }
            if (last.plateRef) {
                asked.push(fill(t("mark %(mark)s"), {mark: last.plateRef}));
            }
            var outcome = {
                match: t("fits the installed plate"),
                mismatch: fill(t("asks for plate #%(id)s"), {id: last.partId}),
                ambiguous: t("several plates fit"),
                unknown: t("no plate has it"),
                none: t("no build plate to go by")
            }[last.status];
            lastText = fill(t("%(file)s: %(asked)s, %(outcome)s"), {
                file: last.path || t("Last print"),
                asked: asked.length ? asked.join(", ") : t("nothing"),
                outcome: outcome || last.status
            });
        }
        return {
            installed: installed || t("No build plate installed"),
            last: lastText
        };
    }

    /**
     * The knockout side of the tab.
     *
     * @param {Object} ko - Knockout.
     * @param {Object} options - settings() gives the plugin's settings (observables) or
     *     null; fetch() and detect() return promises of the /printersetup payload, as do
     *     createFilter(body), updateFilter(id, body) and deleteFilter(id); also
     *     counterLabel(key), confirm(message, onProceed), formatDate(timestamp) and
     *     gettext.
     * @returns {Object} Observables and actions bound by the settings tab.
     */
    function createSettings(ko, options) {
        var t = options.gettext || identity;
        var self = {};

        /**
         * Return a plugin setting observable.
         *
         * @param {string} name - Setting name.
         * @returns {?Function} The observable, or null.
         */
        function setting(name) {
            var settings = options.settings();
            return settings && settings[name] ? settings[name] : null;
        }

        self.data = ko.observable(null);
        self.refreshing = ko.observable(false);
        self.error = ko.observable("");

        self.disabled = ko.pureComputed(function () {
            var value = unwrap(setting("disabledCounters"));
            return Array.isArray(value) ? value.slice() : [];
        });

        self.enabled = ko.pureComputed(function () {
            var value = unwrap(setting("enabledCounters"));
            return Array.isArray(value) ? value.slice() : [];
        });

        self.overrides = ko.pureComputed(function () {
            var stored = unwrap(setting("setupOverrides")) || {};
            var result = {};
            PROPERTIES.concat([CHAMBER_HEATER]).forEach(function (name) {
                result[name] = unwrap(stored[name]) || AUTO;
            });
            return result;
        });

        /**
         * Store a setup override in the settings.
         *
         * @param {string} name - Property name.
         * @param {*} value - Override value.
         */
        function writeOverride(name, value) {
            var stored = unwrap(setting("setupOverrides"));
            if (stored && typeof stored[name] === "function") {
                stored[name](value);
            }
        }

        /**
         * A counter on by default is kept in disabledCounters while off, one off by
         * default in enabledCounters while on.
         *
         * @param {string} key - Counter key.
         * @param {boolean} on - Switched on.
         * @param {boolean} defaultOn - Whether the counter is on by default.
         */
        self.setCounter = function (key, on, defaultOn) {
            var name = defaultOn === false ? "enabledCounters" : "disabledCounters";
            var observable = setting(name);
            if (typeof observable !== "function") {
                return;
            }
            var current = defaultOn === false ? self.enabled() : self.disabled();
            var list = current.filter(function (entry) {
                return entry !== key;
            });
            if (defaultOn === false ? on : !on) {
                list.push(key);
            }
            observable(list);
        };

        self.status = ko.pureComputed(function () {
            return statusView(self.data(), {t: t, formatDate: options.formatDate});
        });

        self.warnings = ko.pureComputed(function () {
            return warningTexts(self.data(), t);
        });

        self.properties = ko.pureComputed(function () {
            return propertyRows(self.data(), {t: t}).map(function (row) {
                row.value = ko.pureComputed({
                    read: function () {
                        return self.overrides()[row.key];
                    },
                    write: function (value) {
                        writeOverride(row.key, value);
                    }
                });
                return row;
            });
        });

        self.profileRows = ko.pureComputed(function () {
            return profileRows(self.data(), t);
        });

        // ~~ build plate check, saved with the settings

        self.buildPlateModes = [
            {value: "off", text: t("Off, do not read the print file")},
            {value: "warn", text: t("Warn until the plate is swapped")},
            {value: "swap", text: t("Swap the plate in the Parts tab automatically")}
        ];

        self.buildPlateMode = ko.pureComputed({
            read: function () {
                var value = unwrap(setting("buildPlateMode"));
                return BUILD_PLATE_MODES.indexOf(value) === -1 ? "warn" : value;
            },
            write: function (value) {
                var observable = setting("buildPlateMode");
                if (typeof observable === "function") {
                    observable(value);
                }
            }
        });

        self.buildPlateSlicerType = ko.pureComputed({
            read: function () {
                return unwrap(setting("buildPlateSlicerType")) !== false;
            },
            write: function (value) {
                var observable = setting("buildPlateSlicerType");
                if (typeof observable === "function") {
                    observable(Boolean(value));
                }
            }
        });

        self.buildPlate = ko.pureComputed(function () {
            return buildPlateView(self.data(), t);
        });

        self.parts = ko.pureComputed(function () {
            var rows = partRows(
                self.data(),
                {
                    disabled: self.disabled(),
                    enabled: self.enabled(),
                    overrides: self.overrides()
                },
                {t: t, counterLabel: options.counterLabel}
            );
            rows.forEach(function (row) {
                row.counters.forEach(function (counter) {
                    var checked = counter.on;
                    counter.checked = ko.pureComputed({
                        read: function () {
                            return checked;
                        },
                        write: function (value) {
                            self.setCounter(
                                counter.key,
                                Boolean(value),
                                counter.defaultOn
                            );
                        }
                    });
                });
            });
            return rows;
        });

        // ~~ air filters; saved at once, not with the settings

        self.suggestions = ko.pureComputed(function () {
            return suggestionRows(self.data(), {
                t: t,
                counterLabel: options.counterLabel
            });
        });

        var editor = {
            open: ko.observable(false),
            id: ko.observable(null),
            name: ko.observable(""),
            place: ko.observable(""),
            source: ko.observable("manual"),
            ref: ko.observable(null),
            replaceAfter: ko.observable(""),
            alreadyRan: ko.observable(""),
            taskName: ko.observable(""),
            errors: ko.observable([]),
            saving: ko.observable(false),
            // The source and ref the edited filter had, offered even when gone.
            current: {source: null, ref: null}
        };
        editor.isNew = ko.pureComputed(function () {
            return editor.id() === null;
        });
        // Follows the time unit as picked in the dialog, saved or not.
        editor.unit = ko.pureComputed(function () {
            return filterTimeUnit(unwrap(setting("timeUnit")));
        });
        editor.title = ko.pureComputed(function () {
            return editor.isNew() ? t("Add air filter") : t("Edit air filter");
        });
        editor.sourceOptions = ko.pureComputed(function () {
            return sourceOptions(self.data(), t, editor.current.source);
        });
        editor.refOptions = ko.pureComputed(function () {
            var current =
                editor.source() === editor.current.source ? editor.current.ref : null;
            return refOptions(
                self.data(),
                editor.source(),
                options.counterLabel,
                current
            );
        });
        editor.needsRef = ko.pureComputed(function () {
            return editor.source() === "fan" || editor.source() === "heater";
        });
        editor.taskPlaceholder = ko.pureComputed(function () {
            return fill(t("Replace %(name)s"), {
                name: String(editor.name() || "").trim() || t("air filter")
            });
        });
        self.filterEditor = editor;

        /**
         * Fill the air filter editor and open it.
         *
         * @param {Object} values - Filter values; without id for a new filter.
         */
        function openEditor(values) {
            editor.id(values.id === undefined ? null : values.id);
            editor.current = {
                source: values.id === undefined ? null : values.source,
                ref: values.id === undefined ? null : values.ref
            };
            editor.name(values.name || "");
            editor.place(values.place || "");
            editor.source(values.source || "manual");
            editor.ref(values.ref || null);
            editor.replaceAfter("");
            editor.alreadyRan(values.alreadyRan || "");
            editor.taskName("");
            editor.errors([]);
            editor.saving(false);
            editor.open(true);
        }

        /**
         * Opens the editor for a new filter, filled from a suggestion if given.
         *
         * @param {Object} row - Suggestion row, or anything else for an empty filter.
         */
        self.addFilter = function (row) {
            var suggestion = row && row.suggestion ? row.suggestion : null;
            var values = {source: "manual"};
            if (suggestion) {
                values = {
                    name: row.name,
                    source: suggestion.source,
                    ref: suggestion.ref
                };
                var seconds =
                    self.data() && self.data().airFilters
                        ? self.data().airFilters.printerCounterSeconds
                        : null;
                if (
                    suggestion.source === "printerCounter" &&
                    typeof seconds === "number"
                ) {
                    var hours = seconds / 3600 / HOURS_PER_UNIT[editor.unit()];
                    values.alreadyRan = String(Math.round(hours * 100) / 100);
                }
            }
            openEditor(values);
        };

        /**
         * Opens the editor for a filter of the parts table.
         *
         * @param {Object} counter - Counter row with its filter.
         */
        self.editFilter = function (counter) {
            if (counter && counter.filter) {
                openEditor(counter.filter);
            }
        };

        /** Close the air filter editor without saving. */
        self.cancelFilter = function () {
            editor.open(false);
        };

        /**
         * Return the error messages of a failed request.
         *
         * @param {Object} jqXHR - Failed request.
         * @param {string} fallback - Message used when the response has none.
         * @returns {Array<string>} Error messages.
         */
        function requestFailed(jqXHR, fallback) {
            var body = jqXHR && jqXHR.responseJSON;
            return body && Array.isArray(body.errors) && body.errors.length
                ? body.errors
                : [fallback];
        }

        /** Stores the filter of the editor; a new one also adds its replacement task. */
        self.saveFilter = function () {
            var request = filterRequest(
                {
                    name: editor.name(),
                    place: editor.place(),
                    source: editor.source(),
                    ref: editor.ref(),
                    replaceAfter: editor.replaceAfter(),
                    alreadyRan: editor.alreadyRan(),
                    taskName: editor.taskName()
                },
                editor.isNew(),
                t,
                editor.unit()
            );
            if (request.errors.length) {
                editor.errors(request.errors);
                return;
            }
            var call = editor.isNew()
                ? options.createFilter && options.createFilter(request.body)
                : options.updateFilter && options.updateFilter(editor.id(), request.body);
            if (!call) {
                return;
            }
            editor.saving(true);
            call.then(
                function (response) {
                    editor.saving(false);
                    if (response) {
                        self.data(response);
                    }
                    var taskErrors = (response && response.taskErrors) || [];
                    if (taskErrors.length) {
                        // The filter is stored; only its task is missing.
                        editor.id(response.id);
                        editor.errors(
                            [
                                t("The air filter was saved, its replacement task not:")
                            ].concat(taskErrors)
                        );
                        return;
                    }
                    editor.open(false);
                },
                function (jqXHR) {
                    editor.saving(false);
                    editor.errors(
                        requestFailed(jqXHR, t("The air filter could not be saved."))
                    );
                }
            );
        };

        /**
         * Drop switches the server dropped from the dialog's copy as well.
         *
         * @param {Function} isDropped - Tells whether the switch of a counter key goes.
         */
        function dropSwitches(isDropped) {
            var observable = setting("disabledCounters");
            if (typeof observable === "function") {
                observable(
                    self.disabled().filter(function (key) {
                        return !isDropped(key);
                    })
                );
            }
        }

        /**
         * The data were deleted or replaced on the server, and the air filters with them.
         *
         * @param {Array.<string>} [disabledFilters] - Keys of the new air filters that are
         *     switched off.
         */
        self.forgetFilters = function (disabledFilters) {
            dropSwitches(function (key) {
                return key.indexOf("filter:") === 0;
            });
            if (disabledFilters && disabledFilters.length > 0) {
                setting("disabledCounters")(self.disabled().concat(disabledFilters));
            }
            if (self.data()) {
                self.refresh();
            }
        };

        /**
         * Asks, then deletes a filter with its run time.
         *
         * @param {Object} counter - Counter row with its filter.
         */
        self.deleteFilter = function (counter) {
            if (!counter || !counter.filter || !options.deleteFilter) {
                return;
            }
            var filter = counter.filter;
            /** Delete the filter after confirmation and apply the response. */
            var proceed = function () {
                options.deleteFilter(filter.id).then(
                    function (response) {
                        if (response) {
                            self.data(response);
                        }
                        dropSwitches(function (key) {
                            return key === counter.key;
                        });
                        if (editor.id() === filter.id) {
                            editor.open(false);
                        }
                    },
                    function (jqXHR) {
                        self.error(
                            requestFailed(
                                jqXHR,
                                t("The air filter could not be deleted.")
                            )[0]
                        );
                    }
                );
            };
            var message = fill(
                t(
                    "%(name)s and its run time will be deleted. Tasks on it stay, but wait on their days only."
                ),
                {name: filter.name}
            );
            if (options.confirm) {
                options.confirm(message, proceed);
            } else {
                proceed();
            }
        };

        /**
         * Run a setup request and show its result.
         *
         * @param {?Function} request - Function returning the request promise.
         */
        function load(request) {
            if (!request) {
                return;
            }
            self.refreshing(true);
            request().then(
                function (response) {
                    self.data(response || null);
                    self.error("");
                    self.refreshing(false);
                },
                function () {
                    self.error(t("The printer setup could not be loaded."));
                    self.refreshing(false);
                }
            );
        }

        /** Loads the printer setup from the server. */
        self.refresh = function () {
            load(options.fetch);
        };

        /** Reads the connected printer again. */
        self.detect = function () {
            load(options.detect);
        };

        return self;
    }

    var api = {
        AUTO: AUTO,
        PROPERTIES: PROPERTIES,
        chamberChoiceText: chamberChoiceText,
        chamberRow: chamberRow,
        fill: fill,
        effectiveValue: effectiveValue,
        propertyRows: propertyRows,
        partRows: partRows,
        suggestionRows: suggestionRows,
        sourceOptions: sourceOptions,
        refOptions: refOptions,
        filterSourceText: filterSourceText,
        filterTimeUnit: filterTimeUnit,
        parseAmount: parseAmount,
        filterRequest: filterRequest,
        warningTexts: warningTexts,
        statusView: statusView,
        heatedBedRow: heatedBedRow,
        toolHeadsRow: toolHeadsRow,
        profileRows: profileRows,
        buildPlateView: buildPlateView,
        createSettings: createSettings
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusSetup = api;
    }
})(typeof window !== "undefined" ? window : null);
