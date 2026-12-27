"""refresh.py - bring the figures up to the latest published release of each source.

Usage:
    python -I -B refresh.py [--check-only] [--force zillow,census,hcad]

For each of the three sources that change (Zillow, Census, appraisal roll):
  1. Asks the publisher which release is out now and compares it with the one in data/sources.json.
  2. If it is newer, downloads it to a temporary work folder, builds the same tables with the same
     scripts that made the first version, and compares the result with the tables in use.
  3. A source that fails any check keeps its earlier tables, and the others still go ahead.
Everything new is prepared beside the old files first. Only when all of it is ready are data/ and
page/assets/ replaced, so a run that stops half-way leaves the earlier figures in place.

Writes data/refresh_result.json: what was new, what could not be read, and why.
--check-only asks the publishers and changes nothing. --force rebuilds a source that has not changed.

The appraisal roll it downloads holds owner names and addresses. It is kept only in the work folder,
outside the project, which is deleted when the run ends. If a run is killed, the next one deletes it first.
Only area-level medians, counts and totals are kept.

Reads from:  files.zillowstatic.com, api.censusreporter.org, download.hcad.org, hcad.org
"""
import contextlib
import csv
import datetime as dt
import hashlib
import http.client
import importlib.util
import io
import json
import math
import os
import runpy
import shutil
import statistics
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
ASSETS = ROOT / "page" / "assets"
SOURCES = DATA / "sources.json"
RESULT = DATA / "refresh_result.json"
LOCK = DATA / ".refresh.lock"
# One fixed folder per copy of the project, so that a later run can find and delete what a killed one left.
WORK = Path(tempfile.gettempdir()) / ("houston-refresh-" + hashlib.sha256(str(ROOT).encode()).hexdigest()[:12])

UA = "Mozilla/5.0 (compatible; data-fetch/1.0)"
COUNTY = "Harris County"
TIME_LIMIT = 25 * 60  # seconds for a whole run; sources not finished by then keep their earlier figures

ZILLOW_BASE = "https://files.zillowstatic.com/research/public_csvs/"
ZILLOW_FILES = [
    "zhvi/Zip_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv",
    "zhvi/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv",
    "zori/Zip_zori_uc_sfrcondomfr_sm_month.csv",
    "zori/County_zori_uc_sfrcondomfr_sm_month.csv",
]
CENSUS_PROBE = ("https://api.censusreporter.org/1.0/data/show/latest"
                "?table_ids=B01003&geo_ids=05000US48201,86000US77005")
HCAD_BASE = "https://download.hcad.org/data/CAMA/%d/"
HCAD_FILES = ["Real_acct_owner.zip", "Real_jur_exempt.zip", "Code_description_real.zip"]
HCAD_FLAG = "https://hcad.org/actions/hcad-pdata/default/get-certification-flag?t=%d"
NO_RATES = "rates not adopted yet"  # how hcad_build.py's message starts when a new year has no rates

TABLES = {
    "zillow": ["zillow_zip.csv", "zillow_history.csv"],
    "census": ["zip_census.csv", "zip_occupations.csv", "occupation_pay.csv"],
    "hcad": ["hcad_zip.csv", "hcad_tax_rates.csv"],
}
NAMES = {"zillow": "Zillow", "census": "the Census", "hcad": "the appraisal district"}


class Problem(Exception):
    """A source could not be read, or what it gave does not look right."""


class Clock:
    end = float("inf")

    @classmethod
    def check(cls):
        if time.monotonic() > cls.end:
            raise Problem("the run reached its time limit")


# ---------- talking to the publishers ----------

def request(url, method="GET", timeout=20, attempts=3):
    last = None
    for attempt in range(attempts):
        Clock.check()
        if attempt:
            time.sleep(3 * attempt)
        try:
            return urllib.request.urlopen(
                urllib.request.Request(url, method=method, headers={"User-Agent": UA}), timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404, 410):
                raise Problem("%s answered %d" % (url, exc.code))
            last = exc
        except (OSError, http.client.HTTPException) as exc:
            last = exc
    raise Problem("%s did not answer: %s" % (url, last))


def answer(url):
    """A small JSON answer, whole."""
    try:
        with request(url) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise Problem("%s gave an answer that could not be read: %s" % (url, exc))


def stamp(url):
    """What identifies the copy a server holds now: its size, date and tag."""
    with request(url, "HEAD") as r:
        h = r.headers
        size, date, tag = h.get("Content-Length"), h.get("Last-Modified"), h.get("ETag")
    if not size or not date:
        raise Problem("%s gave no size or date" % url)
    day = dt.datetime.strptime(date, "%a, %d %b %Y %H:%M:%S %Z").date().isoformat()
    return {"tag": "%s|%s" % (size, (tag or date).strip('"')), "day": day, "size": int(size)}


def download(url, path, size):
    """Fetch one file and make sure all of it arrived."""
    for attempt in range(3):
        try:
            with request(url, timeout=60) as r, open(path, "wb") as f:
                while True:
                    Clock.check()
                    block = r.read(1 << 20)
                    if not block:
                        break
                    f.write(block)
            if path.stat().st_size == size:
                return
        except (OSError, http.client.HTTPException) as exc:
            print("  download interrupted, trying again: %s" % exc)
    raise Problem("%s did not arrive whole" % url)


# ---------- which release is out now ----------

def latest_zillow(_known):
    stamps = [stamp(ZILLOW_BASE + f) for f in ZILLOW_FILES]
    return {"version": " ".join(s["tag"] for s in stamps),
            "published": max(s["day"] for s in stamps),
            "_sizes": [s["size"] for s in stamps]}


def latest_census(known):
    release = answer(CENSUS_PROBE)["release"]
    if "5-year" not in release["name"]:
        raise Problem("Census Reporter's latest release is %s, not a 5-year one" % release["name"])
    first, last = (int(y) for y in release["years"].split("-"))
    if last - first != 4 or last < known["last"]:
        raise Problem("unexpected years in the Census release: %s" % release["years"])
    return {"version": release["id"], "first": first, "last": last}


def roll(year):
    stamps = [stamp(HCAD_BASE % year + f) for f in HCAD_FILES]
    return {"version": " ".join(s["tag"] for s in stamps), "tax_year": year,
            "published": max(s["day"] for s in stamps), "_sizes": [s["size"] for s in stamps]}


def latest_hcad(known):
    # The newest tax year whose roll is certified. A preliminary roll is left alone.
    for year in range(dt.date.today().year + 1, known["tax_year"], -1):
        flags = answer(HCAD_FLAG % year)
        if any(str(f.get("taxyear")) == str(year) and f.get("certflg") == "Y" for f in flags):
            try:
                return roll(year)
            except Problem:
                continue
    return roll(known["tax_year"])


LATEST = {"zillow": latest_zillow, "census": latest_census, "hcad": latest_hcad}


# ---------- download and build ----------

def run(script, *args):
    """Run one of the build scripts in this process, so that stopping the run stops it too."""
    said, argv = io.StringIO(), sys.argv
    sys.argv = [script] + [str(a) for a in args]
    try:
        with contextlib.redirect_stdout(said):
            runpy.run_path(str(HERE / script), run_name="__main__")
    except SystemExit as exc:
        if exc.code not in (None, 0):
            last = said.getvalue().strip().splitlines()[-1:]
            raise Problem(exc.code if isinstance(exc.code, str) else "%s stopped: %s" % (script, " ".join(last)))
    except Exception as exc:
        raise Problem("%s stopped: %s: %s" % (script, type(exc).__name__, exc))
    finally:
        sys.argv = argv
    return said.getvalue()


def build(source, now, raw, out):
    raw.mkdir(parents=True)
    out.mkdir()
    universe = DATA / "zip_universe.csv"
    if source == "zillow":
        for f, size in zip(ZILLOW_FILES, now["_sizes"]):
            download(ZILLOW_BASE + f, raw / Path(f).name, size)
        run("zillow_build.py", raw, universe, out)
    elif source == "census":
        shutil.copy2(universe, out / universe.name)
        # The release is named in every call, so tables of one release can never be filed under another.
        run("census_01_fetch.py", raw, now["version"])
        run("census_02_build.py", raw, out)
    else:
        for f, size in zip(HCAD_FILES, now["_sizes"]):
            download(HCAD_BASE % now["tax_year"] + f, raw / f, size)
        run("hcad_build.py", raw, universe, out, now["tax_year"])


# ---------- does the new table look like the old one, only newer? ----------

def table(folder, name):
    with open(folder / name, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def number(text):
    return float(text) if text not in ("", None) else None


def is_number(rows, col):
    seen = False
    for r in rows:
        if r[col] not in ("", None):
            try:
                if not math.isfinite(float(r[col])):
                    return False
            except ValueError:
                return False
            seen = True
    return seen


def compare(name, new_dir, key, watch, middle, county, rows_off, few=0.1, wild=None):
    """Same columns, about the same areas, no column gone blank, and no jump a real change would not make.

    middle, county: how far the middle ZIP code and the county may move, as a share.
    few: how many ZIP codes may move by more than 30%, as a share. wild: no area may move by this factor.
    """
    old_cols, old = table(DATA, name)
    new_cols, new = table(new_dir, name)
    if old_cols != new_cols:
        raise Problem("%s has other columns than before" % name)
    if abs(len(new) - len(old)) > rows_off:
        raise Problem("%s has %d rows, it had %d" % (name, len(new), len(old)))
    before = {tuple(r[k] for k in key): r for r in old}
    after = {tuple(r[k] for k in key): r for r in new}
    if len(after) != len(new):
        raise Problem("%s repeats a row" % name)
    if any(k[0] == COUNTY for k in before) and not any(k[0] == COUNTY for k in after):
        raise Problem("%s has lost the county's row" % name)
    for col in old_cols:
        filled = lambda rows: sum(1 for r in rows if r[col] not in ("", None)) / max(1, len(rows))
        if filled(new) < filled(old) - 0.05:
            raise Problem("%s: %s is filled in for %.0f%% of rows, it was %.0f%%" % (name, col, 100 * filled(new), 100 * filled(old)))
        if is_number(old, col) and not is_number(new, col):
            raise Problem("%s: %s no longer holds numbers" % (name, col))
    for col in watch:
        moves = []
        for k, r in after.items():
            a, b = number(before.get(k, {}).get(col)), number(r[col])
            if b is not None and b < 0:
                raise Problem("%s: %s is negative in %s" % (name, col, "/".join(k)))
            if not a or b is None:
                continue
            moves.append(b / a)
            if k[0] == COUNTY and abs(b / a - 1) > county:
                raise Problem("%s: the county's %s went from %s to %s" % (name, col, before[k][col], r[col]))
            if wild and not 1 / wild < b / a < wild:
                raise Problem("%s: %s went from %s to %s in %s" % (name, col, before[k][col], r[col], "/".join(k)))
        if moves:
            mid = statistics.median(moves) - 1
            if abs(mid) > middle:
                raise Problem("%s: %s moved by %.0f%% in the middle ZIP code" % (name, col, 100 * mid))
            far = sum(1 for m in moves if abs(m - 1) > 0.3) / len(moves)
            if far > few:
                raise Problem("%s: %s moved by more than 30%% in %.0f%% of ZIP codes" % (name, col, 100 * far))


def validate(source, new_dir):
    if source == "zillow":
        compare("zillow_zip.csv", new_dir, ["zip"], ["zhvi", "zori"], 0.15, 0.15, 6, 0.05, 2)
        month = lambda d: max(r["zhvi_month"] for r in table(d, "zillow_zip.csv")[1])
        if month(new_dir) < month(DATA):
            raise Problem("Zillow's latest month is older than the one in use")
        points = lambda d: {z: sum(1 for r in rows if r["zip"] == z) for rows in [table(d, "zillow_history.csv")[1]]
                            for z in {r["zip"] for r in rows}}
        old, new = points(DATA), points(new_dir)
        if len(old.keys() - new.keys()) > 6 or COUNTY not in new:
            raise Problem("Zillow's history covers fewer places than before")
        if any(new[z] < old[z] - 1 for z in old.keys() & new.keys()):
            raise Problem("Zillow's history is shorter than before")
    elif source == "census":
        compare("zip_census.csv", new_dir, ["zip"], ["population", "households", "median_income", "employed"], 0.15, 0.15, 0)
        compare("zip_occupations.csv", new_dir, ["zip", "occ_code"], [], 0, 0, 0)
        compare("occupation_pay.csv", new_dir, ["occ_code"], ["workers", "median_earnings"], 0.15, 0.15, 0)
    else:
        compare("hcad_zip.csv", new_dir, ["zip"], ["homes", "median_market_value", "median_tax_bill_est", "effective_tax_rate_pct"],
                0.15, 0.15, 5, 0.05, 2.5)
        cols, rows = table(new_dir, "hcad_tax_rates.csv")
        if cols != table(DATA, "hcad_tax_rates.csv")[0] or len(rows) != 20:
            raise Problem("the tax-rate table is not 20 taxing units with the same columns")
        if not all(0 < number(r["rate_per_100"]) < 3 for r in rows):
            raise Problem("a main taxing unit's rate is zero or above 3 dollars per 100")


# ---------- one source ----------

def refresh(source, known, stage, forced, check_only):
    """Returns how it went. A newer, checked release leaves its tables in the stage folder."""
    had = known[source]
    now = LATEST[source](had)
    entry = {}
    if now["version"] == had.get("no_rates") and not forced:
        # This roll was read before and had no rates. The year in use stays until it is published again.
        entry["waiting"] = str(now["tax_year"])
        now = roll(had["tax_year"])
    if now["version"] == had["version"] and not forced:
        return dict(entry, outcome="current")
    if check_only:
        return {"outcome": "newer"}
    for t in TABLES[source]:
        # Better now than after the download: a spreadsheet program can keep a file from being replaced.
        try:
            open(DATA / t, "r+b").close()
        except OSError as exc:
            raise Problem("data/%s cannot be replaced (%s): close any program that has it open, then try again" % (t, exc.strerror))
    spot = WORK / source
    try:
        try:
            build(source, now, spot / "raw", spot / "out")
        except Problem as exc:
            # A new tax year is certified before its rates are set. Until then the year in use stays.
            if source != "hcad" or not str(exc).startswith(NO_RATES) or now["tax_year"] == had["tax_year"]:
                raise
            entry["waiting"] = str(now["tax_year"])
            had["no_rates"] = now["version"]
            now = roll(had["tax_year"])
            if now["version"] == had["version"] and not forced:
                return dict(entry, outcome="current")
            shutil.rmtree(spot)
            build(source, now, spot / "raw", spot / "out")
        validate(source, spot / "out")
        same = all((spot / "out" / t).read_bytes() == (DATA / t).read_bytes() for t in TABLES[source])
        for t in TABLES[source]:
            shutil.copyfile(spot / "out" / t, stage / t)
    finally:
        # The raw files go as soon as this source is done, not at the end of the run.
        shutil.rmtree(spot, ignore_errors=True)
    known[source] = {k: v for k, v in now.items() if not k.startswith("_")}
    known[source]["downloaded"] = dt.date.today().isoformat()
    if "waiting" in entry:
        known[source]["no_rates"] = had["no_rates"]
    return dict(entry, outcome="current" if same else "new")


# ---------- the whole run ----------

@contextlib.contextmanager
def only_one():
    """Two runs at once would overwrite each other. The system drops the lock when a run ends, however it ends."""
    with open(LOCK, "a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another refresh is running")
            raise SystemExit(3)
        yield


def clear_work():
    for _ in range(10):
        shutil.rmtree(WORK, ignore_errors=True)
        if not WORK.exists():
            return
        time.sleep(1)
    raise SystemExit("could not delete %s: delete it by hand, it may hold owner names" % WORK)


def put_in_use(stage, assets):
    """Swap in every prepared file that differs. If one cannot be written, all of them go back."""
    pairs = [(p, ASSETS / p.name) for p in sorted(assets.glob("*.json"))]
    pairs += [(p, DATA / p.name) for p in sorted(stage.iterdir()) if p.name != SOURCES.name]
    pairs.append((stage / SOURCES.name, SOURCES))  # last: a source counts as refreshed only with its files in place
    pairs = [(new, old) for new, old in pairs if not old.exists() or new.read_bytes() != old.read_bytes()]
    before = {old: old.read_bytes() if old.exists() else None for _, old in pairs}
    ASSETS.mkdir(parents=True, exist_ok=True)
    try:
        for new, old in pairs:
            beside = old.with_name(old.name + ".new")
            shutil.copyfile(new, beside)
            os.replace(beside, old)
    except BaseException:
        for old, data in before.items():
            if data is None:
                old.unlink(missing_ok=True)
            else:
                old.write_bytes(data)
        raise


def main():
    args = sys.argv[1:]
    check_only = "--check-only" in args
    args = [a for a in args if a != "--check-only"]
    forced = set()
    if args[:1] == ["--force"] and len(args) == 2:
        forced, args = set(args[1].split(",")), []
    if args or forced - set(TABLES):
        raise SystemExit(__doc__)
    missing = [m for m in ("numpy", "pandas", "requests", "shapely") if importlib.util.find_spec(m) is None]
    if missing and not check_only:
        raise SystemExit("Install the packages first: python -m pip install -r requirements.txt")

    started = dt.datetime.now(dt.timezone.utc)
    Clock.end = time.monotonic() + TIME_LIMIT
    with only_one():
        clear_work()
        try:
            WORK.mkdir(mode=0o700)
            stage, assets = WORK / "stage", WORK / "assets"
            stage.mkdir()
            known = json.loads(SOURCES.read_text(encoding="utf-8"))
            for p in DATA.iterdir():
                if p.suffix in (".csv", ".json") and p != RESULT:
                    shutil.copyfile(p, stage / p.name)
            report = {}
            for source in TABLES:
                began = time.monotonic()
                try:
                    entry = refresh(source, known, stage, source in forced and not check_only, check_only)
                except Exception as exc:
                    entry = {"outcome": "failed", "reason": ("%s" % exc if isinstance(exc, Problem) else "%s: %s" % (type(exc).__name__, exc))[:400]}
                entry = report[source] = dict({"name": NAMES[source]}, **entry)
                entry["seconds"] = round(time.monotonic() - began)
                print("%-23s %-8s %4d s  %s" % (entry["name"], entry["outcome"], entry["seconds"], entry.get("reason", "")), flush=True)
            if check_only:
                return 0
            (stage / SOURCES.name).write_text(json.dumps(known, indent=1) + "\n", encoding="utf-8", newline="\n")
            run("build_assets.py", stage, assets)
            put_in_use(stage, assets)
        finally:
            clear_work()

        having = lambda outcome: [e["name"] for e in report.values() if e["outcome"] == outcome]
        new, failed = having("new"), having("failed")
        stamp_of = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
        result = {
            "outcome": "failed" if len(failed) == len(report) else "mixed" if new and failed else "partial" if failed else "new" if new else "current",
            "started_at": stamp_of(started),
            "finished_at": stamp_of(dt.datetime.now(dt.timezone.utc)),
            "new": ", ".join(new),
            "failed": ", ".join(failed),
            "waiting": report["hcad"].get("waiting", ""),
            "sources": report,
        }
        beside = RESULT.with_name(RESULT.name + ".new")
        beside.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
        os.replace(beside, RESULT)
    print("outcome: %s" % result["outcome"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
