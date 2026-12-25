"""Tests for utils/headusage.py: print time and prints of each tool head."""

from octoprint_MaintenanceManagerProPlus.utils.headusage import HeadUsage


def make(heads=2, printTime=0, prints=0):
    usage = HeadUsage()
    usage.setHeads(heads, printTime, prints)
    return usage


def test_nothing_is_counted_without_heads():
    usage = HeadUsage()
    usage.start(0)
    usage.extruded(60, {0: 5.0})
    usage.finish(100)

    assert usage.counting is False
    assert (usage.printTimes(), usage.prints()) == ([], [])


def test_the_time_goes_to_the_head_that_extrudes():
    usage = make()
    usage.start(1000)
    usage.extruded(1060, {0: 5.0})  # with heating up
    usage.extruded(1070, {})
    usage.extruded(1100, {1: 3.0})  # with changing the head
    usage.finish(1130)

    assert usage.printTimes() == [60, 70]
    assert usage.prints() == [1, 1]


def test_an_unused_head_gets_nothing():
    usage = make(4)
    for printTime in (0, 500):
        usage.start(printTime)
        usage.extruded(printTime + 400, {0: 5.0, 2: 0.0})
        usage.finish(printTime + 500)

    assert usage.printTimes() == [1000, 0, 0, 0]
    assert usage.prints() == [2, 0, 0, 0]


def test_heads_extruding_together_share_the_time():
    usage = make()
    usage.start(0)
    usage.extruded(100, {0: 30.0, 1: 10.0})
    usage.finish(120)

    # The rest goes to the head that extruded most.
    assert usage.printTimes() == [95, 25]


def test_a_print_without_extrusion_counts_for_no_head():
    usage = make()
    usage.start(0)
    usage.finish(300)
    usage.start(300)
    usage.extruded(310, {1: 1.0})
    usage.finish(320)

    assert usage.printTimes() == [0, 20]
    assert usage.prints() == [0, 1]


def test_extrusion_known_only_after_the_end_counts():
    usage = make()
    usage.start(0)
    usage.finish(300)
    usage.extruded(300, {0: 5.0})

    assert usage.printTimes() == [300, 0]
    assert usage.prints() == [1, 0]


def test_prints_switched_off_stay():
    usage = make()
    usage.start(0)
    usage.extruded(10, {0: 5.0}, countPrints=False)

    assert usage.prints() == [0, 0]
    assert usage.printTimes() == [10, 0]


def test_new_heads_go_on_from_the_whole_printer():
    usage = make(2, printTime=3600, prints=7)
    usage.start(3600)
    usage.extruded(3700, {0: 5.0})
    usage.setHeads(3, 3700, 8)
    usage.setHeads(2, 9999, 99)

    assert usage.printTimes() == [3700, 3600, 3700]
    assert usage.prints() == [8, 7, 8]


def test_heads_known_during_a_print_count_from_then_on():
    usage = HeadUsage()
    usage.start(0)
    usage.setHeads(2, 100, 1)
    usage.extruded(160, {1: 5.0})

    # The whole printer's counters hold the running print already.
    assert usage.printTimes() == [100, 160]
    assert usage.prints() == [1, 1]


def test_a_head_added_during_a_print_counts_that_print_once():
    usage = make()
    usage.start(0)
    usage.setHeads(3, 100, 1)
    usage.extruded(160, {2: 5.0})
    usage.finish(170)
    assert usage.printTimes() == [0, 0, 170]
    assert usage.prints() == [0, 0, 1]

    usage.start(170)
    usage.extruded(180, {2: 5.0})
    assert usage.printTimes() == [0, 0, 180]
    assert usage.prints() == [0, 0, 2]


def test_a_head_added_during_a_print_leaves_the_others_their_time():
    usage = make()
    usage.start(0)
    usage.setHeads(3, 100, 1)
    usage.extruded(160, {0: 5.0, 2: 5.0})

    assert usage.printTimes() == [80, 0, 130]
    assert usage.prints() == [1, 0, 1]


def test_stored_values_go_on_and_heads_out_of_range_are_ignored():
    usage = HeadUsage([100, 50], [2, 1])
    usage.start(100)
    usage.extruded(110, {5: 1.0})
    usage.extruded(120, {1: 1.0})

    assert usage.printTimes() == [100, 70]
    assert usage.prints() == [2, 2]
