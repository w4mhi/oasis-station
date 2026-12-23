# OASIS — Off-grid Amateur Station Integrated Suite

OASIS turns a Raspberry Pi into the information centre of an amateur radio
station that keeps working when the internet does not. Winlink mail, APRS,
aircraft, weather alerts, satellites, your radios and a net logger, all on one
screen, opened from any browser on the station's network. No cloud, no
account, no internet needed once it is installed.

It is built for emergency communications: an EOC, a field deployment, a drill,
a shack on battery.

> **Beta.** OASIS works and is used on real stations, but some parts have not
> yet been tried on the air. See [Status](#status) before you rely on it.

![The OASIS dashboard, MONITOR open: an SDR on the FM broadcast band](docs/images/monitor.jpg)

## What it does

- **Winlink** through Pat: over the internet, over a radio (packet, through a
  DRAWS, a DRA-Pi, a DigiRig, a Bluetooth TNC or an IC-705), and as an RMS
  gateway. Requests to Winlink's catalogue (weather, propagation, satellite
  elements) by mail.
- **APRS** through GrayWolf, with an SDR feed, a list of every station heard,
  tracking of team members, alerts placed on the map and sent over the air.
- **ADS-B**: the aircraft overhead, their tracks and profiles.
- **NOAA Weather Radio** (US): the alerts for your counties, decoded and read
  aloud.
- **Satellites**: pass predictions, a horizon from terrain, listening and
  recording a pass with Doppler correction, packet and SSTV decoding, Meteor
  LRPT pictures.
- **MONITOR**: an SDR receiver that shows which channels are busy now, or were
  in the last minutes, and who spoke last.
- **RADIO**: your transceivers under CAT (IC-705, IC-7000, FT-857D and more
  through Hamlib).
- **Maps** that work offline, from your own map files.
- **Net logger** with FCC lookup (US), ADIF and ICS-309 export, plus ICS-205,
  213, 214 and 309 forms that can be sent over Winlink.
- **BENCH**: test an SDR or an antenna, calibrate a dongle, check packet audio.
- **Safety**: temperature, disk and battery protection that shuts the station
  down cleanly before the power dies.
- **Tools**, a handbook and a library you can use with no internet at all.

Announcements are spoken by a voice on the station (English, and Romanian).
The interface is in English and Romanian.

![The satellites console: passes, ground tracks and the station's sky](docs/images/satellites.jpg)

## What you need

- **A Raspberry Pi 4 or 5** (2 GB or more) with **64-bit Raspberry Pi OS
  Trixie, desktop**. A Pi 400 works. An x86 PC with Debian 13 or Ubuntu 24.04
  works too. 32-bit systems are not supported.
- A screen is optional: any phone, tablet or laptop on the same network opens
  the station in a browser. A small touch screen on the Pi can show a kiosk
  view.

Hardware OASIS knows about, each added from Setup when you have it:

| Kind | Supported |
| --- | --- |
| SDR receivers | RTL-SDR, ADALM-Pluto |
| Sound cards and TNCs | NW Digital Radio DRAWS, MastersComm DRA-Pi, DigiRig, Mobilinkd, Kenwood TH-D75 (Bluetooth) |
| Radios under CAT | Icom IC-705, IC-7000; Yaesu FT-857D (tried); Yaesu FT-817D, Kenwood TM-V71A (listed, not yet tried) |
| Radios without CAT | any radio with audio and PTT through a DigiRig |
| GPS | USB receivers, the DRAWS GPS, Waveshare L76X |
| Power and cooling | Victron battery monitor, PWM fans, RGB Cooling HAT, 52Pi EP-0152 |

## Install

You do not need to know Linux. You will type a few commands once; everything
after that is done in the browser.

### From a USB stick (no internet needed)

Someone with internet builds the stick once (see
[Building a stick](#building-a-stick)). Then, on the Pi:

1. Plug in the stick and open a terminal.
2. Type, replacing `STICK` with your stick's name:

   ```
   bash /media/$USER/STICK/oasis-station/install.sh --clean
   ```

3. Enter your password when asked. The installer copies OASIS to
   `~/oasis-station` and shows each step as it goes.
4. When it finishes, open a browser on any device on the same network and go
   to `http://<the Pi's address>:8083`.

### From GitHub (the Pi needs internet)

```
git clone https://github.com/W4MHI/oasis-station.git ~/oasis-station
bash ~/oasis-station/install.sh --clean
```

Use `git clone`, not GitHub's "Download ZIP": a download has no record of
where it came from, and the installer refuses it.

### Then, in the browser

OASIS opens on **Setup**. Enter your callsign, grid and country, then tick the
features you want and press INSTALL. Connect your hardware to its services in
**STATION**. That is all.

![Setup: tick the features, then INSTALL](docs/images/setup.jpg)

### Backup and restore

`bash ~/oasis-station/backup.sh` copies your station (settings, logs, mail,
APRS history) to a USB drive. `bash install.sh --restore` on a fresh Pi puts
it all back, features included.

## ⚠ Security

**Who may do what.** Listening, the maps and the net log are open to every
screen that reaches the station. Setup and anything that changes the station
(features, reboot, factory reset, Wi-Fi) need the station PIN, asked at
install. Transmitting (a Winlink connect, a test frame, an APRS alert,
starting or stopping a service) needs a phone or tablet the operator approved
in Setup › DEVICES, or the station's own screen; Pat's own page is behind the
same check. Every transmission is in SYSLOG with the device that started it.

The PIN keeps visitors out of Setup; it is not internet-grade security. Run
OASIS only on a network you trust: your station's own Wi-Fi or a closed LAN.
Do not put it on a public hotspot, a shared club network or the internet.

## Portable mode

The tools, the handbook, the net logger and the US forms also run on a laptop
straight from the stick, with nothing installed: open `run-portable.command`
(macOS), `run-portable.bat` (Windows) or `run-portable.sh` (Linux). Close it
and nothing is left behind. Tried on macOS; Linux and Windows are not yet.

## Building a stick

On a computer with internet and Python 3.11 or later:

```
python3 src/scripts/create-oasis-offline --to /path/to/STICK
```

It downloads everything every feature needs, for every supported system, and
writes it to the stick. A second run fetches only what is new.

## Status

**Tried on the air:** Winlink over the internet and over DRAWS, DRA-Pi,
DigiRig and Bluetooth TNCs; the RMS gateway; APRS and its SDR feed; ADS-B;
NWR; MONITOR on RTL-SDR and Pluto; CAT and Winlink through the IC-705, the
IC-7000 and the FT-857D; GPS time; backup, restore and factory reset.

**Built but not yet tried on the air:**
- satellites heard on the air (packets, live SSTV), through an SDR or a CAT
  radio, and Meteor LRPT
- the RMS gateway sharing a port with Pat
- the battery's shutdown thresholds on real hardware
- portable mode on Linux and Windows
- the Pi 3 (1 GB)

**Found a problem?** Open an issue on GitHub. Say what you did, what you
expected, and what happened; SYSOP › DIAG can save a station report to attach.
Code contributions are not accepted for now.

## Licence and credits

OASIS is released under the [MIT licence](LICENSE). The software it bundles
or installs keeps its own licence: see
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Based on an idea of a fully offline, browser-reached ham toolkit: KM4ACK's
ACK Off-Grid Ham Radio Server. APRS mentorship: WT0F. The ADS-B feature was
inspired by smittix's *intercept*. Design, architecture, test: Mihai, W4MHI.
Built with Claude (Anthropic). The full credits are in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md#7-concept-and-origin-credit).
