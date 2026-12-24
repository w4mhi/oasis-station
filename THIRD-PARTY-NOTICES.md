# Third-Party Notices

OASIS itself is **MIT licensed**: see [LICENSE](LICENSE). This file inventories
everything else: the software, fonts and data that OASIS 2.x vendors, bundles,
downloads or reads, and the terms each one carries.

It exists because OASIS is offline-first. A normal web app links a CDN and the
licence question stays someone else's; OASIS **redistributes** (into the git
repository, onto the offline USB stick, onto the station's disk), so the
question is ours.

## How to read this

Each entry says **how it ships**, which decides what obligations attach:

| Marker | Meaning |
|---|---|
| **vendored** | Committed to this git repository. Redistributed by anyone who clones it or copies a stick. |
| **bundled** | Not in git. Fetched by `src/scripts/create-oasis-offline` into the stick's `bundle/`. Redistributed by anyone who hands over the stick. |
| **apt** | A Debian/Ubuntu package a feature installs (its manifest's `apt`). Online it comes from the distribution's own archive; the stick carries the `.deb` files with their dependencies (`bundle/apt/`), so the stick redistributes them. |
| **fetched** | Downloaded by the station at install or at run time (or read from a folder another program owns). Not redistributed by us. |
| **not redistributed** | Deliberately kept out: gitignored, and never placed on the stick. |

Licence fields are marked **UNVERIFIED** where the terms could not be
confirmed from the artifact itself, its upstream repository, or a statement in
this repository. That is an honest gap, not a claim that the component is
unlicensed: see [Open questions](#open-questions) at the end. **Nothing here is
legal advice**; if you redistribute OASIS, verify the terms yourself.

Where a part of OASIS has its own notices file beside the files it ships, that
file is the record and this one points to it:

- [`src/oasis/web/vendor/THIRD-PARTY-NOTICES.md`](src/oasis/web/vendor/THIRD-PARTY-NOTICES.md): MapLibre GL JS, pmtiles.js, the Open Sans glyphs, IBM Plex Mono
- [`src/oasis/countries/us/THIRD-PARTY-NOTICES.md`](src/oasis/countries/us/THIRD-PARTY-NOTICES.md): pdf-lib and what it bundles, the FEMA ICS forms, dsame3, the Census Gazetteer
- [`src/oasis/plugins/traffic/THIRD-PARTY-NOTICES.md`](src/oasis/plugins/traffic/THIRD-PARTY-NOTICES.md): the APRS symbol icons
- [`src/oasis/plugins/satellites/THIRD-PARTY-NOTICES.md`](src/oasis/plugins/satellites/THIRD-PARTY-NOTICES.md): Natural Earth, AWS Terrain Tiles, SatNOGS, CelesTrak

---

## 1. Python packages

The base (`pyproject.toml`: Flask, gunicorn) is installed into a venv from the
stick's wheels (`bundle/wheels/<arch>-py<ver>/`), or from PyPI when there is no
bundle. run-portable carries Flask and waitress unpacked once
(`bundle/portable/site/`). Licences below were read from each wheel's
`METADATA` and licence file in the builder's cache (2026-10-18); every wheel
carries its own licence file.

| Component | Used for | Upstream | Licence | Ships |
|---|---|---|---|---|
| Flask 3.1 | The web server oasis-web runs on | https://flask.palletsprojects.com | BSD-3-Clause | bundled |
| Werkzeug | WSGI layer under Flask | https://werkzeug.palletsprojects.com | BSD-3-Clause | bundled |
| Jinja2 | Flask dependency | https://jinja.palletsprojects.com | BSD-3-Clause | bundled |
| MarkupSafe | Jinja2 dependency | https://github.com/pallets/markupsafe | BSD-3-Clause | bundled |
| itsdangerous | Flask dependency | https://github.com/pallets/itsdangerous | BSD-3-Clause | bundled |
| click | Flask dependency | https://click.palletsprojects.com | BSD-3-Clause | bundled |
| blinker | Flask dependency | https://github.com/pallets-eco/blinker | MIT | bundled |
| gunicorn | The station's WSGI server | https://gunicorn.org | MIT | bundled (station only) |
| waitress 3 | run-portable's WSGI server | https://github.com/Pylons/waitress | **ZPL-2.1** (Zope Public License) | bundled (portable only) |
| CPython 3.12 (python-build-standalone) | run-portable's interpreter, one per system (`bundle/python/`) | https://github.com/astral-sh/python-build-standalone | CPython: PSF License (its `LICENSE.txt` travels in the archive). The build scripts are MPL-2.0 (upstream LICENSE). The libraries linked into each build (OpenSSL, SQLite, zlib, Tcl/Tk and others) carry their own terms: UNVERIFIED | bundled |
| pip | Inside the standalone CPython | https://pip.pypa.io | MIT (its licences folder travels in the archive) | bundled, transitive |

The station's other Python libraries are Debian packages (section 4), never
wheels: NumPy, sgp4, onnxruntime, Pillow, smbus, libgpiod, requests.

## 2. Front-end libraries and fonts

OASIS has no build step, so browser libraries and fonts are committed as plain
files.

| Component | Used for | Licence | Ships | Record |
|---|---|---|---|---|
| MapLibre GL JS 4.7.1 | The map engine | BSD-3-Clause (with Mapbox's BSD-3-Clause notice) | vendored | web/vendor notices |
| pmtiles.js 3.2.1 | Range reads of `.pmtiles` maps | BSD-3-Clause | vendored | web/vendor notices |
| Open Sans Regular (SDF glyphs) | Map labels | Apache-2.0 (openmaptiles/fonts) | vendored | web/vendor notices |
| IBM Plex Mono | The station's one face | OFL-1.1, `OFL.txt` beside it | vendored | web/vendor notices |
| Inconsolata | The handbook's monospace | OFL-1.1, `OFL.txt` beside it (`web/static/handbook/fonts/inconsolata/`) | vendored | this file |
| pdf-lib 1.17.1, with tslib, pako, @pdf-lib/standard-fonts and upng inside | Filling the ICS PDFs in the browser | MIT (tslib's Apache-2.0 banner, pako MIT AND Zlib) | vendored (US pack) | US pack notices |

Everything else under `src/oasis/web/`, every panel and every plugin's `web/`
is OASIS's own JavaScript and CSS. The old codebase's satellite.js, Swagger UI,
Roboto Mono and Noto Emoji are not carried.

## 3. Binaries and files fetched by pin

Each is named in a manifest (`downloads`, pinned by version and sha256) or in
`configuration/core/bundle.json`, placed on the stick by the builder, and
fetched from upstream by `ctx.download` when there is no stick.

| Component | Used for | Upstream | Licence | Ships |
|---|---|---|---|---|
| ttyd 1.7.7 | Web SSH on :7681 | https://github.com/tsl0922/ttyd | MIT (upstream LICENSE at tag 1.7.7). The static binary carries no licence text, and embeds xterm.js and libwebsockets (their terms UNVERIFIED) | bundled |
| GrayWolf 0.14.14 (`.deb`) | The APRS engine (:8080) | https://github.com/chrissnell/graywolf | **GPL-2.0** (upstream LICENSE at tag v0.14.14). The `.deb` carries no copyright file | bundled |
| Pat 1.0.0 (`.deb`) | Winlink client and its web UI (:8082) | https://github.com/la5nta/pat | MIT, Copyright (c) 2020 Martin Hebnes Pedersen (LA5NTA): `LICENSE` in the v1.0.0 source archive. The `.deb` carries no copyright file | bundled |
| Pat 1.0.0 source archive | Pat's web files, served by oasis-web | as above | MIT (its `LICENSE` is in the archive) | bundled |
| Winlink Standard Forms 1.1.22.0 | Pat's forms (`api.getpat.io`) | Winlink Development Team, via getpat.io | UNVERIFIED: the zip carries no licence or terms file | bundled |
| rmsgw (commit 3147f01) source | The RMS gateway, built at install | https://github.com/nwdigitalradio/rmsgw | **GPL**: upstream's repository licence is GPL-2.0; the tree holds both `LICENSE` (GPL-2) and `COPYING` (GPL-3), so which version governs is UNVERIFIED | bundled (as source) |
| DSD-FME (commit 587181f) source | MONITOR's DMR decoder (the receiver.dmr option), built on the station at install with mbelib linked in | https://github.com/lwvmobile/dsd-fme | ISC, except its D-STAR files, which are **GPL-2.0**: the binary built is therefore GPL-2.0 | fetched by pin, never bundled: only the station that installs the option builds it |
| mbelib (commit 30dc790) source | The AMBE/IMBE voice decoder DSD-FME links | https://github.com/lwvmobile/mbelib | Licence UNVERIFIED (its permission text not read yet); its notice says the code is for **educational purposes only** and that builds **may be covered by patents** (the AMBE codec's). Setup's description of the DMR option says so | fetched by pin, never bundled, as above |
| flightaware-apt-repository 1.3 (`.deb`) | Adds FlightAware's apt repository (arm64) | https://github.com/flightaware/flightaware-apt-repository | UNVERIFIED: no copyright file, no licence in the repository | bundled |
| piper-tts 1.6.0 (wheel) | The voice's engine, unpacked into `/opt/oasis/speech/lib` | https://github.com/OHF-voice/piper1-gpl | **GPL-3.0-or-later** (wheel METADATA, `COPYING` inside). It contains espeak-ng (`espeakbridge.so`, `espeak-ng-data/`): GPL-3.0+ upstream, UNVERIFIED from the wheel | bundled |
| Jenny, `en_GB-jenny_dioco-medium` (model + config) | The English voice | Dataset https://github.com/dioco-group/jenny-tts-dataset · model https://huggingface.co/rhasspy/piper-voices | **The dataset's own licence, attribution required** (below); not CC-BY | bundled |
| Mihai, `ro_RO-mihai-medium` (model + config) | The Romanian voice | https://huggingface.co/rhasspy/piper-voices | The model card names its dataset CC0 (https://github.com/OHF-Voice/voice-datasets); the model files themselves UNVERIFIED (the piper-voices repository is tagged MIT) | bundled |
| Whistle (`whistle.cact`, commit 7411186) | SCRIBE's speech-to-text model (the receiver.scribe option) | https://huggingface.co/Cactus-Compute/whistle | Apache-2.0 (`LICENSE` in the repository, Cactus Compute) | bundled |
| needle (Cactus Compute, commit d6c7d6a; linux-arm64, linux-x86_64) | The program that runs Whistle; never the pip wrapper (it sends telemetry) | https://huggingface.co/Cactus-Compute/needle3 | Apache-2.0 (`LICENSE` in the repository, Cactus Compute) | bundled |

> ### Jenny attribution
>
> The Jenny dataset's README states the terms: attribution is required in
> software or interfaces that generate audio from it in response to user
> action; **the voice must be called "Jenny", and where at all practical
> "Jenny (Dioco)"**. No attribution is needed for distributed clips;
> commercial use is permitted.
>
> OASIS is such an interface. The credit is discharged in two places: the
> speech installer writes `ATTRIBUTION.txt` beside the voices
> (`plugins/speech/install.py`), and Setup's Speech section names
> "Jenny (Dioco)" (`speech.setup.credit`). Keep both.

## 4. Debian packages

What each feature installs, from its manifest's `apt`. On the stick each comes
with its dependencies (about 270 `.deb` files per distribution: Debian 13 arm64
and amd64, Ubuntu 24.04 amd64), and **every `.deb` carries its own
`/usr/share/doc/<package>/copyright`**, so the notice travels with the file.
The licences below were read from those files in the builder's cache (Debian 13
arm64, 2026-10-18); the dependencies are not listed one by one.

| Package | Feature | Licence (Debian copyright, `Files: *`) |
|---|---|---|
| direwolf | ax25, bench, cat, satellites.listen | **GPL-2+** |
| rtl-sdr | rtl_sdr, bench | **GPL** (header GPL-2.0+, `Files: *` GPL-3+) |
| socat | ax25 | **GPL-2** with OpenSSL exception |
| ax25-tools, libax25 | ax25, rmsgw | **GPL-2**; libax25 LGPL-2.1+ |
| multimon-ng | nwr | **GPL-2.0+** |
| dump1090-fa 11.1 | adsb (FlightAware's repository, arm64) | BSD-3-Clause and **GPL-2+** |
| gpsd | gps | BSD-2-Clause |
| chrony | gps | **GPL-2** |
| libhamlib4t64, libhamlib-utils | cat (4.7.2 from trixie-backports on Debian 13) | LGPL-2.1+ and **GPL-2+** |
| bluez | bluetooth | **GPL-2+** |
| libiio-utils | pluto | LGPL-2.1+ |
| avahi-daemon, libnss-mdns | pluto | LGPL (version 2 or later) |
| alsa-utils | draws, drapi | **GPL-2** |
| i2c-tools, python3-smbus | rgb_cooling_hat, ep0152 | **GPL-2+** |
| python3-pil | rgb_cooling_hat, ep0152 | The PIL licence (Secret Labs AB / Fredrik Lundh) |
| python3-libgpiod | ep0152 | UNVERIFIED (not in the cache read) |
| python3-numpy | radio | BSD-3-Clause |
| python3-sgp4 | satellites | MIT |
| python3-onnxruntime | speech | Expat (MIT) |
| python3-pathvalidate | speech | Expat (MIT) |
| build-essential, autoconf, automake, libtool, pkg-config, libax25-dev, libxml2(-dev), libncurses-dev, python3-requests, python3-packaging, python3-urllib3 | rmsgw (build and run) | each its own; not read one by one (UNVERIFIED here) |
| python3-bleak | victron | MIT (upstream; the Debian copyright not yet read from the cache: UNVERIFIED here) |
| python3-pycryptodome | victron | BSD-2-Clause and public domain (upstream; UNVERIFIED here) |

The victron plugin's Instant Readout decoder (`plugins/victron/decode.py`) is
OASIS's own code, written from the record format victron-ble documents
(https://github.com/keshavdv/victron-ble, **the Unlicense**: public domain); no
file of it is carried.

OASIS also configures, but does not install, what the OS ships: systemd,
NetworkManager, PipeWire, the kernel's overlays (`dtoverlay=` lines only; no
overlay is vendored in 2.x).

### GPL on the stick

Several bundled components are GPL while OASIS is MIT. This is **aggregation,
not derivation**: each runs as its own process or is called through a command
line or a socket, and OASIS links none of them into its own code. But the
GPL's source obligation attaches to **the stick** for anyone who hands one
over: GrayWolf, Piper (and the espeak-ng inside it), dump1090-fa and the GPL
Debian packages above. Their corresponding source is available from each
upstream and, for the Debian packages, from the archives' source packages.
rmsgw is carried as its source already. 2.x has no written offer of its own
yet (old oasis's `overlays/SOURCE.md` covered only its overlays): see the open
questions.

## 5. OASIS's own media

| Component | Used for | Licence | Ships |
|---|---|---|---|
| `plugins/speech/web/jenny-9.mp4`, `jenny-13.mp4` | Jenny's face while she speaks | The maintainer's clips (CHANGELOG 2.178.0); their origin is not recorded in 2.x. Old oasis recorded its `jenny.mp4` as AI-generated (Midjourney, a generic prompt), depicting no real person, OASIS-original and MIT. UNVERIFIED for these two | vendored |
| `web/static/handbook/img/*.png` | Handbook screenshots | OASIS's own screens; those showing a map include OpenStreetMap data (section 6) | vendored |

The face and the Jenny voice share a name only; the voice is Dioco's and
carries the attribution above.

## 6. Data

| Component | Used for | Upstream | Licence | Ships |
|---|---|---|---|---|
| **OpenStreetMap** (vector maps) | Every map's base | https://www.openstreetmap.org, in GrayWolf's OpenMapTiles regions or the operator's `.pmtiles` | **ODbL**: share-alike, credit required | **not redistributed** (`data/maps/` is gitignored; GrayWolf's tiles are GrayWolf's). The map credits `© OpenStreetMap · OpenMapTiles` always (`web/js/map/basemap-style.js`) |
| OpenMapTiles schema | The style the base map draws | https://openmaptiles.org | UNVERIFIED: its own terms, distinct from ODbL | fetched (read from the tiles) |
| **FCC ULS amateur database** | Callsign lookup (US pack) | https://data.fcc.gov/download/pub/uls/complete/l_amat.zip | US Government data: UNVERIFIED terms | fetched at install, and **bundled** prebuilt (`fcc.sqlite`). Never committed: it holds licensees' names and addresses |
| **GeoNames** US postal codes | ZIP to grid in the FCC database | https://download.geonames.org/export/zip/US.zip | **CC BY 4.0**: credit GeoNames (its readme, read 2026-10-18) | fetched, and bundled inside `fcc.sqlite` |
| **SatNOGS DB** | Satellites and transmitters | https://db.satnogs.org | CC BY-SA 4.0, UNVERIFIED for this use | fetched at install and REFRESH; the roster is **bundled** prebuilt (`roster.json`) |
| **CelesTrak** | Orbital elements | https://celestrak.org | UNVERIFIED: freely available, one download per update asked | fetched; inside the bundled roster |
| AWS Terrain Tiles | The satellites horizon mask | https://registry.opendata.aws/terrain-tiles/ | By source (USGS 3DEP, SRTM and others), credit asked: https://github.com/tilezen/joerd/blob/master/docs/attribution.md; UNVERIFIED in detail | fetched when the operator builds the mask |
| Natural Earth 110m countries | The satellites world map | https://www.naturalearthdata.com | Public domain | vendored (derived: `configuration/satellites/world.json`) |
| APRS symbol icons | Station symbols | https://github.com/hessu/aprs-symbols, Heikki Hannikainen, OH7LZB | **CC BY 2.0**: credit required | vendored |
| dsame3 tables and the Census Gazetteer | NWR's SAME names and county positions (US pack) | https://github.com/jamieden/dsame3 · census.gov | ISC (text in the US pack's notices); Gazetteer public domain | vendored (derived: `configuration/us/same.json`) |
| FEMA ICS 205, 213, 214, 309 | The form templates (US pack) | FEMA, ICS Forms Booklet (FEMA 502-2) | US Government works (17 U.S.C. § 105); source URL not recorded when taken | vendored |
| US band plan `us-fcc` | Bands and privileges, the service allocations | 47 CFR via the eCFR (`tools-dev/build-band-plan`) | Public domain (US Government work), recorded per source in the file | vendored (generated) |
| US band plan: voluntary sub-bands | Sub-band uses and calling frequencies | After the ARRL band plan | UNVERIFIED: the frequencies are facts; the wording's provenance is not recorded | vendored (in `us-fcc.json`) |
| RO band plan `ro-ancom` | Romania's plan (RO pack) | Decizia ANCOM nr. 111/2024 (TNABF) | An official act, excluded from copyright (Legea nr. 8/1996, art. 9), recorded in the file | vendored |
| ITU prefixes, quick references, repeater guide, radio cards (`radio-cards.csv`) | Pages under `web/static/` | ITU Article 19 and manufacturers' documentation, not cited | UNVERIFIED | vendored |
| ADS-B airline telephony (seed table in `web/js/adsb.js`) | ICAO code to telephony name | Hand-kept major carriers; the OpenFlights table (ODbL) was never built | facts; UNVERIFIED | vendored |
| Winlink RMS list (`rmslist.json`) | Pat's gateway list | winlink.org, through Pat | UNVERIFIED | fetched by Pat, kept on the station |
| **RepeaterBook** CHIRP export | The US pack's repeater page | https://www.repeaterbook.com | **Not redistributable** (its terms) | not in git: the operator uploads their own into `data/user/repeaterbook/`. **But the stick builder copies the build machine's `data/user/` into the stick's `user/`** (see the open questions) |
| HAMQSL solar report | The solar tool | http://hamqsl.com, as a Winlink attachment the operator asks for | UNVERIFIED | fetched by the operator |
| Radio manuals | The file browser | operator-supplied | the manufacturers' | not in git (`data/user/manuals/`), **but copied to the stick's `user/` like the rest of `data/user/`** |

### Attribution that must stay visible

- **OpenStreetMap (ODbL):** the map's credit is a licence term; never remove it.
- **Jenny (Dioco):** the voice's name, section 3.
- **APRS symbols (CC BY 2.0), GeoNames (CC BY 4.0), SatNOGS (CC BY-SA):**
  credited here and in their notices files.

## 7. Concept and origin credit

- **Jason, KM4ACK**: the *ACK Off-Grid Ham Radio Server*. Based on an idea of
  a fully offline, browser-reached ham toolkit.
  https://github.com/km4ack
- **Gerard, WT0F**: our discussions about APRS, and his good mentorship on
  the subject.
- **smittix**: *intercept*, which inspired the ADS-B feature concept.
  https://github.com/smittix/intercept

### Works with

- **Ferrite** (https://ferritefw.dev/), firmware for the Radtel RT-950 Pro:
  OASIS talks to it over the public KISS protocol and its published link
  protocol, with a client written from that description. None of its code is used or
  shipped here (its licence is PolyForm Noncommercial 1.0.0).

### Who made it

- **Mihai, W4MHI**: design, architecture, test.
- **Claude (Anthropic)**: built with tireless Claude AI.

---

## Open questions

Honesty over tidiness: the items whose terms are **not** settled, listed so a
redistributor can make their own call and so they can be closed over time.

1. **No written offer for the GPL on the stick.** GrayWolf, Piper (with
   espeak-ng), dump1090-fa and the GPL Debian packages are bundled as
   binaries. Either a written offer (old oasis's `overlays/SOURCE.md` pattern)
   or the source packages on the stick would settle it.
2. **Binaries with no licence text beside them:** GrayWolf and Pat (`.deb`
   files with no copyright file), ttyd (a bare static binary, with xterm.js
   and libwebsockets inside), flightaware-apt-repository (no licence found
   anywhere). GrayWolf's GPL-2.0, Pat's MIT and ttyd's MIT were read from
   upstream, not from the artifacts.
3. **rmsgw's GPL version:** the tree carries both GPL-2 and GPL-3 texts.
4. **python-build-standalone's linked libraries:** the install-only archives
   carry CPython's licence but not those of OpenSSL, SQLite, Tcl/Tk and the
   rest linked into them.
5. **Winlink Standard Forms:** no licence or terms in the zip.
6. **The Mihai voice model:** its dataset is CC0 by the model card; the model
   files' own terms are not stated.
7. **Jenny's clips (`jenny-9.mp4`, `jenny-13.mp4`):** their origin is not
   recorded in 2.x; old oasis's record covered only its own `jenny.mp4`.
8. **Reference data:** the radio cards, repeater guide, quick references and
   ITU prefixes cite no source; the US plan's voluntary sub-bands follow the
   ARRL plan with no recorded provenance.
9. **FCC ULS and CelesTrak terms** were not re-read; SatNOGS's CC BY-SA was
   not re-read for this use.
10. **The stick's `user/` carries the builder's own files.** By design
    (the operator's files ride the stick), `create-oasis-offline` copies the
    build machine's `data/user/` into it, RepeaterBook exports and
    manufacturers' manuals included. That is fine for the operator's own
    stick; a stick handed to someone else redistributes them. Clear `user/`
    first, or build from a machine without them.
11. **The Debian packages' dependencies** (about 270 per distribution) are not
    inventoried here one by one; each carries its own copyright file.

Corrections are welcome. If you are the author of something listed here and
the attribution is wrong or missing, say so and it will be fixed.
