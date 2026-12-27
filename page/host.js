// Runs the page outside Claude: loads page/index.html and its data files, and gives its scripts the small
// "dash" object they are written against (data, calculations, drawings, and the choices kept in the address bar).
(async () => {
  const root = document.getElementById('dash-root');
  const say = (text) => {
    const p = document.createElement('p');
    p.className = 'host-msg';
    p.textContent = text;
    root.replaceChildren(p);
  };
  if (location.protocol === 'file:') {
    say('This page loads its data files, which a browser does not allow for a page opened straight from a folder. In the project folder run "python server.py" and open the address it prints.');
    return;
  }
  if (!window.d3) {
    say('The drawing library (D3) did not load from cdnjs.cloudflare.com. Check the connection and reload the page.');
    return;
  }

  const BASE = new URL('page/', document.baseURI);
  const SOURCES = ['census', 'occupations', 'occupation_pay', 'zillow', 'zillow_history', 'hcad', 'tax_rates', 'zip_shapes', 'basemap', 'places', 'releases'];
  const DEFAULTS = { metric: 'median_income', zip: '' };

  /* ---------- data and calculations ---------- */

  const store = { refresh: { status: 'ok', data: [] } };
  for (const id of SOURCES) store[id] = { status: 'loading', data: [] };
  const calcs = {};
  const calculated = (spec) => {
    const inputs = spec.inputs.map((id) => window.dash.data(id));
    const late = inputs.find((d) => d.status !== 'ok');
    if (late) return { status: late.status === 'loading' ? 'loading' : 'error', data: null };
    if (!spec.last || inputs.some((d, i) => d.data !== spec.last.from[i])) {
      const from = inputs.map((d) => d.data);
      spec.last = { from, result: { status: 'ok', data: spec.fn(...from) } };
    }
    return spec.last.result;
  };

  /* ---------- drawings ---------- */

  const drawings = {};
  const listeners = [];
  let mounted = false;
  let queued = false;
  const drawOne = (drawing, el) => {
    if (typeof drawing.spec === 'function') {
      drawing.spec(el);
      return;
    }
    if (!drawing.made.has(el)) drawing.made.set(el, drawing.spec.mount(el));
    drawing.spec.update(el, drawing.made.get(el));
  };
  const drawAll = (name) => {
    for (const el of root.querySelectorAll('[data-draw="' + name + '"]')) {
      try {
        drawOne(drawings[name], el);
      } catch (e) {
        console.error('Drawing "' + name + '" failed', e);
      }
    }
  };
  const refresh = () => {
    queued = false;
    for (const listener of listeners) listener();
    for (const name of Object.keys(drawings)) drawAll(name);
  };
  const schedule = () => {
    if (!mounted || queued) return;
    queued = true;
    setTimeout(refresh, 0);
  };

  /* ---------- the choices in the address bar ---------- */

  const params = () => {
    const q = new URLSearchParams(location.search);
    return Object.fromEntries(Object.keys(DEFAULTS).map((k) => [k, q.has(k) ? q.get(k) : DEFAULTS[k]]));
  };

  window.dash = {
    data: (id) => (calcs[id] ? calculated(calcs[id]) : store[id] || { status: 'missing', data: [] }),
    onData: (listener) => listeners.push(listener),
    calc: (id, spec) => {
      calcs[id] = Object.assign({}, spec);
    },
    draw: (name, spec) => {
      if (spec) drawings[name] = { spec, made: new WeakMap() };
      else if (drawings[name] && mounted) drawAll(name);
    },
    params,
    setParams: (patch) => {
      const url = new URL(location.href);
      for (const [k, v] of Object.entries(Object.assign(params(), patch))) {
        if (v === DEFAULTS[k]) url.searchParams.delete(k);
        else url.searchParams.set(k, v);
      }
      history.replaceState(null, '', url);
      schedule();
    },
  };

  /* ---------- files ---------- */

  const get = async (path) => {
    const answer = await fetch(new URL(path, BASE), { cache: 'no-cache' });
    if (!answer.ok) throw new Error(path + ' answered ' + answer.status);
    return answer;
  };
  const loadData = () =>
    Promise.all(
      SOURCES.map(async (id) => {
        try {
          store[id] = { status: 'ok', data: (await (await get('assets/' + id + '.json')).json()).rows };
        } catch (e) {
          console.error(e);
          // After an update, a file that fails to load again leaves the earlier figures up.
          if (store[id].status !== 'ok') store[id] = { status: 'error', data: [] };
        }
        schedule();
      }),
    );

  /* ---------- the Update button, when server.py is behind the page ---------- */

  if (['localhost', '127.0.0.1'].includes(location.hostname)) {
    const API = new URL('../api/', BASE);
    const HEADERS = { 'X-Houston-Glance': '1' };
    const take = (record) => {
      const before = store.refresh.data[0];
      // While a run lasts the answer is the same every time. Redrawing for it would close tooltips and drop the focus.
      if (JSON.stringify(record) !== JSON.stringify(before || {})) {
        store.refresh = { status: 'ok', data: record.state ? [record] : [] };
        schedule();
      }
      if (record.state === 'running') setTimeout(ask, 2000);
      else if (before && before.state === 'running') loadData();
    };
    const ask = async () => {
      try {
        const answer = await fetch(new URL('status', API), { headers: HEADERS, cache: 'no-store' });
        if (!answer.ok) return false;
        take(await answer.json());
        return true;
      } catch (e) {
        // The server may be busy or restarting: a run being watched is asked about again.
        if (store.refresh.data[0] && store.refresh.data[0].state === 'running') setTimeout(ask, 5000);
        return false;
      }
    };
    window.hmUpdater = {
      ready: ask(),
      start: async () => {
        const answer = await fetch(new URL('update', API), { method: 'POST', headers: HEADERS });
        if (!answer.ok) throw { code: 'local_' + answer.status };
        take(await answer.json());
      },
    };
  }

  /* ---------- the page itself: its markup first, then its scripts in order ---------- */

  const data = loadData();
  try {
    const markup = document.createElement('template');
    markup.innerHTML = await (await get('index.html')).text();
    const scripts = Array.from(markup.content.querySelectorAll('script'));
    for (const script of scripts) script.remove();
    root.replaceChildren(markup.content);
    for (const script of scripts) await import(new URL(script.getAttribute('src'), BASE).href);
  } catch (e) {
    console.error(e);
    say('Part of the page did not load. Reload it to try again.');
    return;
  }
  mounted = true;
  refresh();
  await data;
  // Drawings are sized from their boxes, so a new width draws them again.
  let width = root.clientWidth;
  new ResizeObserver(() => {
    if (root.clientWidth === width) return;
    width = root.clientWidth;
    schedule();
  }).observe(root);
  // An address that names a section is followed once that section exists.
  const target = location.hash && document.getElementById(location.hash.slice(1));
  if (target) target.scrollIntoView();
})();
