"""Tests for the "Storage" tab in the settings dialog."""

import re
from pathlib import Path

import octoprint_MaintenanceManagerProPlus as plugin_module
from tests.test_database_manager import (
    backup_files,
    make_scheme_1_database,
    open_manager,
)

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
    assert 'class="icon-trash"' in read_button("click: deleteData")


def test_the_buttons_come_in_the_order_of_the_other_plugins():
    assert_order(
        "click: test,",
        "click: deleteData",
        '{{ _("Copy Data from Internal DB") }}',
        "click: dump,",
    )


def test_administrators_can_delete_the_data_of_this_instance():
    button = read_button("click: deleteData")
    assert "{{ _('Delete all data of this instance in the external database') }}" in (
        button
    )
    assert 'class="btn btn-danger"' in button
    assert "visible: canAdmin" in button


def test_nothing_else_is_started_while_deleting():
    for binding in ("click: test,", "click: deleteData"):
        assert "enable: !testing() && !deleting()" in read_button(binding)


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
        for binding in (
            "testText",
            "deleteText",
            "copyText",
            "upgradeText",
            "upgradeError",
        )
        if f"text: {binding}" in part.split("</div>")[0]
    }

    assert len(boxes) == 5
    for binding, box in boxes.items():
        assert f'data-bind="text: {binding}' in box.split("<b ")[1]
    assert "color: deleteFailed() ? 'red' : 'green'" in boxes["deleteText"]
    assert boxes["upgradeText"].startswith(" alert-success")
    assert "color: green" in boxes["upgradeText"]
    assert "color: red" in boxes["upgradeError"]
    # It ends with the path of a backup, which would run out of the box.
    assert "overflow-wrap: break-word" in boxes["upgradeText"]


def read_file_help():
    """The "?" text at the location of the local database file."""
    label = '{{ _("Database file location") }}{{ help(_("'
    return read_storage_tab().split(label)[1].split('")) }}')[0]


def test_the_backup_example_is_named_like_a_real_backup(tmp_path):
    make_scheme_1_database(tmp_path)
    open_manager(tmp_path)
    (backup,) = backup_files(tmp_path)

    text = read_file_help()
    assert text.startswith("Before a scheme upgrade,")
    # Same name but for the scheme version and the time.
    pattern = re.compile(r"V[^-]+-\d{8}-\d{4}")
    assert pattern.sub("*", text.split()[-1]) == pattern.sub("*", backup.name)
