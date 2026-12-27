#!/usr/bin/env python
"""hcad_checks.py - evidence for the field meanings and method choices used by hcad_build.py.

Prints aggregate figures only (counts, shares, district-level rates); never an account row.

Usage:  python -I hcad_checks.py RAW_DIR
RAW_DIR must hold (see hcad_download.sh):
  Real_acct_owner.zip, Real_jur_exempt.zip, Code_description_real.zip   (2026 roll)
  Real_building_land.zip                                                (2026 roll, building records)
  y2025/Real_jur_exempt.zip                                             (2025 roll, for the rate table)
  hctax_Property_TaxRates.html      (Harris County Tax Office "Truth in Taxation Summary" page)

Checks
  1. rate table: 'curr' is the roll year's adopted rate and 'prop' the prior year's
  2. real_acct.bld_ar = total heated (living) area; real_acct.yr_impr = earliest year built
  3. jur_value values are already apportioned by pct_district
  4. taxable_val = appraised_val - listed exemptions; over-65/disabled amounts are folded into RES
  5. which jurisdiction types appear on the Tax Office's adopted-rate list (type Z never does)
"""
import csv
import html
import re
import sys
import zipfile

import numpy as np
import pandas as pd


def read_member(zpath, member, **kw):
    with zipfile.ZipFile(zpath) as z:
        with z.open(member) as f:
            df = pd.read_csv(f, sep="\t", dtype=str, encoding="latin-1", keep_default_na=False,
                             quoting=csv.QUOTE_NONE, **kw)
    for c in df.columns:
        df[c] = df[c].str.strip()
    return df


def rate_table(zpath):
    r = read_member(zpath, "jur_tax_dist_exempt_value_rate.txt")
    d = r.drop_duplicates("tax_dist")[["tax_dist", "name", "prop", "curr"]].copy()
    d["prop"] = pd.to_numeric(d.prop)
    d["curr"] = pd.to_numeric(d.curr)
    return r, d


def tax_office(path):
    t = open(path, encoding="utf-8", errors="replace").read()
    parts = re.split(r"<tr><td>([^<]*? - \d{3})</td></tr>", t)
    recs = []
    for k in range(1, len(parts), 2):
        m = re.match(r"(.*) - (\d{3})$", html.unescape(parts[k]).strip())
        body = parts[k + 1].split("</table>")[0]
        for y, v in re.findall(r"<tr><td>(\d{4})</td><td>([\d.]+)</td>", body):
            recs.append((m.group(2), m.group(1).strip(), int(y), float(v)))
    tx = pd.DataFrame(recs, columns=["tax_dist", "tx_name", "year", "adopted"])
    return tx.drop_duplicates(["tax_dist", "year"]).pivot(index="tax_dist", columns="year", values="adopted")


def main():
    raw = sys.argv[1]
    jz = f"{raw}/Real_jur_exempt.zip"

    # ---------------------------------------------------------------- 1. rate columns
    print("=== 1. rate table columns (codebook: prop = 'Proposed Millage Rate', curr = 'Current Millage Rate')")
    r26, d26 = rate_table(jz)
    _, d25 = rate_table(f"{raw}/y2025/Real_jur_exempt.zip")
    m = d26.merge(d25, on="tax_dist", suffixes=("_26", "_25"))
    nz = m[(m.curr_25 > 0) | (m.prop_26 > 0)]
    print(f"districts in both years' files with a non-zero rate: {len(nz)}; "
          f"2026 'prop' equals 2025 'curr': {int((nz.prop_26.round(6) == nz.curr_25.round(6)).sum())}")
    tx = tax_office(f"{raw}/hctax_Property_TaxRates.html")
    b = d26.set_index("tax_dist").join(tx, how="inner")
    print(f"districts also on the Tax Office adopted-rate list: {len(b)}")
    print(f"  HCAD 2026 'prop' equals Tax Office 2025 adopted rate: {int((b.prop.round(6) == b[2025].round(6)).sum())}")
    posted = b[b[2026].fillna(0) > 0]
    same = posted.curr.round(6) == posted[2026].round(6)
    print(f"  Tax Office has posted a 2026 adopted rate for {len(posted)}; HCAD 2026 'curr' equals it for {int(same.sum())}")
    diff = posted[~same & (posted.curr > 0)]
    print(f"  both non-zero but different: {len(diff)} districts (code, name, HCAD curr, Tax Office 2026):")
    print("   ", [(c, x["name"], float(x.curr), float(x[2026])) for c, x in diff.iterrows()])
    print("  main jurisdictions (code, name, HCAD prop, HCAD curr, Tax Office 2025, Tax Office 2026):")
    for c in ["040", "041", "042", "043", "044", "061", "001", "048", "045", "004"]:
        x = b.loc[c]
        print("   ", c, x["name"], float(x.prop), float(x.curr), float(x[2025]), float(x[2026]))

    # ---------------------------------------------------------------- qualifying homes
    a = read_member(f"{raw}/Real_acct_owner.zip", "real_acct.txt",
                    usecols=["acct", "state_class", "bld_val", "tot_mkt_val", "tot_appr_val", "bld_ar", "yr_impr"])
    for c in ["bld_val", "tot_mkt_val", "tot_appr_val", "bld_ar", "yr_impr"]:
        a[c] = pd.to_numeric(a[c], errors="coerce")
    q = a[(a.state_class == "A1") & (a.tot_mkt_val > 0) & (a.bld_val > 0)].set_index("acct")
    del a
    qidx = pd.Index(q.index)
    print(f"\nqualifying A1 homes: {len(q)}")

    # ---------------------------------------------------------------- 2. building fields
    print("\n=== 2. real_acct.bld_ar ('Total Building Area') and yr_impr ('Parcel Year Improved') vs building_res.txt")
    bc = ["acct", "bld_num", "date_erected", "im_sq_ft", "heat_ar", "gross_ar", "eff_ar"]
    bld = read_member(f"{raw}/Real_building_land.zip", "building_res.txt", usecols=bc)
    bld = bld[bld.acct.isin(qidx)]
    for c in bc[2:]:
        bld[c] = pd.to_numeric(bld[c], errors="coerce")
    g = bld.groupby("acct").agg(n=("bld_num", "size"), heat=("heat_ar", "sum"), im=("im_sq_ft", "sum"),
                                gross=("gross_ar", "sum"), eff=("eff_ar", "sum"), yr_min=("date_erected", "min"))
    mm = q.join(g, how="inner")
    print(f"homes with building records: {len(mm)} of {len(q)}; with one building: {100 * (mm.n == 1).mean():.2f}%")
    print(f"bld_ar == sum of heat_ar ('Heated Area' = living area): {100 * (mm.bld_ar == mm.heat).mean():.3f}%")
    print(f"bld_ar == sum of gross_ar: {100 * (mm.bld_ar == mm.gross).mean():.2f}%;  == sum of eff_ar: {100 * (mm.bld_ar == mm.eff).mean():.2f}%")
    print(f"yr_impr == earliest date_erected ('Actual Year Built'): {100 * (mm.yr_impr == mm.yr_min).mean():.3f}%")
    del bld, g, mm

    # ---------------------------------------------------------------- jurisdiction rows
    j = read_member(jz, "jur_value.txt")
    tp_of = j.drop_duplicates("tax_district").set_index("tax_district").tp_cd
    j = j[j.acct.isin(qidx)].copy()
    j["pct"] = pd.to_numeric(j.pct_district)
    j["app"] = pd.to_numeric(j.appraised_val, errors="coerce")
    j["tax"] = pd.to_numeric(j.taxable_val, errors="coerce")
    print(f"\njur_value rows for qualifying homes: {len(j)}; non-numeric values: "
          f"{j.taxable_val[j.tax.isna()].value_counts().to_dict()}")

    print("\n=== 3. are jur_value values already apportioned by pct_district?")
    j["roll_app"] = q.tot_appr_val.reindex(j.acct).to_numpy()
    c = j[j.tax.notna()]
    full = c[c.pct == 1]
    print(f"rows at 100%: {len(full)}; jur appraised_val == real_acct tot_appr_val: {100 * (full.app == full.roll_app).mean():.3f}%")
    frac = c[(c.pct > 0) & (c.pct < 1)]
    ratio = frac.app / (frac.roll_app * frac.pct)
    print(f"rows at a fractional share: {len(frac)}; appraised_val / (pct x tot_appr_val) quantiles 1%/50%/99%: "
          f"{ratio.quantile(.01):.3f} / {ratio.quantile(.5):.3f} / {ratio.quantile(.99):.3f}")
    zero = c[c.pct == 0]
    print(f"rows at 0%: {len(zero)}; with appraised_val > 0: {int((zero.app > 0).sum())}; with taxable_val > 0: {int((zero.tax > 0).sum())}")

    print("\n=== 4. taxable_val arithmetic and exemption coding")
    xs = []
    with zipfile.ZipFile(jz) as z:
        with z.open("jur_exempt.txt") as f:
            for ch in pd.read_csv(f, sep="\t", dtype=str, encoding="latin-1", keep_default_na=False,
                                  quoting=csv.QUOTE_NONE, chunksize=3_000_000):
                ch["acct"] = ch.acct.str.strip()
                ch = ch[ch.acct.isin(qidx)].copy()
                ch["tax_district"] = ch.tax_district.str.strip()
                ch["exempt_cat"] = ch.exempt_cat.str.strip()
                ch["ev"] = pd.to_numeric(ch.exempt_val.str.strip(), errors="coerce").fillna(0)
                xs.append(ch[["acct", "tax_district", "exempt_cat", "ev"]])
    x = pd.concat(xs, ignore_index=True)
    del xs
    print("exemption categories present on qualifying homes:", sorted(x.exempt_cat.unique()))
    print("  over-65 / disabled categories (OVR, DIS, SUR, POV, PDS, SSD) present:",
          sorted(set(x.exempt_cat) & {"OVR", "DIS", "SUR", "POV", "PDS", "SSD"}))
    s = x.groupby(["acct", "tax_district"], sort=False).ev.sum().rename("exsum").reset_index()
    c = c.merge(s, on=["acct", "tax_district"], how="left")
    c["exsum"] = c.exsum.fillna(0)
    print(f"certified rows: {len(c)}; taxable_val == max(0, appraised_val - sum of listed exemptions): "
          f"{100 * ((c.app - c.exsum).clip(lower=0) == c.tax).mean():.3f}%")
    _, d = r26, d26
    ex = r26[r26.exempt_cd.isin(["RES", "OVR"])].copy()
    ex["exempt_val"] = pd.to_numeric(ex.exempt_val)
    ex["exempt_rate"] = pd.to_numeric(ex.exempt_rate)
    for dist in ["040", "061", "001"]:
        e = ex[ex.tax_dist == dist].set_index("exempt_cd")
        res = x[(x.tax_district == dist) & (x.exempt_cat == "RES")].merge(
            c[(c.tax_district == dist) & (c.pct == 1) & (c.app > 0)][["acct", "app", "tax"]], on="acct")
        base = np.minimum(res.app, np.maximum(np.round(res.app * e.exempt_rate["RES"]), 5000) + e.exempt_val["RES"])
        with_ovr = np.minimum(res.app, base + e.exempt_val["OVR"])
        print(f"district {dist}: homestead {e.exempt_rate['RES']:.0%} + {e.exempt_val['RES']:.0f}, over-65 amount {e.exempt_val['OVR']:.0f}; "
              f"RES rows {len(res)}: exemption value = plain homestead {100 * ((res.ev - base).abs() <= 2).mean():.1f}%, "
              f"= homestead + over-65/disabled amount {100 * (((res.ev - with_ovr).abs() <= 2) & ((res.ev - base).abs() > 2)).mean():.1f}%; "
              f"taxable 0: {100 * (res.tax == 0).mean():.1f}%")

    # ---------------------------------------------------------------- 5. jurisdiction types
    print("\n=== 5. jurisdiction types (jur_value.tp_cd) vs the Tax Office adopted-rate list")
    t = d26.set_index("tax_dist").join(tp_of.rename("tp"), how="inner")
    t["on_tax_office_list"] = t.index.isin(tx.index)
    t["rate_pos"] = t.curr > 0
    t["both"] = t.rate_pos & t.on_tax_office_list
    print(t.groupby("tp").agg(districts=("curr", "size"), with_rate=("rate_pos", "sum"),
                              on_tax_office_list=("on_tax_office_list", "sum"),
                              with_rate_and_on_list=("both", "sum")).to_string())
    j["rate"] = j.tax_district.map(d26.set_index("tax_dist").curr)
    zr = j[(j.tp_cd == "Z") & (j.rate > 0) & j.tax.notna()]
    print(f"type Z rows with a rate > 0 on qualifying homes: {len(zr)} rows in {zr.tax_district.nunique()} districts; "
          f"taxable_val == appraised_val (no exemption applied): {100 * (zr.tax == zr.app).mean():.1f}%; "
          f"taxable x rate / 100 = {(zr.tax * zr.rate / 100).sum():.0f}")
    rz = r26[r26.tax_dist.isin(zr.tax_district.unique()) & (r26.exempt_cd == "RES")]
    print("  homestead exemption defined for those districts (code, name, rate, RES value, RES pct):",
          [(a_, n_, float(d26.set_index('tax_dist').curr[a_]), v_, p_) for a_, n_, v_, p_ in
           zip(rz.tax_dist, rz.name, rz.exempt_val, rz.exempt_rate)])


if __name__ == "__main__":
    main()
