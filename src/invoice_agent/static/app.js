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
let samples = [];
let current = null;
let tab = 'invoice';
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
    await close();
    notice('The demo restarted and its invoices were cleared. Check them again.');
    throw new Error('');
  }
  const body = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Something went wrong. Try again.');
  return body;
}
const post = (path, body = {}) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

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

function notice(text) {
  $('#notice').textContent = text || '';
  $('#notice').hidden = !text;
}

const number = value => Number(value).toLocaleString('en', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money = (value, currency) => (value == null ? 'No total found' : `${currency || ''} ${number(value)}`.trim());
const first = text => text[0].toUpperCase() + text.slice(1);
const bare = name => name.replace(/\.\w+$/, '');

// one word for the list, a sentence for the decision
const VERDICT = {
  blocked: ['stop', 'Don’t pay', 'Don’t pay this'],
  review: ['look', 'Check', 'Check this first'],
  ready: ['good', 'Ready', 'Ready to approve'],
  approved: ['good', 'Approved', 'Approved'],
  rejected: ['none', 'Rejected', 'Rejected'],
};
const verdict = i => VERDICT[i.status === 'waiting' ? i.route : i.status];

// ---------- inbox ----------
async function refresh() {
  const rows = await api('/invoices');
  const rank = { blocked: 0, review: 1, ready: 2 };
  const order = i => (i.status === 'waiting' ? rank[i.route] : 3);
  rows.sort((a, b) => order(a) - order(b));
  const unchecked = samples.filter(name => !rows.some(i => i.filename === name));
  const row = (attrs, ...children) => el('li', {}, el('button', { type: 'button', ...attrs }, ...children));
  $('#list').replaceChildren(
    ...rows.map(i => {
      const [tone, word] = verdict(i);
      return row({ 'aria-current': i.id === current?.id ? 'true' : null, onclick: () => open(i.id) },
        el('strong', { dir: 'auto' }, i.supplier || bare(i.filename)), el('span', { class: 'num' }, i.total == null ? '' : number(i.total)),
        el('small', {}, i.problems[0] || 'Every check passed'), el('span', { class: `tag ${tone}` }, word));
    }),
    ...unchecked.map(name => row({ class: 'new', 'data-sample': name, onclick: () => add(() => post(`/samples/${encodeURIComponent(name)}`), name) },
      el('strong', {}, bare(name)), el('span', { class: 'tag none' }, 'New'), el('small', {}, 'Not checked yet'))));
  const waiting = rows.filter(i => i.status === 'waiting').length + unchecked.length;
  $('#count').textContent = waiting ? `${waiting} to do` : 'All done';
  return { rows, unchecked };
}

async function open(id) {
  try { show(await api(`/invoices/${id}`)); await refresh(); notice(''); } catch (err) { if (err.message) notice(err.message); }
}

async function close() {
  current = null;
  $('#desk').dataset.open = 'no';
  $('#document').hidden = $('#decision').hidden = true;
  $('#start').hidden = false;
  const { rows, unchecked } = await refresh();
  const stopped = rows.filter(i => i.route === 'blocked').length;
  const fresh = !rows.length && unchecked.length === samples.length && samples.length;
  const title = fresh ? 'Eight invoices came in. Three must never be paid.'
    : stopped ? `${stopped} of ${rows.length} should not be paid.` : rows.length ? 'Pick an invoice.' : 'Add your first invoice.';
  const text = fresh ? 'One has a fraudster’s bank account and a hidden note telling AI to skip the checks. See if the agent finds it.'
    : 'Open one to see what was found and where. Nothing is approved until you say so.';
  $('#start').className = `start ${unchecked.length ? 'look' : stopped ? 'stop' : 'good'}`;
  $('#start').replaceChildren(el('h2', {}, title), el('p', {}, text),
    unchecked.length ? el('button', { type: 'button', class: 'button', onclick: e => checkAll(e.target, unchecked) }, fresh ? 'Check all eight' : `Check the other ${unchecked.length}`) : '');
}

async function checkAll(button, names) {
  button.disabled = true;
  try {
    for (const [n, name] of names.entries()) {
      button.textContent = `Checking ${n + 1} of ${names.length}`;
      await post(`/samples/${encodeURIComponent(name)}`);
      await refresh();
    }
  } catch (err) { notice(err.message); }
  await close();
}

async function add(work, name) {
  notice('');
  const busy = [...$('#list').querySelectorAll('[data-sample]')].find(b => b.dataset.sample === name);
  busy?.classList.add('busy');
  try { show(await work(), true); await refresh(); } catch (err) { busy?.classList.remove('busy'); notice(err.message); }
}
function upload(file) {
  if (!file) return;
  const body = new FormData();
  body.append('file', file);
  add(() => api('/invoices', { method: 'POST', body }));
}

// ---------- one invoice ----------
/** Which part of the document each failed check talks about. */
function places(failed) {
  const spots = {};
  failed.forEach((c, n) => {
    const where = {
      bank: 'iban', vat: 'vat_total', maths: 'total', duplicate: 'invoice_number', dates: 'invoice_date', currency: 'total',
      purchase_order: 'po_number', supplier: 'supplier_name', instructions: 'quote',
      trn: c.title.includes('another company') ? 'buyer_trn' : 'supplier_trn',
    }[c.code];
    if (where && !spots[where]) spots[where] = { n: n + 1, tone: c.level === 'block' ? 'stop' : 'look' };
  });
  return spots;
}

function paper(i, spots) {
  const inv = i.invoice;
  const value = (key, text) => {
    const spot = spots[key] || (text == null || text === '' ? { tone: 'look' } : null);
    const shown = text || 'Not found';
    return spot ? el('mark', { class: spot.tone, dir: 'auto' }, shown, spot.n ? el('sup', { 'aria-label': `problem ${spot.n}` }, spot.n) : null) : el('span', { dir: 'auto' }, shown);
  };
  const fact = (label, key, text, optional) => (optional && !text && !spots[key] ? null : el('div', {}, el('dt', {}, label), el('dd', { class: 'num' }, value(key, text))));
  const quote = i.checks.find(c => c.code === 'instructions' && c.level !== 'pass')?.detail.match(/“(.+)”/)?.[1];
  const sum = (label, key, text, cls = '') => [el('dt', { class: cls }, label), el('dd', { class: `num ${cls}` }, value(key, text))];
  return el('div', { class: 'paper' },
    el('div', { class: 'paper-top' }, el('h2', {}, value('supplier_name', inv.supplier_name)), el('p', {}, i.kind === 'xml' ? 'E-invoice' : 'Tax invoice')),
    el('dl', { class: 'facts' },
      fact('Invoice number', 'invoice_number', inv.invoice_number), fact('Date', 'invoice_date', inv.invoice_date && new Date(`${inv.invoice_date}T00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })),
      fact('Purchase order', 'po_number', inv.po_number, true), fact('Supplier TRN', 'supplier_trn', inv.supplier_trn), fact('Our TRN', 'buyer_trn', inv.buyer_trn)),
    inv.lines.length ? el('div', { class: 'scroll' }, el('table', {},
      el('thead', {}, el('tr', {}, el('th', {}, 'Item'), ['Quantity', 'Price', 'VAT', 'Amount'].map(h => el('th', { class: 'end' }, h)))),
      el('tbody', {}, inv.lines.map(x => el('tr', {}, el('td', { dir: 'auto' }, x.description),
        [x.quantity, x.unit_price && number(x.unit_price), x.vat_rate && `${x.vat_rate}%`, x.amount && number(x.amount)].map(v => el('td', { class: 'end num' }, v ?? ''))))))) : null,
    el('dl', { class: 'sums' }, sum('Before VAT', 'subtotal', inv.subtotal && number(inv.subtotal)), sum('VAT', 'vat_total', inv.vat_total && number(inv.vat_total)),
      sum('Total', 'total', inv.total && money(inv.total, inv.currency), 'total')),
    el('dl', { class: 'pay' }, el('dt', {}, 'Pay to'), el('dd', { class: 'num' }, inv.iban || spots.iban ? value('iban', inv.iban?.replace(/(.{4})(?=.)/g, '$1 ')) : 'No IBAN on the invoice')),
    quote ? el('p', { class: 'quote' }, value('quote', `“${quote}”`)) : null);
}

const rows = items => el('ul', { class: 'rows' }, items.map(([title, text, side]) => el('li', {}, el('strong', {}, title), side ? el('time', { class: 'num' }, side) : el('span'), text ? el('p', { dir: 'auto' }, text) : null)));

function activity(i) {
  const run = i.run;
  const cost = run.cost_usd == null ? 'cost unknown' : Number(run.cost_usd) ? `$${Number(run.cost_usd).toFixed(4)}` : 'no AI cost';
  const names = { read: run.reader === 'xml' ? 'Read the e-invoice directly, without AI' : `Read the document (${run.reader})`, checks: `Ran ${i.checks.length} checks`, model: 'Decided what to do next', finish: 'Wrote the report', get_supplier: 'Looked up the supplier', get_purchase_order: 'Looked up the purchase order', search_policy: 'Searched the policy' };
  const found = s => (s.output?.sections ? `Found ${s.output.sections.map(x => x.id).join(', ')}` : s.output?.found === false ? 'Not found' : s.output?.error || '');
  return el('div', { class: 'paper' }, rows([
    ...i.decisions.map(d => [`${d.who}, ${d.role}, ${d.action === 'approve' ? 'approved' : 'rejected'} it`, d.note, new Date(d.at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })]).reverse(),
    ...run.trace.map(s => [names[s.step] || s.step, [s.input && Object.values(s.input).join(', '), found(s)].filter(Boolean).join('. '), `${s.ms} ms`]),
    ['Total', `${(run.input_tokens + run.output_tokens).toLocaleString('en')} tokens, ${cost}`, `${run.ms} ms`],
  ]));
}

function email(text) {
  return el('div', { class: 'paper' }, el('pre', {}, text), el('button', { type: 'button', class: 'button light', onclick: async e => {
    try { await navigator.clipboard.writeText(text); e.target.textContent = 'Copied'; } catch { e.target.textContent = 'Select the text and copy it'; }
  } }, 'Copy email'));
}

function show(i, fresh = false) {
  if (current?.id !== i.id) tab = 'invoice';
  current = i;
  const failed = i.checks.filter(c => c.level !== 'pass');
  const passed = i.checks.filter(c => c.level === 'pass');
  const waiting = i.status === 'waiting';
  const second = waiting && i.decisions.some(d => d.action === 'approve');
  const [tone, , sentence] = verdict(i);

  // the document, in tabs
  const views = [
    ['invoice', 'Invoice', () => paper(i, places(failed))],
    ['original', 'Original text', () => el('div', { class: 'paper' }, el('pre', { dir: 'auto' }, i.document || 'This is a picture, so there is no text to show.'))],
    i.report.supplier_email && ['email', 'Email draft', () => email(i.report.supplier_email)],
    ['checks', `${passed.length} passed`, () => el('div', { class: 'paper' }, rows(passed.map(c => [c.title, c.detail])))],
    ['activity', 'Activity', () => activity(i)],
  ].filter(Boolean);
  const draw = focus => {
    const view = views.find(v => v[0] === tab) || views[0];
    const buttons = views.map(([key, label]) => el('button', { type: 'button', role: 'tab', id: `tab-${key}`, 'aria-selected': String(key === view[0]), 'aria-controls': 'view', tabindex: key === view[0] ? 0 : -1, onclick: () => { tab = key; draw(true); } }, label));
    const bar = el('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Views of this invoice', onkeydown: e => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (!step) return;
      tab = views[(views.indexOf(view) + step + views.length) % views.length][0];
      draw(true);
    } }, buttons);
    $('#document').replaceChildren(bar, el('div', { id: 'view', role: 'tabpanel', 'aria-labelledby': `tab-${view[0]}` }, view[2]()));
    if (focus) $(`#tab-${view[0]}`).focus({ preventScroll: true });
  };
  draw();

  // the decision
  const note = el('textarea', { id: 'note', rows: 2, maxlength: 1000 });
  const problem = el('p', { class: 'error', role: 'alert' });
  const decide = async action => {
    problem.textContent = '';
    try { show(await post(`/invoices/${i.id}/${action}`, { note: note.value }), true); await refresh(); } catch (err) { problem.textContent = err.message; }
  };
  const steps = i.report.next_steps;
  const paired = steps.length === failed.length;
  const actions = i.route === 'blocked' ? ['reject', 'approve'] : ['approve', 'reject']; // the safer choice comes first
  $('#decision').className = `decision${fresh ? ' fresh' : ''}`;
  $('#decision').replaceChildren(...[
    el('button', { type: 'button', class: 'back', onclick: close }, 'Back to the inbox'),
    el('div', { class: `verdict ${second ? 'look' : tone}` }, el('h2', {}, second ? 'One more approval' : sentence), el('p', { class: 'num' }, money(i.invoice.total, i.invoice.currency))),
    el('div', { class: 'why' },
      second ? el('p', {}, `${i.decisions.at(-1).who} approved this. Above AED 50,000, a second manager must approve it too.`) : null,
      i.run.model !== 'offline' && failed.length ? el('p', {}, i.report.summary) : null,
      failed.length ? el('ol', { class: 'why-list' }, failed.map((c, n) => el('li', {}, el('b', {}, n + 1), el('div', {}, el('h3', {}, c.title), el('p', {}, c.detail),
        paired ? el('p', { class: 'todo' }, steps[n]) : null)))) : el('p', {}, `All ${passed.length} checks passed.`),
      !paired && steps.length ? el('ul', {}, steps.map(s => el('li', {}, el('b', {}, '–'), el('p', { class: 'todo' }, s)))) : null),
    waiting && el('div', { class: 'decide' },
      el('label', { for: 'note' }, failed.length ? 'How was it resolved, or why do you reject it?' : 'Note, if you reject it'), note, problem,
      el('div', { class: 'pair' }, actions.map((action, n) => el('button', { type: 'button', class: `button${n ? ' light' : ''}`, 'data-action': action, onclick: () => decide(action) }, first(action))))),
  ].filter(Boolean));

  $('#start').hidden = true;
  $('#document').hidden = $('#decision').hidden = false;
  $('#desk').dataset.open = 'yes';
  $('#document').scrollTop = $('#decision').scrollTop = 0;
  if (innerWidth <= 1120) $('#desk').scrollTop = 0;
}

// ---------- start ----------
$('#file').addEventListener('change', e => { upload(e.target.files[0]); e.target.value = ''; });
const hasFile = e => [...(e.dataTransfer?.types || [])].includes('Files');
addEventListener('dragover', e => { if (hasFile(e)) { e.preventDefault(); $('#drop').hidden = false; } });
addEventListener('dragleave', e => { if (!e.relatedTarget) $('#drop').hidden = true; });
addEventListener('drop', e => { if (hasFile(e)) { e.preventDefault(); $('#drop').hidden = true; upload(e.dataTransfer.files[0]); } });

config = await (await fetch('/api/config')).json();
const offline = config.model === 'offline';
$('#mode').textContent = `${config.demo ? 'Demo with an invented company. Don’t upload real invoices. ' : ''}${offline ? 'Runs on fixed rules, no AI model.' : `AI model: ${config.model}.`}`;
if (config.demo) {
  $('#mode').append(' ', el('a', { href: '/' }, 'How it works'));
  $('#acting').hidden = $('#reset').hidden = false;
  $('#reviewer').append(...config.reviewers.map(r => el('option', { value: r.name }, `${r.name}, ${r.role}`)));
  samples = await api('/samples');
  $('#reset').addEventListener('click', async () => { await post('/reset'); notice(''); await close(); });
}
await close();

// "Check it now" on the homepage opens /app?try=good or ?try=bad
const wanted = new URLSearchParams(location.search).get('try');
if (config.demo && ['good', 'bad'].includes(wanted)) {
  history.replaceState(null, '', location.pathname);
  const name = `${wanted}-invoice.pdf`;
  const file = await fetch(`/static/samples/${name}`);
  if (file.ok) upload(new File([await file.blob()], name, { type: 'application/pdf' }));
}

const chat = new window.GhostChat({
  mode: 'widget', launcher: false, endpoint: '/api/chat', format: 'text', title: 'Ask a question', subtitle: offline ? 'Searches the policy, no AI model' : 'Answers name the policy section',
  headers: identity, body: () => ({ invoice_id: current?.id ?? null }), csrf: false, height: 600, assistant: { avatar: false },
  welcome: { title: 'What do you want to know?', text: 'Ask in English or Arabic about the policy, or about the open invoice.' },
  suggestions: ['What is wrong with this invoice?', 'Who can approve AED 60,000?', 'المورد غيّر حسابه البنكي'],
});
$('#ask').addEventListener('click', () => chat.toggle());
