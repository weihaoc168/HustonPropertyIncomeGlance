#!/usr/bin/env python3
"""geo_01_download.py - download the raw public Census geography used by the
Houston ZIP map (dataset key "geo").

Usage:
    python -I geo_01_download.py <zip_universe.csv> <raw_dir>

Everything is fetched from keyless, public US Census Bureau services
(TIGERweb REST) plus the keyless Census Reporter API for ACS place
populations.  Responses are saved byte-for-byte into <raw_dir>; nothing else is
written there.  Files that already exist are not downloaded again (delete
them to force a refresh).

Sources
  TIGERweb  https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/
     tigerWMS_Current/MapServer/2   2020 Census ZIP Code Tabulation Areas
     tigerWMS_Current/MapServer/28  Incorporated Places
     tigerWMS_Current/MapServer/30  Census Designated Places
     tigerWMS_Current/MapServer/82  Counties
     Transportation/MapServer/2     Primary Roads (MTFCC S1100)
     Transportation/MapServer/6     Secondary Roads (MTFCC S1200)
     Transportation/MapServer/8     Local Roads (only S1400 records named as one of the mapped highways)
     Hydro/MapServer/1              Areal Hydrography
  Census Reporter  https://api.censusreporter.org/1.0/data/show/latest
     table B01003 (total population) for all places in/touching Harris County
"""
import csv
import json
import os
import sys
import time

import requests

UA = "Mozilla/5.0 (compatible; public-data-fetch/1.0)"
TW = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb"
CR = "https://api.censusreporter.org/1.0/data/show/latest"

# Download envelope for roads and water: generous box around the Houston ZIPs.
# The build step clips to the real ZIP bounding box (plus a small pad).
ENVELOPE = (-96.45, 29.05, -94.45, 30.60)

# TIGER NAME values of the highways drawn on the map (same list as ROADS in
# geo_02_build.py); used to pull their few local-road-coded stretches.
HIGHWAY_NAMES = [
    "I- 10", "I- 45", "I- 69", "US Hwy 59", "I- 610",
    "State Loop 8", "Beltway 8", "S Sam Houston Pkwy E", "S Sam Houston Pkwy W", "Beltway 8 E N",
    "State Hwy 99", "Grand Pkwy", "US Hwy 290", "State Hwy 288", "State Hwy 225", "State Hwy 146",
    "State Hwy 249", "Tomball Pkwy", "Hardy Toll Rd", "Westpark Tollway", "Westpark Tollway W", "State Hwy 6",
]

session = requests.Session()
session.headers.update({"User-Agent": UA})


def fetch(url, params, dest, method="GET", tries=4):
    """Fetch url and write the raw body to dest (skip if it exists)."""
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print("  have", os.path.basename(dest))
        return
    last = None
    for attempt in range(tries):
        try:
            if method == "POST":
                r = session.post(url, data=params, timeout=300)
            else:
                r = session.get(url, params=params, timeout=300)
            r.raise_for_status()
            body = r.content
            # make sure it is JSON and not an ArcGIS error document
            doc = json.loads(body.decode("utf-8"))
            if isinstance(doc, dict) and "error" in doc and "features" not in doc and "data" not in doc:
                raise RuntimeError("service error: %s" % json.dumps(doc["error"])[:300])
            tmp = dest + ".part"
            with open(tmp, "wb") as fh:
                fh.write(body)
            os.replace(tmp, dest)
            print("  got ", os.path.basename(dest), len(body), "bytes")
            return
        except Exception as exc:  # noqa: BLE001
            last = exc
            print("  retry", attempt + 1, "after error:", str(exc)[:200])
            time.sleep(3 * (attempt + 1))
    raise SystemExit("FAILED to download %s: %s" % (dest, last))


def arcgis_query(layer_path, where, dest_prefix, raw_dir, out_fields="*", geometry=True,
                 envelope=None, fmt="geojson"):
    """Query an ArcGIS layer, paging with resultOffset while the transfer limit is hit."""
    url = "%s/%s/query" % (TW, layer_path)
    offset = 0
    page = 0
    while True:
        params = {
            "where": where,
            "outFields": out_fields,
            "returnGeometry": "true" if geometry else "false",
            "outSR": "4326",
            "f": fmt,
        }
        if geometry:
            params["geometryPrecision"] = "6"
        if envelope is not None:
            params["geometry"] = ",".join(str(v) for v in envelope)
            params["geometryType"] = "esriGeometryEnvelope"
            params["inSR"] = "4326"
            params["spatialRel"] = "esriSpatialRelIntersects"
        if offset:
            params["resultOffset"] = str(offset)
        dest = os.path.join(raw_dir, "%s_p%02d.%s" % (dest_prefix, page, "geojson" if fmt == "geojson" else "json"))
        fetch(url, params, dest, method="POST")
        with open(dest, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        n = len(doc.get("features", []))
        exceeded = bool(doc.get("exceededTransferLimit")) or bool(
            (doc.get("properties") or {}).get("exceededTransferLimit"))
        if not exceeded or n == 0:
            break
        offset += n
        page += 1


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    universe_csv, raw_dir = sys.argv[1], sys.argv[2]
    os.makedirs(raw_dir, exist_ok=True)

    with open(universe_csv, newline="", encoding="utf-8") as fh:
        zips = [row["zip"].strip() for row in csv.DictReader(fh)]
    assert all(len(z) == 5 and z.isdigit() for z in zips), "bad ZIP in universe"
    assert len(zips) == len(set(zips)), "duplicate ZIP in universe"
    print("universe ZIPs:", len(zips))

    # 1. ZCTA polygons, in batches of 25 ZIPs
    print("ZCTA polygons")
    B = 25
    for i in range(0, len(zips), B):
        chunk = zips[i:i + B]
        where = "ZCTA5 IN (%s)" % ",".join("'%s'" % z for z in chunk)
        arcgis_query("tigerWMS_Current/MapServer/2", where, "zcta_b%02d" % (i // B), raw_dir,
                     out_fields="ZCTA5,GEOID,AREALAND,AREAWATER,INTPTLAT,INTPTLON")

    # 2. Harris County boundary
    print("county")
    arcgis_query("tigerWMS_Current/MapServer/82", "GEOID='48201'", "county_48201", raw_dir,
                 out_fields="GEOID,NAME,BASENAME,AREALAND,AREAWATER,INTPTLAT,INTPTLON")

    # 3. City of Houston limits
    print("city of Houston")
    arcgis_query("tigerWMS_Current/MapServer/28", "GEOID='4835000'", "place_4835000", raw_dir,
                 out_fields="GEOID,NAME,BASENAME,AREALAND,AREAWATER,INTPTLAT,INTPTLON")

    # 4. Roads in the envelope
    print("roads")
    arcgis_query("Transportation/MapServer/2", "1=1", "roads_primary", raw_dir,
                 out_fields="OID,NAME,BASENAME,RTTYP,MTFCC", envelope=ENVELOPE)
    arcgis_query("Transportation/MapServer/6", "1=1", "roads_secondary", raw_dir,
                 out_fields="OID,NAME,BASENAME,RTTYP,MTFCC", envelope=ENVELOPE)
    # a few stretches of the named highways are coded as local roads (S1400)
    local_where = "MTFCC = 'S1400' AND NAME IN (%s)" % ",".join("'%s'" % n for n in HIGHWAY_NAMES)
    arcgis_query("Transportation/MapServer/8", local_where, "roads_local_named", raw_dir,
                 out_fields="OID,NAME,BASENAME,RTTYP,MTFCC", envelope=ENVELOPE)

    # 5. Large water bodies in the envelope (>= 0.1 sq km of water), plus the
    #    named water bodies of interest whatever their size
    print("water")
    arcgis_query("Hydro/MapServer/1", "AREAWATER >= 100000", "water_large", raw_dir,
                 out_fields="OID,NAME,BASENAME,MTFCC,AREAWATER,AREALAND,CENTLAT,CENTLON", envelope=ENVELOPE)
    named = ("NAME LIKE '%Galveston Bay%' OR NAME LIKE '%Trinity Bay%' OR NAME LIKE '%Houston Ship%' "
             "OR NAME LIKE '%San Jacinto%' OR NAME LIKE '%Clear Lk%' OR NAME LIKE '%Lk Houston%' "
             "OR NAME LIKE '%Sheldon%' OR NAME LIKE '%Buffalo Byu%' OR NAME LIKE '%Bay' ")
    arcgis_query("Hydro/MapServer/1", named, "water_named", raw_dir,
                 out_fields="OID,NAME,BASENAME,MTFCC,AREAWATER,AREALAND,CENTLAT,CENTLON", envelope=ENVELOPE)

    # 6. Places: ACS 5-year total population for every place in/touching Harris County
    print("places (Census Reporter B01003)")
    dest = os.path.join(raw_dir, "censusreporter_B01003_places_48201.json")
    fetch(CR, {"table_ids": "B01003", "geo_ids": "160|05000US48201"}, dest)
    with open(dest, "r", encoding="utf-8") as fh:
        cr = json.load(fh)
    geoids = sorted(k.split("US", 1)[1] for k in cr["data"].keys() if k.startswith("16000US"))
    print("  places listed:", len(geoids))

    # 7. Internal points / names / type for those places (attributes only, no geometry)
    print("place attributes (TIGERweb)")
    for layer, tag in ((28, "incorporated"), (30, "cdp")):
        for i in range(0, len(geoids), 60):
            chunk = geoids[i:i + 60]
            where = "GEOID IN (%s)" % ",".join("'%s'" % g for g in chunk)
            arcgis_query("tigerWMS_Current/MapServer/%d" % layer, where,
                         "places_%s_b%02d" % (tag, i // 60), raw_dir,
                         out_fields="GEOID,NAME,BASENAME,LSADC,FUNCSTAT,INTPTLAT,INTPTLON,AREALAND",
                         geometry=False, fmt="json")
    print("done")


if __name__ == "__main__":
    main()
