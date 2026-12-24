import asyncio
import json
import re
import time
from pathlib import Path

import aiohttp
import pytest

from panel import web
from panel.options import Options

from .helpers import Clock, fake_home, run_async, running_panel, soon

ON = 203  # 80 % of 254


def lit(fake, level=ON, white=0):
    return all((lamp.level, lamp.white) == (level, white) for lamp in fake.lamps)


@run_async
async def test_a_tap_reaches_the_lamps_and_all_pages(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        one, two = await home.page(), await home.page()
        assert (one.state["mode"], one.state["status"], one.state["online"], one.state["total"]) == (None, "ok", 10, 10)
        await one.send("mode", id="putzlicht")
        await soon(lambda: lit(fake, 25, 254))
        await soon(lambda: two.state["mode"] == "putzlicht")
        await soon(lambda: two.last["colours"]["colours"] == ["#FFFFFF"] * 10)


@run_async
async def test_pages_learn_the_modes(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        modes = (await home.page()).last["session"]["modes"]
        assert [m["title"] for m in modes][:2] == ["RAINBOW", "MODEL CITIZENS"]
        assert all(m["id"] and m["art"] for m in modes)


@run_async
async def test_the_mode_survives_a_restart(tmp_path):
    async with fake_home() as fake:
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.send("mode", id="solid")
            await soon(lambda: lit(fake))
        for lamp in fake.lamps:
            lamp.level = 0
        async with running_panel(fake, tmp_path) as home:
            assert (await home.page()).state["mode"] == "solid"
            await soon(lambda: lit(fake))


@run_async
async def test_off_after_a_restart_leaves_the_lamps_to_home_assistant(tmp_path):
    async with fake_home() as fake:
        async with running_panel(fake, tmp_path) as home:
            await (await home.page()).send("mode", id="off")
            await soon(home.panel._planner.all_off)
            await soon(lambda: b'"off_reached": 0' not in (tmp_path / "state.json").read_bytes())
        fake.lamps[0].level = 99  # switched on in Home Assistant meanwhile
        async with running_panel(fake, tmp_path):
            await asyncio.sleep(1.5)
        assert fake.lamps[0].level == 99


@run_async
async def test_off_that_had_to_wait_isnt_forgotten_over_a_restart(tmp_path):
    async with fake_home() as fake:
        async with running_panel(fake, tmp_path) as home:
            page = await home.page()
            await page.send("mode", id="solid")
            await soon(lambda: lit(fake))
            fake.set_update(fake.lamps[0].ieee, 50)  # the modes pause
            await soon(lambda: page.state["status"] == "update")
            await page.send("mode", id="off")
            await soon(lambda: page.state["mode"] == "off")
        fake.set_update(fake.lamps[0].ieee, None)
        async with running_panel(fake, tmp_path):
            await soon(lambda: not any(lamp.level for lamp in fake.lamps))


@pytest.mark.parametrize("content", [
    b"", b'{"mode": "rain', b"[]", b"\xff\xfe\x00", b'{"mode": "nope"}', b'{"mode": ["rainbow"]}',
    b'{"mode": "rainbow", "settings": {"rainbow": {"brightness": "x", "step": 2, "colour": "#3CFF14"}}}',
    b'{"settings": 5}',
])
@run_async
async def test_a_damaged_state_file_gives_defaults(tmp_path, content):
    (tmp_path / "state.json").write_bytes(content)
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: lit(fake))
        await soon(lambda: b'"mode": "solid"' in (tmp_path / "state.json").read_bytes())


@run_async
async def test_home_assistant_restart_resumes_the_mode_and_blames_no_lamp(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="rainbow")
        await soon(lambda: lit(fake))
        fake.answer_delay = 1.0  # many commands are waiting when the connection breaks
        await asyncio.sleep(0.5)
        fake.down = True
        await fake.drop_connections()
        await soon(lambda: page.state["status"] == "starting")
        fake.answer_delay = 0.005
        for lamp in fake.lamps:
            lamp.level, lamp.xy = 0, (0, 0)
        fake.down = False
        await soon(lambda: page.state["status"] == "ok")
        await soon(lambda: lit(fake) and all(lamp.xy != (0, 0) for lamp in fake.lamps), 4)


@run_async
async def test_zigbee_not_ready_means_starting_and_not_no_lamps(tmp_path):
    async with fake_home() as fake:
        fake.zha_ready = False
        async with running_panel(fake, tmp_path, ready=False) as home:
            page = await home.page()
            await page.send("mode", id="solid")
            await asyncio.sleep(0.4)
            assert {m["status"] for m in page.got if m["type"] == "state"} == {"starting"}
            fake.zha_ready = True
            await soon(lambda: page.state["status"] == "ok")
            await soon(lambda: lit(fake))


@run_async
async def test_no_lamps(tmp_path):
    async with fake_home(0) as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: (page.state["status"], page.state["mode"]) == ("no_lamps", "solid"))
        fake.add_lamp()  # the chosen mode applies as soon as a lamp appears
        await soon(lambda: page.state["status"] == "ok" and lit(fake))


@run_async
async def test_a_new_lamp_joins_without_a_restart(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: lit(fake))
        lamp = fake.add_lamp()
        await soon(lambda: page.state["total"] == 11 and lamp.level == ON)
        await soon(lambda: lamp.in_group == {10, 11})


@run_async
async def test_a_removed_lamp_leaves(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        fake.remove_lamp(fake.lamps[4].ieee)
        await soon(lambda: page.state["total"] == 9)


@run_async
async def test_modes_pause_while_a_lamp_is_updated(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="rainbow")
        await soon(lambda: lit(fake))
        fake.set_update(fake.lamps[2].ieee, 12)
        await soon(lambda: page.state["status"] == "update")
        count = len(fake.calls)
        await page.send("mode", id="putzlicht")
        await asyncio.sleep(1.2)
        assert len(fake.calls) == count
        fake.set_update(fake.lamps[2].ieee, None)
        await soon(lambda: lit(fake, 25, 254))


@run_async
async def test_quiet_lamps_stay_connected_during_an_update_and_follow_right_after_it(tmp_path):
    clock = Clock()
    async with fake_home(4) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        await page.send("mode", id="putzlicht")
        await soon(lambda: lit(fake, 25, 254))
        fake.set_update(fake.lamps[0].ieee, 12)
        await soon(lambda: page.state["status"] == "update")
        await asyncio.sleep(0.6)  # until the panel has noticed that they all answered
        clock.ahead += 500
        await asyncio.sleep(0.6)
        assert page.state["online"] == 4
        await page.send("mode", id="blinkenlights")
        since = len(fake.calls)
        fake.set_update(fake.lamps[0].ieee, None)
        await soon(lambda: colours_sent(fake, since) == {lamp.ieee for lamp in fake.lamps}, 4)


@run_async
async def test_lamps_are_still_there_after_home_assistant_was_away_for_long(tmp_path):
    clock = Clock()
    async with fake_home(4) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        await page.send("mode", id="putzlicht")
        await soon(lambda: lit(fake, 25, 254))
        fake.zha_ready = False
        await fake.drop_connections()
        await soon(lambda: page.state["status"] == "starting")
        clock.ahead += 900  # Home Assistant installs an update
        fake.zha_ready = True
        await soon(lambda: page.state["status"] == "ok")
        assert page.state["online"] == 4


@run_async
async def test_no_lamp_is_blamed_while_zha_doesnt_answer(tmp_path):
    clock = Clock()
    async with fake_home(4) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        await page.solve(home)
        await soon(lambda: page.state["online"] == 4)
        fake.ignores = "zha/devices"
        await asyncio.sleep(0.5)
        for _ in range(7):
            clock.ahead += 10
            await asyncio.sleep(0.1)
        assert page.state["online"] == 4 and not any(lamp["dropouts"] for lamp in page.admin["everyone"])


@run_async
async def test_modes_work_without_groups(tmp_path):
    async with fake_home() as fake:
        fake.groups_work = False
        async with running_panel(fake, tmp_path) as home:
            await (await home.page()).send("mode", id="putzlicht")
            await soon(lambda: lit(fake, 25, 254), 6)


@run_async
async def test_bad_messages_are_ignored(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        for text in ("nonsense", "[]", "5", '{"type": 5}', '{"type": "mode"}', '{"type": "mode", "id": "nope"}',
                     '{"type": "mode", "id": ["off"]}', '{"no": "type"}', '{"type": "session"}'):
            await page.socket.send_str(text)
        await page.socket.send_bytes(b"\x00\x01")
        await page.send("mode", id="solid")
        await soon(lambda: page.state["mode"] == "solid")


@run_async
async def test_a_huge_message_only_costs_that_page_its_connection(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.socket.send_str(json.dumps({"type": "mode", "id": "x" * 5000}))
        await soon(lambda: page.socket.closed)
        assert (await home.page()).state["status"] == "ok"


@run_async
async def test_pages_from_foreign_sites_are_refused(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        with pytest.raises(aiohttp.WSServerHandshakeError) as error:
            await home.http.ws_connect(home.url + "/ws", origin="http://evil.example")
        assert error.value.status == 403
        await home.page(origin=home.url)  # its own page is fine


@run_async
async def test_the_token_never_reaches_a_page(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: page.state["mode"] == "solid")
        async with home.http.get(home.url) as response:
            assert "pretend-token" not in json.dumps(page.got) + await response.text() + str(response.headers)


@run_async
async def test_only_files_of_the_page_are_served(tmp_path):
    async with fake_home() as fake, running_panel(fake, tmp_path) as home:
        for path in ("/../panel/app.py", "/%2e%2e/panel/app.py", "/..%2fpanel%2fapp.py", "/state.json"):
            async with home.http.get(aiohttp.client.URL(home.url + path, encoded=True)) as response:
                assert response.status in (403, 404)


@run_async
async def test_a_page_that_stops_reading_is_dropped():
    class StuckSocket:
        closed = 0

        async def close(self):
            self.closed += 1

    socket = StuckSocket()
    outbox = web.Outbox(socket)
    for number in range(1000):
        outbox.put({"type": "state", "number": number})
    await soon(lambda: socket.closed)
    await asyncio.sleep(0)
    assert socket.closed == 1


def load(tmp_path, text, **environment):
    (tmp_path / "options.json").write_text(text)
    return Options.load({"PANEL_DATA": str(tmp_path), "SUPERVISOR_TOKEN": "t", **environment})


def test_options_from_home_assistant(tmp_path):
    options = load(tmp_path, '{"checkout_popup": "often", "lan_access": true, "kiosk_app": "abc_kiosk", "rs485_adapter": "usb-FTDI"}')
    assert (options.checkout_popup, options.lan_access, options.kiosk_app, options.token) == ("often", True, "abc_kiosk", "t")
    assert options.rs485_adapter == "usb-FTDI" and options.serial_names == Path("/dev/serial/by-id")
    assert load(tmp_path, "{}", PANEL_SERIAL_NAMES="/nowhere").serial_names == Path("/nowhere")


@pytest.mark.parametrize("text, popup", [
    ('{"checkout_popup": false}', "off"),  # YAML reads a bare off as false
    ('{"checkout_popup": "sometimes"}', "normal"), ("{}", "normal"), ("broken", "normal")])
def test_odd_options(tmp_path, text, popup):
    assert load(tmp_path, text).checkout_popup == popup


# --- ZHA and its lamps change while Home Assistant stays up

def colours_sent(fake, since):
    return {data["ieee"] for name, data in fake.calls[since:] if "ieee" in data and data["endpoint_id"] == 10}


@run_async
async def test_lamps_follow_again_right_after_zha_was_reloaded(tmp_path):
    async with fake_home(2) as fake, running_panel(fake, tmp_path, poll=10) as home:
        page = await home.page()
        await page.send("mode", id="blinkenlights")
        await soon(lambda: lit(fake))
        refused, fake.zha_ready = len(fake.calls), False  # the stick had a hiccup
        await soon(lambda: page.state["status"] == "starting")
        assert len(fake.calls) - refused < 6
        await asyncio.sleep(1.5)
        fake.zha_ready = True
        await page.send("mode", id="putzlicht")
        await soon(lambda: lit(fake, 25, 254), 4)
        await soon(lambda: page.state["status"] == "ok")


@run_async
async def test_a_deleted_lamp_leaves_at_once_and_the_others_go_on(tmp_path):
    async with fake_home(3) as fake, running_panel(fake, tmp_path, poll=10) as home:
        page = await home.page()
        await page.send("mode", id="blinkenlights")
        await soon(lambda: lit(fake))
        gone = fake.lamps[1]
        fake.remove_lamp(gone.ieee)
        await soon(lambda: page.state["total"] == 2, 4)  # sooner than the list is read anyway
        since = len(fake.calls)
        await soon(lambda: colours_sent(fake, since) == {lamp.ieee for lamp in fake.lamps})
        assert "starting" not in {message["status"] for message in page.got if message["type"] == "state"}


@run_async
async def test_a_deleted_group_is_made_again(tmp_path):
    clock = Clock()
    async with fake_home(4) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        await soon(lambda: len(fake.groups) == 2)
        fake.groups.clear()
        await page.send("mode", id="putzlicht")
        await soon(lambda: lit(fake, 25, 254))
        clock.ahead += 61
        await soon(lambda: sorted(group["name"] for group in fake.groups.values()) == ["TPRGBW colour", "TPRGBW white"])


@run_async
async def test_no_lamp_is_forgotten_if_the_connection_drops_during_a_slow_save(tmp_path):
    async with fake_home(4) as fake, running_panel(fake, tmp_path) as home:
        fake.answer_delay = 0.3
        page = await home.page()
        await page.send("mode", id="blinkenlights")
        await soon(lambda: lit(fake))
        save, slow, loop = home.panel._store.save, asyncio.Event(), asyncio.get_running_loop()

        def slow_save(data):
            loop.call_soon_threadsafe(slow.set)
            time.sleep(1)  # a busy SD card
            save(data)

        home.panel._store.save = slow_save
        await page.send("touch")
        home.panel._unsaved = True
        await slow.wait()
        await soon(lambda: any(lamp.pending for lamp in home.panel._planner._lamps))
        await fake.drop_connections()
        await asyncio.sleep(1.2)
        home.panel._store.save, since = save, len(fake.calls)
        await soon(lambda: colours_sent(fake, since) == {lamp.ieee for lamp in fake.lamps}, 4)


@run_async
async def test_the_list_of_lamps_is_read_as_often_as_planned(tmp_path):
    async with fake_home(1) as fake, running_panel(fake, tmp_path, poll=0.5) as home:
        reads, real = [], home.panel._read_devices

        async def read():
            reads.append(time.monotonic())
            await real()

        home.panel._read_devices = read
        await soon(lambda: len(reads) == 5)
        assert (reads[-1] - reads[0]) / 4 < 0.58


# --- what the log says about the lamps

def summaries(caplog):
    return [message for message in caplog.messages if " ran for " in message]


@run_async
async def test_the_log_sums_up_every_mode(tmp_path, caplog):
    caplog.set_level("INFO", logger="panel")
    clock = Clock()
    async with fake_home(3) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: all(lamp.level == 203 for lamp in fake.lamps))
        assert not summaries(caplog)
        await page.send("mode", id="rainbow")
        await soon(lambda: summaries(caplog))
        assert re.fullmatch(r"ONE COLOUR ran for \d+ s: \d+ commands, 0 failed, answered in 0\.\d\d s on average, 0\.\d\d s at most",
                            summaries(caplog)[0])
        await soon(lambda: len({lamp.xy for lamp in fake.lamps}) == 3)
        clock.ahead += 601  # a mode that keeps running is summed up every ten minutes
        await soon(lambda: len(summaries(caplog)) == 2)
        assert summaries(caplog)[1].startswith("RAINBOW ran for 60")


@run_async
async def test_the_log_counts_failures_and_is_quiet_without_commands(tmp_path, caplog):
    caplog.set_level("INFO", logger="panel")
    clock = Clock()
    async with fake_home(2) as fake, running_panel(fake, tmp_path, clock=clock) as home:
        fake.failure_delay, fake.lamps[0].powered = 0.01, False
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: fake.lamps[1].level == 203 and any("failed" in m for m in caplog.messages))
        await page.send("mode", id="off")
        await soon(lambda: summaries(caplog))
        assert int(re.search(r"(\d+) failed", summaries(caplog)[0])[1]) > 0
        await soon(lambda: fake.lamps[1].level == 0)
        fake.lamps[0].available = False
        await soon(lambda: page.state["online"] == 1)
        clock.ahead += 601
        await soon(lambda: len(summaries(caplog)) == 2)
        clock.ahead += 601  # OFF has nothing left to say
        await asyncio.sleep(0.2)
        assert len(summaries(caplog)) == 2


@run_async
async def test_the_log_tells_when_lamps_come_and_go(tmp_path, caplog):
    caplog.set_level("INFO", logger="panel.app")
    async with fake_home(3) as fake:
        fake.lamps[2].available = False
        async with running_panel(fake, tmp_path):
            await soon(lambda: "2 of 3 lamps connected, new: Lamp 1, Lamp 2" in caplog.messages)
            fake.lamps[0].available = False
            await soon(lambda: "1 of 3 lamps connected, lost: Lamp 1" in caplog.messages)
            fake.lamps[0].available = True
            await soon(lambda: "2 of 3 lamps connected, new: Lamp 1" in caplog.messages)
            fake.set_update(fake.lamps[1].ieee, 10)
            await soon(lambda: "a Zigbee device is being updated, the modes pause" in caplog.messages)
            fake.set_update(fake.lamps[1].ieee, None)
            await soon(lambda: "the update is over" in caplog.messages)
            assert caplog.messages.count("ways from the stick: Lamp 1 direct, Lamp 2 direct") == 1  # not each time one comes back
            assert len(caplog.messages) == 6
