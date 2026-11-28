

function MaintenanceManagerProPlusAPIClient(pluginId, baseUrl) {

    this.pluginId = pluginId;
    this.baseUrl = baseUrl;

    //////////////////////////////////////////////////////////////////////////////// LOAD AdditionalSettingsValues
    this.callTrackingInformation = function (responseHandler){
        var urlToCall = this.baseUrl + "plugin/"+this.pluginId+"/trackingInformation";
        $.ajax({
            url: urlToCall,
            type: "GET"
        }).always(function( data ){
            responseHandler(data)
        });
    }

}
