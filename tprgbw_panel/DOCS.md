# TPRGBW Panel

Tap a mode and all lamps follow. Hold it to change its settings. **Admin** leads to a captcha and then to
everything else. The captcha is a joke, not protection: nothing behind it can remove,
reset or update a lamp.

## Options

| Option | What it does |
|---|---|
| Checkout popup | How often a self-checkout asks whether you have controlled all lamps |
| Open to the network | Everyone on your network can use the panel at `http://homeassistant.local:8099`, without a login. For example on a tablet |
| Restart the kiosk | Restarts the kiosk app when the panel has been missing from the touchscreen for a minute. Switch this off if you don't use the kiosk, or before you stop it on purpose |
| Kiosk app | The ID of the kiosk app. The default is right for *HAOS Kiosk Display* |
| RS485 adapter | Leave this empty and the panel finds the adapter. To pick a certain one, enter its name from `/dev/serial/by-id`. A path like `/dev/ttyUSB0` only works together with ZHA, because after a restart that number can belong to the Zigbee stick |

## Lamps

- **Order:** Rainbow, Model Citizens and Blåhaj go by the names. Call the lamps Lamp 1, Lamp 2 and so on,
  in the order they hang.
- **New lamps** join by themselves once they are paired with ZHA. This can take two minutes.
- **Dead lamps** count as missing after about a minute. The others go on without them.
- **To replace one**, delete it in Home Assistant, pair the new one and give it the old name.
- **Firmware updates** over Zigbee pause the modes until they are done.
- **To use the lamps from Home Assistant**, choose OFF. Then the panel leaves them alone.

## Admin area

**Status** lists the lamps. Tap one to see its last hour, day or week. The link quality, from 0 to 255, tells
how well the stick has heard the lamp's last message. If another lamp has passed the message on, it only
covers the last hop. The supply voltage needs the cable, because Zigbee doesn't report it.

**Mesh** draws how the stick reaches each lamp, directly or through others. Tap a lamp to see everything it
hears. The ways change by themselves, that is normal. Home Assistant finds them by scanning the network:
every four hours, when you open this page, and after lamps have come or gone. Until then, a faint line is
a guess. A scan takes up to ten seconds per lamp and a minute for each missing one.
**Scan** is locked until it is through.

**Radio** shows the noise on all 16 Zigbee channels. The stick listens every quarter of an hour, and lamps on
Zigbee hold still for about six seconds meanwhile. The verdict goes by the average of 24 hours. If your
channel is loud, first use an extension cable to move the stick away from the Pi, USB 3 plugs and Wi-Fi
access points. Changing the channel in ZHA comes last: it can take an hour, and some lamps may not follow.

**Cable** is about RS485, see below.

**Modes** has the settings of every mode. **White** switches on the white LEDs along with the colours, which makes
them paler. PUTZLICHT has **RGB** instead, for more light. More isn't always brighter, because a lamp dims
everything when it would exceed its power limit. The lamp firmware reckons with a 12 V / 2 A supply, which leaves
room for about 10 % RGB beside full white. With 3 A over USB-C it is about 38 %. Below the modes, two switches
decide whether visitors can hold a mode to adjust it, and whether a cat calms down those who tap too fast.

**Manual** sets the colour, brightness and white of one lamp or of all.

## RS485 cable

With a cable, the lamps also follow when the radio is too noisy, or when Home Assistant or the Zigbee stick
has a problem. So far, six real lamps have run on one cable. Try two before you wire up all of them.

1. Give every lamp [its own address](https://markgajevskis.github.io/tprgbw-firmware/rs485.html) from 1 to 61.
   Take the number in its name, so 6 for Lamp 6. The panel then knows which lamp it is.
2. Connect A, B and ground of a USB to RS485 adapter with the first lamp, that one with the next, and so on
   in one line. On the lamp's connector J4, these are pin 3, pin 4 and pin 2. **Pin 1 carries 12 V and must
   never reach the adapter.** The resistors R32 to R34 belong only on the last lamp.
3. Plug the adapter into the Pi. After a few seconds, **Cable** lists the lamps.

**Auto** takes the way that reaches more lamps, and the cable if both reach the same number. Stay on Auto if only
some lamps have a cable. With **Cable**, the others stand still.

| The panel says | Try this |
|---|---|
| No RS485 adapter found | Another USB port or cable, or the option *RS485 adapter* |
| No lamp answers | Swap A and B, check the ground wire and the addresses |
| Can't read the answers from address N | Push that lamp's plug in again. If that doesn't help, unplug the lamp: if it still shows up, another lamp has the same address |
| N % lost | Check that lamp's plug and cable. Only the last lamp should carry R32 to R34 |
| Only noise on the cable | Check A, B and the ground wire, then try another adapter |

## A lamp goes dark

- **For two seconds:** its supply left the range from 10.8 to 13.2 V for a moment. Mostly it sags under load. Use a
  stronger power supply or shorter wires, or less brightness. With an RS485 cable, **Cable** shows the lowest
  voltage as *min*.
- **Until it is switched off and on again:** that happened twice within ten seconds. Choose OFF, wait until all lamps
  are dark and pick a mode again. Then look after the power supply.

## Logs and files

The app's **Log** tab names lamps that come and go, and counts the commands that failed.

The app's folder under `/app_configs` holds the history. *Terminal & SSH* and *Samba share* can open it, and you
can delete the files at any time. With ten lamps, the first two grow by about 230 KB per day. Together with their
older halves, `lamps-old.csv` and `events-old.csv`, they stop at 12 MB.

- `lamps.csv`: connection, link quality, temperature and supply of every lamp, every five minutes
- `events.csv`: lost and back, restarts, updates, low supply, and every new way through the mesh
- `noise.csv`: all noise scans, 7 KB per day

Over SSH, Home Assistant's own commands work for the panel, too:

```sh
ha apps logs aa2aa4ed_tprgbw_panel -f     # follow the log
ha apps info aa2aa4ed_tprgbw_panel        # version, state and options
ha apps restart aa2aa4ed_tprgbw_panel
```

## What the app may do

| Permission | What for |
|---|---|
| Home Assistant | Finds the lamps in ZHA, sends them colours and restarts the kiosk |
| Supervisor | Tells the IP address and the name that the admin area shows |
| The Pi's network | The kiosk opens the panel at `127.0.0.1`. Nobody else gets in, unless you switch on *Open to the network* |
| Serial ports | The RS485 adapter. The panel never opens the port of the Zigbee stick |

It doesn't connect to the internet.
