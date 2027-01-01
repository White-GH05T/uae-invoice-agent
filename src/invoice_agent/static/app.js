// The review screen. Everything from an invoice is added as text, never as HTML.
const $ = s => document.querySelector(s);

/** el('p', { class: 'x' }, 'text', child, …) */
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, '');
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  node.append(...children.flat().filter(c => c != null && c !== false));
  return node;
}

let config;
let current = null;
let token = '';
try { token = sessionStorage.getItem('token') || ''; } catch { /* storage is blocked */ }

const identity = () => (config.demo ? { 'X-Reviewer': $('#reviewer').value } : { Authorization: `Bearer ${token}` });

async function api(path, options = {}) {
  let reply;
  try {
    reply = await fetch(`/api${path}`, { ...options, headers: { ...identity(), ...options.headers } });
  } catch {
    throw new Error('Couldn’t reach the server. Check your connection and try again.');
  }
  if (reply.status === 401) { await signIn(); return api(path, options); }
  if (reply.status === 204) return null;
  if (reply.status === 413) throw new Error('The file is too large.');
  if (reply.status === 404 && config.demo && path.startsWith('/invoices/')) {
    // the demo keeps invoices in memory only, so a server restart clears them
    empty();
    await refresh();
    notice('The demo restarted and its invoices were cleared. Add one again.');
    throw new Error('');
  }
  const body = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Something went wrong. Try again.');
  return body;
}
const post = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

function signIn() {
  const box = $('#signin');
  $('#token').value = '';
  box.showModal();
  return new Promise(resolve => box.addEventListener('close', () => {
    token = $('#token').value.trim();
    try { sessionStorage.setItem('token', token); } catch { /* storage is blocked */ }
    resolve();
  }, { once: true }));
}

const money = (value, currency) => value == null ? 'No total' : `${currency || ''} ${Number(value).toLocaleString('en', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`.trim();
const ROUTES = { ready: ['Ready', 'every check passed'], review: ['Needs a look', 'a person must check'], blocked: ['Stopped', 'do not pay'] };
const state = i => (i.status === 'waiting' ? i.route : 'done');
const first = text => text[0].toUpperCase() + text.slice(1);

function notice(text) {
  $('#notice').textContent = text || '';
  $('#notice').hidden = !text;
}

async function refresh() {
  const rows = await api('/invoices');
  const rank = { blocked: 0, review: 1, ready: 2, done: 3 };
  rows.sort((a, b) => rank[state(a)] - rank[state(b)]);
  $('#list').replaceChildren(...rows.map(i => el('li', {},
    el('button', { type: 'button', class: state(i), 'aria-current': i.id === current?.id ? 'true' : null, onclick: () => open(i.id) },
      el('strong', {}, i.supplier || i.filename),
      el('span', { class: 'num' }, money(i.total, i.currency)),
      el('small', {}, i.status === 'waiting' ? i.problems[0] || 'Ready to approve' : first(i.status))))));
  const waiting = rows.filter(i => i.status === 'waiting').length;
  $('#queue-title').textContent = waiting ? `${waiting} waiting for you` : 'Nothing is waiting';
  for (const b of $('#sample-list').children) b.disabled = rows.some(i => i.filename === b.dataset.name);
}

async function open(id) {
  try { show(await api(`/invoices/${id}`)); await refresh(); notice(''); } catch (err) { if (err.message) notice(err.message); }
}

const sheet = (...children) => el('section', { class: 'sheet' }, ...children);
const checkList = checks => el('ul', { class: 'checks' }, checks.map(c =>
  el('li', { class: { pass: 'ready', review: 'review', block: 'blocked' }[c.level] },
    el('strong', {}, c.title), el('p', {}, c.detail, c.policy && c.level !== 'pass' ? ` (${c.policy})` : ''))));

function show(i, fresh = false) {
  current = i;
  const inv = i.invoice;
  const failed = i.checks.filter(c => c.level !== 'pass');
  const passed = i.checks.filter(c => c.level === 'pass');
  const approvals = i.decisions.filter(d => d.action === 'approve').length;
  const [stamp, meaning] = i.status === 'waiting' ? ROUTES[i.route] : [first(i.status), `by ${i.decisions.at(-1).who}`];
  const colour = { approved: 'ready', rejected: 'blocked' }[i.status] || i.route;

  const note = el('textarea', { id: 'note', rows: 2, maxlength: 1000 });
  const problem = el('p', { class: 'error', role: 'alert' });
  const decide = async action => {
    problem.textContent = '';
    try {
      const done = await post(`/invoices/${i.id}/${action}`, { note: note.value });
      show(done, true);
      await refresh();
    } catch (err) { problem.textContent = err.message; }
  };
  const decision = i.status === 'waiting' && el('div', { class: 'decide' },
    approvals ? el('p', {}, `${i.decisions.at(-1).who} approved this. A second manager must approve it too.`) : null,
    el('label', { for: 'note' }, failed.length ? 'How was each problem resolved, or why do you reject it?' : 'Note (needed to reject)'),
    note,
    el('div', { class: 'buttons' },
      // the safer choice comes first
      (i.route === 'blocked' ? ['reject', 'approve'] : ['approve', 'reject']).map((action, n) =>
        el('button', { type: 'button', class: n ? 'second' : 'main', 'data-action': action, onclick: () => decide(action) }, first(action))),
      problem));

  const facts = [
    ['Invoice number', inv.invoice_number], ['Date', inv.invoice_date], ['Purchase order', inv.po_number],
    ['Supplier TRN', inv.supplier_trn], ['Customer TRN', inv.buyer_trn], ['IBAN', inv.iban],
    ['Before VAT', inv.subtotal && money(inv.subtotal, inv.currency)], ['VAT', inv.vat_total && money(inv.vat_total, inv.currency)],
  ];
  const email = i.report.supplier_email;
  const run = i.run;
  const cost = run.cost_usd == null ? 'unknown cost' : Number(run.cost_usd) ? `$${Number(run.cost_usd).toFixed(4)}` : 'no AI cost';
  const names = { read: run.reader === 'xml' ? 'Read the e-invoice directly' : `Read the document (${run.reader})`, checks: 'Ran the checks', model: 'Decided what to look up', finish: 'Wrote the report', get_supplier: 'Looked up the supplier', get_purchase_order: 'Looked up the purchase order', search_policy: 'Searched the policy' };
  const found = s => (s.output?.sections ? s.output.sections.map(x => x.id).join(', ') : s.output?.found === false ? 'Not found' : s.output?.error || '');

  $('#detail').className = fresh ? 'fresh' : '';
  $('#detail').replaceChildren(...[
    sheet(
      el('div', { class: 'head' },
        el('div', {}, el('h2', { dir: 'auto' }, inv.supplier_name || 'Supplier not found'), el('p', { class: 'file' }, i.filename),
          el('p', { class: 'amount num' }, money(inv.total, inv.currency))),
        el('p', { class: `stamp ${colour}` }, stamp, el('small', {}, meaning))),
      el('p', { class: 'summary' }, i.report.summary),
      i.report.next_steps.length ? el('ul', { class: 'steps' }, i.report.next_steps.map(s => el('li', {}, s))) : null,
      decision),
    sheet(
      el('h2', {}, failed.length ? 'What we found' : 'All checks passed'),
      failed.length ? checkList(failed) : null,
      el('details', { open: !failed.length }, el('summary', {}, `${passed.length} checks passed`), checkList(passed))),
    sheet(
      el('div', { class: 'columns' },
        el('div', {}, el('h2', {}, 'What was read'),
          el('table', {}, el('tbody', {}, facts.map(([k, v]) => el('tr', {}, el('th', { scope: 'row' }, k), el('td', { class: 'num wrap' }, v || 'Not found')))))),
        el('div', {}, el('h2', {}, 'The document'), el('pre', { dir: 'auto', tabindex: '0' }, i.document || 'This is a picture, so there is no text to show.'))),
      el('div', { class: 'scroll' }, el('table', {},
        el('thead', {}, el('tr', {}, el('th', {}, 'Item'), ['Quantity', 'Unit price', 'VAT %', 'Amount'].map(h => el('th', { class: 'num' }, h)))),
        el('tbody', {}, inv.lines.map(x => el('tr', {}, el('td', { dir: 'auto' }, x.description), [x.quantity, x.unit_price, x.vat_rate, x.amount].map(v => el('td', { class: 'num' }, v ?? ''))))))) ),
    email ? sheet(el('h2', {}, 'Draft email to the supplier'), el('p', {}, 'Nothing has been sent. Read it, then send it yourself.'), el('pre', {}, email),
      el('div', { class: 'buttons' }, el('button', { type: 'button', class: 'second', onclick: async e => {
        try { await navigator.clipboard.writeText(email); e.target.textContent = 'Copied'; } catch { e.target.textContent = 'Select the text and copy it'; }
      } }, 'Copy the email'))) : null,
    i.decisions.length ? sheet(el('h2', {}, 'Decisions'), el('ul', { class: 'checks' }, i.decisions.map(d =>
      el('li', { class: d.action === 'approve' ? 'ready' : 'blocked' }, el('strong', {}, `${d.who} (${d.role}) ${d.action === 'approve' ? 'approved' : 'rejected'} it`),
        el('p', {}, `${new Date(d.at).toLocaleString()}${d.note ? `. ${d.note}` : ''}`))))) : null,
    sheet(el('h2', {}, 'What the agent did'), el('p', {}, `${run.ms} ms in total, ${run.input_tokens + run.output_tokens} tokens, ${cost}.`),
      el('div', { class: 'scroll' }, el('table', {}, el('tbody', {}, run.trace.map(s => el('tr', {}, el('td', {}, names[s.step] || s.step), el('td', {}, s.input ? Object.values(s.input).join(', ') : ''), el('td', {}, found(s)), el('td', { class: 'num' }, `${s.ms} ms`))))))),
  ].filter(Boolean));
}

function empty() {
  current = null;
  $('#detail').replaceChildren(el('div', { class: 'empty' }, el('h2', {}, 'Choose an invoice'),
    el('p', {}, config.demo ? 'Start with “3 Delivery new bank account”: it looks normal, but something is wrong.' : 'Add an invoice, or pick one from the list.')));
}

async function add(work) {
  notice('');
  $('#upload').classList.add('busy');
  try { show(await work(), true); await refresh(); } catch (err) { notice(err.message); }
  $('#upload').classList.remove('busy');
}
function upload(file) {
  if (!file) return;
  const body = new FormData();
  body.append('file', file);
  add(() => api('/invoices', { method: 'POST', body }));
}

const form = $('#upload');
$('#file').addEventListener('change', e => { upload(e.target.files[0]); e.target.value = ''; });
form.addEventListener('dragover', e => { e.preventDefault(); form.classList.add('over'); });
form.addEventListener('dragleave', () => form.classList.remove('over'));
form.addEventListener('drop', e => { e.preventDefault(); form.classList.remove('over'); upload(e.dataTransfer.files[0]); });

config = await (await fetch('/api/config')).json();
const offline = config.model === 'offline';
$('#mode').textContent = `${config.demo ? 'Demo with an invented company. ' : ''}${offline ? 'Offline mode: fixed rules, no AI model.' : `AI model: ${config.model}.`}`;
if (config.demo) {
  $('#upload span').textContent = 'PDF, XML or text. This is a public demo, so use invented invoices only.';
  $('#acting').hidden = $('#reset').hidden = $('#samples').hidden = false;
  $('#reviewer').append(...config.reviewers.map(r => el('option', { value: r.name }, `${r.name}, ${r.role}`)));
  const samples = await api('/samples');
  $('#sample-list').append(...samples.map(name => el('button', { type: 'button', 'data-name': name, onclick: () => add(() => post(`/samples/${encodeURIComponent(name)}`, {})) }, name.replace(/\.\w+$/, ''))));
  $('#reset').addEventListener('click', async () => { await post('/reset', {}); notice(''); empty(); await refresh(); });
}
empty();
await refresh();

new window.GhostChat({
  mode: 'widget', endpoint: '/api/chat', format: 'text', title: 'Ask about the policy', subtitle: offline ? 'Searches the policy, no AI model' : 'Answers name the policy section',
  headers: identity, body: () => ({ invoice_id: current?.id ?? null }), csrf: false, height: 560,
  welcome: { title: 'What do you want to know?', text: 'Ask in English or Arabic. With an invoice open, you can ask about it too.' },
  suggestions: ['What is wrong with this invoice?', 'Who can approve AED 60,000?', 'المورد غيّر حسابه البنكي'],
});
