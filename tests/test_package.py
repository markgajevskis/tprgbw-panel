"""The app package that goes onto the Pi."""

import re
import subprocess
from pathlib import Path

import pytest

from panel.options import POPUP_RATES, Options

ROOT = Path(__file__).parent.parent
APP = ROOT / "tprgbw_panel"
CONFIG = (APP / "config.yaml").read_text() if (APP / "config.yaml").exists() else ""


def value(key):
    return re.search(rf"^ *{key}: *(.+)$", CONFIG, re.M).group(1).strip('"')


def test_options_match_the_program():
    assert value("checkout_popup") == Options.checkout_popup == "normal"
    assert f"list({'|'.join(POPUP_RATES)})" in CONFIG
    assert value("lan_access") == "false" and Options.lan_access is False
    assert value("restart_kiosk") == "true" and Options.restart_kiosk is True
    assert int(value("ingress_port")) == Options.sidebar_port
    assert re.fullmatch(r"[0-9a-f]{8}_haoskiosk", value("kiosk_app"))
    assert value("rs485_adapter") == "str?" and Options.rs485_adapter == ""


def test_the_program_may_only_do_what_it_needs():
    assert value("homeassistant_api") == value("hassio_api") == value("host_network") == "true"
    assert value("uart") == "true"  # the only way to an RS485 adapter that is plugged in later
    for risky in ("privileged", "full_access", "docker_api", "devices", "auth_api"):
        assert risky not in CONFIG
    # Its only folder outside is its own public one, for the logs.
    assert re.search(r"^map:\n((?:[ -].*\n)+)", CONFIG, re.M)[1] == "  - type: app_config\n    path: /config\n    read_only: false\n"
    assert Options.logs == Path("/config")


def test_same_aiohttp_version_everywhere():
    pinned = "aiohttp==3.14.5"
    assert pinned in (APP / "Dockerfile").read_text()
    assert pinned in (ROOT / "requirements-dev.txt").read_text()


def test_licences_ship_with_the_fonts():
    assert "SIL OPEN FONT LICENSE" in (APP / "www/fonts/Jersey-10-License.txt").read_text().upper()
    assert "MIT" in (APP / "www/fonts/Hack-License.txt").read_text()


def test_the_page_loads_nothing_from_the_internet():
    for file in (*APP.glob("www/*.*"), *APP.glob("www/art/*.svg")):
        addresses = set(re.findall(r"https?://[^\s\"'<>)]+", file.read_text()))
        assert addresses <= {"http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink"}, file.name


def test_the_device_rule_is_one_valid_line():
    rule = ROOT / "pi/CONFIG/udev/90-tprgbw-panel.rules"
    lines = [line for line in rule.read_text().splitlines() if line and not line.startswith("#")]
    assert lines == ['ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_interface", '
                     'ATTR{bInterfaceClass}=="03", ATTR{authorized}="0"']
    result = subprocess.run(["udevadm", "verify", rule], capture_output=True, text=True)
    assert "Success: 1" in result.stdout + result.stderr


@pytest.mark.parametrize("script", ["tprgbw_panel/run.sh", "pi/deploy.sh"])
def test_scripts_have_valid_syntax(script):
    first_line = (ROOT / script).read_text().splitlines()[0]
    shell = "bash" if "bash" in first_line else "sh"
    assert subprocess.run([shell, "-n", ROOT / script]).returncode == 0
    assert (ROOT / script).stat().st_mode & 0o111
