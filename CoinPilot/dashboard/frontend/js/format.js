// Formatting. Money is USD (Delta India settles in USD), signed with a real minus.
// Prices and stop/target distances are BTCUSD points. Times show in IST.

export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const bad = v => v == null || v === '' || Number.isNaN(Number(v));

export function usd(v, o = {}) {
  if (bad(v)) return '—';
  v = Number(v);
  const sign = v < 0 ? '−' : (o.plus && v > 0 ? '+' : '');
  const a = Math.abs(v);
  let s;
  if (o.full) s = a.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  else if (a >= 1e6) s = (a / 1e6).toFixed(2) + 'M';
  else if (a >= 1e4) s = (a / 1e3).toFixed(1) + 'K';
  else if (a >= 100) s = Math.round(a).toLocaleString('en-US');
  else s = a.toFixed(2);
  return `${sign}$${s}`;
}

export const pct = (v, d = 2, plus = false) =>
  bad(v) ? '—' : `${v < 0 ? '−' : (plus && v > 0 ? '+' : '')}${Math.abs(v * 100).toFixed(d)}%`;

export const num = (v, d = 2) => (bad(v) ? '—' : Number(v).toFixed(d));
export const int = v => (bad(v) ? '—' : Math.round(Number(v)).toLocaleString('en-US'));
export const price = v => (bad(v) ? '—' : Number(v).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
export const pts = (v, plus = true) => (bad(v) ? '—' : `${v < 0 ? '−' : (plus && v > 0 ? '+' : '')}${Math.abs(Math.round(v)).toLocaleString('en-US')} pts`);
export const cls = v => (v > 0 ? 'pos' : v < 0 ? 'neg' : '');

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const parseISO = iso => { const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number); return new Date(Date.UTC(y, m - 1, d)); };
export const dayMs = iso => parseISO(iso).getTime();
export function fmtDate(iso, o = {}) {
  if (!iso) return '—';
  const d = parseISO(iso);
  const base = `${String(d.getUTCDate()).padStart(2, '0')} ${MON[d.getUTCMonth()]}`;
  return o.noYear ? base : `${base} ${o.shortYear ? "'" + String(d.getUTCFullYear()).slice(2) : d.getUTCFullYear()}`;
}
export const monthLabel = ms => { const d = new Date(ms); return `${MON[d.getUTCMonth()]} ${String(d.getUTCFullYear()).slice(2)}`; };
export const dayLabel = ms => { const d = new Date(ms); return `${String(d.getUTCDate()).padStart(2, '0')} ${MON[d.getUTCMonth()]}`; };
export const fullDay = ms => { const d = new Date(ms); return `${String(d.getUTCDate()).padStart(2, '0')} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };

// ISO timestamps (UTC in the store) shown in IST
const IST = { timeZone: 'Asia/Kolkata', hour12: false };
export function ist(iso, o = {}) {
  if (!iso || iso === 'None') return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return esc(iso);
  const opt = { ...IST, hour: '2-digit', minute: '2-digit' };
  if (o.seconds) opt.second = '2-digit';
  if (o.date) Object.assign(opt, { day: '2-digit', month: 'short' });
  return d.toLocaleString('en-GB', opt);
}
export const ago = s => (bad(s) ? '—' : s < 90 ? `${Math.round(s)}s ago` : s < 5400 ? `${Math.round(s / 60)}m ago` : s < 172800 ? `${(s / 3600).toFixed(1)}h ago` : `${Math.round(s / 86400)}d ago`);

export const initial = s => (s || '?').slice(0, 1).toUpperCase();
const COLORS = ['#7f8cff', '#3cc8ff', '#22d39a', '#f5b94a', '#ff7ab6', '#b58cff'];
export const colorFor = s => COLORS[[...String(s)].reduce((a, c) => a + c.charCodeAt(0), 0) % COLORS.length];

// Book / account labels
// Live books get friendly names; backtest accounts keep their own ids.
export const ACCOUNT_LABEL = { signals: 'Signals', master_paper: 'Paper · testnet', master: 'Master · live' };
let labelMode = 'backtest';
export const setLabelMode = m => { labelMode = m; };
export const accountLabel = (a, mode = labelMode) => (mode === 'live' ? ACCOUNT_LABEL[a] || a : a === 'master' ? 'Master account' : a);
export const modeTag = mode => mode ? `<span class="tag mode-${esc(mode)}">${esc(String(mode).toUpperCase())}</span>` : '';
