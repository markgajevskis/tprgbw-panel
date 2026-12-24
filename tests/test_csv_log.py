"""Files that grow by a line whenever something happens."""

from panel.csv_log import CsvLog


def test_a_full_file_makes_room_for_a_new_one(tmp_path):
    log = CsvLog(tmp_path / "events.csv", "head", limit=100)
    for n in range(40):
        log.add([f"line {n:03}"])
    old, new = tmp_path / "events-old.csv", tmp_path / "events.csv"
    assert sorted(tmp_path.iterdir()) == [old, new]
    assert all(path.stat().st_size < 120 and path.read_text().startswith("head\n") for path in (old, new))
    lines = [line for line in log.tail(10_000) if line != "head"]
    assert lines == [f"line {n:03}" for n in range(40 - len(lines), 40)] and len(lines) >= 100 // 9


def test_the_end_of_a_file_starts_with_a_whole_line(tmp_path):
    log = CsvLog(tmp_path / "events.csv", "head")
    log.add([f"line {n:03}" for n in range(40)])
    assert log.tail(30) == ["line 037", "line 038", "line 039"]
    assert log.tail(27) == ["line 037", "line 038", "line 039"]
    assert log.tail(10_000)[:2] == ["head", "line 000"]
