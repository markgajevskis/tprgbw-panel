import tempfile
from pathlib import Path

import pytest

from dev.browser import Chromium
from panel import cable, port, way


@pytest.fixture
def quick_cable(monkeypatch):
    """The cable behaves the same, but without long waits."""
    monkeypatch.setattr(port, "PATIENCE", 0.012)
    for name, value in {"CHECK_EVERY": 0.2, "RETRY_AFTER": 0.05, "MEASURE_EVERY": 0.5, "TIME_EVERY": 0.6, "SEARCH_EVERY": 0.02,
                          "LOOK_EVERY": 0.05, "RECENT": 25}.items():
        monkeypatch.setattr(cable, name, value)


@pytest.fixture
def quick_way(monkeypatch):
    """The panel changes the way to the lamps sooner."""
    for name, seconds in {"PATIENCE": 0.4, "LATE": 1.0, "REST": 0.1}.items():
        monkeypatch.setattr(way, name, seconds)


@pytest.fixture(scope="session")
def chromium():
    """Every test process opens one browser, once it needs it."""
    browser = Chromium()
    yield browser
    browser.close()


@pytest.fixture
def leaps(monkeypatch):
    """A test can let hours go by at once without its lamps looking lost."""
    monkeypatch.setattr("panel.lamps.ONLINE_FOR", float("inf"))


@pytest.fixture
def no_network_scans(monkeypatch):
    """The panel doesn't look up the ways to the lamps by itself. The noise would have to wait for that."""
    monkeypatch.setattr("panel.app.SCAN_AFTER", float("inf"))


@pytest.fixture
def own_socket():
    """Where the Supervisor listens for this app alone. The path of a socket has to be short."""
    with tempfile.TemporaryDirectory(prefix="tprgbw-") as folder:
        yield str(Path(folder) / "supervisor.sock")
