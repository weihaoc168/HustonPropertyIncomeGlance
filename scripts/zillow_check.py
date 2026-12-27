"""zillow_check.py - re-open the zillow outputs and check them.

Independent of zillow_build.py: it re-derives every output value from the raw
Zillow CSVs with pandas (floats) instead of csv/Decimal and compares.

  python -I zillow_check.py <raw_dir> <zip_universe.csv> <out_dir>

Exits non-zero if any check fails. Prints aggregate figures only.
"""

import math
import os
import re
import sys

import pandas as pd

ZIP_COLUMNS = [
    "zip", "city", "zhvi", "zhvi_month", "zhvi_1y_ago", "zhvi_yoy_pct",
    "zhvi_5y_ago", "zhvi_5y_pct", "zori", "zori_month",
]
HISTORY_COLUMNS = ["zip", "month", "zhvi"]
COUNTY_KEY = "Harris County"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

problems = []


def check(cond, msg):
    if not cond:
        problems.append(msg)
        print("FAIL:", msg)


def load_wide(path, is_zip):
    df = pd.read_csv(path, dtype={"RegionName": str, "StateCodeFIPS": str,
                                  "MunicipalCodeFIPS": str})
    dates = [c for c in df.columns if DATE_RE.match(c)]
    if not is_zip:
        df = df[(df["RegionName"] == COUNTY_KEY) & (df["State"] == "TX")]
    df = df.copy()  # de-fragment before adding a column
    df["key"] = df["RegionName"].str.strip().str.zfill(5) if is_zip else COUNTY_KEY
    return df, dates


def half_up(x):
    """Whole dollars as text, ties rounded up (same convention as the build)."""
    return str(int(math.floor(float(x) + 0.5)))


def shift(date_str, months):
    return (pd.Timestamp(date_str) - pd.DateOffset(months=months) + pd.offsets.MonthEnd(0)).strftime("%Y-%m-%d")


def main(argv):
    raw_dir, universe_path, out_dir = argv[1], argv[2], argv[3]
    zip_path = os.path.join(out_dir, "zillow_zip.csv")
    hist_path = os.path.join(out_dir, "zillow_history.csv")

    # ---- raw bytes: no BOM, no CR, trailing newline ----------------------
    for p in (zip_path, hist_path):
        with open(p, "rb") as fh:
            b = fh.read()
        check(not b.startswith(b"\xef\xbb\xbf"), "BOM in " + p)
        check(b"\r" not in b, "CR line endings in " + p)
        check(b.endswith(b"\n"), "no trailing newline in " + p)
        b.decode("utf-8")
        check(b"$" not in b and b"%" not in b, "currency/percent sign in " + p)

    universe = pd.read_csv(universe_path, dtype=str)["zip"].str.zfill(5).tolist()
    uset = set(universe)

    out = pd.read_csv(zip_path, dtype=str, keep_default_na=False)
    hist = pd.read_csv(hist_path, dtype=str, keep_default_na=False)

    # ---- structure -------------------------------------------------------
    check(list(out.columns) == ZIP_COLUMNS, "zillow_zip.csv columns: %s" % list(out.columns))
    check(list(hist.columns) == HISTORY_COLUMNS, "zillow_history.csv columns: %s" % list(hist.columns))
    check(not out["zip"].duplicated().any(), "duplicate zip in zillow_zip.csv")
    check(not hist.duplicated(["zip", "month"]).any(), "duplicate (zip, month) in zillow_history.csv")
    check((out["zip"] == COUNTY_KEY).sum() == 1, "exactly one Harris County row expected")
    zrows = out[out["zip"] != COUNTY_KEY]
    check(zrows["zip"].str.fullmatch(r"\d{5}").all(), "zip not 5 digits")
    check(set(zrows["zip"]) <= uset, "zip outside universe")
    check(out.loc[out["zip"] == COUNTY_KEY, "city"].iloc[0] == "", "county row city must be empty")
    for col in ("zhvi", "zhvi_1y_ago", "zhvi_5y_ago", "zori"):
        check(out[col].str.fullmatch(r"\d*").all(), "%s not whole number text" % col)
    for col in ("zhvi_yoy_pct", "zhvi_5y_pct"):
        check(out[col].str.fullmatch(r"(-?\d+\.\d)?").all(), "%s not 1-decimal text" % col)
    for col in ("zhvi_month", "zori_month"):
        check(out[col].str.fullmatch(r"(\d{4}-\d{2}-\d{2})?").all(), "%s not a date" % col)
    check(hist["zhvi"].str.fullmatch(r"\d+").all(), "history zhvi not whole number")
    check(hist["month"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").all(), "history month not a date")
    check(set(hist["zip"]) <= set(out["zip"]), "history key not in zillow_zip.csv")
    keys = list(zip(hist["zip"], hist["month"]))
    check(keys == sorted(keys), "history not sorted by zip then month")

    # ---- plausible ranges ------------------------------------------------
    zh = pd.to_numeric(out["zhvi"], errors="coerce")
    zo = pd.to_numeric(out["zori"], errors="coerce")
    yoy = pd.to_numeric(out["zhvi_yoy_pct"], errors="coerce")
    p5 = pd.to_numeric(out["zhvi_5y_pct"], errors="coerce")
    check(zh.dropna().between(50_000, 5_000_000).all(), "zhvi out of plausible range")
    check(zo.dropna().between(500, 10_000).all(), "zori out of plausible range")
    check(yoy.dropna().between(-30, 30).all(), "yoy pct out of plausible range")
    check(p5.dropna().between(-50, 150).all(), "5y pct out of plausible range")
    hz = pd.to_numeric(hist["zhvi"])
    check(hz.between(30_000, 5_000_000).all(), "history zhvi out of plausible range")
    print("zhvi range: %d .. %d   median %d" % (zh.min(), zh.max(), zh.median()))
    print("zori range: %d .. %d   median %d" % (zo.min(), zo.max(), zo.median()))
    print("yoy pct range: %.1f .. %.1f   5y pct range: %.1f .. %.1f" % (yoy.min(), yoy.max(), p5.min(), p5.max()))

    # ---- re-derive from raw with pandas ----------------------------------
    zhvi_zip, zhvi_dates = load_wide(os.path.join(raw_dir, "Zip_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"), True)
    zori_zip, zori_dates = load_wide(os.path.join(raw_dir, "Zip_zori_uc_sfrcondomfr_sm_month.csv"), True)
    zhvi_cty, zhvi_cdates = load_wide(os.path.join(raw_dir, "County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"), False)
    zori_cty, zori_cdates = load_wide(os.path.join(raw_dir, "County_zori_uc_sfrcondomfr_sm_month.csv"), False)
    check(len(zhvi_cty) == 1 and len(zori_cty) == 1, "expected one Harris County, TX row per county file")
    check(not zhvi_zip["key"].duplicated().any(), "duplicate ZIP in raw ZHVI")
    check(not zori_zip["key"].duplicated().any(), "duplicate ZIP in raw ZORI")

    zhvi_all = pd.concat([zhvi_zip[zhvi_zip["key"].isin(uset)], zhvi_cty]).set_index("key")
    zori_all = pd.concat([zori_zip[zori_zip["key"].isin(uset)], zori_cty]).set_index("key")
    zhvi_all = zhvi_all[zhvi_all[zhvi_dates].notna().any(axis=1)]
    zori_all = zori_all[zori_all[zori_dates].notna().any(axis=1)]

    expected_keys = set(zhvi_all.index) | set(zori_all.index)
    check(set(out["zip"]) == expected_keys, "row keys differ from raw coverage: %s" % (set(out["zip"]) ^ expected_keys))

    n_cmp = 0
    pct_rounded_diff = 0
    ties = []
    exp_hist = []
    for _, r in out.iterrows():
        k = r["zip"]
        if k in zhvi_all.index:
            s = zhvi_all.loc[k, zhvi_dates].astype(float).dropna()
            m = s.index.max()
            v = s[m]
            check(r["zhvi_month"] == m, "%s zhvi_month" % k)
            check(r["zhvi"] == half_up(v), "%s zhvi" % k)
            for months, vc, pc in ((12, "zhvi_1y_ago", "zhvi_yoy_pct"), (60, "zhvi_5y_ago", "zhvi_5y_pct")):
                prev_m = shift(m, months)
                if prev_m in s.index:
                    pv = s[prev_m]
                    check(r[vc] == half_up(pv), "%s %s" % (k, vc))
                    check(abs(float(r[pc]) - (v / pv - 1) * 100) <= 0.05 + 1e-9, "%s %s" % (k, pc))
                    alt = (int(r["zhvi"]) / int(r[vc]) - 1) * 100
                    if "%.1f" % alt != r[pc] and not (abs(alt) < 0.05 and r[pc] == "0.0"):
                        pct_rounded_diff += 1
                        print("  note: %s %s = %s from unrounded values (%.5f); from the rounded dollar columns it would be %.5f" % (
                            k, pc, r[pc], (v / pv - 1) * 100, alt))
                else:
                    check(r[vc] == "" and r[pc] == "", "%s %s should be empty" % (k, vc))
            if k != COUNTY_KEY:
                city = zhvi_all.loc[k, "City"]
                check(r["city"] == ("" if pd.isna(city) else str(city).strip()), "%s city" % k)
            q = [d for d in s.index if d >= "2016-03-31" and d[5:7] in ("03", "06", "09", "12")]
            if m not in q:
                q.append(m)
            exp_hist += [(k, d, half_up(s[d])) for d in sorted(q)]
            n_cmp += 1
        else:
            for c in ("zhvi", "zhvi_month", "zhvi_1y_ago", "zhvi_yoy_pct", "zhvi_5y_ago", "zhvi_5y_pct"):
                check(r[c] == "", "%s %s should be empty" % (k, c))
            city = zori_all.loc[k, "City"]
            check(r["city"] == ("" if pd.isna(city) else str(city).strip()), "%s city" % k)
        if k in zori_all.index:
            s = zori_all.loc[k, zori_dates].astype(float).dropna()
            m = s.index.max()
            check(r["zori_month"] == m, "%s zori_month" % k)
            if float(s[m]) % 1 == 0.5:
                ties.append((k, "zori", float(s[m]), r["zori"]))
            check(r["zori"] == half_up(s[m]), "%s zori" % k)
        else:
            check(r["zori"] == "" and r["zori_month"] == "", "%s zori should be empty" % k)

    got_hist = list(zip(hist["zip"], hist["month"], hist["zhvi"]))
    check(got_hist == sorted(exp_hist), "history rows differ from raw (got %d, expected %d)" % (len(got_hist), len(exp_hist)))

    # ---- report ----------------------------------------------------------
    print("zillow_zip.csv rows: %d (%d ZIP rows + 1 county row)" % (len(out), len(zrows)))
    print("  ZIP rows with zhvi: %d   with zori: %d" % ((zrows["zhvi"] != "").sum(), (zrows["zori"] != "").sum()))
    print("  universe ZIPs with no row: %s" % sorted(uset - set(zrows["zip"])))
    print("  rows compared against raw ZHVI: %d" % n_cmp)
    print("  pct cells where rounded-dollar recomputation gives a different 1-decimal value: %d" % pct_rounded_diff)
    print("  latest values that are exact .5 ties (rounded up): %s" % ties)
    print("  empty city cells (ZIP rows): %d" % (zrows["city"] == "").sum())
    print("  city values: %s" % {k: int(n) for k, n in zrows["city"].value_counts().items()})
    print("zillow_history.csv rows: %d, keys: %d, months: %s .. %s" % (
        len(hist), hist["zip"].nunique(), hist["month"].min(), hist["month"].max()))
    per_key = hist.groupby("zip").size()
    print("  rows per key: min %d, max %d" % (per_key.min(), per_key.max()))
    print("  distinct months: %d" % hist["month"].nunique())
    print("latest month - ZIP ZHVI: %s, county ZHVI: %s, ZIP ZORI: %s, county ZORI: %s" % (
        zhvi_dates[-1], zhvi_cdates[-1], zori_dates[-1], zori_cdates[-1]))
    c = out[out["zip"] == COUNTY_KEY].iloc[0]
    print("Harris County:", dict(c))
    check(250_000 <= int(c["zhvi"]) <= 350_000, "Harris County ZHVI outside 250k-350k")
    ranked = zrows[zrows["zhvi"] != ""].assign(v=lambda d: d["zhvi"].astype(int)).sort_values("v", ascending=False).reset_index(drop=True)
    for z in ("77005", "77019"):
        pos = ranked.index[ranked["zip"] == z]
        print("  %s rank by ZHVI: %s of %d (zhvi %s)" % (z, (pos[0] + 1) if len(pos) else "n/a", len(ranked), ranked.loc[pos[0], "zhvi"] if len(pos) else ""))

    if problems:
        print("\n%d check(s) FAILED" % len(problems))
        sys.exit(1)
    print("\nall checks passed")


if __name__ == "__main__":
    main(sys.argv)
