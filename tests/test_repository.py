"""What Home Assistant's app store shows, and what GitHub publishes."""

import re
import struct
from pathlib import Path

ROOT = Path(__file__).parent.parent
APP = ROOT / "tprgbw_panel"
CONFIG = (APP / "config.yaml").read_text()
WORKFLOW = (ROOT / ".github/workflows/build.yaml").read_text()


def value(key, text=CONFIG):
    return re.search(rf'^ *{key}: "?([^"\n]+)', text, re.M)[1]


def test_the_newest_version_is_on_top_of_the_changelog():
    version = re.search(r'^version: "(.+)"$', CONFIG, re.M)[1]  # the workflow reads it like this, too
    assert re.search(r"^## (.+)$", (APP / "CHANGELOG.md").read_text(), re.M)[1] == version


def test_every_option_is_explained():
    options = re.findall(r"^  (\w+):", CONFIG.split("\nschema:\n")[1], re.M)
    texts = re.findall(r"^  (\w+):\n    name: .+\n    description: .+$", (APP / "translations/en.yaml").read_text(), re.M)
    assert texts == options


def test_the_icon_is_square():
    width, height = struct.unpack(">II", (APP / "icon.png").read_bytes()[16:24])
    assert (width, height) == (128, 128)


def test_github_builds_what_home_assistant_downloads():
    address = value("url", (ROOT / "repository.yaml").read_text())
    assert value("url") == address
    assert value("image") == address.replace("https://github.com", "ghcr.io")
    assert value("image").split("/")[-1] == value("IMAGE", WORKFLOW)
    assert sorted(re.findall(r"\w+", value("arch"))) == sorted(re.findall(r'"(\w+)"', re.search("ARCHITECTURES: (.+)", WORKFLOW)[1]))
