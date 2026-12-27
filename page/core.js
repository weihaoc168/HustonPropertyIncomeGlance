// Shared state, number formats and the two calculations every part of the page reads.
const hm = (window.hm = {});

hm.COUNTY = 'Harris County';
// The rankings leave out ZIP codes with fewer households than this.
hm.FLOOR = 1000;

/* ---------- small helpers ---------- */

hm.num = (v) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));

const f0 = d3.format(',.0f');
const f1 = d3.format('.1f');
const f2 = d3.format('.2f');
const sign = (v) => (v > 0 ? '+' : v < 0 ? '\u2212' : '');

hm.fmt = {
  usdK: (v) =>
    Math.abs(v) >= 999.5e6
      ? '$' + f2(v / 1e9).replace(/\.?0+$/, '') + 'B'
      : Math.abs(v) >= 999500
        ? '$' + f2(v / 1e6).replace(/\.?0+$/, '') + 'M'
        : Math.abs(v) >= 1000
          ? '$' + f0(v / 1000) + 'K'
          : '$' + f0(v),
  usd0: (v) => '$' + f0(v),
  pct: (v) => f1(v) + '%',
  pct2: (v) => f2(v) + '%',
  spct: (v) => sign(v) + f1(Math.abs(v)) + '%',
  ratio: (v) => f1(v) + '\u00d7',
  int: (v) => f0(v),
  year: (v) => String(Math.round(v)),
  sqft: (v) => f0(v) + ' sq ft',
  text: (v) => String(v),
};

// Legend breaks are rounded to what the format can show, so a class label never lies about its edge.
hm.STEP = { usdK: 1000, usd0: 50, pct: 0.1, pct2: 0.01, spct: 0.1, ratio: 0.1, int: 10 };

/* ---------- what the map can be colored by ---------- */

// src/field say where a reader can check the number: a file as it came, or the "zips" calculation.
hm.METRICS = {
  median_income: { label: 'Median household income', src: 'census', field: 'median_income', fmt: 'usdK' },
  pct_200k_plus: { label: 'Households earning $200K or more', src: 'zips', field: 'pct_200k_plus', fmt: 'pct' },
  pct_100k_plus: { label: 'Households earning $100K or more', src: 'zips', field: 'pct_100k_plus', fmt: 'pct' },
  pct_lt25k: { label: 'Households earning under $25K', src: 'zips', field: 'pct_lt25k', fmt: 'pct' },
  zhvi: { label: 'Typical home value', src: 'zillow', field: 'zhvi', fmt: 'usdK' },
  zhvi_yoy_pct: { label: 'Home value change over 1 year', src: 'zillow', field: 'zhvi_yoy_pct', fmt: 'spct', diverging: true },
  zhvi_5y_pct: { label: 'Home value change over 5 years', src: 'zillow', field: 'zhvi_5y_pct', fmt: 'spct', diverging: true },
  zori: { label: 'Typical monthly rent', src: 'zillow', field: 'zori', fmt: 'usd0' },
  value_to_income: { label: 'Home value as a multiple of income', src: 'zips', field: 'value_to_income', fmt: 'ratio' },
  median_tax_bill_est: { label: 'Median property tax bill (estimate)', src: 'hcad', field: 'median_tax_bill_est', fmt: 'usd0' },
  effective_tax_rate_pct: { label: 'Effective property tax rate', src: 'hcad', field: 'effective_tax_rate_pct', fmt: 'pct2' },
  tax_pct_of_income: { label: 'Tax bill as a share of household income', src: 'zips', field: 'tax_pct_of_income', fmt: 'pct' },
  median_market_value: { label: 'Median market value', src: 'hcad', field: 'median_market_value', fmt: 'usdK' },
  homestead_pct: { label: 'Homes with a homestead exemption', src: 'hcad', field: 'homestead_pct', fmt: 'pct' },
  // Shown in the profile and table, not offered as map colors:
  median_income_moe: { label: 'Margin of error', src: 'census', field: 'median_income_moe', fmt: 'usdK' },
  population: { label: 'Residents', src: 'census', field: 'population', fmt: 'int' },
  households: { label: 'Households', src: 'census', field: 'households', fmt: 'int' },
  owner_occupied_pct: { label: 'Homes lived in by their owner', src: 'census', field: 'owner_occupied_pct', fmt: 'pct' },
  median_rent_acs: { label: 'Median rent (Census)', src: 'census', field: 'median_rent_acs', fmt: 'usd0' },
  homes: { label: 'Single-family homes on the roll', src: 'hcad', field: 'homes', fmt: 'int' },
  median_living_area_sqft: { label: 'Median home size', src: 'hcad', field: 'median_living_area_sqft', fmt: 'sqft' },
  median_year_built: { label: 'Median year built', src: 'hcad', field: 'median_year_built', fmt: 'year' },
  pct_25_50k: { label: '$25K to $50K', src: 'zips', field: 'pct_25_50k', fmt: 'pct' },
  pct_50_75k: { label: '$50K to $75K', src: 'zips', field: 'pct_50_75k', fmt: 'pct' },
  pct_75_100k: { label: '$75K to $100K', src: 'zips', field: 'pct_75_100k', fmt: 'pct' },
  pct_100_150k: { label: '$100K to $150K', src: 'zips', field: 'pct_100_150k', fmt: 'pct' },
  pct_150_200k: { label: '$150K to $200K', src: 'zips', field: 'pct_150_200k', fmt: 'pct' },
};

hm.OCC = [
  ['management', 'Management'],
  ['business_finance', 'Business and financial operations'],
  ['computer_math', 'Computer and mathematical'],
  ['architecture_engineering', 'Architecture and engineering'],
  ['science', 'Life, physical and social science'],
  ['community_social', 'Community and social service'],
  ['legal', 'Legal'],
  ['education', 'Educational instruction and library'],
  ['arts_media', 'Arts, design, entertainment, sports and media'],
  ['health_practitioners', 'Health practitioners'],
  ['health_technicians', 'Health technologists and technicians'],
  ['healthcare_support', 'Healthcare support'],
  ['protective_service', 'Protective service'],
  ['food_service', 'Food preparation and serving'],
  ['cleaning_maintenance', 'Building and grounds cleaning and maintenance'],
  ['personal_care', 'Personal care and service'],
  ['sales', 'Sales and related'],
  ['office_admin', 'Office and administrative support'],
  ['farming', 'Farming, fishing and forestry'],
  ['construction', 'Construction and extraction'],
  ['installation_repair', 'Installation, maintenance and repair'],
  ['production', 'Production'],
  ['transportation', 'Transportation'],
  ['material_moving', 'Material moving'],
];
for (const [code, label] of hm.OCC) {
  hm.METRICS['occ_' + code] = {
    label: 'Share of workers: ' + label,
    src: 'occupations',
    field: 'share_pct',
    key: 'occ_' + code,
    fmt: 'pct',
    where: (zip) => 'zip=' + hm.enc(zip) + '&occ_code=' + code,
  };
}

// Measures the profile and table show but the "Color the map by" menu does not offer.
hm.OFF_MAP = new Set(['median_income_moe', 'population', 'households', 'owner_occupied_pct', 'median_rent_acs', 'homes', 'median_living_area_sqft', 'median_year_built', 'pct_25_50k', 'pct_50_75k', 'pct_75_100k', 'pct_100_150k', 'pct_150_200k']);
// A viewer's stored value is only taken when it names a measure the menu offers.
hm.canMap = (key) => Object.prototype.hasOwnProperty.call(hm.METRICS, key) && !hm.OFF_MAP.has(key);

// A mark's where-clause keeps &, = and % out of names and values.
hm.enc = (v) => String(v).replace(/[%&=]/g, (c) => '%' + c.charCodeAt(0).toString(16).toUpperCase());

/* ---------- state: which metric colors the map, which ZIP is open ---------- */

hm.DEFAULTS = { metric: 'median_income', zip: '' };
hm.state = Object.assign({}, hm.DEFAULTS);
hm.sort = { key: 'median_income', dir: -1 };
hm.DRAWINGS = [];

const seen = {};
const readParams = () => {
  try {
    return dash.params() || {};
  } catch (e) {
    return {};
  }
};

// Take the dashboard's own value for a name whenever it changes there (a reset, a restored view).
hm.sync = () => {
  const p = readParams();
  for (const k of Object.keys(hm.DEFAULTS)) {
    const v = p[k] === null || p[k] === undefined ? hm.DEFAULTS[k] : String(p[k]);
    if (!(k in seen) || v !== seen[k]) {
      // A ZIP that changed outside the page (a reset, a restored view): the map should follow it.
      if (k in seen && k === 'zip' && v !== hm.state[k]) hm.refocus = true;
      seen[k] = v;
      hm.state[k] = v;
    }
  }
  if (!hm.canMap(hm.state.metric)) hm.state.metric = hm.DEFAULTS.metric;
};

hm.redraw = () => {
  for (const name of hm.DRAWINGS) {
    try {
      dash.draw(name);
    } catch (e) {
      /* a drawing that is not on the page */
    }
  }
};

hm.set = (patch) => {
  Object.assign(hm.state, patch);
  if (hm.chrome) hm.chrome();
  let moved = false;
  try {
    const text = (v) => String(v === null || v === undefined ? '' : v);
    const before = readParams();
    dash.setParams(patch);
    const after = readParams();
    moved = Object.keys(patch).some((k) => text(before[k]) !== text(after[k]));
  } catch (e) {
    moved = false;
  }
  // When the dashboard's own value moved it redraws by itself; otherwise redraw here.
  if (!moved) hm.redraw();
};

/* ---------- reading data ---------- */

hm.rows = (id) => {
  const d = dash.data(id);
  return d && d.status === 'ok' && Array.isArray(d.data) ? d.data : [];
};

// 'ok' once every named source has loaded; 'loading' while any is on its way; otherwise why it stopped.
hm.status = (...ids) => {
  let out = 'ok';
  for (const id of ids) {
    const d = dash.data(id);
    const s = d ? d.status : 'missing';
    if (s === 'ok') continue;
    if (s === 'loading') {
      if (out === 'ok') out = 'loading';
    } else if (s === 'connect' || s === 'declined') {
      if (out !== 'error') out = s;
    } else {
      out = 'error';
    }
  }
  return out;
};

let indexFor = null;
let index = new Map();
hm.zipIndex = () => {
  const rows = hm.rows('zips');
  if (rows !== indexFor) {
    indexFor = rows;
    index = new Map(rows.map((r) => [String(r.zip), r]));
  }
  return index;
};
hm.row = (zip) => hm.zipIndex().get(zip) || null;
hm.zipRows = () => hm.rows('zips').filter((r) => r.zip !== hm.COUNTY);

// The ZIP whose numbers the profile shows; the county stands in until one is picked.
hm.selected = () => (hm.state.zip && hm.state.zip !== hm.COUNTY && hm.zipIndex().has(hm.state.zip) ? hm.state.zip : '');

hm.value = (row, key) => {
  const m = hm.METRICS[key];
  if (!row || !m) return null;
  return hm.num(row[m.key || m.field]);
};

hm.show = (row, key) => {
  const m = hm.METRICS[key];
  const v = hm.value(row, key);
  if (v === null) return '\u2014';
  let s = hm.fmt[m.fmt](v);
  // The Census reports a median above its cap only as "that much or more".
  if (key === 'median_income' && hm.num(row.income_topcoded) === 1) s += '+';
  // The Census caps median rent at $3,500: the code 3501 means "$3,500 or more".
  if (key === 'median_rent_acs' && v >= 3501) s = '$3,500+';
  return s;
};

// The smallest element that shows a value says which source, column and row it came from.
hm.mark = (node, key, zip) => {
  const m = hm.METRICS[key];
  node.setAttribute('data-source', m.src);
  node.setAttribute('data-field', m.field);
  node.setAttribute('data-where', m.where ? m.where(zip) : 'zip=' + hm.enc(zip));
  return node;
};

/* ---------- colors and classes for the map ---------- */

// The ramps are named in the page's styles, so a printed page can use lighter ones.
const ramp = (...names) => names.map((n) => 'var(--hm-' + n + ')');
hm.seqColors = () => ramp('q1', 'q2', 'q3', 'q4', 'q5');
hm.divColors = () => ramp('n3', 'n2', 'n1', 'p1', 'p2', 'p3');

const roundTo = (v, step) => Math.round(v / step) * step;
const tidy = (v) => Number(v.toPrecision(12));
// The number a format prints, so an area is classed by the figure the reader sees.
const DIGITS = { pct: 1, pct2: 2, spct: 1, ratio: 1, usd0: 0, int: 0 };
const printed = (v, fmt) => {
  if (fmt !== 'usdK') return fmt in DIGITS ? Number(v.toFixed(DIGITS[fmt])) : v;
  // The same rounding as the usdK format: to the thousand, then the hundredth of a million, then of a billion.
  const [unit, digits] = Math.abs(v) >= 999.5e6 ? [1e9, 2] : Math.abs(v) >= 999500 ? [1e6, 2] : Math.abs(v) >= 1000 ? [1e3, 0] : [1, 0];
  return tidy(Number((v / unit).toFixed(digits)) * unit);
};

let scaleFor = { rows: null, key: null, scale: null };
hm.scale = (key) => {
  const rows = hm.rows('zips');
  if (scaleFor.rows === rows && scaleFor.key === key) return scaleFor.scale;
  const m = hm.METRICS[key];
  const values = hm
    .zipRows()
    .map((r) => hm.value(r, key))
    .filter((v) => v !== null)
    .sort(d3.ascending);
  let scale = { empty: true, breaks: [], colors: [], labels: [], classOf: () => -1 };
  if (values.length) {
    const step = hm.STEP[m.fmt] || 1;
    const f = hm.fmt[m.fmt];
    // Around zero the sign decides the side; elsewhere an area is classed by the figure it prints.
    const asShown = (v) => (m.diverging ? v : printed(v, m.fmt));
    let breaks;
    let colors;
    if (m.diverging) {
      // Equal steps either side of zero, wide enough to hold all but the far tails.
      const reach = Math.max(Math.abs(d3.quantile(values, 0.05)), Math.abs(d3.quantile(values, 0.95)), step * 3);
      const third = Math.max(step, roundTo(reach / 3, step));
      breaks = [-2 * third, -third, 0, third, 2 * third].map(tidy);
      colors = hm.divColors();
    } else {
      // Each break is rounded to what its label can show.
      breaks = [0.2, 0.4, 0.6, 0.8].map((q) => asShown(tidy(roundTo(d3.quantile(values, q), step))));
      // Keep a break only if some area falls between it and the one before, and some area is at or above it: no class is empty.
      const shown = values.map(asShown);
      let from = -Infinity;
      breaks = breaks.filter((b) => {
        const holds = b <= shown[shown.length - 1] && shown.some((v) => v >= from && v < b);
        if (holds) from = b;
        return holds;
      });
      // With fewer classes the lowest one stays the lightest.
      colors = hm.seqColors().slice(0, breaks.length + 1);
    }
    const labels = colors.map((c, i) => {
      // With one class, name it by its figure, or by its range when the areas differ.
      if (!breaks.length) return f(values[0]) === f(values[values.length - 1]) ? f(values[0]) : f(values[0]) + ' to ' + f(values[values.length - 1]);
      if (i === 0) return 'Under ' + f(breaks[0]);
      if (i === colors.length - 1) return f(breaks[i - 1]) + ' or more';
      return f(breaks[i - 1]) + ' to ' + f(breaks[i]);
    });
    scale = {
      empty: false,
      breaks,
      colors,
      labels,
      classOf: (v) => (v === null ? -1 : d3.bisectRight(breaks, asShown(v))),
      count: values.length,
    };
  }
  scaleFor = { rows, key, scale };
  return scale;
};

/* ---------- the calculations ---------- */

dash.calc('zips', {
  title: 'ZIP code profiles',
  description: 'One row per ZIP code: Census, Zillow and appraisal-roll figures joined on ZIP, with shares worked out from the counts.',
  inputs: ['census', 'occupations', 'zillow', 'hcad'],
  fn: (census, occupations, zillow, hcad) => {
    const n = (v) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
    const share = (part, whole) => (n(part) === null || !n(whole) ? null : Math.round((1000 * n(part)) / n(whole)) / 10);
    const byZip = (rows) => new Map(rows.map((r) => [String(r.zip), r]));
    const zil = byZip(zillow);
    const roll = byZip(hcad);
    const jobs = new Map();
    for (const o of occupations) {
      const zip = String(o.zip);
      if (!jobs.has(zip)) jobs.set(zip, []);
      jobs.get(zip).push(o);
    }
    return census.map((c) => {
      const zip = String(c.zip);
      const z = zil.get(zip) || {};
      const h = roll.get(zip) || {};
      const occ = (jobs.get(zip) || []).slice().sort((a, b) => (n(b.workers) || 0) - (n(a.workers) || 0));
      const income = n(c.median_income);
      const capped = n(c.income_topcoded) === 1;
      const households = n(c.households);
      const over100k = (n(c.inc_100_150k) || 0) + (n(c.inc_150_200k) || 0) + (n(c.inc_200k_plus) || 0);
      const homeValue = n(z.zhvi);
      const taxBill = n(h.median_tax_bill_est);
      const row = {
        zip,
        city: z.city || '',
        population: n(c.population),
        households,
        median_income: income,
        median_income_moe: n(c.median_income_moe),
        income_topcoded: capped ? 1 : 0,
        pct_lt25k: share(c.inc_lt25k, households),
        pct_25_50k: share(c.inc_25_50k, households),
        pct_50_75k: share(c.inc_50_75k, households),
        pct_75_100k: share(c.inc_75_100k, households),
        pct_100_150k: share(c.inc_100_150k, households),
        pct_150_200k: share(c.inc_150_200k, households),
        pct_200k_plus: share(c.inc_200k_plus, households),
        pct_100k_plus: households ? share(over100k, households) : null,
        owner_occupied_pct: n(c.owner_occupied_pct),
        median_rent_acs: n(c.median_rent_acs),
        employed: n(c.employed),
        top_occupation: occ.length && n(occ[0].workers) ? occ[0].occupation : '',
        top_occupation_pct: occ.length ? n(occ[0].share_pct) : null,
        zhvi: homeValue,
        zhvi_yoy_pct: n(z.zhvi_yoy_pct),
        zhvi_5y_pct: n(z.zhvi_5y_pct),
        zori: n(z.zori),
        homes: n(h.homes),
        median_market_value: n(h.median_market_value),
        median_tax_bill_est: taxBill,
        effective_tax_rate_pct: n(h.effective_tax_rate_pct),
        homestead_pct: n(h.homestead_pct),
        median_living_area_sqft: n(h.median_living_area_sqft),
        median_year_built: n(h.median_year_built),
        // A capped median income is only a floor, so ratios built on it are left out.
        value_to_income: homeValue !== null && income && !capped ? Math.round((10 * homeValue) / income) / 10 : null,
        tax_pct_of_income: taxBill !== null && income && !capped ? Math.round((1000 * taxBill) / income) / 10 : null,
      };
      for (const o of occ) row['occ_' + o.occ_code] = n(o.share_pct);
      return row;
    });
  },
});

dash.calc('summary', {
  title: 'County summary',
  description: 'The lowest and highest ZIP medians, the county-wide figures, and how closely income and home value move together across ZIP codes.',
  inputs: ['zips'],
  fn: (zips) => {
    const rows = Array.isArray(zips) ? zips : [];
    const county = rows.find((r) => r.zip === 'Harris County') || {};
    const areas = rows.filter((r) => r.zip !== 'Harris County');
    const withIncome = areas.filter((r) => r.median_income !== null).sort((a, b) => a.median_income - b.median_income);
    const low = withIncome[0] || {};
    const high = withIncome[withIncome.length - 1] || {};
    const pairs = areas.filter((r) => r.median_income !== null && r.zhvi !== null);
    let r = null;
    if (pairs.length > 2) {
      const mean = (xs) => xs.reduce((s, x) => s + x, 0) / xs.length;
      const mx = mean(pairs.map((p) => p.median_income));
      const my = mean(pairs.map((p) => p.zhvi));
      let sxy = 0;
      let sxx = 0;
      let syy = 0;
      for (const p of pairs) {
        sxy += (p.median_income - mx) * (p.zhvi - my);
        sxx += (p.median_income - mx) ** 2;
        syy += (p.zhvi - my) ** 2;
      }
      r = sxx && syy ? Math.round((100 * sxy) / Math.sqrt(sxx * syy)) / 100 : null;
    }
    return [
      {
        zip_count: areas.length,
        income_low: low.median_income === undefined ? null : low.median_income,
        income_low_zip: low.zip || '',
        income_high: high.median_income === undefined ? null : high.median_income,
        income_high_zip: high.zip || '',
        income_high_capped: high.income_topcoded || 0,
        county_income: county.median_income === undefined ? null : county.median_income,
        county_home_value: county.zhvi === undefined ? null : county.zhvi,
        county_tax_bill: county.median_tax_bill_est === undefined ? null : county.median_tax_bill_est,
        county_tax_rate: county.effective_tax_rate_pct === undefined ? null : county.effective_tax_rate_pct,
        income_value_r: r,
        income_value_n: pairs.length,
      },
    ];
  },
});
