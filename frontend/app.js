/* EHR Media Intelligence — clinician search UI (vanilla JS + Fetch API). */
'use strict';

const $ = (id) => document.getElementById(id);

const els = {
  form: $('search-form'),
  input: $('search-input'),
  type: $('filter-type'),
  from: $('filter-from'),
  to: $('filter-to'),
  topk: $('filter-topk'),
  results: $('results'),
  meta: $('results-meta'),
  loading: $('loading'),
  empty: $('empty-state'),
  emptyText: $('empty-text'),
  health: $('health-badge'),
  drawer: $('drawer'),
  overlay: $('drawer-overlay'),
  drawerClose: $('drawer-close'),
  drawerTitle: $('drawer-title'),
  drawerSub: $('drawer-sub'),
  drawerBody: $('drawer-body'),
};

let lastFocused = null;

// --- helpers ---------------------------------------------------------------

function el(tag, opts = {}, children = []) {
  const node = document.createElement(tag);
  if (opts.class) node.className = opts.class;
  if (opts.text != null) node.textContent = opts.text;
  if (opts.attrs) for (const [k, v] of Object.entries(opts.attrs)) node.setAttribute(k, v);
  for (const c of children) if (c) node.appendChild(c);
  return node;
}

const TYPE_BADGE = {
  DocumentReference: 'bg-sky-100 text-sky-800',
  DiagnosticReport: 'bg-amber-100 text-amber-800',
  Summary: 'bg-violet-100 text-violet-800',
};
const TYPE_LABEL = {
  DocumentReference: 'Document',
  DiagnosticReport: 'Diagnostic',
  Summary: 'AI Summary',
};

function show(node, visible) {
  node.classList.toggle('hidden', !visible);
  node.setAttribute('aria-hidden', String(!visible));
}

function scorePct(score) { return Math.round((score || 0) * 100); }

// --- rendering -------------------------------------------------------------

function resultCard(item) {
  const badgeCls = TYPE_BADGE[item.resource_type] || 'bg-slate-100 text-slate-700';
  const badge = el('span', {
    class: `text-xs font-medium px-2 py-0.5 rounded-full ${badgeCls}`,
    text: TYPE_LABEL[item.resource_type] || item.resource_type || 'Record',
  });

  const scoreWrap = el('div', { class: 'flex items-center gap-2 shrink-0' }, [
    el('div', { class: 'w-16 h-1.5 bg-slate-200 rounded-full overflow-hidden', attrs: { 'aria-hidden': 'true' } }, [
      el('div', { class: 'h-full bg-brand-500', attrs: { style: `width:${scorePct(item.score)}%` } }),
    ]),
    el('span', { class: 'text-xs font-semibold text-slate-600', text: `${scorePct(item.score)}%` }),
  ]);

  const header = el('div', { class: 'flex items-start justify-between gap-3' }, [
    el('div', {}, [
      el('p', { class: 'font-semibold text-slate-800', text: item.patient_name || 'Unknown' }),
      el('p', { class: 'text-xs text-slate-500', text: `MRN ${item.mrn || '—'}` }),
    ]),
    scoreWrap,
  ]);

  const sub = el('div', { class: 'flex items-center gap-2 mt-2 flex-wrap' }, [
    badge,
    el('span', { class: 'text-xs text-slate-500', text: item.title || '' }),
    item.date ? el('span', { class: 'text-xs text-slate-400', text: `· ${item.date}` }) : null,
  ]);

  const snippet = el('p', { class: 'text-sm text-slate-600 mt-2 line-clamp-2', text: item.snippet || '' });

  const button = el('button', {
    class: 'text-left w-full bg-white rounded-xl border border-slate-200 shadow-sm hover:border-brand-500 hover:shadow px-4 py-3 transition',
    attrs: { 'aria-label': `Open detail for ${item.patient_name}, relevance ${scorePct(item.score)} percent` },
  }, [header, sub, snippet]);

  button.addEventListener('click', () => openPatient(item.patient_id, button));

  return el('li', { attrs: { role: 'listitem' } }, [button]);
}

function renderResults(data) {
  els.results.innerHTML = '';
  els.meta.textContent = `${data.count} result${data.count === 1 ? '' : 's'} · ${data.took_ms} ms`;
  if (!data.results.length) {
    show(els.empty, true);
    els.emptyText.textContent = `No records matched “${data.query}”. Try a broader query or clear filters.`;
    return;
  }
  show(els.empty, false);
  const frag = document.createDocumentFragment();
  data.results.forEach((item) => frag.appendChild(resultCard(item)));
  els.results.appendChild(frag);
}

// --- search ----------------------------------------------------------------

async function runSearch(evt) {
  if (evt) evt.preventDefault();
  const query = els.input.value.trim();
  if (!query) { els.input.focus(); return; }

  show(els.empty, false);
  show(els.loading, true);
  els.results.innerHTML = '';
  els.meta.textContent = 'Searching…';

  const body = { query, top_k: Number(els.topk.value) };
  if (els.type.value) body.resource_type = els.type.value;
  if (els.from.value) body.date_from = els.from.value;
  if (els.to.value) body.date_to = els.to.value;

  try {
    const res = await fetch('/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Search failed (${res.status})`);
    }
    renderResults(await res.json());
  } catch (e) {
    show(els.empty, true);
    els.emptyText.textContent = `⚠ ${e.message}`;
    els.meta.textContent = '';
  } finally {
    show(els.loading, false);
  }
}

// --- patient drawer --------------------------------------------------------

function section(title, node) {
  return el('section', {}, [
    el('h4', { class: 'text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1', text: title }),
    node,
  ]);
}

function chips(items, cls) {
  const wrap = el('div', { class: 'flex flex-wrap gap-1.5' });
  (items || []).forEach((t) => wrap.appendChild(el('span', { class: `text-xs px-2 py-0.5 rounded-full ${cls}`, text: t })));
  if (!items || !items.length) wrap.appendChild(el('span', { class: 'text-xs text-slate-400', text: 'None recorded' }));
  return wrap;
}

function bulletList(items) {
  const ul = el('ul', { class: 'list-disc pl-5 space-y-1 text-sm text-slate-700' });
  (items || []).forEach((t) => ul.appendChild(el('li', { text: t })));
  if (!items || !items.length) ul.appendChild(el('li', { class: 'text-slate-400 list-none', text: 'None recorded' }));
  return ul;
}

function renderDrawer(detail) {
  const p = detail.patient;
  const s = detail.summary;
  els.drawerTitle.textContent = p.name || `Patient ${p.mrn}`;
  els.drawerSub.textContent = `MRN ${p.mrn} · ${p.gender || 'unknown'} · DOB ${p.birth_date || '—'}`;

  els.drawerBody.innerHTML = '';
  const body = els.drawerBody;

  if (s) {
    body.appendChild(section('Chief concern', el('p', { class: 'text-sm text-slate-700', text: s.chief_concern })));
    body.appendChild(section('Key diagnoses', chips(s.key_diagnoses, 'bg-sky-100 text-sky-800')));
    body.appendChild(section('Recent media (imaging / labs)', bulletList(s.recent_media)));
    body.appendChild(section('Flagged anomalies', bulletList(s.flagged_anomalies)));
    body.appendChild(section('AI summary',
      el('p', { class: 'text-sm text-slate-700 leading-relaxed', text: s.narrative })));
    const meta = el('p', { class: 'text-[11px] text-slate-400 mt-1',
      text: `${s.word_count} words · generated by ${s.generated_by}` });
    body.appendChild(meta);
    body.appendChild(el('div', {
      class: 'text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2',
      attrs: { role: 'note' }, text: `⚠ ${s.disclaimer}`,
    }));
  } else {
    body.appendChild(el('p', { class: 'text-sm text-slate-400', text: 'No AI summary available for this patient.' }));
  }

  const resList = el('ul', { class: 'space-y-1' });
  detail.resources.forEach((r) => {
    resList.appendChild(el('li', { class: 'flex items-center gap-2 text-sm' }, [
      el('span', { class: 'text-xs font-medium px-2 py-0.5 rounded-full bg-slate-100 text-slate-600', text: r.resource_type }),
      el('span', { class: 'text-slate-700', text: r.title || r.id }),
      r.date ? el('span', { class: 'text-xs text-slate-400 ml-auto', text: r.date }) : null,
    ]));
  });
  body.appendChild(section(`Linked FHIR resources (${detail.resources.length})`, resList));
}

async function openPatient(patientId, trigger) {
  lastFocused = trigger || document.activeElement;
  try {
    const res = await fetch(`/patient/${encodeURIComponent(patientId)}`);
    if (!res.ok) throw new Error(`Could not load patient (${res.status})`);
    renderDrawer(await res.json());
    openDrawer();
  } catch (e) {
    alert(e.message);
  }
}

function openDrawer() {
  show(els.overlay, true);
  els.drawer.setAttribute('aria-hidden', 'false');
  els.drawer.classList.remove('drawer-enter');
  els.drawer.classList.add('drawer-open');
  els.drawerClose.focus();
  document.addEventListener('keydown', onKeydown);
}

function closeDrawer() {
  els.drawer.classList.add('drawer-enter');
  els.drawer.classList.remove('drawer-open');
  els.drawer.setAttribute('aria-hidden', 'true');
  show(els.overlay, false);
  document.removeEventListener('keydown', onKeydown);
  if (lastFocused && lastFocused.focus) lastFocused.focus();
}

function onKeydown(e) {
  if (e.key === 'Escape') closeDrawer();
}

// --- init ------------------------------------------------------------------

async function checkHealth() {
  try {
    const res = await fetch('/health');
    const h = await res.json();
    els.health.textContent = `${h.patients} patients · ${h.indexed_items} indexed`;
  } catch {
    els.health.textContent = 'offline';
  }
}

els.form.addEventListener('submit', runSearch);
els.drawerClose.addEventListener('click', closeDrawer);
els.overlay.addEventListener('click', closeDrawer);
show(els.empty, true);
checkHealth();
