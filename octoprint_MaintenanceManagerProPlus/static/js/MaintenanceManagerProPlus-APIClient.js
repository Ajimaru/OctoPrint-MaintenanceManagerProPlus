/**
 * REST client for the MaintenanceManagerProPlus blueprint routes.
 *
 * Author: Ajimaru
 * License: AGPLv3
 */

/**
 * Calls the plugin's blueprint routes; task methods return OctoPrint's promise.
 *
 * @constructor
 * @param {string} pluginId - Plugin identifier.
 * @param {string} baseUrl - OctoPrint's base URL.
 */
// eslint-disable-next-line no-unused-vars -- used by the plugin's other JS files
function MaintenanceManagerProPlusAPIClient(pluginId, baseUrl) {
    this.pluginId = pluginId;
    this.baseUrl = baseUrl;

    // Relative to OctoPrint's base URL; OctoPrint's client adds the CSRF token.
    /**
     * Return the full URL of a plugin blueprint route.
     *
     * @param {string} path - Route path.
     * @returns {string} URL.
     */
    var url = function (path) {
        return OctoPrint.getBlueprintUrl(pluginId) + path;
    };

    /**
     * Raw counters; later changes arrive as plugin messages.
     *
     * @param {function(Object)} responseHandler - Gets counters, trips, active and fans.
     */
    this.callCounters = function (responseHandler) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/counters",
            type: "GET",
            dataType: "json"
        }).done(function (data) {
            responseHandler(data);
        });
    };

    /**
     * Starts trip "a" or "b" again from zero; answers with the job and both trips.
     *
     * @param {string} key - Trip key.
     * @returns {Promise} Request.
     */
    this.resetTrip = function (key) {
        return OctoPrint.postJson(url("trips/" + encodeURIComponent(key) + "/reset"), {});
    };

    /**
     * Switches an air filter run by hand; answers with every air filter.
     *
     * @param {string} filterId - Air filter id.
     * @param {boolean} on - Running.
     * @returns {Promise} Request.
     */
    this.setFilterManual = function (filterId, on) {
        return OctoPrint.postJson(
            url("filters/" + encodeURIComponent(filterId) + "/manual"),
            {on: Boolean(on)}
        );
    };

    /**
     * Switches the maintenance mode; answers with its new state.
     *
     * @param {boolean} on - Whether loading files and print starts are blocked.
     * @param {boolean} [unload] - Take a loaded file out first.
     * @returns {Promise} Request.
     */
    this.setMaintenanceMode = function (on, unload) {
        return OctoPrint.postJson(url("maintenancemode"), {
            on: Boolean(on),
            unload: Boolean(unload)
        });
    };

    // ~~ build plate check

    /**
     * The build plate check: mode, plates at the bed, last detection, open warning.
     *
     * @returns {Promise} Request.
     */
    this.callBuildPlate = function () {
        return OctoPrint.get(url("buildplate"));
    };

    /**
     * Closes the build plate warning for everyone; answers with the check.
     *
     * @returns {Promise} Request.
     */
    this.dismissBuildPlate = function () {
        return OctoPrint.postJson(url("buildplate/dismiss"), {});
    };

    // ~~ maintenance tasks; each change answers with the new task list

    /**
     * Loads the tasks with their state and the available counters.
     *
     * @returns {Promise} Request.
     */
    this.callTasks = function () {
        return OctoPrint.get(url("tasks"));
    };

    /**
     * Adds a task.
     *
     * @param {Object} task - Task fields.
     * @returns {Promise} Request answering with the task list.
     */
    this.createTask = function (task) {
        return OctoPrint.postJson(url("tasks"), task);
    };

    /**
     * Changes a task.
     *
     * @param {number} taskId - Task id.
     * @param {Object} task - Task fields.
     * @returns {Promise} Request answering with the task list.
     */
    this.updateTask = function (taskId, task) {
        return OctoPrint.putJson(url("tasks/" + taskId), task);
    };

    /**
     * Deletes a task; its history stays.
     *
     * @param {number} taskId - Task id.
     * @returns {Promise} Request answering with the task list.
     */
    this.deleteTask = function (taskId) {
        return OctoPrint.delete(url("tasks/" + taskId));
    };

    /**
     * Marks a task as done.
     *
     * @param {number} taskId - Task id.
     * @param {Object} data - Optional `note`, `doneAt`, `parts` and `swap`.
     * @returns {Promise} Request answering with the task list.
     */
    this.markTaskDone = function (taskId, data) {
        return OctoPrint.postJson(url("tasks/" + taskId + "/done"), data);
    };

    /**
     * Brings back a completed one-time task.
     *
     * @param {number} taskId - Task id.
     * @returns {Promise} Request answering with the task list.
     */
    this.repeatTask = function (taskId) {
        return OctoPrint.postJson(url("tasks/" + taskId + "/repeat"), {});
    };

    /**
     * Log entries and open tasks with their due dates between two Unix timestamps.
     *
     * @param {number} start - Unix timestamp.
     * @param {number} end - Unix timestamp.
     * @returns {Promise} Request.
     */
    this.callSchedule = function (start, end) {
        return OctoPrint.get(
            url(
                "schedule?start=" +
                    encodeURIComponent(start) +
                    "&end=" +
                    encodeURIComponent(end)
            )
        );
    };

    /**
     * Loads one page of the history, newest first, with its total and filter options.
     *
     * @param {Object} params - limit, offset and the filter: q, task, from, to.
     * @returns {Promise} Request.
     */
    this.callLog = function (params) {
        return OctoPrint.get(url("log?" + $.param(params || {})));
    };

    /**
     * The filtered history as a file.
     *
     * @param {Object} body - format, texts, counters and the filter of callLog.
     * @returns {Promise<{blob: Blob, name: string}>} The file; rejects with an
     *     Error naming what the server refused.
     */
    this.exportLog = function (body) {
        return fetch(OctoPrint.getBaseUrl() + url("log/export"), {
            method: "POST",
            credentials: "same-origin",
            headers: OctoPrint.getRequestHeaders("POST", {
                "Content-Type": "application/json"
            }),
            body: JSON.stringify(body)
        }).then(function (response) {
            if (!response.ok) {
                return response
                    .json()
                    .catch(function () {
                        return {};
                    })
                    .then(function (data) {
                        throw new Error((data.errors || []).join(" ") || "");
                    });
            }
            var match = /filename="([^"]+)"/.exec(
                response.headers.get("Content-Disposition") || ""
            );
            return response.blob().then(function (blob) {
                return {blob: blob, name: match ? match[1] : "history." + body.format};
            });
        });
    };
    // ~~ tracked parts; each change answers with the parts and the places

    /**
     * Loads the parts with their totals, the places and the manage permission.
     *
     * @returns {Promise} Request.
     */
    this.callParts = function () {
        return OctoPrint.get(url("parts"));
    };

    /**
     * Adds a part, in stock or installed at a place.
     *
     * @param {Object} part - Part fields.
     * @returns {Promise} Request answering with the parts.
     */
    this.createPart = function (part) {
        return OctoPrint.postJson(url("parts"), part);
    };

    /**
     * Changes a part's name, part number and notes.
     *
     * @param {number} partId - Part id.
     * @param {Object} part - Part fields.
     * @returns {Promise} Request answering with the parts.
     */
    this.updatePart = function (partId, part) {
        return OctoPrint.putJson(url("parts/" + partId), part);
    };

    /**
     * Deletes a part.
     *
     * @param {number} partId - Part id.
     * @returns {Promise} Request answering with the parts.
     */
    this.deletePart = function (partId) {
        return OctoPrint.delete(url("parts/" + partId));
    };

    // ~~ guides; each change answers with the guides

    /**
     * Loads the guides, their kinds and the manage permission.
     *
     * @returns {Promise} Request.
     */
    this.callGuides = function () {
        return OctoPrint.get(url("guides"));
    };

    /**
     * Adds a guide.
     *
     * @param {Object} guide - Title, url, kind and notes.
     * @returns {Promise} Request answering with the guides and the new id.
     */
    this.createGuide = function (guide) {
        return OctoPrint.postJson(url("guides"), guide);
    };

    /**
     * Changes a guide.
     *
     * @param {number} guideId - Guide id.
     * @param {Object} guide - Title, url, kind and notes.
     * @returns {Promise} Request answering with the guides.
     */
    this.updateGuide = function (guideId, guide) {
        return OctoPrint.putJson(url("guides/" + guideId), guide);
    };

    /**
     * Deletes a guide; tasks and parts lose their link to it.
     *
     * @param {number} guideId - Guide id.
     * @returns {Promise} Request answering with the guides.
     */
    this.deleteGuide = function (guideId) {
        return OctoPrint.delete(url("guides/" + guideId));
    };

    /**
     * Installs or moves a part, maybe replacing one.
     *
     * @param {number} partId - Part id.
     * @param {Object} data - `place`, `replaces`, `replacedTo` and `moveTasks`.
     * @returns {Promise} Request answering with the parts.
     */
    this.installPart = function (partId, data) {
        return OctoPrint.postJson(url("parts/" + partId + "/install"), data);
    };

    /**
     * Takes a part to stock or retires it.
     *
     * @param {number} partId - Part id.
     * @param {Object} data - `to`: "stock" or "retired".
     * @returns {Promise} Request answering with the parts.
     */
    this.removePart = function (partId, data) {
        return OctoPrint.postJson(url("parts/" + partId + "/remove"), data);
    };
}
