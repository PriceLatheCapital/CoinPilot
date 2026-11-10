// Hand-built SVG charts: line/area (growth), calendar heatmap, bars, sparkline.
// No dependencies, so the dashboard works offline. Every chart redraws itself on resize.
import { monthLabel, dayLabel, fullDay, usd, esc } from './format.js';

const NS = 'http://www.w3.org/2000/svg';
const S = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
};
const GREEN = '#22d39a', RED = '#ff5d78';
let uid = 0;

// ---------- shared tooltip ----------
let ttEl;
function tip() {
  if (!ttEl) { ttEl = document.createElement('div'); ttEl.className = 'tt'; document.body.appendChild(ttEl); }
  return ttEl;
}
function showTip(html, x, y) {
  const t = tip();
  t.innerHTML = html; t.style.opacity = 1;
  const w = t.offsetWidth, hgt = t.offsetHeight;
  let left = x + 16, top = y - hgt - 14;
  if (left + w > innerWidth - 10) left = x - w - 16;
  if (top < 10) top = y + 18;
  t.style.transform = `translate(${left}px,${top}px)`;
}
const hideTip = () => { if (ttEl) ttEl.style.opacity = 0; };
export const tipRow = (color, name, value) => `<div class="row"><span>${color ? `<i style="background:${color}"></i>` : ''}${esc(name)}</span><b class="num">${value}</b></div>`;

// ---------- helpers ----------
function niceTicks(min, max, n = 5) {
  if (min === max) { const p = Math.abs(min) || 1; min -= p * 0.05; max += p * 0.05; }
  const step0 = (max - min) / (n - 1);
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const norm = step0 / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}

// Redraw on resize, once per host.
function responsive(host, draw) {
  host._draw = draw;
  if (!host._ro) {
    let raf;
    host._ro = new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => host.isConnected && host._draw()); });
    host._ro.observe(host);
  }
  draw();
}

// ======================================================================
// Line / area chart.  series: [{name,color,data:[{t(ms),v}], step?, area?}]
// ======================================================================
export function lineChart(host, o) {
  responsive(host, () => {
    host.innerHTML = '';
    const W = host.clientWidth || 640, H = o.height || 320;
    const m = { l: o.marginLeft ?? 62, r: 20, t: 16, b: 30 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const series = o.series.filter(s => !s.hidden && s.data.length);
    const wrap = document.createElement('div');
    wrap.style.position = 'relative';
    host.appendChild(wrap);
    const svg = S('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` });
    wrap.appendChild(svg);
    if (!series.length) return;

    const all = series.flatMap(s => s.data);
    let tmin = Math.min(...all.map(d => d.t)), tmax = Math.max(...all.map(d => d.t));
    if (tmin === tmax) { tmin -= 864e5; tmax += 864e5; }
    let vmin = Math.min(...all.map(d => d.v)), vmax = Math.max(...all.map(d => d.v));
    if (o.includeZero) { vmin = Math.min(vmin, 0); vmax = Math.max(vmax, 0); }
    const ticks = niceTicks(vmin, vmax, 5);
    const y0 = ticks[0], y1 = ticks[ticks.length - 1];
    const X = t => m.l + (t - tmin) / (tmax - tmin) * iw;
    const Y = v => m.t + (1 - (v - y0) / (y1 - y0)) * ih;
    const yFmt = o.yFmt || (v => String(v));

    const defs = S('defs', {}, svg);
    ticks.forEach(v => {
      const y = Y(v);
      S('line', { x1: m.l, x2: W - m.r, y1: y, y2: y, stroke: v === 0 && o.includeZero ? '#33405a' : '#1b2331', 'stroke-width': 1 }, svg);
      const t = S('text', { x: m.l - 10, y: y + 4, 'text-anchor': 'end', class: 'ax' }, svg);
      t.textContent = yFmt(v);
    });
    const span = (tmax - tmin) / 864e5;
    const nx = Math.max(2, Math.min(7, Math.floor(iw / 120)));
    for (let i = 0; i < nx; i++) {
      const t = tmin + (tmax - tmin) * i / (nx - 1);
      const lab = S('text', { x: X(t), y: H - 8, 'text-anchor': i === 0 ? 'start' : i === nx - 1 ? 'end' : 'middle', class: 'ax' }, svg);
      lab.textContent = span > 60 ? monthLabel(t) : dayLabel(t);
    }

    const path = (d, step) => {
      let p = `M${X(d[0].t)} ${Y(d[0].v)}`;
      for (let i = 1; i < d.length; i++) p += step ? `L${X(d[i].t)} ${Y(d[i - 1].v)}L${X(d[i].t)} ${Y(d[i].v)}` : `L${X(d[i].t)} ${Y(d[i].v)}`;
      return p;
    };
    series.forEach(s => {
      const d = [...s.data].sort((a, b) => a.t - b.t);
      s._d = d;
      const line = path(d, s.step);
      if (s.area !== false) {
        const id = `ag${++uid}`;
        const g = S('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
        S('stop', { offset: '0%', 'stop-color': s.color, 'stop-opacity': 0.32 }, g);
        S('stop', { offset: '100%', 'stop-color': s.color, 'stop-opacity': 0 }, g);
        S('path', { d: `${line}L${X(d[d.length - 1].t)} ${Y(y0)}L${X(d[0].t)} ${Y(y0)}Z`, fill: `url(#${id})` }, svg);
      }
      S('path', { d: line, fill: 'none', stroke: s.color, 'stroke-width': 2.4, 'stroke-linejoin': 'round', 'stroke-linecap': 'round',
        style: `filter:drop-shadow(0 0 7px ${s.color}66)` }, svg);
      if (d.length <= 80) d.forEach(p => S('circle', { cx: X(p.t), cy: Y(p.v), r: 3.4, fill: s.color, stroke: '#0e131c', 'stroke-width': 1.6 }, svg));
    });

    // hover
    const cross = S('line', { y1: m.t, y2: m.t + ih, stroke: '#4a5876', 'stroke-dasharray': '3 4', opacity: 0 }, svg);
    const marks = series.map(s => S('circle', { r: 5.2, fill: s.color, stroke: '#fff', 'stroke-width': 1.6, opacity: 0 }, svg));
    const hit = S('rect', { x: m.l, y: m.t, width: iw, height: ih, fill: 'transparent' }, svg);
    const at = (s, t) => {                      // value held / nearest at time t
      const d = s._d;
      if (s.step) { let p = d[0]; for (const q of d) { if (q.t <= t) p = q; else break; } return p; }
      return d.reduce((b, q) => (Math.abs(q.t - t) < Math.abs(b.t - t) ? q : b), d[0]);
    };
    hit.addEventListener('mousemove', e => {
      const r = svg.getBoundingClientRect();
      const px = Math.min(Math.max(e.clientX - r.left, m.l), m.l + iw);
      const t = tmin + (px - m.l) / iw * (tmax - tmin);
      cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.setAttribute('opacity', 1);
      const rows = series.map((s, i) => {
        const p = at(s, t);
        marks[i].setAttribute('cx', s.step ? px : X(p.t)); marks[i].setAttribute('cy', Y(p.v)); marks[i].setAttribute('opacity', 1);
        return { s, p };
      });
      const html = o.tooltip ? o.tooltip(t, rows) : `<div class="t">${fullDay(t)}</div>` + rows.map(({ s, p }) => tipRow(s.color, s.name, yFmt(p.v))).join('');
      showTip(html, e.clientX, e.clientY);
    });
    hit.addEventListener('mouseleave', () => { cross.setAttribute('opacity', 0); marks.forEach(mk => mk.setAttribute('opacity', 0)); hideTip(); });
  });
}

// ======================================================================
// Bar chart.  data: [{label, value, tip?}]
// ======================================================================
export function barChart(host, o) {
  responsive(host, () => {
    host.innerHTML = '';
    const W = host.clientWidth || 400, H = o.height || 240;
    const m = { l: o.marginLeft ?? 56, r: 8, t: 10, b: 28 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const svg = S('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` });
    host.appendChild(svg);
    const data = o.data;
    if (!data.length) return;
    const vals = data.map(d => d.value);
    const ticks = niceTicks(Math.min(0, ...vals), Math.max(0, ...vals), 5);
    const y0 = ticks[0], y1 = ticks[ticks.length - 1];
    const Y = v => m.t + (1 - (v - y0) / (y1 - y0)) * ih;
    const fmt = o.yFmt || (v => usd(v));
    ticks.forEach(v => {
      S('line', { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: v === 0 ? '#3a4863' : '#1b2331' }, svg);
      S('text', { x: m.l - 9, y: Y(v) + 4, 'text-anchor': 'end', class: 'ax' }, svg).textContent = fmt(v);
    });
    const band = iw / data.length, bw = Math.min(band * 0.6, 44);
    const every = Math.ceil(data.length / Math.max(1, Math.floor(iw / 52)));
    data.forEach((d, i) => {
      const cx = m.l + band * i + band / 2;
      const up = d.value >= 0, top = up ? Y(d.value) : Y(0), hgt = Math.max(Math.abs(Y(d.value) - Y(0)), d.value === 0 ? 0 : 2);
      const col = up ? GREEN : RED;
      const bar = S('rect', { x: cx - bw / 2, y: top, width: bw, height: hgt, rx: 4, fill: col, opacity: d.value === 0 ? 0 : 0.88 }, svg);
      if (i % every === 0) S('text', { x: cx, y: H - 8, 'text-anchor': 'middle', class: 'ax' }, svg).textContent = d.label;
      const hit = S('rect', { x: cx - band / 2, y: m.t, width: band, height: ih, fill: 'transparent' }, svg);
      hit.addEventListener('mousemove', e => { bar.setAttribute('opacity', 1); showTip(d.tip || `<div class="t">${esc(d.label)}</div>${tipRow(col, 'Net PnL', fmt(d.value))}`, e.clientX, e.clientY); });
      hit.addEventListener('mouseleave', () => { bar.setAttribute('opacity', d.value === 0 ? 0 : 0.88); hideTip(); });
    });
  });
}

// ======================================================================
// Calendar heatmap (weeks across, Mon-Sun down -- crypto trades every day).  days: [{date:'YYYY-MM-DD', pnl, trades}]
// ======================================================================
export function heatmap(host, o) {
  responsive(host, () => {
    host.innerHTML = '';
    const days = o.days;
    if (!days.length) return;
    const byDate = new Map(days.map(d => [d.date, d]));
    const ms = iso => { const [y, mo, d] = iso.split('-').map(Number); return Date.UTC(y, mo - 1, d); };
    const first = new Date(Math.min(...days.map(d => ms(d.date))));
    const last = new Date(Math.max(...days.map(d => ms(d.date))));
    // pad out to whole Monday-start weeks, and to at least ~3 months so a sparse run still reads as a calendar
    const start = new Date(first); start.setUTCDate(start.getUTCDate() - ((start.getUTCDay() + 6) % 7));
    const end = new Date(last); end.setUTCDate(end.getUTCDate() + (6 - ((end.getUTCDay() + 6) % 7)));
    const weeks = Math.max(14, Math.round((end - start) / (7 * 864e5)) + 1);   // never thinner than ~a quarter, so a short run still reads as a calendar

    const W = host.clientWidth || 600, gap = 3, left = 34, topPad = 22;
    const cell = Math.max(7, Math.min(22, Math.floor((W - left - 4) / weeks) - gap));
    const width = left + weeks * (cell + gap), height = topPad + 7 * (cell + gap) + 4;
    const maxAbs = Math.max(...days.map(d => Math.abs(d.pnl || 0)), 1);

    const scroll = document.createElement('div'); scroll.className = 'heat-scroll'; host.appendChild(scroll);
    const svg = S('svg', { width, height, viewBox: `0 0 ${width} ${height}` }); scroll.appendChild(svg);
    ['Mon', '', 'Wed', '', 'Fri', '', 'Sun'].forEach((l, r) => l && (S('text', { x: 0, y: topPad + r * (cell + gap) + cell * 0.72, class: 'ax' }, svg).textContent = l));

    let lastMonth = -1;
    for (let w = 0; w < weeks; w++) {
      for (let r = 0; r < 7; r++) {
        const d = new Date(start.getTime() + (w * 7 + r) * 864e5);
        const iso = d.toISOString().slice(0, 10);
        const x = left + w * (cell + gap), y = topPad + r * (cell + gap);
        if (r === 0 && d.getUTCMonth() !== lastMonth && d >= new Date(first.getTime() - 7 * 864e5)) {
          lastMonth = d.getUTCMonth();
          S('text', { x, y: 12, class: 'ax' }, svg).textContent = monthLabel(d.getTime());
        }
        const rec = byDate.get(iso);
        let fill = 'rgba(255,255,255,0.045)', stroke = 'none';
        if (rec) {
          const a = 0.28 + 0.72 * Math.sqrt(Math.min(1, Math.abs(rec.pnl) / maxAbs));
          fill = rec.pnl >= 0 ? `rgba(34,211,154,${a})` : `rgba(255,93,120,${a})`;
        }
        if (d < first || d > last) fill = 'rgba(255,255,255,0.02)';
        const rect = S('rect', { x, y, width: cell, height: cell, rx: Math.min(4, cell / 3), fill, stroke }, svg);
        if (rec) {
          rect.style.cursor = 'pointer';
          rect.addEventListener('mousemove', e => {
            rect.setAttribute('stroke', '#fff'); rect.setAttribute('stroke-width', 1.4);
            showTip(`<div class="t">${fullDay(d.getTime())}</div>${tipRow(rec.pnl >= 0 ? GREEN : RED, 'Net PnL', usd(rec.pnl, { plus: true }))}${tipRow(null, 'Trades', rec.trades)}`, e.clientX, e.clientY);
          });
          rect.addEventListener('mouseleave', () => { rect.setAttribute('stroke', 'none'); hideTip(); });
        }
      }
    }
  });
}

// ======================================================================
// Sparkline.  pts: [{t, v}]
// ======================================================================
export function sparkline(host, pts, o = {}) {
  responsive(host, () => {
    host.innerHTML = '';
    const W = host.clientWidth || 200, H = o.height || 46;
    const svg = S('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` });
    host.appendChild(svg);
    if (pts.length < 2) return;
    const d = [...pts].sort((a, b) => a.t - b.t);
    const color = o.color || ((d[d.length - 1].v >= d[0].v) ? GREEN : RED);
    const tmin = d[0].t, tmax = d[d.length - 1].t || 1;
    const vmin = Math.min(...d.map(p => p.v)), vmax = Math.max(...d.map(p => p.v));
    const X = t => 2 + (t - tmin) / ((tmax - tmin) || 1) * (W - 4);
    const Y = v => 4 + (1 - (v - vmin) / ((vmax - vmin) || 1)) * (H - 8);
    let p = `M${X(d[0].t)} ${Y(d[0].v)}`;
    for (let i = 1; i < d.length; i++) p += `L${X(d[i].t)} ${Y(d[i - 1].v)}L${X(d[i].t)} ${Y(d[i].v)}`;
    const id = `sp${++uid}`;
    const defs = S('defs', {}, svg), g = S('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    S('stop', { offset: '0%', 'stop-color': color, 'stop-opacity': 0.3 }, g);
    S('stop', { offset: '100%', 'stop-color': color, 'stop-opacity': 0 }, g);
    S('path', { d: `${p}L${X(tmax)} ${H}L${X(tmin)} ${H}Z`, fill: `url(#${id})` }, svg);
    S('path', { d: p, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'round' }, svg);
  });
}
