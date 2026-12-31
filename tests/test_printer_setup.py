"""Tests for the printer setup logic: detection per connector and the counted parts."""

from octoprint_MaintenanceManagerProPlus.utils import printersetup as setup

# Excerpt of Klipper's configfile.settings of a printer with four tool heads.
U1_SETTINGS = {
    "printer": {"kinematics": "corexy", "max_velocity": 500.0},
    "extruder": {},
    "extruder1": {},
    "extruder2": {},
    "extruder3": {},
    "heater_bed": {},
    "heater_generic panda_breath": {},
    "panda_breath": {},
    "purifier": {"inner_fan_name": "circulation_fan"},
    "fan": {"pin": "e0:PB3"},
    "fan_generic cavity_fan": {"pin": "!PC8"},
    "fan_generic exhaust_fan": {"pin": "!PA8"},
    "heater_fan power_fan": {
        "pin": "!PC9",
        "heater": ["extruder", "extruder1", "extruder2", "extruder3"],
    },
    "heater_fan e0_nozzle_fan": {"pin": "!e0:PB0", "heater": ["extruder"]},
    "fan_generic e1_fan": {"pin": "e1:PB3"},
    "heater_fan e1_nozzle_fan": {"pin": "!e1:PB0", "heater": ["extruder1"]},
    "filament_feed left": {},
    "tmc2209 extruder": {},
}

K9_PROFILE = {
    "id": "_default",
    "name": "Easythreed K9",
    "model": "Easythreed K9",
    "extruder": {"count": 1, "sharedNozzle": False},
    "heatedBed": True,
    "heatedChamber": False,
    "volume": {"formFactor": "rectangular"},
}
U1_PROFILE = {
    "id": "u1",
    "name": "U1",
    "model": "Snapmaker U1",
    "extruder": {"count": 4, "sharedNozzle": False},
    "heatedBed": True,
    "heatedChamber": True,
    "volume": {"formFactor": "rectangular"},
}
A1MINI_PROFILE = {
    **K9_PROFILE,
    "id": "a1mini",
    "name": "A1mini",
    "model": "Bambulab A1mini",
}


def counters(parts):
    return {entry["key"]: entry for part in parts for entry in part["counters"]}


# ~~ detection


def test_moonraker_facts_of_a_snapmaker_u1():
    facts = setup.fromMoonraker(U1_SETTINGS)

    assert facts["complete"] is True
    assert facts["kinematics"] == {
        "value": "corexy",
        "source": "printer",
        "detail": "corexy",
    }
    assert facts["tools"] == 4
    assert facts["heatedBed"] is True
    assert facts["chamberHeater"] == "panda_breath"
    assert facts["filamentChanger"]["value"] == "none"
    assert facts["externalChamberHeater"] == {
        "value": "pandaBreath",
        "source": "printer",
        "detail": "panda_breath",
    }
    assert facts["airFilter"] == {
        "value": "present",
        "source": "printer",
        "detail": "purifier",
    }
    assert [
        (fan["id"], fan["role"], fan["tool"], fan["defaultOn"]) for fan in facts["fans"]
    ] == [
        ("fan", "part", 0, True),
        ("cavity_fan", "other", None, False),
        ("exhaust_fan", "other", None, False),
        ("power_fan", "other", None, False),
        ("e0_nozzle_fan", "hotend", 0, True),
        ("e1_fan", "part", 1, True),
        ("e1_nozzle_fan", "hotend", 1, True),
    ]
    assert facts["fans"][1]["source"] == "fan_generic cavity_fan"


def test_moonraker_names_other_kinematics_and_a_filament_changer():
    facts = setup.fromMoonraker(
        {
            "printer": {"kinematics": "delta"},
            "extruder": {},
            "mmu": {},
            "heater_generic chamber_heater": {},
            "fan_generic nevermore": {},
        }
    )

    assert facts["kinematics"]["value"] == "delta"
    assert facts["filamentChanger"] == {
        "value": "mmu",
        "source": "printer",
        "detail": "mmu",
    }
    assert facts["chamberHeater"] == "chamber_heater"
    assert facts["airFilter"]["detail"] == "nevermore"
    assert "externalChamberHeater" not in facts
    assert (
        setup.fromMoonraker({"printer": {"kinematics": "polar"}})["kinematics"]["value"]
        == "other"
    )


def test_moonraker_without_its_configuration_tells_nothing():
    assert setup.fromMoonraker(None) == {}
    assert setup.fromMoonraker({}) == {}


def test_bambu_a1_mini_without_ams():
    facts = setup.fromBambu(
        "a1_mini", {"has_ams": False, "has_air_filtration": False}, []
    )

    assert facts["complete"] is True
    assert facts["model"] == "Bambu Lab A1 mini"
    assert facts["kinematics"] == {
        "value": "cartesian",
        "source": "printer",
        "detail": None,
    }
    assert facts["tools"] == 1
    assert facts["chamberHeater"] is None
    assert facts["filamentChanger"]["value"] == "none"
    assert facts["airFilter"]["value"] == "none"


def test_bambu_names_its_ams_units():
    facts = setup.fromBambu("A1_MINI", {"has_ams": True}, ["AMS_LITE", "AMS_LITE"])

    assert facts["filamentChanger"] == {
        "value": "ams",
        "source": "printer",
        "detail": "AMS lite",
    }


def test_bambu_ams_data_alone_is_no_ams():
    facts = setup.fromBambu("a1_mini", {"has_ams": True}, [], amsConnected=0)
    assert facts["filamentChanger"] == {
        "value": "none",
        "source": "printer",
        "detail": None,
    }


def test_bambu_attached_ams_of_an_unknown_model():
    facts = setup.fromBambu("a1_mini", {"has_ams": True}, [], amsConnected=1)
    assert facts["filamentChanger"] == {
        "value": "ams",
        "source": "printer",
        "detail": None,
    }
    # Named units win over the count.
    named = setup.fromBambu("a1_mini", {"has_ams": True}, ["AMS_LITE"], amsConnected=0)
    assert named["filamentChanger"]["detail"] == "AMS lite"


def test_bambu_without_the_unit_count_trusts_has_ams():
    facts = setup.fromBambu("a1_mini", {"has_ams": True}, [])
    assert facts["filamentChanger"]["value"] == "ams"


def test_bambu_h2d_has_two_nozzles_and_a_chamber_heater():
    facts = setup.fromBambu(
        "h2d", {"has_ams": True, "has_air_filtration": True}, ["AMS_2_PRO", "AMS_HT"]
    )

    assert facts["tools"] == 2
    assert facts["chamberHeater"] == "chamber"
    assert facts["kinematics"]["value"] == "corexy"
    assert facts["filamentChanger"]["detail"] == "AMS 2 Pro, AMS HT"
    assert facts["airFilter"]["value"] == "present"


def test_bambu_before_the_model_is_known():
    assert setup.fromBambu(None, {}, []) == {}
    facts = setup.fromBambu("unknown", {"has_dual_extruder": True}, [])
    assert facts["complete"] is False
    assert facts["tools"] == 2


def test_the_profile_gives_the_kinematics_and_a_filament_changer():
    assert setup.fromProfile({"volume": {"formFactor": "circular"}})["kinematics"] == {
        "value": "delta",
        "source": "profile",
        "detail": None,
    }
    facts = setup.fromProfile(K9_PROFILE)
    assert facts["kinematics"] == {
        "value": "cartesian",
        "source": "profile",
        "detail": None,
        "assumed": True,
    }
    assert facts["filamentChanger"]["value"] == "none"
    shared = {**K9_PROFILE, "extruder": {"count": 5, "sharedNozzle": True}}
    assert setup.fromProfile(shared)["filamentChanger"]["value"] == "other"
    assert setup.fromProfile(None) == {}


def test_the_printer_beats_what_the_profile_assumes():
    facts = setup.mergeFacts(
        setup.fromProfile(U1_PROFILE), setup.fromMoonraker(U1_SETTINGS)
    )
    assert facts["kinematics"]["value"] == "corexy"
    assert "assumed" not in facts["kinematics"]


def test_serial_facts_from_m115_and_the_capability_report():
    facts = setup.fromSerial(
        {
            "FIRMWARE_NAME": "Marlin 2.1.2.1",
            "MACHINE_TYPE": "3D Printer",
            "EXTRUDER_COUNT": "1",
        },
        {"CHAMBER_TEMPERATURE": False, "AUTOREPORT_TEMP": True},
    )
    assert facts == {"tools": 1, "chamberHeater": None}

    facts = setup.fromSerial(
        {"MACHINE_TYPE": "Ender-3 V2", "EXTRUDER_COUNT": "x"},
        {"CHAMBER_TEMPERATURE": True},
    )
    assert facts == {"model": "Ender-3 V2", "chamberHeater": "chamber"}
    assert setup.fromSerial(None, None) == {}


def test_the_panda_breath_plugin_adds_an_external_chamber_heater():
    assert setup.fromPandaBreathPlugin(False) == {}
    assert (
        setup.fromPandaBreathPlugin(True)["externalChamberHeater"]["source"] == "plugin"
    )


def test_the_printer_beats_a_plugin_and_both_are_noted():
    printer = setup.fromMoonraker(U1_SETTINGS)
    plugin = setup.fromPandaBreathPlugin(True)

    for facts in (setup.mergeFacts(printer, plugin), setup.mergeFacts(plugin, printer)):
        heater = facts["externalChamberHeater"]
        assert heater["source"] == "printer"
        assert heater["plugin"] is True


# ~~ parts and counters


def test_a_serial_printer_counts_everything():
    parts = setup.buildParts(K9_PROFILE, {"connector": "serial"})

    assert [part["key"] for part in parts] == [
        "printer",
        "motion",
        "tool0",
        "bed",
        "fans",
        "airFilter",
    ]
    assert parts[0]["detail"] == "Easythreed K9"
    assert all(
        entry["available"] and entry["enabled"] for entry in counters(parts).values()
    )
    assert setup.activeCounters(K9_PROFILE, {"connector": "serial"}) == [
        "printTime",
        "powerOnTime",
        "prints",
        "axisX",
        "axisY",
        "axisZ",
        "heater:tool0",
        "extrusion",
        "heater:bed",
        "fan:fan0",
        "fan:hotend0",
    ]
    assert counters(parts)["fan:hotend0"]["assumed"] is True


def test_bambu_and_moonraker_count_travel_from_the_print_file():
    for connector, profile in (("bambu", A1MINI_PROFILE), ("moonraker", U1_PROFILE)):
        entries = counters(setup.buildParts(profile, {"connector": connector}))
        for key in setup.GCODE_COUNTERS:
            assert entries[key]["available"] is True
            assert entries[key]["enabled"] is True
            assert entries[key]["reason"] is None
            assert entries[key]["note"] == "printFile"
        assert entries["printTime"]["note"] is None
        assert entries["heater:bed"]["enabled"] is True


def test_the_tool_changes_say_whether_the_printer_counts_them():
    facts = {"connector": "moonraker", "toolChangeCounter": True}
    entries = counters(setup.buildParts(U1_PROFILE, facts))
    for index in range(4):
        assert entries[setup.toolChangesKey(index)]["note"] == "printerCounter"
    # Travel and extrusion still come from the print file.
    assert entries["axisX"]["note"] == "printFile"
    assert entries["extrusion:tool1"]["note"] == "printFile"

    for known in ({}, {"toolChangeCounter": False}):
        plain = {"connector": "moonraker", **known}
        entries = counters(setup.buildParts(U1_PROFILE, plain))
        assert entries["toolChanges:tool0"]["note"] == "printFile"


def test_serial_counts_travel_from_the_gcode_it_sends():
    facts = {"connector": "serial", **setup.fromSerial(capabilities={"SDCARD": False})}
    entries = counters(setup.buildParts(K9_PROFILE, facts))
    for key in setup.GCODE_COUNTERS:
        assert entries[key]["enabled"] is True
        assert entries[key]["note"] is None
    assert entries["fan:fan0"]["note"] is None
    assert entries["printTime"]["note"] is None


def test_serial_with_an_sd_card_says_which_sd_prints_count():
    assert setup.fromSerial(capabilities={"SDCARD": 1}) == {"sdCard": True}
    for facts in ({"sdCard": True}, {}):
        entries = counters(setup.buildParts(K9_PROFILE, {"connector": "serial", **facts}))
        for key in setup.GCODE_COUNTERS:
            assert entries[key]["note"] == setup.NOTE_SD_UPLOAD
        assert entries["fan:fan0"]["note"] == setup.NOTE_SD_UPLOAD
        # The firmware runs the hotend fan; its time follows the temperature.
        assert entries["fan:hotend0"]["note"] is None
        assert entries["printTime"]["note"] is None


def test_other_connectors_cannot_feed_the_gcode_counters():
    entries = counters(setup.buildParts(K9_PROFILE, {"connector": "prusalink"}))
    for key in setup.GCODE_COUNTERS:
        assert entries[key]["available"] is False
        assert entries[key]["enabled"] is False
        assert entries[key]["reason"] == "connector"
        assert entries[key]["note"] is None
    assert entries["printTime"]["enabled"] is True


def test_an_unknown_connection_feeds_every_counter():
    assert "axisX" in setup.activeCounters(K9_PROFILE, {})


def test_the_u1_has_four_tool_heads_and_a_chamber_heater():
    facts = {"connector": "moonraker", **setup.fromMoonraker(U1_SETTINGS)}
    parts = setup.buildParts(U1_PROFILE, facts)

    assert [part["key"] for part in parts] == [
        "printer",
        "motion",
        "tool0",
        "tool1",
        "tool2",
        "tool3",
        "bed",
        "chamber",
        "fans",
        "airFilter",
    ]
    assert parts[-1]["counters"] == []
    parts = parts[:-1]
    assert parts[-2]["detail"] == "panda_breath"
    assert [entry["key"] for entry in parts[-1]["counters"]] == [
        "fan:fan",
        "fan:e0_nozzle_fan",
        "fan:e1_fan",
        "fan:e1_nozzle_fan",
        "fan:cavity_fan",
        "fan:exhaust_fan",
        "fan:power_fan",
    ]
    assert setup.activeCounters(U1_PROFILE, facts) == [
        "printTime",
        "powerOnTime",
        "prints",
        "axisX",
        "axisY",
        "axisZ",
        "motor:a",
        "motor:b",
        "heater:tool0",
        "extrusion",
        "toolChanges:tool0",
        "heater:tool1",
        "extrusion:tool1",
        "toolChanges:tool1",
        "heater:tool2",
        "extrusion:tool2",
        "toolChanges:tool2",
        "heater:tool3",
        "extrusion:tool3",
        "toolChanges:tool3",
        "heater:bed",
        "heater:chamber",
        "fan:fan",
        "fan:e0_nozzle_fan",
        "fan:e1_fan",
        "fan:e1_nozzle_fan",
    ]


def test_switched_off_counters_are_not_counted_and_show_their_tasks():
    parts = setup.buildParts(
        K9_PROFILE, {"connector": "serial"}, ["axisZ", 5], {"axisZ": 2, "printTime": 1}
    )
    entries = counters(parts)

    assert entries["axisZ"]["enabled"] is False
    assert entries["axisZ"]["available"] is True
    assert entries["axisZ"]["tasks"] == 2
    assert entries["printTime"]["tasks"] == 1
    assert "axisZ" not in setup.activeCounters(
        K9_PROFILE, {"connector": "serial"}, ["axisZ"]
    )


def test_a_shared_nozzle_is_one_tool_head():
    profile = {**K9_PROFILE, "extruder": {"count": 4, "sharedNozzle": True}}
    parts = setup.buildParts(profile, {"connector": "bambu"})

    assert [part["key"] for part in parts if part["key"].startswith("tool")] == ["tool0"]
    assert setup.profileWarnings(profile, {"tools": 1}) == []


def test_each_tool_head_counts_its_extrusion_and_changes_from_the_print_file():
    entries = counters(setup.buildParts(U1_PROFILE, {"connector": "moonraker"}))
    for key in ("extrusion:tool3", "toolChanges:tool0", "toolChanges:tool3"):
        assert entries[key]["enabled"] is True
        assert entries[key]["note"] == "printFile"
    assert "filamentChanges" not in entries
    assert setup.toolConfig(U1_PROFILE, {"connector": "moonraker"}) == (4, False)


def test_one_tool_head_has_no_tool_changes():
    entries = counters(setup.buildParts(K9_PROFILE, {"connector": "serial"}))
    assert [key for key in entries if "tool" in key and "heater" not in key] == []
    assert "filamentChanges" not in entries


def test_a_shared_nozzle_counts_filament_changes():
    profile = {**K9_PROFILE, "extruder": {"count": 4, "sharedNozzle": True}}
    facts = {"connector": "serial", **setup.fromProfile(profile)}
    parts = setup.buildParts(profile, facts)

    changer = [part for part in parts if part["key"] == "filamentChanger"]
    assert [entry["key"] for entry in changer[0]["counters"]] == ["filamentChanges"]
    assert changer[0]["counters"][0]["note"] == setup.NOTE_SD_UPLOAD
    assert "filamentChanges" in setup.activeCounters(profile, facts)
    assert setup.toolConfig(profile, facts) == (1, True)


def test_the_filament_changer_follows_the_override():
    facts = {"connector": "serial", **setup.fromProfile(K9_PROFILE)}
    added = {"filamentChanger": "mmu"}
    assert "filamentChanges" not in setup.activeCounters(K9_PROFILE, facts)
    assert "filamentChanges" in setup.activeCounters(K9_PROFILE, facts, overrides=added)
    assert setup.toolConfig(K9_PROFILE, facts, added) == (1, True)

    ams = {"connector": "bambu", **setup.fromBambu("a1_mini", amsModels=["ams_lite"])}
    removed = {"filamentChanger": "none"}
    places = {
        entry["key"]: part["key"]
        for part in setup.buildParts(A1MINI_PROFILE, ams)
        for entry in part["counters"]
    }
    assert places["filamentChanges"] == "filamentChanger"
    assert setup.countsUnloading(ams) is False
    assert setup.countsUnloading(ams, removed) is True


def test_a_bambu_printer_without_a_changer_counts_filament_unloading():
    facts = {"connector": "bambu", **setup.fromBambu("a1_mini", amsConnected=0)}
    parts = {part["key"]: part for part in setup.buildParts(A1MINI_PROFILE, facts)}

    entry = parts["tool0"]["counters"][-1]
    assert (entry["key"], entry["note"]) == ("filamentChanges", "filamentUnloaded")
    assert entry["enabled"] is True
    assert "filamentChanger" not in parts
    # Not before the printer told what it has, and on no other connection.
    assert setup.countsUnloading({"connector": "bambu"}) is False
    assert setup.countsUnloading({**facts, "connector": "serial"}) is False


def test_a_bambu_printer_with_two_nozzles_counts_unloading_for_the_whole_printer():
    two = {**K9_PROFILE, "extruder": {"count": 2, "sharedNozzle": False}}
    facts = {"connector": "bambu", **setup.fromBambu("h2d", amsConnected=0)}
    places = [
        (part["key"], entry["note"])
        for part in setup.buildParts(two, facts)
        for entry in part["counters"]
        if entry["key"] == "filamentChanges"
    ]

    assert places == [("printer", "filamentUnloaded")]
    assert "filamentChanges" in setup.activeCounters(two, facts)

    # With an AMS only the slot changes in the print file count.
    ams = {"connector": "bambu", **setup.fromBambu("h2d", amsModels=["ams_2_pro"])}
    assert setup.activeCounters(two, ams).count("filamentChanges") == 1


def test_heads_count_apart_where_the_connection_tells_which_one_prints():
    two = {**K9_PROFILE, "extruder": {"count": 2, "sharedNozzle": False}}

    assert setup.countedHeads(two, {"connector": "serial"}) == 2
    assert setup.countedHeads(U1_PROFILE, {"connector": "moonraker"}) == 4
    for connector in ("bambu", "prusalink", None):
        assert setup.countedHeads(two, {"connector": connector}) == 0
    assert setup.countedHeads(K9_PROFILE, {"connector": "serial"}) == 0


def test_bambu_counts_filament_changes_but_no_tool_heads():
    two = {**K9_PROFILE, "extruder": {"count": 2, "sharedNozzle": False}}
    facts = {"connector": "bambu", **setup.fromBambu("h2d", amsModels=["ams_2_pro"])}
    entries = counters(setup.buildParts(two, facts))

    assert entries["extrusion"]["enabled"] is True
    for key in ("extrusion:tool1", "toolChanges:tool0", "toolChanges:tool1"):
        assert entries[key]["available"] is False
        assert entries[key]["reason"] == "connector"
    assert entries["filamentChanges"]["enabled"] is True
    assert entries["filamentChanges"]["note"] == "printFile"


def test_other_connectors_cannot_count_changes():
    profile = {**K9_PROFILE, "extruder": {"count": 2, "sharedNozzle": False}}
    entries = counters(setup.buildParts(profile, {"connector": "prusalink"}))
    assert entries["toolChanges:tool1"]["available"] is False
    assert entries["extrusion:tool1"]["available"] is False


def test_warnings_where_printer_and_profile_differ():
    warnings = setup.profileWarnings(
        {
            **U1_PROFILE,
            "extruder": {"count": 2},
            "heatedChamber": False,
            "heatedBed": False,
        },
        setup.fromMoonraker(U1_SETTINGS),
    )

    assert {"kind": "tools", "detected": 4, "profile": 2} in warnings
    assert {"kind": "heatedBed", "detected": True, "profile": False} in warnings
    # Klipper's chamber heater is read by name, so it counts without the profile.
    assert {
        "kind": "heatedChamber",
        "detected": True,
        "profile": False,
        "counted": True,
    } in warnings
    assert setup.profileWarnings(U1_PROFILE, setup.fromMoonraker(U1_SETTINGS)) == []


def test_properties_payload_reports_the_panda_breath_from_klipper_and_plugin():
    payload = setup.propertiesPayload(
        setup.mergeFacts(
            setup.fromMoonraker(U1_SETTINGS), setup.fromPandaBreathPlugin(True)
        )
    )

    assert payload["kinematics"]["value"] == "corexy"
    assert payload["externalChamberHeater"]["value"] == "pandaBreath"
    assert payload["externalChamberHeater"]["source"] == "printer"
    assert payload["externalChamberHeater"]["plugin"] is True

    plugin = setup.propertiesPayload(setup.fromPandaBreathPlugin(True))
    assert plugin["externalChamberHeater"]["source"] == "plugin"
    assert plugin["kinematics"] == {
        "value": None,
        "source": None,
        "detail": None,
        "plugin": False,
        "assumed": False,
    }
    # A part nobody reported counts as not present.
    assert plugin["airFilter"]["value"] == "none"
    assert plugin["airFilter"]["source"] is None
    assert (
        setup.propertiesPayload(setup.fromProfile(K9_PROFILE))["kinematics"]["assumed"]
        is True
    )


def test_overrides_and_switches_are_cleaned():
    assert setup.cleanOverrides({"kinematics": "corexy", "airFilter": "bogus"}) == {
        "kinematics": "corexy",
        "filamentChanger": "auto",
        "externalChamberHeater": "auto",
        "airFilter": "auto",
        "chamberHeater": "auto",
    }
    assert setup.cleanOverrides(None) == setup.DEFAULT_OVERRIDES
    assert setup.cleanDisabled(["axisZ", 3, None]) == {"axisZ"}
    assert setup.cleanDisabled("axisZ") == set()


# ~~ fans


def test_fans_off_by_default_count_only_once_switched_on():
    facts = {"connector": "moonraker", **setup.fromMoonraker(U1_SETTINGS)}

    entries = counters(setup.buildParts(U1_PROFILE, facts, enabled=["fan:cavity_fan"]))
    assert entries["fan:cavity_fan"]["defaultOn"] is False
    assert entries["fan:cavity_fan"]["enabled"] is True
    assert entries["fan:exhaust_fan"]["enabled"] is False
    # A fan on by default is switched off with the other counters.
    active = setup.activeCounters(U1_PROFILE, facts, ["fan:fan"], ["fan:power_fan"])
    assert "fan:fan" not in active
    assert "fan:power_fan" in active


def test_fan_names_stored_by_an_older_version_count_as_no_fans():
    facts = {"connector": "moonraker", "fans": ["fan", "cavity_fan"]}

    assert setup.fanList(facts) == []
    assert "fans" not in [part["key"] for part in setup.buildParts(U1_PROFILE, facts)]


def test_serial_fans_follow_the_printer_profile():
    facts = {"connector": "serial", "fans": [], "fanIndices": [2]}
    two = {**K9_PROFILE, "extruder": {"count": 2, "sharedNozzle": False}}

    assert [fan["id"] for fan in setup.fanList(facts, two)] == [
        "fan0",
        "hotend0",
        "hotend1",
        "fan2",
    ]
    assert setup.serialFanFacts(K9_PROFILE, [2, 0, "x"]) == {
        "fans": setup.fantime.serialFans(1, [2]),
        "fanIndices": [2],
    }


def test_bambu_facts_list_the_fans_of_the_model():
    facts = setup.fromBambu("a1_mini", {"has_ams": False})

    assert [fan["id"] for fan in facts["fans"]] == ["part", "heatbreak"]


# ~~ motors of CoreXY and the like


def klipper(kinematics):
    return {
        "connector": "moonraker",
        **setup.fromMoonraker({**U1_SETTINGS, "printer": {"kinematics": kinematics}}),
    }


def motion(parts):
    return next(part for part in parts if part["key"] == "motion")["counters"]


def test_klipper_names_the_motor_model():
    assert setup.motorModel(klipper("corexy")) == "corexy"
    assert setup.motorModel(klipper("limited_corexz")) == "corexz"
    assert setup.motorModel(klipper("hybrid_corexy")) == "hybrid_corexy"
    assert setup.motorModel(klipper("cartesian")) is None
    assert setup.motorModel(klipper("delta")) is None


def test_the_override_sets_the_motor_model():
    serial = {"connector": "serial", **setup.fromProfile(K9_PROFILE)}
    assert setup.motorModel(serial) is None
    assert setup.motorModel(serial, {"kinematics": "corexy"}) == "corexy"
    # Klipper's own name holds while the override names the detected kinematics.
    assert setup.motorModel(klipper("corexz"), {"kinematics": "corexy"}) == "corexz"
    assert setup.motorModel(klipper("corexz"), {"kinematics": "cartesian"}) is None


def test_bambu_corexy_models_count_both_motors():
    facts = {"connector": "bambu", **setup.fromBambu("p1s")}
    assert setup.motorModel(facts) == "corexy"
    assert setup.motorModel({"connector": "bambu", **setup.fromBambu("a1_mini")}) is None


def test_corexy_motors_join_the_motion_system():
    entries = motion(setup.buildParts(U1_PROFILE, klipper("corexy")))

    assert [entry["key"] for entry in entries] == [
        "axisX",
        "axisY",
        "axisZ",
        "motor:a",
        "motor:b",
    ]
    motors = {entry["key"]: entry for entry in entries}
    assert motors["motor:a"]["formula"] == "X+Y"
    assert motors["motor:b"]["formula"] == "X-Y"
    assert motors["motor:a"]["enabled"] is True
    assert motors["motor:a"]["note"] == "printFile"


def test_a_hybrid_corexy_counts_only_the_motor_that_drives_two_axes():
    entries = motion(setup.buildParts(U1_PROFILE, klipper("hybrid_corexy")))
    assert [entry["key"] for entry in entries][3:] == ["motor:a"]
    assert entries[3]["formula"] == "X-Y"


def test_cartesian_printers_have_no_motor_counters():
    entries = motion(setup.buildParts(K9_PROFILE, {"connector": "serial"}))
    assert [entry["key"] for entry in entries] == ["axisX", "axisY", "axisZ"]


def test_motor_counters_can_be_switched_off_and_follow_the_connector():
    active = setup.activeCounters(U1_PROFILE, klipper("corexy"), disabled=["motor:b"])
    assert "motor:a" in active
    assert "motor:b" not in active
    assert setup.isGcodeCounter("motor:a")
    assert setup.counterAvailable("motor:a", "bambu")
    assert not setup.counterAvailable("motor:a", "other")


# ~~ air filters


def u1_facts():
    return {"connector": "moonraker", **setup.fromMoonraker(U1_SETTINGS)}


def test_klipper_tells_which_objects_an_air_filter_can_read():
    facts = setup.fromMoonraker(U1_SETTINGS)

    assert facts["purifier"] is True
    assert facts["pandaBreathObject"] is True
    plain = setup.fromMoonraker({"printer": {"kinematics": "corexy"}})
    assert plain["purifier"] is False
    assert plain["pandaBreathObject"] is False


def test_the_u1_offers_every_air_filter_source():
    choices = setup.filterChoices(u1_facts(), U1_PROFILE)

    assert "fan" in choices["fans"]
    assert "exhaust_fan" in choices["fans"]
    assert choices["heaters"] == ["tool0", "tool1", "tool2", "tool3", "bed", "chamber"]
    assert choices["print"] is True
    assert choices["manual"] is True
    assert choices["pandaBreath"] is True
    assert choices["printerCounter"] is True


def test_a_serial_printer_offers_no_printer_counter_or_panda_breath():
    choices = setup.filterChoices({"connector": "serial"}, K9_PROFILE)

    assert choices["heaters"] == ["tool0", "bed"]
    assert choices["pandaBreath"] is False
    assert choices["printerCounter"] is False
    # The Panda Breath plugin makes it a source on any printer.
    plugin = setup.mergeFacts(setup.fromPandaBreathPlugin(True))
    assert setup.filterChoices(plugin, K9_PROFILE)["pandaBreath"] is True


def test_the_u1_suggests_its_purifier_and_the_panda_breath():
    suggestions = setup.filterSuggestions(u1_facts(), U1_PROFILE)

    assert [(entry["kind"], entry["source"], entry["ref"]) for entry in suggestions] == [
        ("purifier", "printerCounter", None),
        ("pandaBreath", "pandaBreath", None),
    ]
    assert suggestions[0]["key"] == "printerCounter:"


def test_a_klipper_fan_named_like_a_filter_is_suggested():
    facts = setup.fromMoonraker(
        {
            "printer": {"kinematics": "corexy"},
            "fan_generic nevermore": {},
            "fan_generic exhaust": {},
        }
    )

    suggestions = setup.filterSuggestions({"connector": "moonraker", **facts}, U1_PROFILE)

    assert [(entry["kind"], entry["ref"]) for entry in suggestions] == [
        ("filterFan", "nevermore")
    ]


def test_bambu_suggests_its_chamber_fan_only_when_it_has_one():
    p1s = {
        "connector": "bambu",
        **setup.fromBambu("p1s", {"has_air_filtration": True}, []),
    }
    a1 = {
        "connector": "bambu",
        **setup.fromBambu("a1", {"has_air_filtration": True}, []),
    }

    assert [entry["ref"] for entry in setup.filterSuggestions(p1s, K9_PROFILE)] == [
        "chamber"
    ]
    # Without a chamber fan nothing could count it.
    assert setup.filterSuggestions(a1, K9_PROFILE) == []


def test_a_suggestion_goes_once_a_filter_runs_on_its_source():
    filters = [{"id": "1", "source": "printerCounter", "ref": None}]

    suggestions = setup.filterSuggestions(u1_facts(), U1_PROFILE, filters)

    assert [entry["kind"] for entry in suggestions] == ["pandaBreath"]


def test_no_suggestions_while_the_air_filter_is_set_to_none():
    overrides = {"airFilter": "none"}

    assert setup.filterSuggestions(u1_facts(), U1_PROFILE, (), overrides) == []


def test_each_air_filter_is_a_counter_of_its_part():
    filters = [
        {
            "id": "1",
            "name": "Purifier",
            "place": "",
            "source": "printerCounter",
            "ref": None,
        },
        {"id": "2", "name": "Old", "place": "lid", "source": "fan", "ref": "gone_fan"},
    ]

    parts = setup.buildParts(
        U1_PROFILE, u1_facts(), disabled=["filter:2"], filters=filters
    )

    part = parts[-1]
    assert part["key"] == "airFilter"
    first, second = part["counters"]
    assert first["key"] == "filter:1"
    assert first["enabled"] is True
    assert first["note"] is None
    assert first["filter"] == {
        "id": "1",
        "name": "Purifier",
        "place": "",
        "source": "printerCounter",
        "ref": None,
    }
    assert second["enabled"] is False
    assert second["note"] == "sourceMissing"
    assert "filter:1" in setup.activeCounters(U1_PROFILE, u1_facts(), filters=filters)
    assert "filter:2" not in setup.activeCounters(
        U1_PROFILE, u1_facts(), disabled=["filter:2"], filters=filters
    )


def test_whether_a_filter_source_is_there():
    choices = setup.filterChoices(u1_facts(), U1_PROFILE)

    assert setup.filterSourceAvailable({"source": "fan", "ref": "fan"}, choices)
    assert not setup.filterSourceAvailable({"source": "fan", "ref": "nope"}, choices)
    assert setup.filterSourceAvailable({"source": "heater", "ref": "chamber"}, choices)
    assert setup.filterSourceAvailable({"source": "manual"}, choices)
    assert not setup.filterSourceAvailable({"source": "bogus"}, choices)


# ~~ chamber heater


def klipperWith(*sections):
    """Klipper settings with the given heater_generic sections (name -> section)."""
    settings = {"printer": {"kinematics": "corexy"}, "extruder": {}, "heater_bed": {}}
    for name, section in sections:
        settings["heater_generic " + name] = section
    return settings


def moonrakerFacts(settings, plugin=False):
    return {
        **setup.mergeFacts(
            setup.fromMoonraker(settings), setup.fromPandaBreathPlugin(plugin)
        ),
        "connector": "moonraker",
    }


def test_klipper_lists_its_heaters_and_picks_the_chamber_heater():
    facts = setup.fromMoonraker(
        klipperWith(
            ("panda_breath", {}),
            ("dryer", {}),
            ("chamber_heater", {"sensor_type": "Generic 3950"}),
        )
    )

    assert facts["klipperHeaters"] == [
        {"name": "panda_breath", "kind": "pandaBreath"},
        {"name": "dryer", "kind": "other"},
        {"name": "chamber_heater", "kind": "chamber"},
    ]
    # A heater named like the chamber goes before an external one.
    assert facts["chamberHeater"] == "chamber_heater"
    assert facts["externalChamberHeater"]["value"] == "pandaBreath"


def test_klipper_detects_dragonbreath_by_name_or_sensor_type():
    byName = setup.fromMoonraker(klipperWith(("dragonbreath", {})))
    assert byName["chamberHeater"] == "dragonbreath"
    assert byName["externalChamberHeater"] == {
        "value": "dragonBreath",
        "source": "printer",
        "detail": "dragonbreath",
    }

    bySensor = setup.fromMoonraker(
        klipperWith(("panda_breath", {}), ("box", {"sensor_type": "DragonBreath"}))
    )
    assert bySensor["klipperHeaters"][1] == {"name": "box", "kind": "dragonBreath"}
    assert bySensor["chamberHeater"] == "box"
    assert bySensor["externalChamberHeater"]["detail"] == "box"


def test_klipper_without_a_chamber_heater_picks_none():
    facts = moonrakerFacts(klipperWith(("dryer", {})))

    assert facts["chamberHeater"] is None
    assert setup.autoChamberHeater(facts, U1_PROFILE) == "none"
    assert setup.chamberHeaterChoices(facts) == ["none", "klipper:dryer"]


def test_auto_picks_klippers_chamber_heater_by_name():
    facts = moonrakerFacts(U1_SETTINGS, plugin=True)

    assert setup.chamberHeaterChoices(facts) == [
        "none",
        "pandaBreath",
        "klipper:panda_breath",
    ]
    source = setup.chamberHeaterSource(facts, None, U1_PROFILE)
    assert source == {
        "value": "klipper:panda_breath",
        "manual": False,
        "kind": "klipper",
        "name": "panda_breath",
        "missing": False,
        "external": True,
    }


def test_the_user_picks_another_klipper_heater():
    facts = moonrakerFacts(klipperWith(("chamber", {}), ("dryer", {})))
    source = setup.chamberHeaterSource(
        facts, {"chamberHeater": "klipper:dryer"}, U1_PROFILE
    )

    assert source["kind"] == "klipper"
    assert source["name"] == "dryer"
    assert source["manual"] is True
    assert source["external"] is False


def test_a_heater_picked_for_another_printer_is_missing():
    facts = moonrakerFacts(klipperWith(("chamber", {})))
    overrides = {"chamberHeater": "klipper:dragonbreath"}
    source = setup.chamberHeaterSource(facts, overrides, U1_PROFILE)

    assert source["missing"] is True
    assert source["kind"] is None
    parts = setup.buildParts(U1_PROFILE, facts, overrides=overrides)
    chamber = [part for part in parts if part["key"] == "chamber"][0]
    assert chamber["missing"] is True
    assert chamber["counters"] == []
    assert "heater:chamber" not in setup.activeCounters(
        U1_PROFILE, facts, overrides=overrides
    )
    # On Klipper the heaters are read by name; OctoPrint's own report is no choice.
    assert setup.chamberHeaterSource(facts, {"chamberHeater": "printer"})["missing"]


def test_klippers_chamber_heater_counts_without_the_profiles_heated_chamber():
    facts = moonrakerFacts(U1_SETTINGS)
    profile = {**U1_PROFILE, "heatedChamber": False}
    parts = setup.buildParts(profile, facts)
    chamber = [part for part in parts if part["key"] == "chamber"][0]

    assert chamber["source"] == "printer"
    assert chamber["detail"] == "panda_breath"
    assert chamber["heater"] == "klipper"
    assert [entry["key"] for entry in chamber["counters"]] == ["heater:chamber"]


def test_none_turns_the_chamber_heater_off():
    facts = moonrakerFacts(U1_SETTINGS)
    parts = setup.buildParts(U1_PROFILE, facts, overrides={"chamberHeater": "none"})

    assert "chamber" not in [part["key"] for part in parts]


def test_a_serial_printer_counts_the_reported_chamber_with_a_heated_chamber_profile():
    facts = {"connector": "serial", "chamberHeater": "chamber"}

    assert setup.chamberHeaterChoices(facts) == ["none", "printer"]
    # A firmware reports a chamber sensor; only the profile says it heats.
    assert setup.autoChamberHeater(facts, K9_PROFILE) == "none"
    assert (
        setup.autoChamberHeater(facts, {**K9_PROFILE, "heatedChamber": True}) == "printer"
    )
    forced = setup.buildParts(K9_PROFILE, facts, overrides={"chamberHeater": "printer"})
    chamber = [part for part in forced if part["key"] == "chamber"][0]
    assert chamber["source"] == "profile"
    assert chamber["heater"] == "printer"


def test_a_bambu_model_with_a_chamber_heater_counts_it():
    facts = {**setup.fromBambu("h2d"), "connector": "bambu"}

    assert setup.autoChamberHeater(facts, A1MINI_PROFILE) == "printer"
    chamber = [
        part
        for part in setup.buildParts(A1MINI_PROFILE, facts)
        if part["key"] == "chamber"
    ][0]
    assert chamber["source"] == "printer"
    assert setup.autoChamberHeater(
        {**setup.fromBambu("a1_mini"), "connector": "bambu"}, A1MINI_PROFILE
    ) == ("none")


def test_the_panda_breath_plugin_is_the_chamber_heater_without_one_of_the_printer():
    facts = {
        **setup.mergeFacts(
            setup.fromProfile(K9_PROFILE), setup.fromPandaBreathPlugin(True)
        ),
        "connector": "serial",
    }

    assert setup.chamberHeaterChoices(facts) == ["none", "printer", "pandaBreath"]
    source = setup.chamberHeaterSource(facts, None, K9_PROFILE)
    assert source["kind"] == "pandaBreath"
    assert source["external"] is True
    parts = setup.buildParts(K9_PROFILE, facts)
    chamber = [part for part in parts if part["key"] == "chamber"][0]
    assert chamber["source"] == "plugin"
    assert chamber["heater"] == "pandaBreath"
    assert "heater:chamber" in setup.activeCounters(K9_PROFILE, facts)

    # The printer's own heater goes first.
    heated = {**K9_PROFILE, "heatedChamber": True}
    assert setup.chamberHeaterSource(facts, None, heated)["kind"] == "printer"
    picked = setup.chamberHeaterSource(facts, {"chamberHeater": "pandaBreath"}, heated)
    assert picked["kind"] == "pandaBreath"


def test_chamber_heater_overrides_are_cleaned():
    clean = setup.cleanOverrides
    assert clean({"chamberHeater": "klipper:dryer"})["chamberHeater"] == "klipper:dryer"
    assert clean({"chamberHeater": "pandaBreath"})["chamberHeater"] == "pandaBreath"
    for bogus in ("klipper:", "klipper: ", "bogus", 3, None):
        assert clean({"chamberHeater": bogus})["chamberHeater"] == "auto"


def test_the_payload_lists_the_choices_and_klippers_heater_kinds():
    facts = moonrakerFacts(klipperWith(("chamber", {}), ("dragonbreath", {})))
    payload = setup.chamberHeaterPayload(facts, {"chamberHeater": "auto"}, U1_PROFILE)

    assert payload["override"] == "auto"
    assert payload["detected"] == "klipper:chamber"
    assert payload["value"] == "klipper:chamber"
    assert payload["choices"] == ["none", "klipper:chamber", "klipper:dragonbreath"]
    assert payload["heaters"] == {"chamber": "chamber", "dragonbreath": "dragonBreath"}


def test_the_heated_chamber_warning_tells_whether_the_heater_counts():
    serial = {"connector": "serial", "chamberHeater": "chamber"}
    assert setup.profileWarnings(K9_PROFILE, serial) == [
        {"kind": "heatedChamber", "detected": True, "profile": False, "counted": False}
    ]
    assert setup.profileWarnings(K9_PROFILE, serial, {"chamberHeater": "printer"})[0][
        "counted"
    ]
