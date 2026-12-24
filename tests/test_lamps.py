import pytest

from panel.lamps import Lamp, LampList, each_once, with_cable

STICK = "00:12:4b:00:00:00:00:01"


def device(ieee, given=None, manufacturer="TPRGBW", model="TPRGBW HW v0.3", seen="2026-12-22T14:00:00", available=True,
           entities=(), neighbors=(), coordinator=False, routes=()):
    """One entry of ZHA's device list, with all the fields the real one has. `routes` tells who gets its messages for
    another device: (that device, the next station, optionally the state of this entry)."""
    return {
        "ieee": ieee, "nwk": nwk(ieee), "manufacturer": manufacturer, "model": model, "name": f"{manufacturer} {model}",
        "quirk_applied": False, "quirk_class": "zigpy.device.Device", "exposes_features": [], "manufacturer_code": 1,
        "power_source": "Mains", "lqi": 180, "rssi": -60, "last_seen": seen, "available": available,
        "device_type": "Coordinator" if coordinator else "Router", "signature": {}, "active_coordinator": coordinator,
        "entities": [{"entity_id": e, "name": "x"} for e in entities], "endpoint_names": [],
        "routes": [_route("0x1234", "0x0005"), _route("0xA0F0", "0xFFFE", "Discovery_Underway")]
                  + [_route(f"0x{nwk(to):04X}", f"0x{nwk(station):04X}", *status) for to, station, *status in routes],
        "neighbors": [{"device_type": "Router", "rx_on_when_idle": "On", "relationship": "Sibling",
                       "extended_pan_id": "x", "ieee": i, "nwk": f"0x{nwk(i):04X}", "permit_joining": "Unknown", "depth": "15",
                       "lqi": str(lqi)} for i, lqi in neighbors],
        "user_given_name": given, "device_reg_id": "x", "area_id": None}


def nwk(ieee):
    """The short address of a device. The stick always has 0."""
    return 0 if ieee == STICK else 0xA000 + int(ieee[-2:], 16)


def _route(to, station, status="Active"):
    return {"dest_nwk": to, "route_status": status, "memory_constrained": False, "many_to_one": True,
            "route_record_required": False, "next_hop": station}


def stick(**fields):
    return device(STICK, manufacturer="Silicon Labs", model="EZSP", coordinator=True, **fields)


def ieee(n):
    return f"54:0f:57:ff:fe:00:00:{n:02x}"


class Clock:
    """Feeds the list once per poll with a last_seen text that changes only while a lamp is heard."""

    def __init__(self, **fields):
        self.list, self.fields, self.count = LampList(), fields, 0

    def poll(self, now, heard=True):
        self.count += heard
        text = f"2026-12-22T{self.count // 3600:02}:{self.count // 60 % 60:02}:{self.count % 60:02}"
        self.list.update([device(ieee(1), "Lamp 1", seen=text, **self.fields)], {}, now)
        return self.list.lamps(now)[0]


def test_counts_only_our_lamps_in_natural_order():
    lamps = LampList()
    lamps.update([
        stick(), device(ieee(1), "Lamp 10"), device(ieee(2), "Lamp 2"),
        device(ieee(3), "Plug", manufacturer="IKEA of Sweden", model="TRADFRI control outlet"),
    ], {}, 0)
    assert [lamp.name for lamp in lamps.lamps(0)] == ["Lamp 2", "Lamp 10"]


def test_unnamed_lamps_can_be_told_apart_and_keep_their_order():
    lamps = LampList()
    lamps.update([device("54:0f:57:ff:fe:00:02:bb"), device("54:0f:57:ff:fe:00:01:aa")], {}, 0)
    first = [lamp.name for lamp in lamps.lamps(0)]
    lamps.update([device("54:0f:57:ff:fe:00:01:aa"), device("54:0f:57:ff:fe:00:02:bb")], {}, 10)
    assert first == ["TPRGBW HW v0.3 01AA", "TPRGBW HW v0.3 02BB"]
    assert [lamp.name for lamp in lamps.lamps(10)] == first


def test_names_that_mix_digits_and_letters_can_be_sorted():
    lamps = LampList()
    lamps.update([device(ieee(n), name) for n, name in enumerate(["Bar", "2 links", "bar 2", "Bar 10", "10 rechts"])], {}, 0)
    assert [lamp.name for lamp in lamps.lamps(0)] == ["2 links", "10 rechts", "Bar", "bar 2", "Bar 10"]


def test_unplugged_lamp_goes_offline_within_a_minute():
    clock = Clock()
    for now in range(0, 101, 10):
        assert clock.poll(now).online
    for now in range(110, 160, 10):
        assert clock.poll(now, heard=False).online
    lamp = clock.poll(160, heard=False)
    assert not lamp.online and lamp.seen == pytest.approx(60)
    assert len(clock.list.lamps(160)) == 1  # it still counts for the total


def test_offline_lamp_returns_when_it_is_heard_again():
    clock = Clock()
    clock.poll(0)
    clock.poll(10)
    assert not clock.poll(300, heard=False).online
    assert clock.poll(310).online


def test_wrong_clock_or_time_zone_does_not_matter():
    lamps = LampList()
    for now, seen in ((0, "2026-12-22T13:00:00"), (10, "2026-12-22T13:00:07"), (300, "1970-01-01T01:00:09")):
        lamps.update([device(ieee(1), seen=seen)], {}, now)
        assert lamps.lamps(now)[0].online


def test_lamp_that_is_already_gone_when_we_start_is_offline_after_half_a_minute():
    clock = Clock()
    assert clock.poll(0).online                      # we can't know yet
    assert clock.list.silent(0) == [ieee(1)]         # so it is asked at once
    assert not clock.poll(40, heard=False).online


def test_silent_lamp_is_asked_several_times_before_it_counts_as_gone():
    clock = Clock()
    clock.poll(0)
    clock.poll(100)
    asked = [now for now in range(101, 170) if clock.list.silent(now)]
    assert asked == [120, 130, 140, 150]
    assert clock.list.lamps(152)[0].online  # an answer to the third one can take until this poll to show up


def test_offline_lamp_is_not_asked_any_more():
    # Asking a lamp that is gone makes the whole network search for it. It reports back by itself.
    clock = Clock()
    clock.poll(0)
    clock.poll(10)
    assert not clock.poll(70, heard=False).online
    assert clock.list.silent(70) == []


def test_never_heard_lamp_is_offline():
    # ZHA fills in the current time for a device it has never heard, so the text changes every time.
    clock = Clock(available=False)
    assert [clock.poll(now).online for now in range(0, 200, 10)] == [False] * 20


def test_temperature_and_signal():
    lamps = LampList()
    states = {"sensor.a": {"state": "31.6", "attributes": {"device_class": "temperature"}},
              "sensor.b": {"state": "unavailable", "attributes": {"device_class": "temperature"}},
              "sensor.c": {"state": "77", "attributes": {"device_class": "signal_strength"}}}
    lamps.update([device(ieee(1), entities=["sensor.c", "sensor.a"]), device(ieee(2), entities=["sensor.b"])], states, 0)
    one, two = lamps.lamps(0)
    assert (one.temperature, one.lqi, two.temperature) == (31.6, 180, None)


def test_where_people_measure_in_fahrenheit_it_is_converted():
    lamps = LampList()
    states = {"sensor.a": {"state": "88.9", "attributes": {"device_class": "temperature", "unit_of_measurement": "°F"}}}
    lamps.update([device(ieee(1), entities=["sensor.a"])], states, 0)
    assert lamps.lamps(0)[0].temperature == 31.6


def updating(lamps, percent, now, running=True):
    states = {"update.a": {"state": "on", "attributes": {"in_progress": running, "update_percentage": percent}}}
    lamps.update([device(ieee(1), entities=["update.a"])], states, now)
    return lamps.updating(now)


def test_the_number_of_the_firmware_file():
    lamps = LampList()
    for version, number in (("0x0000000b", 11), ("11", 11), (None, None), ("unknown", None)):
        lamps.update([device(ieee(1), entities=["update.a"])], {"update.a": {"state": "off", "attributes": {
            "in_progress": version == "11", "installed_version": version}}}, 0)
        assert (lamps.lamps(0)[0].firmware, lamps.lamps(0)[0].updating) == (number, version == "11")
    lamps.update([device(ieee(1))], {}, 0)
    assert (lamps.lamps(0)[0].firmware, lamps.lamps(0)[0].updating) == (None, False)


def test_nobody_knows_who_answers_before_the_first_answer_and_without_zha():
    clock = Clock()
    assert (clock.poll(0).zigbee, clock.poll(30, heard=False).zigbee) == (None, None)
    assert (clock.poll(40, heard=False).zigbee, clock.poll(50).zigbee, clock.poll(60).zigbee) == (False, True, True)
    assert (clock.list.lamps(64)[0].zigbee, clock.list.lamps(66)[0].zigbee, clock.list.lamps(900)[0].zigbee) == (True, None, None)


def test_firmware_update_is_noticed():
    lamps = LampList()
    assert not updating(lamps, None, 0, running=False)
    assert updating(lamps, 10, 10)
    assert not updating(lamps, None, 20, running=False)


def test_stuck_update_no_longer_counts_after_ten_minutes():
    lamps = LampList()
    assert updating(lamps, 10, 0)
    assert updating(lamps, 10, 599)
    assert not updating(lamps, 10, 601)
    assert updating(lamps, 11, 700)  # it moves again
    assert updating(lamps, 11, 1299)


def test_silence_during_an_update_does_not_count():
    # Nobody is asked then, so a quiet lamp isn't a missing one.
    lamps = LampList()
    for now in range(0, 900, 10):
        updating(lamps, now // 9, now)
        assert lamps.lamps(now)[0].online
    updating(lamps, None, 900, running=False)
    assert lamps.silent(900) == [ieee(1)]  # asked as soon as the update is over
    updating(lamps, None, 970, running=False)
    assert not lamps.lamps(970)[0].online


def test_missing_lamp_stays_missing_during_an_update():
    lamps = LampList()
    updating(lamps, None, 0, running=False)
    updating(lamps, None, 61, running=False)
    for now in range(70, 700, 10):
        updating(lamps, now // 7, now)
        assert not lamps.lamps(now)[0].online


def test_time_without_home_assistant_does_not_count_as_silence():
    clock = Clock()
    clock.poll(0)
    clock.poll(10)
    clock.list.resume(900)
    assert clock.poll(900, heard=False).online
    assert not clock.poll(1021, heard=False).online


def test_updates_of_other_things_do_not_count():
    lamps = LampList()
    states = {"update.home_assistant_core": {"state": "on", "attributes": {"in_progress": True}}}
    lamps.update([device(ieee(1))], states, 0)
    assert not lamps.updating(0)


def test_mesh_links_are_unique_and_use_the_better_value():
    lamps = LampList()
    lamps.update([
        stick(neighbors=[(ieee(1), 120)]),
        device(ieee(1), "Lamp 1", neighbors=[(STICK, 200), (ieee(2), 90)]),
        device(ieee(2), "Lamp 2", neighbors=[(ieee(1), 60), ("aa:aa:aa:aa:aa:aa:aa:aa", 255)]),
        device(ieee(3), "Plug", manufacturer="IKEA of Sweden"),
    ], {}, 0)
    mesh = lamps.mesh(0)
    assert [{key: node[key] for key in ("id", "name", "kind", "online")} for node in mesh["nodes"]] == [
        {"id": STICK, "name": "STICK", "kind": "stick", "online": True},
        {"id": ieee(1), "name": "Lamp 1", "kind": "lamp", "online": True},
        {"id": ieee(2), "name": "Lamp 2", "kind": "lamp", "online": True},
        {"id": ieee(3), "name": "Plug", "kind": "other", "online": True}]
    assert mesh["links"] == [{"a": STICK, "b": ieee(1), "lqi": 200}, {"a": ieee(1), "b": ieee(2), "lqi": 90}]


def test_mesh_shows_no_links_to_lamps_that_are_gone():
    lamps = LampList()
    one = device(ieee(1), "Lamp 1", neighbors=[(ieee(2), 200)])
    lamps.update([one, device(ieee(2), "Lamp 2", available=False)], {}, 0)
    assert [node["online"] for node in lamps.mesh(0)["nodes"]] == [True, False]
    assert lamps.mesh(0)["links"] == []


# --- how the stick reaches the lamps

def ways(*devices, **of_the_stick):
    """For each lamp the names of those between it and the stick, and whether that is known and not only likely."""
    lamps = LampList()
    lamps.update([stick(**of_the_stick), *devices], {}, 0)
    nodes = lamps.mesh(0)["nodes"]
    names, found = {node["id"]: node["name"] for node in nodes}, {}
    assert (nodes[0]["way"], nodes[0]["stops"]) == ([STICK], [])
    for node in nodes[1:]:
        way = node["way"]
        assert way is None or (way[0], way[-1]) == (STICK, node["id"])
        between = way and [names[id] for id in way[1:-1]]
        assert node["stops"] in (between, None)
        found[node["name"]] = between, node["stops"] is not None
    return found


# The stick reaches BAR0 and BAR2 directly and the others through them. S is the stick, 0 to 5 are the lamps BAR0 to
# BAR5, and "1>0" means that messages for BAR1 go to BAR0 next.
TABLES = {"S": "0>0 1>0 2>2 3>2 4>2 5>2", "0": "S>1 1>1 4>5", "1": "S>0 2>3 5>4", "2": "S>0 1>4 3>3 4>4 5>5",
          "3": "S>2 0>4 5>5", "4": "S>2 1>0 3>3", "5": "S>1 0>2 4>4"}


def network(tables, missing=""):
    """Its devices, the stick first. Everyone hears everyone."""
    def address(letter):
        return STICK if letter == "S" else ieee(int(letter))
    return [(stick if letter == "S" else device)(
        *([] if letter == "S" else [address(letter), f"BAR{letter}"]), available=letter not in missing,
        neighbors=[(address(other), 100) for other in tables if other != letter],
        routes=[tuple(map(address, entry.split(">"))) for entry in table.split()]) for letter, table in tables.items()]


def ways_in(tables, missing=""):
    of_the_stick, *lamps = network(tables, missing)
    found = LampList()
    found.update([of_the_stick, *lamps], {}, 0)
    return {node["name"]: node["stops"] for node in found.mesh(0)["nodes"][1:]}


def test_the_table_of_the_stick_tells_the_ways():
    # What the lamps tell about their way to the stick is no use: BAR0 names BAR1, and BAR1 names BAR0.
    assert ways_in(TABLES) == {"BAR0": [], "BAR1": ["BAR0"], "BAR2": [], "BAR3": ["BAR2"], "BAR4": ["BAR2"], "BAR5": ["BAR2"]}


def test_the_ways_of_yesterday_do_not_count_if_their_lamps_are_missing():
    # After a cold start ZHA still has the old tables.
    assert ways_in(TABLES, missing="02") == dict.fromkeys(f"BAR{n}" for n in range(6))
    assert ways_in(TABLES, missing="1") == ways_in(TABLES) | {"BAR1": None}


def test_a_way_can_lead_through_several_lamps():
    # The stick hears all of them, but that isn't the way it uses.
    assert ways(device(ieee(1), "Lamp 1", neighbors=[(STICK, 90)], routes=[(ieee(2), ieee(2)), (ieee(3), ieee(2))]),
                device(ieee(2), "Lamp 2", neighbors=[(ieee(1), 80), (STICK, 200)], routes=[(ieee(3), ieee(3))]),
                device(ieee(3), "Lamp 3", neighbors=[(ieee(2), 70), (STICK, 255)]),
                routes=[(ieee(n), ieee(1)) for n in (1, 2, 3)]) == {
        "Lamp 1": ([], True), "Lamp 2": (["Lamp 1"], True), "Lamp 3": (["Lamp 1", "Lamp 2"], True)}


def test_if_nobody_knows_the_way_it_is_probably_the_direct_one():
    # The best connection of the lamps 1 and 2 is the one to each other. That isn't the one that is used.
    assert ways(device(ieee(1), "Lamp 1", neighbors=[(STICK, 60), (ieee(2), 255)]), device(ieee(2), "Lamp 2"),
                neighbors=[(ieee(2), 50)]) == {"Lamp 1": ([], False), "Lamp 2": ([], False)}


def test_if_the_stick_does_not_hear_a_lamp_it_is_probably_the_way_through_the_best_neighbour():
    assert ways(device(ieee(1), "Lamp 1", neighbors=[(STICK, 200), (ieee(3), 90)]),
                device(ieee(2), "Lamp 2", neighbors=[(STICK, 200), (ieee(3), 120)]), device(ieee(3), "Lamp 3"),
                device(ieee(4), "Lamp 4", neighbors=[(ieee(3), 250)]), device(ieee(5), "Lamp 5"),
                routes=[(ieee(1), ieee(1)), (ieee(2), ieee(2))]) == {
        "Lamp 1": ([], True), "Lamp 2": ([], True), "Lamp 3": (["Lamp 2"], False), "Lamp 4": (["Lamp 2", "Lamp 3"], False),
        "Lamp 5": (None, False)}


def test_every_step_of_a_way_is_a_link():
    # The neighbour tables are read one after the other, and one of them can be missing.
    lamps = LampList()
    lamps.update([stick(routes=[(ieee(1), ieee(1)), (ieee(2), ieee(1))]), device(ieee(1), routes=[(ieee(2), ieee(2))]),
                  device(ieee(2))], {}, 0)
    assert lamps.mesh(0)["links"] == [{"a": STICK, "b": ieee(1), "lqi": 0}, {"a": ieee(1), "b": ieee(2), "lqi": 0}]


def test_a_likely_way_never_leads_through_the_lamp_itself():
    # The stick only tells how it reaches lamp 3, through the other two.
    assert ways(device(ieee(1), "Lamp 1", neighbors=[(ieee(3), 250)], routes=[(ieee(3), ieee(2))]),
                device(ieee(2), "Lamp 2", neighbors=[(ieee(3), 250)], routes=[(ieee(3), ieee(3))]),
                device(ieee(3), "Lamp 3"), routes=[(ieee(3), ieee(1))]) == {
        "Lamp 1": ([], False), "Lamp 2": (["Lamp 1"], False), "Lamp 3": (["Lamp 1", "Lamp 2"], True)}


@pytest.mark.parametrize("of_the_stick,of_lamp_1", [
    ([(ieee(2), ieee(9))], []),                                         # lamp 9 was removed
    ([(ieee(2), ieee(2), "Inactive")], []),                             # an old entry that isn't used any more
    ([(ieee(2), ieee(1))], []),                                         # lamp 1 doesn't know how to go on
    ([(ieee(2), ieee(1))], [(ieee(2), ieee(1))]),                       # in circles
    ([(ieee(2), ieee(1))], [(ieee(2), STICK)])])
def test_a_way_that_leads_nowhere_does_not_count(of_the_stick, of_lamp_1):
    assert ways(device(ieee(1), "Lamp 1", neighbors=[(STICK, 60), (ieee(2), 255)], routes=of_lamp_1),
                device(ieee(2), "Lamp 2", neighbors=[(STICK, 50)]),
                routes=[(ieee(1), ieee(1)), *of_the_stick]) == {"Lamp 1": ([], True), "Lamp 2": ([], False)}


def test_a_scan_takes_long_if_lamps_are_missing():
    # In a real network it took 5 seconds for each lamp that was there, and 58 for each missing one.
    button = device(ieee(9), "Button", manufacturer="IKEA of Sweden") | {"device_type": "EndDevice"}  # has no tables
    for missing, seconds in (("", 70), ("45", 170)):
        found = LampList()
        found.update([*network(TABLES, missing), button], {}, 0)
        assert found.scan_time(0) == seconds


def test_unexpected_routing_tables_do_no_harm():
    of_the_stick, *lamps = network(TABLES)
    of_the_stick["routes"] = [_route(None, 7), _route("lamp", "0x"), _route("", "0xA001"), _route("0xA001", None)]
    found = LampList()
    found.update([of_the_stick, *lamps], {}, 0)
    assert {node["name"]: (len(node["way"]), node["stops"]) for node in found.mesh(0)["nodes"][1:]} == {
        f"BAR{n}": (2, None) for n in range(6)}


def test_lamps_that_are_gone_have_no_way_and_are_no_station():
    assert ways(device(ieee(1), "Lamp 1", neighbors=[(STICK, 200)], routes=[(ieee(2), ieee(2))], available=False),
                device(ieee(2), "Lamp 2", neighbors=[(STICK, 60), (ieee(1), 250)]),
                routes=[(ieee(1), ieee(1)), (ieee(2), ieee(1))]) == {"Lamp 1": (None, False), "Lamp 2": ([], False)}


# --- lamps that are on the cable too

def lamp(ieee, name, online=True, seen=1.0, lqi=None, temperature=None, **more):
    return Lamp(ieee, name, online, seen, lqi, None, temperature, **more)


def test_the_number_at_the_end_of_a_given_name_is_the_address_on_the_cable():
    lamps = LampList()
    lamps.update([
        stick(), device(ieee(1), "BAR6"), device(ieee(2), "Lamp 12"), device(ieee(3), "Kitchen"),
        device("54:0f:57:ff:fe:00:00:17"),  # nobody has named it, so this is only a part of its Zigbee address
        device(ieee(5), "Door 4"), device(ieee(6), "Window 4"),
        device(ieee(7), "Plug 7", manufacturer="IKEA of Sweden", model="TRADFRI control outlet")], {}, 0)
    assert lamps.numbers() == {6: ieee(1), 12: ieee(2)}


def test_lamp_0_is_the_one_with_address_10():
    lamps = LampList()  # there is no address 0
    lamps.update([device(ieee(1), "BAR0"), device(ieee(2), "BAR1")], {}, 0)
    assert lamps.numbers() == {10: ieee(1), 1: ieee(2)}
    lamps.update([device(ieee(1), "BAR0"), device(ieee(2), "BAR10")], {}, 0)
    assert lamps.numbers() == {10: ieee(2)}


def test_a_lamp_on_both_ways_is_listed_once():
    radio = [lamp("a", "BAR2", seen=30, lqi=200, temperature=31.0, zigbee=True),
             lamp("b", "BAR6", seen=40, lqi=90, temperature=30.0, zigbee=True),
             lamp("c", "BAR7", online=False, seen=900), lamp("d", "BAR8", online=False, seen=800),
             lamp("e", "BAR10", seen=5, temperature=29.0, zigbee=None)]
    wired = {6: lamp("cable-6", "Lamp 6", temperature=33.1), 7: lamp("cable-7", "Lamp 7", online=False, seen=700),
             8: lamp("cable-8", "Lamp 8"), 9: lamp("cable-9", "Lamp 9", seen=2), 10: lamp("cable-10", "Lamp 10")}
    each = each_once(radio, wired, {2: "a", 6: "b", 7: "c", 8: "d", 10: "e"})
    assert [tuple(one[key] for key in ("id", "name", "online", "wired", "seen", "temperature")) for one in each] == [
        ("a", "BAR2", True, False, 30, 31.0),
        ("b", "BAR6", True, True, 1, 33.1),
        ("c", "BAR7", False, False, 700, None),   # nobody hears it any more
        ("d", "BAR8", True, True, 1, None),       # Zigbee doesn't reach it, the cable does
        ("e", "BAR10", True, True, 1, 29.0),      # an older board, which can't measure
        ("cable-9", "Lamp 9", True, True, 2, None)]
    assert each[0]["lqi"] == 200
    assert [one["zigbee"] for one in each] == [True, True, False, False, None, False]


def test_the_cable_knows_more_about_a_lamp_and_knows_it_better():
    radio = [lamp("a", "BAR6", firmware=9), lamp("b", "BAR7", firmware=9), lamp("c", "BAR8", firmware=9)]
    wired = {6: lamp("cable-6", "Lamp 6", firmware=11, volts=11.9, lowest=11.4, running=70.0),
             7: lamp("cable-7", "Lamp 7", online=False, firmware=11, volts=11.9, running=900.0),  # not there any more
             8: lamp("cable-8", "Lamp 8"),  # an older board
             9: lamp("cable-9", "Lamp 9", online=False, firmware=11, volts=11.9)}
    assert [[one[key] for key in ("firmware", "volts", "lowest", "running")] for one in each_once(radio, wired, {6: "a", 7: "b", 8: "c"})] == [
        [11, 11.9, 11.4, 70.0], [9, None, None, None], [9, None, None, None], [None] * 4]


def test_the_mesh_shows_the_cable_and_what_hangs_on_it():
    mesh = {"nodes": [{"id": "s", "name": "STICK", "kind": "stick", "online": True},
                      {"id": "a", "name": "BAR2", "kind": "lamp", "online": True},
                      {"id": "b", "name": "BAR6", "kind": "lamp", "online": False}],
            "links": [{"a": "s", "b": "a", "lqi": 200}]}
    lamps = each_once([lamp("a", "BAR2"), lamp("b", "BAR6", online=False)],
                      {6: lamp("cable-6", "Lamp 6"), 9: lamp("cable-9", "Lamp 9"), 11: lamp("cable-11", "Lamp 11", online=False)}, {6: "b"})
    both = with_cable(mesh, lamps)
    assert [(node["name"], node["kind"], node["online"]) for node in both["nodes"]] == [
        ("STICK", "stick", True), ("CABLE", "cable", True), ("BAR2", "lamp", True), ("BAR6", "lamp", True),
        ("Lamp 9", "lamp", True), ("Lamp 11", "lamp", False)]
    assert both["links"] == [{"a": "s", "b": "a", "lqi": 200}, {"a": "cable", "b": "b", "lqi": None},
                             {"a": "cable", "b": "cable-9", "lqi": None}]


# ---

def test_removed_lamp_disappears():
    lamps = LampList()
    lamps.update([device(ieee(1)), device(ieee(2))], {}, 0)
    lamps.update([device(ieee(2))], {}, 10)
    assert [lamp.ieee for lamp in lamps.lamps(10)] == [ieee(2)]
