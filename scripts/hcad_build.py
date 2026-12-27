#!/usr/bin/env python
"""hcad_build.py - ZIP-level aggregates of single-family homes from the HCAD appraisal roll.

Source: Harris Central Appraisal District public data (https://hcad.org/pdata/pdata-property-downloads.html)
  Real_acct_owner.zip      -> real_acct.txt (one row per real-property account)
  Real_jur_exempt.zip      -> jur_value.txt, jur_exempt_cd.txt, jur_tax_dist_exempt_value_rate.txt
  Code_description_real.zip-> desc_r_01_state_class.txt

Usage (run isolated, paths as arguments):
  python -I hcad_build.py RAW_DIR ZIP_UNIVERSE_CSV OUT_DIR [TAX_YEAR]

PRIVACY: the raw files contain owner names and mailing addresses. This script reads only the
columns listed in ACCT_COLS (no names, no addresses other than the site ZIP), keeps account
rows in memory only, never prints or writes an account-level row, and writes ZIP-level
aggregates only, for ZIPs with at least MIN_HOMES homes.

Outputs:
  OUT_DIR/hcad_zip.csv        one row per universe ZIP with >= 30 qualifying homes + one "Harris County" row
  OUT_DIR/hcad_tax_rates.csv  the 20 taxing jurisdictions that tax the most qualifying homes

Method (evidence for each point is printed by hcad_checks.py):
  home            = account with state_class A1, tot_mkt_val > 0 and bld_val > 0; ZIP = site_addr_3[:5]
  market value    = tot_mkt_val; appraised value = tot_appr_val (market value after the homestead cap)
  living area     = bld_ar (sum of heated area of the account's buildings), zeros ignored
  year built      = yr_impr (earliest year built among the account's buildings), 0/blank/<1800 ignored
  homestead       = 'RES' among the account's exemption codes in jur_exempt_cd.txt
  rate            = 'curr' of jur_tax_dist_exempt_value_rate.txt (roll year's adopted rate per 100);
                    'prop' is the prior year's adopted rate
  estimated bill  = sum over the account's jur_value rows of taxable_val x rate / 100, leaving out
                    rows of jurisdiction type Z (TIRZ / TIF zones and management-district assessments)
  no bill is estimated (home left out of median bill, effective rate and levy, kept everywhere else)
                    when a jurisdiction value is 'Not Certified' or when the Harris County row (040)
                    does not carry 100% of the account
  effective rate  = 100 x sum(bills) / sum(market value), both over homes with a bill estimate
  medians and whole numbers are rounded half up
"""
import csv
import math
import sys
import zipfile

import numpy as np
import pandas as pd

MIN_HOMES = 30
BIG_UNIT = 5000              # a taxing unit reaching this many homes must have a rate for the year
STATE_CLASS = "A1"            # "Real, Residential, Single-Family" (desc_r_01_state_class.txt)
ACCT_COLS = ["acct", "yr", "site_addr_3", "state_class", "yr_impr", "bld_ar",
             "bld_val", "tot_appr_val", "tot_mkt_val"]
CHUNK = 2_000_000
NON_TAX_TYPE = "Z"            # jur_value.tp_cd "TIRZ / TIFS": not a taxing jurisdiction (see below)

# Abbreviations used in HCAD district names -> readable words (which district it is does not change).
ABBR = {"HC": "Harris County", "CO": "County", "EMERG": "Emergency", "SERV": "Services",
        "SRV": "Services", "DIST": "District", "CNTRL": "Control", "AUTHY": "Authority",
        "HOSP": "Hospital", "EDUC": "Education", "DEPT": "Department", "SYS": "System",
        "COM": "Community", "COL": "College", "MGMT": "Management", "MGT": "Management",
        "IMPR": "Improvement", "CNTS": "Counties", "REG": "Regional"}
KEEP_UPPER = {"ISD", "CISD", "MUD", "PUD", "UD", "WCID", "FWSD", "MSD", "ID", "TIRZ", "DA",
              "EMS", "ESD", "WA", "NW", "NE", "SW", "SE"}
SMALL = {"OF", "AND", "THE", "AT", "FOR"}
# Names whose HCAD abbreviation drops a word of the district's name.
NAME_OVERRIDE = {"041": "Harris County Flood Control District",
                 "044": "Harris County Department of Education"}


def clean_name(code, name):
    if code in NAME_OVERRIDE:
        return NAME_OVERRIDE[code]
    words = name.strip().split()
    out = []
    for i, w in enumerate(words):
        u = w.upper()
        if u in ABBR:
            out.append(ABBR[u])
        elif u == "D" and i == len(words) - 1 and i > 0:
            out.append("District")
        elif u in KEEP_UPPER:
            out.append(u)
        elif u in SMALL and i > 0:
            out.append(u.lower())
        else:
            out.append("-".join(p.capitalize() for p in w.split("-")))
    return " ".join(out)


def half_up(x):
    """Round to the nearest whole number, .5 upward; empty string for a missing value."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    return str(int(math.floor(float(x) + 0.5)))


def fmt(x, nd):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    return f"{x:.{nd}f}"


def fmt_rate(x):
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return s if s else "0"


def read_member(zpath, member, **kw):
    with zipfile.ZipFile(zpath) as z:
        with z.open(member) as f:
            return pd.read_csv(f, sep="\t", dtype=str, encoding="latin-1", keep_default_na=False,
                               quoting=csv.QUOTE_NONE, **kw)


def count_lines(zpath, member):
    n = 0
    with zipfile.ZipFile(zpath) as z:
        with z.open(member) as f:
            while True:
                b = f.read(1 << 24)
                if not b:
                    break
                n += b.count(b"\n")
    return n


def main():
    raw, universe_csv, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    tax_year = int(sys.argv[4]) if len(sys.argv) > 4 else 2026
    acct_zip = f"{raw}/Real_acct_owner.zip"
    jur_zip = f"{raw}/Real_jur_exempt.zip"
    code_zip = f"{raw}/Code_description_real.zip"

    universe = pd.read_csv(universe_csv, dtype=str)["zip"].str.strip()
    assert universe.is_unique and universe.str.fullmatch(r"\d{5}").all()
    uni = set(universe)
    print(f"universe ZIPs: {len(uni)}")

    # ---- code table: what the state classes mean -------------------------------------------
    sc = read_member(code_zip, "desc_r_01_state_class.txt")
    sc.columns = [c.strip() for c in sc.columns]
    sc = {r.Code.strip(): r.Description.strip() for r in sc.itertuples()}
    print(f"state class {STATE_CLASS} = {sc.get(STATE_CLASS)}")

    # ---- tax rates (district level, no personal data) --------------------------------------
    # Columns: RP_TYPE, tax_dist, name, exempt_cd, prop, curr, exempt_val, exempt_rate.
    # One row per district x exemption code; prop/curr repeat on every row of a district.
    # Verified (see hcad_checks.py): 'curr' = the roll year's adopted rate, 'prop' = the prior
    # year's adopted rate, both per 100 dollars of taxable value.
    rt = read_member(jur_zip, "jur_tax_dist_exempt_value_rate.txt")
    for c in rt.columns:
        rt[c] = rt[c].str.strip()
    assert (rt.groupby("tax_dist")[["name", "prop", "curr"]].nunique() == 1).all().all()
    rates = rt.drop_duplicates("tax_dist")[["tax_dist", "name", "prop", "curr"]].copy()
    rates["rate"] = pd.to_numeric(rates["curr"])
    rates["prior"] = pd.to_numeric(rates["prop"])
    rates = rates.set_index("tax_dist")
    print(f"districts in rate table: {len(rates)}; with {tax_year} rate > 0: {(rates.rate > 0).sum()}; "
          f"rate 0 but prior > 0: {((rates.rate == 0) & (rates.prior > 0)).sum()}")
    main_d = ["040", "041", "042", "043", "044", "061", "001", "048"]
    print("main jurisdictions (code, rate, prior):",
          [(d, float(rates.rate[d]), float(rates.prior[d])) for d in main_d])
    # A roll is certified before its rates are adopted: they are then 0, or still the year before's.
    if not (rates.rate.reindex(main_d) > 0).all() or (rates.rate.reindex(main_d) == rates.prior.reindex(main_d)).all():
        raise SystemExit("rates not adopted yet: a main taxing unit has no rate for %d" % tax_year)

    # ---- accounts ---------------------------------------------------------------------------
    a = read_member(acct_zip, "real_acct.txt", usecols=ACCT_COLS)
    n_lines = count_lines(acct_zip, "real_acct.txt")
    print(f"real_acct rows read: {len(a)} (file lines incl. header: {n_lines})")
    for c in a.columns:
        a[c] = a[c].str.strip()
    assert a.acct.is_unique
    print("roll year(s) in real_acct:", a.yr.value_counts().to_dict())
    vc = a.state_class.value_counts()
    print("accounts by residential state class:",
          {k: (int(vc.get(k, 0)), sc.get(k)) for k in ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4",
                                                        "Z1", "Z2", "Z3", "Z4", "Z5", "M3"]})
    print("rows whose state_class is not a known code (malformed):",
          int((~a.state_class.isin(set(sc))).sum()))
    for c in ["yr_impr", "bld_ar", "bld_val", "tot_appr_val", "tot_mkt_val"]:
        a[c] = pd.to_numeric(a[c], errors="coerce")
    a1 = a[a.state_class == STATE_CLASS]
    q = a1[(a1.tot_mkt_val > 0) & (a1.bld_val > 0)].copy()
    del a, a1
    print(f"{STATE_CLASS} accounts: {int(vc.get(STATE_CLASS, 0))}; qualifying (market > 0 and building value > 0): {len(q)}")
    q["zip"] = q.site_addr_3.str[:5]
    q.loc[~q.zip.str.fullmatch(r"\d{5}"), "zip"] = ""
    q["sqft"] = q.bld_ar.where(q.bld_ar > 0)
    # year: zeros/blanks ignored; a year before 1800 or after the roll year is not a year built
    q["year"] = q.yr_impr.where((q.yr_impr >= 1800) & (q.yr_impr <= tax_year))
    print(f"qualifying homes: blank/invalid site ZIP {int((q.zip == '').sum())}; "
          f"in universe ZIPs {int(q.zip.isin(uni).sum())}; "
          f"building area 0/blank {int(q.sqft.isna().sum())}; "
          f"year improved 0/blank {int((q.yr_impr.fillna(0) == 0).sum())}, implausible {int((q.yr_impr > 0).sum() - q.year.notna().sum())}")
    q = q.set_index("acct")
    qidx = pd.Index(q.index)

    # ---- homestead exemption: jur_exempt_cd has one row per account, exempt_cat = space-separated codes
    e = read_member(jur_zip, "jur_exempt_cd.txt")
    for c in e.columns:
        e[c] = e[c].str.strip()
    assert e.acct.is_unique
    e = e[e.acct.isin(qidx)]
    toks = e.exempt_cat.str.split()
    has_res = toks.apply(lambda l: "RES" in l)
    has_par = toks.apply(lambda l: ("PAR" in l) or ("APR" in l))
    q["homestead"] = False
    q.loc[e.acct[has_res].values, "homestead"] = True
    print(f"homes with RES (residential homestead): {int(has_res.sum())}; "
          f"with only a partial/apportioned homestead (PAR/APR, not counted): {int((has_par & ~has_res).sum())}")
    del e, toks

    # ---- jurisdiction values: bill = sum over districts of taxable_val x rate / 100 --------
    # jur_value.appraised_val / taxable_val are already apportioned by pct_district (checked in
    # hcad_checks.py), so taxable_val is used as is. Uncertified accounts carry the text
    # 'Not Certified' instead of a number. Rows are kept in memory as compact arrays only.
    COUNTY = "040"                                           # Harris County, on every account
    rate_map = rates.rate.to_dict()
    prior_map = rates.prior.to_dict()
    parts = []
    total_rows = 0
    with zipfile.ZipFile(jur_zip) as z:
        with z.open("jur_value.txt") as f:
            for ch in pd.read_csv(f, sep="\t", dtype=str, encoding="latin-1", keep_default_na=False,
                                  quoting=csv.QUOTE_NONE, chunksize=CHUNK,
                                  usecols=["acct", "tax_district", "tp_cd", "pct_district", "taxable_val"]):
                total_rows += len(ch)
                ai = qidx.get_indexer(ch.acct.str.strip())
                keep = ai >= 0
                ch = ch[keep]
                tv = ch.taxable_val.str.strip()
                nc = tv.eq("Not Certified").to_numpy()
                tax = pd.to_numeric(tv, errors="coerce").to_numpy()
                assert (np.isnan(tax) == nc).all(), "unexpected non-numeric taxable value"
                parts.append(pd.DataFrame({
                    "ai": ai[keep].astype("int32"),
                    "dist": ch.tax_district.str.strip().to_numpy(),
                    "tp": ch.tp_cd.str.strip().to_numpy(),
                    "pct": pd.to_numeric(ch.pct_district.str.strip()).to_numpy(),
                    "tax": tax,
                    "nc": nc,
                }))
    jr = pd.concat(parts, ignore_index=True)
    del parts
    jr["rate"] = jr.dist.map(rate_map)
    jr["prior"] = jr.dist.map(prior_map)
    print(f"jur_value rows read: {total_rows}; rows for qualifying homes: {len(jr)}; "
          f"rows with a district missing from the rate table: {int(jr.rate.isna().sum())}; "
          f"duplicate account/district rows: {int(jr.duplicated(['ai', 'dist']).sum())}")
    # Every unit that taxes many homes must have its rate too, or bills there would come out far too low.
    reach = jr[(jr.tp != NON_TAX_TYPE) & (jr.rate == 0) & (jr.prior > 0)].groupby("dist").ai.nunique()
    if (reach >= BIG_UNIT).any():
        raise SystemExit("rates not adopted yet: %s" % ", ".join(clean_name(d, rates.name[d]) for d in reach.index[reach >= BIG_UNIT]))
    # Jurisdiction type Z ("TIRZ / TIFS" in desc_r_13_real_jurisdiction_type.txt) is not counted
    # as a taxing jurisdiction of a home: tax-increment zones levy nothing (rate 0), and the
    # management / improvement districts HCAD files under Z carry an assessment rate that is not
    # a property tax billed by the Harris County Tax Office (none of the type-Z districts is on
    # the Tax Office's adopted-rate list) and generally falls on commercial property.
    jr["levies"] = (jr.tp != NON_TAX_TYPE) & (jr.rate > 0)
    jr["bill"] = (jr.tax * jr.rate / 100.0).where(jr.tp != NON_TAX_TYPE, 0.0)   # NaN where not certified
    jr["bill_literal"] = jr.tax * jr.rate / 100.0            # diagnostics only: type Z included
    n = len(q)
    ai = jr.ai.to_numpy()
    q["jur_rows"] = np.bincount(ai, minlength=n)
    q["not_certified"] = np.bincount(ai, weights=jr.nc.to_numpy().astype(float), minlength=n) > 0
    q["partial"] = np.bincount(ai, weights=(jr.pct.to_numpy() != 1).astype(float), minlength=n) > 0
    cty = jr[jr.dist == COUNTY]
    share = np.full(n, np.nan)
    share[cty.ai.to_numpy()] = cty.pct.to_numpy()
    q["county_share"] = share
    q["bill"] = np.bincount(ai, weights=jr.bill.fillna(0).to_numpy(), minlength=n)
    # A bill is estimated only where the roll carries the home's whole taxable value:
    #  (1) every jurisdiction value is certified, and
    #  (2) the Harris County row carries 100% of the account (not 0% or a fraction - those are
    #      newly split accounts and parcels crossing the county line, whose remaining value is
    #      taxed through another account or another county's roll).
    q["has_bill"] = (q.jur_rows > 0) & (~q.not_certified) & (q.county_share == 1)
    q.loc[~q.has_bill, "bill"] = np.nan
    print(f"homes with no jurisdiction rows: {int((q.jur_rows == 0).sum())}; without a Harris County ({COUNTY}) row: {int(q.county_share.isna().sum())}")
    print(f"homes with 'Not Certified' jurisdiction values (no bill estimated): {int(q.not_certified.sum())} "
          f"= {100 * q.not_certified.mean():.2f}% of homes, "
          f"{100 * q.tot_mkt_val[q.not_certified].sum() / q.tot_mkt_val.sum():.2f}% of market value")
    print(f"homes whose Harris County share is 0%: {int((q.county_share == 0).sum())}; a fraction: "
          f"{int(((q.county_share > 0) & (q.county_share < 1)).sum())}; other than 0-1: {int((q.county_share > 1).sum())} (no bill estimated)")
    print(f"homes with a bill estimate: {int(q.has_bill.sum())} of {n} ({100 * q.has_bill.mean():.2f}%); "
          f"of these with an estimated bill of 0: {int((q.bill == 0).sum())}; "
          f"with some other district at a partial share (kept): {int((q.partial & q.has_bill).sum())}")
    lit = np.bincount(ai, weights=jr.bill_literal.fillna(0).to_numpy(), minlength=n)
    print(f"LITERAL alternative for reconciliation (every jur_value row x rate, type Z included, uncertified rows as 0, "
          f"all qualifying homes): county sum {lit.sum():.0f}, median {np.median(lit):.0f}")
    jr["has_bill"] = q.has_bill.to_numpy()[ai]
    jr["zip"] = q.zip.to_numpy()[ai]

    # ---- aggregation ------------------------------------------------------------------------
    def agg(df):
        b = df[df.has_bill]
        levy = float(b.bill.sum())
        mv = float(b.tot_mkt_val.sum())
        return {
            "tax_year": str(tax_year),
            "homes": str(len(df)),
            "median_market_value": half_up(df.tot_mkt_val.median()),
            "median_appraised_value": half_up(df.tot_appr_val.median()),
            "median_tax_bill_est": half_up(b.bill.median()) if len(b) else "",
            "effective_tax_rate_pct": fmt(100.0 * levy / mv, 2) if mv > 0 else "",
            "median_living_area_sqft": half_up(df.sqft.median()),
            "median_year_built": half_up(df.year.median()),
            "homestead_pct": fmt(100.0 * df.homestead.mean(), 1),
            "total_levy_est": half_up(levy) if len(b) else "",
        }

    cols = ["zip", "tax_year", "homes", "median_market_value", "median_appraised_value",
            "median_tax_bill_est", "effective_tax_rate_pct", "median_living_area_sqft",
            "median_year_built", "homestead_pct", "total_levy_est"]
    rows, small, diag = [], [], []
    by_zip = dict(tuple(q[q.zip.isin(uni)].groupby("zip", sort=True)))
    for zp in sorted(uni):
        df = by_zip.get(zp)
        nz = 0 if df is None else len(df)
        if nz < MIN_HOMES:
            small.append(zp)
            continue
        r = {"zip": zp}
        r.update(agg(df))
        rows.append(r)
        diag.append((zp, nz, 100 * (1 - df.has_bill.mean())))
    county = {"zip": "Harris County"}
    county.update(agg(q))
    rows.append(county)
    out = pd.DataFrame(rows, columns=cols)
    out.to_csv(f"{out_dir}/hcad_zip.csv", index=False, encoding="utf-8", lineterminator="\n")
    print(f"wrote hcad_zip.csv: {len(out)} rows ({len(out) - 1} ZIPs + county row)")
    print(f"universe ZIPs with fewer than {MIN_HOMES} homes (no row): {small}")
    dg = pd.DataFrame(diag, columns=["zip", "homes", "pct_no_bill"])
    print(f"per-ZIP share of homes without a bill estimate: median {dg.pct_no_bill.median():.2f}%, max {dg.pct_no_bill.max():.2f}%; "
          f"ZIPs above 2%: {[(a, round(b, 1)) for a, b in zip(dg.zip, dg.pct_no_bill) if b > 2]}")

    # ---- tax-rate table: top 20 districts by qualifying homes -------------------------------
    # homes_taxed = qualifying homes with a jur_value row for the district;
    # levy_est = the district's part of the estimated bills (homes with a bill estimate only).
    jb = jr[jr.has_bill]
    td = pd.DataFrame({"homes_taxed": jr.groupby("dist").size(),
                       "levy": jb.groupby("dist").bill.sum(),
                       "tp": jr.groupby("dist").tp.first()})
    td["levy"] = td.levy.fillna(0.0)
    td = td.join(rates[["name", "rate", "prior"]], how="left")
    print(f"sum of all district levies: {td.levy.sum():.0f} (county total_levy_est: {county['total_levy_est']})")
    # districts whose roll-year rate is 0 in the file although they levied the year before
    zero = td[(td.rate == 0) & (td.prior > 0) & (td.tp != NON_TAX_TYPE)]
    zr = jb[jb.dist.isin(zero.index)]
    what_if = (zr.tax * zr.prior / 100.0)
    print(f"districts taxing qualifying homes whose {tax_year} rate is 0 in the file but prior > 0 "
          f"(treated as 0, nothing assumed): {len(zero)} districts;",
          [(d, clean_name(d, r["name"]), int(r.homes_taxed), float(r.prior)) for d, r in zero.iterrows()])
    print(f"  levy these districts would add at their prior-year rate: {what_if.sum():.0f} "
          f"= {100 * what_if.sum() / td.levy.sum():.3f}% of the county levy estimate")
    wz = what_if.groupby(zr.zip).sum()
    zl = jb.groupby("zip").bill.sum()
    wz = (100 * wz / zl.reindex(wz.index)).sort_values(ascending=False)
    print("  ZIPs where that would add more than 0.5% to the ZIP levy (pct):",
          {k: round(float(v), 2) for k, v in wz[wz > 0.5].items() if k in uni})
    # what the excluded type-Z rows would add if they were counted (diagnostics only)
    zt = jb[(jb.tp == NON_TAX_TYPE) & (jb.rate > 0)]
    print(f"type-Z (TIRZ / management district) rows with a rate > 0, NOT counted in bills: "
          f"{zt.dist.nunique()} districts, {len(zt)} home-rows; counting them would add {zt.bill_literal.sum():.0f} "
          f"= {100 * zt.bill_literal.sum() / td.levy.sum():.3f}% to the county levy estimate "
          f"(literal total {jb.bill_literal.sum():.0f})")
    print("  largest:", [(d, clean_name(d, rates.name[d]), float(rates.rate[d]), int(c), round(float(l)))
                         for d, c, l in zt.groupby("dist").bill_literal.agg(["size", "sum"]).sort_values("sum", ascending=False).head(15).itertuples()])
    zz = (100 * zt.groupby("zip").bill_literal.sum() / zl).dropna().sort_values(ascending=False)
    print("  ZIPs where counting them would add more than 1% to the ZIP levy (pct):",
          {k: round(float(v), 2) for k, v in zz[zz > 1].items() if k in uni})
    zprior = jb[(jb.tp == NON_TAX_TYPE) & (jb.rate == 0) & (jb.prior > 0)]
    print(f"  type-Z districts with rate 0 this year but > 0 the year before: "
          f"{[(d, clean_name(d, rates.name[d]), float(rates.prior[d])) for d in sorted(zprior.dist.unique())]}")
    by_tp = jb.groupby("tp").bill.sum()
    print("levy estimate by jurisdiction type (pct):", {k: round(100 * float(v) / by_tp.sum(), 2) for k, v in by_tp.sort_values(ascending=False).items()})
    td = td[(td.rate > 0) & (td.tp != NON_TAX_TYPE)].copy()
    td["tax_district"] = td.index
    td = td.sort_values(["homes_taxed", "levy", "tax_district"], ascending=[False, False, True]).head(20)
    tr = pd.DataFrame({
        "tax_district": td.tax_district,
        "name": [clean_name(d, nm) for d, nm in zip(td.tax_district, td["name"])],
        "rate_per_100": [fmt_rate(x) for x in td.rate],
        "prior_rate_per_100": [fmt_rate(x) for x in td.prior],
        "homes_taxed": td.homes_taxed.astype(int).astype(str),
        "levy_est": [half_up(x) for x in td.levy],
    })
    tr.to_csv(f"{out_dir}/hcad_tax_rates.csv", index=False, encoding="utf-8", lineterminator="\n")
    print("wrote hcad_tax_rates.csv:")
    print(tr.assign(raw_name=td["name"].values).to_string(index=False))

    # ---- sanity checks (aggregates only) ----------------------------------------------------
    print("\n=== sanity checks ===")
    print("Harris County row:", county)
    z = out[out.zip != "Harris County"].copy()
    for c in cols[2:]:
        z[c] = pd.to_numeric(z[c])
    print("effective rate by ZIP: min %.2f median %.2f max %.2f" % (z.effective_tax_rate_pct.min(), z.effective_tax_rate_pct.median(), z.effective_tax_rate_pct.max()))
    print("top 8 ZIPs by median market value:", z.sort_values("median_market_value", ascending=False).head(8)[["zip", "homes", "median_market_value"]].values.tolist())
    print("bottom 5 ZIPs by median market value:", z.sort_values("median_market_value").head(5)[["zip", "homes", "median_market_value"]].values.tolist())
    print("smallest ZIPs by homes:", z.sort_values("homes").head(6)[["zip", "homes"]].values.tolist())
    print("sum of ZIP homes:", int(z.homes.sum()), "| county homes:", county["homes"],
          "| sum of ZIP levy:", int(z.total_levy_est.sum()), "| county levy:", county["total_levy_est"])
    # combined rate of the most common district set among City of Houston (061) + Houston ISD (001) homes
    lev = jr[jr.levies]
    in061 = np.zeros(n, bool); in061[lev.ai[lev.dist == "061"].to_numpy()] = True
    in001 = np.zeros(n, bool); in001[lev.ai[lev.dist == "001"].to_numpy()] = True
    both = in061 & in001
    sg = lev[both[lev.ai.to_numpy()]].sort_values(["ai", "dist"])
    sets = sg.groupby("ai", sort=False).dist.agg(",".join).value_counts()
    top_set = sets.index[0].split(",")
    print(f"City of Houston + Houston ISD homes: {int(both.sum())}; most common set of taxing districts "
          f"({int(sets.iloc[0])} homes = {100 * sets.iloc[0] / both.sum():.1f}%): "
          f"{[(d, clean_name(d, rates.name[d]), float(rates.rate[d])) for d in top_set]}")
    print(f"combined {tax_year} rate for that set: {sum(float(rates.rate[d]) for d in top_set):.6f} per 100; "
          f"prior year: {sum(float(rates.prior[d]) for d in top_set):.6f}")
    hh = q[both & q.has_bill.to_numpy()]
    print(f"those homes: median market value {hh.tot_mkt_val.median():.0f}, median estimated bill {hh.bill.median():.0f}, "
          f"effective rate {100 * hh.bill.sum() / hh.tot_mkt_val.sum():.2f}%")


if __name__ == "__main__":
    main()
