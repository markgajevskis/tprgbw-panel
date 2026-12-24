import asyncio

import pytest

from panel.kiosk import KioskWatch

from .helpers import Clock, fake_home, run_async, running_panel, soon


def test_restarts_a_missing_kiosk():
    watch = KioskWatch(0)
    watch.seen(200)
    assert not watch.due(259)
    assert watch.due(261)
    assert not watch.due(300) and not watch.due(560)  # at most every five minutes
    assert watch.due(562)
    watch.seen(600)
    assert not watch.due(650)


def test_gives_the_kiosk_time_to_start():
    assert not KioskWatch(0).due(179)
    assert KioskWatch(0).due(181)


def restarts(fake):
    return [(name, data) for name, data in fake.calls if name.startswith("hassio.")]


async def after(clock, seconds):
    clock.ahead += seconds
    await asyncio.sleep(0.15)


@pytest.mark.parametrize("known, call", [
    ({"app_restart", "addon_restart"}, ("hassio.app_restart", {"app": "abc_kiosk"})),
    ({"addon_restart"}, ("hassio.addon_restart", {"addon": "abc_kiosk"}))])
@run_async
async def test_the_panel_restarts_the_kiosk(tmp_path, known, call):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock, kiosk_app="abc_kiosk") as home:
        fake.services = known
        page = await home.page()  # tests connect from 127.0.0.1, like the kiosk
        for _ in range(8):
            await after(clock, 50)
            await page.send("ping")
        await asyncio.sleep(0.1)
        assert not restarts(fake)
        await page.socket.close()
        await after(clock, 61)
        await soon(lambda: call in restarts(fake))
        count = len(restarts(fake))
        await after(clock, 200)
        assert len(restarts(fake)) == count


@pytest.mark.parametrize("options", [{"kiosk_app": ""}, {"kiosk_app": "abc_kiosk", "restart_kiosk": False}])
@run_async
async def test_it_can_be_switched_off(tmp_path, options):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock, **options):
        await after(clock, 9999)
        await after(clock, 9999)
        assert not restarts(fake)


@pytest.mark.parametrize("services, tries", [({"app_restart", "addon_restart"}, 1), (set(), 2)])
@run_async
async def test_an_unknown_kiosk_does_not_disturb_the_panel(tmp_path, services, tries):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock, kiosk_app="not_installed") as home:
        fake.services = services
        await after(clock, 500)
        await soon(lambda: len(restarts(fake)) == tries)  # the old name is only for Home Assistants without the new one
        await after(clock, 100)
        assert len(restarts(fake)) == tries
        page = await home.page()
        await page.send("mode", id="solid")
        await soon(lambda: fake.lamps[0].level == 203)


@run_async
async def test_a_page_in_the_sidebar_is_not_the_kiosk(tmp_path):
    clock = Clock()
    async with fake_home(1) as fake, running_panel(fake, tmp_path, clock=clock, kiosk_app="abc_kiosk") as home:
        home.panel.kiosk_address = "127.0.0.2"  # so this test's own address is somebody else's
        page = await home.page()
        for _ in range(8):
            await after(clock, 50)
            await page.send("ping")
        await soon(lambda: restarts(fake))
