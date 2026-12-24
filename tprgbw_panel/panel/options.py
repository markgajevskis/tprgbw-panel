"""The app's options from Home Assistant, and the addresses it works with."""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

POPUP_RATES = ("off", "rare", "normal", "often")


@dataclass(frozen=True)
class Options:
    checkout_popup: str = "normal"
    lan_access: bool = False
    restart_kiosk: bool = True
    kiosk_app: str = ""
    rs485_adapter: str = ""  # empty = find it
    data_dir: Path = Path("/data")
    logs: Path = Path("/config")                    # the folder of the app that its owner can open
    serial_names: Path = Path("/dev/serial/by-id")  # a link for every USB serial device
    port: int = 8099
    sidebar_port: int = 8098
    ha_url: str = "ws://supervisor/core/websocket"
    supervisor_url: str = "http://supervisor"
    supervisor_socket: str = ""  # only for this app, empty = older Supervisors don't have it
    token: str = ""

    @classmethod
    def load(cls, environment: Mapping[str, str] = os.environ) -> "Options":
        data_dir = Path(environment.get("PANEL_DATA", "/data"))
        try:
            chosen = json.loads((data_dir / "options.json").read_text("utf-8"))
        except (OSError, ValueError):
            chosen = {}
        popup = chosen.get("checkout_popup")
        if popup is False:  # YAML reads a bare "off" as false
            popup = "off"
        return cls(
            checkout_popup=popup if popup in POPUP_RATES else "normal",
            lan_access=chosen.get("lan_access") is True,
            restart_kiosk=chosen.get("restart_kiosk") is not False,
            kiosk_app=str(chosen.get("kiosk_app") or ""),
            rs485_adapter=str(chosen.get("rs485_adapter") or ""),
            data_dir=data_dir,
            logs=Path(environment.get("PANEL_LOGS", cls.logs)),
            serial_names=Path(environment.get("PANEL_SERIAL_NAMES", cls.serial_names)),
            port=int(environment.get("PANEL_PORT", cls.port)),
            ha_url=environment.get("PANEL_HA_URL", cls.ha_url),
            supervisor_url=environment.get("PANEL_SUPERVISOR_URL", cls.supervisor_url),
            supervisor_socket=environment.get("SUPERVISOR_SOCKET", ""),
            token=environment.get("SUPERVISOR_TOKEN", ""),
        )
