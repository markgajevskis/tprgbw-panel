# Development

You need Linux and Python 3.14, but no Raspberry Pi. The simulator plays Home Assistant and the lamps:

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python dev/run.py --lamps 10
```

The panel is at http://127.0.0.1:8099 and the lamps are at http://127.0.0.1:8124, where you can also pull
their plugs. `--cable 10` adds a pretend RS485 cable with ten more lamps, which that page doesn't show.

`.venv/bin/pytest` runs the tests. They need Chromium, `jq` and systemd's `udevadm`. For another browser of that
family, set `CHROMIUM`, for example to `google-chrome`.

| Folder | Contents |
|---|---|
| `tprgbw_panel/panel` | The app: a small web server that talks to ZHA and to the cable |
| `tprgbw_panel/www` | The page: plain JavaScript modules, no build step |
| `dev` | The simulator, and the browser for the tests |
| `pi` | Installing over SSH, and the rule against USB keyboards |

## The kiosk's browser

HAOS Kiosk Display uses WebKitGTK 2.48. It treats touches differently from Chromium:

- A finger on a button creates no pointer events. The page listens to touches and to the mouse instead.
- A finger that rests for half a second arrives as the *right* mouse button after it has lifted.
- Scroll bars lie on top of the content.

## Trying a change on a Pi

`pi/deploy.sh` copies the app over SSH and lets Home Assistant build it. Install the app *Terminal & SSH* for that,
give it your public key and open its port. The result is a second app, `local_tprgbw_panel`. It uses the same ports
as the published one, so stop that one first.

## Publishing a version

1. Raise `version` in `tprgbw_panel/config.yaml` and describe the changes in `tprgbw_panel/CHANGELOG.md`.
2. Push to `main`. GitHub runs the tests, builds the image for aarch64 and amd64, and publishes it. It never
   replaces a version that exists already, so every change of the app needs a new one.

After the very first run, open **Packages** on GitHub. If an image isn't public, change that in its settings.
Otherwise nobody can install the app.
