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
function MaintenanceManagerProPlusAPIClient(pluginId, baseUrl) {
    this.pluginId = pluginId;
    this.baseUrl = baseUrl;

    // Relative to OctoPrint's base URL; OctoPrint's client adds the CSRF token.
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
     * @param {boolean} on - Whether print starts are blocked.
     * @returns {Promise} Request.
     */
    this.setMaintenanceMode = function (on) {
        return OctoPrint.postJson(url("maintenancemode"), {on: Boolean(on)});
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
     * @param {Object} data - Optional `note` and `doneAt`.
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
     * Loads the latest history entries.
     *
     * @param {number} limit - Maximum number of entries.
     * @returns {Promise} Request.
     */
    this.callLog = function (limit) {
        return OctoPrint.get(url("log?limit=" + encodeURIComponent(limit)));
    };
}
