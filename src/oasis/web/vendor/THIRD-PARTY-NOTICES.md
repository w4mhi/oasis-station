# Third-party notices: web/vendor/

What core's map engine ships that OASIS did not write, and the terms each
carries. Every file is byte-identical to old oasis's `maps/mapengine/` copy
(SHA-256 below). Nothing here is legal advice.

## MapLibre GL JS 4.7.1

| | |
|---|---|
| Files | `maplibre-gl.js` (sha256 `be9633c4d870e26fb37f1cfe5c5a77181667114003ea16207ac7850d8da8add1`), `maplibre-gl.css` (`576b085fdd9487a65a19215328c1e086c07ce5bf6da09b666b3806d3d008dae9`) |
| Upstream | https://github.com/maplibre/maplibre-gl-js, release v4.7.1 (`dist/`); old oasis fetched them from `cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/` (its docs/SETUP.md) |
| Licence | **BSD-3-Clause**, stated in the file's own header: "@license 3-Clause BSD. Full text of license: https://github.com/maplibre/maplibre-gl-js/blob/v4.7.1/LICENSE.txt". The LICENSE.txt also carries Mapbox's BSD-3-Clause notice for the code MapLibre forked from mapbox-gl-js 1.x ("Contains code from mapbox-gl-js v1.13 and earlier ... Copyright (c) 2020, Mapbox"; read in the v4.7.1 LICENSE.txt, 2026-10-07). Both files are byte-identical to the release on `unpkg.com/maplibre-gl@4.7.1/dist/` (checked 2026-10-07). |

## pmtiles.js 3.2.1

| | |
|---|---|
| File | `pmtiles.js` (sha256 `367c19f8936d1d6c1b1820b0dee053f793fc29277655c3e471f5ed4d37b5f045`) |
| Version | **3.2.1**, from old oasis's docs/SETUP.md, which fetched `https://unpkg.com/pmtiles@3.2.1/dist/pmtiles.js`. The file carries no version string of its own; it is byte-identical to `unpkg.com/pmtiles@3.2.1/dist/pmtiles.js` (checked 2026-10-07). |
| Upstream | https://github.com/protomaps/PMTiles (`js/`), by Protomaps LLC |
| Licence | **BSD-3-Clause**: the 3.2.1 package's own `package.json` ("license": "BSD-3-Clause") and upstream's LICENSE (BSD-3 for the reference implementations; the PMTiles specification public domain / CC0), read 2026-10-07. The file itself has no licence header. |

## Open Sans Regular glyphs

| | |
|---|---|
| Files | `fonts/Open Sans Regular/*.pbf`: MapLibre/Mapbox SDF glyph ranges, the 15 of 256 in which Open Sans has glyphs (Latin, Latin extended, Greek, Cyrillic, Armenian, Latin Extended Additional, general punctuation, letterlike, maths, box drawing, ligatures, specials) |
| Upstream | **openmaptiles/fonts**, branch `gh-pages`, `Open Sans Regular/` (https://github.com/openmaptiles/fonts), built from the Open Sans typeface by Steve Matteson (Ascender / Google). The four ranges old oasis vendored (0-1023) are byte-identical to that branch (checked 2026-10-07); the other eleven were fetched from it the same day. |
| Licence | **Apache License 2.0**: openmaptiles/fonts ships Open Sans with `open-sans/LICENSE.txt`, the Apache License 2.0 (checked 2026-10-07). |
| Not shipped | The other 241 ranges, where Open Sans has no glyph. The server answers them with an empty range (`/vendor/fonts/<font>/<range>.pbf`, api_maps.py), byte-identical to upstream's own empty files, never a 404: MapLibre drops a whole tile when a range is missing. |

| File | sha256 |
|---|---|
| `0-255.pbf` | `0c8bdb284f2ad6f69bbb434a0208393f3a517bc8bf7ed1eccc4ac4791ebbcbfe` |
| `256-511.pbf` | `9962ad38d064edbeb226a6c7dcf1d58e7678508a805f980d2fe81bb3178ba68a` |
| `512-767.pbf` | `2a7c191141c66e209d08d834df530a06a234224d48ae97d69f1bde1b1b5db404` |
| `768-1023.pbf` | `fea6a1c8e1be55d9725520627b108d425723b2dc189b7dddfe56abd7d8238ea9` |
| `1024-1279.pbf` | `36d60967995aa49522f4c6466550ef75c0c7255fa5ee414b928db238a4d97e86` |
| `1280-1535.pbf` | `bf08ae34d3af2fd63a8dae2b7e8749156bf291b33fbf386bd77028de96665d65` |
| `7680-7935.pbf` | `d83e773d45d475f5ffd25917cd8735450586bc9d42a53fb54ccce5618241d976` |
| `7936-8191.pbf` | `00aff42fa3fa7fcbeee0fd25e624e703ce992e1697c8eb127dfd9c3e7c4abee8` |
| `8192-8447.pbf` | `a57611157f0597b267ef36eb07ce5a41dddcc3b2f3b5b85779108b7bb48b1cde` |
| `8448-8703.pbf` | `aafd5cae68819f66b84bcef46e5df7fdf3a78e9661e87a3d4a305e8a4ba9aa49` |
| `8704-8959.pbf` | `b91184e62356f3fdc5b8d8621a198fbad26763547993cac9c810973154851178` |
| `9472-9727.pbf` | `abb2dc8d12ed07bb9b06b182b116e3c56cbcb0dad35a9dd6622f211cca6187a6` |
| `64256-64511.pbf` | `1e11eb24f8c3008e84d96b3a52475614003912010b2a94ceb9bc999228c02abc` |
| `65024-65279.pbf` | `4a8cda576e7f10a063b984265d0055c3e3a4459c59cb50d0579bad71de31b33c` |
| `65280-65535.pbf` | `0e5a065c67386d92e3408e3bf8c97dcf9b91ebe464bcfbe5c397beff57f11031` |


## IBM Plex Mono

| | |
|---|---|
| Files | `fonts/ibm-plex-mono/plex-mono-{400,500,600,700}-{latin,latin-ext}.woff2` (the latin and latin-ext subsets: English and Romanian), `fonts/ibm-plex-mono/OFL.txt` |
| sha256 | 400 latin `c36f509c0a8f9f85f29cb44bc8701d8a9e0b14c499e77a884f789ead7093a7ac`, latin-ext `f1050dc5317b43434c0aeda599d4624c774ffc162e87a8cf204b949b6a85816d`; 500 latin `a76f53ca6612e7b3828eec2311098675b7f9849ae4169a8bcef6302aec02a6c0`, latin-ext `77f03e26f981c582bdba3a7abed4baa2d3149211c01366bb3ab3ba7622ec4ae5`; 600 latin `ad4580d8cb4b5f627c2d18457656732f7f7b070f7837fbc380e08054157e6f6c`, latin-ext `1b6b18fd0fd240bc6d5850f4df621484722d4b5d3650ebdd1e3a8bbd81c75854`; 700 latin `9e1455e6e9c5866f607e464fffb7855486dcf575b7e69b83a3d234e587fce41b`, latin-ext `099842414ddad0cb366cf984641b14e75c01a2c6e3f42fa13a6e89d1f4c3fc20` |
| Upstream | IBM Plex (https://github.com/IBM/plex), by IBM Corp.; these files as Google Fonts serves them (`fonts.gstatic.com/s/ibmplexmono/v20/`, fetched 2026-10-08), named here by weight and subset. Served by the station, never fetched by a page: the station works offline and its CSP allows only itself. |
| Licence | **SIL Open Font License 1.1**, with the Reserved Font Name "Plex": `OFL.txt` beside the files (google/fonts `ofl/ibmplexmono/OFL.txt`, fetched 2026-10-08). |
