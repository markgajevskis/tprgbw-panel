"""The file that keeps every noise scan."""

import time

import pytest

from panel.noise_log import NoiseLog

HEADER = "time,unix_time,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26"
VALUES = list(range(10, 26))


@pytest.fixture
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "noise.csv"


def test_every_scan_is_one_line_that_a_spreadsheet_understands(path, berlin):
    NoiseLog(path).add((1798062215, VALUES))
    assert path.read_text().splitlines() == [HEADER, "2026-12-23 22:43:35,1798062215," + ",".join(map(str, VALUES))]


def test_it_goes_on_after_a_restart(path):
    NoiseLog(path).add((1000, VALUES))
    NoiseLog(path).add((2000, VALUES[::-1]))
    assert NoiseLog(path).load() == [(1000, VALUES), (2000, VALUES[::-1])]
    assert path.read_text().count(HEADER) == 1


@pytest.mark.parametrize("rest", ["2026-12-23 21:5", "2026-12-23 21:58:35,1798063115,10,1", "\0\0\0\0\0\0"])
def test_a_power_cut_costs_only_the_line_that_was_being_written(path, rest):
    log = NoiseLog(path)
    log.add((1000, VALUES))
    with path.open("a") as file:
        file.write(rest)
    again = NoiseLog(path)
    assert again.load() == [(1000, VALUES)]
    again.add((3000, VALUES))
    assert NoiseLog(path).load() == [(1000, VALUES), (3000, VALUES)]


def test_only_the_end_of_a_long_file_is_read(path):
    line = ",".join(map(str, VALUES))
    path.write_text(HEADER + "\n" + "".join(f"2026-12-23 21:43:35,{1_700_000_000 + 900 * n},{line}\n" for n in range(100_000)))
    scans = NoiseLog(path).load()  # almost three years
    assert 7 * 96 < len(scans) < 10_000
    assert scans[-1] == (1_700_000_000 + 900 * 99_999, VALUES)


def test_a_folder_that_isnt_there_doesnt_stop_the_panel(tmp_path, caplog):
    log = NoiseLog(tmp_path / "missing" / "noise.csv")
    assert log.load() == []
    log.add((1000, VALUES))
    assert "noise.csv" in caplog.text
