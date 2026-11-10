export async function getJSON(url) {
  const r = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText} — ${url}`);
  return r.json();
}

export const query = obj => {
  const q = new URLSearchParams();
  Object.entries(obj).forEach(([k, v]) => v != null && v !== '' && q.set(k, v));
  return q.toString();
};

// PUT / POST with JSON; returns {ok, status, body, error} -- error is a readable message.
export async function send(url, method, body) {
  const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) });
  let j = {};
  try { j = await r.json(); } catch { /* empty body */ }
  let error = null;
  if (!r.ok) {
    const d = j.detail;
    error = (j.errors && j.errors.length) ? j.errors.join(' · ')
      : Array.isArray(d) ? d.map(x => x.msg || JSON.stringify(x)).join(' · ') : (d || `${r.status} ${r.statusText}`);
  }
  return { ok: r.ok, status: r.status, body: j, error };
}
