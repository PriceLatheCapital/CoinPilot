// Pages that are planned but not built yet. They say what they will do, so the structure is visible now.
import { h } from '../ui.js';

export const SOON = {
  compare: {
    title: 'Compare', blurb: 'Backtest vs paper vs live, net results only.',
    items: [['Overlaid growth curves', 'one strategy: backtest, Delta testnet (paper) and production (live) on one chart'],
            ['Trade-by-trade match', 'matched on strategy + signal bar + side'],
            ['Drift', 'entry/exit price and net result gap — how far real fills sit from the fee and slippage assumptions']],
    needs: 'Needs paper or live trades to exist first.',
  },
  manual: {
    title: 'Manual Trading', blurb: 'Place, protect and close a BTCUSD trade across accounts.',
    items: [['One ticket, any account or all', 'sized per account from its own risk settings (risk per trade, max leverage)'],
            ['Stop / target in points', 'sent as a Delta bracket so the exchange holds the stop'],
            ['Close in all accounts', 'one button']],
    needs: 'Later stage. Until then, hand-opened Delta positions show read-only on Live Control.',
  },
};

export function render(host, ctx, key) {
  const s = SOON[key];
  host.replaceChildren(h('div', { class: 'card empty rise', style: 'max-width:760px;margin:30px auto' },
    h('div', { class: 'ic', html: '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#9aa5ff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>' }),
    h('h2', {}, `${s.title} — coming next`), h('div', {}, s.blurb),
    h('div', { class: 'roadmap' }, s.items.map(([a, b]) => h('div', {}, h('span', { style: 'color:var(--accent)' }, '◆'), h('div', {}, h('b', {}, a), h('div', { class: 'muted' }, b))))),
    h('div', { class: 'faint', style: 'margin-top:16px;font-size:12.5px' }, s.needs)));
}
