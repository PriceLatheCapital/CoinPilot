// Overview: every account at a glance, latest trades, and where the data comes from.
import { h, emptyState, skeleton, statCard } from '../ui.js';
import { sparkline } from '../charts.js';
import { usd, pct, cls, esc, dayMs, fmtDate, initial, colorFor, price, pts, accountLabel, ist } from '../format.js';
import { getJSON, query } from '../api.js';
import { unavailable, noTrades } from './results.js';

export async function render(host, ctx) {
  const { state, meta } = ctx;
  const info = meta[state.mode];
  host.replaceChildren();
  if (!info.available) { host.append(unavailable(info, state.mode)); return; }
  if (!info.accounts.length) { host.append(noTrades(state.mode)); return; }

  const allStrategies = [...new Set(Object.values(info.strategies).flat())];
  host.append(h('div', { class: 'stats' },
    statCard('Accounts', String(info.accounts.length), info.accounts.map(a => accountLabel(a)).join(' · ')),
    statCard('Strategies', String(allStrategies.length), allStrategies.join(' · ')),
    statCard('Data window', info.date_from ? `${fmtDate(info.date_from, { shortYear: true })}` : '—', info.date_to ? `to ${fmtDate(info.date_to, { shortYear: true })}` : ''),
    statCard('Saved runs', String(info.runs.length), state.mode === 'live' ? 'live trades come from live.db' : 'backtest runs on disk')));

  const grid = h('div', { class: 'grid', style: 'grid-template-columns:repeat(auto-fill,minmax(330px,1fr))' }, skeleton(190), skeleton(190));
  host.append(h('div', { class: 'card-head', style: 'margin:6px 2px 12px' }, h('div', { class: 'grow' }, h('h3', { style: 'font-size:15px;color:var(--text)' }, 'Accounts'), h('div', { class: 'card-sub' }, 'Growth on total capital · click one to open its results'))), grid);

  const token = ctx.token();
  let a;
  try { a = await getJSON('/api/accounts?' + query({ mode: state.mode, preset: 'all', basis: 'capital' })); }
  catch (e) { grid.replaceChildren(emptyState('Could not load accounts', e.message)); return; }
  if (!ctx.current(token)) return;

  grid.replaceChildren(...a.accounts.map(c => {
    const spark = h('div', { style: 'height:50px;margin:10px -4px 0' });
    const col = colorFor(c.account);
    const card = h('div', { class: 'card acct rise', onclick: () => { ctx.setState({ account: c.account, strategy: 'all', preset: 'all' }, 'results'); } },
      h('div', { style: 'display:flex;align-items:center;gap:12px' },
        h('div', { class: 'avatar', style: `background:linear-gradient(135deg,${col},${col}99)` }, initial(c.account)),
        h('div', { style: 'flex:1;min-width:0' }, h('div', { class: 'name' }, accountLabel(c.account)),
          h('div', { class: 'card-sub', style: 'margin:0' }, c.strategies.map(s => s.strategy).join(' · ') || '—')),
        h('span', { class: 'pill' }, state.mode === 'live' ? (c.account === 'signals' ? 'no orders' : c.account === 'master_paper' ? 'testnet' : 'real') : 'backtest')),
      h('div', { class: `big num ${cls(c.growth_pct)}` }, pct(c.growth_pct, 2, true)),
      h('div', { class: 'card-sub', style: 'margin:0' }, `${usd(c.net_pnl, { plus: true })} net on ${usd(c.base_capital)} capital`),
      spark,
      h('div', { class: 'meta' },
        h('div', {}, 'Trades', h('b', { class: 'num' }, c.trades)),
        h('div', {}, 'Win rate', h('b', { class: 'num' }, pct(c.win_rate, 0))),
        h('div', {}, 'Max drawdown', h('b', { class: 'num neg' }, pct(c.max_drawdown_pct, 2)))));
    requestAnimationFrame(() => sparkline(spark, c.series.filter(p => p.growth_pct != null).map(p => ({ t: dayMs(p.date), v: p.growth_pct }))));
    return card;
  }));

  // latest trades for the selected account + saved runs
  let r;
  try { r = await getJSON('/api/results?' + query({ mode: state.mode, account: state.account, strategy: 'all', preset: 'all' })); } catch { return; }
  if (!ctx.current(token)) return;
  const latest = (r.trades || []).slice(0, 7);
  const runs = info.runs || [];
  host.append(h('div', { class: 'grid g2', style: 'margin-top:8px' },
    h('div', { class: 'card rise' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, `Latest trades · ${accountLabel(state.account)}`), h('div', { class: 'card-sub' }, 'Most recent closed trades, net of fees and funding')),
        h('button', { class: 'chip', onclick: () => ctx.go('results') }, 'All results →')),
      latest.length ? h('div', { class: 'table-wrap' }, h('table', {},
        h('thead', {}, h('tr', {}, ['Exit', 'Trade', 'Entry', 'Exit price', 'Points', 'Net PnL'].map((c, i) => h('th', { class: i > 1 ? 'r' : '' }, c)))),
        h('tbody', {}, latest.map(t => h('tr', {},
          h('td', { html: `${fmtDate(t.trade_date, { shortYear: true })}<span class="sub">${ist(t.exit_time)} IST</span>` }),
          h('td', { html: `<b class="${t.side === 'Long' ? 'pos' : 'neg'}">${esc(t.side)}</b> ${esc(t.symbol)}<span class="sub">${esc(t.strategy)} · ${esc(t.exit_reason || '')}</span>` }),
          h('td', { class: 'r num' }, price(t.entry_price)), h('td', { class: 'r num' }, price(t.exit_price)),
          h('td', { class: `r num ${cls(t.points)}` }, pts(t.points)),
          h('td', { class: `r num ${cls(t.net_pnl)}`, html: `<b>${usd(t.net_pnl, { plus: true })}</b><span class="sub ${cls(t.return_on_margin)}">${pct(t.return_on_margin, 1, true)} on margin</span>` }))))))
        : h('div', { class: 'muted', style: 'padding:14px 2px' }, 'No closed trades yet.')),
    h('div', { class: 'card rise' },
      h('div', { class: 'card-head' }, h('div', { class: 'grow' }, h('h3', {}, 'Saved runs'), h('div', { class: 'card-sub' }, state.mode === 'live' ? 'Live trades are read from live_data/live.db' : 'Backtest runs on disk — the newest run per strategy is shown'))),
      runs.length ? h('div', { class: 'table-wrap' }, h('table', {},
        h('thead', {}, h('tr', {}, ['Account', 'Period', 'Trades', 'Capital', 'Saved'].map((c, i) => h('th', { class: i === 2 || i === 3 ? 'r' : '' }, c)))),
        h('tbody', {}, runs.map(x => h('tr', {},
          h('td', {}, h('span', { class: 'tag' }, x.account), h('span', { class: 'sub' }, x.strategy + (x.label ? ` · ${x.label}` : ''))),
          h('td', { class: 'num' }, `${fmtDate(x.start, { shortYear: true })} → ${fmtDate(x.end, { shortYear: true })}`),
          h('td', { class: 'r num' }, x.trades),
          h('td', { class: 'r num' }, usd(x.total_capital)),
          h('td', { class: 'muted' }, esc((x.generated_at || '').slice(0, 16).replace('T', ' '))))))))
        : h('div', { class: 'muted', style: 'padding:14px 2px' }, state.mode === 'live' ? 'Not applicable in Live mode.' : 'No saved runs yet.'))));
}
