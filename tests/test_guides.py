"""Tests for the input checks of guides and the guide ids of tasks and parts."""

import pytest

from octoprint_MaintenanceManagerProPlus.utils.guides import (
    GUIDES_MAX_COUNT,
    TITLE_MAX_LENGTH,
    URL_MAX_LENGTH,
    GuideValidationError,
    loadGuideIds,
    validateGuide,
    validateGuideIds,
)


def test_a_valid_guide_is_cleaned_up():
    assert validateGuide(
        {"title": "  Manual ", "url": " example.com/manual.pdf ", "kind": "manual"}
    ) == {
        "title": "Manual",
        "url": "https://example.com/manual.pdf",
        "kind": "manual",
        "notes": "",
        "notesDelta": "",
        "notesHtml": "",
    }


def test_a_guide_without_kind_is_a_manual():
    assert validateGuide({"title": "x", "url": "https://a.b"})["kind"] == "manual"


def test_a_support_mail_address_is_a_link():
    guide = validateGuide(
        {"title": "Support", "url": "mailto:help@example.com", "kind": "support"}
    )
    assert guide["url"] == "mailto:help@example.com"


@pytest.mark.parametrize(
    "data, message",
    [
        ({"url": "https://a.b"}, "A title is required"),
        (
            {"title": "x" * (TITLE_MAX_LENGTH + 1), "url": "https://a.b"},
            "The title is longer than {} characters".format(TITLE_MAX_LENGTH),
        ),
        ({"title": "x"}, "A link is required"),
        (
            {"title": "x", "url": "javascript:alert(1)"},
            "The link must be a web or mail address",
        ),
        (
            {"title": "x", "url": "https://a.b/" + "x" * URL_MAX_LENGTH},
            "The link is longer than {} characters".format(URL_MAX_LENGTH),
        ),
        ({"title": "x", "url": "https://a.b", "kind": "pdf"}, "Unknown kind: pdf"),
    ],
)
def test_an_invalid_guide_names_the_problem(data, message):
    with pytest.raises(GuideValidationError) as error:
        validateGuide(data)
    assert error.value.messages == [message]


def test_a_guide_must_be_an_object():
    with pytest.raises(GuideValidationError):
        validateGuide(["x"])


def test_guide_ids_keep_their_order_once_each():
    errors = []
    assert validateGuideIds([3, 1, 3], errors) == [3, 1]
    assert errors == []
    assert validateGuideIds(None, errors) == []


def test_unknown_or_malformed_guide_ids_are_named():
    errors = []
    assert validateGuideIds([1, 2, True, "3", 0], errors, known={1}) == [1]
    assert errors == [
        "Unknown guide: 2",
        "Unknown guide: True",
        "Unknown guide: 3",
        "Unknown guide: 0",
    ]


def test_guide_ids_must_be_a_short_list():
    errors = []
    assert validateGuideIds("1", errors) == []
    assert validateGuideIds(list(range(1, GUIDES_MAX_COUNT + 2)), errors) == []
    assert errors == [
        "The guides must be a list",
        "A list holds at most {} guides".format(GUIDES_MAX_COUNT),
    ]


def test_stored_guide_ids_survive_damage():
    assert loadGuideIds("[2, 1]") == [2, 1]
    assert loadGuideIds('[1, "x", true, -1]') == [1]
    assert loadGuideIds("{broken") == []
    assert loadGuideIds('{"a": 1}') == []
    assert loadGuideIds("") == []
