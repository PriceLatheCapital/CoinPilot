// Accounts: how each account grew, side by side, and what each strategy did inside it.
import { h, chips, field, emptyState, skeleton, dataTable } from '../ui.js';
import { lineChart, tipRow } from '../charts.js';
import { usd, pct, cls, esc, dayMs, fullDay, colorFor, pts, accountLabel } from '../format.js';
import { getJSON, query } from '../api.js';
import { unavailable, noTrades } from './results.js';

const PRESETS = [{ value: '1m', label: '1M' }, { value: '3m', label: '3M' }, { value: '6m', label: '6M' }, { value: '1y', label: '1Y' }, { value: 'ytd', label: 'YTD' }, { value: 'all', label: 'All' }];

export async function render(host, ctx) {
  const { state, meta } = ctx;
  const info = meta[state.mode];
  host.replaceChildren();
  if (!info.available) { host.append(unavailable(info, state.mode)); return; }
  if (!info.accounts.length) { host.append(noTrades(state.mode)); return; }

  const preset = state.preset === 'custom' ? 'all' : state.preset;
  host.append(h('div', { class: 'card filters rise' }, field('Range', chips(PRESETS, preset, v => ctx.setState({ preset: v })))));
  const body = h('div');
  host.append(body);
  body.append(skeleton(380));

  const token = ctx.token();
  let a;
  try { a = await getJSON('/api/accounts?' + query({ mode: state.mode, preset, basis: 'capital' })); }
  catch (e) { body.replaceChildren(emptyState('Could not load accounts', e.message)); return; }
  if (!ctx.current(token)) return;

  const hidden = new Set();
  const chartHost = h('div', { style: 'min-height:340px' });
  const legend = h('div', { class: 'legend' });
  const series = a.accounts.map(c => ({
    name: c.account, label: accountLabel(c.account), color: colorFor(c.account), step: true, area: false,
    data: c.series.filter(p => p.growth_pct != null).map(p => ({ t: dayMs(p.date), v: p.growth_pct, raw: p })),
  }));
  const base = name => a.accounts.find(c => c.account === name).base_capital || 0;
  const redraw = () => lineChart(chartHost, {
    series: series.map(s => ({ ...s, hidden: hidden.has(s.name) })), height: 340, includeZero: true, marginLeft: 56,
    yFmt: v => pct(v, 1),
    tooltip: (t, rows) => `<div class="t">${fullDay(t)}</div>` + rows.map(({ s, p }) => tipRow(s.color, s.label, `${pct(p.v, 2, true)} · ${usd(p.raw.equity - base(s.name), { plus: true })}`)).join(''),
  });
  const drawLegend = () => legend.replaceChildren(...series.map(s => h('span', {
    class: 'toggle' + (hidden.has(s.name) ? ' off' : ''), html: `<i style="background:${s.color}"></i>${esc(s.label)}`,
    onclick: () => { hidden.has(s.name) ? hidden.delete(s.name) : hidden.add(s.name); drawLegend(); redraw(); } })));
  drawLegend();

  const rows = a.accounts.flatMap(c => c.strategies.map(s => ({ ...s, account: c.account, base: c.base_capital })));
  const columns = [
    { key: 'account', label: 'Account', html: r => `<b>${esc(accountLabel(r.account))}</b>` },
    { key: 'strategy', label: 'Strategy', html: r => `<span class="tag">${esc(r.strategy)}</span>` },
    { key: 'trades', label: 'Trades', align: 'r', html: r => `<span class="num">${r.trades}</span>` },
    { key: 'net_pnl', label: 'Net PnL', align: 'r', html: r => `<b class="num ${cls(r.net_pnl)}">${usd(r.net_pnl, { plus: true })}</b>` },
    { key: 'win_rate', label: 'Win rate', align: 'r', html: r => `<span class="num">${pct(r.win_rate, 0)}</span>` },
    { key: 'points', label: 'Points', align: 'r', html: r => `<span class="num ${cls(r.points)}">${pts(r.points)}</span>` },
    { key: 'fees', label: 'Fees', align: 'r', html: r => `<span class="num">${usd(r.fees)}</span>` },
    { key: 'return_on_allocated', label: 'On allocated', align: 'r', html: r => `<span class="num ${cls(r.return_on_allocated)}">${pct(r.return_on_allocated, 2, true)}</span>` },
    { key: 'return_on_capital', label: 'On capital', align: 'r', html: r => `<span class="num ${cls(r.return_on_capital)}">${pct(r.return_on_capital, 2, true)}</span>` },
  ];

  const noBase = a.accounts.filter(c => !c.base_capital).map(c => accountLabel(c.account));
  body.replaceChildren(
    h('div', { class: 'card rise', style: 'margin-bottom:18px' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Account growth, side by side'),
        h('div', { class: 'card-sub' }, 'Cumulative net PnL as % of each account’s total capital — click a name to show or hide it'
          + (noBase.length ? ` · no capital figure for ${noBase.join(', ')}` : ''))), legend),
      chartHost),
    h('div', { class: 'card rise' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Accounts × strategies'), h('div', { class: 'card-sub' }, 'How many trades each strategy took in each account, and what they earned'))),
      dataTable({ columns, rows, pageSize: 12, sortKey: 'net_pnl', sortDir: -1, unit: 'rows' })));
  requestAnimationFrame(redraw);
}
