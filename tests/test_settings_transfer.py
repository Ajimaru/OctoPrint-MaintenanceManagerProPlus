"""Tests for the "Export / Import" tab in the settings dialog."""

import re
from pathlib import Path

import jinja2
import pytest
from markupsafe import Markup

import octoprint_MaintenanceManagerProPlus as plugin_module

KINDS = ("tasks", "parts", "history")


@pytest.fixture(scope="module", params=[True, False])
def html(request):
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(Path(plugin_module.__file__).parent / "templates"),
        extensions=["jinja2.ext.do"],
        autoescape=request.param,
    )
    # Like OctoPrint, whose translated texts count as HTML where it escapes by itself.
    env.globals["_"] = lambda text: Markup(text) if request.param else text
    env.globals["url_for"] = lambda endpoint, **values: "/K9/" + endpoint
    return env.get_template("MaintenanceManagerProPlus_settings.jinja2").render(
        plugin_MaintenanceManagerProPlus_csvColumns={
            kind: [
                {"label": f"Name of {kind}", "mandatory": True, "description": ""},
                {"label": f"Note of {kind}", "mandatory": False, "description": "<text>"},
            ]
            for kind in KINDS
        }
    )


@pytest.fixture(scope="module")
def tab(html):
    start = html.index('id="mmpp_settings_tab_transfer"')
    return html[start : html.index('id="mmpp_settings_tab_database"', start)]


def read_section(tab, name):
    parts = tab.split('class="mmpp_transfer"')[1:]
    (section,) = [part for part in parts if f"with: transfer.{name}" in part]
    return section


def test_the_tab_is_left_of_storage(html):
    tabs = re.findall(r'<a href="#(mmpp_settings_tab_\w+)"', html)

    assert tabs[-3:] == [
        "mmpp_settings_tab_transfer",
        "mmpp_settings_tab_database",
        "mmpp_settings_tab_info",
    ]


def test_the_sections_have_the_order_of_the_other_plugins(tab):
    assert re.findall(r"<h5[^>]*>(.*?)</h5>", tab) == [
        "Export",
        "Import",
        "CSV Import",
        "Database File Restore (.db)",
        "SQL Dump Import (.sql)",
        "CSV format",
    ]


def test_a_csv_file_is_added_or_replaces_the_list(tab):
    section = read_section(tab, "csv")

    assert re.findall(r'type="radio"[^>]*value="(\w+)"', section) == [
        "append",
        "replace",
    ]
    # The server refuses it for everyone else.
    assert "enable: $root.database.canAdmin" in section


@pytest.mark.parametrize(
    "name, accept, shown",
    [("database", ".db", "hasDatabaseFile"), ("dump", ".sql", "hasDump")],
)
def test_a_whole_database_only_replaces_and_is_for_administrators(
    tab, name, accept, shown
):
    section = read_section(tab, name)

    assert f"visible: transfer.{shown}() && database.canAdmin()" in section
    assert 'type="radio"' not in section
    assert f'accept="{accept}"' in section


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_lists_its_columns(tab, kind):
    start = tab.index(f"visible: transferKind() === '{kind}'")
    mandatory, other = tab[start:].split("Other columns:")[:2]

    assert f"<code>Name of {kind}</code>" in mandatory
    assert f"<code>Note of {kind}</code>" in other.split("</ul>")[0]


def test_a_placeholder_in_a_hint_is_no_html(tab):
    # As in "part:<name>:extrusion".
    assert "<text>" not in tab
    assert tab.count("&lt;text&gt;") == len(KINDS)
