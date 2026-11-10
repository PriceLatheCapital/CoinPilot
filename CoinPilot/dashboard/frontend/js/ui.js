// Small DOM helpers -- no framework, no build step.
import { esc } from './format.js';

export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === 'class') el.className = v;
    else if (k === 'html') el.innerHTML = v;
    else if (k.startsWith('on')) { if (v) el.addEventListener(k.slice(2).toLowerCase(), v); }
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}

export function segmented(options, value, onChange, cls = '') {
  const wrap = h('div', { class: `seg ${cls}` });
  options.forEach(o => {
    const opt = typeof o === 'string' ? { value: o, label: o } : o;
    wrap.append(h('button', {
      'data-v': opt.value, class: opt.value === value ? 'on' : '', onclick: () => onChange(opt.value),
      html: (opt.dot ? '<span class="dot"></span>' : '') + esc(opt.label),
    }));
  });
  return wrap;
}

export function chips(options, value, onChange) {
  const wrap = h('div', { class: 'chips' });
  options.forEach(o => wrap.append(h('button', { class: 'chip' + (o.value === value ? ' on' : ''), onclick: () => onChange(o.value) }, o.label)));
  return wrap;
}

export const field = (label, control) => h('div', { class: 'field' }, h('label', {}, label), control);

const CHART_ICON = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#9aa5ff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 17l5-6 4 4 8-9"/><path d="M3 21h18"/></svg>';

export function emptyState(title, text, icon = CHART_ICON) {
  return h('div', { class: 'card empty rise' },
    h('div', { class: 'ic', html: icon }), h('h2', {}, title), h('div', {}, text));
}

export const skeleton = (height = 120) => h('div', { class: 'skel', style: `height:${height}px` });

export function statCard(label, value, sub = '', valueCls = '') {
  return h('div', { class: 'card stat rise' }, h('div', { class: 'k' }, label),
    h('div', { class: `v num ${valueCls}` }, value), sub ? h('div', { class: 's' }, sub) : null);
}

// Sortable, searchable, paged table. columns: {key,label,align,cls,html(row),sort(row)|false}
export function dataTable({ columns, rows, pageSize = 12, searchText, sortKey = null, sortDir = -1, unit = 'trades' }) {
  let q = '', page = 0, sk = sortKey, sd = sortDir;
  const root = h('div');
  const body = h('div');
  if (searchText) {
    root.append(h('input', {
      type: 'search', placeholder: 'Search symbol, strategy, reason…', style: 'width:300px;margin-bottom:12px',
      oninput: e => { q = e.target.value.toLowerCase(); page = 0; draw(); },
    }));
  }
  root.append(body);

  function draw() {
    const data = q ? rows.filter(r => searchText(r).toLowerCase().includes(q)) : rows.slice();
    if (sk) {
      const col = columns.find(c => c.key === sk);
      const val = r => (col.sort ? col.sort(r) : r[sk]);
      data.sort((a, b) => {
        const x = val(a), y = val(b);
        if ((x == null) !== (y == null)) return x == null ? 1 : -1;
        return (x > y ? 1 : x < y ? -1 : 0) * sd;
      });
    }
    const pages = Math.max(1, Math.ceil(data.length / pageSize));
    page = Math.min(page, pages - 1);
    const slice = data.slice(page * pageSize, (page + 1) * pageSize);

    const thead = h('tr', {}, columns.map(c => h('th', {
      class: `${c.align === 'r' ? 'r ' : ''}${c.sort !== false ? 'sortable' : ''}`,
      onclick: c.sort === false ? null : () => { sd = sk === c.key ? -sd : -1; sk = c.key; draw(); },
    }, c.label + (sk === c.key ? (sd > 0 ? ' ▲' : ' ▼') : ''))));
    const tbody = h('tbody', {}, slice.map(r => h('tr', {}, columns.map(c => h('td', { class: c.align === 'r' ? 'r' : (c.cls || ''), html: c.html(r) })))));
    const foot = h('div', { class: 'table-foot' },
      h('span', {}, data.length ? `${page * pageSize + 1}–${Math.min((page + 1) * pageSize, data.length)} of ${data.length} ${unit}` : `No matching ${unit}`),
      h('div', { class: 'pager' },
        h('button', { disabled: page === 0, onclick: () => { page--; draw(); } }, '‹ Prev'),
        h('button', { disabled: page >= pages - 1, onclick: () => { page++; draw(); } }, 'Next ›')));
    body.replaceChildren(h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, thead), tbody)), foot);
  }
  draw();
  return root;
}

// Confirm dialog. `typed` forces the user to type a word (used for LIVE). onConfirm may return false to keep it open.
export function modal(title, body, confirmLabel, onConfirm, { danger = false, typed = null } = {}) {
  const close = () => ov.remove();
  const input = typed ? h('input', { type: 'search', class: 'inp', placeholder: `Type ${typed} to confirm`, autocomplete: 'off', style: 'margin-top:14px' }) : null;
  const btn = confirmLabel && h('button', { class: 'chip on' + (danger ? ' danger' : ''), disabled: typed ? '' : null, onclick: async () => {
    btn.disabled = true; const ok = await onConfirm(); if (ok === false) btn.disabled = false; else close(); } }, confirmLabel);
  if (input) input.addEventListener('input', () => { btn.disabled = input.value.trim() !== typed; });
  const ov = h('div', { class: 'overlay', onclick: e => { if (e.target === ov) close(); } },
    h('div', { class: 'modal card' }, h('h3', { style: 'font-size:16px;color:var(--text);margin-bottom:14px' }, title), body, input,
      h('div', { style: 'display:flex;gap:10px;justify-content:flex-end;margin-top:20px' }, h('button', { class: 'chip', onclick: close }, confirmLabel ? 'Cancel' : 'Close'), btn)));
  document.body.append(ov);
  (input || ov.querySelector('button')).focus();
  return ov;
}

export function toast(text, kind) {
  const t = h('div', { class: `toast ${kind || ''}` }, text);
  document.body.append(t);
  setTimeout(() => t.classList.add('gone'), kind === 'err' ? 7000 : 3800);
  setTimeout(() => t.remove(), kind === 'err' ? 7500 : 4300);
}

export const cardHead = (title, sub, ...right) => h('div', { class: 'card-head' },
  h('div', { class: 'grow' }, h('h3', {}, title), sub ? h('div', { class: 'card-sub' }, sub) : null), ...right);
