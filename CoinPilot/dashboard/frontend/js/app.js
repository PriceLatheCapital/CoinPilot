// App shell: sidebar, top bar, hash routing, and the one shared state object every page reads.
import { h, segmented, emptyState } from './ui.js';
import { getJSON } from './api.js';
import { accountLabel, setLabelMode } from './format.js';
import * as overview from './pages/overview.js';
import * as results from './pages/results.js';
import * as accounts from './pages/accounts.js';
import * as risk from './pages/risk.js';
import * as live from './pages/live.js';
import * as soon from './pages/soon.js';

const ic = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const NAV = [
  { id: 'overview', label: 'Overview', icon: ic('<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>') },
  { id: 'results', label: 'Results', icon: ic('<path d="M3 17l5-6 4 4 8-9"/><path d="M3 21h18"/>') },
  { id: 'accounts', label: 'Accounts', icon: ic('<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><circle cx="17" cy="9" r="2.4"/><path d="M16 14.2c2.8.2 5 2.3 5 5.3"/>') },
  { id: 'risk', label: 'Risk & Allocation', icon: ic('<path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6z"/>') },
  { id: 'live', label: 'Live Control', icon: ic('<circle cx="12" cy="12" r="3"/><path d="M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/>') },
  { section: 'Coming next' },
  { id: 'compare', label: 'Compare', soon: true, icon: ic('<path d="M7 4v16M17 4v16"/><path d="M3 9l4-5 4 5M13 15l4 5 4-5"/>') },
  { id: 'manual', label: 'Manual Trading', soon: true, icon: ic('<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 6l3 3"/>') },
];
const TITLES = { overview: 'Overview', results: 'Results', accounts: 'Accounts', compare: 'Compare', live: 'Live Control', risk: 'Risk & Allocation', manual: 'Manual Trading' };
const PAGES = { overview, results, accounts, risk, live };

const DEFAULT = { mode: 'backtest', account: null, strategy: 'all', preset: 'all', start: null, end: null, basis: 'capital', view: 'growth' };
let state = { ...DEFAULT };
try { state = { ...DEFAULT, ...JSON.parse(localStorage.getItem('cp_state') || '{}') }; } catch { /* first visit */ }
let meta = null, renderToken = 0;

const page = () => (location.hash.replace(/^#\/?/, '') || 'overview').split('?')[0];

function normalise() {
  const info = meta?.[state.mode];
  if (!info) return;
  if (info.accounts.length && !info.accounts.includes(state.account)) state.account = info.accounts[0];
  const strategies = info.strategies[state.account] || [];
  if (state.strategy !== 'all' && !strategies.includes(state.strategy)) state.strategy = 'all';
}

const ctx = {
  get state() { return state; },
  get meta() { return meta; },
  setState(patch, goTo) {
    Object.assign(state, patch);
    normalise();
    try { localStorage.setItem('cp_state', JSON.stringify(state)); } catch { /* private mode */ }
    goTo ? ctx.go(goTo) : route();
  },
  async reloadMeta() { try { meta = await getJSON('/api/meta'); normalise(); } catch { /* keep the old one */ } },
  go(p) { if (page() === p) route(); else location.hash = `#/${p}`; },
  token() { return ++renderToken; },
  current(t) { return t === renderToken; },
};

function buildSidebar() {
  const side = document.getElementById('sidebar');
  side.replaceChildren(
    h('div', { class: 'brand' },
      h('div', { class: 'brand-mark', html: '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M4 16l5-6 4 4 7-9"/></svg>' }),
      h('div', {}, h('b', {}, 'CoinPilot'), h('small', {}, `Crypto · ${(meta?.app?.symbols || ['BTCUSD']).join(', ')}`))),
    h('nav', { class: 'nav' }, NAV.map(n => n.section
      ? h('div', { class: 'nav-label' }, n.section)
      : h('a', { href: `#/${n.id}`, 'data-id': n.id, html: `${n.icon}<span>${n.label}</span>${n.soon ? '<em class="soon">Soon</em>' : ''}` }))),
    h('div', { class: 'side-foot', id: 'side-foot' }));
}

function paintChrome(p) {
  setLabelMode(p === 'live' ? 'live' : state.mode);
  document.querySelectorAll('.nav a').forEach(a => a.classList.toggle('active', a.dataset.id === p));
  const info = meta?.[state.mode];
  const foot = document.getElementById('side-foot');
  if (!info) foot.innerHTML = '';
  else if (state.mode === 'live') {
    foot.innerHTML = `<b>Live data</b> · Delta<br>${info.available
      ? `${info.accounts.length} book${info.accounts.length === 1 ? '' : 's'}${info.accounts.length ? ': ' + info.accounts.map(a => accountLabel(a)).join(', ') : ''}`
      : 'engine has not run yet'}`;
  } else {
    foot.innerHTML = `<b>Backtest data</b><br>${info.available ? `${info.runs.length} saved run${info.runs.length === 1 ? '' : 's'} · ${info.accounts.length} account${info.accounts.length === 1 ? '' : 's'}` : 'no saved runs yet'}`;
  }
  const crumb = p === 'live' ? "Live engine · Delta Exchange · 24/7"
    : p === 'risk' ? 'Applies to backtests and live alike'
    : state.mode === 'live' ? 'Live results · signal / paper / live books' : 'Backtest results · saved runs';
  document.getElementById('topbar').replaceChildren(
    h('h1', {}, TITLES[p] || 'CoinPilot'),
    h('span', { class: 'crumb' }, crumb),
    h('div', { class: 'spacer' }),
    segmented([{ value: 'backtest', label: 'Backtest', dot: true }, { value: 'live', label: 'Live', dot: true }], state.mode, v => ctx.setState({ mode: v }), 'live'));
}

async function route() {
  const p = page();
  paintChrome(p);
  const view = document.getElementById('view');
  view.classList.remove('still');
  tipsOff();
  document.querySelectorAll('.savebar').forEach(n => n.remove());
  try {
    if (PAGES[p]) await PAGES[p].render(view, ctx);
    else if (soon.SOON[p]) soon.render(view, ctx, p);
    else location.hash = '#/overview';
  } catch (e) {
    console.error(e);
    view.replaceChildren(emptyState('Something went wrong drawing this page', String(e.message || e)));
  }
}
const tipsOff = () => document.querySelectorAll('.tt').forEach(t => { t.style.opacity = 0; });

async function boot() {
  try { meta = await getJSON('/api/meta'); }
  catch (e) { buildSidebar(); document.getElementById('view').replaceChildren(emptyState('Cannot reach the dashboard server', String(e.message))); return; }
  buildSidebar();
  normalise();
  addEventListener('hashchange', route);
  route();
}
boot();
