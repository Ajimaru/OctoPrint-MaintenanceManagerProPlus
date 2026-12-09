import json

import pytest

from octoprint_MaintenanceManagerProPlus.utils.notes import (
    NOTES_MARKUP_MAX_LENGTH,
    normalizeLinkUrl,
    safeLinkUrl,
    sanitizeHtml,
    validateNote,
)

DELTA = {"ops": [{"insert": "brass", "attributes": {"bold": True}}, {"insert": "\n"}]}


def note(data):
    errors = []
    result = validateNote(data, "notes", "notesDelta", "notesHtml", "notes", errors)
    return result, errors


# ~~ sanitizeHtml


def test_the_editor_formatting_is_kept():
    html = (
        "<p><strong>b</strong> <em>i</em> <u>u</u> <s>s</s></p>"
        "<ul><li>one</li></ul><ol><li>two</li></ol>"
    )
    assert sanitizeHtml(html) == html


def test_no_break_spaces_become_spaces():
    assert sanitizeHtml("<p>change&nbsp;the\xa0nozzle</p>") == "<p>change the nozzle</p>"


def test_characters_stay_as_typed():
    assert sanitizeHtml("<p>m² ½</p>") == "<p>m² ½</p>"


def test_scripts_handlers_and_other_tags_go():
    html = (
        '<p onclick="x()">text<script>alert(1)</script>'
        '<img src="x" onerror="alert(1)"><iframe src="x"></iframe></p>'
    )
    assert sanitizeHtml(html) == "<p>text</p>"


def test_links_open_in_a_new_tab():
    assert sanitizeHtml('<a href="https://example.com">guide</a>') == (
        '<a href="https://example.com" target="_blank" rel="noopener noreferrer">'
        "guide</a>"
    )


@pytest.mark.parametrize(
    "href, expected",
    [
        ("web.de", "https://web.de"),
        ("//example.org/a", "https://example.org/a"),
        ("http://example.org", "http://example.org"),
        ("mailto:a@b.c", "mailto:a@b.c"),
    ],
)
def test_link_addresses_point_to_other_sites(href, expected):
    assert 'href="{}"'.format(expected) in sanitizeHtml('<a href="{}">x</a>'.format(href))


@pytest.mark.parametrize(
    "href", ["javascript:alert(1)", "data:text/html,x", "vbscript:x", ""]
)
def test_other_links_become_text(href):
    assert sanitizeHtml('<p><a href="{}">x</a></p>'.format(href)) == (
        "<p><span>x</span></p>"
    )


def test_only_colours_are_kept_from_styles():
    html = (
        '<span style="color: rgb(230, 0, 0); position: fixed">a</span>'
        '<span style="background-color: #ff0; color: red">b</span>'
    )
    assert sanitizeHtml(html) == (
        '<span style="color: rgb(230, 0, 0)">a</span>'
        '<span style="background-color: #ff0; color: red">b</span>'
    )


def test_unsafe_style_values_go():
    html = (
        '<span style="color: expression(alert(1))">a</span>'
        '<span style="background: url(javascript:x)">b</span>'
    )
    assert "style" not in sanitizeHtml(html)


def test_spans_of_different_colours_stay_apart():
    html = '<span style="color: red">a</span><span style="color: blue">b</span>'
    assert sanitizeHtml(html) == html


def test_empty_html_stays_empty():
    assert sanitizeHtml("") == ""
    assert sanitizeHtml(None) == ""


def test_normalize_link_url():
    assert normalizeLinkUrl(" web.de ") == "https://web.de"
    assert normalizeLinkUrl("https://web.de") == "https://web.de"
    assert normalizeLinkUrl("") == ""
    assert normalizeLinkUrl(None) == ""


# ~~ validateNote


def test_a_formatted_note_is_checked_and_cleaned():
    result, errors = note(
        {
            "notes": " brass ",
            "notesDelta": json.dumps(DELTA),
            "notesHtml": "<p><strong>brass</strong><script>x</script></p>",
        }
    )
    assert errors == []
    assert result == (
        "brass",
        json.dumps(DELTA, separators=(",", ":")),
        "<p><strong>brass</strong></p>",
    )


def test_the_delta_may_come_as_an_object():
    result, errors = note({"notes": "brass", "notesDelta": DELTA})
    assert errors == []
    assert json.loads(result[1]) == DELTA


def test_a_plain_note_has_no_formatting():
    assert note({"notes": "brass"}) == (("brass", "", ""), [])
    assert note({}) == (("", "", ""), [])


def test_an_empty_note_drops_its_formatting():
    result, errors = note(
        {"notes": "  ", "notesDelta": DELTA, "notesHtml": "<p><br></p>"}
    )
    assert (result, errors) == (("", "", ""), [])


@pytest.mark.parametrize(
    "data, message",
    [
        ({"notes": 3}, "The notes must be text"),
        ({"notes": "x" * 2001}, "The notes are longer than 2000 characters"),
        ({"notes": "x", "notesDelta": "{"}, "The formatting of the notes is not valid"),
        ({"notes": "x", "notesDelta": [1]}, "The formatting of the notes is not valid"),
        (
            {"notes": "x", "notesDelta": {"ops": "x"}},
            "The formatting of the notes is not valid",
        ),
        ({"notes": "x", "notesHtml": 5}, "The formatting of the notes is not valid"),
        (
            {"notes": "x", "notesHtml": "x" * (NOTES_MARKUP_MAX_LENGTH + 1)},
            "The formatting of the notes is too long",
        ),
    ],
)
def test_invalid_notes_are_reported(data, message):
    assert message in note(data)[1]


def test_the_note_of_a_done_task_has_its_own_label():
    errors = []
    validateNote({"note": "x" * 2001}, "note", "noteDelta", "noteHtml", "note", errors)
    assert errors == ["The note is longer than 2000 characters"]


@pytest.mark.parametrize(
    "url, expected",
    [
        ("example.com/a.pdf", "https://example.com/a.pdf"),
        ("https://example.com", "https://example.com"),
        ("HTTP://example.com", "HTTP://example.com"),
        ("//example.com", "https://example.com"),
        ("mailto:help@example.com", "mailto:help@example.com"),
        ("javascript:alert(1)", None),
        ("data:text/html,x", None),
        ("", None),
    ],
)
def test_a_safe_link_is_a_web_or_mail_address(url, expected):
    assert safeLinkUrl(url) == expected
