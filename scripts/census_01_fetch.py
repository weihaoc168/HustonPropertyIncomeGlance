"""census_01_fetch.py - download ACS 5-year tables from the keyless Census Reporter API.

Usage:
    python -I census_01_fetch.py <raw_dir> [release]

Writes one raw JSON response per API call into <raw_dir> (which should hold nothing
but these downloads). Aggregate public statistics only (ZCTA and county level).

release is a Census Reporter release id such as acs2024_5yr. With it, every call asks for that
release and stops if another one answers. Without it, the newest release is used.

Geographies:
    860|05000US48201  = every ZIP Code Tabulation Area in Harris County, Texas
    05000US48201      = Harris County itself
"""
import json
import sys
import time
from pathlib import Path

import requests

BASE = "https://api.censusreporter.org/1.0/data/show/"
UA = "acs-aggregate-fetch/1.0 (python-requests)"
GEO_ZCTA_AND_COUNTY = "860|05000US48201,05000US48201"
GEO_COUNTY = "05000US48201"

# (output file stem, table ids, geo ids) - a few tables per call, one call at a time
CALLS = [
    ("cr_B01003_B19013_B19001", ["B01003", "B19013", "B19001"], GEO_ZCTA_AND_COUNTY),
    ("cr_B25003_B25077", ["B25003", "B25077"], GEO_ZCTA_AND_COUNTY),
    ("cr_B25103_B25064", ["B25103", "B25064"], GEO_ZCTA_AND_COUNTY),
    ("cr_C24010", ["C24010"], GEO_ZCTA_AND_COUNTY),
    ("cr_B24011_county", ["B24011"], GEO_COUNTY),
]


def fetch(table_ids, geo_ids, release="latest"):
    params = {"table_ids": ",".join(table_ids), "geo_ids": geo_ids}
    last = None
    for attempt in range(3):
        try:
            r = requests.get(BASE + release, params=params, headers={"User-Agent": UA}, timeout=60)
            if r.status_code == 200:
                return r
            last = "HTTP %s: %s" % (r.status_code, r.text[:200])
        except requests.RequestException as exc:  # network error -> retry
            last = repr(exc)
        time.sleep(3 * (attempt + 1))
    raise SystemExit("FAILED %s %s -> %s" % (table_ids, geo_ids, last))


def main():
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    raw_dir = Path(sys.argv[1])
    raw_dir.mkdir(parents=True, exist_ok=True)
    release = asked = sys.argv[2] if len(sys.argv) == 3 else "latest"
    for i, (stem, tables, geos) in enumerate(CALLS):
        if i:
            time.sleep(1.5)  # be polite: one call at a time, pause between calls
        # "latest" resolves to the newest release that covers every requested geography.
        # With ZCTAs in the request that is the 5-year release; a county-only request
        # would resolve to the 1-year release instead. So the county-only call is pinned
        # to the release id returned by the ZCTA calls (e.g. acs2024_5yr) to keep
        # everything on the same 5-year vintage.
        r = fetch(tables, geos, release if geos == GEO_COUNTY else asked)
        out = raw_dir / (stem + ".json")
        out.write_bytes(r.content)
        d = json.loads(r.content.decode("utf-8"))
        if geos != GEO_COUNTY:
            if release not in ("latest", d["release"]["id"]):
                raise SystemExit("release changed between calls: %s vs %s" % (release, d["release"]["id"]))
            release = d["release"]["id"]
        elif d["release"]["id"] != release:
            raise SystemExit("county call returned %s, expected %s" % (d["release"]["id"], release))
        print("%-28s %8d bytes  release=%s  geos=%d  tables=%s  url=%s" % (
            out.name, len(r.content), d["release"]["name"], len(d["data"]),
            ",".join(sorted(d["tables"])), r.url))


if __name__ == "__main__":
    main()
