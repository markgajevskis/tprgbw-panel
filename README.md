# <img src="tprgbw_panel/icon.png" height="32" alt=""> TPRGBW Panel

A touchscreen that lets everyone in the room change the light. Tap a mode, and all
[TPRGBW lamps](https://markgajevskis.github.io/tprgbw-firmware/) follow, over Zigbee or an RS485 cable.
The panel is an app for Home Assistant OS and runs on the Raspberry Pi behind the screen.

![Start screen with eight light modes](docs/start.png)

**Admin** leads to a captcha for people who can read resistors. Behind it are a page for every lamp, the
Zigbee mesh, the noise on all channels, and the settings.

<p>
  <img src="docs/captcha.png" width="49%" alt="Captcha: select all SMD resistors with 2.2 kΩ">
  <img src="docs/lamp.png" width="49%" alt="Link quality and temperature of a lamp over 24 hours">
  <img src="docs/mesh.png" width="49%" alt="How the Zigbee stick reaches ten lamps">
  <img src="docs/noise.png" width="49%" alt="Noise on the Zigbee channels over seven days">
</p>

Made for 40C3, but not an official congress project. So far, it has run on one Raspberry Pi 4 with ten lamps,
one of them also on a cable.

## Install

You need Home Assistant OS, already set up, with Home Assistant 2026.12 or newer. You also need TPRGBW lamps that
are [paired with ZHA](https://markgajevskis.github.io/tprgbw-firmware/pair.html), and a touchscreen. The panel was
made for a Raspberry Pi 4 with the original 7" display (800 × 480). On other screens it scales to fit.

### 1. The SD card

Shut down the Pi, put its SD card into a computer and open the first partition, `hassos-boot`.

- **Switch on the display.** The original 7" display stays white until you add this line at the end of
  `config.txt`:

  ```
  dtoverlay=vc4-kms-dsi-7inch
  ```

- **Lock the USB ports.** Otherwise somebody can plug in a keyboard and type their way out of the panel.
  Download this repository and copy the folder `pi/CONFIG` next to `config.txt`.
  [Its rule](pi/CONFIG/udev/90-tprgbw-panel.rules) makes the Pi ignore every USB keyboard and mouse.
  **Leave this out if your touchscreen has a USB cable for touch, it would stop working, too.**
  At the next start, Home Assistant OS takes over the folder, in place of any `CONFIG` folder before it, and
  deletes it from the card. To undo it, copy the folder again with an empty rule file.

Put the card back and start the Pi. The display now shows the command line of Home Assistant. If you have locked
the USB ports, a keyboard does nothing any more.

### 2. The panel

[![Add this repository to your Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmarkgajevskis%2Ftprgbw-panel)

Without the button: go to **Settings → Apps → Install app**, open **⋮ → Repositories** and add
`https://github.com/markgajevskis/tprgbw-panel`.

Then choose **TPRGBW Panel** in the app store, install it, switch on **Watchdog** and start it.
**Open Web UI** shows the panel in your browser.

### 3. The kiosk

[HAOS Kiosk Display](https://github.com/puterboy/HAOS-kiosk) puts the panel on the touchscreen. Add
`https://github.com/puterboy/HAOS-kiosk` the same way and install it, but don't start it yet. On its
**Configuration** tab, choose **⋮ → Edit in YAML**, change these lines and leave all others as they are:

```yaml
ha_url: http://127.0.0.1:8099
ha_username: panel         # the kiosk insists on a login, but doesn't need it here:
ha_password: panel         # never enter a real password
gestures: []               # replaces the whole list. Some gestures open a keyboard or Google
onscreen_keyboard: false
cursor_timeout: -1         # no mouse pointer
browser_refresh: 0         # no reload every ten minutes
```

Save, switch on **Watchdog** and start it. After a moment, the panel appears on the touchscreen. Tap a mode, and
the lamps follow. This was tested with version 1.3.2 of the kiosk.

### 4. Before visitors come

- **Keep the colours out of the history.** Otherwise every change ends up in Home Assistant's database.
  Add this to `configuration.yaml` and restart Home Assistant. If there is a `recorder:` block already,
  merge the two. This applies to all actions, not only to the panel's. What they change is still recorded.

  ```yaml
  recorder:
    exclude:
      event_types:
        - call_service
  ```

- **Restart the Pi once** and see whether the panel comes back by itself.
- **Cover the Pi**, so nobody can reach the SD card or pull a plug.
- **Choose a strong password** for Home Assistant. The admin area shows its address to anyone who solves
  the captcha.

## Next

- [Using the panel](tprgbw_panel/DOCS.md): options, lamps, admin area, RS485 cable and logs.
  Home Assistant shows the same page on the app's **Documentation** tab.
- [Working on it](DEVELOPMENT.md): it also runs without a Pi, with pretend lamps.

[Apache-2.0](LICENSE). Most of the artwork comes from the
[40C3 style guide](https://events.ccc.de/congress/2026/infos/styleguide/) (CC0). The fonts are
[Jersey 10](tprgbw_panel/www/fonts/Jersey-10-License.txt) (OFL) and
[Hack](tprgbw_panel/www/fonts/Hack-License.txt) (MIT and Bitstream Vera).
