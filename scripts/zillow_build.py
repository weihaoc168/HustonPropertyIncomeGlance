"""zillow_build.py - build zillow_zip.csv and zillow_history.csv.

Reads the four Zillow Research public CSVs (downloaded by zillow_download.sh)
and writes two aggregate files for the Houston / Harris County ZIP map:

  <out_dir>/zillow_zip.csv      one row per universe ZIP that Zillow covers,
                                plus one row whose zip is "Harris County"
  <out_dir>/zillow_history.csv  long format quarter-end ZHVI history

Run (isolated mode, paths as arguments):

  python -I zillow_build.py <raw_dir> <zip_universe.csv> <out_dir>

Only the standard library is used. Values are parsed as Decimal from the raw
text so that rounding is exact and deterministic (round half up).

Definitions
  zhvi          latest non-missing monthly ZHVI, whole dollars
  zhvi_month    month-end date of that value (YYYY-MM-DD)
  zhvi_1y_ago   value in the column exactly 12 months before zhvi_month
  zhvi_5y_ago   value in the column exactly 60 months before zhvi_month
  zhvi_yoy_pct  (latest / 1y-ago - 1) * 100, 1 decimal, from unrounded values
  zhvi_5y_pct   (latest / 5y-ago - 1) * 100, 1 decimal, from unrounded values
  zori          latest non-missing monthly ZORI, whole dollars
  zori_month    month-end date of that value

Nothing is interpolated or estimated: a value Zillow does not publish is an
empty cell, and a universe ZIP absent from both the ZHVI and ZORI ZIP files
gets no row.
"""

import calendar
import csv
import os
import re
import sys
from decimal import Decimal, ROUND_HALF_UP

ZIP_ZHVI = "Zip_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
COUNTY_ZHVI = "County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
ZIP_ZORI = "Zip_zori_uc_sfrcondomfr_sm_month.csv"
COUNTY_ZORI = "County_zori_uc_sfrcondomfr_sm_month.csv"

COUNTY_KEY = "Harris County"
COUNTY_STATE = "TX"
COUNTY_STATE_FIPS = "48"
COUNTY_MUNI_FIPS = "201"

HISTORY_START = "2016-03-31"
QUARTER_END_MONTHS = {3, 6, 9, 12}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

ZIP_COLUMNS = [
    "zip", "city", "zhvi", "zhvi_month", "zhvi_1y_ago", "zhvi_yoy_pct",
    "zhvi_5y_ago", "zhvi_5y_pct", "zori", "zori_month",
]
HISTORY_COLUMNS = ["zip", "month", "zhvi"]


def month_end_shift(date_str, months_back):
    """Month-end date `months_back` months before the month of date_str."""
    y, m = int(date_str[0:4]), int(date_str[5:7])
    idx = y * 12 + (m - 1) - months_back
    y2, m2 = divmod(idx, 12)
    m2 += 1
    return "%04d-%02d-%02d" % (y2, m2, calendar.monthrange(y2, m2)[1])


def to_dec(text):
    text = (text or "").strip()
    if text == "" or text.lower() in ("nan", "na", "null"):
        return None
    return Decimal(text)


def dollars(value):
    """Whole dollars as text, round half up; empty for missing."""
    if value is None:
        return ""
    return str(int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))


def pct_change(latest, earlier):
    """Percent change earlier -> latest, 1 decimal, as text; empty if n/a."""
    if latest is None or earlier is None or earlier == 0:
        return ""
    p = ((latest / earlier) - Decimal(1)) * Decimal(100)
    q = p.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if q == 0:
        q = Decimal("0.0")  # avoid "-0.0"
    return format(q, "f")


def read_wide(path, keep):
    """Read a Zillow wide CSV.

    keep(row_dict) -> key or None. Returns (date_cols, {key: (ids, series)})
    where series maps date -> Decimal for the non-missing months.
    """
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        date_idx = [(i, c) for i, c in enumerate(header) if DATE_RE.match(c)]
        id_idx = [(i, c) for i, c in enumerate(header) if not DATE_RE.match(c)]
        date_cols = [c for _, c in date_idx]
        if date_cols != sorted(date_cols):
            raise SystemExit("date columns not in ascending order: " + path)
        for row in reader:
            ids = {c: (row[i] if i < len(row) else "") for i, c in id_idx}
            key = keep(ids)
            if key is None:
                continue
            if key in out:
                raise SystemExit("duplicate key %r in %s" % (key, path))
            series = {}
            for i, c in date_idx:
                v = to_dec(row[i] if i < len(row) else "")
                if v is not None:
                    series[c] = v
            out[key] = (ids, series)
    return date_cols, out


def latest_of(series):
    """(month, value) of the latest non-missing month, or (None, None)."""
    if not series:
        return None, None
    m = max(series)
    return m, series[m]


def main(argv):
    if len(argv) != 4:
        raise SystemExit(__doc__)
    raw_dir, universe_path, out_dir = argv[1], argv[2], argv[3]

    # ---- ZIP universe (5-character text) ---------------------------------
    with open(universe_path, newline="", encoding="utf-8-sig") as fh:
        universe = [r["zip"].strip().zfill(5) for r in csv.DictReader(fh)]
    if len(universe) != len(set(universe)):
        raise SystemExit("duplicate ZIPs in universe file")
    uset = set(universe)
    print("universe ZIPs:", len(universe))

    def keep_zip(ids):
        z = ids["RegionName"].strip().zfill(5)
        return z if z in uset else None

    def keep_county(ids):
        if (ids["RegionName"].strip() == COUNTY_KEY
                and ids["State"].strip() == COUNTY_STATE):
            return COUNTY_KEY
        return None

    # ---- read the four raw files -----------------------------------------
    zhvi_dates, zhvi_zip = read_wide(os.path.join(raw_dir, ZIP_ZHVI), keep_zip)
    zhvi_cdates, zhvi_cty = read_wide(os.path.join(raw_dir, COUNTY_ZHVI), keep_county)
    zori_dates, zori_zip = read_wide(os.path.join(raw_dir, ZIP_ZORI), keep_zip)
    zori_cdates, zori_cty = read_wide(os.path.join(raw_dir, COUNTY_ZORI), keep_county)

    print("ZIP ZHVI file months:    %s .. %s (%d)" % (zhvi_dates[0], zhvi_dates[-1], len(zhvi_dates)))
    print("County ZHVI file months: %s .. %s (%d)" % (zhvi_cdates[0], zhvi_cdates[-1], len(zhvi_cdates)))
    print("ZIP ZORI file months:    %s .. %s (%d)" % (zori_dates[0], zori_dates[-1], len(zori_dates)))
    print("County ZORI file months: %s .. %s (%d)" % (zori_cdates[0], zori_cdates[-1], len(zori_cdates)))

    if COUNTY_KEY not in zhvi_cty:
        raise SystemExit("Harris County, TX not found in county ZHVI file")
    cids = zhvi_cty[COUNTY_KEY][0]
    if (cids.get("StateCodeFIPS", "").strip().lstrip("0") != COUNTY_STATE_FIPS
            or cids.get("MunicipalCodeFIPS", "").strip().lstrip("0") != COUNTY_MUNI_FIPS):
        raise SystemExit("county row FIPS is not 48201: %r" % cids)
    if COUNTY_KEY in zori_cty:
        c2 = zori_cty[COUNTY_KEY][0]
        if (c2.get("StateCodeFIPS", "").strip().lstrip("0") != COUNTY_STATE_FIPS
                or c2.get("MunicipalCodeFIPS", "").strip().lstrip("0") != COUNTY_MUNI_FIPS):
            raise SystemExit("county ZORI row FIPS is not 48201: %r" % c2)

    # state check for the matched ZIP rows
    for src_name, src in (("ZHVI", zhvi_zip), ("ZORI", zori_zip)):
        bad = sorted(z for z, (ids, _) in src.items() if ids.get("State", "").strip() != "TX")
        if bad:
            raise SystemExit("%s ZIP rows not in TX: %s" % (src_name, bad))

    # drop entities whose series is entirely missing
    zhvi_zip = {z: v for z, v in zhvi_zip.items() if v[1]}
    zori_zip = {z: v for z, v in zori_zip.items() if v[1]}

    # ---- Output 1: zillow_zip.csv ----------------------------------------
    covered = sorted(set(zhvi_zip) | set(zori_zip))
    not_covered = sorted(uset - set(covered))

    def build_row(key, city, zhvi_series, zori_series):
        row = dict.fromkeys(ZIP_COLUMNS, "")
        row["zip"] = key
        row["city"] = city
        m, v = latest_of(zhvi_series)
        if m is not None:
            v1 = zhvi_series.get(month_end_shift(m, 12))
            v5 = zhvi_series.get(month_end_shift(m, 60))
            row["zhvi"] = dollars(v)
            row["zhvi_month"] = m
            row["zhvi_1y_ago"] = dollars(v1)
            row["zhvi_yoy_pct"] = pct_change(v, v1)
            row["zhvi_5y_ago"] = dollars(v5)
            row["zhvi_5y_pct"] = pct_change(v, v5)
        rm, rv = latest_of(zori_series)
        if rm is not None:
            row["zori"] = dollars(rv)
            row["zori_month"] = rm
        return row

    rows = []
    for z in covered:
        ids = (zhvi_zip.get(z) or zori_zip.get(z))[0]
        city = ids.get("City", "").strip()
        rows.append(build_row(
            z, city,
            zhvi_zip[z][1] if z in zhvi_zip else {},
            zori_zip[z][1] if z in zori_zip else {},
        ))
    rows.append(build_row(
        COUNTY_KEY, "",
        zhvi_cty[COUNTY_KEY][1],
        zori_cty[COUNTY_KEY][1] if COUNTY_KEY in zori_cty else {},
    ))

    os.makedirs(out_dir, exist_ok=True)
    zip_out = os.path.join(out_dir, "zillow_zip.csv")
    with open(zip_out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=ZIP_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    # ---- Output 2: zillow_history.csv ------------------------------------
    hist = []
    series_by_key = {z: zhvi_zip[z][1] for z in covered if z in zhvi_zip}
    series_by_key[COUNTY_KEY] = zhvi_cty[COUNTY_KEY][1]
    for key in sorted(series_by_key):
        s = series_by_key[key]
        latest_m, _ = latest_of(s)
        months = [d for d in s
                  if d >= HISTORY_START and int(d[5:7]) in QUARTER_END_MONTHS]
        if latest_m is not None and latest_m not in months:
            months.append(latest_m)
        for d in sorted(months):
            hist.append({"zip": key, "month": d, "zhvi": dollars(s[d])})

    hist_out = os.path.join(out_dir, "zillow_history.csv")
    with open(hist_out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HISTORY_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(hist)

    # ---- log (aggregate figures only) ------------------------------------
    zip_rows = [r for r in rows if r["zip"] != COUNTY_KEY]
    n_zhvi = sum(1 for r in zip_rows if r["zhvi"])
    n_zori = sum(1 for r in zip_rows if r["zori"])
    print("covered universe ZIPs (ZHVI or ZORI): %d of %d" % (len(zip_rows), len(universe)))
    print("  with ZHVI: %d   with ZORI: %d" % (n_zhvi, n_zori))
    print("  ZORI only (no ZHVI):", sorted(r["zip"] for r in zip_rows if not r["zhvi"]))
    print("  no 1y-ago value:", sorted(r["zip"] for r in zip_rows if r["zhvi"] and not r["zhvi_1y_ago"]))
    print("  no 5y-ago value:", sorted(r["zip"] for r in zip_rows if r["zhvi"] and not r["zhvi_5y_ago"]))
    print("not covered (%d): %s" % (len(not_covered), ", ".join(not_covered)))
    for label, col in (("zhvi_month", "zhvi_month"), ("zori_month", "zori_month")):
        counts = {}
        for r in zip_rows:
            if r[col]:
                counts[r[col]] = counts.get(r[col], 0) + 1
        print("  %s distribution: %s" % (label, dict(sorted(counts.items()))))
    crow = rows[-1]
    print("Harris County row:", {k: crow[k] for k in ZIP_COLUMNS})
    top = sorted((r for r in zip_rows if r["zhvi"]), key=lambda r: -int(r["zhvi"]))[:10]
    print("top 10 ZIPs by ZHVI:", [(r["zip"], int(r["zhvi"])) for r in top])
    bottom = sorted((r for r in zip_rows if r["zhvi"]), key=lambda r: int(r["zhvi"]))[:5]
    print("bottom 5 ZIPs by ZHVI:", [(r["zip"], int(r["zhvi"])) for r in bottom])
    print("wrote %s (%d rows)" % (zip_out, len(rows)))
    print("wrote %s (%d rows)" % (hist_out, len(hist)))


if __name__ == "__main__":
    main(sys.argv)
