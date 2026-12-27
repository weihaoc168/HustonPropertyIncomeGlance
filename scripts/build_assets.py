"""Package the verified data files for the page.

Usage:
    python -I -B build_assets.py [data_dir assets_dir]

Reads   data/*.csv, data/geo_zcta.json and data/geo_basemap.json
Writes  page/assets/<dataset>.json, the files the page loads.

Each file is {"rows": [...], "meta": [...]}. "rows" is the table the page reads. "meta" names
where the rows came from and carries the text of every script that made them, read from disk
as this script runs, so a reader can check a number or run the whole thing again.

zip_shapes also gets county_share_pct: how much of each ZIP's area lies inside the county
outline, worked out here from the two sets of shapes.

Shapes are stored as text so every file stays a plain table:
  parts are split by "|", rings by "/", and each ring is whole numbers separated by spaces.
  The first pair is longitude and latitude times 10,000; every later pair is the step from
  the point before. A ring's closing point (a repeat of its first) is left out.

No file holds anything about a person or a single property: the appraisal roll is read only
by hcad_build.py, which writes ZIP-level medians and counts and nothing else.
"""
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA, OUT = (Path(a) for a in sys.argv[1:3]) if len(sys.argv) == 3 else (ROOT / "data", ROOT / "page" / "assets")

# Columns that are words or codes. Everything else is a number, and an empty cell is null.
TEXT = {
    "zip", "city", "name", "kind", "occ_code", "occupation", "major_group",
    "month", "zhvi_month", "zori_month", "tax_district", "shape",
}

# Which release of each source the tables came from. refresh.py keeps this file up to date.
RELEASES = json.loads((DATA / "sources.json").read_text(encoding="utf-8"))
FIRST, LAST = RELEASES["census"]["first"], RELEASES["census"]["last"]
TAX_YEAR = RELEASES["hcad"]["tax_year"]
ACS = "American Community Survey %d-%d" % (FIRST, LAST)

CENSUS_IN = (
    ACS + " 5-year estimates for the ZIP Code Tabulation Areas in "
    "Harris County, Texas, and for the county, fetched from the Census Reporter API "
    "(api.censusreporter.org), which republishes the Census Bureau's tables unchanged. "
)
ZILLOW_IN = (
    "Zillow Research public CSV files (zillow.com/research/data), downloaded %s: " % RELEASES["zillow"]["downloaded"]
)
ROLL = ("Harris Central Appraisal District public data download, tax year %d, as published %s (hcad.org, Public Data): "
        % (TAX_YEAR, RELEASES["hcad"]["published"]))
HCAD_IN = ROLL + (
    "the real property account file, the jurisdiction value, exemption and tax-rate files, and the code "
    "descriptions. Read account by account on one computer and reduced to ZIP-level medians and counts. "
    "Only homes on Harris County's roll are counted, so a ZIP code that reaches into a neighboring county "
    "is covered in part. ZIP codes with fewer than 30 single-family homes on that roll are left out. No owner name, "
    "address or account number is kept."
)
RATES_IN = ROLL + (
    "the real property account file and the jurisdiction value and tax-rate files. The 20 taxing units "
    "that reach the most single-family homes on Harris County's roll, with each unit's rate for that tax year and "
    "the year before as the file gives them, the number of single-family homes in the unit, and the unit's part of "
    "the estimated tax on those homes. No owner name, address or account number is kept."
)
GEO_IN = (
    "Census Bureau TIGERweb map services (tigerweb.geo.census.gov): 2020 ZIP Code Tabulation Areas, "
    "the Harris County and City of Houston outlines, primary and secondary roads and area water, simplified for drawing. "
    "The City of Houston outline is generalized and is not the legal city limit."
)

# dataset id -> (source file, scripts that made it, what went in)
DATASETS = {
    "census": ("zip_census.csv", ["census_01_fetch.py", "census_02_build.py"],
               CENSUS_IN + "Tables B01003, B19013, B19001, B25003, B25077, B25103, B25064 and C24010. "
               "In median_taxes_paid_acs, 10001 is the Census Bureau's code for $10,000 or more, and in "
               "median_rent_acs, 3501 means $3,500 or more."),
    "occupations": ("zip_occupations.csv", ["census_01_fetch.py", "census_02_build.py"],
                    CENSUS_IN + "Table C24010, occupation by sex for the civilian employed population 16 and over, men and women added together."),
    "occupation_pay": ("occupation_pay.csv", ["census_01_fetch.py", "census_02_build.py"],
                       CENSUS_IN + "Tables C24010 and B24011 (median earnings by occupation), Harris County only."),
    "zillow": ("zillow_zip.csv", ["zillow_download.sh", "zillow_build.py"],
               ZILLOW_IN + "Zip_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv, County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv, "
               "Zip_zori_uc_sfrcondomfr_sm_month.csv and County_zori_uc_sfrcondomfr_sm_month.csv."),
    "zillow_history": ("zillow_zip.csv", ["zillow_download.sh", "zillow_build.py"],
                       ZILLOW_IN + "Zip_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv and County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv, "
                       "quarter-end months since March 2016 and the latest month."),
    "hcad": ("hcad_zip.csv", ["hcad_build.py"], HCAD_IN),
    "tax_rates": ("hcad_tax_rates.csv", ["hcad_build.py"], RATES_IN),
    "zip_shapes": ("geo_zcta.json", ["geo_01_download.py", "geo_02_build.py"], GEO_IN),
    "basemap": ("geo_basemap.json", ["geo_01_download.py", "geo_02_build.py"], GEO_IN),
    "places": ("places.csv", ["geo_01_download.py", "geo_02_build.py"],
               "Census Bureau TIGERweb points for cities and census-designated places in and around Harris County, with their "
               "American Community Survey 2020-2024 populations from the Census Reporter API, used only to label the map."),
}
DATASETS["zillow_history"] = ("zillow_history.csv",) + DATASETS["zillow_history"][1:]

INT = re.compile(r"^-?\d+$")
NUM = re.compile(r"^-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


def cell(column, value):
    if value is None:
        return None
    value = value.strip() if isinstance(value, str) else value
    if value == "":
        return None
    if column in TEXT:
        return str(value)
    if isinstance(value, (int, float)):
        return value
    if INT.match(value):
        return int(value)
    if NUM.match(value):
        return float(value)
    raise ValueError(f"column {column!r} should hold a number, found {value!r}")


def read_table(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        columns = reader.fieldnames
        rows = [{c: cell(c, r[c]) for c in columns} for r in reader]
    return columns, rows


def enc_ring(coords, closed):
    pts = [(round(lon * 1e4), round(lat * 1e4)) for lon, lat in (c[:2] for c in coords)]
    if closed and len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    out = []
    px = py = 0
    prev = None
    for x, y in pts:
        if prev == (x, y):
            continue
        out.append(str(x - px))
        out.append(str(y - py))
        px, py, prev = x, y, (x, y)
    return " ".join(out)


def enc_geometry(geom):
    t = geom["type"]
    c = geom["coordinates"]
    if t == "Polygon":
        polys = [c]
    elif t == "MultiPolygon":
        polys = c
    elif t == "LineString":
        return enc_ring(c, False)
    elif t == "MultiLineString":
        return "|".join(s for s in (enc_ring(line, False) for line in c) if s)
    else:
        raise ValueError("unexpected geometry type " + t)
    parts = []
    for poly in polys:
        rings = [enc_ring(r, True) for r in poly]
        rings = [r for r in rings if r.count(" ") >= 5]  # at least three points
        if rings:
            parts.append("/".join(rings))
    return "|".join(parts)


def county_outline():
    from shapely.geometry import shape
    fc = json.loads((DATA / "geo_basemap.json").read_text(encoding="utf-8"))
    return [shape(f["geometry"]) for f in fc["features"] if f["properties"]["kind"] == "county"][0]


def read_shapes(path):
    fc = json.loads(path.read_text(encoding="utf-8"))
    if path.name == "geo_zcta.json":
        from shapely.geometry import shape
        county = county_outline()
        columns = ["zip", "lon", "lat", "county_share_pct", "shape"]
        rows = []
        for f in sorted(fc["features"], key=lambda f: f["properties"]["zip"]):
            p = f["properties"]
            area = shape(f["geometry"])
            # Share of the ZIP's area inside the Harris County outline. Both shapes are in degrees,
            # which stretches them alike, so the ratio of the two areas is unaffected.
            inside = round(100 * area.intersection(county).area / area.area, 1)
            rows.append({"zip": str(p["zip"]), "lon": p.get("lon"), "lat": p.get("lat"),
                         "county_share_pct": inside, "shape": enc_geometry(f["geometry"])})
        return columns, rows
    order = {"water": 0, "county": 1, "city": 2, "road": 3}
    columns = ["kind", "name", "shape"]
    rows = []
    for f in sorted(fc["features"], key=lambda f: (order.get(f["properties"]["kind"], 9), f["properties"].get("name") or "")):
        p = f["properties"]
        rows.append({"kind": p["kind"], "name": p.get("name") or None, "shape": enc_geometry(f["geometry"])})
    return columns, rows


def write(dataset, rows, meta, source):
    dump = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    text = '{"rows":[\n' + ",\n".join(dump(r) for r in rows) + '\n],\n"meta":' + dump(meta) + "}\n"
    json.loads(text)  # must parse
    out = OUT / (dataset + ".json")
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"  {out.name}: {len(rows)} rows, {out.stat().st_size:,} bytes, from {source}")


def releases():
    """One row per source: the release its figures come from."""
    z, c, h = RELEASES["zillow"], RELEASES["census"], RELEASES["hcad"]
    row = lambda source, name, r, **more: dict(
        {"source": source, "name": name, "published": None, "downloaded": r["downloaded"],
         "years": None, "last_year": None, "tax_year": None}, **more)
    return [
        row("zillow", "Zillow Research", z, published=z["published"]),
        row("census", "Census Bureau, American Community Survey", c, years="%d to %d" % (c["first"], c["last"]), last_year=c["last"]),
        row("hcad", "Harris Central Appraisal District", h, published=h["published"], tax_year=h["tax_year"]),
    ]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    missing = []
    own = Path(__file__).resolve()

    for dataset, (source, scripts, inputs) in DATASETS.items():
        src = DATA / source
        if not src.exists():
            missing.append(source)
            continue
        columns, rows = read_shapes(src) if src.suffix == ".json" else read_table(src)
        meta = [{"label": "Input", "value": inputs}]
        for name in scripts + [own.name]:
            path = HERE / name
            if not path.exists():
                missing.append(name)
                continue
            meta.append({
                "label": name,
                "value": path.read_text(encoding="utf-8"),
                "type": "code",
                "lang": "bash" if name.endswith(".sh") else "python",
            })
        write(dataset, rows, meta, source)

    write("releases", releases(), [
        {"label": "Input", "value": "The size, date and release name each publisher gives for its own files, read when they were downloaded."},
        {"label": "refresh.py", "value": (HERE / "refresh.py").read_text(encoding="utf-8"), "type": "code", "lang": "python"},
    ], "sources.json")

    if missing:
        print("MISSING:", ", ".join(sorted(set(missing))))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
