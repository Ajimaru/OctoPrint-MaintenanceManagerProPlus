"""Tests for the "Storage" tab in the settings dialog."""

from pathlib import Path

import octoprint_MaintenanceManagerProPlus as plugin_module

PACKAGE_DIR = Path(plugin_module.__file__).parent
TEMPLATE = PACKAGE_DIR / "templates" / "MaintenanceManagerProPlus_settings.jinja2"


def read_storage_tab():
    html = TEMPLATE.read_text(encoding="utf-8")
    start = html.index('id="mmpp_settings_tab_database"')
    return html[start : html.index('id="mmpp_settings_tab_info"', start)]


def assert_order(*texts):
    tab = read_storage_tab()
    positions = [tab.index(text) for text in texts]
    assert positions == sorted(positions)


def read_button(text):
    """The markup of the tab's only button with this text."""
    parts = read_storage_tab().split("<button")[1:]
    buttons = [part.split("</button>")[0] for part in parts]
    (button,) = [button for button in buttons if text in button]
    return button


def test_each_database_is_selected_in_its_own_section():
    assert_order(
        '{{ _("Instance Name") }}',
        '{{ _("Local SQLite3 Database") }}',
        "checkedValue: false",
        '{{ _("Use local SQLite3 database") }}',
        '{{ _("Database file location") }}',
        '{{ _("External Database") }}',
        "checkedValue: true",
        '{{ _("Use external database") }}',
        '{{ _("When using an external database, you will be responsible',
        '{{ _("Database scheme") }}',
        '{{ _("Upgrade database scheme") }}',
    )


def test_the_connection_shows_whatever_database_is_selected():
    # Only the buttons below it are for the selected database.
    assert_order(
        "databaseHost", "databasePort", "databasePassword", '"visible: useExternal"'
    )


def test_the_buttons_have_the_icons_of_the_other_plugins():
    test = read_button('{{ _("Test Connection") }}')
    assert 'class="fas fa-plug"' in test
    assert "css: {'fa-spin': testing}" in test
    assert 'class="fas fa-copy"' in read_button('{{ _("Copy Data from Internal DB") }}')
    assert 'class="icon-download"' in read_button("{{ _('Download SQL dump') }}")


def test_the_copy_is_a_button_that_can_be_undone():
    assert 'type="checkbox"' not in read_storage_tab()
    assert "click: copy, enable: canCopy" in read_button(
        '{{ _("Copy Data from Internal DB") }}'
    )
    assert "click: undoCopy" in read_button('{{ _("Undo") }}')
    assert_order("click: undoCopy", '"visible: undoUnsaved"')


def test_every_outcome_looks_like_in_the_other_plugins():
    # Bold text in a box, green when it worked and red when not.
    parts = read_storage_tab().split('<div class="alert')[1:]
    boxes = {
        binding: part.split("</div>")[0]
        for part in parts
        for binding in ("testText", "copyText", "upgradeText", "upgradeError")
        if f"text: {binding}" in part.split("</div>")[0]
    }

    assert sorted(boxes) == ["copyText", "testText", "upgradeError", "upgradeText"]
    for binding, box in boxes.items():
        assert f'data-bind="text: {binding}' in box.split("<b ")[1]
    assert boxes["upgradeText"].startswith(" alert-success")
    assert "color: green" in boxes["upgradeText"]
    assert "color: red" in boxes["upgradeError"]
    # It ends with the path of a backup, which would run out of the box.
    assert "overflow-wrap: break-word" in boxes["upgradeText"]
