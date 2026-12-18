"""Guides: links to maintenance and support documents, tied to tasks and parts."""

import json

from octoprint_MaintenanceManagerProPlus.utils.notes import safeLinkUrl, validateNote

KINDS = ("maintenance", "support", "manual", "video", "other")
DEFAULT_KIND = "manual"
TITLE_MAX_LENGTH = 100
URL_MAX_LENGTH = 500
# Guides one task or part can link to.
GUIDES_MAX_COUNT = 20


class GuideValidationError(ValueError):
    """The submitted guide is not valid; messages lists every problem."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


def validateGuide(data):
    """Checks a submitted guide; returns title, url, kind and the note fields."""
    if not isinstance(data, dict):
        raise GuideValidationError(["The guide must be a JSON object"])
    errors = []
    title = data.get("title")
    title = title.strip() if isinstance(title, str) else ""
    if not title:
        errors.append("A title is required")
    elif len(title) > TITLE_MAX_LENGTH:
        errors.append("The title is longer than {} characters".format(TITLE_MAX_LENGTH))

    url = data.get("url")
    url = url.strip() if isinstance(url, str) else ""
    if not url:
        errors.append("A link is required")
    else:
        url = safeLinkUrl(url) or ""
        if not url:
            errors.append("The link must be a web or mail address")
        elif len(url) > URL_MAX_LENGTH:
            errors.append("The link is longer than {} characters".format(URL_MAX_LENGTH))

    kind = data.get("kind") or DEFAULT_KIND
    if kind not in KINDS:
        errors.append("Unknown kind: {}".format(kind))
        kind = DEFAULT_KIND

    notes, notesDelta, notesHtml = validateNote(
        data, "notes", "notesDelta", "notesHtml", "notes", errors
    )
    if errors:
        raise GuideValidationError(errors)
    return {
        "title": title,
        "url": url,
        "kind": kind,
        "notes": notes,
        "notesDelta": notesDelta,
        "notesHtml": notesHtml,
    }


def validateGuideIds(value, errors, known=None):
    """The guide ids of a task or part: whole numbers, each once, in the given order.

    known (a set of ids) rejects guides that do not exist.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append("The guides must be a list")
        return []
    if len(value) > GUIDES_MAX_COUNT:
        errors.append("A list holds at most {} guides".format(GUIDES_MAX_COUNT))
        return []
    result = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            errors.append("Unknown guide: {}".format(item))
            continue
        if known is not None and item not in known:
            errors.append("Unknown guide: {}".format(item))
            continue
        if item not in result:
            result.append(item)
    return result


def loadGuideIds(text):
    """Guide ids stored as JSON; a damaged list reads as none."""
    try:
        value = json.loads(text or "[]")
    except ValueError:
        return []
    if not isinstance(value, list):
        return []
    return [
        item
        for item in value
        if isinstance(item, int) and not isinstance(item, bool) and item > 0
    ]
