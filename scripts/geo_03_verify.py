#!/usr/bin/env python3
"""geo_03_verify.py - re-open the three "geo" outputs and check them.

Usage:
    python -I geo_03_verify.py <zip_universe.csv> <data_dir> [<raw_dir>]

Checks structure, keys, counts, geometry validity, ring orientation,
coordinate precision, file sizes and plausible ranges.  With <raw_dir> the
simplified ZIP areas are also compared with the areas the Census Bureau
publishes for each ZCTA.  Exits non-zero if any check fails.
"""
import csv
import glob
import json
import math
import os
import re
import sys

import numpy as np
import shapely
from shapely.geometry import LinearRing, Point, Polygon, shape

R_KM = 6371.0088
FAILS = []


def check(ok, msg):
    print(("  ok   " if ok else "  FAIL ") + msg)
    if not ok:
        FAILS.append(msg)


def ring_km2(ring):
    """Spherical area of a lon/lat ring, sq km (sign = orientation)."""
    total = 0.0
    for (x1, y1), (x2, y2) in zip(ring[:-1], ring[1:]):
        total += math.radians(x2 - x1) * (2 + math.sin(math.radians(y1)) + math.sin(math.radians(y2)))
    return total * R_KM * R_KM / 2.0


def polygons_of(geom):
    return [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]


def geom_km2(geom):
    a = 0.0
    for rings in polygons_of(geom):
        a += abs(ring_km2(rings[0])) - sum(abs(ring_km2(r)) for r in rings[1:])
    return a


def orientation_ok(geom):
    for rings in polygons_of(geom):
        if not LinearRing(rings[0]).is_ccw:
            return False
        if any(LinearRing(r).is_ccw for r in rings[1:]):
            return False
    return True


def rings_closed(geom):
    return all(r[0] == r[-1] and len(r) >= 4 for rings in polygons_of(geom) for r in rings)


def max_decimals(text):
    worst = 0
    for m in re.finditer(r"-?\d+\.(\d+)", text):
        worst = max(worst, len(m.group(1)))
    return worst


def main():
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    universe_csv, data_dir = sys.argv[1], sys.argv[2]
    raw_dir = sys.argv[3] if len(sys.argv) == 4 else None
    with open(universe_csv, newline="", encoding="utf-8") as fh:
        universe = [row["zip"].strip() for row in csv.DictReader(fh)]

    # ---------------------------------------------------------------- ZCTA
    path = os.path.join(data_dir, "geo_zcta.json")
    print("geo_zcta.json")
    raw_bytes = open(path, "rb").read()
    check(not raw_bytes.startswith(b"\xef\xbb\xbf"), "no BOM")
    text = raw_bytes.decode("utf-8")
    doc = json.loads(text)
    feats = doc["features"]
    size = len(raw_bytes)
    check(size <= 350_000, "file size %d bytes <= 350 KB" % size)
    check(doc["type"] == "FeatureCollection", "FeatureCollection")
    check(len(feats) == 143 == len(universe), "%d features (universe %d)" % (len(feats), len(universe)))
    zips = [f["properties"]["zip"] for f in feats]
    check(all(isinstance(z, str) and len(z) == 5 and z.isdigit() for z in zips), "zip is 5-character text")
    check(len(set(zips)) == len(zips), "no duplicate zip")
    check(sorted(zips) == sorted(universe), "every universe ZIP present exactly once, nothing else")
    check(all(sorted(f["properties"].keys()) == ["lat", "lon", "zip"] for f in feats), "properties are exactly zip, lon, lat")
    check(all(f["geometry"]["type"] in ("Polygon", "MultiPolygon") for f in feats), "Polygon / MultiPolygon only")
    geoms = [shape(f["geometry"]) for f in feats]
    check(all((not g.is_empty) and g.is_valid for g in geoms), "all geometries valid and non-empty")
    check(all(rings_closed(f["geometry"]) for f in feats), "all rings closed, >= 4 positions")
    check(all(orientation_ok(f["geometry"]) for f in feats), "RFC 7946 winding (exterior counter-clockwise, holes clockwise)")
    check(max_decimals(text) <= 4, "coordinates have at most 4 decimals (max seen %d)" % max_decimals(text))
    arr = np.array(geoms, dtype=object)
    check(bool(shapely.coverage_is_valid(arr)), "valid polygon coverage: shared boundaries identical, no overlaps")
    tree = shapely.STRtree(geoms)
    overlap = 0.0
    for i, g in enumerate(geoms):
        for j in tree.query(g, predicate="intersects"):
            if j > i:
                overlap += g.intersection(geoms[j]).area
    check(overlap == 0.0, "total pairwise overlap area = %g" % overlap)
    # gaps: a hole of the union of all ZIPs is either ground of a ZIP outside
    # the set (fine) or a pocket opened between ZIPs by the processing (not fine)
    union = shapely.union_all(arr)
    pockets = [Polygon(r) for p in (union.geoms if union.geom_type == "MultiPolygon" else [union]) for r in p.interiors]
    small = [h for h in pockets if abs(ring_km2(list(h.exterior.coords))) < 1.0]
    check(not small, "no gaps between ZIPs: %d hole(s) in the union of all ZIPs, %d of them under 1 sq km"
          % (len(pockets), len(small)))
    if raw_dir:
        src = []
        for p in sorted(glob.glob(os.path.join(raw_dir, "zcta_b*.geojson"))):
            for f in json.load(open(p, encoding="utf-8"))["features"]:
                src.append(shapely.make_valid(shape(f["geometry"])))
        src_union = shapely.union_all(np.array(src, dtype=object))
        owned = [h for h in pockets if h.intersection(src_union).area > 0.5 * h.area]
        check(not owned, "no hole in the union lies on ground the Census assigns to one of these ZIPs (%d)" % len(owned))
    inside =[g.contains(Point(f["properties"]["lon"], f["properties"]["lat"])) for f, g in zip(feats, geoms)]
    check(all(inside), "label point strictly inside its polygon for all %d ZIPs" % sum(inside))
    b = shapely.total_bounds(arr)
    check(-96.1 <= b[0] and b[2] <= -94.7 and 29.4 <= b[1] and b[3] <= 30.3,
          "bounding box sensible for Houston: lon %.4f..%.4f lat %.4f..%.4f" % (b[0], b[2], b[1], b[3]))
    n_multi = sum(1 for f in feats if f["geometry"]["type"] == "MultiPolygon")
    n_pts = sum(len(r) for f in feats for rings in polygons_of(f["geometry"]) for r in rings)
    areas = {f["properties"]["zip"]: geom_km2(f["geometry"]) for f in feats}
    print("  info %d MultiPolygon ZIPs, %d positions, total area %.0f sq km, smallest ZIP %.2f sq km, largest %.0f sq km"
          % (n_multi, n_pts, sum(areas.values()), min(areas.values()), max(areas.values())))
    if raw_dir:
        census = {}
        for p in sorted(glob.glob(os.path.join(raw_dir, "zcta_b*.geojson"))):
            for f in json.load(open(p, encoding="utf-8"))["features"]:
                pr = f["properties"]
                census[pr["ZCTA5"]] = (pr["AREALAND"] + pr["AREAWATER"]) / 1e6
        diffs = {z: (areas[z] - census[z]) / census[z] for z in areas}
        worst = max(diffs, key=lambda z: abs(diffs[z]))
        tot = (sum(areas.values()) - sum(census[z] for z in areas)) / sum(census[z] for z in areas)
        check(abs(tot) < 0.005, "total area within 0.5%% of Census AREALAND+AREAWATER (%.3f%%)" % (100 * tot))
        check(all(abs(d) < 0.05 for d in diffs.values()),
              "every ZIP area within 5%% of the Census figure (worst %s: %+.2f%%)" % (worst, 100 * diffs[worst]))

    # ------------------------------------------------------------- basemap
    path = os.path.join(data_dir, "geo_basemap.json")
    print("geo_basemap.json")
    raw_bytes = open(path, "rb").read()
    check(not raw_bytes.startswith(b"\xef\xbb\xbf"), "no BOM")
    text = raw_bytes.decode("utf-8")
    doc = json.loads(text)
    feats = doc["features"]
    size = len(raw_bytes)
    check(size <= 250_000, "file size %d bytes <= 250 KB" % size)
    check(all(sorted(f["properties"].keys()) == ["kind", "name"] for f in feats), "properties are exactly kind, name")
    kinds = {}
    for f in feats:
        kinds.setdefault(f["properties"]["kind"], []).append(f)
    check(set(kinds) == {"county", "city", "road", "water"}, "kinds present: %s" % sorted(kinds))
    check(len(kinds.get("county", [])) == 1 and len(kinds.get("city", [])) == 1, "one county feature, one city feature")
    check(all(isinstance(f["properties"]["name"], str) and f["properties"]["name"] for f in feats), "every feature has a name")
    names = [(f["properties"]["kind"], f["properties"]["name"]) for f in feats]
    check(len(set(names)) == len(names), "no duplicate (kind, name)")
    check(all(f["geometry"]["type"] in ("Polygon", "MultiPolygon") for k in ("county", "city", "water") for f in kinds.get(k, [])),
          "county / city / water are polygons")
    check(all(f["geometry"]["type"] in ("LineString", "MultiLineString") for f in kinds.get("road", [])), "roads are lines")
    geoms = [shape(f["geometry"]) for f in feats]
    check(all((not g.is_empty) and g.is_valid for g in geoms), "all geometries valid and non-empty")
    polys = [f for f in feats if f["geometry"]["type"] in ("Polygon", "MultiPolygon")]
    check(all(rings_closed(f["geometry"]) and orientation_ok(f["geometry"]) for f in polys), "polygon rings closed, RFC 7946 winding")
    check(max_decimals(text) <= 4, "coordinates have at most 4 decimals (max seen %d)" % max_decimals(text))
    expected = ["I-10", "I-45", "I-69 / US-59", "I-610", "Beltway 8", "SH-99", "US-290", "SH-288", "SH-225",
                "SH-146", "SH-249", "Hardy Toll Road", "Westpark Tollway", "SH-6"]
    got = [f["properties"]["name"] for f in kinds.get("road", [])]
    check(sorted(got) == sorted(expected), "all 14 requested highways present: %s" % ", ".join(got))
    water = [shape(f["geometry"]) for f in kinds.get("water", [])]
    wov = sum(a.intersection(c).area for i, a in enumerate(water) for c in water[i + 1:])
    check(wov == 0.0, "water features do not overlap each other (%g)" % wov)
    ship = [shape(f["geometry"]) for f in kinds.get("water", []) if f["properties"]["name"] == "Houston Ship Channel"]
    check(len(ship) == 1 and ship[0].bounds[0] >= -95.31,
          "Houston Ship Channel stops at the Turning Basin (west edge %.4f): no bayou attached"
          % (ship[0].bounds[0] if ship else float("nan")))
    for k in ("county", "city", "road", "water"):
        sub = kinds.get(k, [])
        nb = len(json.dumps(sub, separators=(",", ":")).encode("utf-8"))
        if k == "road":
            desc = "; ".join("%s %.0f km" % (f["properties"]["name"],
                             sum(math.hypot((a[0] - c[0]) * 96.5, (a[1] - c[1]) * 110.9)
                                 for part in ([f["geometry"]["coordinates"]] if f["geometry"]["type"] == "LineString" else f["geometry"]["coordinates"])
                                 for a, c in zip(part[:-1], part[1:]))) for f in sub)
        else:
            desc = "; ".join("%s %.0f sq km" % (f["properties"]["name"], geom_km2(f["geometry"])) for f in sub)
        print("  info %-6s %2d feature(s), %6d bytes: %s" % (k, len(sub), nb, desc))
    b = shapely.total_bounds(np.array(geoms, dtype=object))
    print("  info overall bounds lon %.4f..%.4f lat %.4f..%.4f" % (b[0], b[2], b[1], b[3]))
    county = shape(kinds["county"][0]["geometry"])
    check(4300 < geom_km2(kinds["county"][0]["geometry"]) < 4800, "Harris County area plausible (Census: about 4,600 sq km incl. water)")
    check(county.contains(Point(-95.3698, 29.7604)), "downtown Houston is inside the county polygon")
    check(shape(kinds["city"][0]["geometry"]).contains(Point(-95.3698, 29.7604)), "downtown Houston is inside the city polygon")

    # -------------------------------------------------------------- places
    path = os.path.join(data_dir, "places.csv")
    print("places.csv")
    raw_bytes = open(path, "rb").read()
    check(not raw_bytes.startswith(b"\xef\xbb\xbf"), "no BOM")
    rows = list(csv.reader(raw_bytes.decode("utf-8").splitlines()))
    header, rows = rows[0], rows[1:]
    check(header == ["name", "kind", "lat", "lon", "population"], "columns exactly name, kind, lat, lon, population")
    check(25 <= len(rows) <= 35, "%d rows" % len(rows))
    check(all(len(r) == 5 for r in rows), "5 cells in every row")
    check(len({r[0] for r in rows}) == len(rows), "no duplicate name")
    check(all(r[1] in ("city", "cdp") for r in rows), "kind is city or cdp (%d city, %d cdp)"
          % (sum(r[1] == "city" for r in rows), sum(r[1] == "cdp" for r in rows)))
    check(all(re.fullmatch(r"-?\d+\.\d{1,4}", r[2]) and re.fullmatch(r"-?\d+\.\d{1,4}", r[3]) for r in rows), "lat / lon numeric, <= 4 decimals")
    check(all(29.3 <= float(r[2]) <= 30.4 and -96.2 <= float(r[3]) <= -94.6 for r in rows), "lat / lon in the Houston area")
    check(all(re.fullmatch(r"\d+", r[4]) for r in rows), "population is a plain integer")
    pops = [int(r[4]) for r in rows]
    check(pops == sorted(pops, reverse=True), "sorted by population, largest first")
    check(not any(re.search(r"\b(city|CDP|town|village)$", r[0]) for r in rows), "no 'city' / 'CDP' suffix in names")
    hou = [r for r in rows if r[0] == "Houston"]
    check(len(hou) == 1 and hou[0][2] == "29.7604" and hou[0][3] == "-95.3698", "Houston uses the downtown point 29.7604, -95.3698")
    print("  info largest: %s %s; smallest listed: %s %s" % (rows[0][0], rows[0][4], rows[-1][0], rows[-1][4]))

    print()
    if FAILS:
        print("%d CHECK(S) FAILED" % len(FAILS))
        raise SystemExit(1)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
