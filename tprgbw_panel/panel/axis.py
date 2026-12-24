"""The time axis of a graph."""

import time

HOUR, DAY = 3600, 86_400


def time_axis(width: int, count: int, clock: float) -> tuple[int, list[str], list[list]]:
    """For `count` columns of `width` seconds, the last of which is now: the number of the first one, a name for
    each of them, and which ones get a mark and what it says. All in the time zone of the Pi."""
    first, span = int(clock // width) - count + 1, width * count
    times = [time.localtime((first + i) * width) for i in range(count)]
    if span <= HOUR:
        name, mark, every = "%H:%M:%S", "%H:%M", lambda t: t.tm_sec == 0 and t.tm_min % 10 == 0
    elif span <= DAY:
        name, mark, every = "%a %H:%M", "%H:%M", lambda t: t.tm_min == 0 and t.tm_hour % 3 == 0
    else:
        name, mark, every = "%a %H:%M", "%a %-d", lambda t: t.tm_min == 0 and t.tm_hour == 0
    return (first, [time.strftime(name, t) for t in times],
            [[i, time.strftime(mark, t)] for i, t in enumerate(times) if every(t)])
