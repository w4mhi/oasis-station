# OASIS architecture: what runs, and who writes what

The map of the running station. **Every solid arrow exists in the code.** Dashed
parts are agreed but not built, and say which spec or decision they come from.
A commit that adds a process, a door, a connection or a table owner updates this
file in the same commit (CLAUDE.md, "Architecture diagram").

State as of **2.304.2** (2026-10-26): two buses and the reconciler; STATION, ADS-B, APRS
(GrayWolf, its FEED), NWR (WEATHER, listening), MONITOR (the SDR receiver, panel id `sigint`:
RADIO until 2.232, SIGINT until 2.253.6; its DMR and SCRIBE options), RADIO (every transceiver under CAT at once: the IC-705, a radio on a DigiRig),
BENCH (an RTL-SDR or the Pluto), satellites (prediction, listening), Winlink over telnet
and over a radio (the DRAWS, the DRA-Pi, a Bluetooth TNC, a CAT radio, an HT on a DigiRig
with no CAT), the RMS gateway, speech and its announcements, DIAG (services, station,
host, installs), Setup as a panel, the station's own screen (the kiosk or the Web Dashboard),
Bluetooth TNCs and audio, the battery (a Victron sensor on System Health, and
the safety service's poweroff), the fans and HATs, the data pass, station access (the PIN,
approved devices), the handbook, and the operator scripts
(install, backup, restore, run-portable, the factory reset). What is agreed and not
built is listed at the end.
The traffic bus, the SDR DSP and the AX.25 chain are plugins (`traffic`, `radio`,
`ax25`) that others need.

## Processes and doors

The map is drawn in four parts, each arrow once. A box drawn in more than one
part (the browser, oasis-web, oasis-state, oasis-detect) is the same process;
outside its own part it is one box, without its insides.

### 1. Core and the control bus

What every station runs: the web server, the state service and its reconciler,
detection, safety, the root worker, and the files the operator owns.

```mermaid
flowchart LR
  classDef store fill:#1c2330,stroke:#2a3441,color:#e6edf3

  browser["Browser<br/>dashboard, tools; the station's own screen:<br/>Chromium full screen (the kiosk or the Web Dashboard)"]

  subgraph web["oasis-web · :8083 · operator"]
    rest["REST API<br/>/api/*"]
    static["pages<br/>web/"]
  end

  subgraph state["oasis-state · control bus · :8087 SSE · /run/oasis/state.sock · operator"]
    bus["event bus<br/>retained live facts: devices, services, flow"]
    live["live picture<br/>presence, units"]
    reconciler["reconciler<br/>the one starter"]
  end

  detect["oasis-detect · operator<br/>/sys + kernel hotplug (core)<br/>+ installed plugins' watchers: pluto, bluetooth,<br/>l76x (gpsd's own device list)<br/>+ their providers: gps fix here;<br/>adsb, aprs, winlink, rmsgw, cat,<br/>receiver, satellites in parts 2 to 4"]
  installer["oasis-installer<br/>.path + .service<br/>root, runs /opt/oasis-station/current<br/>(a root-owned copy, never the tree)"]
  webssh["oasis-webssh · :7681<br/>ttyd · root"]
  netwatch["oasis-netwatch<br/>(ap_fallback plugin)<br/>root"]
  safety["oasis-safety<br/>reads hardware directly"]
  batreader["battery reader (victron plugin)<br/>oasis-safety's child, system Python<br/>bleak: listens, sends nothing"]
  victron[/"Victron Smart Battery Sense<br/>Instant Readout advertisements<br/>(AES, its key in Setup)"/]
  netctl["oasis-netctl<br/>(a helper, by sudo) · root"]
  rtlrename["rtl-sdr-rename<br/>(rtl_sdr plugin's helper, by sudo) · root"]
  refresh["oasis-refresh<br/>timer, every 30 min<br/>the data pass"]
  units[/"systemd units<br/>every unit a plugin runs:<br/>the Units table"/]
  journal[/"journal"/]
  db[("state.db<br/>data/")]
  queue[/"installer-queue/<br/>data/"/]
  sysfs[/"/sys, /proc, netlink"/]
  nm[/"NetworkManager<br/>nmcli"/]
  pluto[/"Pluto on eth0 or USB<br/>iiod :30431, pluto.local"/]
  bt[/"Bluetooth TNCs and audio devices<br/>bluetoothctl, sdptool"/]
  udata[("user/: your files<br/>manuals, CHIRP, forms,<br/>overlays, radio cards, reports<br/>data/")]
  speech[("speech/cache<br/>data/ · a WAV a sentence")]
  ann[("&lt;owner&gt;/announcements.json<br/>data/ · only what differs<br/>from the shipped file")]
  vset[("victron/settings.json<br/>data/ · 0600 · the sensor, its key,<br/>the chemistry, the thresholds")]
  pin[/"oasis-pin (sudo helper)<br/>/etc/oasis/pin, root 0600"/]
  accessdb[("access/devices.db<br/>data/ · approved devices, requests")]
  class db,queue,sysfs,nm,pluto,bt,udata,speech,ann,units,journal,victron,vset,pin,accessdb store

  browser -->|"HTTP + X-OASIS-Request"| rest
  browser -->|"GET"| static
  browser -->|"SSE /events :8087"| bus
  browser -->|"SSE /journal?key= :8087 (DIAG's FOLLOW)"| bus
  browser -->|"ttyd websocket"| webssh
  bus -->|"state.version (retained): a page left open<br/>offers RELOAD"| browser

  rest -->|"station, net log, features, ledger<br/>reads event history"| db
  rest -->|"queue a job; DIAG's INSTALLS reads the jobs and logs"| queue
  queue -->|"inotify: a result lands, recorded<br/>(state/jobs.py, as oasis-web does)"| bus
  queue -->|"path unit fires"| installer
  installer -.->|"reads, never writes"| db
  installer -->|"calls: plugins.update (an update job starting),<br/>data.changed"| bus
  rest -->|"calls: assign, unassign, set_intent (STATION);<br/>plugins.busy / done, plugins.reload;<br/>reboot_needed, set_params, data.changed, updates.look;<br/>diag (read-only); bluetooth.*; safety.cancel;<br/>access.event, device.hold, rename_pending, set_label, forget;<br/>set_tuner (oasis-bench)"| bus
  rest -->|"systemctl show, journalctl -u, the host files a service declares,<br/>a configure helper's --print: read-only, as the operator (DIAG)"| units
  rest -->|"DIAG's HOST view, on a look and REFRESH (common/host.py):<br/>/proc, /sys, config.txt, lsblk, ip, vcgencmd"| sysfs
  rest -->|"browse, open; forms saved; overlays served by name;<br/>DIAG's STATION report into user/reports"| udata
  rest -->|"Piper (speech plugin)<br/>/api/speech/say → the browser plays it"| speech
  rest -->|"an announcement the station changed<br/>(Setup's ANNOUNCEMENTS)"| ann
  rest -->|"sudo -n: Wi-Fi status, scan, join, forget<br/>(Setup's WI-FI, the masthead picker)"| netctl
  rest -->|"sudo -n: STATION's RENAME, an RTL-SDR's EEPROM serial<br/>by its USB socket; device.hold around it, then rename_pending"| rtlrename
  netctl -->|"nmcli"| nm
  netwatch -->|"nmcli monitor<br/>(events; a 300 s safety look)"| nm
  netwatch -->|"publish ap_fallback.wifi (retained):<br/>the kiosk's NETWORK card"| bus
  rest -->|"sudo -n oasis-pin --check<br/>(a master write's PIN)"| pin
  rest -->|"approved devices, requests<br/>(Setup › DEVICES)"| accessdb

  bus -->|"devices, assignments, event log"| db
  bus -->|"journalctl -f, one per follower<br/>(4 at most), as the operator"| units
  bus -->|"state.plugins (retained): set changed,<br/>oasis-detect exits, systemd restarts it"| detect
  bus -->|"forwarded request<br/>(oasis-detect provides bluetooth.*)"| detect
  bus -->|"forwarded request<br/>(oasis-safety provides safety.cancel)"| safety
  reconciler -->|"sudo systemctl start / stop / restart<br/>configure helper first (adsb-configure)<br/>a shared radio chain: once per look, then its co-tenants"| units
  units -->|"PID 1's journal lines<br/>wake it on a change"| reconciler

  sysfs --> detect
  detect -->|"publish hardware.detect, the providers' topics<br/>/run/oasis/state.sock"| bus
  detect -->|"stdout JSON lines"| journal
  detect -->|"Pluto plugin: probe on link change, 60 s watchdog"| pluto
  detect -->|"Bluetooth plugin: SDP 20 s absent, 120 s present;<br/>the pairing agent (bluetoothctl on a pty);<br/>an audio device connected becomes the default output<br/>(wpctl in the operator's session)"| bt

  safety -.->|"publish safety.status, safety.*<br/>never waits"| bus
  safety -->|"its events, synchronous=FULL<br/>intents stopped on a trip"| db
  safety -->|"sudo systemctl stop<br/>every service, on a trip"| units
  safety -->|"runs it while the plugin is installed<br/>its stdout: one JSON line a reading"| batreader
  batreader -->|"listens (BLE advertisements)"| victron
  batreader -->|"reads (the key never on a command line)"| vset
  safety -.->|"publish safety.battery (retained),<br/>safety.battery_changed, safety.shutdown"| bus
  safety -->|"sudo systemctl poweroff: CRITICAL's countdown<br/>run out, or the floor held a minute"| units
  rest -->|"Setup: the sensor, the key (never sent back),<br/>the chemistry; DISCOVER and TEST run the reader once"| vset

  refresh -->|"datasets features declare;<br/>a job for the root worker"| queue
  refresh -->|"call: data.changed (the DATA card)"| bus
```

### 2. What the radios hear: the traffic bus

ADS-B, APRS and NWR, from the decoder to TRAFFIC, the traffic map and the
72 h record. Their health (flow, SILENT) goes on oasis-state; what they hear
goes on oasis-traffic.

```mermaid
flowchart LR
  classDef store fill:#1c2330,stroke:#2a3441,color:#e6edf3

  browser["Browser<br/>TRAFFIC, the traffic map, WEATHER,<br/>MONITOR's RDS on an NWR channel, the kiosk"]
  rest["oasis-web · :8083<br/>REST API"]
  statebus["oasis-state<br/>control bus · :8087"]
  detect["oasis-detect<br/>the adsb and aprs providers"]

  subgraph traffic["oasis-traffic (traffic plugin) · traffic bus · :8088 SSE · /run/oasis-traffic/traffic.sock · operator"]
    tbus["event bus<br/>one retained value per station heard<br/>stores nothing"]
  end

  subgraph sources["oasis-traffic-sources (traffic plugin) · operator"]
    adsbsrc["ADS-B source<br/>(adsb plugin)"]
    nwrsrc["NWR source<br/>(nwr plugin)<br/>provides nwr.ack"]
    alertsrc["alerts source<br/>(traffic plugin)<br/>provides traffic.alerts.reload"]
    aprssrc["APRS source<br/>(aprs plugin)"]
    recorder["recorder<br/>batches every 30 s"]
  end

  dump1090["dump1090-fa<br/>(adsb plugin's service)"]
  nwr["oasis-nwr · :8089<br/>(nwr plugin) · system Python<br/>IQ → numpy → multimon-ng<br/>provides nwr.channel, nwr.test"]
  graywolf["GrayWolf · :8080<br/>(aprs plugin's service)<br/>beacons it re-sends"]
  feed["oasis-aprs-feed<br/>(aprs plugin's FEED)<br/>rtl_fm, or the Pluto's IQ"]
  kiss["oasis-aprs-kiss<br/>(aprs plugin's RADIO)<br/>a Bluetooth KISS radio's RFCOMM,<br/>or oasis-serkiss's socket (an RT-950)"]
  tdb[("traffic.db<br/>data/ · 72 h")]
  adb[("traffic/alerts.json<br/>data/ · placed alerts,<br/>cleared hazards,<br/>tracked callsigns")]
  bdb[("aprs/broadcasts.json, graywolf.json, kiss.json<br/>data/ · what is on the air,<br/>GrayWolf's login (0600),<br/>the radio link's ids in GrayWolf")]
  maps[/"offline maps (*.pmtiles)<br/>GrayWolf's /var/lib/graywolf/tiles<br/>the station's data/maps/<br/>a USB drive (/media, /mnt)"/]
  class tdb,adb,bdb,maps store

  browser -->|"SSE /events :8088"| tbus
  browser -->|"GET /api/maps, /api/maps/&lt;source&gt;/&lt;name&gt;.pmtiles<br/>byte ranges (pmtiles.js); PUT an upload"| rest
  browser -->|"GET /audio?hz= :8089<br/>a channel's audio (WEATHER's bars, squelched)"| nwr
  rest -->|"lists, reads the header, serves ranges;<br/>writes an upload into data/maps/ only"| maps
  rest -->|"TRAFFIC's window and records<br/>/api/traffic (read-only)"| tdb

  dump1090 -->|"stats.json (RAM)"| detect
  detect -->|"publish adsb.flow (samples/s, the meter, SILENT);<br/>aprs.flow, aprs.position_log"| statebus
  dump1090 -->|"SBS stream :30003<br/>every decoded message"| adsbsrc
  adsbsrc -->|"publish traffic.adsb.&lt;hex&gt;<br/>coalesced 0.5 s; gone after 5 min"| tbus

  nwr -->|"each SAME header<br/>/run/oasis-nwr/same.sock"| nwrsrc
  nwr -->|"publish nwr.flow<br/>(the margin, SILENT after 5 s without IQ)"| statebus
  nwrsrc -->|"publish traffic.nwr.&lt;id&gt;<br/>gone at its purge time"| tbus
  nwrsrc -->|"publish nwr.alerts<br/>(WEATHER's tab tag)"| statebus
  rest -->|"call: nwr.ack (traffic bus)<br/>nwr.channel, nwr.test (oasis-state)"| tbus

  feed -->|"audio, UDP 7355"| graywolf
  kiss -->|"KISS, 127.0.0.1:8031 (GrayWolf dials);<br/>its channel and KISS interface through GrayWolf's API"| graywolf
  kiss -->|"publish aprs.kiss (one-off, logged):<br/>GrayWolf told, or why not"| statebus
  feed -->|"/run/oasis-aprs-feed/stats.json<br/>(samples a second): aprs.flow"| detect
  graywolf -->|"frames received on the air<br/>(GET :8080/metrics, no login, every 5 s<br/>while the feed streams)"| detect
  graywolf -->|"its history database<br/>(inotify, read-only)"| aprssrc
  aprssrc -->|"publish traffic.aprs.&lt;call&gt;<br/>RF or IS per packet"| tbus
  rest -->|"an alert's broadcast; the GrayWolf login<br/>(/api/aprs/broadcasts, /api/aprs/graywolf)"| bdb
  rest -->|"object beacons: create, update, delete,<br/>the kill frame (GrayWolf's API :8080, logged in)"| graywolf

  rest -->|"place, note, remove an alert;<br/>clear a hazard; track a callsign<br/>(/api/traffic/alerts, /cleared, /tracked)"| adb
  rest -->|"call: traffic.alerts.reload (traffic bus)"| tbus
  adb -->|"read on reload"| alertsrc
  alertsrc -->|"publish traffic.alerts.&lt;id&gt;, traffic.alerts.cleared<br/>(never recorded: not stations heard)"| tbus

  adsbsrc -->|"each station as published<br/>(records counted, stamped)"| recorder
  nwrsrc -->|"each alert as published"| recorder
  aprssrc -->|"each station as published"| recorder
  recorder -->|"heard + track, one transaction"| tdb
  statebus -->|"state.plugins: the set of sources<br/>changed → it exits, the reconciler restarts it"| sources
```

### 3. Radios and Winlink: CAT and the AX.25 chains

Pat, the RMS gateway, and the chain under them: the ax25 plugin's (the DRAWS,
the DRA-Pi, a Bluetooth TNC, an RT-950 Pro on its USB cable) or the cat plugin's (a CAT radio, an HT on a
DigiRig with no CAT). RADIO is the cat plugin's console.

Any radio Hamlib knows is a CAT radio (2.329): its port is any device with a
`cat` port (the IC-705's own USB, a DigiRig's serial chip, or `usb-serial`, a
plain USB serial cable or a radio's own USB chip, named by its socket as
`/dev/oasis-usb-<socket>-cat`). The device's params hold its CAT settings (rig =
Hamlib's model, baud, serial, handshake, civ, ptt), edited by RADIO SETUP
(`/api/cat/rigs`, `/api/cat/caps`, `/api/cat/ports`, `/api/cat/test`) and saved
through `/api/hardware/params`. What a radio reads and sets is Hamlib's
(`rigctl -u`, `plugins/cat/caps.py`); `configuration/cat/cat.json` only adds
OASIS's own CI-V code, keyed by Hamlib number (the IC-705, the IC-7000).

**An RT-950 Pro (Ferrite firmware) on its USB cable** is the `usb-serial` kind's
other end, `kiss` (its param `tnc`; it `shares` the wire with `cat`, so a route on
one drops the other's). `oasis-serkiss` alone opens the cable, by its USB socket,
and opens it again when it returns; what was due meanwhile is dropped. It asks the
radio (HELLO, `plugins/ax25/ferrite.py`) and works in one of these ways
(`plugins/ax25/radio.py`):

- **Hybrid** (KISS off in the radio, Ferrite 0.9.17 or newer): OASIS sets the
  radio's packet frequency and passes frames by Ferrite's link protocol, to the
  owner of the moment only, once the radio has read the frequency back. APRS owns it
  at rest. For a CONNECT, Pat's gate (`plugins/winlink/shared.py`) checks that the
  cable is there and a frequency is given, and holds APRS (`\oasis_hold`); Pat then
  sets the gateway's frequency through the small rigctld on 4540, and the old one
  after the session, which gives the radio back once the disconnect is answered (15 s
  at most). A session silent for 3 minutes loses it.
- **KISS** (no answer to HELLO): bytes pass as they are, for Winlink only, on the
  frequency set on the radio; the gate takes the frequency out of the CONNECT.
- **old** (it answers, with no Hybrid mode): nothing passes; the checklist says so.

A frequency changed on the radio stops all sending until RETUNE
(`POST /api/ax25/radio/retune`, approved devices) or until it is changed back. The
state is retained as `ax25.radio`, which STATION's CHECKLIST reads
(`plugins/ax25/web/radio-guide.js`); SYSLOG's lines are `ax25.serial`.

```mermaid
flowchart LR
  classDef store fill:#1c2330,stroke:#2a3441,color:#e6edf3

  browser["Browser<br/>WINLINK, RADIO"]
  rest["oasis-web · :8083<br/>REST API, pages<br/>RADIO SETUP's TEST: rigctl on the port"]
  statebus["oasis-state<br/>control bus · :8087"]
  detect["oasis-detect<br/>the winlink, rmsgw and cat providers"]

  pat["Pat · :8082 its gate,<br/>Pat on 127.0.0.1:8102<br/>(winlink plugin)"]
  rmsgw["oasis-rmsgw<br/>(rmsgw plugin)<br/>ax25d → rmsgw per session"]
  chain["the radio chain (ax25 plugin)<br/>Direwolf on the DRAWS or the DRA-Pi,<br/>or a Bluetooth TNC's RFCOMM<br/>→ KISS → pty → kissattach<br/>→ kernel AX.25 port (drw0/1, dra0, btk)"]
  tnccat["oasis-tnc-cat@n → oasis-cat-kiss@n → oasis-cat-attach@n<br/>(cat plugin) · direwolf on the radio's<br/>shared capture (a DigiRig's by card number),<br/>the kernel AX.25 port cat&lt;n&gt;"]
  cat["oasis-cat@n · :8094+n, one per radio (slot n)<br/>(cat plugin) · RADIO, the console<br/>owns the CAT port: the sharer (an Icom)<br/>or a passthrough; the radio's one poller"]
  rigctld["oasis-rigctld@n · 127.0.0.1:4532+n<br/>(cat plugin) · Hamlib<br/>on its oasis-cat's pty"]
  ic705[/"a CAT radio: any Hamlib model, on the IC-705's USB,<br/>a DigiRig or a USB serial cable<br/>/dev/oasis-&lt;serial&gt;-cat or /dev/oasis-usb-&lt;socket&gt;-cat<br/>the IC-705's GPS to gpsd as /dev/oasis-cat-gps"/]
  serkiss["oasis-serkiss → oasis-serkiss-attach<br/>(ax25 plugin) · owns the RT-950's cable<br/>/run/oasis-serkiss/kiss: a pty, the kernel AX.25 port ser<br/>127.0.0.1:4540: a small rigctld"]
  apkiss["oasis-aprs-kiss (aprs plugin)<br/>to GrayWolf: part 2"]
  rt950[/"an RT-950 Pro running Ferrite<br/>its USB cable, by socket, 115200"/]
  ht[/"an HT on a DigiRig, no CAT (radio none)<br/>/dev/oasis-&lt;serial&gt;-cat: its RTS or DTR keys it<br/>the operator tunes it"/]
  class ic705,ht,rt950 store

  browser -->|"Pat's UI, framed in WINLINK :8082"| pat
  pat -->|"its UI files (PAT_WEB_DEV_ADDR);<br/>GET /api/access: a master session? (gate.py)"| rest
  paccess[("access/devices.db<br/>data/ · approved devices")]
  class paccess store
  pat -->|"reads, never writes"| paccess
  pat -->|"connects (ax25 linux), or telnet"| chain
  pat -->|"connects on cat&lt;n&gt; (ax25 linux)"| tnccat
  pat -->|"retunes on a connect with ?freq= (hamlib_rigs);<br/>never an HT with no CAT"| rigctld
  pat -->|"connects on ser (ax25 linux);<br/>borrows the radio: the frequency on 4540"| serkiss
  apkiss -->|"APRS frames, KISS<br/>/run/oasis-serkiss/aprs"| serkiss
  serkiss -->|"Ferrite's link protocol (Hybrid), or KISS"| rt950
  serkiss -->|"publish ax25.radio (retained),<br/>ax25.serial (logged)"| statebus
  rest -->|"RETUNE; a CONNECT's checks (4540)"| serkiss
  rmsgw -->|"listens on the port; each session<br/>to a Winlink CMS (telnet)"| chain

  tnccat -->|"PTT RIG 2 (Hamlib), with CAT"| rigctld
  tnccat -->|"hold on / off: FM-D, DATA MOD USB<br/>(POST /control, loopback); none with no CAT"| cat
  tnccat -->|"PTT on the DigiRig's own line,<br/>with no CAT (2.252)"| ht
  rigctld -->|"CAT through the pty"| cat
  cat -->|"rigctld's protocol: every 0.2 s the dial,<br/>every 2 s the settings"| rigctld
  cat -->|"an Icom's CI-V: rigctld's frames as E0,<br/>its own as E1 (filter, mode, data,<br/>duplex, squelch, TSQL); another radio's<br/>bytes passed through; RTS for a DigiRig's PTT"| ic705
  cat -.->|"while Winlink holds the radio: the gateway's<br/>sessions (kernel /proc/net/ax25, every 1 s) and its<br/>frequency (its settings file): the radio returns there,<br/>a retune is refused (NG) during its session"| rmsgw

  browser -->|"GET /status, /events :8094+n (the console;<br/>WINLINK's GATEWAY cell)"| cat
  rest -->|"control (POST /control, loopback only)"| cat
  rest -->|"RADIO SETUP's TEST: rigctl f, m, F (same) on the port,<br/>RTS/DTR held low; never PTT"| ic705
  detect -->|"GET /status every 5 s → cat.flow<br/>(the radio answering, SILENT)"| cat
  detect -->|"publish winlink.link, .rx, .audio (the meter);<br/>the test frame to Direwolf's KISS port;<br/>winlink.session (Pat's event log), rmsgw.session, cat.flow"| statebus
  rest -->|"call: winlink.meter, winlink.test_transmit"| statebus
```

### 4. The SDRs and the satellites

MONITOR (panel id `sigint`), BENCH and the satellites. The SDR services that hear for TRAFFIC (ADS-B,
the APRS feed, NWR) are in part 2.

```mermaid
flowchart LR
  classDef store fill:#1c2330,stroke:#2a3441,color:#e6edf3

  browser["Browser<br/>MONITOR, BENCH, the satellites page;<br/>the kiosk (satpredict :8091, the receiver's /audio)"]
  rest["oasis-web · :8083<br/>REST API"]
  statebus["oasis-state<br/>control bus · :8087"]

  receiver["oasis-receiver · :8090<br/>(receiver plugin) · MONITOR<br/>IQ → numpy → spectrum, audio, the /monitor watch (MON)<br/>AUTO gain on the Pluto"]
  dmrd["oasis-dmr · :8085<br/>(receiver plugin's dmr option)<br/>DSD-FME (its child, only in DMR mode)<br/>→ the voice, the calls"]
  dmrids[("receiver/dmr-ids.db<br/>from user/dmr/ (radioid)")]
  class dmrids store
  scribed["oasis-scribe · :8086<br/>(receiver plugin's scribe option)<br/>Whistle (needle, one piece at a time)<br/>→ a line a transmission"]
  scribedays[("receiver/scribe/<br/>a .jsonl a day, kept 30 days<br/>(Setup's number)")]
  class scribedays store
  bench["oasis-bench · :8093<br/>(bench plugin) · BENCH<br/>SWEEP, TUNE, CALIBRATE<br/>on a free RTL-SDR or the Pluto;<br/>TUNE: direwolf's tries, SNR per block"]
  satpredict["oasis-satpredict · :8091<br/>(satellites plugin)<br/>the one propagator"]
  satlisten["oasis-satellites · :8092<br/>(satellites plugin's listen option)<br/>IQ → numpy, Doppler at 10 Hz<br/>→ audio, recordings, the waterfall,<br/>LIVE: packets → direwolf (no port), SSTV pictures,<br/>Meteor LRPT: the IF's IQ recorded (.cs8)"]
  satdata[("satellites/<br/>data/ · recordings, trim.json,<br/>horizon.json, terrain/")]
  terrain[/"AWS Terrain Tiles<br/>(HTTPS out, on BUILD only)"/]
  class satdata,terrain store

  browser -->|"spectrum, audio and MONITOR :8090"| receiver
  rest -->|"control (POST, loopback only)"| receiver
  dmrd -->|"GET /spectrum (the mode), /audio<br/>(the discriminator, never muted), loopback"| receiver
  browser -->|"GET /audio?ts=, /events :8085 (in DMR)"| dmrd
  dmrd --- dmrids
  scribed -->|"GET /spectrum (squelch, dial, mode), /audio, loopback"| receiver
  browser -->|"GET /events :8086 (while SCRIBE is on)"| scribed
  rest -->|"START/STOP, corrections (POST, loopback only)"| scribed
  scribed --- scribedays
  receiver -->|"publish receiver.start_moved (SYSLOG), only when<br/>the last station is outside the radio's range;<br/>receiver.level (4 a second), receiver.summary (4 s):<br/>activity for the kiosk, never stored"| statebus
  rxdetect["oasis-detect<br/>the receiver and satellites providers"]
  satcat["oasis-cat · :8094 + slot<br/>(cat plugin: the IC-705, a DigiRig's radio)"]
  satlisten -->|"a CAT radio: POST /control on loopback<br/>the satellites hold (renewed, 30 s lease), sat_tune, sat_mode;<br/>arecord on the radio's shared capture"| satcat
  receiver -->|"/run/oasis-receiver/flow.json every 2 s<br/>(samples a second)"| rxdetect
  satlisten -->|"/run/oasis-satellites/flow.json every 2 s<br/>(idle between passes)"| rxdetect
  rxdetect -->|"publish receiver.flow, satellites.flow<br/>(SILENT: none, or the file 15 s old)"| statebus

  browser -->|"GET /audio :8093 (TUNE's LISTEN)"| bench
  rest -->|"call: bench.start, stop, set, keepalive, identify"| statebus
  statebus -->|"forwarded (oasis-bench provides bench.*)"| bench
  bench -->|"publish bench.run"| statebus

  browser -->|"GET passes, positions :8091"| satpredict
  browser -->|"GET /status, /audio :8092"| satlisten
  rest -->|"control (POST, loopback only)"| satlisten
  satlisten -->|"a pass's WAV (2 GB, 1 GB free floor);<br/>a trim per SDR"| satdata
  rest -->|"the horizon mask and its elevation tiles<br/>(BUILD, a thread); lists and deletes recordings"| satdata
  rest -->|"elevation tiles round the station"| terrain
  satdata -->|"horizon.json: which passes are listed"| satpredict
```

The dashboard passes installed capabilities and detached status to panel
modules at mount. A native panel with `detached: true` can open a second
display from its own controls. Traffic's Wall button opens
`/?display=traffic&listen` with the masthead collapsed. It starts on the
Traffic map with tracked stations and allows local filter changes. It leaves
the operator's saved panel and filters alone. Wall omits the editable side
column, settings and incident log. With `incident_log` installed, Wall shows
a collapsible Watch column. `GET /api/eoc/watch` returns the active incident's
pending watches in journal order, excluding acknowledged entries by reference.
Wall refreshes on `eoc.changed` and control bus reconnect, even while collapsed.
It retains the last list with a warning on failure. Acknowledgements stay in
the operator's log. Maps retains the advanced Traffic Map.

The EOC plugin provides the optional `incident_log` capability. Traffic mounts
its journal module below both views, initially collapsed. Local exports
use JSON or a readable UTF-8 text log with UTC timestamps. The journal shares the page's
control bus, follows `eoc.changed` and reads increments from `GET /api/eoc`.
Notes, watches, acknowledgements and incident starts use the same approved
event endpoint, revision checks and retry tokens as the standalone console.
The dashboard has no separate EOC panel. Direct `/eoc` access remains for
legacy workflows including voice-only stations without Traffic.

EOC discovery uses oasis-receiver `/monitor?channels=1`, with available
channels from stored channels, presets, retained scan and dial. oasis-web
`/api/receiver/status` provides the stream port. Browsers read audio directly
from oasis-receiver. Each screen can LISTEN to two channels at once, leaving
room for Monitor connections in the same browser. Station-wide limits are
three distinct frequency and mode pairs and twelve listener streams. EOC
Channels has independent STOP, mute and volume controls. It shows live activity
and last heard UTC from the last three minutes. Audio uses
`GET /channel-audio?hz=145500000&mode=NFM`, same-host CORS, mono s16le at
48 kHz and `X-Audio-Rate`. Shared workers have bounded queues. Only full
in-span NFM or WFM is allowed, meaning the full channel bandwidth fits in the
current SDR window. Monitor squelch applies. Playback stops on source restart,
channel removal, disconnect, hidden tab or WALL. A fresh LISTEN is
required after each stop. Primary tuning does not change.

## Two domains

| domain | what | owner |
|---|---|---|
| **system** | hardware, service states, safety, reconciler, station event history | oasis-state |
| **operator** | net log, the survey board (`survey.db`), forms, saved and exported files, your files (`data/user/`: manuals, CHIRP plans, radio cards, map overlays), station settings, feature selection, install ledger | oasis-web |
| **air** | what the radios hear: aircraft, APRS stations, NWR alerts, and their 72 h record | oasis-traffic (live), the recorder in oasis-traffic-sources (`traffic.db`) |

Operator code never writes system state: it calls oasis-state. oasis-state
reads operator settings it needs and never writes them, with one exception: the
install ledger, which it records as the root worker's jobs finish (`state/jobs.py`,
through the same idempotent `features.record_finished` oasis-web uses).

## Two buses (decided 2026-10-02)

**Health on oasis-state, content on oasis-traffic.**

| | control bus: **oasis-state** | traffic bus: **oasis-traffic** |
|---|---|---|
| carries | devices, connections, service states, a service's flow and meter (SILENT), the station's history | what the radios hear: one event per station heard, at the producer's pace |
| retained | the live picture (`hardware.devices`, `hardware.services`, `system.status`, ...) | one value per station heard now (`traffic.<source>.<id>`); `{"gone": true}` deletes it |
| stores | `state.db` (the history SYSLOG reads) | nothing; the recorder, beside the sources, has its own `traffic.db` |
| producers | oasis-detect (hardware, plugin providers), oasis-web's calls, the reconciler | oasis-traffic-sources: each plugin's source (manifest `traffic`); its recorder takes each station as it is published |
| browsers | every page (`events.js` `subscribe`) | TRAFFIC, the traffic map, WEATHER, MONITOR's RDS on an NWR channel and the kiosk's cards (`/plugins/traffic/bus.js`): a page that does not subscribe never opens it |
| socket, port | `/run/oasis/state.sock`, 8087 | `/run/oasis-traffic/traffic.sock` (not /run/oasis: systemd removes that when oasis-state stops), 8088 |

Both run the same bus code (`state/server.py`); a bus's state object says
which topics a client may publish (`accepts`). A busy sky never weighs on the
station's control, and a source restarting never drops a subscriber.

**The ADS-B pipeline, end to end:** STATION connects a dongle to ADS-B → the
reconciler runs `adsb-configure` (pins `RECEIVER_SERIAL`) and starts
dump1090-fa → dump1090-fa's `stats.json` (in RAM) feeds the adsb plugin's flow
in oasis-detect: samples per second, the meter, SILENT, the dongle it really
opened → its SBS stream (port 30003) feeds the ADS-B source in
oasis-traffic-sources, which publishes each aircraft as it changes → TRAFFIC
updates that aircraft's one row (with its record count); the recorder, which
took the aircraft as it was published, writes it to `traffic.db` every 30 s;
clicking the row reads its records back.

**TRAFFIC is a record, not a live view that forgets:** one row per station from
first detection, updated in place, kept (dimmed) when it is no longer heard,
for the chosen window (15 min to 3 days). The recorder keeps 72 h: `heard`
(one row per station) and `track` (a record only when something meaningful
changed).

## Core and plugins

Core `hardware/` is the bus and the matcher: what needs no code per device (USB
through /sys and hotplug, sound cards, matching against the catalogue). A
device that needs its own code (a protocol, a tool, an action) is a plugin, and
its detection lives in the plugin: the manifest's `detect` maps a method to a
watcher class, `provides` declares the calls and topics it answers through
oasis-state. oasis-detect loads only installed plugins, from the retained
`state.plugins`; when that set of detection plugins changes it exits and
systemd starts it again. Not installed means not detected by that method.

Country packs (`src/oasis/countries/<cc>/`, `"kind": "country"`) are features with
no daemon: a country's band plans, defaults (units, the APRS frequency, the voice), its
datasets for the data pass and its pages and routes (served under `/countries/<cc>/`).
`us`: the FCC licence lookup (`downloads/us/fcc.sqlite`), RepeaterBook, CHIRP plans, the
ICS forms; `ro`: ANCOM's band plan, its dataset and Romania's defaults.

## The handbook (decided 2026-10-21)

Core's pages in `web/static/handbook/` (listed in `configuration/core/handbook.json`),
a feature's in its own `web/handbook/` (its manifest's `handbook`), all on one
template (`handbook.css`, `handbook.js`). `GET /api/handbook` (oasis-web,
`common/handbook.py`): `{groups: [{id, title, pages: [{id, title, url, stub, installed}]}],
not_installed: [{id, title, summary}], words, home}`: every feature's pages are listed,
a page of a feature not installed tagged NOT INSTALLED (2.304.0); `not_installed` holds
only the features with no page of their own; portable leaves out pages marked
`"portable": false`. `/plugins/<id>/handbook/…` is served whether the feature is
installed or not (the path normalised first); nothing else of a feature not installed is. HELP (`js/help.js`) ends every panel's bar and
sits in every leaf page's header, from layout.json's `"help"` (given by
`/api/layout` only while that page is there). `tests/test_handbook.py` keeps it
correct; `tools-dev/handbook-shots` lists stale pictures and prints the browser
mask (`tools-dev/handbook-mask.json`, gitignored).

## Maps (decided 2026-10-06)

The map engine is core: the vendored MapLibre GL and pmtiles.js
(`web/vendor/`), the base style and engine (`web/js/map/`), `css/map.css`,
and `common/maps.py` behind `api_maps.py`. Pages that draw a map (the traffic
map, in the traffic plugin) build on it. Archives come from three places, read
from disk: `graywolf` (GrayWolf's downloaded regions in its own layout under
`/var/lib/graywolf/tiles`, world-readable; GrayWolf's tile API needs a login
and is not used), `station` (`data/maps/`) and `usb` (a drive mounted under
/media or /mnt, its top folder and one folder down). A map is a source and a
name ("state.washington"), looked up among that source's files, never a path:

- `GET /api/maps`: `{ok, maps: [{source, name, label, group, size, url, kind, bounds, center, minzoom, maxzoom}]}`.
  `kind` comes from the PMTiles v3 header and its metadata's `vector_layers`:
  `omt` (OpenMapTiles: what the base style draws), `other` (Protomaps, raster:
  it would draw blank), `unreadable`.
- `GET /api/maps/<source>/<name>.pmtiles`: the archive, in byte ranges (206).
- `PUT /api/maps/station/<name>.pmtiles[?replace=1]`: an upload, the body the
  archive itself, streamed into `data/maps/` (never /tmp, RAM on Pi OS), kept
  only when whole and a PMTiles archive; refused when it would leave the disk
  under 256 MB free.

**Overlays** are the operator's GeoJSON in `data/user/overlays/`, a user-file
area since 2.144 (oasis-web moves any left in `data/maps/overlays/` there once,
at start, never over a file): `GET /api/maps/overlays` lists them,
`/api/maps/overlays/<name>.geojson` serves one; the traffic map draws a ticked
one under the stations.

**The traffic map** (`/plugins/traffic/map/`, the traffic plugin's
`web/map/`; P1 2.99.0) is what TRAFFIC lists, on that map. It reads the
same rows as the panel (`web/list/store.js`: the traffic bus, and
`/api/traffic` for the window), the station from `/api/station`, the
hazards from `/api/traffic/hazards` and the regions from `/api/maps` once;
nothing is polled. It wears the TRAFFIC list's bar (`web/list/list.js`, its
lines never painted there) and plots what that list lets through, plus the
tracked stations.

## The version on disk

oasis-state watches the package's folder (inotify, `state/version.py`) and
publishes the retained `state.version` when version.json changes: a deploy
replaces the code under running processes and open pages. A page compares it
with the version it loaded (`js/version-mark.js`) and offers RELOAD.

## Updates

oasis-state publishes the retained `state.updates` (`{count, features}`,
`state/updates.py`): the installed features whose pinned downloads are not the
manifest's (the ledger's `installed.downloads`) or whose declared Debian
packages have a newer candidate (`apt-cache policy`, no root;
`common/updates.py`). It looks when it starts, when a job is recorded and when
oasis-web calls `updates.look`. A change of the list is the logged
`state.updates_changed`. The root worker's `check_updates` job (queued once a
day by the data pass, online and unmetered) only runs `apt-get update`. Setup's
UPDATE queues the feature's `install_feature` job with `update`. Nothing is
installed unasked.

When an update job starts, the root worker calls oasis-state's `plugins.update`
(`cli/worker.py`) and polls it until it answers `down`: the reconciler stops
that feature's units (an option's kept-running ones included) and the services
on a chain it ships (why `updating`, STATION's UPDATING), and starts nothing of
it. A unit a service not updating still runs on (the gateway's chain under
Winlink) is left running. Updating AX.25 or CAT stops every chain service on a
chain it ships (Winlink, the gateway); a chain service starting again at the
end of its update restarts its co-tenant (`_cotenants`: the gateway under
Winlink, or Winlink under the gateway), which drops a live session. A CAT
update also stops what needs CAT on the same radio (a port's `with`: APRS on a
DigiRig with a radio chosen, SATELLITES listening on a DigiRig or an IC-705 wait
while `cat@` is down). Setup names
them beforehand (`updates.interrupts`, from the catalogue and the manifests).
When an update job starts, the worker also holds the features with an update
queued that share one of its Debian packages, so apt never replaces a package
under their running services. At its end it hands each one back with
`plugins.busy` then `plugins.update` off: the reconciler leaves a busy feature
as it is (stopped) until that feature's own job holds it again, or 15 minutes.
Except a neighbour that ships a chain (ax25, cat): the job hold counts only an
item's own plugin, so other features' services on its chain may start again
until its own job stops them. One update runs the chain shippers first, then
the other plugins, then options, each by id (`api_setup.update_order`: a
direwolf update is ax25, cat, bench, satellites.listen), so that gap is the
seconds between two consecutive jobs. When ax25's job hands CAT back, CAT's own
units stay stopped; Winlink or the gateway on a port with `with: cat` (a DigiRig
with a radio chosen, an IC-705) waits for CAT and does not start; on a DigiRig
with no radio chosen or a DigiRig Lite (no `with`) it may start for those seconds.
Not down within 90 s: the hold is released and the job fails having changed
nothing; oasis-state not answering: the job goes on as an install. The worker
releases its hold when the install ends, however it ends (`plugins.update` off,
three tries); the recorded job (`plugins.done`) ends the job hold (`busy`), and
the reconciler starts them again by its own rules (an operator's STOP stays, a
transmitting service no operator started this boot is PAUSED, nothing starts
while safety holds). A record never ends the update hold: it may be an earlier
job's of the same feature. A hold never released lapses after 3 hours, longer than any job.

After an update's install the root worker reads which running units (the
plugins' and core's) map a file the update replaced (`(deleted)` in
`/proc/<pid>/maps`, found through each unit's cgroup) and that was not already
stale before the job; any such unit makes a reboot step, Setup's NEEDS REBOOT
(`features.stale_programs`). It only reads.

## The masthead sampler

The CPU, CORE and service cards (and the RTC line) read the retained
`system.status`, which oasis-state's sampler builds every 5 s from
`common/status.py`: only while a browser is connected, at once when one
arrives, and once for every page. Each page used to poll `/api/status`, so the
work grew with every open page and the kiosk; that route still answers for a
one-off read.

## Provided calls

A call is answered by oasis-state itself (`state/core.py` CALLS), or by the
process that owns the thing: a connected client may PROVIDE calls, and
oasis-state forwards each one to it and its answer back (`state/server.py`).
oasis-detect runs the Bluetooth plugin, so it provides `bluetooth.*`: the pairing section in Setup
calls oasis-web, oasis-web calls oasis-state, oasis-state forwards to
oasis-detect. A provided call only starts or answers something; what happens
is published as events, retained while it is going on (a scan, a pairing and
the question the radio is asking), logged when it ends (paired, failed,
removed). Every envelope says whether it is history (`logged`), so a
reader never keeps its own list of topics; a plugin's logged event names its
own SYSLOG text (`data.syslog`, a key in the plugin's language file, filled
from the event's data), and its topics start with the plugin's id (SYSLOG's
family pill reads the plugin's title). With no provider connected the call is refused at once
(`state.no_provider`); when a client goes, the retained activity it published is
cleared (only its own), so no page waits on a pairing that is no longer running.

## Who writes which table

One writer per table, but for the install ledger (below). Readers are anyone.

| table | writer | notes |
|---|---|---|
| `station_setting` | oasis-web | Setup, the callsign pill, units toggle |
| `feature_selection` | oasis-web | Setup's install / remove intent; `pulled` (migration 9): selected only because another feature needs it; migration 10 adopts APRS FEED where it is connected |
| `installed` | oasis-web and oasis-state (`state/jobs.py`), both through `features.record_finished` (idempotent), from the root worker's job results; install records `base` and `webssh`; portable mode its own | the root worker never writes `state.db`. `downloads`: what the install job downloaded ({name: version}), from the job's result |
| `eoc/eoc.db` · `event`, `sync` | oasis-web, EOC plugin | One station journal. A start event sets the active incident. POST /api/eoc/event requires an approved device, the last sequence and a retry token. After commit, `eoc.changed` on the control bus tells each /eoc screen to GET /api/eoc?since=… again. Incidents select an installed GeoJSON overlay. Selecting a team highlights it. A confirmed `remove_team` retires the team and its zone assignment from the active roster. If linked, an `unlink` precedes removal in the same transaction. Reusing the name starts a fresh team. Operators press Assign for that team, then click a zone. A zone may have multiple teams. Assignment types are route, site or free. Free releases the team from the zone. Incident-local `follow` and `unfollow` events track exact APRS station callsigns independently of team bindings. Individuals share the Traffic stream and history with teams. They have their own map layer and trails since follow time, capped at 72 h. They grant no messaging access. Team trails default to the current assignment or link and 72 h. An explicit history window can include earlier reports for both teams and individuals. Traffic history reads the newest 5000 Traffic records and preserves each team's last known position. Local map objects may have no end, a 1 h or 4 h lifetime, or a UTC deadline. Moving an object preserves its deadline. Operators can remove objects manually. Removed objects remain in history. The eoc.aprs option depends on APRS. Screens use the traffic bus, /api/traffic and /api/traffic/records for live positions, latest reports and recorded trails. One authenticated GrayWolf /api/messages/events stream in oasis-traffic-sources publishes content-free aprs.messages notifications on oasis-state. On load, reconnect and change, GET /api/eoc/messages reconciles GrayWolf DM changes against journal bindings and outbound IDs using a per-incident sync cursor. Only the approved event POST can dispatch. It checks /api/messages/tactical, commits intent, requires successful publication of aprs.message to the SYSLOG bus, rechecks the binding and submits once to GrayWolf POST /api/messages outside the transaction. GrayWolf controls routing and retries. No radio behavior is changed by map operations. |
| `net_log` | oasis-web | the NET LOGGER panel |
| `device`, `assignment`, `assignment_service` | **oasis-state** | `common/devices.py`, through the detector's events and calls on the socket; migration 11: `device.renamed_to` (RENAME, its settings carried to the new serial); migration 12: `assignment_service.slot`, a device's slot 0..7 (its CAT, `cat@<device>`, and its radio chain; since 2.252 a chain with no CAT takes one too) |
| `event` | **oasis-state**, and **oasis-safety** for its own `safety.*` events (synchronous=FULL; oasis-state relays, never stores them twice) | migration 4; history: plugged, unplugged, duplicate, routes, clients; oasis-web reads it for SYSLOG |
| `service_intent` | **oasis-state** | migrations 6–7: START/STOP (connect = run), and the boot an operator last started it in (a transmitting service runs only then) |
| `survey/templates/*.json` | **oasis-web** (the survey plugin's routes) | a survey's setup kept by name (SAVE), read to make a new survey (LOAD) |
| `survey/survey.db`: `survey`, `event` | **oasis-web** (the survey plugin's routes) | its own file, not `state.db` (synchronous=FULL): every press an event, appended, the station's time; the SURVEY panel derives the board from them; each change published retained as `survey.changed` {survey, seq}, so every open SURVEY page (the EOC's too) fetches what is new |
| `traffic.db`: `heard`, `track` | **the recorder** (in oasis-traffic-sources) | its own file, not `state.db`; batches every 30 s; pruned to 72 h; oasis-web reads it for TRAFFIC |
| `aprs/broadcasts.json`, `aprs/graywolf.json` | **oasis-web** (the operator's) | an alert's broadcast and the beacon GrayWolf holds for it; GrayWolf's login, 0600 |
| `aprs/kiss.json` | **oasis-aprs-kiss** | the ids of its channel and KISS interface in GrayWolf |
| `traffic/alerts.json`: placed alerts, cleared hazards, tracked callsigns and patterns (`tracked`, `excluded`), the `announce` switch | **oasis-web** (the operator's) | replaced whole on each change; the traffic plugin's alerts source reads it on `traffic.alerts.reload` and publishes it on the traffic bus |
| `safety_threshold` | install seeds it from configuration/core/safety.json | oasis-safety reads it; editing is root-only, its interface to come |
| `schema_version` | whichever process opens `state.db` first | migrations run on connect |

Files under `data/`, one writer each:

| file | writer | notes |
|---|---|---|
| `user/<area>/` (manuals, chirp, forms, radio-cards, overlays, reports; a feature's: repeaterbook, radio-memory) | **the operator**, and oasis-web for forms (`/api/forms/save`) and exported plans | install copies the stick's `user/` in, never over a file |
| `winlink/settings.json`, `nwr/settings.json`, `rmsgw/settings.json`, `satellites/settings.json`, `kiosk/layout.json`, `speech/` settings, `rgb_cooling_hat/`, `ep0152/`, `pwm_fan/` and `l76x/settings.json` | **oasis-web** (Setup, the panels) | a plugin's own settings; the kiosk's layout is published retained (kiosk.layout); Pat's config is generated from them before each start; a fan's or HAT's are read by its daemon or its installer |
| `victron/settings.json` (0600) | **oasis-web** (the battery's Setup) | the sensor, its Instant Readout key (`secret_key`: never sent back to a page, masked), the chemistry and LOW / CRITICAL / floor; the battery reader reads it |
| `<owner>/announcements.json` | **oasis-web** (Setup's ANNOUNCEMENTS, `common/announcements.py`) | only what the station changed (on, times, its own words); the shipped `configuration/<owner>/announcements.json` stays the default |
| `satellites/recordings/` (a WAV, or a Meteor IQ .cs8, and a .json per recording), `satellites/trim.json` | **oasis-satellites**; oasis-web deletes a recording the operator removes; **decode_file** (its own process on the system Python, started by DECODE through oasis-web or by the daemon when a recording ends with decode_after auto) writes `decoded` into the .json; for a .cs8 it runs SatDump (`nice`, the satellites.lrpt option) and deletes the IQ once a picture came, the .json staying | 2 GB, 1 GB of the disk left free, oldest out first |
| `user/satellites/` (the SSTV pictures and Meteor's LRPT pictures, PNG) | **oasis-satellites** (LIVE) and **decode_file**; the operator's files (a user-file area, backed up, on the stick) | none: the operator's |
| `satellites/roster.json` | the satellites installer (root worker, handed to the operator), or REFRESH | the predictor reads it |
| `satellites/horizon.json` (the horizon mask) and `satellites/terrain/` (its elevation tiles) | **oasis-web** (BUILD on the satellites page, a thread) | the predictor reads the mask (which passes are listed, when each is clear); the page draws it |
| `speech/cache/` | **oasis-web** (Piper, a WAV per sentence) | 50 MB, oldest out first |
| `receiver/receiver-memories.json` (MEMORY and PRE-SET), `receiver/receiver-settings.json` (the squelch in dB over the noise, MON's marks) | oasis-web (the memories, MONITOR's LOAD / SAVE / STORE); **oasis-receiver** (the settings) | |
| `access/devices.db` (approved devices: a name and the SHA-256 of each device's secret; requests waiting 10 min) | **oasis-web** (`common/station_access.py`, Setup › DEVICES); Pat's gate reads it | never expire; DELETE / DELETE ALL in Setup; not restored (a new box pairs again), gone with a factory reset |
| `receiver/scribe/YYYY-MM-DD.jsonl` (SCRIBE's transcript: a line a transmission, ~unsure~, ^corrected^ and =glossary|heard= words, the line as heard once corrected, WEAK COPY) | **oasis-scribe** (a line when its transmission ends, a correction; each write replaces the day's file whole); oasis-web reads for SAVE | `receiver/scribe-settings.json` `keep_days` (30; 1 to 366, Setup); older days deleted hourly. `receiver/scribe-state.json`: START/STOP with the boot's id (a reboot is OFF). `receiver/scribe-words/`: a copy of `configuration/receiver/scribe-words.json` as each START loaded it (the last 10, when it changed). `receiver/scribe-glossary.json`: the station's glossary, written by oasis-web (Setup, a word's ADD TO GLOSSARY), read by oasis-scribe when it changed |
| `receiver/dmr-ids.db` (radio ID → callsign, name, country; talkgroup names) | **oasis-dmr**, rebuilt from the operator's `user/dmr/` files when they change, deleted when they go | as the files: none without them |
| `cat/memories.json` | **oasis-web** (RADIO's memories) | |
| `bench/` (saved sweeps, TUNE's results) | **oasis-bench** | |
| `diag/verify.json`, `diag/storage.json` | **oasis-web** (DIAG's VERIFY and READ) | what each last found, so the bar says it after a restart |
| `user/reports/` | **oasis-web** (DIAG's SAVE REPORT) | one text file a report, masked |
| `refresh.json` | **oasis-refresh** | each dataset's last pass, its back-off |
| `updates.json` | **oasis-refresh** (`common/updates.py`) | when the check for updates last ran, queued or failed; written only when it changed |
| `receiver/receiver-last-station.json` | **oasis-receiver** | the dial and mode it starts on |
| `winlink/catalog.json`, `winlink/requests.json`, `winlink/nearby.json` | **oasis-web** (INFO BY MAIL, NEARBY) | |
| `rmsgw/installed.json`, `receiver/dmr-installed.json` | the installers (root worker, handed to the operator) | what was built, so a reinstall knows |
| `downloads/` (the FCC database `us/fcc.sqlite`: `licence`, `meta`; the pinned downloads) | the installers (root worker), the data pass | |
| `installer-queue/` | oasis-web queues; **the root worker** writes each job's log and result, and removes them once recorded and a week old | per host: a restore does not adopt it. Job types (`privileges.json` `worker_jobs`): `install_feature` (with `update`: the feature's own declared packages upgraded first, then its install replayed), `remove_feature`, `refresh_feature`, `check_updates` (apt's lists refreshed, nothing installed), `factory_reset` |

## Units

| unit | runs as | restart | port | status |
|---|---|---|---|---|
| `oasis-web.service` | operator | always | 8083 | built; station access (2.271): every write's level (`server/access.py`; a plugin's in its manifest's `access`), master writes need the PIN's session (a cookie, in this process only) or, with no PIN, the station's own screen; the PIN checked by `sudo -n oasis-pin --check` |
| `oasis-webssh.service` | root (ttyd; the login is ssh to localhost, PAM decides) | none: the reconciler keeps it running | 7681 | built |
| `oasis-installer.path` / `.service` | root, on the system Python, from the root-owned copy /opt/oasis-station/current (install.sh, run as the operator, writes it with sudo; `--sync` after a deploy) | none (oneshot per job) | — | built; refuses every job (SYNC NEEDED) while the copy is not the tree's version (2.263.1) |
| `oasis-netctl` (a helper, not a unit) | root, by sudo from oasis-web (privileges.json `helpers`) | — | — | built; core since 2.150 (install.sh lays it): Wi-Fi status, scan, join, forget for Setup and the masthead picker |
| `oasis-pin` (a helper, not a unit) | root; the operator's sudo grants `--check` alone (privileges.json `helpers`) | — | — | built (2.270, station access step 2): the master PIN, its scrypt hash in `/etc/oasis/pin` (root, 0600), wrong tries in `/var/lib/oasis/pin-tries` (a wait doubling 1 min to 1 h, never a lock-out); set by install (asked, or `--pin-stdin`), reset with `sudo oasis-pin --reset` (`/usr/local/sbin`, a link to the root copy); the PIN is never an argument |
| `oasis-factory-reboot.timer` (transient) | root (systemd-run from the installer worker) | — | — | built (2.155): a factory reset's reboot, scheduled before anything is removed, brought forward at its end |
| `rtl-sdr-rename` (a helper, not a unit) | root, by sudo from oasis-web (the rtl_sdr plugin's manifest `helpers`) | — | — | built (2.228, in STATION since 2.229): RENAME, an RTL-SDR's EEPROM serial written by rtl_eeprom, the dongle by its USB socket, twins on its serial off the bus (sysfs `authorized`) for the write, read back; the services the dongle feeds held stopped meanwhile (oasis-state's `device.hold`: the reconciler's RENAMING), back by themselves after; oasis-state's `rename_pending` marks the device so its first sighting under the new serial carries its connections, settings and label. The stick's `src/scripts/burn_dongle_serial` runs the same file |
| `systemctl reboot` (not a unit) | root, by sudo from oasis-web (privileges.json `system_actions`) | — | — | built (2.147): Setup's REBOOT, the operator's press only, while a feature that ran this boot needs one; logged `state.reboot` first |
| `oasis-refresh.timer` / `.service` | operator | the timer: every 30 minutes, 5 after boot (oneshot) | — | built (2.113): the data pass (cli/refresh.py, common/datasets.py): refreshes the datasets features declare (`data`) while online, a large one held on a metered link; a job for the root worker, or run as the operator; then `data.changed` on oasis-state for the DATA card; the pass also queues the daily `check_updates` job |
| `oasis-netwatch.service` | root | none: the reconciler keeps it running | — | built, ap_fallback plugin; publishes `ap_fallback.wifi` (retained) on oasis-state. `install --clean` selects ap_fallback on any machine with Wi-Fi (2.288.15) |
| `oasis-kiss-guard.service` | root | oneshot, RemainAfterExit; started as a `Requires=` of every direwolf unit | — | built (ax25 plugin): the nftables table `inet oasis_kiss` from `/etc/oasis-kiss.nft`, refusing the KISS ports (8001, 8002, 8011, 8021-8028) to anything but lo |
| `oasis-state.service` | operator | always | 8087 + `/run/oasis/state.sock` | built (2.7–2.11); DIAG's FOLLOW on the same port (2.192: `/journal`, state/journal.py) |
| `oasis-detect.service` | operator | always | — | built; core: USB, sound, Pluto by USB; plugins: Pluto on the network, Bluetooth TNCs and pairing, the L76X (through gpsd, 2.154) |
| `oasis-safety.service` | operator | always | — | built (2.46): /proc, /sys and vcgencmd every 3 s; soft limits (80 °C, CPU 95 %, memory 92 %, disk 97 %) held 9 s, then a 30 s countdown CANCEL holds 10 s at a time; the hard ceiling (85 °C) stops at once; thresholds in state.db (`safety_threshold`), defaults in configuration/core/safety.json; the reconciler starts nothing while it holds. **The battery (2.253):** while a plugin with a battery reader is installed (victron), its reader runs as oasis-safety's child on the system Python; CRITICAL held 60 s is a cancellable 60 s countdown, the floor held 60 s a hard one, both ending in `systemctl poweroff` (privileges.json `system_actions`); an unknown reading never acts; `safety.battery` (retained) for System Health |
| reconciler | operator (inside oasis-state; `sudo systemctl`, granted per unit) | — | — | built (2.36) |
| `oasis-traffic.service` | operator | none: the reconciler, while the traffic plugin is installed (its `keep_running`) | 8088 + `/run/oasis-traffic/traffic.sock` | built (2.40); the traffic plugin since 2.64 |
| `oasis-traffic-sources.service` | operator | none: the reconciler, with the bus | — | built (2.40): the plugins' traffic sources and the recorder; the traffic plugin since 2.64 |
| `graywolf.service` | GrayWolf's (its package) | none (an oasis drop-in): the reconciler; runs with nothing connected | 8080 | built (2.42, aprs plugin): set up in its own web UI |
| `oasis-aprs-feed.service` | operator, on the system Python (python3-numpy) | none: the reconciler, while an RTL-SDR or the Pluto is connected to APRS FEED | UDP 7355 to GrayWolf | built (2.42): rtl_fm into GrayWolf, measured; the Pluto through the radio plugin's DSP (2.70); APRS's option FEED (2.69) |
| `oasis-aprs-kiss.service` | operator, on the system Python | none: the reconciler, while a KISS radio (Bluetooth, or an RT-950 on its cable) is connected to APRS RADIO | KISS 8031 (127.0.0.1 only: GrayWolf dials it) | built (2.353, aprs plugin, its option RADIO): the radio's RFCOMM Serial Port (a plain socket, no rfcomm bind) as a loopback KISS port; it adds its own channel and tcp-client KISS interface in GrayWolf through its API (`tnc.py`, ids in `data/aprs/kiss.json`) and switches the interface off when the station stops it |
| `oasis-tnc-draws.service` | operator | none: the reconciler, with a service that runs a chain (Winlink) while it is connected to a DRAWS port | KISS 8001, 8002 (loopback only: Direwolf has no such setting, so the ax25 plugin's `oasis-kiss-guard` refuses them from the LAN) | built (2.108, ax25 plugin): direwolf for both DRAWS ports, its config from tnc.py before each start |
| `oasis-kissbridge@<ch>`, `oasis-kissattach@<ch>` | root | none: the reconciler, with the TNC | — | built (2.108, ax25 plugin): socat KISS to a pty, kissattach: the kernel AX.25 port `drw<ch>` in /etc/ax25/axports (ax25-configure) |
| `oasis-tnc-drapi.service`, `oasis-drapi-bridge`, `oasis-drapi-attach` | operator, root | none: the reconciler, with a service that runs a chain while it is connected to the DRA-Pi | KISS 8011 (loopback only: the KISS guard) | built (2.141, ax25 plugin): direwolf on the DRA-Pi's one port (PTT BCM 12, its carrier LED BCM 16 by DCD), socat to a pty, kissattach: the kernel AX.25 port `dra0` |
| `oasis-btkiss`, `oasis-btkiss-attach` | operator, root | none: the reconciler, with Winlink on a Bluetooth TNC | — | built (2.109, ax25 plugin): the radio's RFCOMM Serial Port as a pty (a plain socket, no rfcomm bind), kissattach: the kernel AX.25 port `btk` |
| `oasis-serkiss`, `oasis-serkiss-attach` | operator, root | none: the reconciler, with Winlink on a KISS radio's USB serial cable (the first alone with APRS RADIO) | 4540 (127.0.0.1 only: a small rigctld, Pat's tuning of an RT-950); `/run/oasis-serkiss/kiss` (the pty), `/run/oasis-serkiss/aprs` (APRS's frames, 0600) | built (2.370; 2.371 APRS and Winlink in turn on an RT-950 in Hybrid mode, `ax25.radio` retained): the cable's port (by its USB socket, 115200) as a pty that stays while the cable is gone; only well-formed frames pass from the radio; kissattach: the kernel AX.25 port `ser`. Its ways of working: part 3 |
| `oasis-nwr.service` | operator, on the system Python (python3-numpy) | none: the reconciler, while an RTL-SDR or the Pluto is connected to NWR | 8089 (0.0.0.0: a channel's audio straight to the browser, GET only, this host's pages); `/run/oasis-nwr/same.sock` for the NWR source | built (2.59, nwr plugin): the weather watch; WEATHER is its panel; listening since 2.135 |
| `oasis-bench.service` | operator | none: the reconciler, while the bench plugin is installed (its `keep_running`) | 8093 (0.0.0.0: the bench panel hears what TUNE's direwolf hears; GET only). Answers on oasis-state (`bench.start`, `bench.stop`, `bench.set`, `bench.keepalive`, `bench.identify`; publishes `bench.run`; calls `set_tuner`: a free RTL-SDR's tuner chip, kept on its device row) | built (2.70-2.78, bench plugin): SWEEP, TUNE and CALIBRATE on a free RTL-SDR or the Pluto (never a held one); BENCH is its panel, full (the whole board) with its own side column (2026-10-08). TUNE (2.208): every DCD direwolf started on (`-d o`), decoded or not, with OASIS's why from the tones over the hiss of each 0.1 s block; LISTEN on :8093 |
| `oasis-cat@<slot>.service` | operator, on the system Python | none: the reconciler, one per radio connected to CAT in STATION (`cat@<device>`, its slot 0..7 in `assignment_service.slot`, 2.231); first of the two | 8094 + slot (0.0.0.0: the console reads the radio's state straight from it; POST /control from loopback only, with no Origin) | built (2.212; 2.214 the sharer; 2.231 one per radio; 2.235 a radio on a DigiRig): owns the radio's CAT port (named by the plugin's udev rule) and gives rigctld a pty at /run/oasis-cat/<slot>/civ; an Icom's CI-V routed by address (E0 rigctld's, E1 its own, the scope's frames kept), any other radio's bytes passed through; RTS and DTR lowered at open, rigctld's PTT turned into RTS for a model keyed by RTS (2.236); the radio's one poller; the model from configuration/cat/cat.json; /etc/default/oasis-cat-<slot> from cat-configure. RADIO (the cat plugin's panel) reads it |
| `oasis-tnc-cat@<slot>.service`, `oasis-cat-kiss@<slot>`, `oasis-cat-attach@<slot>` | operator, root | none: the reconciler, with a service that runs a chain while it is connected to a CAT radio's audio (WAITING FOR CAT until its CAT runs); with CAT the hold refuses a start while oasis-cat is down, and the TNC stops with its rigctld (PartOf; no Requisite since 2.252) | KISS 8021 + slot (loopback only: the KISS guard) | built (2.221, cat plugin): direwolf on the radio's shared capture (a DigiRig's card by number, its RX gain and TX level set first) keyed through rigctld; before it, oasis-cat holds the radio's mode for Winlink, and on an IC-705 puts it in FM-D (DATA MOD USB) and puts back what it found after; socat to a pty, kissattach: the kernel AX.25 port `cat<slot>`. **An HT on a DigiRig with no radio chosen (2.252):** no CAT to wait for, Direwolf keys the DigiRig's own RTS or DTR (its `ptt`), no hold, the operator tunes the HT; on the air under 5 W (above it, the HT's RF dropped the DigiRig's USB mid-transmission and left it keyed: the HT's time-out timer is the backstop). With the RMS gateway beside Pat (2.227), oasis-cat rests the radio on the gateway's frequency, returns it there 10 s after a session, and answers NG to a retune while the gateway has a session |
| `oasis-rigctld@<slot>.service` | operator (dialout) | none: the reconciler, after its oasis-cat (BindsTo it) | 4532 + slot (127.0.0.1 only: rigctld can key the radio) | built (2.212; 2.214 on oasis-cat's pty): Hamlib's rigctld (4.7.2 from trixie-backports on Debian, 2.234.7); Direwolf's PTT and Pat's retune go through it (2.221) |
| `oasis-receiver.service` | operator, on the system Python (python3-numpy) | none: the reconciler, while an RTL-SDR or the Pluto is connected to the receiver | 8090 (0.0.0.0: the browser reads the spectrum and audio streams directly) | built (2.48, receiver plugin): old oasis's receiver, the MONITOR panel (id `sigint`; RADIO until 2.232, SIGINT until 2.253.6). The `/monitor` watch (MON, 2.230): every memory inside the window measured over the noise each block, its last 180 s kept a second at a time, streamed on `/monitor` (NDJSON) with MON's marks. One scale (2.240): the squelch, SIGNAL and MON in dB over the noise (remembered, `data/receiver/receiver-settings.json`); dBFS is GAIN's alone, OVERLOAD by the samples on the rail; AUTO gain on the Pluto is OASIS's (2.242, radio/autogain.py) |
| `oasis-dmr.service` | operator, on the system Python (standard library) | kept running by the reconciler while the receiver.dmr option is installed (an option's `keep_running`) | 8085 (0.0.0.0: the browser reads the voice and the calls directly; no POST) | built (2.267, receiver plugin): follows oasis-receiver's mode; in DMR runs DSD-FME (built by the option from pinned sources into `/usr/local/lib/oasis-dmr/`, mbelib linked in, `nice`) on the receiver's `/audio`, its voice on stdout (8 kHz, slot 1 left, slot 2 right); calls from its console, the colour code by majority, one over joined across 2 s; names from `user/dmr/` once per call |
| `oasis-scribe.service` | operator, on the system Python (numpy) | kept running by the reconciler while the receiver.scribe option is installed (`keep_running`) | 8086 (0.0.0.0: the browser reads the lines; POST from loopback only, without an Origin) | built (2.269, receiver plugin): writes only after START (off at first; until STOP or a reboot); follows oasis-receiver's squelch, dial and mode; in any mode but DMR reads `/audio`, cuts a transmission at breaths into pieces under 30 s (`scribe_cut.py`) and writes each with Whistle (`/usr/local/lib/oasis-scribe/needle`, pinned download, `nice`, one at a time); text only, never the audio |
| `oasis-satellites.service` | operator, on the system Python (python3-numpy, python3-sgp4) | none: the reconciler, while an RTL-SDR or the Pluto is connected to SATELLITES (the satellites plugin's listen option) | 8092 (0.0.0.0: the page reads /status and /audio directly; control only from loopback, through oasis-web) | built (2.164, satellites.listen): listening to a pass, the Doppler followed at 10 Hz with the radio library's engine; recordings in data/satellites/recordings/, the trims in data/satellites/trim.json. What a downlink carries is decoded while its LIVE is on (2.198-2.199): packets by a direwolf child (BENCH's config: no audio device, AGW and KISS 0), in memory, in /status; SSTV pictures (sstv.py), saved in data/user/satellites. /audiospec (the waterfall, NDJSON) and /sstv.png read by the page directly |
| `oasis-satpredict.service` | operator, on the system Python (python3-sgp4) | none: the reconciler, while the satellites plugin is installed (its `keep_running`) | 8091 (0.0.0.0: the satellites page reads passes and positions directly; GET only, this host's pages) | built (2.111, satellites plugin): the one propagator; the roster and settings in data/satellites/ |
| `oasis-rgb-fan.service` | operator, on the system Python (python3-smbus, python3-pil) | none: the reconciler, while the rgb_cooling_hat plugin is installed (its `keep_running`) | none (i2c-1: the HAT's controller at 0x0d, the OLED at 0x3c) | built (2.154, rgb_cooling_hat plugin): the Yahboom HAT's fan by temperature, its LEDs, its OLED; each part fails on its own (2.159) |
| `oasis-ep0152.service` | operator, on the system Python (python3-smbus, python3-pil, python3-libgpiod) | none: the reconciler, while the ep0152 plugin is installed (its `keep_running`) | none (GPIO 19, 13, 6, 5: the LEDs; the OLED at 0x3c) | built (2.159, ep0152 plugin): the 52Pi EP-0152's LEDs and OLED; its fan is the kernel's (pwm-gpio-fan on GPIO 14 since 2.160), never the daemon's |
| `pat.service` | operator (ours; Pat's package ships only `pat@.service`) | none: the reconciler, while the winlink plugin is installed; runs with nothing connected (telnet) | 8082 (0.0.0.0: Pat's gate, `gate.py`, the unit's main process; the WINLINK panel frames Pat's UI through it), 8102 (Pat itself, loopback only); its UI files from oasis-web (`/winlink/patui/dist/`, Pat's `PAT_WEB_DEV_ADDR`) | built (2.90, winlink plugin): Pat over telnet; its config generated from data/ before each start; `winlink.link` (internet, from NetworkManager) published by the plugin's provider in oasis-detect, which also follows the TNC's journal for Direwolf's level (`winlink.rx`), runs the dBFS meter while the card keeps it alive (`winlink.meter` → `winlink.audio`) sends the test frame (`winlink.test_transmit`, to Direwolf's KISS port) and follows Pat's event log (`~/.local/state/pat/eventlog.json`) for a logged `winlink.session` per session |
| `oasis-rmsgw.service` | root (ax25d); rmsgw per connection as the `rmsgw` user | none: the reconciler, while the gateway is connected to a radio port (with the port's chain, before it; a chain restart restarts a co-tenant on it, why `cotenant`) | — (the kernel AX.25 port; rmsgw telnets each session to a Winlink CMS, cms.winlink.org:8772) | built (2.114, rmsgw plugin): ax25d on its own /etc/ax25/oasis-ax25d.conf answering the gateway's callsign; rmsgw built from its pinned source at install; its files from rmsgw-configure before each start; each session a logged `rmsgw.session` from the plugin's provider in oasis-detect (the journal) |
| `oasis-clock-floor.timer` / `.service` | root | the timer: hourly (oneshot) | — | built (gps plugin): touches systemd's boot-time clock floor, only while chrony is synchronised |
| `oasis-draws-mixer.service`, `oasis-drapi-mixer.service` | root | none: udev, when the card first appears (oneshot, a stamp) | — | built (draws, drapi plugins): the codec's mixer baseline once, stored with alsactl |
| `dump1090-fa`, `gpsd`, `chrony` | their packages' | theirs | 30003 (SBS), gpsd's 2947 | configured by the adsb and gps plugins (our files only); the reconciler runs dump1090-fa, never gpsd. A CAT radio's GPS reaches gpsd by the cat plugin's udev rule (gpsdctl@, as /dev/oasis-cat-gps); chrony counts it only when it is alone |
| the station's own screen | operator (the desktop session) | none: `/usr/local/bin/oasis-kiosk` or `oasis-dashboard` from labwc's autostart (else XDG), one or the other | — | built (`common/screen.py`; the kiosk plugin, the dashboard plugin since 2.248): waits for oasis-web, the speaker to 100 %, Chromium full screen on `/plugins/kiosk/` or the dashboard at `:8083/` |
| `oasis-screen2` (user unit, transient) | operator (the desktop user's systemd manager) | none: oasis-web, when the kiosk's SCREEN key is pressed (`systemd-run --user`, `POST /api/kiosk/screen`); stopped by the key or when the second monitor is unplugged | — | built (2.324, kiosk plugin, `plugins/kiosk/screen2.py`): a second Chromium (its own profile, `--class=oasis-screen2`) at `:8083/?listen` on the output that is not the kiosk's (the built-in DSI panel when there is one, else the one at 0,0; the kiosk's launcher puts its window on the panel by a labwc rule, 2.328.1); its labwc window rule in `~/.config/labwc/rc.xml` between OASIS's markers, taken out when the kiosk is removed |
| `oasis-rmsgw-aci.timer` / `.service` | root (rmsgw-aci, a root-owned copy) | the timer: hourly while the reconciler keeps it with the gateway (oneshot) | — (HTTPS out to api.winlink.org, only while NetworkManager says the internet is up) | built (2.114, rmsgw plugin): the channel, the version and, when it changed, the sysop record listed on winlink.org |

## Ports

| port | owner |
|---|---|
| 7355/udp | the APRS feed's audio into GrayWolf's SDR UDP input (localhost) |
| 7681 | oasis-webssh (ttyd) |
| 8001, 8002 | Direwolf's KISS for the DRAWS's two ports (loopback only: the KISS guard) |
| 8011 | Direwolf's KISS for the DRA-Pi (loopback only: the KISS guard) |
| 8031 | oasis-aprs-kiss: a KISS radio's link for GrayWolf (127.0.0.1 only, bound so by the daemon) |
| 8080 | GrayWolf's web UI and management API (framed by `/services/frame/?card=gw`) |
| 8082 | Pat's gate (winlink plugin, `gate.py`): the only door to Pat's web UI and API, framed by the WINLINK panel |
| 8083 | oasis-web |
| 8084 | **never**: the drift trap (a busy 8083 once pushed the server here and stranded the dashboard) |
| 8085 | oasis-dmr (the receiver.dmr option): DMR's decoded voice and calls straight to the browser; no POST |
| 8086 | oasis-scribe (the receiver.scribe option): MONITOR's dial as text straight to the browser; POST from loopback only |
| 8087 | oasis-state (SSE for browsers) |
| 8088 | **oasis-traffic** (SSE for TRAFFIC). Old oasis's rtl_433 had it: rtl_433 needs another port when it is ported |
| 8089 | oasis-nwr: a weather channel's audio straight to the browser (old oasis's NWR port) |
| 8090 | oasis-receiver: control from oasis-web (loopback), spectrum and audio straight to the browser |
| 8091 | oasis-satpredict: the satellites page reads passes, positions and tracks straight from it |
| 8092 | oasis-satellites: the satellites page reads the listener's state and its audio straight from it |
| 8093 | oasis-bench: what TUNE's direwolf hears, straight to the browser |
| 8094-8101 | oasis-cat@0..7: each CAT radio's state, audio and scope straight to the console (8094 + its slot) |
| 8102 | Pat itself (127.0.0.1 only): its gate and oasis-web reach it |
| 4532-4539 | oasis-rigctld@0..7 (127.0.0.1 only): Hamlib's CAT for each radio, Direwolf's PTT and Pat's retune |
| 4540 | oasis-serkiss (127.0.0.1 only): the rigctld Pat tunes an RT-950 through, and the station's own questions to it |
| 8021-8028 | the CAT radio chain's KISS port (8021 + slot; loopback only: the KISS guard) |
| 30002, 30003, 30005 | dump1090-fa's raw, SBS and Beast outputs (read-only); the ADS-B source reads 30003. Its inputs (30001, 30004, 30104) are closed: adsb-configure writes them 0 |
| 30431 | the Pluto's IIO server (on the radio), probed by oasis-detect |

## The operator scripts

Run by hand, not units: `install` (`--clean`, `--restore`), `backup`,
`run-portable`, and the stick's builder on another machine
(`src/scripts/create-oasis-offline`).

- **run-portable** (2.146) runs on any computer from the stick: the launcher
  unpacks the stick's Python for that system into a temporary folder (removed
  at the end), and `cli/portable.py` serves oasis-web under waitress on
  127.0.0.1:8083 in portable mode (`common/portable.py`): no services, no
  oasis-state, no job; the data in the stick's `portable/`, the operator's
  files read from its `user/`.

- **backup** (2.143) says what it will stop and copy and asks; under sudo it stops
  every `oasis-*` unit and every unit a plugin runs (never the web terminal),
  checkpoints each database **as its owner** (2.145.3), copies `data/` and what
  plugins declare outside it (manifest `backup`: GrayWolf's, Pat's mailbox) to
  `<drive>/oasis-station/backup/<date-time>/`, reads every file back against its
  sha256 (`backup.json`), and starts again what it stopped.
- **install --restore** checks a backup's every file, adopts its `data/` (not the
  installer's queue), queues every selected feature's install on the root worker
  in need order, and puts the plugins' outside files back with their owners.
- **The stick**: the release (`src/`, `MANIFEST.json`), `bundle/` (wheels, ttyd,
  an apt repository per distribution, pinned downloads, prebuilt files: the FCC
  database, the satellite roster), `user/` (the operator's files, never wiped by
  a rebuild) and `backup/` (never touched).

## Agreed, not built

Decided in CLAUDE.md, with no code yet: nothing above draws them. Each is its
own branch; the one that builds it moves it into the map.

| what | where it will live | decided in | today |
|---|---|---|---|
| **ATTENDED** (log in / log out, the 60-minute Winlink automation window) | oasis-state owns the state and the timer | decision 15; P2 | a transmitting service is PAUSED until an operator starts it in this boot (`service_intent`); there is no log in, no greyed screens, no timer |
| **A safety CANCEL only from an ATTENDED operator** | oasis-safety, asking nothing of oasis-state | Safety service | any browser may cancel (`api_safety.py`, `safety/__main__.py` say so) |
| **PTT held 180 s: a warning** | oasis-safety, reading the PTT line itself | Safety service, hazards | not read; a DigiRig the USB bus has lost cannot be read or unkeyed at all (2026-10-19): the radio's own time-out timer is the backstop |
| **Editing the safety thresholds** | root-only, its interface to come | Safety service | `safety_threshold` is seeded at install and only read |
| **Winlink over telnet in portable** (Linux and Windows) | `cli/portable.py`, Pat pinned on the stick | Portable mode, P3 | portable has no Winlink |
| **Satellites:** auto-record, the DRAWS path, APT's wide filter, an APRS downlink's packets; the horizon editor (trees, by hand) is P2; no MapLibre map (dropped 2026-10-13) | the satellites plugin | Satellites | not built |
| **The RTCs:** Witty Pi 3, BigTreeTech, Pi 5 clock battery charging | a plugin each | `configuration/core/future.json` | listed in Setup as FUTURE RELEASE |
| **Pat and the RMS gateway on one port, on the air** | the cat plugin (built 2.227: the radio returns to the gateway's frequency, a retune refused in its session) | Winlink, P3 | built and unit-tested, not tried on the air; the gateway on a DigiRig waits for a re-test |
| **The radios on a DigiRig** (TM-V71A, FT-817D under CAT) | the cat plugin (`configuration/cat/cat.json`) | CAT, P2 | the IC-7000 and the FT-857D work (2.252.3); the TM-V71A's DigiRig lead is the wrong cable (2026-10-19, a replacement asked for), it works on audio alone; the FT-817D not tried |
| **dump1090-fa for Ubuntu x86** on the stick | built on the EOC NUC | Repo structure, the offline USB | ADS-B is arm64 offline; Debian x86 stays online-only |

## Rules this map keeps visible

- **Browsers never hold a gunicorn thread open.** Long-lived streams go to
  oasis-state (#7).
- **Root processes never write `state.db`.** A root-created SQLite file would
  lock the operator out of their own data. (backup, under sudo, checkpoints each
  database as its owner since 2.145.3; the root worker only reads it.)
- **Safety does not depend on oasis-state.** It reads hardware directly and
  publishes; it never waits for an answer (#8).
- **One starter.** Only the reconciler starts, stops or restarts oasis services
  (#15). It runs inside oasis-state (`state/reconciler.py`); its rules are
  `common/reconcile.py`.
- **Health on one bus, content on the other.** A service's state and flow go on
  oasis-state; what it hears goes on oasis-traffic. Neither bus carries the
  other's.
- **Nothing on the traffic bus is stored by the bus.** History is the
  recorder's (beside the sources, before the bus), written in batches, never a
  file per update.
- **No polling for content.** A source listens to its decoder's own stream
  (dump1090-fa's SBS); only absences are timed (gone after 5 min unheard).
