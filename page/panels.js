// Everything beside the map: the opening sentence, the rankings, the ZIP profile, the scatter, and the tables.
const hm = window.hm;

const each = (selector, fn) => {
  for (const node of document.querySelectorAll('.hm-root ' + selector)) fn(node);
};
const dash0 = () => document.createTextNode('\u2014');
const tag = (name, cls, text) => {
  const node = document.createElement(name);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};
const LINE = 'var(--hm-line)';
const CONTEXT = 'var(--cds-chart-muted)';
const calm = () => !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: no-preference)').matches);
const monthName = d3.utcFormat('%B %Y');
const shortMonth = d3.utcFormat('%b %Y');
const yearName = d3.utcFormat('%Y');
const dayName = d3.utcFormat('%B %-d, %Y');
const asDate = (text) => {
  const d = new Date(String(text));
  return Number.isNaN(d.getTime()) ? null : d;
};

/* ---------- what follows the pick: classes, hidden notes, control values ---------- */

hm.chrome = () => {
  const zip = hm.selected();
  const picked = !!zip;
  for (const node of document.querySelectorAll('.hm-root')) node.classList.toggle('hm-has-zip', picked);
  each('[data-when="zip"]', (n) => {
    n.hidden = !picked;
  });
  each('[data-when="county"]', (n) => {
    n.hidden = picked;
  });
  each('select[data-role="metric"]', (s) => {
    if (document.activeElement !== s) s.value = hm.state.metric;
  });
  each('[data-pick]', (b) => b.setAttribute('aria-pressed', b.getAttribute('data-pick') === hm.state.metric ? 'true' : 'false'));
  // Sentences kept in the page: which source line fits the measure, and which part failed to load.
  each('[data-from]', (n) => {
    n.hidden = n.getAttribute('data-from') !== hm.fromKey(hm.state.metric);
  });
  each('[data-fail]', (n) => {
    n.hidden = hm.status(...n.getAttribute('data-fail').split(' ').filter(Boolean)) !== 'error';
  });
  // The value chart's key names two lines, so it shows only when the ZIP code has one of its own (or may yet).
  each('[data-when="zipline"]', (n) => {
    n.hidden = !picked || (hm.status('zillow_history') !== 'loading' && !hm.rows('zillow_history').some((r) => String(r.zip) === zip && hm.num(r.zhvi) !== null));
  });
  // A ZIP code that reaches into a neighboring county: its tax figures cover the Harris County side only.
  const shape = zip ? hm.rows('zip_shapes').find((r) => String(r.zip) === zip) : null;
  const inside = shape ? hm.num(shape.county_share_pct) : null;
  const row = zip ? hm.row(zip) : null;
  const onRoll = !!row && hm.num(row.homes) !== null;
  each('[data-when="border"]', (n) => {
    n.hidden = !(inside !== null && inside < 90 && onRoll);
  });
  // A ZIP code with too few homes on the roll has no tax figures: say why.
  each('[data-when="noroll"]', (n) => {
    n.hidden = !(row && !onRoll && !(inside !== null && inside < 90));
  });
  each('[data-when="border-noroll"]', (n) => {
    n.hidden = !(row && !onRoll && inside !== null && inside < 90);
  });
};

dash.onData(() => {
  hm.sync();
  hm.chrome();
});

each('select[data-role="metric"]', (s) => {
  s.addEventListener('change', () => hm.set({ metric: s.value }));
});

each('[data-pick]', (b) => {
  b.addEventListener('click', () => {
    hm.set({ metric: b.getAttribute('data-pick') });
    each('select[data-role="metric"]', (s) => {
      s.value = hm.state.metric;
    });
  });
});

// Bring the full profile into view and put the keyboard focus on its title.
const showProfile = () => {
  each('#profile-title', (h) => h.focus({ preventScroll: true }));
  each('#zip-profile', (section) => section.scrollIntoView({ block: 'start', behavior: calm() ? 'auto' : 'smooth' }));
};
each('[data-go="zip-profile"]', (b) => b.addEventListener('click', showProfile));

// Opened from the map or its list, a ZIP code shows in the card beside the map. Opened from further down, its full profile comes into view.
const pick = (zip, moveMap, reveal) => {
  hm.set({ zip });
  if (moveMap && hm.mapApi) hm.mapApi.focus(zip);
  if (reveal && zip) showProfile();
};

each('button[data-clear]', (button) => {
  button.addEventListener('click', () => {
    hm.set({ zip: '' });
    if (hm.mapApi) hm.mapApi.zoom('reset');
    // The button hides itself: hand the keyboard focus to the profile's title.
    each('#profile-title', (h) => h.focus({ preventScroll: true }));
  });
});

/* ---------- a tooltip that stays inside its chart ---------- */

const placeTip = (tip, box, event) => {
  tip.hidden = false;
  const frame = box.getBoundingClientRect();
  const w = tip.offsetWidth;
  const h = tip.offsetHeight;
  let x = event.clientX - frame.left + 14;
  let y = event.clientY - frame.top - h - 10;
  if (x + w > frame.width - 4) x = event.clientX - frame.left - w - 14;
  if (y < 4) y = event.clientY - frame.top + 16;
  tip.style.left = Math.max(4, Math.min(x, frame.width - w - 4)) + 'px';
  tip.style.top = Math.max(4, y) + 'px';
};
const tipLine = (value, label, color) => {
  const line = tag('div', 'hm-tip-line');
  if (color) {
    const key = tag('i', 'hm-linekey');
    key.style.background = color;
    line.appendChild(key);
  }
  line.append(tag('b', '', value), tag('span', '', label));
  return line;
};

/* ---------- single figures ---------- */

// A where-clause such as "zip=Harris County" names the row of a file that a figure comes from.
const rowWhere = (rows, where) => {
  const pairs = String(where)
    .split('&')
    .map((p) => p.split('=').map((s) => decodeURIComponent(s)));
  return rows.find((r) => pairs.every(([k, v]) => String(r[k]) === v)) || null;
};

// The opening sentence and the dates in card headings: one row of the "summary" calculation, or the county's row of a file.
hm.DRAWINGS.push('sum');
dash.draw('sum', (el) => {
  const src = el.getAttribute('data-source') || 'summary';
  const state = hm.status(src);
  el.classList.toggle('dash-skeleton', state === 'loading');
  const where = el.getAttribute('data-where');
  const row = where ? rowWhere(hm.rows(src), where) : hm.rows(src)[0];
  const field = el.getAttribute('data-field');
  const fmt = el.getAttribute('data-fmt') || 'text';
  const v = row ? row[field] : null;
  if (v === null || v === undefined || v === '') {
    el.textContent = '\u2014';
    return;
  }
  let text;
  if (fmt === 'month') text = asDate(v) ? monthName(asDate(v)) : String(v);
  else if (fmt === 'day') text = asDate(v) ? dayName(asDate(v)) : String(v);
  else if (fmt === 'text') text = String(v);
  else if (fmt === 'r') text = d3.format('.2f')(Number(v));
  else text = hm.fmt[fmt](Number(v));
  if (field === 'income_high' && Number(row.income_high_capped) === 1) text += '+';
  el.textContent = text;
});

// One figure of the profile: for the ZIP that is open, or for the county beside it.
hm.DRAWINGS.push('val');
dash.draw('val', (el) => {
  const key = el.getAttribute('data-m');
  const zip = el.getAttribute('data-scope') === 'county' ? hm.COUNTY : hm.selected() || hm.COUNTY;
  const state = hm.status('zips');
  el.classList.toggle('dash-skeleton', state === 'loading');
  const row = hm.row(zip);
  const text = hm.METRICS[key] ? hm.show(row, key) : '\u2014';
  if (!row || text === '\u2014') {
    el.replaceChildren(dash0());
    return;
  }
  el.replaceChildren(hm.mark(tag('span', '', text), key, zip));
});

// A change with its direction: an arrow, a sign and a color, never the color alone.
hm.DRAWINGS.push('chip');
dash.draw('chip', (el) => {
  const key = el.getAttribute('data-m');
  const zip = hm.selected() || hm.COUNTY;
  const row = hm.row(zip);
  const v = hm.value(row, key);
  if (v === null) {
    el.replaceChildren(dash0());
    return;
  }
  const wrap = tag('span', v > 0 ? 'hm-up' : v < 0 ? 'hm-down' : '');
  const arrow = tag('span', 'hm-arrow', v > 0 ? '\u25b2 ' : v < 0 ? '\u25bc ' : '');
  arrow.setAttribute('aria-hidden', 'true');
  wrap.append(arrow, hm.mark(tag('b', '', hm.show(row, key)), key, zip));
  el.replaceChildren(wrap);
});

hm.DRAWINGS.push('topjob');
dash.draw('topjob', (el) => {
  const zip = hm.selected() || hm.COUNTY;
  const row = hm.row(zip);
  if (!row || !row.top_occupation) {
    el.replaceChildren(dash0());
    return;
  }
  const part = (text, field) => {
    const node = tag('span', '', text);
    node.setAttribute('data-source', 'zips');
    node.setAttribute('data-field', field);
    node.setAttribute('data-where', 'zip=' + hm.enc(zip));
    return node;
  };
  const share = hm.num(row.top_occupation_pct);
  el.replaceChildren(part(String(row.top_occupation), 'top_occupation'), ...(share === null ? [] : [document.createTextNode(', '), part(hm.fmt.pct(share), 'top_occupation_pct')]));
});

hm.DRAWINGS.push('zipname');
dash.draw('zipname', (el) => {
  const zip = hm.selected();
  const row = zip ? hm.row(zip) : null;
  el.textContent = zip ? 'ZIP ' + zip + (row && row.city ? ' \u00b7 ' + row.city : '') : hm.COUNTY;
});

hm.DRAWINGS.push('zipselect');
dash.draw('zipselect', (sel) => {
  const rows = hm
    .zipRows()
    .slice()
    .sort((a, b) => d3.ascending(a.zip, b.zip));
  if (sel.options.length !== rows.length + 1 || (rows[0] && sel.options[1].value !== rows[0].zip)) {
    sel.replaceChildren(new Option('All of Harris County', ''), ...rows.map((r) => new Option(r.zip + (r.city ? ' \u00b7 ' + r.city : ''), r.zip)));
  }
  sel.value = hm.selected();
  sel.onchange = () => pick(sel.value, true);
});

/* ---------- income ranges: one bar per bracket, with the county's share as a tick ---------- */

const BRACKETS = ['pct_lt25k', 'pct_25_50k', 'pct_50_75k', 'pct_75_100k', 'pct_100_150k', 'pct_150_200k', 'pct_200k_plus'];

hm.DRAWINGS.push('incbar');
dash.draw('incbar', (el) => {
  const key = el.getAttribute('data-m');
  const zip = hm.selected() || hm.COUNTY;
  const row = hm.row(zip);
  const county = hm.row(hm.COUNTY);
  const v = hm.value(row, key);
  // All seven bars share one scale, so their lengths compare.
  const top = Math.max(10, ...BRACKETS.map((k) => hm.value(row, k) || 0), ...BRACKETS.map((k) => hm.value(county, k) || 0));
  const full = Math.ceil(top / 10) * 10;
  const nodes = [];
  // A ZIP with no households has no bar, but still shows the county's tick.
  if (v !== null) {
    const fill = tag('i', 'hm-fill');
    fill.style.width = (100 * v) / full + '%';
    fill.style.background = LINE;
    nodes.push(fill);
  }
  const c = hm.value(county, key);
  if (zip !== hm.COUNTY && c !== null) {
    const tick = tag('i', 'hm-tick');
    tick.style.left = (100 * c) / full + '%';
    nodes.push(tick);
  }
  el.replaceChildren(...nodes);
});

/* ---------- jobs: the occupation groups people here work in, largest first ---------- */

hm.DRAWINGS.push('occ');
dash.draw('occ', (el) => {
  // The shares stand on their own: a pay file that is late or failed only leaves dashes in its column.
  const state = hm.status('occupations');
  el.classList.toggle('dash-skeleton', state === 'loading');
  const zip = hm.selected() || hm.COUNTY;
  const rows = hm
    .rows('occupations')
    .filter((r) => String(r.zip) === zip)
    .map((r) => ({ code: String(r.occ_code), name: String(r.occupation), share: hm.num(r.share_pct), workers: hm.num(r.workers) || 0 }))
    .sort((a, b) => b.workers - a.workers);
  if (state === 'error' || !rows.length) {
    el.replaceChildren(tag('li', 'hm-empty', state === 'error' ? 'The occupation figures did not load.' : state === 'ok' ? 'No occupation figures for this ZIP.' : ''));
    return;
  }
  const pay = new Map(hm.rows('occupation_pay').map((r) => [String(r.occ_code), hm.num(r.median_earnings)]));
  const top = Math.max(1, ...rows.map((r) => r.share || 0));
  el.replaceChildren(
    ...rows.map((r, i) => {
      const li = tag('li', i >= 10 ? 'hm-occ-row hm-more' : 'hm-occ-row');
      const track = tag('span', 'hm-track');
      const fill = tag('i', 'hm-fill');
      fill.style.width = (100 * (r.share || 0)) / top + '%';
      fill.style.background = LINE;
      track.appendChild(fill);
      const share = tag('span', 'hm-num', r.share === null ? '\u2014' : hm.fmt.pct(r.share));
      share.setAttribute('data-source', 'occupations');
      share.setAttribute('data-field', 'share_pct');
      share.setAttribute('data-where', 'zip=' + hm.enc(zip) + '&occ_code=' + hm.enc(r.code));
      const p = pay.get(r.code);
      const wage = tag('span', 'hm-num hm-muted', p === null || p === undefined ? '\u2014' : hm.fmt.usdK(p));
      if (p !== null && p !== undefined) {
        wage.setAttribute('data-source', 'occupation_pay');
        wage.setAttribute('data-field', 'median_earnings');
        wage.setAttribute('data-where', 'occ_code=' + hm.enc(r.code));
      }
      li.append(tag('span', 'hm-occ-name', r.name), track, share, wage);
      return li;
    }),
  );
});

each('[data-occ]', (button) => {
  button.addEventListener('click', () => {
    const open = button.getAttribute('data-occ') === 'all';
    each('.hm-occ-wrap', (w) => w.classList.toggle('hm-occ-open', open));
    each('[data-occ="all"]', (b) => {
      b.hidden = open;
    });
    each('[data-occ="top"]', (b) => {
      b.hidden = !open;
    });
    // The pressed button hides itself: the keyboard focus goes to its twin.
    each(open ? '[data-occ="top"]' : '[data-occ="all"]', (b) => {
      b.focus({ preventScroll: true });
      b.scrollIntoView({ block: 'nearest' });
    });
  });
});

/* ---------- home value over time, read like a price chart: values on the right, the latest one in a tag ---------- */

let range = 'all'; // years shown, or everything since 2016
let charts = 0;

each('[data-range]', (button) => {
  button.addEventListener('click', () => {
    range = button.getAttribute('data-range');
    each('[data-range]', (b) => b.setAttribute('aria-pressed', b === button ? 'true' : 'false'));
    dash.draw('trend');
  });
});

let historyFor = null;
let historyBy = new Map();
// Zillow's quarterly values by place, oldest first.
const history = (id) => {
  const rows = hm.rows('zillow_history');
  if (rows !== historyFor) {
    historyFor = rows;
    historyBy = d3.group(
      rows.map((r) => ({ zip: String(r.zip), t: asDate(r.month), v: hm.num(r.zhvi) })).filter((p) => p.t && p.v !== null).sort((a, b) => a.t - b.t),
      (p) => p.zip,
    );
  }
  return historyBy.get(id) || [];
};

hm.DRAWINGS.push('trend');
dash.draw('trend', {
  mount(el) {
    el.replaceChildren();
    const box = d3.select(el).append('div').attr('class', 'hm-chart-box');
    const svg = box.append('svg').attr('role', 'img').attr('class', 'hm-chart');
    const tip = box.append('div').attr('class', 'hm-tip').property('hidden', true);
    const msg = box.append('p').attr('class', 'hm-msg').property('hidden', true);
    return { box, svg, tip, msg, wash: 'hm-wash-' + ++charts };
  },
  update(el, made) {
    const state = hm.status('zillow_history');
    el.classList.toggle('dash-skeleton', state === 'loading');
    const zip = hm.selected();
    const county = history(hm.COUNTY);
    const own = zip ? history(zip) : [];
    const lines = [];
    if (own.length) lines.push({ id: zip, all: own, color: LINE });
    if (county.length) lines.push({ id: hm.COUNTY, all: county, color: own.length ? CONTEXT : LINE });
    const W = Math.floor(el.clientWidth);
    made.svg.selectAll('*').remove();
    made.tip.property('hidden', true);
    if (state !== 'ok' || !lines.length || W < 60) {
      made.svg.style('display', 'none');
      made.msg.property('hidden', state !== 'error' && state !== 'ok').text(state === 'error' ? 'The home value history did not load.' : state === 'ok' ? 'Zillow publishes no home value history here.' : '');
      return;
    }
    made.msg.property('hidden', !(zip && !own.length)).text(zip && !own.length ? 'Zillow publishes no home value index for ZIP ' + zip + '. The line is the county.' : '');
    made.svg.style('display', null);

    // The period starts at the last quarter end on or before its first day, so "1Y" always spans a full year.
    const newest = d3.max(lines, (l) => l.all[l.all.length - 1].t);
    const from = range === 'all' ? null : d3.utcYear.offset(newest, -Number(range));
    for (const l of lines) {
      const i = from ? d3.bisectRight(l.all.map((p) => +p.t), +from) - 1 : 0;
      l.points = l.all.slice(Math.max(0, i));
    }

    const H = W < 560 ? 240 : 330;
    const m = { top: 14, right: 66, bottom: 30, left: 2 };
    const points = lines.flatMap((l) => l.points);
    const x = d3.scaleUtc(d3.extent(points, (p) => p.t), [m.left, W - m.right - 8]);
    const [low, high] = d3.extent(points, (p) => p.v);
    const room = (high - low || high * 0.02) * 0.07;
    const y = d3.scaleLinear([low - room, high + room], [H - m.bottom, m.top]);
    const nameOf = (l) => (l.id === hm.COUNTY ? hm.COUNTY : 'ZIP ' + l.id);
    const lastOf = (l) => l.points[l.points.length - 1];
    made.svg.attr('width', W).attr('height', H).attr('viewBox', '0 0 ' + W + ' ' + H);
    made.svg.attr(
      'aria-label',
      'Line chart of Zillow typical home value by quarter. ' +
        lines.map((l) => nameOf(l) + ' went from ' + hm.fmt.usdK(l.points[0].v) + ' in ' + monthName(l.points[0].t) + ' to ' + hm.fmt.usdK(lastOf(l).v) + ' in ' + monthName(lastOf(l).t)).join('. ') +
        '.',
    );
    const fade = made.svg.append('defs').append('linearGradient').attr('id', made.wash).attr('x1', 0).attr('x2', 0).attr('y1', 0).attr('y2', 1);
    fade.append('stop').attr('offset', '0').attr('class', 'hm-wash-1');
    fade.append('stop').attr('offset', '1').attr('class', 'hm-wash-2');

    // Each line's latest value sits in a tag on the axis; two tags that would meet are nudged apart.
    const tags = lines.map((l) => ({ l, y: y(lastOf(l).v) })).sort((a, b) => a.y - b.y);
    if (tags.length === 2 && tags[1].y - tags[0].y < 24) {
      const mid = Math.max(m.top + 12, Math.min(H - m.bottom - 12, (tags[0].y + tags[1].y) / 2));
      tags[0].y = mid - 12;
      tags[1].y = mid + 12;
    }

    const ticks = y.ticks(5);
    const gap = ticks.length > 1 ? ticks[1] - ticks[0] : 1000;
    const money = (v) => (gap < 1000 ? '$' + d3.format('.1f')(v / 1000) + 'K' : hm.fmt.usdK(v));
    const grid = made.svg.append('g');
    grid
      .selectAll('line')
      .data(ticks)
      .join('line')
      .attr('class', 'hm-gridline')
      .attr('x1', m.left)
      .attr('x2', W - m.right)
      .attr('y1', (d) => y(d))
      .attr('y2', (d) => y(d));
    grid
      .selectAll('text')
      .data(ticks.filter((d) => tags.every((t) => Math.abs(t.y - y(d)) > 19)))
      .join('text')
      .attr('class', 'hm-tick-label')
      .attr('x', W - m.right + 11)
      .attr('y', (d) => y(d))
      .attr('dy', '0.32em')
      .text(money);
    const years = (x.domain()[1] - x.domain()[0]) / 31557600000;
    const [every, words] = years > 6 ? [d3.utcYear.every(W < 480 ? 3 : 2), yearName] : years > 2 ? [d3.utcYear.every(1), yearName] : [d3.utcMonth.every(W < 480 ? 6 : 3), shortMonth];
    made.svg
      .append('g')
      .selectAll('text')
      .data(x.ticks(every).filter((d) => x(d) > 32 && x(d) < W - m.right - 24))
      .join('text')
      .attr('class', 'hm-tick-label')
      .attr('x', (d) => x(d))
      .attr('y', H - 8)
      .attr('text-anchor', 'middle')
      .text((d) => words(d));

    const at = { x: (p) => x(p.t), y: (p) => y(p.v) };
    made.svg.append('path').attr('class', 'hm-area').attr('d', d3.area().x(at.x).y0(H - m.bottom).y1(at.y)(lines[0].points)).attr('fill', 'url(#' + made.wash + ')');
    // Context first, so the open ZIP's line sits on top.
    for (const l of lines.slice().reverse()) {
      made.svg
        .append('path')
        .attr('class', l.color === LINE ? 'hm-line' : 'hm-line hm-line-ctx')
        .attr('d', d3.line().x(at.x).y(at.y)(l.points))
        .style('stroke', l.color);
      made.svg.append('circle').attr('class', 'hm-end').attr('cx', at.x(lastOf(l))).attr('cy', at.y(lastOf(l))).attr('r', 4.5).style('fill', l.color);
    }
    for (const t of tags) {
      const g = made.svg.append('g').attr('class', 'hm-tag').attr('transform', 'translate(' + (W - m.right + 4) + ',' + t.y + ')');
      g.append('rect').attr('y', -11).attr('width', m.right - 4).attr('height', 22).attr('rx', 6).style('fill', t.l.color);
      g.append('text').attr('x', 7).attr('dy', '0.35em').text(hm.fmt.usdK(lastOf(t.l).v));
    }

    // Pointing anywhere reads every line at the nearest quarter.
    const across = made.svg.append('line').attr('class', 'hm-cross').attr('x1', m.left).attr('x2', W - m.right).style('display', 'none');
    const cross = made.svg.append('line').attr('class', 'hm-cross').attr('y1', m.top).attr('y2', H - m.bottom).style('display', 'none');
    const dots = made.svg.append('g');
    const dates = Array.from(new Set(points.map((p) => +p.t))).sort(d3.ascending);
    const leave = () => {
      cross.style('display', 'none');
      across.style('display', 'none');
      dots.selectAll('circle').remove();
      made.tip.property('hidden', true);
    };
    made.svg
      .append('rect')
      .attr('class', 'hm-hit')
      .attr('width', Math.max(0, W - m.right))
      .attr('height', H)
      .on('pointerdown pointermove', (event) => {
        const when = dates[d3.bisectCenter(dates, +x.invert(d3.pointer(event)[0]))];
        const shown = lines.map((l) => ({ l, p: l.points.find((q) => +q.t === when) })).filter((s) => s.p);
        cross.style('display', null).attr('x1', x(when)).attr('x2', x(when));
        across.style('display', null).attr('y1', y(shown[0].p.v)).attr('y2', y(shown[0].p.v));
        const tip = made.tip.node();
        tip.replaceChildren(tag('div', 'hm-tip-title', monthName(new Date(when))), ...shown.map((s) => tipLine(hm.fmt.usdK(s.p.v), nameOf(s.l), s.l.color)));
        dots
          .selectAll('circle')
          .data(shown)
          .join('circle')
          .attr('class', 'hm-end')
          .attr('r', 4.5)
          .attr('cx', (s) => x(s.p.t))
          .attr('cy', (s) => y(s.p.v))
          .style('fill', (s) => s.l.color);
        placeTip(tip, made.box.node(), event);
      })
      .on('pointerleave pointercancel', leave);
  },
});

/* ---------- rankings: rows of ten, each card showing the ZIP code's own outline ---------- */

hm.DRAWINGS.push('floor');
dash.draw('floor', (el) => {
  el.textContent = hm.fmt.int(hm.FLOOR);
});

// The ten ZIP codes at one end of a measure. Equal figures are ordered by ZIP code.
const topTen = (key, dir) =>
  hm
    .zipRows()
    .filter((r) => (hm.num(r.households) || 0) >= hm.FLOOR && hm.value(r, key) !== null)
    .sort((a, b) => dir * (hm.value(a, key) - hm.value(b, key)) || d3.ascending(a.zip, b.zip))
    .slice(0, 10);

const railState = (wrap) => {
  for (const rail of wrap.querySelectorAll('.hm-rail')) {
    for (const b of wrap.querySelectorAll('[data-slide]')) {
      const end = b.getAttribute('data-slide') === '1' ? rail.scrollLeft + rail.clientWidth >= rail.scrollWidth - 4 : rail.scrollLeft <= 4;
      b.setAttribute('aria-disabled', end ? 'true' : 'false');
    }
  }
};

hm.DRAWINGS.push('rail');
dash.draw('rail', {
  mount(el) {
    el.replaceChildren();
    return { key: null };
  },
  update(el, made) {
    const state = hm.status('zips', 'zip_shapes');
    el.classList.toggle('dash-skeleton', state === 'loading');
    const key = el.getAttribute('data-m');
    const rows = state === 'ok' ? topTen(key, Number(el.getAttribute('data-dir'))) : [];
    // The cards are rebuilt only when what they show changes, so a pick keeps the focus and the scroll position.
    const built = state + '|' + hm.shapesKey() + '|' + rows.map((r) => r.zip + r.city + hm.show(r, key)).join('|');
    if (made.key !== built) {
      made.key = built;
      const held = el.contains(document.activeElement) ? document.activeElement.getAttribute('data-key') : null;
      el.replaceChildren(
        ...(rows.length
          ? rows.map((r, i) => {
              const button = tag('button', 'hm-tile');
              button.type = 'button';
              button.setAttribute('data-key', r.zip);
              button.addEventListener('click', () => pick(r.zip, true, true));
              const rank = tag('span', 'hm-rank', String(i + 1));
              rank.setAttribute('aria-hidden', 'true');
              const poster = tag('span', 'hm-poster');
              const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
              svg.setAttribute('viewBox', '0 0 140 104');
              svg.setAttribute('aria-hidden', 'true');
              const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
              path.setAttribute('d', hm.shapeOf(r.zip, 140, 104));
              svg.appendChild(path);
              poster.append(svg, tag('span', 'hm-poster-zip', r.zip + (r.city ? ' \u00b7 ' + r.city : '')), hm.mark(tag('span', 'hm-poster-value', hm.show(r, key)), key, r.zip));
              button.append(rank, poster);
              const li = tag('li');
              li.appendChild(button);
              return li;
            })
          : [tag('li', 'hm-empty', state === 'error' ? 'This ranking could not load its figures.' : state === 'ok' ? 'No ZIP code has a figure here.' : '')]),
      );
      const again = held && Array.from(el.querySelectorAll('button')).find((b) => b.getAttribute('data-key') === held);
      if (again) again.focus({ preventScroll: true });
    }
    const picked = hm.selected();
    for (const b of el.querySelectorAll('button')) b.setAttribute('aria-pressed', b.getAttribute('data-key') === picked ? 'true' : 'false');
    setTimeout(() => {
      for (const wrap of document.querySelectorAll('.hm-root .hm-railwrap')) if (wrap.contains(el)) railState(wrap);
    }, 0);
  },
});

each('.hm-railwrap', (wrap) => {
  for (const rail of wrap.querySelectorAll('.hm-rail')) {
    rail.addEventListener('scroll', () => railState(wrap), { passive: true });
    for (const b of wrap.querySelectorAll('[data-slide]')) {
      b.addEventListener('click', () => rail.scrollBy({ left: Number(b.getAttribute('data-slide')) * rail.clientWidth * 0.8, behavior: calm() ? 'auto' : 'smooth' }));
    }
  }
});

/* ---------- links out, for the place that is open ---------- */

hm.DRAWINGS.push('links');
dash.draw('links', (el) => {
  const zip = hm.selected();
  const row = zip ? hm.row(zip) : null;
  const where = zip ? (row && row.city ? row.city : 'Houston') + ', TX ' + zip : 'Houston, Texas, United States';
  const items = [
    [zip ? 'Homes for sale in ' + zip + ' on Zillow' : 'Homes for sale in Houston on Zillow', zip ? 'https://www.zillow.com/homes/' + encodeURIComponent(zip) + '_rb/' : 'https://www.zillow.com/houston-tx/'],
    [zip ? 'Job listings near ' + zip + ' on LinkedIn' : 'Job listings in Houston on LinkedIn', 'https://www.linkedin.com/jobs/search/?location=' + encodeURIComponent(where)],
  ];
  el.replaceChildren(
    ...items.map(([text, href]) => {
      const a = tag('a', 'hm-out', text);
      a.href = href;
      a.rel = 'noopener noreferrer';
      return a;
    }),
  );
});

/* ---------- income against home value, one dot per ZIP ---------- */

hm.DRAWINGS.push('scatter');
dash.draw('scatter', {
  mount(el) {
    el.replaceChildren();
    const box = d3.select(el).append('div').attr('class', 'hm-chart-box');
    const svg = box.append('svg').attr('role', 'img').attr('class', 'hm-chart');
    const tip = box.append('div').attr('class', 'hm-tip').property('hidden', true);
    const msg = box.append('p').attr('class', 'hm-msg').property('hidden', true);
    return { box, svg, tip, msg };
  },
  update(el, made) {
    const state = hm.status('zips');
    el.classList.toggle('dash-skeleton', state === 'loading');
    const W = Math.floor(el.clientWidth);
    const pts = hm
      .zipRows()
      .map((r) => ({ zip: r.zip, city: r.city, x: hm.num(r.median_income), y: hm.num(r.zhvi), row: r }))
      .filter((p) => p.x !== null && p.y !== null);
    made.svg.selectAll('*').remove();
    made.tip.property('hidden', true);
    if (state !== 'ok' || !pts.length || W < 60) {
      made.svg.style('display', 'none');
      made.msg.property('hidden', state !== 'error' && state !== 'ok').text(state === 'error' ? 'This chart could not load its figures.' : state === 'ok' ? 'No ZIP has both an income and a home value.' : '');
      return;
    }
    made.msg.property('hidden', true);
    made.svg.style('display', null);

    const H = Math.round(Math.max(260, Math.min(520, W * 0.78)));
    const m = { top: 14, right: 18, bottom: 28, left: 52 };
    const x = d3.scaleLinear([0, d3.max(pts, (p) => p.x)], [m.left, W - m.right]).nice(5);
    const y = d3.scaleLinear([0, d3.max(pts, (p) => p.y)], [H - m.bottom, m.top]).nice(5);
    made.svg.attr('width', W).attr('height', H).attr('viewBox', '0 0 ' + W + ' ' + H);
    made.svg.attr('aria-label', 'Scatter chart of ' + pts.length + ' ZIP codes: median household income across, Zillow typical home value up.');

    const xt = x.ticks(W < 280 ? 2 : W < 420 ? 4 : 6);
    const yt = y.ticks(5);
    const g = made.svg.append('g');
    g.selectAll('line.h')
      .data(yt)
      .join('line')
      .attr('class', 'hm-gridline')
      .attr('x1', m.left)
      .attr('x2', W - m.right)
      .attr('y1', (d) => y(d))
      .attr('y2', (d) => y(d));
    g.selectAll('text.y')
      .data(yt)
      .join('text')
      .attr('class', 'hm-tick-label')
      .attr('x', m.left - 6)
      .attr('y', (d) => y(d))
      .attr('dy', '0.32em')
      .attr('text-anchor', 'end')
      .text((d) => hm.fmt.usdK(d));
    g.selectAll('text.x')
      .data(xt)
      .join('text')
      .attr('class', 'hm-tick-label')
      .attr('x', (d) => x(d))
      .attr('y', H - 8)
      .attr('text-anchor', 'middle')
      .text((d) => hm.fmt.usdK(d));
    g.append('line').attr('class', 'hm-axis').attr('x1', m.left).attr('x2', W - m.right).attr('y1', y(0)).attr('y2', y(0));

    const picked = hm.selected();
    const dots = made.svg
      .append('g')
      .selectAll('circle')
      .data(pts, (p) => p.zip)
      .join('circle')
      .attr('class', (p) => (p.zip === picked ? 'hm-dot hm-dot-picked' : 'hm-dot'))
      .attr('cx', (p) => x(p.x))
      .attr('cy', (p) => y(p.y))
      .attr('r', (p) => (p.zip === picked ? 6.5 : 4.5))
      .style('fill', LINE);
    dots.filter((p) => p.zip === picked).raise();
    const chosen = pts.find((p) => p.zip === picked);
    if (chosen) {
      const right = x(chosen.x) < W - m.right - 60;
      made.svg
        .append('text')
        .attr('class', 'hm-dot-label')
        .attr('x', x(chosen.x) + (right ? 10 : -10))
        .attr('y', y(chosen.y))
        .attr('dy', '0.32em')
        .attr('text-anchor', right ? 'start' : 'end')
        .text(chosen.zip);
    }

    // The nearest dot answers, so nobody has to land on nine pixels.
    const finder = d3.Delaunay.from(
      pts,
      (p) => x(p.x),
      (p) => y(p.y),
    );
    const ring = made.svg.append('circle').attr('class', 'hm-ring').attr('r', 8).style('display', 'none');
    const near = (event) => {
      const [px, py] = d3.pointer(event);
      const p = pts[finder.find(px, py)];
      return p && Math.hypot(x(p.x) - px, y(p.y) - py) < 36 ? p : null;
    };
    made.svg
      .append('rect')
      .attr('class', 'hm-hit')
      .attr('x', 0)
      .attr('y', 0)
      .attr('width', W)
      .attr('height', H)
      .on('pointermove', (event) => {
        const p = near(event);
        if (!p) {
          ring.style('display', 'none');
          made.tip.property('hidden', true);
          return;
        }
        ring.style('display', null).attr('cx', x(p.x)).attr('cy', y(p.y));
        if (event.pointerType === 'touch') return;
        const tip = made.tip.node();
        tip.replaceChildren(tag('div', 'hm-tip-title', 'ZIP ' + p.zip + (p.city ? ' \u00b7 ' + p.city : '')), tipLine(hm.show(p.row, 'median_income'), 'Median household income'), tipLine(hm.show(p.row, 'zhvi'), 'Typical home value'));
        placeTip(tip, made.box.node(), event);
      })
      .on('pointerleave', () => {
        ring.style('display', 'none');
        made.tip.property('hidden', true);
      })
      .on('click', (event) => {
        const p = near(event);
        if (p) pick(p.zip === hm.state.zip ? '' : p.zip, true, true);
      });
  },
});

/* ---------- the table of every ZIP ---------- */

const cellText = (row, field, fmt) => {
  const v = row[field];
  if (fmt === 'text') return v === null || v === undefined ? '' : String(v);
  const n = hm.num(v);
  if (n === null) return '\u2014';
  // The appraisal district's file gives rates to six decimals, and they are shown as given.
  let text = fmt === 'rate' ? n.toFixed(6) : hm.fmt[fmt](n);
  if (field === 'median_income' && hm.num(row.income_topcoded) === 1) text += '+';
  return text;
};
const columnsOf = (tbody) => {
  const table = tbody.closest('table');
  return table ? Array.from(table.querySelectorAll('thead th')).map((th) => ({ field: th.getAttribute('data-field'), fmt: th.getAttribute('data-fmt') || 'text' })) : [];
};
const note = (cols, text) => {
  const tr = tag('tr');
  const td = tag('td', 'hm-empty', text);
  td.colSpan = Math.max(1, cols.length);
  tr.appendChild(td);
  return tr;
};

// Which rows the search box keeps: every typed word must be in the ZIP code, the area or the largest job group.
let wanted = [];
const matches = (r) => {
  const text = [r.zip, r.city, r.top_occupation].join(' ').toLowerCase();
  return wanted.every((w) => text.includes(w));
};
each('#hm-find', (input) => {
  input.addEventListener('input', () => {
    wanted = input.value.toLowerCase().split(/\s+/).filter(Boolean);
    dash.draw('rows');
    dash.draw('found');
  });
});

hm.DRAWINGS.push('found');
dash.draw('found', (el) => {
  const all = hm.zipRows();
  const n = all.filter(matches).length;
  el.textContent = !all.length ? '\u2014' : n === all.length ? 'All ' + n + ' ZIP codes' : n + ' of ' + all.length + ' ZIP codes';
});

// The table's small line: this place's home value since 2016, each on its own scale.
const spark = (zip) => {
  const pts = history(zip);
  if (pts.length < 2) return dash0();
  const x = d3.scaleUtc(d3.extent(pts, (p) => p.t), [1, 75]);
  const y = d3.scaleLinear(d3.extent(pts, (p) => p.v), [21, 3]);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'hm-spark');
  svg.setAttribute('width', '76');
  svg.setAttribute('height', '24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', d3.line((p) => x(p.t), (p) => y(p.v))(pts));
  svg.appendChild(path);
  return svg;
};

hm.DRAWINGS.push('rows');
dash.draw('rows', (tbody) => {
  const cols = columnsOf(tbody);
  const state = hm.status('zips');
  tbody.classList.toggle('dash-skeleton', state === 'loading');
  const all = hm.rows('zips');
  if (state !== 'ok' || !all.length) {
    tbody.replaceChildren(note(cols, state === 'error' ? 'The table could not load its figures.' : ''));
    return;
  }
  const { key, dir } = hm.sort;
  const textual = key === 'zip' || key === 'city' || key === 'top_occupation';
  const sorted = hm
    .zipRows()
    .filter(matches)
    .sort((a, b) => {
      const va = textual ? String(a[key] || '') : hm.num(a[key]);
      const vb = textual ? String(b[key] || '') : hm.num(b[key]);
      // Rows without a figure go last whichever way the column is sorted.
      if (va === null || va === '') return vb === null || vb === '' ? d3.ascending(a.zip, b.zip) : 1;
      if (vb === null || vb === '') return -1;
      return dir * d3.ascending(va, vb) || d3.ascending(a.zip, b.zip);
    });
  const county = all.filter((r) => r.zip === hm.COUNTY);
  const picked = hm.selected();
  // Rebuilding the rows would drop keyboard focus: note which row holds it, to give it back.
  const held = tbody.contains(document.activeElement) ? document.activeElement.closest('tr') : null;
  const heldKey = held ? held.getAttribute('data-key') : null;
  tbody.replaceChildren(
    ...county.concat(sorted).map((r) => {
      const isCounty = r.zip === hm.COUNTY;
      const tr = tag('tr', isCounty ? 'hm-county-row' : r.zip === picked ? 'hm-picked-row' : '');
      tr.setAttribute('data-key', r.zip);
      for (const c of cols) {
        const td = tag('td', c.fmt === 'text' ? '' : 'hm-num');
        if (c.field === 'zip' && !isCounty) {
          const b = tag('button', 'hm-zipbtn', r.zip);
          b.type = 'button';
          b.setAttribute('aria-pressed', r.zip === picked ? 'true' : 'false');
          b.addEventListener('click', () => pick(r.zip === hm.state.zip ? '' : r.zip, true, true));
          td.appendChild(b);
        } else if (c.fmt === 'spark') {
          td.appendChild(spark(r.zip));
        } else {
          td.textContent = cellText(r, c.field, c.fmt);
          if (c.fmt === 'spct' && hm.num(r[c.field])) td.classList.add(hm.num(r[c.field]) > 0 ? 'hm-td-up' : 'hm-td-down');
        }
        tr.appendChild(td);
      }
      return tr;
    }),
  );
  if (!sorted.length) tbody.appendChild(note(cols, 'No ZIP code matches that search.'));
  if (heldKey !== null) {
    const again = Array.from(tbody.children).find((tr) => tr.getAttribute('data-key') === heldKey);
    const b = again && again.querySelector('button');
    if (b) b.focus({ preventScroll: true });
  }
});

each('button[data-sort]', (button) => {
  button.addEventListener('click', () => {
    const key = button.getAttribute('data-sort');
    const textual = key === 'zip' || key === 'city' || key === 'top_occupation';
    hm.sort = { key, dir: hm.sort.key === key ? -hm.sort.dir : textual ? 1 : -1 };
    each('th[data-field]', (th) => {
      // Only headers that can sort carry a sort state; the tax table's are left alone.
      if (!th.querySelector('button[data-sort]')) return;
      const mine = th.getAttribute('data-field') === hm.sort.key;
      th.setAttribute('aria-sort', mine ? (hm.sort.dir > 0 ? 'ascending' : 'descending') : 'none');
    });
    dash.draw('rows');
  });
});

/* ---------- who taxes these homes ---------- */

hm.DRAWINGS.push('taxrows');
dash.draw('taxrows', (tbody) => {
  const cols = columnsOf(tbody);
  const state = hm.status('tax_rates');
  tbody.classList.toggle('dash-skeleton', state === 'loading');
  const rows = hm.rows('tax_rates');
  if (state !== 'ok' || !rows.length) {
    tbody.replaceChildren(note(cols, state === 'error' ? 'The tax rate table did not load.' : ''));
    return;
  }
  tbody.replaceChildren(
    ...rows.map((r) => {
      const tr = tag('tr');
      tr.setAttribute('data-key', String(r.tax_district));
      for (const c of cols) tr.appendChild(tag('td', c.fmt === 'text' ? '' : 'hm-num', cellText(r, c.field, c.fmt)));
      return tr;
    }),
  );
});
