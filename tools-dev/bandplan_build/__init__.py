"""The US band plan's builder, run at development time (decided 2026-10-02).

Old oasis built us-fcc.json on the station, fetching the FCC rules every 90
days; the plan changes only when Part 97 is amended. 2.x builds it here, from
the committed eCFR snapshot (or a fresh fetch), and ships the result in the US
pack: src/oasis/configuration/us/band-plans/us-fcc.json. tools-dev/build-band-plan
runs it.

  fcc.py       47 CFR 97.301 / 97.305 (eCFR XML) as band plan entries
  assemble.py  the plan: the FCC's bands and privileges, the curated uses and
               spots (sources/us-amateur.json), the other services RADIO shows
               (sources/us-services.json); validated by oasis.common.band_plan
"""
