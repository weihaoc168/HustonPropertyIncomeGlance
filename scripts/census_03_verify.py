"""census_03_verify.py - re-open the census outputs and check them.

Usage:
    python -I census_03_verify.py <raw_dir> <data_dir>

Independent of census_02_build.py: output values are recomputed here from the raw JSON by
fixed ACS column ids (B19001002.., C24010005.. with the female block 36 columns after the
male block) rather than by column names, and compared cell by cell.
Prints aggregate (ZIP / county level) figures only. Exits non-zero on any failure.
"""
import json
import sys
from pathlib import Path

import pandas as pd

CENSUS_COLS = ["zip", "population", "households", "median_income", "median_income_moe",
               "income_topcoded", "inc_lt25k", "inc_25_50k", "inc_50_75k", "inc_75_100k",
               "inc_100_150k", "inc_150_200k", "inc_200k_plus", "owner_occupied_pct",
               "median_home_value_acs", "median_taxes_paid_acs", "median_rent_acs", "employed"]
OCC_COLS = ["zip", "occ_code", "occupation", "major_group", "workers", "share_pct"]
PAY_COLS = ["occ_code", "occupation", "major_group", "workers", "share_pct", "median_earnings"]
OCC_CODES = ["management", "business_finance", "computer_math", "architecture_engineering",
             "science", "community_social", "legal", "education", "arts_media",
             "health_practitioners", "health_technicians", "healthcare_support",
             "protective_service", "food_service", "cleaning_maintenance", "personal_care",
             "sales", "office_admin", "farming", "construction", "installation_repair",
             "production", "transportation", "material_moving"]
MAJOR = ["Management, business, science and arts", "Service", "Sales and office",
         "Natural resources, construction and maintenance",
         "Production, transportation and material moving"]
# male column number in C24010 for each occ_code (female = male + 36); B24011 = male - 1
MALE_COL = dict(zip(OCC_CODES, [5, 6, 8, 9, 10, 12, 13, 14, 15, 17, 18, 20, 21, 24, 25, 26,
                                28, 29, 31, 32, 33, 35, 36, 37]))
MG_OF = dict(zip(OCC_CODES, [MAJOR[0]] * 11 + [MAJOR[1]] * 5 + [MAJOR[2]] * 2 + [MAJOR[3]] * 3 + [MAJOR[4]] * 3))
INC = {"inc_lt25k": range(2, 6), "inc_25_50k": range(6, 11), "inc_50_75k": range(11, 13),
       "inc_75_100k": range(13, 14), "inc_100_150k": range(14, 16), "inc_150_200k": range(16, 17),
       "inc_200k_plus": range(17, 18)}
COUNTY, COUNTY_LABEL = "05000US48201", "Harris County"

fails = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def raw_bytes_ok(path):
    b = path.read_bytes()
    return (not b.startswith(b"\xef\xbb\xbf")) and b"\r" not in b and b.endswith(b"\n")


def num(s):
    return pd.to_numeric(s, errors="raise")


def main():
    raw_dir, data_dir = Path(sys.argv[1]), Path(sys.argv[2])
    uni = pd.read_csv(data_dir / "zip_universe.csv", dtype=str)["zip"].tolist()
    J = {n: json.loads((raw_dir / n).read_text(encoding="utf-8")) for n in (
        "cr_B01003_B19013_B19001.json", "cr_B25003_B25077.json", "cr_B25103_B25064.json",
        "cr_C24010.json", "cr_B24011_county.json")}
    for n, d in J.items():
        check(d["release"]["id"] == "acs2024_5yr", "%s release is %s" % (n, d["release"]["name"]))

    def geoid(z):
        return COUNTY if z == COUNTY_LABEL else "86000US" + z

    def val(fname, z, table, colnum, kind="estimate"):
        v = J[fname]["data"][geoid(z)][table][kind].get("%s%03d" % (table, colnum))
        return None if v is None or v < -100000000 else v

    def same(cell, v, nd=None):
        """compare a CSV text cell with a raw value (None <-> empty)."""
        if v is None:
            return cell == ""
        if cell == "":
            return False
        return abs(float(cell) - float(v)) < (1e-9 if nd is None else 0.05 + 1e-9)

    # ------------------------------------------------------------------ zip_census.csv
    p = data_dir / "zip_census.csv"
    check(raw_bytes_ok(p), "zip_census.csv: UTF-8 no BOM, LF line ends")
    c = pd.read_csv(p, dtype=str, keep_default_na=False, encoding="utf-8")
    check(list(c.columns) == CENSUS_COLS, "zip_census.csv columns exactly as specified")
    check(len(c) == 144, "zip_census.csv has 144 rows (got %d)" % len(c))
    check(c["zip"].is_unique, "zip_census.csv zip values unique")
    check(c["zip"].tolist() == uni + [COUNTY_LABEL], "zip_census.csv = 143 universe ZIPs in order + Harris County")
    check(all(len(z) == 5 and z.isdigit() for z in c["zip"][:-1]), "ZIPs are 5-digit text")
    bad_chars = c.apply(lambda s: s.str.contains(r"[$%]| ", regex=True)).drop(columns=["zip"]).values.sum()
    check(bad_chars == 0, "no $, % or spaces in numeric cells")
    for col in CENSUS_COLS[1:]:
        if col == "owner_occupied_pct":
            okfmt = c[col].str.fullmatch(r"\d+\.\d|").all()
        else:
            okfmt = c[col].str.fullmatch(r"\d+|").all()
        check(okfmt, "zip_census.%s plain-number format (empty cells: %d)" % (col, (c[col] == "").sum()))
    mism = []
    for _, r in c.iterrows():
        z = r["zip"]
        f1, f2, f3, f4 = list(J)[:4]
        exp = {"population": val(f1, z, "B01003", 1), "households": val(f1, z, "B19001", 1),
               "median_income": val(f1, z, "B19013", 1),
               "median_income_moe": val(f1, z, "B19013", 1, "error"),
               "median_home_value_acs": val(f2, z, "B25077", 1),
               "median_taxes_paid_acs": val(f3, z, "B25103", 1),
               "median_rent_acs": val(f3, z, "B25064", 1),
               "employed": val(f4, z, "C24010", 1)}
        for k, rng in INC.items():
            exp[k] = sum(val(f1, z, "B19001", i) for i in rng)
        for k, v in exp.items():
            if not same(r[k], v):
                mism.append((z, k))
        occ_u, own = val(f2, z, "B25003", 1), val(f2, z, "B25003", 2)
        if occ_u:
            if not same(r["owner_occupied_pct"], 100.0 * own / occ_u, nd=1):
                mism.append((z, "owner_occupied_pct"))
        elif r["owner_occupied_pct"] != "":
            mism.append((z, "owner_occupied_pct"))
        mi = exp["median_income"]
        if r["income_topcoded"] != ("1" if (mi is not None and mi >= 250001) else "0"):
            mism.append((z, "income_topcoded"))
    check(not mism, "zip_census.csv equals raw API values, recomputed by column id (mismatches: %s)" % mism[:10])
    n = c.replace("", pd.NA)
    inc_sum = sum(num(c[k]) for k in INC)
    check((inc_sum == num(c["households"])).all(), "7 income brackets sum to households in every row")
    z = c[c["zip"] != COUNTY_LABEL]
    check(int(num(z["population"]).min()) > 0, "population > 0 everywhere (min %d, max %d)" % (
        num(z["population"]).min(), num(z["population"]).max()))
    mi = num(n["median_income"].dropna())
    check(mi.between(10000, 250001).all(), "median_income within 10,000..250,001 (min %d, max %d, missing %d)" % (
        mi.min(), mi.max(), n["median_income"].isna().sum()))
    op = num(n["owner_occupied_pct"].dropna())
    check(op.between(0, 100).all(), "owner_occupied_pct within 0..100 (min %.1f, max %.1f, missing %d)" % (
        op.min(), op.max(), n["owner_occupied_pct"].isna().sum()))
    hv = num(n["median_home_value_acs"].dropna())
    check(hv.between(30000, 2000001).all(), "median_home_value_acs plausible (min %d, max %d, missing %d)" % (
        hv.min(), hv.max(), n["median_home_value_acs"].isna().sum()))
    tx = num(n["median_taxes_paid_acs"].dropna())
    check(tx.between(199, 10001).all(), "median_taxes_paid_acs within 199..10,001 (min %d, max %d, missing %d, at cap 10001: %d)" % (
        tx.min(), tx.max(), n["median_taxes_paid_acs"].isna().sum(), (tx == 10001).sum()))
    rt = num(n["median_rent_acs"].dropna())
    check(rt.between(99, 3501).all(), "median_rent_acs within 99..3,501 (min %d, max %d, missing %d, at cap 3501: %d)" % (
        rt.min(), rt.max(), n["median_rent_acs"].isna().sum(), (rt == 3501).sum()))
    check((num(c["employed"]) <= num(c["population"])).all(), "employed <= population in every row")
    check((num(c["households"]) <= num(c["population"])).all(), "households <= population in every row")
    county = c[c["zip"] == COUNTY_LABEL].iloc[0]
    check(70000 <= int(county["median_income"]) <= 80000,
          "Harris County median household income %s is within 70,000..80,000" % county["median_income"])
    rank = z.assign(mi=pd.to_numeric(z["median_income"].replace("", pd.NA))).sort_values("mi", ascending=False)
    top = rank["zip"].head(5).tolist()
    check("77005" in top, "77005 is among the 5 highest-income ZIPs: %s" % [
        (a, int(b)) for a, b in zip(rank["zip"].head(5), rank["mi"].head(5))])
    print("     Harris County row: " + ", ".join("%s=%s" % (k, county[k]) for k in CENSUS_COLS[1:]))
    zsum = int(num(z["population"]).sum())
    print("     sum of ZIP populations %d vs county %s (ZCTAs cross the county line, so not equal)" % (
        zsum, county["population"]))
    u = pd.read_csv(data_dir / "zip_universe.csv", dtype=str)
    if "population" in u.columns:
        d = (num(u["population"]).values != num(z["population"]).values).sum()
        print("     population differs from zip_universe.csv population in %d of 143 ZIPs" % d)

    # ------------------------------------------------------------- zip_occupations.csv
    p = data_dir / "zip_occupations.csv"
    check(raw_bytes_ok(p), "zip_occupations.csv: UTF-8 no BOM, LF line ends")
    o = pd.read_csv(p, dtype=str, keep_default_na=False, encoding="utf-8")
    check(list(o.columns) == OCC_COLS, "zip_occupations.csv columns exactly as specified")
    check(len(o) == 144 * 24, "zip_occupations.csv has (143+1)x24 = 3456 rows (got %d)" % len(o))
    check(not o.duplicated(["zip", "occ_code"]).any(), "no duplicate (zip, occ_code)")
    check(o["zip"].tolist() == [zz for zz in uni + [COUNTY_LABEL] for _ in OCC_CODES], "every geography present, in order")
    check(o["occ_code"].tolist() == OCC_CODES * 144, "24 occ_codes in the specified order for every geography")
    check(set(o["major_group"]) == set(MAJOR), "major_group uses exactly the five specified spellings")
    check((o["major_group"] == o["occ_code"].map(MG_OF)).all(), "major_group matches the ACS hierarchy for every occ_code")
    check(o.groupby("occ_code")["occupation"].nunique().eq(1).all() and o["occupation"].nunique() == 24,
          "one distinct occupation label per occ_code")
    check(o["workers"].str.fullmatch(r"\d+").all(), "workers are whole numbers, none empty")
    check(o["share_pct"].str.fullmatch(r"\d+\.\d").all(), "share_pct has 1 decimal, none empty")
    f4 = "cr_C24010.json"
    mism = []
    for r in o.itertuples(index=False):
        m = MALE_COL[r.occ_code]
        w = val(f4, r.zip, "C24010", m) + val(f4, r.zip, "C24010", m + 36)
        emp = val(f4, r.zip, "C24010", 1)
        if not same(r.workers, w) or not same(r.share_pct, 100.0 * w / emp, nd=1):
            mism.append((r.zip, r.occ_code))
    check(not mism, "workers/share_pct equal raw C24010 male+female by column id (mismatches: %s)" % mism[:10])
    o["w"] = num(o["workers"])
    o["s"] = num(o["share_pct"])
    tot = o.groupby("zip", sort=False)["w"].sum()
    emp = num(c.set_index("zip")["employed"])
    bad = [k for k in tot.index if tot[k] != emp[k]]
    check(not bad, "24 groups sum to employed in every geography (not matching: %s)" % bad)
    ssum = o.groupby("zip", sort=False)["s"].sum()
    check(ssum.between(99.0, 101.0).all(), "share_pct sums to about 100 per geography (min %.1f, max %.1f)" % (ssum.min(), ssum.max()))

    # --------------------------------------------------------------- occupation_pay.csv
    p = data_dir / "occupation_pay.csv"
    check(raw_bytes_ok(p), "occupation_pay.csv: UTF-8 no BOM, LF line ends")
    pay = pd.read_csv(p, dtype=str, keep_default_na=False, encoding="utf-8")
    check(list(pay.columns) == PAY_COLS, "occupation_pay.csv columns exactly as specified")
    check(pay["occ_code"].tolist() == OCC_CODES, "occupation_pay.csv has the 24 occ_codes in order")
    co = o[o["zip"] == COUNTY_LABEL].reset_index(drop=True)
    check((pay[["occ_code", "occupation", "major_group", "workers", "share_pct"]].values ==
           co[["occ_code", "occupation", "major_group", "workers", "share_pct"]].values).all(),
          "occupation_pay.csv labels/workers/share equal the Harris County rows of zip_occupations.csv")
    f5 = "cr_B24011_county.json"
    mism = [r.occ_code for r in pay.itertuples(index=False)
            if not same(r.median_earnings, val(f5, COUNTY_LABEL, "B24011", MALE_COL[r.occ_code] - 1))]
    check(not mism, "median_earnings equal raw B24011 by column id (mismatches: %s)" % mism)
    me = num(pay["median_earnings"].replace("", pd.NA).dropna())
    check(len(me) == 24 and me.between(2500, 250000).all(),
          "median_earnings published for all 24 groups, none at an open-ended code (min %d, max %d)" % (me.min(), me.max()))
    print(pay.to_string(index=False))

    print("\n%d checks failed" % len(fails))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
