// Live Control: what the live engine is doing right now, and the buttons to steer it.
// Reads /api/live/status every 3s. Buttons queue a command the engine carries out within a second;
// the order switches edit live_config.json, which the engine re-reads before every entry.
//   both off  -> signal (Telegram + simulated fill, no order)
//   Paper     -> real order on Delta TESTNET
//   Real      -> real-money order on Delta PRODUCTION (type LIVE to confirm)
import { h, emptyState, skeleton, statCard, modal, toast, cardHead } from '../ui.js';
import { usd, price, num, pct, cls, esc, ist, ago, pts, accountLabel, modeTag } from '../format.js';
import { getJSON, send } from '../api.js';

let timer = null;
let refreshNow = () => {};

async function command(type, payload, label) {
  const res = await send('/api/live/command', 'POST', { type, ...payload });
  if (!res.ok) { toast(res.error, 'err'); return false; }
  toast(`${label} — sent to the engine (#${res.body.queued}).`, 'ok');
  setTimeout(refreshNow, 1200);
  return true;
}

function confirmCommand(title, text, type, payload, label, danger = true) {
  modal(title, h('div', { class: 'muted', style: 'line-height:1.55' }, text), label, () => command(type, payload, label), { danger });
}

export async function render(host, ctx) {
  if (timer) { clearInterval(timer); timer = null; }
  host.classList.remove('still');
  host.replaceChildren(skeleton(110), h('div', { style: 'height:18px' }), skeleton(260));
  const token = ctx.token();

  async function load() {
    let d;
    try { d = await getJSON('/api/live/status'); }
    catch (e) { if (ctx.current(token)) host.replaceChildren(emptyState('Cannot reach the dashboard server', e.message)); return; }
    if (!ctx.current(token) || !document.body.contains(host)) { clearInterval(timer); timer = null; return; }
    if (document.querySelector('.overlay')) return;            // don't redraw under an open dialog
    draw(host, d);
    host.classList.add('still');                 // fade in once; later refreshes redraw in place
  }
  refreshNow = load;
  await load();
  timer = setInterval(() => { if (location.hash.startsWith('#/live')) load(); else { clearInterval(timer); timer = null; } }, 3000);
}

function draw(host, d) {
  const y = window.scrollY;
  host.replaceChildren();
  if (!d.available) host.append(emptyState('The live engine has not run yet', d.message || 'Start it with run_live.bat.'));
  else host.append(header(d));
  host.append(...[strategyCards(d), booksRow(d), positionsCard(d), manualCard(d),
    h('div', { class: 'grid g2e' }, fillsCard(d), eventsCard(d)), commandsCard(d)].filter(Boolean));
  window.scrollTo(0, y);
}

// ---------------------------------------------------------------- engine
function header(d) {
  const e = d.engine, running = e.running;
  const strategies = Object.entries(d.config.strategies || {}).filter(([, s]) => s.enabled);
  const live = strategies.filter(([, s]) => s.execution === 'live').map(([k]) => k);
  const paper = strategies.filter(([, s]) => s.execution === 'paper').map(([k]) => k);
  const allPaused = running && Object.values(d.running_strategies).length > 0 && Object.values(d.running_strategies).every(s => s.blocked);
  const modeBadge = live.length ? h('span', { class: 'pill neg' }, `LIVE orders: ${live.join(', ')}`)
    : paper.length ? h('span', { class: 'pill paper' }, `PAPER (testnet): ${paper.join(', ')}`)
    : h('span', { class: 'pill' }, 'Signal mode only — no orders');
  const pill = running ? h('span', { class: 'pill pos', html: '<span class="live-dot"></span>Running' })
    : h('span', { class: 'pill neg' }, e.age_sec == null ? 'Not started' : 'Not running');
  const feedAge = d.feed_age_sec, stale = feedAge != null && feedAge > d.feed_stale_sec;
  const lastBar = Object.entries(d.last_bar || {});
  const sizing = (d.accounts || []).filter(a => a.sizing_balance != null);

  const actions = h('div', { style: 'display:flex;gap:10px;flex-wrap:wrap;align-items:center' },
    allPaused
      ? h('button', { class: 'chip', disabled: !running, onclick: () => command('resume_all', {}, 'Resume all entries') }, 'Resume all entries')
      : h('button', { class: 'chip', disabled: !running, onclick: () => confirmCommand('Pause all new entries?', 'No strategy takes a new entry until you resume. Open positions keep their stop, target and trailing exits.', 'pause_all', {}, 'Pause all', false) }, 'Pause all entries'),
    h('button', { class: 'chip danger', disabled: !running || !d.positions.length, onclick: () => confirmCommand('Close everything?', 'Every open bot position (signal, paper and live) is closed at market now, and every strategy is blocked from new entries until you press Resume. Manual Delta positions are not touched.', 'close_all', {}, 'Close everything') }, 'Close everything'));

  return h('div', { class: 'card rise', style: 'margin-bottom:18px' },
    h('div', { class: 'card-head', style: 'margin-bottom:6px' },
      h('div', { class: 'grow' },
        h('div', { style: 'display:flex;gap:12px;align-items:center;flex-wrap:wrap' },
          h('h3', { style: 'font-size:16px;color:var(--text)' }, 'Live engine'), pill, modeBadge,
          allPaused ? h('span', { class: 'pill warn' }, 'All entries paused') : null),
        h('div', { class: 'card-sub' }, `Trading day ${d.trading_day} (resets ${d.config.trading_day_reset_utc || '00:00'} UTC) · heartbeat ${ago(e.age_sec)}${running ? '' : ' · figures below are the last snapshot, commands are disabled'}`)),
      actions),
    h('div', { class: 'stats', style: 'margin:14px 0 0' },
      statCard('Last closed bar', lastBar.length ? ist(lastBar[0][1]) : '—', lastBar.length ? `${lastBar.map(([s]) => s).join(', ')} · IST` : ''),
      statCard('Market feed', feedAge == null ? '—' : stale ? 'STALE' : 'OK', feedAge == null ? '' : `updated ${ago(feedAge)}`, stale ? 'neg' : ''),
      statCard('Last price', Object.values(d.ltp || {})[0] != null ? price(Object.values(d.ltp)[0]) : '—', Object.keys(d.ltp || {}).join(', ')),
      statCard('Sizing capital', sizing.length ? usd(sizing[0].sizing_balance) : '—', sizing.map(a => `${a.mode}: ${usd(a.sizing_balance)}`).join(' · ') || 'not published yet'),
      statCard('Delta', Object.keys(d.environments).length ? Object.values(d.environments).join(' + ') : 'no keys', Object.keys(d.environments).length ? Object.keys(d.environments).map(m => `${m} → ${d.environments[m]}`).join(' · ') : 'signal mode only'),
      statCard('Errors today', String(d.errors_today), d.errors_today ? 'see engine events below' : 'none', d.errors_today ? 'neg' : '')));
}

// ---------------------------------------------------------------- strategies
function orderSwitch(label, sub, checked, onFlip) {
  const sw = h('input', { type: 'checkbox' });
  sw.checked = checked;
  sw.addEventListener('change', () => { const want = sw.checked; sw.checked = !want; onFlip(want); });   // flips only after confirm
  return h('label', { class: 'check', style: 'justify-content:space-between' },
    h('span', {}, h('b', {}, label), h('span', { class: 'sub faint', style: 'display:block;font-size:11.5px' }, sub)),
    h('span', { class: 'switch' }, sw, h('span')));
}

async function setExecution(sid, execution, confirm = false) {
  const res = await send('/api/live/config', 'PUT', { strategy: sid, execution, confirm });
  if (!res.ok) { toast(res.error, 'err'); return false; }
  toast(`${sid}: new entries now ${execution.toUpperCase()}. Open positions exit the way they entered.`, execution === 'live' ? 'err' : 'ok');
  (res.body.warnings || []).forEach(w => toast(w, 'err'));
  refreshNow();
  return true;
}

function strategyCards(d) {
  const cards = Object.entries(d.config.strategies || {}).map(([sid, cfg]) => {
    const s = d.running_strategies?.[sid];
    const running = !!s && d.engine.running;
    const exec = cfg.execution || 'signal';
    const state = !cfg.enabled ? ['', 'Disabled'] : !s ? ['', 'Not running'] : s.blocked ? ['warn', 'Paused'] : d.engine.running ? ['pos', 'Active'] : ['', 'Engine stopped'];
    const today = d.today_by_strategy?.[sid] || { entries: 0, realised: 0 };
    const openN = d.positions.filter(p => p.strategy === sid).length;

    const real = orderSwitch('Real orders', exec === 'live' ? 'new entries go to Delta PRODUCTION' : 'off — no real-money orders', exec === 'live', want => {
      if (want) {
        modal(`Turn on REAL orders for ${sid}?`, h('div', { class: 'muted', style: 'line-height:1.55' },
          h('p', {}, `New ${sid} entries will be real-money market orders on Delta production, sized off the production balance, with a bracket stop/target on the exchange.`),
          h('p', {}, 'Positions already open keep the mode they were opened in. The normal path is signal → paper → live.')),
          'Yes, place real orders', () => setExecution(sid, 'live', true), { danger: true, typed: 'LIVE' });
      } else {
        modal(`Turn off real orders for ${sid}?`, h('div', { class: 'muted', style: 'line-height:1.55' }, `New ${sid} entries become signal-only (Telegram + simulated fill). Live positions already open stay live until they exit.`),
          'Switch to signals', () => setExecution(sid, 'signal'));
      }
    });
    const paper = orderSwitch('Paper on Delta testnet', exec === 'paper' ? 'new entries go to Delta TESTNET' : exec === 'live' ? 'n/a while real orders are on' : 'off — signals only', exec === 'paper', want => {
      modal(want ? `Send ${sid} entries to Delta testnet?` : `Stop paper orders for ${sid}?`, h('div', { class: 'muted', style: 'line-height:1.55' },
        want ? `New ${sid} entries become real orders on Delta TESTNET (no real money), so fills, rejections and margin are realistic.`
          : `New ${sid} entries become signal-only. Testnet positions already open stay on testnet until they exit.`),
        want ? 'Use testnet' : 'Switch to signals', () => setExecution(sid, want ? 'paper' : 'signal'));
    });
    if (exec === 'live') paper.querySelector('input').disabled = true;

    const enabled = h('input', { type: 'checkbox' });
    enabled.checked = !!cfg.enabled;
    enabled.addEventListener('change', () => {
      const want = enabled.checked; enabled.checked = !want;
      modal(`${want ? 'Enable' : 'Disable'} ${sid}?`, h('div', { class: 'muted' }, 'Writes live_config.json. The engine reads enable/disable when it starts, so restart run_live.bat to apply.'),
        want ? 'Enable' : 'Disable', async () => {
          const res = await send('/api/live/config', 'PUT', { strategy: sid, enabled: want });
          if (!res.ok) { toast(res.error, 'err'); return false; }
          toast(`${sid} ${want ? 'enabled' : 'disabled'} — restart the engine to apply.`, 'ok'); refreshNow(); return true;
        });
    });

    return h('div', { class: `card strat rise ${cfg.enabled ? '' : 'off'}`, style: `--c:${exec === 'live' ? 'var(--red)' : exec === 'paper' ? 'var(--violet)' : 'var(--accent)'}` },
      h('div', { style: 'display:flex;align-items:center;gap:10px;margin-bottom:12px' },
        h('b', { style: 'font-size:15px;flex:1' }, sid), h('span', { html: modeTag(exec) }),
        h('span', { class: `pill ${state[0]}` }, state[1]),
        h('label', { class: 'switch', title: 'Enabled (applies on engine restart)' }, enabled, h('span'))),
      s?.blocked ? h('div', { class: 'card-sub', style: 'margin:-4px 0 10px;color:var(--gold)' }, s.blocked) : null,
      real, paper,
      h('div', { class: 'meta', style: 'display:flex;gap:18px;color:var(--muted);font-size:12.5px;margin-top:10px' },
        h('div', {}, 'Open', h('b', { class: 'num', style: 'display:block;color:var(--text)' }, String(s ? s.open ?? openN : openN))),
        h('div', {}, 'Armed', h('b', { class: 'num', style: 'display:block;color:var(--text)', title: 'confirmed signal waiting for its 1m breakout' }, s && s.armed != null ? String(s.armed) : '—')),
        h('div', {}, 'Entries today', h('b', { class: 'num', style: 'display:block;color:var(--text)' }, String(today.entries))),
        h('div', {}, 'Realised', h('b', { class: `num ${cls(today.realised)}`, style: 'display:block' }, usd(today.realised, { plus: true })))),
      h('div', { style: 'display:flex;gap:8px;margin-top:14px;flex-wrap:wrap' },
        s?.blocked
          ? h('button', { class: 'chip sm', disabled: !running, onclick: () => command('resume_strategy', { strategy: sid }, `Resume ${sid}`) }, 'Resume entries')
          : h('button', { class: 'chip sm', disabled: !running, onclick: () => command('pause_strategy', { strategy: sid }, `Pause ${sid}`) }, 'Pause entries'),
        h('button', { class: 'chip sm danger', disabled: !running || !openN, onclick: () => confirmCommand(`Close all ${sid} positions?`, `Every ${sid} position is closed at market now. ${sid} takes no new entry until you press Resume.`, 'close_strategy', { strategy: sid }, `Close ${sid}`) }, 'Close positions')));
  });
  return h('div', { class: 'grid', style: 'grid-template-columns:repeat(auto-fill,minmax(300px,1fr))' }, cards);
}

// ---------------------------------------------------------------- books (accounts)
function kv(rows) {
  return h('div', { class: 'kv' }, rows.filter(Boolean).flatMap(([k, v, c]) => [h('span', { class: 'faint' }, k), h('span', { class: `num ${c || ''}`, html: v })]));
}

function booksRow(d) {
  if (!d.accounts?.length) return null;
  return h('div', {},
    h('div', { class: 'card-head', style: 'margin:6px 2px 12px' }, h('div', { class: 'grow' }, h('h3', { style: 'font-size:15px;color:var(--text)' }, 'Accounts'),
      h('div', { class: 'card-sub' }, 'One book per execution mode · USD · balances refresh from Delta every 30s'))),
    h('div', { class: 'grid', style: 'grid-template-columns:repeat(auto-fill,minmax(300px,1fr))' }, d.accounts.map(a => {
      const pool = a.pinned_pool;
      return h('div', { class: 'card rise' },
        h('div', { style: 'display:flex;align-items:center;gap:10px;margin-bottom:12px' },
          h('b', { style: 'font-size:15px;flex:1' }, accountLabel(a.account)), h('span', { html: modeTag(a.mode) }),
          h('span', { class: 'pill' }, a.environment || (a.mode === 'signal' ? 'no orders' : '—'))),
        kv([
          ['Sizing balance', usd(a.sizing_balance, { full: true })],
          ['Source', esc(a.source || '—')],
          pool && ['Pinned pool today', `${usd(pool.value, { full: true })} <span class="faint">(${pct(pool.pct_of_balance, 0)} of ${usd(pool.balance_at_set)})</span>`],
          pool && ['Pinned at', `${ist(pool.set_at, { date: true })} IST`],
          ['Open positions', String(a.open_positions)],
          ['Margin used (est.)', usd(a.margin_used, { full: true })],
          ['Notional', usd(a.notional, { full: true })],
          ['Unrealised PnL', usd(a.unrealised_pnl, { plus: true, full: true }), cls(a.unrealised_pnl)],
        ]),
        ...(a.wallets || []).map(w => h('div', { style: 'margin-top:12px' }, h('div', { class: 'k' }, `Delta wallet · ${w.asset_symbol || ''}`), kv([
          ['Balance', num(w.balance)], ['Available', num(w.available_balance)],
          w.position_margin != null && ['Position margin', num(w.position_margin)],
          w.order_margin != null && ['Order margin', num(w.order_margin)],
          w.unrealized_pnl != null && ['Unrealised (Delta)', num(w.unrealized_pnl), cls(w.unrealized_pnl)],
        ]))),
        a.error ? h('div', { class: 'banner', style: 'margin:12px 0 0' }, a.error) : null);
    })));
}

// ---------------------------------------------------------------- positions
function positionsCard(d) {
  const pos = d.positions || [];
  const head = cardHead('Open positions', `${pos.length} open bot position${pos.length === 1 ? '' : 's'} · from the engine's last snapshot · refreshes every 3s`);
  if (!pos.length) return h('div', { class: 'card rise', style: 'margin:18px 0' }, head, h('div', { class: 'muted', style: 'padding:14px 2px' }, 'Nothing open.'));
  const rows = pos.map(p => {
    const long = p.size > 0;
    const risk = p.entry_price && p.sl ? Math.abs(p.entry_price - p.sl) : null;
    const reward = p.entry_price && p.tp ? Math.abs(p.tp - p.entry_price) : null;
    return h('tr', {},
      h('td', { html: `<b>${esc(p.strategy)}</b><span class="sub">${ist(p.opened_at, { date: true })} IST</span>` }),
      h('td', { html: modeTag(p.mode) }),
      h('td', { html: `<b class="${long ? 'pos' : 'neg'}">${esc(p.side || (long ? 'Long' : 'Short'))}</b> ${esc(p.symbol)}` }),
      h('td', { class: 'r num' }, String(Math.abs(p.size))),
      h('td', { class: 'r num' }, price(p.entry_price)),
      h('td', { class: 'r num' }, price(p.last_price)),
      h('td', { class: 'r num', html: `${price(p.sl)} / ${price(p.tp)}<span class="sub">${risk ? '−' + Math.round(risk) : '—'} / +${reward ? Math.round(reward) : '—'} pts</span>` }),
      h('td', { class: `r num ${cls(p.unrealised_pnl)}`, html: `${usd(p.unrealised_pnl, { plus: true, full: true })}<span class="sub">${p.entry_price && p.last_price ? pts((p.last_price - p.entry_price) * (long ? 1 : -1)) : ''}</span>` }),
      h('td', { class: 'r num', html: `${usd(p.margin_used, { full: true })}<span class="sub">${usd(p.notional)} notional</span>` }),
      h('td', { class: 'r num' }, price(p.liquidation_est)),
      h('td', { class: 'r' }, h('button', { class: 'chip sm danger', disabled: !d.engine.running, onclick: () => confirmCommand(`Close ${p.symbol} (${p.strategy})?`,
        `${Math.abs(p.size)} contracts (${p.mode === 'live' ? 'REAL position on Delta production' : p.mode === 'paper' ? 'Delta testnet position' : 'signal position'}) are closed at market now. ${p.strategy} takes no new entry until you press Resume.`,
        'close_position', { strategy: p.strategy, symbol: p.symbol }, 'Close position') }, 'Close')));
  });
  return h('div', { class: 'card rise', style: 'margin:18px 0' }, head,
    h('div', { class: 'table-wrap' }, h('table', {},
      h('thead', {}, h('tr', {}, ['Strategy', 'Mode', 'Position', 'Contracts', 'Entry', 'Last', 'SL / Target', 'Unrealised', 'Margin (est.)', 'Liq. (est.)', ''].map((c, i) => h('th', { class: i >= 3 ? 'r' : '' }, c)))),
      h('tbody', {}, rows))));
}

function manualCard(d) {
  const rows = d.manual_positions || [];
  const hasKeys = Object.keys(d.environments || {}).length > 0;
  const head = cardHead('Manual positions on Delta', 'Held on the exchange but not opened by the bot (e.g. from the Delta app). Read-only — the bot never sizes against, manages or closes these; close them on Delta.');
  const body = !hasKeys ? h('div', { class: 'muted', style: 'padding:14px 2px' }, 'No Delta keys configured (signal mode only), so there is nothing to compare against.')
    : !rows.length ? h('div', { class: 'muted', style: 'padding:14px 2px' }, 'No manual positions on Delta.')
    : h('div', { class: 'table-wrap' }, h('table', {},
      h('thead', {}, h('tr', {}, ['Book', 'Position', 'Contracts', 'Entry', 'Mark', 'Unrealised', 'Margin', 'Liquidation', 'Realised'].map((c, i) => h('th', { class: i >= 2 ? 'r' : '' }, c)))),
      h('tbody', {}, rows.map(p => h('tr', {},
        h('td', { html: `${modeTag(p.mode)} <span class="sub">${esc(accountLabel(p.account))}</span>` }),
        h('td', { html: `<b class="${p.size > 0 ? 'pos' : 'neg'}">${esc(p.side)}</b> ${esc(p.symbol)}` }),
        h('td', { class: 'r num' }, String(Math.abs(p.size))),
        h('td', { class: 'r num' }, price(p.entry_price)), h('td', { class: 'r num' }, price(p.mark_price)),
        h('td', { class: `r num ${cls(p.unrealised_pnl)}` }, usd(p.unrealised_pnl, { plus: true, full: true })),
        h('td', { class: 'r num' }, usd(p.margin, { full: true })), h('td', { class: 'r num' }, price(p.liquidation_price)),
        h('td', { class: `r num ${cls(p.realized_pnl)}` }, usd(p.realized_pnl, { plus: true, full: true })))))));
  return h('div', { class: 'card rise', style: 'margin-bottom:18px' }, head, body);
}

// ---------------------------------------------------------------- fills + events + commands
function fillsCard(d) {
  const f = d.fills_today || [];
  return h('div', { class: 'card rise' },
    cardHead('Fills today', 'Newest first · times in IST'),
    f.length ? h('div', { class: 'table-wrap', style: 'max-height:420px;overflow:auto' }, h('table', {},
      h('thead', {}, h('tr', {}, ['Time', 'Strategy', 'Side', 'Contracts', 'Price', 'Reason'].map((c, i) => h('th', { class: i === 3 || i === 4 ? 'r' : '' }, c)))),
      h('tbody', {}, f.map(t => h('tr', {},
        h('td', { class: 'num' }, ist(t.ts, { seconds: true })),
        h('td', { html: `${esc(t.strategy_id)} ${modeTag(t.mode)}` }),
        h('td', { html: `<span class="${t.side === 'BUY' ? 'pos' : 'neg'}">${esc(t.side)}</span><span class="sub">${esc(t.intent)}</span>` }),
        h('td', { class: 'r num' }, String(t.size)),
        h('td', { class: 'r num', html: `${price(t.price)}<span class="sub">asked ${price(t.intended_price)}</span>` }),
        h('td', { class: 'reason', title: t.reason || '' }, t.reason || '—'))))))
      : h('div', { class: 'muted', style: 'padding:14px 2px' }, 'No fills yet today.'));
}

function eventsCard(d) {
  const ev = d.events || [];
  const color = { error: 'var(--red)', warning: 'var(--gold)', info: 'var(--muted)' };
  return h('div', { class: 'card rise' },
    cardHead('Engine events', 'Signals, rejections, commands, reconcile, errors'),
    h('div', { style: 'max-height:420px;overflow:auto;display:grid;gap:6px' }, ev.length ? ev.map(e =>
      h('div', { class: 'evt', style: `border-left:3px solid ${color[e.level] || 'var(--line2)'}` },
        h('div', { class: 'faint', style: 'font-size:11.5px' }, `${ist(e.ts, { seconds: true })} · ${e.kind}${e.strategy_id ? ' · ' + e.strategy_id : ''}`),
        h('div', { style: 'white-space:pre-wrap;font-size:12.5px' }, e.message))) : h('div', { class: 'muted' }, 'No events yet.')));
}

function commandsCard(d) {
  const c = d.commands || [];
  if (!c.length) return null;
  return h('div', { class: 'card rise', style: 'margin-top:18px' },
    cardHead('Dashboard commands', 'What was sent to the engine and what it answered'),
    h('div', { class: 'table-wrap' }, h('table', {},
      h('thead', {}, h('tr', {}, ['Sent', 'Command', 'Details', 'Status', 'Result'].map(x => h('th', {}, x)))),
      h('tbody', {}, c.map(x => h('tr', {},
        h('td', { class: 'num' }, ist(x.ts, { date: true, seconds: true })), h('td', {}, x.type),
        h('td', { class: 'faint' }, x.payload || ''),
        h('td', {}, h('span', { class: `pill ${x.status === 'done' ? 'pos' : x.status === 'failed' ? 'neg' : 'warn'}` }, x.status)),
        h('td', { class: 'reason', title: x.result || '' }, x.result || '')))))));
}
