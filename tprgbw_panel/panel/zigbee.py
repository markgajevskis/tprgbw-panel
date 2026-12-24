"""Turns planner commands into ZHA service calls, and keeps the two Zigbee groups filled."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from .colour import to_xy
from .ha import HaClient
from .planner import Command, fade_over_zigbee

COLOUR_ENDPOINT, WHITE_ENDPOINT = 10, 11
LEVEL_CLUSTER, COLOUR_CLUSTER = 0x0008, 0x0300
MOVE_TO_LEVEL_WITH_ON_OFF, MOVE_TO_COLOR = 4, 7


@dataclass(frozen=True)
class Groups:
    colour: int | None
    white: int | None


def service_call(command: Command, groups: Groups) -> tuple[str, dict]:
    """The ZHA service and its data. These services send exactly one Zigbee message."""
    fade = round(fade_over_zigbee(command) * 10)  # Zigbee counts in tenths of a second
    if command.channel == "colour":
        x, y = to_xy(command.value)
        cluster, number = COLOUR_CLUSTER, MOVE_TO_COLOR
        params = {"color_x": x, "color_y": y, "transition_time": fade}
    else:
        cluster, number = LEVEL_CLUSTER, MOVE_TO_LEVEL_WITH_ON_OFF
        params = {"level": command.value, "transition_time": fade}
    white = command.channel == "white"
    target = {"cluster_id": cluster, "cluster_type": "in", "command": number}
    if command.ieee is None:
        return "issue_zigbee_group_command", {
            "group": groups.white if white else groups.colour, **target, "args": list(params.values())}
    return "issue_zigbee_cluster_command", {
        "ieee": command.ieee, "endpoint_id": WHITE_ENDPOINT if white else COLOUR_ENDPOINT, **target,
        "command_type": "server", "params": params}


async def ensure_groups(ha: HaClient, ieees: Sequence[str], again: Collection[str] = ()) -> Groups:
    """Create the groups if needed and add the lamps that are missing.

    `again` names lamps to add even if Home Assistant believes they are members: a lamp that
    was reset has forgotten its groups. Zigbee allows 16 characters for a group name.
    """
    existing = {group["name"]: group for group in await ha.command("zha/groups")}
    ids = []
    for name, endpoint in (("TPRGBW colour", COLOUR_ENDPOINT), ("TPRGBW white", WHITE_ENDPOINT)):
        group = existing.get(name) or await ha.command("zha/group/add", group_name=name)
        members = {(m["device"]["ieee"], m["endpoint_id"]) for m in group["members"]}
        missing = [{"ieee": i, "endpoint_id": endpoint} for i in ieees if i in again or (i, endpoint) not in members]
        if missing:
            await ha.command("zha/group/members/add", timeout=60, group_id=group["group_id"], members=missing)
        ids.append(group["group_id"])
    return Groups(*ids)
