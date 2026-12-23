/**
 * Sub-tab "Guides" of the Maintenance tab: links to maintenance and support
 * documents, and the guide links of tasks and parts. Built on Knockout passed in,
 * so it also runs under Node for the tests; exported as
 * `MaintenanceManagerProPlusGuides` in the browser and as a CommonJS module.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */
(function (root) {
    "use strict";

    var KINDS = ["maintenance", "support", "manual", "video", "other"];
    var SAFE_URL = /^(https?:\/\/|mailto:)\S+$/i;
    var ALL = "";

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

    /** The link if it is a web or mail address, else null. */
    function safeUrl(url) {
        return typeof url === "string" && SAFE_URL.test(url.trim()) ? url.trim() : null;
    }

    /** The name of a kind; written out so the strings are extracted. */
    function kindLabel(kind, t) {
        t = t || identity;
        switch (kind) {
            case "maintenance":
                return t("Maintenance guide");
            case "support":
                return t("Support");
            case "manual":
                return t("Manual");
            case "video":
                return t("Video");
            default:
                return t("Other");
        }
    }

    /**
     * Return the Font Awesome icon class of a guide kind.
     *
     * @param {string} kind - Guide kind such as maintenance.
     * @returns {string} Icon class.
     */
    function kindIcon(kind) {
        switch (kind) {
            case "maintenance":
                return "fa-screwdriver-wrench";
            case "support":
                return "fa-life-ring";
            case "video":
                return "fa-circle-play";
            case "manual":
                return "fa-book";
            default:
                return "fa-file-lines";
        }
    }

    /** The guides of ids that exist and have a safe link, in the order of ids. */
    function guideLinks(guides, ids, t) {
        var byId = {};
        (guides || []).forEach(function (guide) {
            byId[guide.id] = guide;
        });
        var result = [];
        (ids || []).forEach(function (id) {
            var guide = byId[id];
            var url = guide ? safeUrl(guide.url) : null;
            if (url) {
                result.push({
                    id: guide.id,
                    title: guide.title,
                    url: url,
                    kind: guide.kind,
                    kindText: kindLabel(guide.kind, t),
                    icon: kindIcon(guide.kind)
                });
            }
        });
        return result;
    }

    /** The tasks and parts that link to a guide: {tasks: [name], parts: [name]}. */
    function guideUsage(guideId, tasks, parts) {
        /**
         * Check whether a task or part links the guide.
         *
         * @param {Object} item - Task or part.
         * @returns {boolean} True if it links the guide.
         */
        var uses = function (item) {
            return (item.guides || []).indexOf(guideId) !== -1;
        };
        return {
            tasks: (tasks || [])
                .filter(function (task) {
                    return !task.completed && uses(task);
                })
                .map(function (task) {
                    return task.name;
                }),
            parts: (parts || []).filter(uses).map(function (part) {
                return "#" + part.id + " " + part.name;
            })
        };
    }

    /** The guides as rows of the table, by title, of one kind or all. */
    function guideRows(guides, tasks, parts, kind, t) {
        return (guides || [])
            .filter(function (guide) {
                return !kind || guide.kind === kind;
            })
            .slice()
            .sort(function (a, b) {
                return a.title.localeCompare(b.title) || a.id - b.id;
            })
            .map(function (guide) {
                var usage = guideUsage(guide.id, tasks, parts);
                return {
                    id: guide.id,
                    guide: guide,
                    title: guide.title,
                    url: safeUrl(guide.url),
                    kindText: kindLabel(guide.kind, t),
                    icon: kindIcon(guide.kind),
                    notes: guide.notes || "",
                    tasksText: usage.tasks.join(", "),
                    partsText: usage.parts.join(", ")
                };
            });
    }

    /** The guides to tick in a task or part dialog, by title. */
    function guideChoices(guides, t) {
        return (guides || [])
            .slice()
            .sort(function (a, b) {
                return a.title.localeCompare(b.title) || a.id - b.id;
            })
            .map(function (guide) {
                return {
                    value: guide.id,
                    text: guide.title,
                    kindText: kindLabel(guide.kind, t)
                };
            });
    }

    /** Links of a list for HTML outside Knockout (the alert notice); escape: text → HTML. */
    function linksHtml(links, escape) {
        return links
            .map(function (link) {
                return (
                    '<a class="mmpp-guide-link" target="_blank" rel="noopener noreferrer" href="' +
                    escape(link.url) +
                    '"><i class="fas ' +
                    link.icon +
                    '"></i> ' +
                    escape(link.title) +
                    "</a>"
                );
            })
            .join(" ");
    }

    /**
     * The guides sub-tab.
     *
     * options: gettext, rows (the rows module), api {list, create, update, remove}
     * (promises), tasks() and parts() (for the usage column), errorMessages(error),
     * notifyError(error), confirm({title, message, proceed, onproceed}),
     * modal(name, "show"|"hide"), notes ({load(text, delta), read()} or null) and
     * changed() (after a change).
     */
    function createGuides(ko, options) {
        var t = options.gettext || identity;
        var self = {};

        self.guides = ko.observableArray([]);
        self.loaded = ko.observable(false);
        self.filter = ko.observable(ALL);
        self.filterOptions = [{value: ALL, text: t("All guides")}].concat(
            KINDS.map(function (kind) {
                return {value: kind, text: kindLabel(kind, t)};
            })
        );
        // Search text of the list; it narrows down what the kind filter shows.
        self.query = ko.observable("");
        self.kindOptions = KINDS.map(function (kind) {
            return {value: kind, text: kindLabel(kind, t)};
        });

        self.hasGuides = ko.pureComputed(function () {
            return self.guides().length > 0;
        });

        var GUIDE_ROWS = {
            key: function (row) {
                return row.id;
            }
        };
        self.rows = options.rows.keptRows(ko, GUIDE_ROWS, function () {
            return guideRows(
                self.guides(),
                options.tasks ? options.tasks() : [],
                options.parts ? options.parts() : [],
                self.filter(),
                t
            ).filter(function (row) {
                return options.rows.matches(self.query(), [
                    row.title,
                    row.url,
                    row.kindText,
                    row.notes,
                    row.tasksText,
                    row.partsText
                ]);
            });
        });

        self.choices = ko.pureComputed(function () {
            return guideChoices(self.guides(), t);
        });

        /** The links of a task or part (its guide ids). */
        self.linksFor = function (ids) {
            return guideLinks(self.guides(), ids, t);
        };

        /**
         * Return a guide by id.
         *
         * @param {number|string} id - Guide id.
         * @returns {?Object} The guide, or null.
         */
        self.find = function (id) {
            return (
                self.guides().filter(function (guide) {
                    return guide.id === Number(id);
                })[0] || null
            );
        };

        /**
         * Take the guides from a server response.
         *
         * @param {Object} data - Response with the guides.
         */
        self.apply = function (data) {
            if (data && Array.isArray(data.guides)) {
                self.guides(data.guides);
                self.loaded(true);
            }
        };

        /**
         * Load the guides from the server.
         *
         * @returns {Promise} Resolves once the guides are applied.
         */
        self.load = function () {
            return options.api.list().then(self.apply);
        };

        /** Forget the loaded guides. */
        self.clear = function () {
            self.guides([]);
            self.loaded(false);
        };

        /**
         * Run a guide request: show saving state, apply the result, close the dialog.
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
            guideId: ko.observable(null),
            title: ko.observable(""),
            url: ko.observable(""),
            kind: ko.observable("manual"),
            errors: ko.observableArray([]),
            saving: ko.observable(false)
        };
        self.editor.isNew = ko.pureComputed(function () {
            return self.editor.guideId() === null;
        });
        self.editor.heading = ko.pureComputed(function () {
            return self.editor.isNew() ? t("Add guide") : t("Edit guide");
        });

        /**
         * Open the guide editor for a guide, or for a new guide.
         *
         * @param {?Object} row - Guide row, or null for a new guide.
         */
        self.showEditor = function (row) {
            var guide = row ? row.guide || row : null;
            var editor = self.editor;
            editor.guideId(guide ? guide.id : null);
            editor.title(guide ? guide.title : "");
            editor.url(guide ? guide.url : "");
            editor.kind(guide ? guide.kind : "manual");
            editor.errors([]);
            editor.saving(false);
            if (options.notes) {
                options.notes.load(
                    guide ? guide.notes : "",
                    guide ? guide.notesDelta : ""
                );
            }
            options.modal(self.EDITOR, "show");
        };

        /**
         * Build the request body from the guide editor.
         *
         * @returns {Object} Guide fields.
         */
        self.editorRequest = function () {
            var editor = self.editor;
            var note = options.notes
                ? options.notes.read()
                : {text: "", delta: "", html: ""};
            return {
                title: editor.title(),
                url: editor.url(),
                kind: editor.kind(),
                notes: note.text,
                notesDelta: note.delta,
                notesHtml: note.html
            };
        };

        /**
         * Create or update the guide from the editor.
         *
         * @returns {Promise} The request.
         */
        self.saveEditor = function () {
            var data = self.editorRequest();
            var promise = self.editor.isNew()
                ? options.api.create(data)
                : options.api.update(self.editor.guideId(), data);
            return request(promise, self.editor, self.EDITOR);
        };

        /**
         * Ask for confirmation, naming the tasks and parts that use it, and delete a
         * guide.
         *
         * @param {Object} row - Guide row.
         */
        self.deleteGuide = function (row) {
            var guide = row.guide || row;
            var usage = guideUsage(
                guide.id,
                options.tasks ? options.tasks() : [],
                options.parts ? options.parts() : []
            );
            var users = usage.tasks.concat(usage.parts);
            options.confirm({
                title: t("Delete guide"),
                message: users.length
                    ? fill(
                          t(
                              "%(guide)s will be deleted and taken off the tasks and parts that link to it: %(users)s."
                          ),
                          {
                              guide: escapeHtml(guide.title),
                              users: escapeHtml(users.join(", "))
                          }
                      )
                    : fill(t("%(guide)s will be deleted."), {
                          guide: escapeHtml(guide.title)
                      }),
                proceed: t("Delete"),
                onproceed: function () {
                    request(options.api.remove(guide.id), null, null);
                }
            });
        };

        return self;
    }

    var api = {
        KINDS: KINDS,
        safeUrl: safeUrl,
        kindLabel: kindLabel,
        kindIcon: kindIcon,
        guideLinks: guideLinks,
        guideUsage: guideUsage,
        guideRows: guideRows,
        guideChoices: guideChoices,
        linksHtml: linksHtml,
        escapeHtml: escapeHtml,
        createGuides: createGuides
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = api;
    }
    if (root) {
        root.MaintenanceManagerProPlusGuides = api;
    }
})(typeof window !== "undefined" ? window : null);
