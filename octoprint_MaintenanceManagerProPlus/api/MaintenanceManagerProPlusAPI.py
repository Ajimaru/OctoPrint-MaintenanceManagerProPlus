# coding=utf-8
from __future__ import absolute_import

import flask
import octoprint.plugin


class MaintenanceManagerProPlusAPI(octoprint.plugin.BlueprintPlugin):
    @staticmethod
    def countersPayload(values):
        """Raw counters for the UI: seconds, millimetres and a Unix timestamp.

        The browser formats them, so units and date follow the viewer's settings.
        """
        started = values["trackingStarted"]
        return {
            "trackingStarted": started.timestamp() if started else None,
            "printTime": values["printTime"],
            "axisX": values["axisX"],
            "axisY": values["axisY"],
            "axisZ": values["axisZ"],
            "extrusion": list(values["extrusion"]),
            "heaterTime": dict(values["heaterTime"]),
        }

    @octoprint.plugin.BlueprintPlugin.route("/counters", methods=["GET"])
    def getCounters(self):
        trackingService = getattr(self, "trackingService", None)
        counters = None
        if trackingService is not None:
            counters = self.countersPayload(trackingService.getCounters())
        return flask.jsonify({"counters": counters})
