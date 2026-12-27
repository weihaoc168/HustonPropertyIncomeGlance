# Houston Property Income Glance 🏙️ — Every Houston ZIP code, on one map

<p align="center">
  <img src="docs/images/map.png" alt="The page's first screen: a map of Harris County ZIP codes shaded by median household income in muted clay and sand tones, beside a card of county figures.">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/ZIP%20codes-143-cfae95?style=flat-square&labelColor=1f1c1b" alt="143 ZIP codes">
  <img src="https://img.shields.io/badge/python-3.11%2B-a3b59a?style=flat-square&labelColor=1f1c1b" alt="Python 3.11 or newer">
  <img src="https://img.shields.io/badge/charts-D3%207-b79dab?style=flat-square&labelColor=1f1c1b" alt="Charts drawn with D3 7">
  <img src="https://img.shields.io/badge/API%20keys-none-cf9a86?style=flat-square&labelColor=1f1c1b" alt="No API keys needed">
</p>

Houston Property Income Glance is an interactive page about Harris County, Texas. Pick a ZIP code and see what households there earn, what residents do for work, what homes and rent cost, and what the property tax bill comes to. The figures come from the Census Bureau, Zillow Research and the Harris Central Appraisal District.

**Live when you ask.** Run it on your computer and press **Update data**. It asks each publisher for its latest release, downloads anything newer, rebuilds the tables, checks them against the ones in use, and swaps them in while the page is open. A source that fails a check keeps its earlier figures.

**Areas, never people.** The page has no owner names, no addresses and no single properties. It does not match anyone to a LinkedIn profile. Links go to Zillow's home search and LinkedIn's job listings for a ZIP code, and nothing is collected from either site.

[Quick start](#quick-start) · [What you can do](#what-you-can-do) · [How it fits together](#how-it-fits-together) · [Data and credits](#data-and-credits) · [Limits](#read-this-before-quoting-a-number) · [Security](#security)

## Quick start

You need [Python 3.11 or newer](https://www.python.org/downloads/).

```bash
git clone https://github.com/weihaoc168/HustonPropertyIncomeGlance.git
cd HustonPropertyIncomeGlance
python server.py
```

Open the address it prints. The figures are already in the repository, so the page works right away. On macOS and Linux, type `python3` instead of `python` in every command here.

To use the **Update data** button, install the packages the refresh needs, then start the server again:

```bash
python -m pip install -r requirements.txt
```

When every source has something new, an update downloads about 480 MB, most of it the appraisal roll. When nothing is new, it takes a few seconds.

## What you can do

- **Color the map** by any of 38 measures: income, home value, rent, tax bill, or the share of residents in each of 24 occupation groups.
- **Browse the top tens.** Each ranking is a row of cards, and each card shows the ZIP code's own outline.
- **Open a ZIP code** to see its home value since 2016, income ranges and property tax beside the county's, and the occupation groups its residents work in.
- **Compare** income with home value across ZIP codes, and see which 20 taxing units reach the most homes.
- **Search and sort** every ZIP code in one table.
- **Share a view.** The open ZIP code and the map's measure are kept in the address.

<p align="center">
  <img src="docs/images/rankings.png" alt="Two rankings as rows of cards, with large outlined rank numbers and the shape of each ZIP code: highest household income, and strongest home value change in a year.">
</p>

<p align="center">
  <img src="docs/images/profile.png" alt="The profile of ZIP code 77008: a home value chart since 2016 with the county's line below it, and cards for rent, income ranges and occupation groups.">
</p>

<p align="center">
  <img src="docs/images/change.png" alt="The map shaded by home value change over one year: clay tones for falls, muted teal tones for rises.">
</p>

The colors are a Morandi-style scale: muted clay, sand, sage, teal and mauve on warm charcoal. The steps were measured to stay apart for the common kinds of color blindness, and rises and falls always carry an arrow or a sign as well.

## How it fits together

- **`index.html`** is the page you open. It loads `page/host.js`, which loads everything else.
- **`page/`** holds the page: its layout and style (`index.html`), shared state and calculations (`core.js`), the map (`map.js`), the charts and tables (`panels.js`) and the update button (`update.js`). `page/assets/` holds the figures it draws.
- **`server.py`** serves the page on your computer and runs a refresh when the button is pressed. It uses only Python's standard library.
- **`scripts/refresh.py`** is the update. It runs the build script for each source, checks the result and replaces the tables together.
- **`data/`** holds the finished tables as CSV and GeoJSON, ready for a spreadsheet or your own analysis. `data/sources.json` records which releases they came from.

The page is static apart from the button, so any web host can serve it, GitHub Pages included. The button only appears when `server.py` is running.

## Data and credits

| Figures | Source | In this repository |
| --- | --- | --- |
| Income, households, occupations, rent, home ownership | [U.S. Census Bureau](https://www.census.gov/programs-surveys/acs), American Community Survey 5-year estimates, through [Census Reporter](https://censusreporter.org) | 2020 to 2024 |
| Home values and rent | [Zillow Research](https://www.zillow.com/research/data/), Zillow Home Value Index and Observed Rent Index | Through November 2026 |
| Property tax, market value, homes on the roll | [Harris Central Appraisal District](https://hcad.org/pdata/pdata-property-downloads.html), public data files | Tax year 2026 roll, published December 20, 2026 |
| ZIP code outlines, roads, water | [Census Bureau TIGERweb](https://tigerweb.geo.census.gov) | 2020 ZIP Code Tabulation Areas |

Data provided by Zillow Group. The figures belong to their publishers and stay under their terms, so check those before you republish them. This project is independent, and none of these organizations endorses it.

## Read this before quoting a number

- **Tax bills are estimates.** Each one multiplies a home's taxable value by its taxing units' rates in the appraisal district's file. The page shows the middle bill in each ZIP code, not anyone's actual bill.
- **Occupation groups are not job titles.** They are the Census Bureau's 24 groups, counted for employed residents where they live, not where they work.
- **Survey figures have a margin of error,** which is wide in small ZIP codes. The rankings leave out ZIP codes with fewer than 1,000 households.
- **Some ZIP codes cross the county line.** Their tax figures cover only the homes on Harris County's roll, while their Census and Zillow figures cover the whole ZIP code.
- **ZIP code areas are the Census Bureau's version,** which differs a little from postal delivery routes.

## Security

- `server.py` listens on `127.0.0.1`, so other computers cannot reach it. It hands out only the page's own files, and other websites cannot start an update.
- The appraisal district's download contains owner names and addresses. A refresh keeps it in a temporary folder outside the project, reads only the columns it needs, writes only ZIP-level figures, and deletes the folder when the run ends. If a run is cut off, the next one deletes what it left.
- The page loads one outside file, D3 from cdnjs, pinned to an exact version by its checksum. A content security policy blocks everything else.

## Development

Install the packages from `requirements.txt` first. The tests use made-up data and download nothing:

```bash
python -B tests/test_refresh.py
python -B tests/test_server.py
```

To see whether anything newer is out, without changing a file:

```bash
python -B scripts/refresh.py --check-only
```

## License

No license has been chosen for the code yet. Until there is one, please ask before reusing it. The data keeps its publishers' terms, listed under [Data and credits](#data-and-credits).
