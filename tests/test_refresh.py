"""Offline tests for scripts/refresh.py: made-up publishers, a throwaway copy of the project, no downloads.

    python -B tests/test_refresh.py
"""
import contextlib
import csv
import hashlib
import http.client
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


class Refresh(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="houston-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        for part in ("data", "scripts"):
            shutil.copytree(PROJECT / part, self.root / part, ignore=shutil.ignore_patterns("__pycache__", ".refresh.lock", "refresh_result.json"))
        shutil.copytree(PROJECT / "page" / "assets", self.root / "page" / "assets")
        spec = importlib.util.spec_from_file_location("refresh_under_test", self.root / "scripts" / "refresh.py")
        self.r = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.r)
        known = json.loads(self.r.SOURCES.read_text(encoding="utf-8"))
        self.now = {s: dict(known[s], _sizes=[]) for s in known}
        self.edits = {}
        self.r.LATEST = {s: (lambda k, s=s: self.now[s]) for s in known}
        self.r.build = self.fake_build

    # A build that copies the tables in use, changed as the test asks.
    def fake_build(self, source, now, raw, out):
        raw.mkdir(parents=True)
        out.mkdir()
        (raw / "Real_acct_owner.zip").write_text("made-up")
        for t in self.r.TABLES[source]:
            cols, rows = self.r.table(self.r.DATA, t)
            rows = self.edits.get(source, lambda t, rows: rows)(t, rows)
            with open(out / t, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, cols, lineterminator="\n")
                w.writeheader()
                w.writerows(rows)

    def go(self, *args):
        sys.argv = ["refresh.py", *args]
        with contextlib.redirect_stdout(io.StringIO()):
            self.r.main()
        self.assertFalse(self.r.WORK.exists(), "the work folder is still there")
        return json.loads(self.r.RESULT.read_text(encoding="utf-8")) if self.r.RESULT.exists() else None

    def state(self):
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for d in ("data", "page/assets") for p in (self.root / d).glob("*.*")
                if p.name not in ("refresh_result.json", ".refresh.lock")}

    def newer(self, source, **more):
        self.now[source] = dict(self.now[source], version="newer", **more)

    def raise_values(self, factor=1.01):
        def edit(t, rows):
            for r in rows:
                if r["zhvi"]:
                    r["zhvi"] = str(round(float(r["zhvi"]) * factor))
            return rows
        self.edits["zillow"] = edit

    def test_nothing_newer(self):
        before = self.state()
        self.assertEqual(self.go()["outcome"], "current")
        self.assertEqual(self.state(), before)

    def test_new_month(self):
        self.newer("zillow", published="2027-01-16")
        self.raise_values()
        result = self.go()
        self.assertEqual((result["outcome"], result["new"]), ("new", "Zillow"))
        shown = json.loads((self.r.ASSETS / "releases.json").read_text(encoding="utf-8"))["rows"]
        self.assertEqual([r["published"] for r in shown if r["source"] == "zillow"], ["2027-01-16"])
        self.assertEqual(self.go()["outcome"], "current")

    def test_same_figures_in_a_newer_file(self):
        self.newer("zillow")
        self.assertEqual(self.go()["outcome"], "current")
        self.assertEqual(json.loads(self.r.SOURCES.read_text(encoding="utf-8"))["zillow"]["version"], "newer")

    def test_one_source_down(self):
        self.newer("zillow")
        self.raise_values()
        def down(known):
            raise http.client.IncompleteRead(b"{")
        self.r.LATEST["census"] = down
        result = self.go()
        self.assertEqual((result["outcome"], result["new"], result["failed"]), ("mixed", "Zillow", "the Census"))

    def test_odd_answer_fails_only_its_source(self):
        self.r.LATEST["hcad"] = lambda known: {"message": "x"}["version"]
        self.assertEqual((self.go()["outcome"], self.go()["failed"]), ("partial", "the appraisal district"))

    def test_all_down(self):
        def down(known):
            raise self.r.Problem("no answer")
        self.r.LATEST = dict.fromkeys(self.r.LATEST, down)
        self.assertEqual(self.go()["outcome"], "failed")

    def refused(self, source, edit, words):
        before = self.state()
        self.newer(source)
        self.edits[source] = edit
        result = self.go()
        self.assertEqual(result["outcome"], "partial")
        self.assertIn(words, result["sources"][source]["reason"])
        self.assertEqual(self.state(), before)

    def test_blank_column_is_refused(self):
        self.refused("census", lambda t, rows: [dict(r, median_rent_acs="") if "median_rent_acs" in r else r for r in rows], "median_rent_acs")

    def test_one_wild_figure_is_refused(self):
        self.refused("zillow", lambda t, rows: [dict(r, zhvi="338") if r["zip"] == "77003" else r for r in rows], "77003")

    def test_halved_bills_are_refused(self):
        def edit(t, rows):
            for r in rows[:32]:
                if r.get("median_tax_bill_est"):
                    r["median_tax_bill_est"] = str(round(float(r["median_tax_bill_est"]) / 2))
            return rows
        self.refused("hcad", edit, "median_tax_bill_est")

    def test_words_in_a_number_column_are_refused(self):
        self.refused("census", lambda t, rows: [dict(r, population="n/a") if "median_income" in r else r for r in rows], "population")

    def test_nan_is_refused(self):
        self.refused("census", lambda t, rows: [dict(r, population="nan") if "median_income" in r and r["zip"] == "77003" else r for r in rows], "population")

    def test_dropped_zip_codes_are_allowed(self):
        gone = {"77002", "77003", "77004", "77005"}
        self.newer("zillow")
        self.edits["zillow"] = lambda t, rows: [r for r in rows if r["zip"] not in gone]
        self.assertEqual(self.go()["outcome"], "new")

    def test_new_year_without_rates(self):
        this = self.now["hcad"]
        self.now["hcad"] = dict(this, version="next", tax_year=this["tax_year"] + 1)
        self.r.roll = lambda year: this
        builds = []
        def build(source, now, raw, out):
            builds.append(now["version"])
            raw.mkdir(parents=True)
            raise self.r.Problem("rates not adopted yet: a main taxing unit has no rate")
        self.r.build = build
        for _ in range(2):
            result = self.go()
            self.assertEqual((result["outcome"], result["waiting"]), ("current", str(this["tax_year"] + 1)))
        self.assertEqual(builds, ["next"], "a roll known to have no rates was downloaded again")
        # Published again, now with its rates.
        self.now["hcad"] = dict(self.now["hcad"], version="next with rates")
        self.r.build = self.fake_build
        self.assertEqual(self.go()["waiting"], "")
        kept = json.loads(self.r.SOURCES.read_text(encoding="utf-8"))["hcad"]
        self.assertEqual((kept["version"], kept["tax_year"], "no_rates" in kept), ("next with rates", this["tax_year"] + 1, False))

    def test_earlier_roll_published_again_while_the_new_one_waits(self):
        this = self.now["hcad"]
        self.now["hcad"] = dict(this, version="next", tax_year=this["tax_year"] + 1)
        self.r.roll = lambda year: dict(this, version="this, again")
        def build(source, now, raw, out):
            if now["version"] == "next":
                raw.mkdir(parents=True)
                raise self.r.Problem("rates not adopted yet: a main taxing unit has no rate")
            self.fake_build(source, now, raw, out)
        self.r.build = build
        self.assertEqual(self.go()["waiting"], str(this["tax_year"] + 1))
        kept = json.loads(self.r.SOURCES.read_text(encoding="utf-8"))["hcad"]
        self.assertEqual((kept["version"], kept["no_rates"]), ("this, again", "next"))

    def test_force_rebuilds_the_roll_in_use_while_the_new_one_waits(self):
        this = self.now["hcad"]
        self.now["hcad"] = dict(this, version="next", tax_year=this["tax_year"] + 1)
        self.r.roll = lambda year: this
        builds = []
        def build(source, now, raw, out):
            builds.append(now["version"])
            if now["version"] == "next":
                raw.mkdir(parents=True)
                raise self.r.Problem("rates not adopted yet: a main taxing unit has no rate")
            self.fake_build(source, now, raw, out)
        self.r.build = build
        self.go("--force", "hcad")
        self.assertEqual(builds, ["next", this["version"]])

    def test_a_check_builds_nothing_even_when_forced(self):
        self.r.build = lambda *a: self.fail("built during a check")
        sys.argv = ["refresh.py", "--check-only", "--force", "zillow"]
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.r.main()
        self.assertNotIn("newer", said.getvalue())

    def test_table_that_cannot_be_replaced(self):
        held = self.r.DATA / "zillow_zip.csv"
        held.chmod(0o444)
        self.addCleanup(held.chmod, 0o644)
        try:
            open(held, "r+b").close()
            self.skipTest("this user may write read-only files")
        except OSError:
            pass
        self.assertEqual(self.go()["outcome"], "current")
        self.newer("zillow")
        self.r.build = lambda *a: self.fail("downloaded although the table cannot be replaced")
        self.assertIn("zillow_zip.csv cannot be replaced", self.go()["sources"]["zillow"]["reason"])

    def test_missing_packages_stop_the_run_first(self):
        find = self.r.importlib.util.find_spec
        self.r.importlib.util.find_spec = lambda m: None if m == "shapely" else find(m)
        self.addCleanup(setattr, self.r.importlib.util, "find_spec", find)
        with self.assertRaisesRegex(SystemExit, "requirements.txt"):
            self.go()

    def test_failed_swap_puts_everything_back(self):
        before = self.state()
        self.newer("zillow")
        self.raise_values()
        real = self.r.os.replace
        def replace(a, b):
            if Path(b).name == "zillow_zip.csv":
                raise PermissionError("in use")
            return real(a, b)
        self.r.os.replace = replace
        self.addCleanup(setattr, self.r.os, "replace", real)
        with self.assertRaises(PermissionError):
            self.go()
        after = {k: v for k, v in self.state().items() if not k.endswith(".new")}
        self.assertEqual(after, before)

    def test_leftovers_of_a_killed_run_are_deleted(self):
        (self.r.WORK / "hcad" / "raw").mkdir(parents=True)
        (self.r.WORK / "hcad" / "raw" / "Real_acct_owner.zip").write_text("made-up")
        self.go()

    def test_damaged_asset_is_rebuilt(self):
        path = self.r.ASSETS / "occupations.json"
        whole = path.read_bytes()
        path.write_bytes(whole[:300000])
        self.go()
        self.assertEqual(path.read_bytes(), whole)

    def test_second_run_is_turned_away(self):
        with self.r.only_one():
            p = subprocess.run([sys.executable, "-I", "-B", str(self.root / "scripts" / "refresh.py"), "--check-only"], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout.strip()), (3, "another refresh is running"))

    def test_time_limit(self):
        self.r.TIME_LIMIT = -1
        self.r.LATEST["zillow"] = lambda known: self.r.request("https://example.invalid/")
        self.assertIn("time limit", self.go()["sources"]["zillow"]["reason"])


if __name__ == "__main__":
    unittest.main()
