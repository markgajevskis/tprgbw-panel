import asyncio
import time
from contextlib import asynccontextmanager

import aiohttp
import pytest

from panel.ha import HaClient, HaError, host_info
from panel.planner import Command
from panel.zigbee import Groups, ensure_groups, service_call

from dev.fake_ha import TOKEN
from .helpers import connected, fake_home, run_async, soon


def test_single_commands_as_zha_service_calls():
    groups = Groups(colour=2, white=3)
    # x and y of blue, worked out by hand from Home Assistant's formula.
    assert service_call(Command("colour", "aa:bb", "#0000FF", 0.5), groups) == ("issue_zigbee_cluster_command", {
        "ieee": "aa:bb", "endpoint_id": 10, "cluster_id": 0x0300, "cluster_type": "in", "command": 7,
        "command_type": "server", "params": {"color_x": 8880, "color_y": 2613, "transition_time": 5}})
    assert service_call(Command("level", "aa:bb", 0, 0.5), groups) == ("issue_zigbee_cluster_command", {
        "ieee": "aa:bb", "endpoint_id": 10, "cluster_id": 0x0008, "cluster_type": "in", "command": 4,
        "command_type": "server", "params": {"level": 0, "transition_time": 5}})
    assert service_call(Command("white", "aa:bb", 254, 0.5), groups)[1]["endpoint_id"] == 11


def test_group_commands_as_zha_service_calls():
    groups = Groups(colour=2, white=3)
    assert service_call(Command("level", None, 203, 0.5), groups) == ("issue_zigbee_group_command", {
        "group": 2, "cluster_id": 0x0008, "cluster_type": "in", "command": 4, "args": [203, 5]})
    assert service_call(Command("white", None, 0, 1.0), groups) == ("issue_zigbee_group_command", {
        "group": 3, "cluster_id": 0x0008, "cluster_type": "in", "command": 4, "args": [0, 10]})
    assert service_call(Command("colour", None, "#0000FF", 0.1), groups) == ("issue_zigbee_group_command", {
        "group": 2, "cluster_id": 0x0300, "cluster_type": "in", "command": 7, "args": [8880, 2613, 1]})


@pytest.mark.parametrize("channel, value, seconds, tenths", [
    ("colour", "#FF0000", 1.0, 8), ("colour", "#FF0000", 1.1, 9), ("colour", "#FF0000", 3.0, 28),
    ("colour", "#FF0000", 0.5, 5), ("colour", "#FF0000", 0.1, 1), ("level", 0, 1.0, 10)])
def test_a_fade_ends_before_the_next_colour_comes(channel, value, seconds, tenths):
    params = service_call(Command(channel, "aa:bb", value, seconds), Groups(2, 3))[1]["params"]
    assert params["transition_time"] == tenths


@run_async
async def test_client_follows_states():
    async with fake_home() as fake, connected(fake) as ha:
        assert ha.states["update.lamp_1_firmware"]["attributes"]["in_progress"] is False
        fake.set_update(fake.lamps[0].ieee, 30)
        await soon(lambda: ha.states["update.lamp_1_firmware"]["attributes"]["in_progress"])
        gone = fake.lamps[1].ieee
        fake.remove_lamp(gone)
        await soon(lambda: "update.lamp_2_firmware" not in ha.states)


@run_async
async def test_client_reports_errors():
    async with fake_home() as fake, connected(fake) as ha:
        with pytest.raises(HaError) as error:
            await ha.command("zha/nonsense")
        assert error.value.code == "unknown_command"


@run_async
async def test_commands_reach_the_lamps():
    async with fake_home() as fake, connected(fake) as ha:
        groups = await ensure_groups(ha, [lamp.ieee for lamp in fake.lamps])
        for command in (Command("level", None, 203, 0.5), Command("colour", fake.lamps[3].ieee, "#0000FF", 1.0)):
            await ha.call_service("zha", *service_call(command, groups))
        assert [lamp.level for lamp in fake.lamps] == [203] * 10
        assert fake.lamps[3].xy == (8880, 2613)
        assert fake.lamps[4].xy != fake.lamps[3].xy


@run_async
async def test_lamp_without_power_is_an_error():
    async with fake_home() as fake, connected(fake) as ha:
        fake.lamps[0].powered = False
        with pytest.raises(HaError):
            await ha.call_service("zha", *service_call(Command("level", fake.lamps[0].ieee, 9, 0), Groups(None, None)))


@run_async
async def test_mesh_scan_is_not_waited_for():
    async with fake_home() as fake, connected(fake) as ha:
        await ha.fire("zha/topology/update")  # Home Assistant never answers this one
        await soon(lambda: fake.scans == 1)
        assert len(await ha.command("zha/devices")) == 11  # ten lamps and the stick


@run_async
async def test_client_reconnects_and_loads_the_states_again():
    async with fake_home() as fake, connected(fake) as ha:
        fake.down = True
        await fake.drop_connections()
        await soon(lambda: not ha.connected)
        fake.set_update(fake.lamps[0].ieee, 55)
        fake.down = False
        await soon(lambda: ha.connected)
        assert ha.states["update.lamp_1_firmware"]["attributes"]["update_percentage"] == 55


@run_async
async def test_a_lost_connection_fails_waiting_commands_at_once():
    async with fake_home() as fake, connected(fake) as ha:
        fake.failure_delay = 30
        fake.lamps[0].powered = False
        call = service_call(Command("level", fake.lamps[0].ieee, 9, 0), Groups(None, None))
        waiting = asyncio.create_task(ha.call_service("zha", *call, timeout=60))
        await soon(lambda: fake.calls)
        start = time.monotonic()
        await fake.drop_connections()
        with pytest.raises(HaError) as error:
            await waiting
        assert error.value.code == "disconnected" and time.monotonic() - start < 1


@pytest.mark.parametrize("moment", ["auth", "get_states"])
@run_async
async def test_a_connection_that_closes_while_it_is_made_is_tried_again_at_once(moment):
    async with fake_home() as fake, aiohttp.ClientSession() as session:
        fake.hangs_up_at = moment
        ha = HaClient([session], fake.websocket_url, TOKEN, reconnect=0.05)
        task = asyncio.create_task(ha.run())
        await asyncio.sleep(0.3)
        assert not ha.connected and not task.done()
        fake.hangs_up_at = None
        await soon(lambda: ha.connected, 2)
        task.cancel()


@run_async
async def test_an_unanswered_command_times_out():
    async with fake_home() as fake, connected(fake) as ha:
        with pytest.raises(HaError) as error:
            await ha.command("zha/topology/update", timeout=0.1)
        assert error.value.code == "timeout"


@run_async
async def test_wrong_token_never_connects():
    async with fake_home() as fake, aiohttp.ClientSession() as session:
        ha = HaClient([session], fake.websocket_url, "wrong", reconnect=0.05)
        task = asyncio.create_task(ha.run())
        await asyncio.sleep(0.3)
        assert not ha.connected and not task.done()  # keeps trying
        task.cancel()


@run_async
async def test_groups_are_created_once_and_filled():
    async with fake_home() as fake, connected(fake) as ha:
        ieees = [lamp.ieee for lamp in fake.lamps]
        first = await ensure_groups(ha, ieees[:9])
        assert await ensure_groups(ha, ieees) == first
        assert all(lamp.in_group == {10, 11} for lamp in fake.lamps)
        assert sorted(g["name"] for g in fake.groups.values()) == ["TPRGBW colour", "TPRGBW white"]
        assert all(len(g["name"]) <= 16 for g in fake.groups.values())


@run_async
async def test_a_lamp_that_was_reset_joins_the_groups_again():
    async with fake_home() as fake, connected(fake) as ha:
        ieees = [lamp.ieee for lamp in fake.lamps]
        await ensure_groups(ha, ieees)
        fake.lamps[5].in_group.clear()  # the lamp forgot, Home Assistant didn't notice
        await ensure_groups(ha, ieees, again=[ieees[5]])
        assert fake.lamps[5].in_group == {10, 11}


@run_async
async def test_host_info():
    async with fake_home() as fake, aiohttp.ClientSession() as session:
        assert await host_info(session, fake.url, TOKEN) == ("192.0.2.10", "homeassistant.local")
        assert await host_info(session, "http://127.0.0.1:9", TOKEN) == (None, None)


# --- through the app's own socket

@asynccontextmanager
async def with_socket(fake, path, token):
    async with (aiohttp.ClientSession(connector=aiohttp.UnixConnector(path)) as own, aiohttp.ClientSession() as network):
        ha = HaClient([own, network], fake.websocket_url, token, reconnect=0.05)
        task = asyncio.create_task(ha.run())
        try:
            yield ha, own, network
        finally:
            task.cancel()


@run_async
async def test_the_client_uses_the_socket_of_the_app_and_needs_no_token_there(own_socket):
    async with fake_home(2) as fake:
        await fake.listen_at(own_socket)
        async with with_socket(fake, own_socket, token="") as (ha, own, _):
            await soon(lambda: ha.connected)
            assert ha.session is own and (await host_info(ha.session, fake.url, ""))[1] == "homeassistant.local"
            fake.down = True  # Home Assistant restarts, and the Supervisor says so. That's no reason to leave the socket
            await fake.drop_connections()
            await soon(lambda: not ha.connected)
            for _ in range(30):
                await asyncio.sleep(0.01)
                assert ha.session is own
            fake.down = False
            await soon(lambda: ha.connected)
            assert ha.session is own


@run_async
async def test_the_client_goes_over_the_network_if_nobody_listens_on_the_socket(own_socket):
    async with fake_home(2) as fake, with_socket(fake, own_socket, TOKEN) as (ha, _, network):
        await soon(lambda: ha.connected)
        assert ha.session is network


@run_async
async def test_the_client_finds_back_when_the_supervisor_has_restarted(own_socket):
    async with fake_home(2) as fake:
        site = await fake.listen_at(own_socket)
        async with with_socket(fake, own_socket, token="") as (ha, own, _):
            await soon(lambda: ha.connected)
            await site.stop()
            await fake.drop_connections()
            await soon(lambda: not ha.connected)
            await asyncio.sleep(0.3)
            await fake.listen_at(own_socket)
            await soon(lambda: ha.connected)
            assert ha.session is own  # over the network it has no valid token
