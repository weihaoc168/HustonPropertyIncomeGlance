// The "Update data" button. A page cannot download from Zillow, the Census or the appraisal district itself,
// so a press asks something that can: on Claude, the owner's own update task; run from a copy of this project,
// the small server that serves the page. Nothing here runs without a press, and the answer comes back through
// the "refresh" record.
const hm = window.hm;

// The update task's id. Empty: no task is set up, and on Claude the button stays hidden.
const TASK = '';
const CONNECTOR = 'Claude Code Remote';
const LOCAL = window.hmUpdater || null; // set by host.js when server.py is behind the page
const STARTING_MS = 15 * 60 * 1000; // how long a press waits for a run to report before the button comes back
const RUNNING_MS = 60 * 60 * 1000; // a run that has not reported for this long has stopped
const KEEP = 'houston-glance-press';

const each = (selector, fn) => {
  for (const node of document.querySelectorAll('.hm-root ' + selector)) fn(node);
};
const when = d3.timeFormat('%B %-d, %Y at %-I:%M %p');
const time = (text) => {
  const t = text ? new Date(String(text)).getTime() : NaN;
  return Number.isNaN(t) ? null : t;
};

let canCall = false; // a press can work in this view
let pressed = null; // {at, was, state} after a press: when, the run on record then, and 'starting' or 'started'
let error = ''; // why the last press did not start anything
let seen = null; // {id, at, live}: the run on record, when this page first saw it, and whether it began while the page was open
let timer = 0;

// A press outlives a reload. Where the browser keeps nothing, it is simply forgotten.
const keep = () => {
  try {
    if (pressed) sessionStorage.setItem(KEEP, JSON.stringify(pressed));
    else sessionStorage.removeItem(KEEP);
  } catch (e) {
    /* no storage here */
  }
};
try {
  const kept = JSON.parse(sessionStorage.getItem(KEEP) || 'null');
  if (kept && typeof kept.at === 'number' && typeof kept.was === 'string') pressed = { at: kept.at, was: kept.was, state: 'started' };
} catch (e) {
  /* no storage here */
}

const record = () => hm.rows('refresh')[0] || null;
const idOf = (r) => (r ? String(r.started_at || '') : '');

const stateNow = () => {
  const r = record();
  const now = Date.now();
  if (hm.status('refresh') === 'ok' && (!seen || seen.id !== idOf(r))) {
    seen = { id: idOf(r), at: now, live: !!seen };
    // A run that began after the press answers it, whatever either computer's clock says.
    if (pressed && pressed.was !== seen.id) pressed = null;
    if (seen.live) error = '';
    keep();
  }
  if (pressed) return now - pressed.at < STARTING_MS ? pressed.state : 'silent';
  if (!r) return 'never';
  if (r.state === 'running') {
    const since = seen && seen.live ? seen.at : time(r.started_at);
    return since !== null && now - since < RUNNING_MS ? 'running' : 'failed';
  }
  if (r.state !== 'finished') return 'failed';
  if (r.outcome === 'failed') return 'none';
  if (r.outcome === 'current' && r.waiting) return 'waiting';
  return ['new', 'current', 'partial', 'mixed'].includes(r.outcome) ? r.outcome : 'failed';
};
const isBusy = (state) => state === 'starting' || state === 'started' || state === 'running';

// Which stored sentence shows, and whether the button can be pressed.
const show = () => {
  if (!TASK && !LOCAL) return;
  const state = stateNow();
  const busy = isBusy(state);
  each('[data-update]', (b) => {
    // Until the last run is known, a press could not be told from the answer to it.
    b.hidden = !canCall || (!seen && hm.status('refresh') === 'loading');
    // A disabled button would drop the keyboard focus, so a busy one stays reachable and ignores the press.
    b.setAttribute('aria-disabled', busy ? 'true' : 'false');
    b.classList.toggle('hm-busy', busy);
  });
  each('[data-can-update]', (n) => {
    n.hidden = !canCall;
  });
  each('[data-hosted]', (n) => {
    n.hidden = !!LOCAL;
  });
  each('[data-local]', (n) => {
    n.hidden = !LOCAL;
  });
  // Without the button, a reader only needs to know how the last update went.
  each('.hm-update-state', (box) => {
    box.hidden = !canCall && (state === 'never' || state === 'silent');
  });
  each('[data-update-state]', (p) => {
    p.hidden = !!error || p.getAttribute('data-update-state') !== state;
  });
  each('[data-update-error]', (p) => {
    p.hidden = p.getAttribute('data-update-error') !== error;
  });
  // Come back when a wait runs out, since nothing else would redraw the page then.
  clearTimeout(timer);
  if (busy) timer = setTimeout(show, 60000);
};

dash.onData(show);

// The changing words of those sentences: a time, a year, or the names of sources.
hm.DRAWINGS.push('updated');
dash.draw('updated', (el) => {
  const r = record();
  const field = el.getAttribute('data-field');
  const v = r ? r[field] : null;
  if (field.endsWith('_at')) el.textContent = time(v) === null ? '\u2014' : when(new Date(time(v)));
  else el.textContent = v ? String(v) : '\u2014';
});

const reason = (e) => {
  const code = e && e.code;
  if (code === 'tool_error') return 'owner';
  if (['server_not_connected', 'needs_reauth', 'selection_required', 'server_not_found'].includes(code)) return 'connect';
  if (['not_in_manifest', 'blocked_by_policy', 'approval_required', 'not_granted', 'consent_required', 'cancelled', 'capability_disabled', 'capability_removed'].includes(code)) return 'refused';
  // The run may have started even though no answer came back: never press again by itself.
  if (code === 'server_unavailable' || code === 'upstream_error' || code === undefined) return 'unclear';
  return 'other';
};

const startTask = async () => {
  const mcp = await claude.use('mcp');
  if (!mcp) throw { code: 'not_granted' };
  await mcp.callTool(CONNECTOR, 'fire_trigger', { trigger_id: TASK });
};

const start = async () => {
  if (!canCall || isBusy(stateNow())) return;
  error = '';
  const mine = (pressed = { at: Date.now(), was: idOf(record()), state: 'starting' });
  keep();
  show();
  try {
    await (LOCAL ? LOCAL.start() : startTask());
    mine.state = 'started';
  } catch (e) {
    // If the run has already reported, it did start, and there is nothing to say.
    if (pressed === mine) {
      pressed = null;
      error = reason(e);
    }
  }
  keep();
  show();
};

each('[data-update]', (b) => b.addEventListener('click', start));

// Asking whether a press could work here starts nothing and asks nobody anything.
(async () => {
  try {
    if (LOCAL) {
      canCall = await LOCAL.ready;
    } else if (TASK && window.claude && claude.use) {
      const mcp = await claude.use('mcp');
      const { servers } = mcp ? await mcp.listTools() : { servers: [] };
      canCall = servers.some((s) => s.server === CONNECTOR && s.tools.some((t) => t.name === 'fire_trigger'));
    }
  } catch (e) {
    canCall = false;
  }
  show();
})();
