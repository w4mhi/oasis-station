# Third-party notices: satellites plugin

What the satellites plugin ships or fetches that OASIS did not write, and the
terms each carries. Nothing here is legal advice.

## Natural Earth 110m countries

| | |
|---|---|
| File | `configuration/satellites/world.json`: every country's rings, to 0.01 degree, built by `tools-dev/build-world-map` |
| Used for | The satellites page's world map (`/api/satellites/world`) |
| Upstream | Natural Earth v5.1.2, `geojson/ne_110m_admin_0_countries.geojson` from https://github.com/nvkelso/natural-earth-vector (sha256 `6866c877d39cba9c357620878839b336d569f8c662d3cfab4cb1dbe2d39c977f`, checked by the build tool) |
| Licence | **Public domain** ("All versions of Natural Earth raster + vector map data found on this website are in the public domain", the repository's LICENSE.md, read 2026-10-07) |

## Fetched when the operator builds the horizon mask, not shipped

| Source | What | Terms |
|---|---|---|
| AWS Terrain Tiles (https://registry.opendata.aws/terrain-tiles/, the `elevation-tiles-prod` bucket, terrarium PNGs) | ground elevation round the station, kept in data/satellites/terrain/ | open data from several sources (USGS 3DEP and SRTM among them) under their own terms; the registry asks that the sources be credited (UNVERIFIED in detail: not re-read 2026-10-11). The page credits them under the mask |

## Fetched at install and REFRESH, not shipped

| Source | What | Terms |
|---|---|---|
| SatNOGS DB (https://db.satnogs.org, Libre Space Foundation) | satellites and transmitters (API) | the DB's data is CC BY-SA 4.0 (UNVERIFIED for this use: not re-read 2026-10-07); stored on the station only, in data/satellites/roster.json |
| CelesTrak (https://celestrak.org) | orbital elements (GP data, TLE format) | freely available; CelesTrak asks for no more than one download per update (about every 2 hours) |
