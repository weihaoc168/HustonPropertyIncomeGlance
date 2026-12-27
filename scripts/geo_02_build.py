#!/usr/bin/env python3
"""geo_02_build.py - build the map geometry files for the Houston ZIP map
(dataset key "geo") from the raw downloads made by geo_01_download.py.

Usage:
    python -I geo_02_build.py <zip_universe.csv> <raw_dir> <data_dir>

Writes (and only these):
    <data_dir>/geo_zcta.json      143 ZIP Code Tabulation Area polygons
    <data_dir>/geo_basemap.json   county / city outline / highways / water
    <data_dir>/places.csv         label points for the ~30 largest places

Method notes
  * All output coordinates sit on a 0.0001-degree grid (4 decimals, ~10 m).
  * Polygon sets (ZIPs, water) are simplified as a COVERAGE: boundaries are
    first noded and snap-rounded to the grid (GEOS OverlayNG), re-polygonized,
    then simplified with shapely.coverage_simplify (topology-preserving
    Visvalingam-Whyatt).  That simplifier only removes vertices, so every
    vertex stays on the grid and neighbours keep byte-identical shared
    boundaries: no gaps, no overlaps, nothing collapses when rounding.
  * ZIPs: parts under 0.1 sq km are dropped (never a ZIP's largest part) and
    empty holes under 0.1 sq km are filled; where a dropped part lay between
    two or three ZIPs the pocket it leaves goes to the neighbour sharing the
    longest boundary (see close_small_gaps), so no gap opens between ZIPs;
    the simplification tolerance is the smallest one that keeps the file
    under ZCTA_MAX_BYTES.
  * City outline: strips of the city limits narrower than ~270 m are removed
    before simplifying (see remove_strips), so it is a generalized outline.
  * Highways: selected by exact TIGER route name; dual carriageways are
    reduced to one line (see single_centreline) and interchange stubs pruned.
  * Water: the tidal bay system plus the named lakes / channels (see
    build_water); lakes touching them join only if they are lake-shaped
    (average width of 100 m or more), which keeps bayous out; roads and water
    are clipped to the ZIP bounding box padded by BBOX_PAD degrees.
  * Nothing here is estimated: geometry is Census TIGER geometry, generalized.
  * Polygon rings follow RFC 7946 (exterior counter-clockwise).
"""
import csv
import glob
import json
import math
import os
import sys

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import MultiLineString, MultiPolygon, Polygon, box, shape
from shapely.geometry.polygon import orient
from shapely.ops import substring

GRID = 1e-4                    # output coordinate grid, degrees
LAT0 = 29.85                   # reference latitude for area / distance scaling
KX = 111.32 * math.cos(math.radians(LAT0))   # km per degree of longitude
KY = 110.86                    # km per degree of latitude
KM2_PER_DEG2 = KX * KY

ZCTA_MAX_BYTES = 345_000       # target ceiling for geo_zcta.json (task: <= ~350 KB)
BASEMAP_MAX_BYTES = 250_000    # ceiling for geo_basemap.json (task: <= ~250 KB)
MIN_PART_KM2 = 0.10            # ZIP parts smaller than this are dropped (never the largest part)
MIN_HOLE_KM2 = 0.10            # empty holes smaller than this are filled
BBOX_PAD = 0.15                # degrees: roads / water are kept this far beyond the ZIP bounding box
DOWNTOWN = (29.7604, -95.3698)  # label point used for Houston (lat, lon)
N_PLACES = 30


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def km2(geom):
    return geom.area * KM2_PER_DEG2


def load_features(raw_dir, pattern):
    feats = []
    for path in sorted(glob.glob(os.path.join(raw_dir, pattern))):
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        feats.extend(doc.get("features", []))
    return feats


def polygon_parts(geom):
    """All Polygon members of any geometry."""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        out = []
        for g in geom.geoms:
            out.extend(polygon_parts(g))
        return out
    return []


def merge_lines(geom):
    """linemerge that also accepts a single LineString."""
    parts = line_parts(geom)
    if len(parts) <= 1:
        return geom
    return shapely.line_merge(MultiLineString(parts))


def line_parts(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "LineString":
        return [geom]
    if geom.geom_type in ("MultiLineString", "GeometryCollection"):
        out = []
        for g in geom.geoms:
            out.extend(line_parts(g))
        return out
    return []


def as_polygonal(parts):
    parts = [p for p in parts if not p.is_empty]
    if not parts:
        return Polygon()
    if len(parts) == 1:
        return parts[0]
    return MultiPolygon(parts)


def grid_coverage(geoms, grid=GRID):
    """Snap a set of polygonal geometries to the coordinate grid as a coverage.

    All boundaries are noded together with snap-rounding, the arrangement is
    re-polygonized, and each face is given back to the input geometry that
    covers most of it.  Returns a list (same order) of lists of faces.
    """
    geoms = [shapely.make_valid(g) for g in geoms]
    geoms = [as_polygonal(polygon_parts(g)) for g in geoms]
    boundaries = [g.boundary for g in geoms if not g.is_empty]
    noded = shapely.unary_union(np.array(boundaries, dtype=object), grid_size=grid)
    faces = polygon_parts(shapely.polygonize(line_parts(noded)))
    tree = shapely.STRtree(geoms)
    out = [[] for _ in geoms]
    for face in faces:
        if face.area <= 0:
            continue
        best, best_area = None, 0.0
        for i in tree.query(face, predicate="intersects"):
            a = face.intersection(geoms[i]).area
            if a > best_area:
                best, best_area = int(i), a
        if best is not None and best_area > 0.5 * face.area:
            out[best].append(face)
    return out


def drop_small_holes(poly, others_tree, others, min_km2):
    """Remove interior rings smaller than min_km2 that no other feature occupies."""
    keep = []
    for ring in poly.interiors:
        hole = Polygon(ring)
        if km2(hole) < min_km2:
            occupied = 0.0
            for i in others_tree.query(hole, predicate="intersects"):
                occupied += hole.intersection(others[i]).area
            if occupied < 0.5 * hole.area:
                continue        # empty speck: fill it
        keep.append(ring)
    return Polygon(poly.exterior, keep)


def close_small_gaps(geoms, min_km2, source_area):
    """Close the pockets that dropped parts leave BETWEEN polygons of a coverage.

    A dropped part that lay inside one polygon leaves an interior ring, which
    drop_small_holes fills.  One that lay between two or three polygons leaves
    a pocket that is a hole only of their union, so nothing filled it and the
    map showed a speck of background there.  Every such pocket smaller than
    min_km2 that the source polygons (source_area) cover is given to the
    neighbour it shares the longest boundary with.  Only whole grid-noded
    faces move, no vertex does, so the result is still an exact coverage.
    Pockets the source does not cover (ground belonging to a ZIP outside the
    set) are left open.  Returns (geoms, number of pockets closed)."""
    geoms = list(geoms)
    closed = 0
    for _ in range(10):
        union = shapely.union_all(np.array(geoms, dtype=object))
        pockets = []
        for p in polygon_parts(union):
            for ring in p.interiors:
                hole = Polygon(ring)
                if km2(hole) < min_km2 and hole.intersection(source_area).area > 0.5 * hole.area:
                    pockets.append(hole)
        if not pockets:
            break
        tree = shapely.STRtree(geoms)
        done = 0
        for hole in pockets:
            best, best_len = None, 0.0
            for i in tree.query(hole, predicate="intersects"):
                shared = geoms[int(i)].boundary.intersection(hole.boundary).length
                if shared > best_len:
                    best, best_len = int(i), shared
            if best is None:
                continue
            geoms[best] = as_polygonal(polygon_parts(shapely.union_all([geoms[best], hole])))
            done += 1
        closed += done
        if not done:
            break
    return geoms, closed


def mean_width_km(geom):
    """Average width of a polygon, 2 x area / perimeter, in km."""
    g = affinity.scale(geom, xfact=KX, yfact=KY, origin=(0, 0))
    return 2.0 * g.area / g.length if g.length > 0 else 0.0


def r4(v):
    return round(float(v), 4)


def ring_coords(ring):
    """Rounded ring coordinates with consecutive duplicates removed."""
    out = []
    for x, y in ring.coords:
        pt = [r4(x), r4(y)]
        if not out or out[-1] != pt:
            out.append(pt)
    if out[0] != out[-1]:
        out.append(list(out[0]))
    return out


def polygon_geojson(geom):
    """RFC 7946 geometry dict (exterior CCW, holes CW) for a polygonal geometry."""
    polys = []
    for p in polygon_parts(geom):
        p = orient(p, sign=1.0)
        rings = [ring_coords(p.exterior)] + [ring_coords(r) for r in p.interiors]
        rings = [r for r in rings if len(r) >= 4]
        if rings:
            polys.append(rings)
    polys.sort(key=lambda rings: -Polygon(rings[0]).area)
    if len(polys) == 1:
        return {"type": "Polygon", "coordinates": polys[0]}
    return {"type": "MultiPolygon", "coordinates": polys}


def line_geojson(geom):
    lines = []
    for ln in line_parts(geom):
        pts = []
        for x, y in ln.coords:
            pt = [r4(x), r4(y)]
            if not pts or pts[-1] != pt:
                pts.append(pt)
        if len(pts) >= 2:
            lines.append(pts)
    if len(lines) == 1:
        return {"type": "LineString", "coordinates": lines[0]}
    return {"type": "MultiLineString", "coordinates": lines}


def dumps(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def label_point(geom):
    """A point guaranteed inside geom: centre of the largest inscribed circle
    of the largest part (computed in locally scaled coordinates), rounded to
    4 decimals; falls back to representative_point if rounding moved it out."""
    parts = polygon_parts(geom)
    main = max(parts, key=lambda p: p.area)
    scaled = affinity.scale(main, xfact=KX / KY, yfact=1.0, origin=(0, 0))
    radius_line = shapely.maximum_inscribed_circle(scaled, tolerance=1e-5)
    cx, cy = radius_line.coords[0]
    pt = shapely.Point(r4(cx / (KX / KY)), r4(cy))
    if not main.contains(pt):
        rp = main.representative_point()
        pt = shapely.Point(r4(rp.x), r4(rp.y))
    if not main.contains(pt):
        raise RuntimeError("no interior label point at 4 decimals")
    return pt


# --------------------------------------------------------------------------
# 1. ZIP Code Tabulation Areas
# --------------------------------------------------------------------------
def build_zcta(universe, raw_dir, data_dir):
    feats = load_features(raw_dir, "zcta_b*.geojson")
    raw = {}
    for f in feats:
        z = f["properties"]["ZCTA5"]
        assert z not in raw, "duplicate ZCTA in download: " + z
        raw[z] = shape(f["geometry"])
    missing = [z for z in universe if z not in raw]
    assert not missing, "ZCTAs missing from download: %s" % missing
    zips = list(universe)
    faces = grid_coverage([raw[z] for z in zips])

    # drop tiny parts (never the largest part of a ZIP)
    kept, dropped = [], 0
    for z, fs in zip(zips, faces):
        assert fs, "ZIP vanished when snapping to grid: " + z
        fs = sorted(fs, key=lambda p: -p.area)
        keep = [fs[0]] + [p for p in fs[1:] if km2(p) >= MIN_PART_KM2]
        dropped += len(fs) - len(keep)
        kept.append(keep)

    # fill tiny holes that nothing occupies any more
    flat = [p for fs in kept for p in fs]
    tree = shapely.STRtree(flat)
    filled = 0
    geoms = []
    for fs in kept:
        new = []
        for p in fs:
            q = drop_small_holes(p, tree, flat, MIN_HOLE_KM2)
            filled += len(p.interiors) - len(q.interiors)
            new.append(q)
        geoms.append(as_polygonal(new))

    # close the pockets that dropped parts left between two or three ZIPs
    source_area = shapely.union_all(np.array([shapely.make_valid(raw[z]) for z in zips], dtype=object))
    geoms, closed = close_small_gaps(geoms, MIN_HOLE_KM2, source_area)
    arr = np.array(geoms, dtype=object)
    assert bool(shapely.coverage_is_valid(arr)), "grid-snapped ZIPs are not a valid coverage"
    left_open = [Polygon(r) for p in polygon_parts(shapely.union_all(arr)) for r in p.interiors]
    left_open = [h for h in left_open if h.intersection(source_area).area > 0.5 * h.area]
    assert not left_open, "gaps remain between ZIPs: %d" % len(left_open)
    print("  ZCTA: %d ZIPs, %d vertices on the grid, dropped %d tiny parts, filled %d tiny holes, closed %d gaps between ZIPs"
          % (len(zips), int(shapely.get_num_coordinates(arr).sum()), dropped, filled, closed))

    def render(tol):
        simp = shapely.coverage_simplify(arr, tol) if tol > 0 else arr
        features = []
        for z, g in zip(zips, simp):
            lp = label_point(g)
            features.append({
                "type": "Feature",
                "properties": {"zip": z, "lon": r4(lp.x), "lat": r4(lp.y)},
                "geometry": polygon_geojson(g),
            })
        features.sort(key=lambda f: f["properties"]["zip"])
        return dumps({"type": "FeatureCollection", "features": features}), simp

    # largest file under the ceiling: bisect the simplification tolerance
    lo, hi = 0.0, 0.02
    text, simp = render(hi)
    assert len(text.encode("utf-8")) <= ZCTA_MAX_BYTES, "cannot reach the size target"
    best = (hi, text, simp)
    for _ in range(18):
        mid = (lo + hi) / 2
        text, simp = render(mid)
        if len(text.encode("utf-8")) <= ZCTA_MAX_BYTES:
            best = (mid, text, simp)
            hi = mid
        else:
            lo = mid
    tol, text, simp = best
    assert bool(shapely.coverage_is_valid(np.array(list(simp), dtype=object))), "simplified ZIPs are not a valid coverage"
    out = os.path.join(data_dir, "geo_zcta.json")
    write_text(out, text)
    print("  geo_zcta.json: %d bytes, coverage_simplify tolerance %.6f deg, %d vertices"
          % (len(text.encode("utf-8")), tol, int(shapely.get_num_coordinates(np.array(list(simp), dtype=object)).sum())))
    bounds = shapely.total_bounds(np.array(list(simp), dtype=object))
    return [float(v) for v in bounds]


# --------------------------------------------------------------------------
# 2. Basemap: county, city outline, highways, water
# --------------------------------------------------------------------------
def simplify_polygon_set(geoms, tol, min_part_km2, min_hole_km2):
    """Grid-snap + coverage-simplify a list of polygonal geometries that may
    share boundaries.  Returns a list of polygonal geometries (same order)."""
    faces = grid_coverage(geoms)
    kept = []
    for fs in faces:
        fs = sorted(fs, key=lambda p: -p.area)
        kept.append(fs[:1] + [p for p in fs[1:] if km2(p) >= min_part_km2])
    flat = [p for fs in kept for p in fs]
    tree = shapely.STRtree(flat) if flat else None
    out = []
    for fs in kept:
        out.append(as_polygonal([drop_small_holes(p, tree, flat, min_hole_km2) for p in fs]))
    arr = np.array(out, dtype=object)
    simp = shapely.coverage_simplify(arr, tol)
    return [g for g in simp]


# display name -> exact TIGER NAME values.  Records are used in three passes:
# primary roads (MTFCC S1100) first, then secondary roads (S1200), then
# local-road records (S1400) carrying the same route name; later passes only
# fill in where nothing kept so far runs alongside.
ROADS = [
    ("I-10", ["I- 10"]),
    ("I-45", ["I- 45"]),
    ("I-69 / US-59", ["I- 69", "US Hwy 59"]),
    ("I-610", ["I- 610"]),
    ("Beltway 8", ["State Loop 8", "Beltway 8", "S Sam Houston Pkwy E", "S Sam Houston Pkwy W", "Beltway 8 E N"]),
    ("SH-99", ["State Hwy 99", "Grand Pkwy"]),
    ("US-290", ["US Hwy 290"]),
    ("SH-288", ["State Hwy 288"]),
    ("SH-225", ["State Hwy 225"]),
    ("SH-146", ["State Hwy 146"]),
    ("SH-249", ["State Hwy 249", "Tomball Pkwy"]),
    ("Hardy Toll Road", ["Hardy Toll Rd"]),
    ("Westpark Tollway", ["Westpark Tollway", "Westpark Tollway W"]),
    ("SH-6", ["State Hwy 6"]),
]
ROAD_DEDUPE_DEG = 0.0015     # ~150 m: a second carriageway closer than this is dropped
ROAD_MIN_PIECE_DEG = 0.0005  # ~50 m: shorter left-over slivers are dropped
ROAD_EXTEND_DEG = 0.0018     # cut ends are run back along their own line this far, to close the cut
ROAD_STUB_DEG = 0.015        # ~1.6 km: pieces shorter than this are kept only if they connect two others
ROAD_ATTACH_DEG = 0.0006     # ~60 m: an end this close to another piece counts as joined to it


def extend_along(line, piece, extra):
    """piece is a stretch of line; return it lengthened by `extra` at each end
    (never beyond the ends of line), following line's own geometry."""
    if line.is_ring:
        return piece
    s0 = line.project(shapely.Point(piece.coords[0]))
    s1 = line.project(shapely.Point(piece.coords[-1]))
    a, b = min(s0, s1), max(s0, s1)
    if b - a < 0.5 * piece.length:      # projection ambiguous (line doubles back): leave as is
        return piece
    out = substring(line, max(0.0, a - extra), min(line.length, b + extra))
    return out if out.geom_type == "LineString" and out.length >= piece.length else piece


def prune_stubs(pieces):
    """Drop short pieces that are interchange clutter: spurs joined to the rest
    at one end only, and short loops that leave and rejoin the same line.
    A short piece that connects two different lines is kept."""
    pieces = list(pieces)
    changed = True
    while changed:
        changed = False
        for ln in sorted(pieces, key=lambda p: p.length):
            if ln.length >= ROAD_STUB_DEG:
                break
            others = [o for o in pieces if o is not ln]
            if not others:
                break
            joined = []
            for end in (shapely.Point(ln.coords[0]), shapely.Point(ln.coords[-1])):
                near = [o for o in others if o.distance(end) <= ROAD_ATTACH_DEG]
                joined.append((end, near))
            drop = False
            if not joined[0][1] or not joined[1][1]:
                drop = True                                   # spur or isolated scrap
            else:
                for o in joined[0][1]:
                    if any(o is q for q in joined[1][1]):       # both ends on the same line
                        span = abs(o.project(joined[0][0]) - o.project(joined[1][0]))
                        if o.is_ring:
                            span = min(span, o.length - span)
                        if span >= 0.5 * ln.length:
                            drop = True                           # runs alongside it: a loop
            if drop:
                pieces = others
                changed = True
                break
    return pieces


def single_centreline(groups, clip):
    """Reduce dual carriageways to one line.

    groups: list of lists of LineStrings, in priority order.  Lines are merged
    into long chains; chains are taken longest first and only the stretches
    that are not within ROAD_DEDUPE_DEG of something already kept survive.
    Each surviving stretch is then run back along its own chain a little so it
    meets the line that displaced it instead of stopping 150 m short."""
    kept = []
    covered = None
    for lines in groups:
        lines = [ln for g in lines for ln in line_parts(g.intersection(clip))]
        if not lines:
            continue
        merged = line_parts(merge_lines(shapely.unary_union(np.array(lines, dtype=object))))
        merged.sort(key=lambda ln: -ln.length)
        for ln in merged:
            if covered is None:
                pieces = [ln]
            else:
                pieces = [extend_along(ln, p, ROAD_EXTEND_DEG)
                          for p in line_parts(ln.difference(covered)) if p.length >= ROAD_MIN_PIECE_DEG]
            if not pieces:
                continue
            kept.extend(pieces)
            buf = shapely.unary_union(np.array([p.buffer(ROAD_DEDUPE_DEG, cap_style="flat") for p in pieces], dtype=object))
            covered = buf if covered is None else covered.union(buf)
    kept = prune_stubs(kept)
    if not kept:
        return None
    return merge_lines(MultiLineString(kept)) if len(kept) > 1 else kept[0]


def build_roads(raw_dir, clip, tol):
    prim = load_features(raw_dir, "roads_primary_*.geojson")
    sec = load_features(raw_dir, "roads_secondary_*.geojson")
    loc = [f for f in load_features(raw_dir, "roads_local_named_*.geojson") if f["properties"]["MTFCC"] == "S1400"]
    work_clip = clip.buffer(0.05)
    feats = []
    for display, names in ROADS:
        groups = [[shape(f["geometry"]) for f in src if f["properties"]["NAME"] in names] for src in (prim, sec, loc)]
        line = single_centreline(groups, work_clip)
        if line is None:
            print("  road %-18s NOT FOUND" % display)
            continue
        line = line.simplify(tol, preserve_topology=False).intersection(clip)
        parts = [p for p in line_parts(line) if p.length > 0]
        if not parts:
            print("  road %-18s outside the map box" % display)
            continue
        geom = line_geojson(MultiLineString(parts) if len(parts) > 1 else parts[0])
        km = sum(math.hypot((a[0] - b[0]) * KX, (a[1] - b[1]) * KY)
                 for part in ([geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"])
                 for a, b in zip(part[:-1], part[1:]))
        print("  road %-18s %2d part(s) %6.1f km" % (display, len(parts), km))
        feats.append({"type": "Feature", "properties": {"kind": "road", "name": display}, "geometry": geom})
    return feats


# Water.  TIGER areal-hydrography NAME -> display name for the bodies the map
# names; every other selected piece joins the neighbour it shares the longest
# boundary with.
WATER_NAMES = {
    # the connected tidal water is ONE feature, so no straight Census
    # water-to-water boundary lines run across the bay
    "Galveston Bay": "Galveston Bay",
    "Trinity Bay": "Galveston Bay",
    "East Bay": "Galveston Bay",
    "West Bay": "Galveston Bay",
    "Gulf of America": "Galveston Bay",
    "Houston Ship Chnnl": "Houston Ship Channel",
    "San Jacinto Riv": "San Jacinto River",
    "Lk Houston": "Lake Houston",
    "Clear Lk": "Clear Lake",
    "Sheldon Reservoir": "Sheldon Reservoir",
}
WATER_SEED_NAMES = {"Lk Houston", "Clear Lk", "Sheldon Reservoir", "Houston Ship Chnnl", "San Jacinto Riv",
                    "Old Riv", "Bayport Chnnl", "Barbours Cut Ship Chnnl"}
WATER_MIN_TIDAL_KM2 = 0.5     # bay / estuary pieces (MTFCC H2051) smaller than this are skipped
WATER_MIN_LAKE_KM2 = 1.0      # lakes joined on because they touch the bay system
WATER_MIN_LAKE_WIDTH_KM = 0.10  # ...and only if at least this wide on average (2 x area / perimeter), so no bayou joins
WATER_MIN_NAMED_KM2 = 0.05    # pieces of the named water bodies


def build_water(raw_dir, clip, tol):
    by_oid = {}
    for f in load_features(raw_dir, "water_*.geojson"):
        by_oid[f["properties"]["OID"]] = f
    items = []
    for oid, f in sorted(by_oid.items()):
        g = shapely.make_valid(shape(f["geometry"])).intersection(clip)
        g = as_polygonal(polygon_parts(g))
        if g.is_empty:
            continue
        items.append({"oid": oid, "name": f["properties"]["NAME"], "mtfcc": f["properties"]["MTFCC"],
                      "geom": g, "km2": km2(g), "group": None})

    # seeds: bay / estuary polygons and the named water bodies
    selected = []
    rest = []
    for it in items:
        tidal = it["mtfcc"] == "H2051" and it["km2"] >= WATER_MIN_TIDAL_KM2
        named = it["name"] in WATER_SEED_NAMES and it["km2"] >= WATER_MIN_NAMED_KM2
        (selected if (tidal or named) else rest).append(it)
    # lakes (not streams) of at least 1 sq km that touch the selection join it
    grew = True
    while grew:
        grew = False
        tree = shapely.STRtree([s["geom"] for s in selected])
        for it in list(rest):
            if it["mtfcc"] not in ("H2030", "H2040") or it["km2"] < WATER_MIN_LAKE_KM2:
                continue
            if mean_width_km(it["geom"]) < WATER_MIN_LAKE_WIDTH_KM:
                continue        # stream-shaped: TIGER codes Brays Bayou (28 km long, 30 m wide) as a lake
            near = tree.query(it["geom"], predicate="dwithin", distance=2e-6)
            if len(near):
                selected.append(it)
                rest.remove(it)
                grew = True

    # display groups
    for it in selected:
        if it["name"] in WATER_NAMES:
            it["group"] = WATER_NAMES[it["name"]]
    pending = sorted([it for it in selected if it["group"] is None], key=lambda it: -it["km2"])
    while pending:
        progressed = False
        for it in list(pending):
            best, best_len = None, 0.0
            near = it["geom"].buffer(3e-6)
            for other in selected:
                if other["group"] is None or other is it:
                    continue
                if other["geom"].distance(it["geom"]) > 2e-6:
                    continue
                shared = other["geom"].boundary.intersection(near).length
                if shared > best_len:
                    best, best_len = other, shared
            if best is not None:
                it["group"] = best["group"]
                pending.remove(it)
                progressed = True
        if not progressed:
            break
    for it in pending:      # isolated piece without a named neighbour: skip it
        selected.remove(it)

    groups = {}
    for it in selected:
        groups.setdefault(it["group"], []).append(it)
    names = sorted(groups, key=lambda n: -sum(it["km2"] for it in groups[n]))
    geoms = []
    for n in names:
        geoms.append(shapely.union_all([it["geom"] for it in groups[n]]))

    # The TIGER polygon for the Gulf stops at the 3-nautical-mile line.  Open
    # sea beyond it, out to the south-east corner of the map box, is added so
    # the Gulf does not look like a channel with land behind it.  This is the
    # one piece of geometry here that is not itself a Census polygon: it is
    # the map box minus the Census Gulf polygon, on the seaward side only.
    gulf_items = [it for it in selected if it["name"] == "Gulf of America"]
    if gulf_items:
        gi = names.index(gulf_items[0]["group"])
        gulf = shapely.union_all([it["geom"] for it in gulf_items]).buffer(1e-6)
        other_water = shapely.union_all([it["geom"] for it in selected if it["name"] != "Gulf of America"])
        minx, miny, maxx, maxy = clip.bounds
        corner = shapely.Point(maxx - 1e-4, miny + 1e-4)
        for piece in polygon_parts(clip.difference(gulf)):
            if piece.contains(corner) and piece.intersection(other_water).area < 1e-9:
                geoms[gi] = shapely.union_all([geoms[gi], gulf, piece]).intersection(clip)
                print("  water: open Gulf beyond the 3-mile line added to '%s', %.0f sq km" % (names[gi], km2(piece)))

    simp = simplify_polygon_set(geoms, tol, min_part_km2=0.3, min_hole_km2=0.3)
    feats = []
    for n, g in zip(names, simp):
        if g.is_empty:
            continue
        members = sorted({(it["name"] or "unnamed") for it in groups[n]})
        print("  water %-34s %7.1f sq km  from TIGER names: %s" % (n, km2(g), ", ".join(members)))
        feats.append({"type": "Feature", "properties": {"kind": "water", "name": n}, "geometry": polygon_geojson(g)})
    return feats


CITY_STRIP_HALF_WIDTH_DEG = 0.0012   # ~135 m


def remove_strips(geom, half_width):
    """Generalize a city-limits polygon for drawing as an outline: remove the
    parts narrower than 2 x half_width (Houston's limits include many
    road-width annexation strips that only read as scribble at metro scale).
    Morphological opening (shrink, then grow back) in locally scaled
    coordinates; the result is clipped to the original, so it never claims
    ground outside the Census boundary."""
    geom = shapely.make_valid(geom)
    f = KX / KY
    g = affinity.scale(geom, xfact=f, yfact=1.0, origin=(0, 0))
    opened = g.buffer(-half_width, join_style="mitre").buffer(half_width, join_style="mitre")
    opened = opened.intersection(g)
    opened = affinity.scale(opened, xfact=1.0 / f, yfact=1.0, origin=(0, 0))
    return as_polygonal(polygon_parts(opened))


def build_basemap(raw_dir, data_dir, zip_bbox):
    minx, miny, maxx, maxy = zip_bbox
    clip = box(r4(minx - BBOX_PAD), r4(miny - BBOX_PAD), r4(maxx + BBOX_PAD), r4(maxy + BBOX_PAD))
    print("  basemap clip box (ZIP bbox padded %.2f deg):" % BBOX_PAD, [r4(v) for v in clip.bounds])

    county_raw = [shape(f["geometry"]) for f in load_features(raw_dir, "county_48201_*.geojson")]
    city_raw = [shape(f["geometry"]) for f in load_features(raw_dir, "place_4835000_*.geojson")]
    assert len(county_raw) == 1 and len(city_raw) == 1
    city_full_km2 = km2(city_raw[0])
    city_raw = [remove_strips(city_raw[0], CITY_STRIP_HALF_WIDTH_DEG)]
    print("  city of Houston: %.0f sq km in the Census boundary, %.0f sq km after dropping strips narrower than ~%d m"
          % (city_full_km2, km2(city_raw[0]), round(2 * CITY_STRIP_HALF_WIDTH_DEG * KY * 1000, -1)))

    def render(scale):
        feats = []
        county = simplify_polygon_set(county_raw, 0.0007 * scale, min_part_km2=1.0, min_hole_km2=1.0)[0]
        feats.append({"type": "Feature", "properties": {"kind": "county", "name": "Harris County"},
                      "geometry": polygon_geojson(county)})
        city = simplify_polygon_set(city_raw, 0.0020 * scale, min_part_km2=1.0, min_hole_km2=0.5)[0]
        feats.append({"type": "Feature", "properties": {"kind": "city", "name": "Houston"},
                      "geometry": polygon_geojson(city)})
        feats.extend(build_roads(raw_dir, clip, 0.00025 * scale))
        feats.extend(build_water(raw_dir, clip, 0.0007 * scale))
        return dumps({"type": "FeatureCollection", "features": feats}), feats

    scale = 1.0
    while True:
        text, feats = render(scale)
        size = len(text.encode("utf-8"))
        print("  basemap at tolerance scale %.2f: %d bytes" % (scale, size))
        if size <= BASEMAP_MAX_BYTES:
            break
        scale *= 1.25
    for kind in ("county", "city", "road", "water"):
        sub = [f for f in feats if f["properties"]["kind"] == kind]
        print("  basemap %-6s %2d feature(s) %7d bytes" % (kind, len(sub), len(dumps(sub).encode("utf-8"))))
    write_text(os.path.join(data_dir, "geo_basemap.json"), text)
    print("  geo_basemap.json: %d bytes, %d features" % (size, len(feats)))


# --------------------------------------------------------------------------
# 3. Places
# --------------------------------------------------------------------------
def build_places(raw_dir, data_dir):
    with open(os.path.join(raw_dir, "censusreporter_B01003_places_48201.json"), "r", encoding="utf-8") as fh:
        cr = json.load(fh)
    release = cr["release"]["name"]
    pops = {}
    for geoid, tables in cr["data"].items():
        if not geoid.startswith("16000US"):
            continue
        est = tables["B01003"]["estimate"]["B01003001"]
        if est is None:
            continue
        pops[geoid.split("US", 1)[1]] = int(round(est))
    attrs = {}
    for kind, pattern in (("city", "places_incorporated_*.json"), ("cdp", "places_cdp_*.json")):
        for f in load_features(raw_dir, pattern):
            a = f["attributes"]
            assert a["GEOID"] not in attrs, "place in both layers: " + a["GEOID"]
            attrs[a["GEOID"]] = (kind, a)
    rows = []
    for geoid, pop in pops.items():
        if geoid not in attrs:
            print("  place %s (%s) has no TIGERweb record: skipped" % (geoid, cr["geography"]["16000US" + geoid]["name"]))
            continue
        kind, a = attrs[geoid]
        name = a["BASENAME"].strip()
        lat, lon = float(a["INTPTLAT"]), float(a["INTPTLON"])
        if geoid == "4835000":
            lat, lon = DOWNTOWN
        rows.append({"name": name, "kind": kind, "lat": "%.4f" % lat, "lon": "%.4f" % lon, "population": pop})
    rows.sort(key=lambda r: (-r["population"], r["name"]))
    rows = rows[:N_PLACES]
    out = os.path.join(data_dir, "places.csv")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["name", "kind", "lat", "lon", "population"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("  places.csv: %d rows (of %d places listed for Harris County), population from %s table B01003"
          % (len(rows), len(pops), release))


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    universe_csv, raw_dir, data_dir = sys.argv[1:4]
    with open(universe_csv, newline="", encoding="utf-8") as fh:
        universe = [row["zip"].strip() for row in csv.DictReader(fh)]
    assert len(universe) == len(set(universe))
    print("universe:", len(universe), "ZIPs")
    bbox = build_zcta(universe, raw_dir, data_dir)
    print("  ZIP bounding box:", [round(v, 4) for v in bbox])
    build_basemap(raw_dir, data_dir, bbox)
    build_places(raw_dir, data_dir)


if __name__ == "__main__":
    main()
