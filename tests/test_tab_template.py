"""Tests for bindings of the Maintenance tab's dialogs."""

import re
from pathlib import Path

import octoprint_MaintenanceManagerProPlus as plugin_module

TEMPLATE = (
    Path(plugin_module.__file__).parent
    / "templates"
    / "MaintenanceManagerProPlus_tab.jinja2"
)


def test_the_replacement_is_kept_while_its_list_changes():
    # The code picks the replacement before the list of the picked part is there;
    # without valueAllowUnset Knockout takes the first part in the list instead.
    html = TEMPLATE.read_text(encoding="utf-8")

    for name in ("mmpp_done_swap_in", "mmpp_install_part"):
        select = re.search(r'<select id="%s".*?>\s*</select>' % name, html, re.S)
        assert "valueAllowUnset: true" in select.group(0), name
