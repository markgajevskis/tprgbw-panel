"""Try the panel without a Raspberry Pi: `.venv/bin/python dev/run.py --lamps 10`"""

import argparse
import asyncio
import logging
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tprgbw_panel")]

from dev.fake_cable import FakeCable  # noqa: E402
from dev.fake_ha import TOKEN, FakeHa  # noqa: E402
from panel.__main__ import serve  # noqa: E402
from panel.options import POPUP_RATES, Options  # noqa: E402


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lamps", type=int, default=10)
    parser.add_argument("--cable", type=int, default=0, metavar="LAMPS",
                        help="also plug in a pretend RS485 cable with this many lamps")
    parser.add_argument("--port", type=int, default=8099, help="the panel (default: 8099)")
    parser.add_argument("--lamp-port", type=int, default=8124, help="the pretend lamps (default: 8124)")
    parser.add_argument("--popup", choices=POPUP_RATES, default="often", help="how often the checkout gag appears")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    fake = FakeHa(arguments.lamps)
    await fake.start(arguments.lamp_port)
    print(f"Panel:         http://127.0.0.1:{arguments.port}\nPretend lamps: {fake.url}\nStop with Ctrl+C", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        cable = FakeCable(Path(folder) / "ports", arguments.cable)
        if arguments.cable:
            cable.plug_in()
        fake.stick = cable.stick_path
        # `serial_names` keeps the panel away from this computer's own serial ports.
        await serve(Options(checkout_popup=arguments.popup, port=arguments.port, data_dir=Path(folder),
                            logs=Path(folder), ha_url=fake.websocket_url, supervisor_url=fake.url,
                            token=TOKEN, serial_names=cable.names))


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        asyncio.run(main())
