// The map: ZIP areas colored by the chosen measure, over highways, water and place names drawn from the page's own files.
const hm = window.hm;

/* ---------- geometry ---------- */

// A shape is text: parts split by "|", rings by "/", then whole numbers. The first pair is
// longitude and latitude times 10,000; every later pair is the step from the point before.
const decode = (text) =>
  String(text || '')
    .split('|')
    .filter(Boolean)
    .map((part) =>
      part.split('/').map((ring) => {
        const a = ring.trim().split(/\s+/).map(Number);
        const points = [];
        let x = 0;
        let y = 0;
        for (let i = 0; i + 1 < a.length; i += 2) {
          x += a[i];
          y += a[i + 1];
          points.push([x / 1e4, y / 1e4]);
        }
        return points;
      }),
    );

// A fingerprint of the columns the map reads: it changes when any row does, and only then.
const keyOf = (rows, cols) => {
  let h = rows.length;
  for (const r of rows) {
    for (const c of cols) {
      const s = String(r[c] === null || r[c] === undefined ? '' : r[c]);
      for (let i = 0; i < s.length; i++) h = (Math.imul(h, 31) + s.charCodeAt(i)) | 0;
      h = (Math.imul(h, 31) + 124) | 0;
    }
  }
  return rows.length + ':' + h;
};

let geo = { key: null, zips: [], bounds: null };
const readGeo = () => {
  const rows = hm.rows('zip_shapes');
  const key = keyOf(rows, ['zip', 'lon', 'lat', 'shape']);
  if (key === geo.key) return geo;
  const zips = rows.map((r) => ({ zip: String(r.zip), lon: hm.num(r.lon), lat: hm.num(r.lat), parts: decode(r.shape) })).filter((z) => z.parts.length);
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const z of zips) {
    for (const part of z.parts) {
      for (const p of part[0]) {
        if (p[0] < x0) x0 = p[0];
        if (p[0] > x1) x1 = p[0];
        if (p[1] < y0) y0 = p[1];
        if (p[1] > y1) y1 = p[1];
      }
    }
  }
  geo = { key, zips, bounds: zips.length ? [x0, y0, x1, y1] : null };
  return geo;
};

let base = { key: null, items: [] };
const readBase = () => {
  const rows = hm.rows('basemap');
  const key = keyOf(rows, ['kind', 'name', 'shape']);
  if (key === base.key) return base;
  base = { key, items: rows.map((r) => ({ kind: String(r.kind), name: String(r.name || ''), parts: decode(r.shape) })).filter((b) => b.parts.length) };
  return base;
};

const ringPath = (ring, project, close) => {
  let d = '';
  for (let i = 0; i < ring.length; i++) {
    const p = project(ring[i]);
    d += (i ? 'L' : 'M') + p[0].toFixed(2) + ' ' + p[1].toFixed(2);
  }
  return close && d ? d + 'Z' : d;
};
const shapePath = (parts, project, close) => parts.map((part) => part.map((ring) => ringPath(ring, project, close)).join('')).join('');

const boxOf = (parts, project) => {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const part of parts) {
    for (const point of part[0]) {
      const p = project(point);
      if (p[0] < x0) x0 = p[0];
      if (p[0] > x1) x1 = p[0];
      if (p[1] < y0) y0 = p[1];
      if (p[1] > y1) y1 = p[1];
    }
  }
  return [x0, y0, x1, y1];
};

// One ZIP's outline as a path that fills a w by h box, for the cards in the rankings.
hm.shapesKey = () => readGeo().key;
hm.shapeOf = (zip, w, h) => {
  const z = readGeo().zips.find((g) => g.zip === zip);
  if (!z) return '';
  const flat = boxOf(z.parts, (p) => p);
  const squeeze = Math.cos((((flat[1] + flat[3]) / 2) * Math.PI) / 180);
  const s = Math.min(w / ((flat[2] - flat[0]) * squeeze), h / (flat[3] - flat[1]));
  const dx = (w - (flat[2] - flat[0]) * squeeze * s) / 2;
  const dy = (h - (flat[3] - flat[1]) * s) / 2;
  return shapePath(z.parts, (p) => [dx + (p[0] - flat[0]) * squeeze * s, dy + (flat[3] - p[1]) * s], true);
};

/* ---------- labels: place names, highway names and, zoomed in, ZIP codes ---------- */

const hits = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];

const placeLabels = (made) => {
  if (!made.proj) return;
  const t = made.t;
  const W = made.W;
  const H = made.H;
  // The zoom buttons lie over the map, so no label goes under them.
  const zoom = made.svg.node().closest('.hm-map').parentElement.querySelector('.hm-zoom');
  const taken = zoom ? [[zoom.offsetLeft, zoom.offsetTop, zoom.offsetLeft + zoom.offsetWidth, zoom.offsetTop + zoom.offsetHeight]] : [];
  const out = [];
  const tryPut = (id, text, point, cls, size, weight) => {
    const p = t.apply(made.proj(point));
    const w = text.length * size * (weight ? 0.62 : 0.57) + 6;
    const box = [p[0] - w / 2, p[1] - size * 0.75, p[0] + w / 2, p[1] + size * 0.55];
    if (box[0] < 2 || box[2] > W - 2 || box[1] < 2 || box[3] > H - 2) return false;
    for (const other of taken) if (hits(box, other)) return false;
    taken.push(box);
    out.push({ id, text, x: p[0], y: p[1], cls });
    return true;
  };

  const places = hm
    .rows('places')
    .map((r) => ({ name: String(r.name), lat: hm.num(r.lat), lon: hm.num(r.lon), pop: hm.num(r.population) || 0 }))
    .filter((r) => r.lat !== null && r.lon !== null)
    .sort((a, b) => b.pop - a.pop);
  const howMany = t.k < 1.5 ? 12 : t.k < 3 ? 24 : places.length;
  places.slice(0, howMany).forEach((pl, i) => {
    tryPut('p:' + pl.name, pl.name, [pl.lon, pl.lat], i === 0 ? 'hm-lab-city hm-lab-main' : 'hm-lab-city', i === 0 ? 15 : 12, i === 0);
  });

  for (const b of made.roads || []) {
    // A highway is named once, at the first spot along it that is free.
    for (const point of b.anchors) {
      if (tryPut('r:' + b.name, b.name, point, 'hm-lab-road', 11, false)) break;
    }
  }

  if (t.k >= 2.6) {
    for (const z of geo.zips) {
      if (z.lon !== null && z.lat !== null) tryPut('z:' + z.zip, z.zip, [z.lon, z.lat], 'hm-lab-zip', 11, false);
    }
  }

  made.labels
    .selectAll('text')
    .data(out, (d) => d.id)
    .join('text')
    .attr('class', (d) => d.cls)
    .attr('x', (d) => d.x)
    .attr('y', (d) => d.y)
    .attr('text-anchor', 'middle')
    .text((d) => d.text);
};

/* ---------- tooltip ---------- */

const hideTip = (made) => {
  made.tip.property('hidden', true);
  made.layers.hover.selectAll('path').remove();
};

const TIP_EXTRA = ['median_income', 'zhvi', 'median_tax_bill_est'];

const showTip = (made, event, d) => {
  if (event.pointerType === 'touch') return;
  const row = hm.row(d.zip);
  const key = hm.state.metric;
  const tip = made.tip.node();
  tip.replaceChildren();
  const add = (cls, text) => {
    const node = document.createElement('div');
    node.className = cls;
    node.textContent = text;
    tip.appendChild(node);
    return node;
  };
  add('hm-tip-title', 'ZIP ' + d.zip + (row && row.city ? ' \u00b7 ' + row.city : ''));
  add('hm-tip-value', hm.show(row, key));
  add('hm-tip-label', hm.METRICS[key].label);
  const more = TIP_EXTRA.filter((k) => k !== key);
  if (row) {
    const list = add('hm-tip-list', '');
    for (const k of more) {
      const line = document.createElement('div');
      const v = document.createElement('b');
      v.textContent = hm.show(row, k);
      const l = document.createElement('span');
      l.textContent = hm.METRICS[k].label;
      line.append(v, l);
      list.appendChild(line);
    }
  }
  tip.hidden = false;
  const frame = made.box.node().getBoundingClientRect();
  const w = tip.offsetWidth;
  const h = tip.offsetHeight;
  let x = event.clientX - frame.left + 14;
  let y = event.clientY - frame.top + 14;
  if (x + w > frame.width - 4) x = event.clientX - frame.left - w - 14;
  // Go above the pointer only when there is room there; otherwise stay below it, even past the map's lower edge.
  if (y + h > frame.height - 4 && event.clientY - frame.top - h - 14 >= 4) y = event.clientY - frame.top - h - 14;
  tip.style.left = Math.max(4, Math.min(x, frame.width - w - 4)) + 'px';
  tip.style.top = Math.max(4, y) + 'px';
  made.layers.hover
    .selectAll('path')
    .data([d], (z) => z.zip)
    .join('path')
    .attr('class', 'hm-hover')
    .attr('d', d.path);
};

/* ---------- the drawing ---------- */

const calm = () => !(window.matchMedia && window.matchMedia('(prefers-reduced-motion: no-preference)').matches);
let mounts = 0;

hm.DRAWINGS.push('map');
dash.draw('map', {
  mount(el) {
    const hatchId = 'hm-hatch-' + ++mounts;
    el.replaceChildren();
    const box = d3.select(el).append('div').attr('class', 'hm-map-box');
    const svg = box.append('svg').attr('class', 'hm-svg').attr('role', 'img');
    const pattern = svg.append('defs').append('pattern').attr('id', hatchId).attr('width', 6).attr('height', 6).attr('patternUnits', 'userSpaceOnUse').attr('patternTransform', 'rotate(45)');
    pattern.append('rect').attr('width', 6).attr('height', 6).attr('class', 'hm-hatch-bg');
    pattern.append('line').attr('x1', 0).attr('y1', 0).attr('x2', 0).attr('y2', 6).attr('class', 'hm-hatch-line');
    const view = svg.append('g');
    const layers = {};
    for (const name of ['zips', 'water', 'city', 'county', 'roadcase', 'roads', 'hover', 'picked']) layers[name] = view.append('g').attr('class', 'hm-l-' + name);
    const labels = svg.append('g').attr('class', 'hm-labels');
    const tip = box.append('div').attr('class', 'hm-tip').property('hidden', true);
    const msg = box.append('p').attr('class', 'hm-msg').property('hidden', true);
    const made = { box, svg, view, layers, labels, tip, msg, hatch: 'url(#' + hatchId + ')', t: d3.zoomIdentity, proj: null, built: null, W: 0, H: 0, roads: [] };

    made.zoom = d3
      .zoom()
      .scaleExtent([1, 16])
      // d3 multiplies Ctrl + wheel by 10 for a trackpad pinch; one notch of a mouse wheel would then jump 4x. Cap each step.
      .wheelDelta((event) => Math.max(-0.4, Math.min(0.4, -event.deltaY * (event.deltaMode === 1 ? 0.05 : event.deltaMode ? 1 : 0.002) * (event.ctrlKey ? 10 : 1))))
      // The page scrolls with the wheel and one finger; the map takes Ctrl + wheel, a pinch, a drag and its buttons.
      .filter((event) => {
        if (event.type === 'wheel') return event.ctrlKey || event.metaKey;
        if (event.type.startsWith('touch')) return event.touches.length > 1;
        return !event.button;
      })
      .on('zoom', (event) => {
        made.t = event.transform;
        view.attr('transform', event.transform);
        // The hatch tile is drawn inside the zoomed group: shrink it back so it stays fine on screen.
        pattern.attr('patternTransform', 'rotate(45) scale(' + 1 / event.transform.k + ')');
        placeLabels(made);
        hideTip(made);
      });
    svg.call(made.zoom);
    // At either zoom limit d3 lets the event through, and the browser would zoom the whole page instead.
    svg.on(
      'wheel.hmkeep',
      (event) => {
        if (event.ctrlKey || event.metaKey) event.preventDefault();
      },
      { passive: false },
    );

    made.go = (transform) => {
      if (calm()) {
        svg.call(made.zoom.transform, transform);
        return;
      }
      // Remember where the move is heading, so a rebuild in mid-move carries the goal and not the half-way view.
      const move = (made.move = (made.move || 0) + 1);
      made.goal = transform;
      svg
        .transition()
        .duration(350)
        .call(made.zoom.transform, transform)
        // "cancel" is a move stopped before its first frame. A later move keeps its own goal.
        .on('end interrupt cancel', () => {
          if (made.move === move) made.goal = null;
        });
    };
    hm.mapApi = {
      zoom(how) {
        if (!made.proj) return;
        if (how === 'reset') made.go(d3.zoomIdentity);
        else if (calm()) svg.call(made.zoom.scaleBy, how === 'in' ? 1.6 : 1 / 1.6);
        else svg.transition().duration(250).call(made.zoom.scaleBy, how === 'in' ? 1.6 : 1 / 1.6);
      },
      // Bring one ZIP into view, with room around it.
      focus(zip, instant) {
        if (!made.proj) return;
        const z = geo.zips.find((g) => g.zip === zip);
        if (!z) return instant ? svg.call(made.zoom.transform, d3.zoomIdentity) : made.go(d3.zoomIdentity);
        const b = boxOf(z.parts, made.proj);
        const k = Math.max(1, Math.min(16, 0.45 / Math.max((b[2] - b[0]) / made.W, (b[3] - b[1]) / made.H)));
        const target = d3.zoomIdentity
          .translate(made.W / 2, made.H / 2)
          .scale(k)
          .translate(-(b[0] + b[2]) / 2, -(b[1] + b[3]) / 2);
        // zoom.transform skips the pan limits, so apply them here: a ZIP at the county's edge stays inside them.
        const to = made.zoom.constrain()(target, [[0, 0], [made.W, made.H]], made.zoom.translateExtent());
        if (instant) svg.call(made.zoom.transform, to);
        else made.go(to);
      },
    };
    return made;
  },

  update(el, made) {
    const state = hm.status('zip_shapes', 'zips');
    el.classList.toggle('dash-skeleton', state === 'loading');
    const g = readGeo();
    const b = readBase();
    const width = Math.floor(el.clientWidth);
    if (state !== 'ok' || !g.bounds || width < 40) {
      made.svg.style('display', 'none');
      hideTip(made);
      made.msg
        .property('hidden', state === 'loading' || width < 40)
        .text(state === 'error' || (state === 'ok' && !g.bounds) ? 'The map could not load because one of its sources did not arrive.' : state === 'loading' ? '' : 'The map is waiting for its data.');
      return;
    }
    made.msg.property('hidden', true);
    made.svg.style('display', null);

    // Size from the box: the county keeps its true proportions at Houston's latitude.
    const bounds = g.bounds;
    const squeeze = Math.cos((((bounds[1] + bounds[3]) / 2) * Math.PI) / 180);
    const spanX = (bounds[2] - bounds[0]) * squeeze;
    const spanY = bounds[3] - bounds[1];
    const W = Math.max(240, width);
    const H = Math.round(Math.max(240, Math.min(700, (W * spanY) / spanX)));
    const built = W + 'x' + H + '|' + g.key + '|' + b.key;

    if (made.built !== built) {
      const pad = W < 520 ? 10 : 26; // clear of the fade at the edges
      const s = Math.min((W - 2 * pad) / spanX, (H - 2 * pad) / spanY);
      const ox = (W - spanX * s) / 2;
      const oy = (H - spanY * s) / 2;
      // Where the reader was looking, in the old fit, so a new width or a late file keeps their view.
      const was = made.goal || made.t;
      made.goal = null;
      const from = made.fit && made.fit.key === g.key && was.k > 1 ? { c: was.invert([made.W / 2, made.H / 2]), k: was.k, fit: made.fit } : null;
      made.fit = { s, ox, oy, key: g.key };
      made.proj = (p) => [ox + (p[0] - bounds[0]) * squeeze * s, oy + (bounds[3] - p[1]) * s];
      made.W = W;
      made.H = H;
      made.built = built;
      made.svg.attr('width', W).attr('height', H).attr('viewBox', '0 0 ' + W + ' ' + H);
      // Room past the edges, so a ZIP at the county's rim can still be brought to the middle.
      made.zoom.extent([[0, 0], [W, H]]).translateExtent([[-0.12 * W, -0.12 * H], [1.12 * W, 1.12 * H]]);
      let viewNow = d3.zoomIdentity;
      if (from) {
        const cx = ox + ((from.c[0] - from.fit.ox) * s) / from.fit.s;
        const cy = oy + ((from.c[1] - from.fit.oy) * s) / from.fit.s;
        viewNow = made.zoom.constrain()(d3.zoomIdentity.translate(W / 2, H / 2).scale(from.k).translate(-cx, -cy), [[0, 0], [W, H]], made.zoom.translateExtent());
      }
      made.svg.call(made.zoom.transform, viewNow);

      for (const z of g.zips) z.path = shapePath(z.parts, made.proj, true);
      const of = (kind) => b.items.filter((i) => i.kind === kind);
      const draw = (layer, items, cls, close) =>
        made.layers[layer]
          .selectAll('path')
          .data(items, (d) => d.kind + ':' + d.name)
          .join('path')
          .attr('class', cls)
          .attr('d', (d) => shapePath(d.parts, made.proj, close));
      draw('water', of('water'), 'hm-water', true);
      draw('city', of('city'), 'hm-city', true);
      draw('county', of('county'), 'hm-county', true);
      draw('roadcase', of('road'), 'hm-road-case', false);
      draw('roads', of('road'), 'hm-road', false);
      made.roads = of('road').map((r) => {
        // Candidate spots for the name: a third, a half and two thirds of the way along the longest stretch.
        const longest = r.parts.map((p) => p[0]).sort((p, q) => q.length - p.length)[0] || [];
        const at = (f) => longest[Math.min(longest.length - 1, Math.floor(longest.length * f))];
        return { name: r.name, anchors: longest.length ? [at(0.5), at(0.3), at(0.7), at(0.15), at(0.85)] : [] };
      });

      made.layers.zips
        .selectAll('path')
        .data(g.zips, (d) => d.zip)
        .join((enter) =>
          enter
            .append('path')
            .attr('class', 'hm-zip')
            .on('pointermove', (event, d) => showTip(made, event, d))
            .on('pointerleave', () => hideTip(made))
            .on('click', (event, d) => hm.set({ zip: hm.state.zip === d.zip ? '' : d.zip })),
        )
        .attr('d', (d) => d.path);
    }

    // Color by the chosen measure.
    const key = hm.state.metric;
    const scale = hm.scale(key);
    const rows = hm.zipIndex();
    made.layers.zips.selectAll('path').style('fill', (d) => {
      const c = scale.classOf(hm.value(rows.get(d.zip), key));
      return c < 0 ? made.hatch : scale.colors[c];
    });

    const picked = hm.selected();
    const pickedShape = g.zips.filter((z) => z.zip === picked);
    made.layers.picked
      .selectAll('path')
      .data(pickedShape.flatMap((z) => [{ z, cls: 'hm-picked-ring' }, { z, cls: 'hm-picked' }]), (d) => d.cls)
      .join('path')
      .attr('class', (d) => d.cls)
      .attr('d', (d) => d.z.path);

    made.svg.attr('aria-label', 'Map of Harris County ZIP codes colored by ' + hm.METRICS[key].label.toLowerCase() + (picked ? '. ZIP ' + picked + ' is outlined.' : '.'));
    placeLabels(made);
    // A ZIP that arrived with the link is brought into view once, when the map first has its figures.
    if (!made.opened) {
      made.opened = true;
      hm.refocus = false;
      if (picked && hm.mapApi) hm.mapApi.focus(picked, true);
    } else if (hm.refocus) {
      // The ZIP was changed outside the page: show it, or the whole county when none is open.
      hm.refocus = false;
      if (hm.mapApi) hm.mapApi.focus(picked, true);
    }
  },

  unmount() {
    hm.mapApi = null;
  },
});

/* ---------- legend ---------- */

hm.DRAWINGS.push('legend');
dash.draw('legend', (el) => {
  const state = hm.status('zips');
  el.classList.toggle('dash-skeleton', state === 'loading');
  const key = hm.state.metric;
  const scale = hm.scale(key);
  if (state !== 'ok' || scale.empty) {
    el.replaceChildren(document.createTextNode('\u2014'));
    return;
  }
  const item = (style, text, cls) => {
    const wrap = document.createElement('span');
    wrap.className = 'hm-key';
    const swatch = document.createElement('i');
    swatch.className = 'hm-swatch' + (cls ? ' ' + cls : '');
    if (style) swatch.style.background = style;
    const label = document.createElement('span');
    label.textContent = text;
    wrap.append(swatch, label);
    return wrap;
  };
  const nodes = scale.colors.map((c, i) => item(c, scale.labels[i]));
  const missing = hm.zipRows().some((r) => hm.value(r, key) === null) || hm.zipRows().length < readGeo().zips.length;
  if (missing) nodes.push(item('', 'No data', 'hm-swatch-none'));
  el.replaceChildren(...nodes);
});

/* ---------- the measure's name and where it comes from, above the map ---------- */

// The line under the map's title is stored in the page, one sentence per kind of source; this names the one that applies.
const FROM_OWN = ['zori', 'value_to_income', 'tax_pct_of_income', 'median_tax_bill_est', 'effective_tax_rate_pct'];
hm.fromKey = (key) => (FROM_OWN.includes(key) ? key : hm.METRICS[key].src === 'zips' ? 'census' : hm.METRICS[key].src);

hm.DRAWINGS.push('metricname');
dash.draw('metricname', (el) => {
  el.textContent = hm.METRICS[hm.state.metric].label;
});

/* ---------- controls that sit beside the map ---------- */

for (const button of document.querySelectorAll('.hm-root [data-zoom]')) {
  button.addEventListener('click', () => {
    if (hm.mapApi) hm.mapApi.zoom(button.getAttribute('data-zoom'));
  });
}
