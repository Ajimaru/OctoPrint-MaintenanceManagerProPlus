"""Guides: links to maintenance and support documents, tied to tasks and parts."""

import logging
import threading

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.utils.guides import (
    GuideValidationError,
    validateGuide,
)


class GuideNotFound(KeyError):
    """This instance has no guide with that id."""


class GuideService:
    """Keep the maintenance guides and their links to tasks and parts."""

    def __init__(self, plugin, database, taskService=None, partService=None, logger=None):
        self._plugin = plugin
        self._database = database
        self._tasks = taskService
        self._parts = partService
        self._logger = logger or logging.getLogger(__name__)
        # Guards the guides in memory and serialises the changes.
        self._lock = threading.RLock()
        self._guides = {}
        self.loaded = False

    def initialize(self):
        """Load the stored guides from the database."""
        with self._lock:
            try:
                guides = self._database.loadGuides()
            except DatabaseUnavailable as error:
                self._logger.warning("The guides are not loaded yet: %s", error)
                return
            except Exception:
                self._logger.exception("Could not read the guides")
                return
            self._guides = {guide["id"]: guide for guide in guides}
            self.loaded = True
            return True

    # ~~ reading

    def records(self):
        """Every guide, oldest first."""
        with self._lock:
            return [self._guides[guideId] for guideId in sorted(self._guides)]

    def ids(self):
        """Return the ids of all guides."""
        with self._lock:
            return set(self._guides)

    def get(self, guideId):
        """Return a guide by id, or None if it does not exist."""
        with self._lock:
            return self._guides.get(int(guideId))

    def info(self):
        """Every guide for the UI and the API."""
        return [
            {
                "id": guide["id"],
                "title": guide["title"],
                "url": guide["url"],
                "kind": guide["kind"],
                "notes": guide["notes"],
                "notesDelta": guide["notesDelta"],
                "notesHtml": guide["notesHtml"],
            }
            for guide in self.records()
        ]

    # ~~ changes

    def create(self, data):
        """Validate and store a new guide.

        Returns:
            The created guide.
        """
        fields = validateGuide(data)
        with self._lock:
            guide = self._database.createGuide(fields)
            self._guides[guide["id"]] = guide
        self._logger.info("Guide %r added", guide["title"])
        self._changed()
        return guide

    def update(self, guideId, data):
        """Validate and store changes to a guide.

        Raises:
            GuideNotFound: No guide has this id.
        """
        fields = validateGuide(data)
        with self._lock:
            if int(guideId) not in self._guides:
                raise GuideNotFound(guideId)
            guide = self._database.updateGuide(guideId, fields)
            if guide is None:
                self._guides.pop(int(guideId), None)
                raise GuideNotFound(guideId)
            self._guides[guide["id"]] = guide
        self._changed()
        return guide

    def delete(self, guideId):
        """Deletes a guide; the tasks and parts that linked to it lose the link."""
        with self._lock:
            current = self._guides.get(int(guideId))
            if current is None:
                raise GuideNotFound(guideId)
            result = self._database.deleteGuide(guideId)
            self._guides.pop(int(guideId), None)
            if result is None:
                raise GuideNotFound(guideId)
        if result["tasks"] and self._tasks is not None:
            self._tasks.storeTasks(result["tasks"])
        if result["parts"] and self._parts is not None:
            self._parts.storeParts(result["parts"])
        self._logger.info("Guide %r deleted", current["title"])
        self._changed(partsChanged=bool(result["parts"]))
        return current

    def _changed(self, partsChanged=False):
        for name in ("push_guides", "push_parts") if partsChanged else ("push_guides",):
            push = getattr(self._plugin, name, None)
            if push is None:
                continue
            try:
                push()
            except Exception:
                self._logger.exception("Sending the guides to the browsers failed")


__all__ = ["GuideNotFound", "GuideService", "GuideValidationError"]
