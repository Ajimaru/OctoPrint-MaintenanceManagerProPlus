function MaintenanceManagerProPlusAPIClient(pluginId, baseUrl) {
    this.pluginId = pluginId;
    this.baseUrl = baseUrl;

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
}
