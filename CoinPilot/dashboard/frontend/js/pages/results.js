// Results: one account, one strategy (or all) -- growth line, stat strip, daily calendar + bars, weekday, trades.
import { h, segmented, chips, field, emptyState, skeleton, statCard, dataTable } from '../ui.js';
import { lineChart, barChart, heatmap, tipRow } from '../charts.js';
import { usd, pct, num, price, pts, cls, esc, dayMs, fullDay, fmtDate, ist, accountLabel, modeTag } from '../format.js';
import { getJSON, query } from '../api.js';

const PRESETS = [
  { value: '1m', label: '1M' }, { value: '3m', label: '3M' }, { value: '6m', label: '6M' },
  { value: '1y', label: '1Y' }, { value: 'ytd', label: 'YTD' }, { value: 'all', label: 'All' }, { value: 'custom', label: 'Custom' },
];
const GREEN = '#22d39a', RED = '#ff5d78';

export function unavailable(info, mode) {
  return mode === 'live'
    ? emptyState('Live engine has not run yet', info.message || 'No live data yet.',
      '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#ff8aa0" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="3"/><path d="M5 12a7 7 0 0 1 14 0M2 12a10 10 0 0 1 20 0" opacity=".6"/></svg>')
    : emptyState('No saved backtest runs', info.message || 'Run a backtest with save=True.');
}

export const noTrades = mode => mode === 'live'
  ? emptyState('No live trades yet', 'Trades appear here as the engine records them — signal-mode trades under “Signals”, Delta testnet under “Paper”, production under “Master”.')
  : emptyState('No results saved yet', 'Run run_backtest([...], data, save=True) — the run shows up here automatically.');

export async function render(host, ctx) {
  const { state, meta } = ctx;
  const info = meta[state.mode];
  host.replaceChildren();
  if (!info.available) { host.append(unavailable(info, state.mode)); return; }
  const accounts = info.accounts;
  if (!accounts.length) { host.append(noTrades(state.mode)); return; }
  const strategies = info.strategies[state.account] || [];

  // ---------- filters ----------
  const custom = state.preset === 'custom'
    ? field('Dates', h('div', { style: 'display:flex;gap:8px;align-items:center' },
        h('input', { type: 'date', value: state.start || info.date_from || '', onchange: e => ctx.setState({ start: e.target.value }) }),
        h('span', { class: 'faint' }, '→'),
        h('input', { type: 'date', value: state.end || info.date_to || '', onchange: e => ctx.setState({ end: e.target.value }) })))
    : null;
  host.append(h('div', { class: 'card filters rise' },
    field('Account', chips(accounts.map(a => ({ value: a, label: accountLabel(a) })), state.account, v => ctx.setState({ account: v, strategy: 'all' }))),
    field('Strategy', chips([{ value: 'all', label: 'All strategies' }, ...strategies.map(s => ({ value: s, label: s }))], state.strategy, v => ctx.setState({ strategy: v }))),
    field('Range', chips(PRESETS, state.preset, v => ctx.setState({ preset: v }))),
    custom));

  const body = h('div');
  host.append(body);
  body.append(skeleton(170), h('div', { style: 'height:18px' }), skeleton(360));

  const token = ctx.token();
  let d;
  try {
    d = await getJSON('/api/results?' + query({ mode: state.mode, account: state.account, strategy: state.strategy, preset: state.preset,
      basis: state.basis, start: state.preset === 'custom' ? state.start : null, end: state.preset === 'custom' ? state.end : null }));
  } catch (e) { body.replaceChildren(emptyState('Could not load results', e.message)); return; }
  if (!ctx.current(token)) return;

  body.replaceChildren();
  if (d.empty) {
    body.append(emptyState('No trades in this window', `${accountLabel(state.account)} · ${state.strategy === 'all' ? 'all strategies' : state.strategy} has no closed trades in the selected range. Try “All”.`));
    return;
  }
  body.append(equityCard(d, ctx), statStrip(d), calendarRow(d), breakdownRow(d), tradesCard(d));
}

// ---------- growth / equity ----------
function equityCard(d, ctx) {
  const { state } = ctx;
  const eq = d.equity, s = d.stats, g = eq.final_growth_pct;
  const view = eq.base ? state.view : 'equity';
  const series = [{
    name: view === 'equity' ? 'Equity' : 'Growth', color: (s.net_profit ?? 0) >= 0 ? GREEN : RED, step: true,
    data: eq.points.filter(p => (view === 'equity' ? (eq.base ? p.equity : p.cum_pnl) : p.growth_pct) != null)
      .map(p => ({ t: dayMs(p.date), v: view === 'equity' ? (eq.base ? p.equity : p.cum_pnl) : p.growth_pct, raw: p })),
  }];
  const chartHost = h('div', { style: 'min-height:330px' });
  const basisLabel = state.basis === 'allocated' ? 'allocated capital' : 'total capital';
  const card = h('div', { class: 'card rise', style: 'margin-bottom:18px' },
    h('div', { class: 'card-head' },
      h('div', { class: 'grow' },
        h('h3', {}, 'Account growth'),
        h('div', { class: 'hero-row', style: 'margin-top:10px' },
          h('div', { class: `hero-num num ${cls(s.net_profit)}` }, eq.base ? pct(g, 2, true) : usd(s.net_profit, { plus: true })),
          h('span', { class: `pill ${cls(s.net_profit)}` }, usd(s.net_profit, { plus: true })),
          h('span', { class: 'muted' }, eq.base ? `on ${usd(eq.base)} ${basisLabel}` : `no ${basisLabel} figure for this account`)),
        h('div', { class: 'card-sub' }, `Net of fees & funding · ${fmtDate(d.range.start || eq.points[0].date)} → ${fmtDate(d.range.end || eq.points.at(-1).date)}`)),
      h('div', { style: 'display:flex;gap:10px;flex-wrap:wrap' },
        segmented([{ value: 'growth', label: 'Growth %' }, { value: 'equity', label: 'Equity $' }], view, v => ctx.setState({ view: v })),
        segmented([{ value: 'capital', label: 'On capital' }, { value: 'allocated', label: 'On allocated' }], state.basis, v => ctx.setState({ basis: v })))),
    chartHost);
  requestAnimationFrame(() => lineChart(chartHost, {
    series, height: 330, includeZero: view === 'growth' || !eq.base,
    marginLeft: view === 'equity' ? 74 : 56,
    yFmt: view === 'equity' ? v => usd(v) : v => pct(v, 1),
    tooltip: (t, rows) => {
      const p = rows[0].p.raw;
      return `<div class="t">${fullDay(t)}</div>${eq.base ? tipRow(series[0].color, 'Equity', usd(p.equity, { full: true })) + tipRow(null, 'Growth', pct(p.growth_pct, 2, true)) : ''}`
        + `${tipRow(eq.base ? null : series[0].color, 'Cumulative', usd(p.cum_pnl, { plus: true }))}${tipRow(null, 'Day PnL', usd(p.daily_pnl, { plus: true }))}${eq.base ? tipRow(null, 'Drawdown', pct(p.drawdown_pct, 2)) : ''}`;
    },
  }));
  return card;
}

// ---------- stat strip ----------
function statStrip(d) {
  const s = d.stats, n = s.trade_count || 0;
  return h('div', { class: 'stats' },
    statCard('Net PnL', usd(s.net_profit, { plus: true }), `Gross ${usd(s.gross_pnl, { plus: true })}`, cls(s.net_profit)),
    statCard('Return on capital', pct(s.return_on_capital, 2, true), s.total_capital ? `of ${usd(s.total_capital)} total capital` : 'no capital figure', cls(s.return_on_capital)),
    statCard('Return on allocated', pct(s.return_on_allocated_capital, 2, true), s.allocated_capital ? `of ${usd(s.allocated_capital)} allocated` : 'no allocation figure', cls(s.return_on_allocated_capital)),
    statCard('Win rate', pct(s.win_rate, 1), `${s.wins} wins · ${s.losses} losses`),
    statCard('Profit factor', s.profit_factor == null ? '∞' : num(s.profit_factor), `Expectancy ${usd(s.expectancy, { plus: true })}`),
    statCard('Avg win', usd(s.average_profit), `${pts(s.avg_win_points)} · best ${usd(s.best_trade)}`, 'pos'),
    statCard('Avg loss', usd(s.average_loss), `${pts(s.avg_loss_points)} · worst ${usd(s.worst_trade)}`, 'neg'),
    statCard('Max drawdown', d.equity.max_drawdown_pct != null ? pct(d.equity.max_drawdown_pct) : usd(d.equity.max_drawdown), 'peak to trough', 'neg'),
    statCard('Trades', String(n), `${s.longs} long · ${s.shorts} short · ${s.max_winning_streak}W / ${s.max_losing_streak}L streak`),
    statCard('Points', pts(s.total_points), `avg ${pts(s.avg_points)} per trade`, cls(s.total_points)),
    statCard('Fees & funding', usd(-(s.fees_total || 0) + (s.funding_total || 0), { plus: true }), `Fees ${usd(s.fees_total)} · funding ${usd(s.funding_total, { plus: true })}`));
}

// ---------- per day: calendar + daily bars ----------
function calendarRow(d) {
  const heatHost = h('div'), dayHost = h('div');
  requestAnimationFrame(() => {
    heatmap(heatHost, { days: d.daily });
    barChart(dayHost, { height: 230, data: d.daily.slice(-90).map(x => ({ label: fmtDate(x.date, { noYear: true }), value: x.pnl,
      tip: `<div class="t">${fmtDate(x.date)}</div>${tipRow(x.pnl >= 0 ? GREEN : RED, 'Net PnL', usd(x.pnl, { plus: true }))}${tipRow(null, 'Trades', x.trades)}` })) });
  });
  return h('div', { class: 'grid g2e' },
    h('div', { class: 'card rise' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'PnL calendar'), h('div', { class: 'card-sub' }, 'Each square is a trading day (Mon–Sun) — brighter means a bigger move')),
        h('div', { class: 'legend' }, h('span', { html: `<i style="background:${RED}"></i>Loss` }), h('span', { html: `<i style="background:${GREEN}"></i>Profit` }))),
      heatHost),
    h('div', { class: 'card rise' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Daily PnL'), h('div', { class: 'card-sub' }, `Per trading day${d.daily.length > 90 ? ' · last 90 days with trades' : ''}`))),
      dayHost));
}

// ---------- monthly + weekday + per-strategy ----------
function breakdownRow(d) {
  const monthHost = h('div'), wdHost = h('div');
  const table = h('div', { class: 'table-wrap' }, h('table', {},
    h('thead', {}, h('tr', {}, ['Strategy', 'Net PnL', 'On allocated'].map((c, i) => h('th', { class: i ? 'r' : '' }, c)))),
    h('tbody', {}, d.by_strategy.map(r => h('tr', {},
      h('td', {}, h('span', { class: 'tag' }, r.strategy), h('span', { class: 'sub' }, `${r.trades} trades · win ${pct(r.win_rate, 0)} · ${pts(r.points)}`)),
      h('td', { class: `r num ${cls(r.net_pnl)}` }, usd(r.net_pnl, { plus: true })),
      h('td', { class: `r num ${cls(r.return_on_allocated)}` }, pct(r.return_on_allocated, 2, true)))))));
  requestAnimationFrame(() => {
    barChart(monthHost, { height: 230, data: d.monthly.map(m => ({ label: m.label, value: m.pnl, tip: `<div class="t">${esc(m.label)}</div>${tipRow(m.pnl >= 0 ? GREEN : RED, 'Net PnL', usd(m.pnl, { plus: true }))}${tipRow(null, 'Trades', m.trades)}` })) });
    barChart(wdHost, { height: 230, data: d.weekday.map(w => ({ label: w.label, value: w.pnl, tip: `<div class="t">${w.label}</div>${tipRow(w.pnl >= 0 ? GREEN : RED, 'Net PnL', usd(w.pnl, { plus: true }))}${tipRow(null, 'Trades', w.trades)}` })) });
  });
  return h('div', { class: 'grid g3' },
    h('div', { class: 'card rise' }, h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Monthly PnL'), h('div', { class: 'card-sub' }, 'Net of fees & funding'))), monthHost),
    h('div', { class: 'card rise' }, h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'PnL by weekday'), h('div', { class: 'card-sub' }, 'Crypto trades all seven days'))), wdHost),
    h('div', { class: 'card rise' }, h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'By strategy'), h('div', { class: 'card-sub' }, 'In the selected account and range'))), table));
}

// ---------- trades ----------
function tradesCard(d) {
  const columns = [
    { key: 'exit_time', label: 'Exit', html: r => `${fmtDate(r.trade_date, { shortYear: true })}<span class="sub">${ist(r.exit_time)} IST</span>` },
    { key: 'strategy', label: 'Strategy', html: r => `<span class="tag">${esc(r.strategy)}</span>${r.mode && r.mode !== 'backtest' ? ' ' + modeTag(r.mode) : ''}` },
    { key: 'side', label: 'Trade', html: r => `<b class="${r.side === 'Long' ? 'pos' : 'neg'}">${esc(r.side)}</b> ${esc(r.symbol)}<span class="sub">${r.leverage ? num(r.leverage, 0) + '× · ' : ''}${Math.round(r.size)} contracts</span>` },
    { key: 'entry_price', label: 'Entry', align: 'r', html: r => `${price(r.entry_price)}<span class="sub">${ist(r.entry_time, { date: true })}</span>` },
    { key: 'exit_price', label: 'Exit price', align: 'r', html: r => `${price(r.exit_price)}<span class="sub">SL ${price(r.sl)} · TP ${price(r.tp)}</span>` },
    { key: 'points', label: 'Points', align: 'r', html: r => `<span class="num ${cls(r.points)}">${pts(r.points)}</span>` },
    { key: 'fees', label: 'Fees', align: 'r', sort: r => (r.fees || 0) - (r.funding || 0), html: r => `<span class="num">${usd(r.fees)}</span><span class="sub">funding ${usd(r.funding, { plus: true })}</span>` },
    { key: 'net_pnl', label: 'Net PnL', align: 'r', html: r => `<b class="num ${cls(r.net_pnl)}">${usd(r.net_pnl, { plus: true })}</b><span class="sub ${cls(r.return_on_margin)}">${pct(r.return_on_margin, 1, true)} on margin</span>` },
    { key: 'exit_reason', label: 'Exit reason', cls: 'reason', sort: r => r.exit_reason || '', html: r => `<span title="${esc(r.exit_reason || '')}">${esc(r.exit_reason || '—')}</span>` },
  ];
  return h('div', { class: 'card rise' },
    h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Trades'), h('div', { class: 'card-sub' }, 'Net PnL = gross − fees + funding · points = BTCUSD price points captured · click a header to sort'))),
    dataTable({ columns, rows: d.trades, pageSize: 12, sortKey: 'exit_time', sortDir: -1,
      searchText: r => `${r.symbol} ${r.strategy} ${r.side} ${r.exit_reason || ''} ${r.trade_date}` }));
}
