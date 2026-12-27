"""census_02_build.py - build the census outputs from the raw Census Reporter responses.

Usage:
    python -I census_02_build.py <raw_dir> <data_dir>

Reads  <raw_dir>/cr_*.json            (written by census_01_fetch.py)
       <data_dir>/zip_universe.csv    (column "zip"; read only, never modified)
Writes <data_dir>/zip_census.csv
       <data_dir>/zip_occupations.csv
       <data_dir>/occupation_pay.csv

Source: American Community Survey 5-year estimates via the Census Reporter API.
Aggregate statistics only (ZIP Code Tabulation Areas and Harris County).

Columns are located by the column NAMES (and their place in the indent hierarchy) found
in the response metadata, never by assumed position.

How Census Reporter represents special ACS values (checked against its loader,
census-postgres meta-scripts/fix_jam_values.py, and the Census Bureau "Jam Values" sheet):
  * every ACS sentinel ("jam") value, i.e. any number below -100,000,000, is stored as
    NULL -> JSON null. So a suppressed median (Census -666666666, shown as "-") arrives
    as estimate=null, error=null.
  * a top-coded / bottom-coded median is NOT a sentinel: the estimate arrives as the cap
    number itself (e.g. 250001 = "250,000+", 10001 = "10,000+", 3501 = "3,500+",
    2000001 = "2,000,000+"; floors 2499, 199, 99, 9999) and only its margin of error
    (Census -333333333, shown as "***") is null.
  * a "controlled" estimate (county total population) also has a null error (Census
    -555555555, "*****").
This script keeps cap values as published, flags them (income_topcoded for B19013) and
prints which ZIPs are affected for each median.
"""
import csv
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

COUNTY_GEOID = "05000US48201"
COUNTY_LABEL = "Harris County"
ZCTA_PREFIX = "86000US"
SENTINEL_BELOW = -100000000  # any value below this is an ACS jam/sentinel value

# Open-ended interval codes for ACS medians (Census Bureau "Jam Values" specification).
# (floor code, cap code). The value cap was 2,000,001 through the 2023 ACS and is listed
# as 3,000,001 in the newest sheet, so anything >= 2,000,001 is treated as top-coded.
MEDIAN_CODES = {
    "B19013": (2499, 250001),    # household income: "2,500-" / "250,000+"
    "B25077": (9999, 2000001),   # home value:       "10,000-" / "2,000,000+"
    "B25103": (199, 10001),      # real estate tax:  "200-" / "10,000+"
    "B25064": (99, 3501),        # gross rent:       "100-" / "3,500+"
}

B19001_GROUPS = [
    ("inc_lt25k", ["Less than $10,000", "$10,000 to $14,999", "$15,000 to $19,999",
                   "$20,000 to $24,999"]),
    ("inc_25_50k", ["$25,000 to $29,999", "$30,000 to $34,999", "$35,000 to $39,999",
                    "$40,000 to $44,999", "$45,000 to $49,999"]),
    ("inc_50_75k", ["$50,000 to $59,999", "$60,000 to $74,999"]),
    ("inc_75_100k", ["$75,000 to $99,999"]),
    ("inc_100_150k", ["$100,000 to $124,999", "$125,000 to $149,999"]),
    ("inc_150_200k", ["$150,000 to $199,999"]),
    ("inc_200k_plus", ["$200,000 or more"]),
]

MG_MBSA = "Management, business, science and arts"
MG_SERVICE = "Service"
MG_SALES = "Sales and office"
MG_NRCM = "Natural resources, construction and maintenance"
MG_PTMM = "Production, transportation and material moving"

# ACS major-group header (as named in C24010 / B24011) -> output spelling
MAJOR_GROUP_HEADERS = {
    "Management, business, science, and arts occupations:": MG_MBSA,
    "Service occupations:": MG_SERVICE,
    "Sales and office occupations:": MG_SALES,
    "Natural resources, construction, and maintenance occupations:": MG_NRCM,
    "Production, transportation, and material moving occupations:": MG_PTMM,
}

# (occ_code, ACS column name, output label, expected major group) - output order
OCCS = [
    ("management", "Management occupations", "Management", MG_MBSA),
    ("business_finance", "Business and financial operations occupations",
     "Business and financial operations", MG_MBSA),
    ("computer_math", "Computer and mathematical occupations",
     "Computer and mathematical", MG_MBSA),
    ("architecture_engineering", "Architecture and engineering occupations",
     "Architecture and engineering", MG_MBSA),
    ("science", "Life, physical, and social science occupations",
     "Life, physical and social science", MG_MBSA),
    ("community_social", "Community and social service occupations",
     "Community and social service", MG_MBSA),
    ("legal", "Legal occupations", "Legal", MG_MBSA),
    ("education", "Educational instruction, and library occupations",
     "Educational instruction and library", MG_MBSA),
    ("arts_media", "Arts, design, entertainment, sports, and media occupations",
     "Arts, design, entertainment, sports and media", MG_MBSA),
    ("health_practitioners",
     "Health diagnosing and treating practitioners and other technical occupations",
     "Health practitioners", MG_MBSA),
    ("health_technicians", "Health technologists and technicians",
     "Health technologists and technicians", MG_MBSA),
    ("healthcare_support", "Healthcare support occupations", "Healthcare support", MG_SERVICE),
    # protective service = the published subtotal line (firefighting + law enforcement)
    ("protective_service", "Protective service occupations:", "Protective service", MG_SERVICE),
    ("food_service", "Food preparation and serving related occupations",
     "Food preparation and serving", MG_SERVICE),
    ("cleaning_maintenance", "Building and grounds cleaning and maintenance occupations",
     "Building and grounds cleaning and maintenance", MG_SERVICE),
    ("personal_care", "Personal care and service occupations",
     "Personal care and service", MG_SERVICE),
    ("sales", "Sales and related occupations", "Sales and related", MG_SALES),
    ("office_admin", "Office and administrative support occupations",
     "Office and administrative support", MG_SALES),
    ("farming", "Farming, fishing, and forestry occupations",
     "Farming, fishing and forestry", MG_NRCM),
    ("construction", "Construction and extraction occupations",
     "Construction and extraction", MG_NRCM),
    ("installation_repair", "Installation, maintenance, and repair occupations",
     "Installation, maintenance and repair", MG_NRCM),
    ("production", "Production occupations", "Production", MG_PTMM),
    ("transportation", "Transportation occupations", "Transportation", MG_PTMM),
    ("material_moving", "Material moving occupations", "Material moving", MG_PTMM),
]
PROTECTIVE_PARTS = [
    "Firefighting and prevention, and other protective service workers including supervisors",
    "Law enforcement workers including supervisors",
]

CENSUS_COLS = ["zip", "population", "households", "median_income", "median_income_moe",
               "income_topcoded", "inc_lt25k", "inc_25_50k", "inc_50_75k", "inc_75_100k",
               "inc_100_150k", "inc_150_200k", "inc_200k_plus", "owner_occupied_pct",
               "median_home_value_acs", "median_taxes_paid_acs", "median_rent_acs", "employed"]
OCC_COLS = ["zip", "occ_code", "occupation", "major_group", "workers", "share_pct"]
PAY_COLS = ["occ_code", "occupation", "major_group", "workers", "share_pct", "median_earnings"]


def die(msg):
    raise SystemExit("ERROR: " + msg)


def load(raw_dir, name):
    return json.loads((raw_dir / name).read_text(encoding="utf-8"))


def clean(v):
    """JSON number -> int, or None for missing / sentinel values."""
    if v is None:
        return None
    if v < SENTINEL_BELOW:
        return None
    if v != int(v):
        die("non-integer value %r" % (v,))
    return int(v)


def col_paths(table_meta):
    """Return [(column_id, path)] where path is the tuple of names from indent 0 down."""
    out = []
    stack = []
    for cid in sorted(table_meta["columns"]):
        c = table_meta["columns"][cid]
        indent = c["indent"]
        if indent > len(stack):
            die("indent jump at %s" % cid)
        stack = stack[:indent] + [c["name"]]
        out.append((cid, tuple(stack)))
    return out


def by_name(table_meta, name):
    hits = [cid for cid, c in table_meta["columns"].items() if c["name"] == name]
    if len(hits) != 1:
        die("expected exactly one column named %r, found %r" % (name, hits))
    return hits[0]


def pct1(num, den):
    """100*num/den rounded half-up to 1 decimal, as text; '' if not computable."""
    if num is None or den is None or den == 0:
        return ""
    q = (Decimal(100) * Decimal(num) / Decimal(den)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return str(q)


def txt(v):
    return "" if v is None else str(v)


def write_csv(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] for c in cols])


def geo_label(geoid):
    if geoid == COUNTY_GEOID:
        return COUNTY_LABEL
    if not geoid.startswith(ZCTA_PREFIX) or len(geoid) != len(ZCTA_PREFIX) + 5:
        die("unexpected geoid %r" % geoid)
    return geoid[len(ZCTA_PREFIX):]


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    raw_dir = Path(sys.argv[1])
    data_dir = Path(sys.argv[2])

    with open(data_dir / "zip_universe.csv", encoding="utf-8", newline="") as fh:
        universe = [r["zip"] for r in csv.DictReader(fh)]
    if len(universe) != len(set(universe)) or any(len(z) != 5 or not z.isdigit() for z in universe):
        die("bad zip universe")
    print("universe ZIPs: %d" % len(universe))

    d_inc = load(raw_dir, "cr_B01003_B19013_B19001.json")
    d_ten = load(raw_dir, "cr_B25003_B25077.json")
    d_tax = load(raw_dir, "cr_B25103_B25064.json")
    d_occ = load(raw_dir, "cr_C24010.json")
    d_pay = load(raw_dir, "cr_B24011_county.json")

    releases = {d["release"]["id"] for d in (d_inc, d_ten, d_tax, d_occ, d_pay)}
    if len(releases) != 1:
        die("mixed releases: %r" % releases)
    rel = d_inc["release"]
    print("release: %s (%s), id %s" % (rel["name"], rel["years"], rel["id"]))
    if "5-year" not in rel["name"]:
        die("not a 5-year release")

    # ---- geography check: API ZCTAs must equal the universe exactly -------------------
    for label, d in (("income", d_inc), ("tenure", d_ten), ("tax/rent", d_tax), ("occupation", d_occ)):
        labels = {geo_label(g) for g in d["data"]}
        if labels != set(universe) | {COUNTY_LABEL}:
            die("%s response geographies differ from universe: missing %r extra %r" % (
                label, sorted(set(universe) - labels), sorted(labels - set(universe) - {COUNTY_LABEL})))
    if set(d_pay["data"]) != {COUNTY_GEOID}:
        die("B24011 response is not county-only")
    geo_order = [(z, ZCTA_PREFIX + z) for z in universe] + [(COUNTY_LABEL, COUNTY_GEOID)]

    # ---- locate columns by name ------------------------------------------------------
    t = d_inc["tables"]
    c_pop = by_name(t["B01003"], "Total")
    c_hh = by_name(t["B19001"], "Total:")
    c_medinc = by_name(t["B19013"], "Median household income in the past 12 months "
                                    "(in %s inflation-adjusted dollars)" % rel["years"].split("-")[-1])
    grp_cols = []
    used = set()
    for out_col, names in B19001_GROUPS:
        ids = [by_name(t["B19001"], n) for n in names]
        used.update(ids)
        grp_cols.append((out_col, ids))
    if used | {c_hh} != set(t["B19001"]["columns"]) or len(used) != 16:
        die("B19001 bracket mapping does not cover the table exactly")

    t = d_ten["tables"]
    c_occ_units = by_name(t["B25003"], "Total:")
    c_owner = by_name(t["B25003"], "Owner occupied")
    c_renter = by_name(t["B25003"], "Renter occupied")
    c_value = by_name(t["B25077"], "Median value (dollars)")

    t = d_tax["tables"]
    c_rent = by_name(t["B25064"], "Median gross rent")
    # B25103: "Median real estate taxes paid --" > "Total:" is the all-owner-units median
    tax_paths = dict((p, cid) for cid, p in col_paths(t["B25103"]))
    c_tax = tax_paths.get(("Median real estate taxes paid --", "Total:"))
    if c_tax is None:
        die("B25103 Total column not found: %r" % list(tax_paths))

    # C24010: Total: > Male:/Female: > major group > ... > detailed occupation
    occ_name_to_code = {name: code for code, name, _, _ in OCCS}
    expected_mg = {code: mg for code, _, _, mg in OCCS}
    occ_cols = {code: [] for code, _, _, _ in OCCS}   # code -> [col ids] (male, female)
    occ_mg_seen = {}
    part_cols = []      # firefighting + law enforcement, both sexes
    sex_total_cols = []
    mg_cols = {mg: [] for mg in MAJOR_GROUP_HEADERS.values()}
    c_emp = None
    for cid, path in col_paths(d_occ["tables"]["C24010"]):
        name = path[-1]
        if len(path) == 1:
            if name != "Total:":
                die("C24010 unexpected top column %r" % name)
            c_emp = cid
            continue
        if path[0] != "Total:" or path[1] not in ("Male:", "Female:"):
            die("C24010 unexpected path %r" % (path,))
        if len(path) == 2:
            sex_total_cols.append(cid)
            continue
        if path[2] not in MAJOR_GROUP_HEADERS:
            die("C24010 unknown major group %r" % path[2])
        mg = MAJOR_GROUP_HEADERS[path[2]]
        if len(path) == 3:
            mg_cols[mg].append(cid)
        if name in occ_name_to_code:
            code = occ_name_to_code[name]
            occ_cols[code].append(cid)
            if occ_mg_seen.setdefault(code, mg) != mg or mg != expected_mg[code]:
                die("major group mismatch for %s" % code)
        elif name in PROTECTIVE_PARTS:
            part_cols.append(cid)
    if c_emp is None or len(sex_total_cols) != 2 or len(part_cols) != 4:
        die("C24010 structure not as expected")
    for code, ids in occ_cols.items():
        if len(ids) != 2:
            die("C24010: expected a male and a female column for %s, got %r" % (code, ids))
    for mg, ids in mg_cols.items():
        if len(ids) != 2:
            die("C24010: expected two major-group columns for %s" % mg)

    # B24011 (county): Total: > major group > ... > detailed occupation
    pay_cols = {}
    for cid, path in col_paths(d_pay["tables"]["B24011"]):
        name = path[-1]
        if name in occ_name_to_code:
            code = occ_name_to_code[name]
            if code in pay_cols:
                die("B24011 duplicate column for %s" % code)
            if len(path) < 2 or MAJOR_GROUP_HEADERS.get(path[1]) != expected_mg[code]:
                die("B24011 major group mismatch for %s" % code)
            pay_cols[code] = cid
    if set(pay_cols) != set(occ_cols):
        die("B24011 columns missing for %r" % sorted(set(occ_cols) - set(pay_cols)))
    print("B24011 universe: %s" % d_pay["tables"]["B24011"]["universe"])

    # ---- zip_census.csv ----------------------------------------------------------------
    def est(d, geoid, table, cid):
        return clean(d["data"][geoid][table]["estimate"].get(cid))

    def err(d, geoid, table, cid):
        return clean(d["data"][geoid][table]["error"].get(cid))

    census_rows = []
    flags = {k: {"top": [], "bottom": [], "missing": [], "moe_null_not_capped": []} for k in MEDIAN_CODES}

    def median(label, d, geoid, table, cid):
        e, m = est(d, geoid, table, cid), err(d, geoid, table, cid)
        lo, hi = MEDIAN_CODES[table]
        state = ""
        if e is None:
            flags[table]["missing"].append(label)
            if m is not None:
                die("%s %s: error without estimate" % (table, label))
        elif e >= hi:
            state = "top"
            flags[table]["top"].append(label)
        elif e <= lo:
            state = "bottom"
            flags[table]["bottom"].append(label)
        elif m is None:
            flags[table]["moe_null_not_capped"].append(label)
        if state and m is not None:
            print("NOTE %s %s: estimate %s is at an open-ended code but has an MOE" % (table, label, e))
        return e, m, state

    problems = []
    for label, geoid in geo_order:
        hh = est(d_inc, geoid, "B19001", c_hh)
        row = {"zip": label,
               "population": txt(est(d_inc, geoid, "B01003", c_pop)),
               "households": txt(hh)}
        mi, mi_moe, mi_state = median(label, d_inc, geoid, "B19013", c_medinc)
        row["median_income"] = txt(mi)
        row["median_income_moe"] = txt(mi_moe)
        row["income_topcoded"] = "1" if mi_state == "top" else "0"
        gsum = 0
        for out_col, ids in grp_cols:
            vals = [est(d_inc, geoid, "B19001", c) for c in ids]
            if any(v is None for v in vals):
                row[out_col] = ""
                gsum = None
            else:
                row[out_col] = str(sum(vals))
                if gsum is not None:
                    gsum += sum(vals)
        if hh is None or gsum != hh:
            problems.append("income brackets do not sum to households for %s (%r vs %r)" % (label, gsum, hh))
        occ_units = est(d_ten, geoid, "B25003", c_occ_units)
        owner = est(d_ten, geoid, "B25003", c_owner)
        renter = est(d_ten, geoid, "B25003", c_renter)
        if None in (occ_units, owner, renter) or owner + renter != occ_units:
            problems.append("tenure does not add up for %s" % label)
        row["owner_occupied_pct"] = pct1(owner, occ_units)
        row["median_home_value_acs"] = txt(median(label, d_ten, geoid, "B25077", c_value)[0])
        row["median_taxes_paid_acs"] = txt(median(label, d_tax, geoid, "B25103", c_tax)[0])
        row["median_rent_acs"] = txt(median(label, d_tax, geoid, "B25064", c_rent)[0])
        row["employed"] = txt(est(d_occ, geoid, "C24010", c_emp))
        census_rows.append(row)

    # ---- zip_occupations.csv -----------------------------------------------------------
    occ_rows = []
    county_occ = {}
    for label, geoid in geo_order:
        emp = est(d_occ, geoid, "C24010", c_emp)
        e = d_occ["data"][geoid]["C24010"]["estimate"]
        if emp is None:
            problems.append("employed total missing for %s" % label)
        sexes = [clean(e[c]) for c in sex_total_cols]
        if None in sexes or sum(sexes) != emp:
            problems.append("male + female != employed for %s" % label)
        workers = {}
        for code, _, _, _ in OCCS:
            vals = [clean(e[c]) for c in occ_cols[code]]
            workers[code] = None if any(v is None for v in vals) else sum(vals)
        if any(v is None for v in workers.values()) or sum(workers.values()) != emp:
            problems.append("24 occupation groups do not sum to employed for %s" % label)
        parts = [clean(e[c]) for c in part_cols]
        if None in parts or sum(parts) != workers["protective_service"]:
            problems.append("protective service subtotal != firefighting + law enforcement for %s" % label)
        for mg, ids in mg_cols.items():
            want = sum(clean(e[c]) for c in ids)
            got = sum(workers[code] for code, _, _, m in OCCS if m == mg)
            if want != got:
                problems.append("major group %s subtotal mismatch for %s" % (mg, label))
        for code, _, occ_label, mg in OCCS:
            occ_rows.append({"zip": label, "occ_code": code, "occupation": occ_label,
                             "major_group": mg, "workers": txt(workers[code]),
                             "share_pct": pct1(workers[code], emp)})
        if geoid == COUNTY_GEOID:
            county_occ = dict(workers)
            county_emp = emp

    # ---- occupation_pay.csv (Harris County only) -----------------------------------------
    pay_rows = []
    pe = d_pay["data"][COUNTY_GEOID]["B24011"]["estimate"]
    for code, _, occ_label, mg in OCCS:
        v = clean(pe.get(pay_cols[code]))
        if v is not None and (v <= 2499 or v >= 250001):
            print("NOTE median earnings for %s is at an open-ended code: %s" % (code, v))
        pay_rows.append({"occ_code": code, "occupation": occ_label, "major_group": mg,
                         "workers": txt(county_occ[code]),
                         "share_pct": pct1(county_occ[code], county_emp),
                         "median_earnings": txt(v)})

    if problems:
        for p in problems:
            print("PROBLEM:", p)
        die("%d consistency problems - nothing written" % len(problems))

    write_csv(data_dir / "zip_census.csv", CENSUS_COLS, census_rows)
    write_csv(data_dir / "zip_occupations.csv", OCC_COLS, occ_rows)
    write_csv(data_dir / "occupation_pay.csv", PAY_COLS, pay_rows)

    # ---- report ------------------------------------------------------------------------
    print("wrote zip_census.csv       rows=%d" % len(census_rows))
    print("wrote zip_occupations.csv  rows=%d" % len(occ_rows))
    print("wrote occupation_pay.csv   rows=%d" % len(pay_rows))
    print("all consistency checks passed: income brackets sum to households, owner+renter = occupied,")
    print("  male+female = employed, 24 groups sum to employed, protective subtotal = its two parts,")
    print("  major-group subtotals match - for all %d geographies" % len(geo_order))
    names = {"B19013": "median household income", "B25077": "median home value",
             "B25103": "median real estate taxes", "B25064": "median gross rent"}
    for table in ("B19013", "B25077", "B25103", "B25064"):
        f = flags[table]
        lo, hi = MEDIAN_CODES[table]
        print("%s %s: top-coded (>= %d) %d %s | bottom-coded (<= %d) %d %s | missing %d %s | "
              "MOE null but not at a cap %d %s" % (
                  table, names[table], hi, len(f["top"]), f["top"], lo, len(f["bottom"]), f["bottom"],
                  len(f["missing"]), f["missing"], len(f["moe_null_not_capped"]), f["moe_null_not_capped"]))
    zero_emp = [r["zip"] for r in census_rows if r["employed"] == "0"]
    zero_hh = [r["zip"] for r in census_rows if r["households"] == "0"]
    print("ZIPs with employed = 0 (share_pct left empty): %s" % zero_emp)
    print("ZIPs with households = 0: %s" % zero_hh)


if __name__ == "__main__":
    main()
