# Third-party notices: US country pack

What the US pack ships that OASIS did not write, and the terms each carries.
Nothing here is legal advice.

## pdf-lib 1.17.1

| | |
|---|---|
| File | `web/ics/vendor/pdf-lib.min.js`: byte-identical to `dist/pdf-lib.min.js` of the npm package `pdf-lib@1.17.1` (checked with cmp); exposes the global `PDFLib` |
| Used for | Filling the FEMA ICS 205/213/214/309 AcroForm PDFs in the browser |
| Upstream | https://github.com/Hopding/pdf-lib |
| Licence | MIT. The minified file carries no header for pdf-lib's own code; the terms are the package's `LICENSE.md`, reproduced below. |

Bundled inside that file, and shipped with it (versions and licences from the
dependency packages of `pdf-lib@1.17.1`):

- **tslib 1.14.1** (Microsoft): the file keeps tslib's in-file banner, which is
  the Apache-2.0 text; the 1.14.1 package itself declares 0BSD.
  https://github.com/microsoft/tslib
- **pako 1.0.11**: MIT AND Zlib (Copyright (C) 2014-2017 Vitaly Puzrin and
  Andrei Tuputcyn). https://github.com/nodeca/pako
- **@pdf-lib/standard-fonts 1.0.0** and **@pdf-lib/upng 1.0.1**: MIT.
  https://github.com/Hopding/standard-fonts, https://github.com/Hopding/upng

### pdf-lib licence

```
MIT License

Copyright (c) 2019 Andrew Dillon

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## FEMA ICS forms 205, 213, 214, 309

| | |
|---|---|
| Files | `web/ics/ics-205/ics_forms_205.pdf`, `web/ics/ics-213/ics_forms_213.pdf`, `web/ics/ics-214/ics_forms_214.pdf`, `web/ics/ics-309/ics_forms_309.pdf` |
| Used for | The official fillable templates the pages fill and print; the field instructions on each page are FEMA's wording |
| Source | US Federal Emergency Management Agency, NIMS ICS forms (the ICS Forms Booklet, FEMA 502-2); https://training.fema.gov/emiweb/is/icsresource/icsforms.htm |
| Terms | Works of the US Government, which are not subject to copyright in the United States (17 U.S.C. § 105). The source URL above was not recorded when the files were first taken; it is where FEMA publishes these forms, not proof of where these copies came from. |

The four PDFs are byte-identical to the templates old oasis shipped (there they
were also base64-encoded into `ics2xx-template.js`; that copy is not carried).

## dsame3 0.3.2 (SAME vocabulary) and the US Census Gazetteer

| | |
|---|---|
| File | `configuration/us/same.json` (the pack's, kept with the station's other static JSON): the event, originator, state and area names from dsame3's `defs.py` (US tables only, extracted 2026-10-02; "MWS" named by OASIS), and county positions from the Census Gazetteer counties file |
| Used for | Naming and placing the SAME alerts the nwr plugin decodes |
| Upstream | dsame3: https://github.com/jamieden/dsame3 (from Joseph W. Metcalf's dsame); Gazetteer: https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html |
| Licence | dsame3: ISC, reproduced below. Gazetteer: a US Government work, public domain. |

### dsame3 licence

```
Copyright (c) 2016 Joseph W. Metcalf

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted, provided that the above copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```
