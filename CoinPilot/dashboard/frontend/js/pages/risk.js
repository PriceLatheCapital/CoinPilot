// Risk & Allocation: starting capital, allocation mode, pinned allocations and risk settings per account + strategy.
// Edits stay in a draft until "Review & save"; the server validates, writes the config (with .bak) and logs the change.
import { h, emptyState, skeleton, chips, segmented, modal, toast } from '../ui.js';
import { usd, esc, colorFor, fmtDate, pct } from '../format.js';
import { getJSON, send } from '../api.js';

let selected = null;
const drafts = {};            // account -> { balance, allocation_mode, shared_capital_pct, enabled, strategies, added, limits }

const pctShown = v => (v == null ? '' : String(Math.round(v * 1e6) / 1e4));      // 0.03 -> "3"
const dollars = v => (v == null ? '—' : usd(v, { full: true }));
const clone = o => JSON.parse(JSON.stringify(o));
const STEP = { pct: 0.5, int: 1, money: 100, leverage: 1 };

function fresh(acct) {
  return {
    balance: acct.balance, allocation_mode: acct.allocation_mode, shared_capital_pct: acct.shared_capital_pct,
    enabled: [...acct.enabled_strategies],
    strategies: Object.fromEntries(acct.strategies.map(s => [s.strategy, clone(s.settings)])),
    added: [], limits: clone(acct.limits),
    base: JSON.stringify(acct),       // the saved config this draft started from
  };
}

// one numeric settings box; percentages are typed as % but stored as fractions
function fieldInput(spec, store, onChange) {
  const isPct = spec.kind === 'pct';
  const el = h('input', {
    type: 'number', class: 'inp', step: STEP[spec.kind] || 1, min: spec.kind === 'leverage' ? 1 : 0, placeholder: spec.required ? '' : 'no limit',
    value: isPct ? pctShown(store[spec.key]) : (store[spec.key] ?? ''),
  });
  el.addEventListener('input', () => {
    store[spec.key] = el.value === '' ? null : (isPct ? Math.round(Number(el.value) * 1e4) / 1e6 : Number(el.value));
    onChange();
  });
  const unit = isPct ? ' (%)' : spec.kind === 'money' ? ' ($)' : spec.kind === 'leverage' ? ' (×)' : '';
  return h('div', { class: 'field' }, h('label', { title: spec.help }, spec.label + unit), el,
    spec.help ? h('div', { class: 'hint' }, spec.help) : null);
}

// what to send: only what differs from the saved config
function patchFor(acct, d) {
  const patch = {};
  if (d.balance !== acct.balance) patch.balance = d.balance;
  if (d.allocation_mode !== acct.allocation_mode) patch.allocation_mode = d.allocation_mode;
  if (d.shared_capital_pct !== acct.shared_capital_pct) patch.shared_capital_pct = d.shared_capital_pct;
  const strategies = {};
  for (const s of acct.strategies) {
    const diff = {};
    for (const [k, v] of Object.entries(d.strategies[s.strategy])) if (v !== s.settings[k]) diff[k] = v;
    if (Object.keys(diff).length) strategies[s.strategy] = diff;
  }
  for (const sid of d.added) strategies[sid] = d.strategies[sid];
  const limits = {};
  for (const [k, v] of Object.entries(d.limits)) if (v !== acct.limits[k]) limits[k] = v;
  if (Object.keys(limits).length) patch.limits = limits;
  if (Object.keys(strategies).length) patch.strategies = strategies;
  if (JSON.stringify(d.enabled.slice().sort()) !== JSON.stringify(acct.enabled_strategies.slice().sort())) patch.enabled_strategies = d.enabled;
  return patch;
}
const countChanges = (p, added = []) => ['balance', 'allocation_mode', 'shared_capital_pct', 'enabled_strategies'].filter(k => p[k] !== undefined).length
  + Object.keys(p.limits || {}).length
  + Object.entries(p.strategies || {}).reduce((n, [sid, f]) => n + (added.includes(sid) ? 1 : Object.keys(f).length), 0);

export async function render(host, ctx) {
  host.replaceChildren(skeleton(120), skeleton(260));
  const token = ctx.token();
  let data;
  try { data = await getJSON('/api/risk'); }
  catch (e) { host.replaceChildren(emptyState('Could not load risk settings', e.message)); return; }
  if (!ctx.current(token)) return;
  if (!data.accounts.length) {
    host.replaceChildren(emptyState('No risk config yet', data.missing.map(m => `${m.path}: ${m.hint}`).join(' · ') || 'Add accounts to master_risk_config.json / client_risk_config.json.'));
    return;
  }
  if (!data.accounts.some(a => a.account === selected)) selected = data.accounts[0].account;
  const acctData = () => data.accounts.find(a => a.account === selected);
  const specOf = key => data.fields.find(f => f.key === key) || data.account_fields.find(f => f.key === key);

  function draw() {
    const acct = acctData();
    host.replaceChildren();
    document.querySelectorAll('.savebar').forEach(n => n.remove());

    host.append(h('div', { class: 'card filters rise' },
      h('div', { class: 'field' }, h('label', {}, 'Account'),
        chips(data.accounts.map(a => ({ value: a.account, label: a.account })), selected, v => { selected = v; draw(); }))));
    if (data.sandbox) host.append(h('div', { class: 'banner' }, `Sandbox: editing copies in ${data.sandbox}`));
    data.missing.forEach(m => host.append(h('div', { class: 'banner' }, `No ${m.kind} risk config at ${m.path} — ${m.hint}.`)));

    if (drafts[acct.account] && drafts[acct.account].base !== JSON.stringify(acct)) {
      if (countChanges(patchFor(JSON.parse(drafts[acct.account].base), drafts[acct.account]), drafts[acct.account].added))
        toast(`${acct.account}'s saved settings changed outside this page — unsaved edits were dropped.`, 'err');
      delete drafts[acct.account];
    }
    const d = (drafts[acct.account] ||= fresh(acct));
    const ui = { derived: [] };   // functions that repaint numbers when a draft value changes
    const name = acct.account === 'master' ? 'Master account' : acct.account;

    // ---- capital hero ----
    const balInput = h('input', { type: 'number', min: 0, step: 100, value: d.balance, class: 'inp big', 'aria-label': 'Starting capital' });
    const balHint = h('div', { class: 'card-sub' });
    const poolInput = h('input', { type: 'number', min: 0, max: 100, step: 5, value: pctShown(d.shared_capital_pct), class: 'inp' });
    const modeSeg = h('div');
    const statAlloc = h('div', { class: 'v num' }), statAllocSub = h('div', { class: 's' });
    const statFree = h('div', { class: 'v num' }), statFreeSub = h('div', { class: 's' }), freeLabel = h('div', { class: 'k' });
    const bar = h('div', { class: 'capbar' }), legend = h('div', { class: 'legend', style: 'margin-top:12px' });
    const overBanner = h('div', { class: 'banner', style: 'display:none;margin:14px 0 0' });
    const paintMode = () => modeSeg.replaceChildren(segmented([{ value: 'shared', label: 'Shared pool' }, { value: 'fixed', label: 'Fixed slices' }], d.allocation_mode,
      v => { d.allocation_mode = v; paintMode(); poolBox.style.display = v === 'shared' ? '' : 'none'; ui.derived.forEach(f => f()); paintCapital(); paintSaveBar(); }));
    const poolBox = h('div', { style: d.allocation_mode === 'shared' ? '' : 'display:none' }, h('div', { class: 'k', style: 'margin-top:12px' }, 'Shared pool (% of capital)'), poolInput);
    paintMode();

    host.append(h('div', { class: 'card rise', style: 'margin-bottom:18px' },
      h('div', { class: 'card-head' },
        h('div', { class: 'grow' }, h('h3', {}, `${name} · capital`),
          h('div', { class: 'card-sub' }, 'Starting capital (USD) is what every return on capital and account limit is measured against. Allocated capital is the pinned slice each strategy sizes from — capital used by a position is its margin (notional ÷ leverage).'))),
      h('div', { class: 'cap-grid' },
        h('div', {}, h('div', { class: 'k' }, 'Starting capital ($)'), balInput, balHint,
          h('div', { class: 'k', style: 'margin-top:14px' }, 'Allocation mode'), modeSeg, poolBox),
        h('div', {}, h('div', { class: 'k' }, 'Allocated to strategies'), statAlloc, statAllocSub),
        h('div', {}, freeLabel, statFree, statFreeSub)),
      bar, legend, overBanner));

    host.append(h('div', { class: 'card rise', style: 'margin-bottom:18px' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, `${name} · account limits`),
        h('div', { class: 'card-sub' }, 'Guardrails for the whole account, all strategies together, measured against starting capital. Each strategy below can have its own on top; whichever is hit first blocks the entry. Exits are never blocked. Leave a box empty for no limit.'))),
      h('div', { class: 'fgrid lim' }, data.account_fields.map(spec => fieldInput(spec, d.limits, paintSaveBar))),
      h('div', { class: 'card-sub', style: 'margin-top:12px' }, 'Exposure is measured on notional (price × contracts × contract value); sizes shrink to fit rather than being refused. Daily limits reset at trading_day_reset_utc; the drawdown pause stays until you change it.')));

    const pool = () => (Number(d.balance) || 0) * (d.allocation_mode === 'shared' ? (d.shared_capital_pct || 0) : 1);
    function usedValue(s) {      // pinned value wins (it is what sizing really uses); otherwise what would be pinned
      const pinned = s.allocation.pinned_value;
      return pinned != null && d.allocation_mode === acct.allocation_mode ? pinned : (d.strategies[s.strategy].capital_allocation_pct || 0) * pool();
    }
    function paintCapital() {
      const bal = Number(d.balance) || 0;
      balHint.textContent = bal > 0 ? `= ${dollars(bal)}` : 'Enter an amount above 0';
      const rows = acct.strategies.filter(s => d.enabled.includes(s.strategy)).map(s => ({ sid: s.strategy, v: usedValue(s) }));
      d.added.filter(sid => d.enabled.includes(sid)).forEach(sid => rows.push({ sid, v: (d.strategies[sid].capital_allocation_pct || 0) * pool() }));
      const total = rows.reduce((a, r) => a + r.v, 0);
      const shared = d.allocation_mode === 'shared';
      freeLabel.textContent = shared ? 'Outside the pool' : 'Not allocated';
      if (shared) {
        const p = pool();
        statAlloc.textContent = dollars(p);
        statAllocSub.textContent = `shared pool · ${pctShown(d.shared_capital_pct)}% of capital; each strategy capped at its allocation %`;
        statFree.textContent = dollars(bal - p);
        statFree.className = 'v num';
        statFreeSub.textContent = bal ? `${((bal - p) / bal * 100).toFixed(1)}% kept outside the pool` : '';
      } else {
        statAlloc.textContent = dollars(total);
        statAllocSub.textContent = bal ? `${(total / bal * 100).toFixed(1)}% of starting capital` : '';
        statFree.textContent = dollars(bal - total);
        statFree.className = 'v num' + (total > bal + 0.5 ? ' neg' : '');
        statFreeSub.textContent = total > bal + 0.5 ? 'over-allocated' : (bal ? `${((bal - total) / bal * 100).toFixed(1)}% left unallocated` : '');
      }
      const scale = Math.max(bal, shared ? pool() : total) || 1;
      const segs = shared ? [{ sid: 'shared pool', v: pool() }] : rows;
      bar.replaceChildren(...segs.map(r => h('div', { class: 'seg-bar', title: `${r.sid} ${dollars(r.v)}`, style: `width:${r.v / scale * 100}%;background:${shared ? 'var(--accent)' : colorFor(r.sid)}` })));
      legend.replaceChildren(...rows.map(r => h('span', {}, h('i', { style: `background:${colorFor(r.sid)}` }), `${r.sid} ${shared ? 'up to ' : ''}${dollars(r.v)}`)),
        h('span', {}, h('i', { style: 'background:#222c3f' }), shared ? 'Outside the pool' : 'Not allocated'));
      overBanner.style.display = !shared && total > bal + 0.5 ? '' : 'none';
      overBanner.textContent = `Enabled strategies together use ${dollars(total)}, more than the ${dollars(bal)} starting capital. In fixed mode each strategy sizes against its own slice, so together they can ask for margin that is not there.`;
    }
    balInput.addEventListener('input', () => { d.balance = balInput.value === '' ? null : Number(balInput.value); ui.derived.forEach(f => f()); paintCapital(); paintSaveBar(); });
    poolInput.addEventListener('input', () => { d.shared_capital_pct = poolInput.value === '' ? null : Math.round(Number(poolInput.value) * 1e4) / 1e6; ui.derived.forEach(f => f()); paintCapital(); paintSaveBar(); });

    // ---- strategies ----
    const cards = h('div', { class: 'grid g2e' });
    host.append(h('div', { class: 'card-head', style: 'margin:6px 2px 12px' }, h('div', { class: 'grow' }, h('h3', { style: 'font-size:15px;color:var(--text)' }, 'Strategies'),
      h('div', { class: 'card-sub' }, 'Turn a strategy on or off for this account and set its allocation, risk and leverage. Entry/exit rules live in each strategy’s config (stop 300–500 pts, target 1500–2000 pts for ema_segment).'))), cards);

    const strategyRows = [...acct.strategies.map(s => ({ s, isNew: false })),
      ...d.added.map(sid => ({ s: { strategy: sid, settings: d.strategies[sid], allocation: { pinned_value: null, history: [], resets: 0, repin_target: sid } }, isNew: true }))];
    for (const { s, isNew } of strategyRows) cards.append(strategyCard(s, isNew));
    if (!strategyRows.length) cards.append(emptyState('No strategies on this account', 'Add one below.'));

    function strategyCard(s, isNew) {
      const sid = s.strategy, ds = d.strategies[sid], specs = data.fields, col = colorFor(sid);
      const toggle = h('label', { class: 'switch', title: 'Enabled for this account' },
        h('input', { type: 'checkbox', onchange: e => { d.enabled = e.target.checked ? [...new Set([...d.enabled, sid])] : d.enabled.filter(x => x !== sid); card.classList.toggle('off', !e.target.checked); paintCapital(); paintSaveBar(); } }),
        h('span'));
      toggle.querySelector('input').checked = d.enabled.includes(sid);
      const pinBox = h('div', { class: 'pinbox' });
      const alloc = h('div', { class: 'v num' }), allocSub = h('div', { class: 's' });
      const budget = h('div', { class: 'v num' }), budgetSub = h('div', { class: 's' });
      const input = spec => fieldInput(spec, ds, () => { ui.derived.forEach(f => f()); paintCapital(); paintSaveBar(); });
      const core = specs.filter(f => f.core), guard = specs.filter(f => !f.core);

      const card = h('div', { class: 'card strat rise' + (d.enabled.includes(sid) ? '' : ' off'), style: `--c:${col}` },
        h('div', { class: 'card-head', style: 'margin-bottom:12px' },
          h('div', { class: 'grow' }, h('div', { style: 'display:flex;align-items:center;gap:10px' },
            h('span', { class: 'dotc', style: `background:${col}` }), h('b', { style: 'font-size:16px' }, sid),
            isNew ? h('span', { class: 'tag' }, 'new') : null), pinBox),
          toggle),
        h('div', { class: 'fgrid' }, core.map(input)),
        h('div', { class: 'derived' },
          h('div', {}, h('div', { class: 'k' }, d.allocation_mode === 'shared' ? 'Allocation ceiling' : 'Allocated capital'), alloc, allocSub),
          h('div', {}, h('div', { class: 'k' }, 'Risk budget per trade'), budget, budgetSub)),
        h('details', {}, h('summary', {}, 'Daily & exposure limits for this strategy'),
          h('div', { class: 'fgrid', style: 'margin-top:12px' }, guard.map(input)),
          h('div', { class: 'card-sub', style: 'margin-top:8px' }, 'Counted for this strategy only, against its allocated capital. Leave a box empty for no limit.')));

      function paint() {
        const implied = (ds.capital_allocation_pct || 0) * pool();
        const sameMode = d.allocation_mode === acct.allocation_mode;
        const pinned = sameMode ? s.allocation.pinned_value : null;
        const al = pinned != null ? pinned : implied;
        alloc.textContent = dollars(al);
        const lossAtStop = al * (ds.risk_pct_per_trade || 0);
        const cap = ds.max_risk_per_trade_abs;
        budget.textContent = dollars(cap != null ? Math.min(lossAtStop, cap) : lossAtStop);
        budgetSub.textContent = `${pctShown(ds.risk_pct_per_trade) || '0'}% of allocated${cap != null && cap < lossAtStop ? ` · capped at ${dollars(cap)}` : ''} · ${ds.max_leverage || 1}× max leverage`;
        pinBox.replaceChildren();
        const dirty = countChanges(patchFor(acct, d), d.added) > 0;
        const what = d.allocation_mode === 'shared' ? 'pool' : 'allocation';
        if (pinned == null) {
          allocSub.textContent = 'not pinned yet';
          pinBox.append(h('span', { class: 'pill warn' }, 'Pins on first order'), h('span', { class: 'card-sub', style: 'margin-left:8px' }, `the $ ${what} is fixed the first time an order is sized`));
        } else if (Math.abs(pinned - implied) <= 0.5) {
          allocSub.textContent = `pinned · ${s.allocation.pinned_at ? fmtDate(s.allocation.pinned_at, { shortYear: true }) : ''}`;
          pinBox.append(h('span', { class: 'pill pos' }, 'Pinned · matches settings'));
        } else {
          allocSub.textContent = `pinned (settings now imply ${dollars(implied)})`;
          pinBox.append(h('span', { class: 'pill warn' }, `Settings imply ${dollars(implied)}`),
            h('button', { class: 'chip sm', disabled: dirty ? '' : null, title: dirty ? 'Save your edits first, or tick re-pin when reviewing' : `Re-pin the ${what} to the current settings`, onclick: () => repin(acct.account, s.allocation.repin_target, sid) }, 'Re-pin now'));
        }
        if (pinned != null && s.allocation.resets) pinBox.append(h('div', { class: 'card-sub', style: 'margin-top:4px' }, `${s.allocation.resets} earlier re-pin${s.allocation.resets === 1 ? '' : 's'} on record${d.allocation_mode === 'shared' ? ' (shared pool)' : ''}`));
      }
      ui.derived.push(paint); paint();
      return card;
    }

    // ---- add strategy ----
    const newId = h('input', { class: 'inp', list: 'strategy-ids', placeholder: 'Strategy id, e.g. ema_segment', style: 'width:240px' });
    const have = new Set([...acct.strategies.map(s => s.strategy), ...d.added]);
    host.append(h('datalist', { id: 'strategy-ids' }, data.known_strategies.filter(x => !have.has(x)).map(x => h('option', { value: x }))),
      h('div', { class: 'card rise', style: 'margin:18px 0;display:flex;gap:12px;align-items:center;flex-wrap:wrap' },
        h('b', {}, 'Add a strategy to this account'), newId,
        h('button', { class: 'chip on', onclick: () => {
          const sid = newId.value.trim();
          if (!sid) return;
          if (have.has(sid)) { toast(`${sid} is already on this account.`, 'err'); return; }
          d.added.push(sid);
          d.strategies[sid] = { ...Object.fromEntries(data.fields.map(f => [f.key, null])), capital_allocation_pct: 0.5, risk_pct_per_trade: 0.01, max_leverage: 5, max_open_positions: 1 };
          d.enabled.push(sid); draw();
        } }, 'Add'),
        h('span', { class: 'card-sub' }, 'Starts at 50% allocation, 1% risk, 5× leverage, 1 position — change it above, then save.')));

    // ---- live pools ----
    const pools = Object.entries(data.live_pools || {});
    if (pools.length) host.append(h('div', { class: 'card rise', style: 'margin-bottom:18px' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Live engine pools'), h('div', { class: 'card-sub' }, 'Pinned by the engine from each book’s balance every trading day — read-only here'))),
      h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, h('tr', {}, ['Book', 'Pool', '% of balance', 'Balance', 'Pinned'].map((c, i) => h('th', { class: i && i < 4 ? 'r' : '' }, c)))),
        h('tbody', {}, pools.map(([b, v]) => h('tr', {}, h('td', {}, b), h('td', { class: 'r num' }, dollars(v.value)), h('td', { class: 'r num' }, pct(v.pct_of_balance, 0)),
          h('td', { class: 'r num' }, dollars(v.balance_at_set)), h('td', { class: 'muted' }, esc((v.set_at || '').slice(0, 16).replace('T', ' '))))))))));

    // ---- history ----
    host.append(h('div', { class: 'card rise' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Change history'), h('div', { class: 'card-sub' }, 'Every save and re-pin, newest first'))),
      data.audit.length
        ? h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, h('tr', {}, ['When', 'Account', 'Strategy', 'What', 'From', 'To'].map(c => h('th', {}, c)))),
          h('tbody', {}, data.audit.map(a => h('tr', {},
            h('td', { class: 'muted' }, esc((a.ts || '').replace('T', ' ').slice(0, 19))), h('td', {}, a.account), h('td', {}, a.strategy || '—'),
            h('td', {}, labelFor(a)), h('td', { class: 'num muted' }, showVal(a.field, a.old)), h('td', { class: 'num' }, showVal(a.field, a.new)))))))
        : h('div', { class: 'muted' }, 'No changes yet.')));

    // ---- save bar ----
    const saveBar = h('div', { class: 'savebar' });
    host.append(saveBar);
    function paintSaveBar() {
      const p = patchFor(acct, d), n = countChanges(p, d.added);
      saveBar.classList.toggle('show', n > 0);
      saveBar.replaceChildren(h('span', {}, h('b', {}, `${n} unsaved change${n === 1 ? '' : 's'}`), ` on ${acct.account}`), h('div', { style: 'flex:1' }),
        h('button', { class: 'chip', onclick: () => { delete drafts[acct.account]; draw(); } }, 'Discard'),
        h('button', { class: 'chip on', onclick: () => review(acct, d, p) }, 'Review & save'));
    }
    paintCapital(); paintSaveBar();
  }

  const LABELS = { account_balance: 'Starting capital', allocation_mode: 'Allocation mode', shared_capital_pct: 'Shared pool', enabled_strategies: 'Enabled strategies', 'pinned allocation': 'Re-pinned allocation' };
  const fieldOf = f => (f && f.startsWith('account_limits.') ? f.split('.')[1] : f);
  const labelFor = a => a.field && a.field.startsWith('account_limits.')
    ? `Account · ${specOf(fieldOf(a.field))?.label || a.field}`
    : LABELS[a.field] || specOf(a.field)?.label || a.field || a.path;
  const showVal = (field, v) => {
    if (v == null) return '—';
    const f = fieldOf(field);
    if (Array.isArray(v)) return esc(v.join(', ') || 'none');
    if (typeof v !== 'number') return esc(String(v));
    if (f === 'account_balance' || f === 'pinned allocation' || specOf(f)?.kind === 'money') return dollars(v);
    if (f === 'shared_capital_pct' || specOf(f)?.kind === 'pct') return `${pctShown(v)}%`;
    if (specOf(f)?.kind === 'leverage') return `${v}×`;
    return String(v);
  };
  const diffRow = r => {          // server diff row {path, old, new} -> {strategy, field}
    const p = r.path.split('.');
    return p[0] === 'strategies' ? { ...r, strategy: p[1], field: p[2] } : p[0] === 'account_limits' ? { ...r, field: r.path } : { ...r, field: p[0] };
  };

  async function review(acct, d, patch) {
    const res = await send(`/api/risk/${encodeURIComponent(acct.account)}`, 'PUT', { ...patch, dry_run: true });
    if (!res.ok) { showErrors(res); return; }
    const changes = res.body.diff.map(diffRow);
    const shared = d.allocation_mode === 'shared';
    const boxes = {};
    let repinable = [];
    if (shared) {
      const poolPinned = acct.pool && acct.allocation_mode === 'shared';
      if (poolPinned && (patch.balance !== undefined || patch.shared_capital_pct !== undefined)) repinable = [{ target: 'shared_pool', label: `Re-pin the shared pool to ${dollars((Number(d.balance) || 0) * (d.shared_capital_pct || 0))} (now ${dollars(acct.pool.value)})` }];
    } else {
      const touched = new Set([...(patch.balance !== undefined ? acct.strategies.map(s => s.strategy) : []),
        ...Object.entries(patch.strategies || {}).filter(([, f]) => 'capital_allocation_pct' in f).map(([sid]) => sid)]);
      repinable = acct.strategies.filter(s => touched.has(s.strategy) && s.allocation.pinned_value != null && acct.allocation_mode === 'fixed')
        .map(s => ({ target: s.strategy, label: `Re-pin ${s.strategy} to ${dollars((d.strategies[s.strategy].capital_allocation_pct) * d.balance)} (now ${dollars(s.allocation.pinned_value)})` }));
    }
    const body = h('div', {},
      h('div', { class: 'changes' }, changes.map(c => h('div', { class: 'chg' },
        h('b', {}, `${c.strategy ? c.strategy + ' · ' : ''}${labelFor(c)}`), h('span', { class: 'muted' }, ` ${showVal(c.field, c.old)} → `), h('span', {}, showVal(c.field, c.new))))),
      res.body.warnings.length ? h('div', { class: 'banner', style: 'margin:14px 0 0;flex-direction:column;align-items:flex-start' }, res.body.warnings.map(w => h('div', {}, w))) : null,
      repinable.length ? h('div', { style: 'margin-top:16px' },
        h('div', { class: 'k' }, 'Pinned allocation'),
        h('div', { class: 'card-sub', style: 'margin-bottom:8px' }, 'Position sizing uses the pinned $ amount, not the percentage. Changing capital or allocation % does not move it unless you re-pin.'),
        repinable.map(r => { const cb = h('input', { type: 'checkbox' }); cb.checked = true; boxes[r.target] = cb; return h('label', { class: 'check' }, cb, ` ${r.label}`); })) : null,
      h('div', { class: 'card-sub', style: 'margin-top:16px' }, 'Saved settings apply the next time the engine or a backtest starts. A previous copy is kept as a .bak file and every change goes to the audit log.'));
    modal('Review changes', body, 'Save changes', async () => {
      const rp = Object.entries(boxes).filter(([, cb]) => cb.checked).map(([t]) => t);
      const out = await send(`/api/risk/${encodeURIComponent(acct.account)}`, 'PUT', { ...patch, repin: rp });
      if (!out.ok) { showErrors(out); return false; }
      data = out.body.snapshot; delete drafts[acct.account]; draw(); toast('Saved. Applies from the next engine or backtest start.', 'ok'); return true;
    });
  }

  async function repin(account, target, sid) {
    const r = await send(`/api/risk/${encodeURIComponent(account)}/${encodeURIComponent(target)}/repin`, 'POST');
    if (!r.ok) { showErrors(r); return; }
    data = r.body.snapshot; draw();
    toast(`${target === 'shared_pool' ? 'Shared pool' : sid} re-pinned to ${dollars(r.body.repinned.new)}.`, 'ok');
  }

  const showErrors = res => modal('Please fix', h('div', { class: 'changes' },
    (res.body.errors || [res.error]).map(e => h('div', { class: 'chg neg' }, e))), null);

  draw();   // last, so every helper above is initialised before the first paint
}
