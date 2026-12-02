function MaintenanceManagerProPlusAPIClient(pluginId, baseUrl) {
    this.pluginId = pluginId;
    this.baseUrl = baseUrl;

    // Relative to OctoPrint's base URL; OctoPrint's client adds the CSRF token.
    var url = function (path) {
        return OctoPrint.getBlueprintUrl(pluginId) + path;
    };

    // Raw counters; later changes arrive as plugin messages.
    this.callCounters = function (responseHandler) {
        $.ajax({
            url: this.baseUrl + "plugin/" + this.pluginId + "/counters",
            type: "GET",
            dataType: "json"
        }).done(function (data) {
            responseHandler(data);
        });
    };

    // Starts trip "a" or "b" again from zero; answers with the job and both trips.
    this.resetTrip = function (key) {
        return OctoPrint.postJson(url("trips/" + encodeURIComponent(key) + "/reset"), {});
    };

    // ~~ maintenance tasks; each change answers with the new task list

    this.callTasks = function () {
        return OctoPrint.get(url("tasks"));
    };

    this.createTask = function (task) {
        return OctoPrint.postJson(url("tasks"), task);
    };

    this.updateTask = function (taskId, task) {
        return OctoPrint.putJson(url("tasks/" + taskId), task);
    };

    this.deleteTask = function (taskId) {
        return OctoPrint.delete(url("tasks/" + taskId));
    };

    this.markTaskDone = function (taskId, data) {
        return OctoPrint.postJson(url("tasks/" + taskId + "/done"), data);
    };

    this.repeatTask = function (taskId) {
        return OctoPrint.postJson(url("tasks/" + taskId + "/repeat"), {});
    };

    // Log entries and open tasks with their due dates between two Unix timestamps.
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

    this.callLog = function (limit) {
        return OctoPrint.get(url("log?limit=" + encodeURIComponent(limit)));
    };
}
