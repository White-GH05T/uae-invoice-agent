// The dashboard, and its weekly chart, which the homepage shows too.
import { CHECKS } from './checks.js';
import { el, number } from './dom.js';

const day = (iso, options = { day: 'numeric', month: 'short' }) => new Date(`${iso}T00:00`).toLocaleDateString('en-GB', options);
const count = (n, one, many = `${one}s`) => `${n.toLocaleString('en')} ${n === 1 ? one : many}`;
const PARTS = [['blocked', 'stop', 'Don’t pay'], ['review', 'look', 'Check'], ['ready', 'good', 'Ready']];

/** Columns for twelve weeks: what was marked "Don't pay" sits on the baseline, so weeks can be compared. */
export function weekly(summary) {
  const total = w => w.blocked + w.review + w.ready;
  const highest = Math.max(4, ...summary.weeks.map(total));
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 5000].find(s => highest / s <= 4) || highest;
  const top = Math.ceil(highest / step) * step;
  const name = (w, i) => (i === summary.weeks.length - 1 ? 'This week' : day(w.start));

  const tip = el('div', { class: 'tip', hidden: true });
  const plot = el('div', { class: 'plot', onpointerleave: () => { tip.hidden = true; } });
  const ticks = [];
  for (let value = 0; value <= top; value += step) {
    const tick = el('span', { class: 'tick' }, el('b', { class: 'num' }, value.toLocaleString('en')));
    tick.style.bottom = `${(value / top) * 100}%`;
    ticks.push(tick);
  }
  const show = (column, w, i) => {
    tip.replaceChildren(el('p', {}, i === summary.weeks.length - 1 ? 'This week' : `Week of ${day(w.start)}`),
      ...PARTS.map(([key, tone, label]) => el('p', { class: tone }, el('strong', { class: 'num' }, w[key]), label)));
    tip.hidden = false;
    // beside the column, so it never covers it
    const middle = column.offsetLeft + column.offsetWidth / 2;
    const right = middle + 20;
    tip.style.left = `${right + tip.offsetWidth <= plot.offsetWidth ? right : middle - 20 - tip.offsetWidth}px`;
  };
  plot.append(...ticks, el('ol', { class: 'columns' }, summary.weeks.map((w, i) => {
    const bar = el('div', { class: 'bar-stack' }, PARTS.map(([key, tone]) => {
      if (!w[key]) return null;
      const part = el('i', { class: tone });
      part.style.flexGrow = w[key];
      return part;
    }));
    bar.style.height = `${(total(w) / top) * 100}%`;
    const column = el('li', { tabindex: 0, 'aria-label': `${i === summary.weeks.length - 1 ? 'This week' : `Week of ${day(w.start)}`}: ${PARTS.map(([key, , label]) => `${w[key]} ${label}`).join(', ')}` }, bar, el('span', {}, name(w, i)));
    column.addEventListener('pointerenter', () => show(column, w, i));
    column.addEventListener('focus', () => show(column, w, i));
    column.addEventListener('blur', () => { tip.hidden = true; });
    return column;
  })), tip);

  return el('figure', { class: 'weekly' },
    el('figcaption', {}, el('h3', {}, 'Invoices checked each week'),
      el('ul', { class: 'legend' }, PARTS.map(([, tone, label]) => el('li', { class: tone }, label)))),
    plot,
    el('details', {}, el('summary', {}, 'Show as a table'), el('div', { class: 'scroll' }, el('table', {},
      el('thead', {}, el('tr', {}, el('th', {}, 'Week'), PARTS.map(([, , label]) => el('th', { class: 'end' }, label)))),
      el('tbody', {}, summary.weeks.map((w, i) => el('tr', {}, el('td', {}, name(w, i)), PARTS.map(([key]) => el('td', { class: 'end num' }, w[key])))))))));
}

const bar = (value, most) => {
  const fill = el('i');
  fill.style.width = `${most ? (value / most) * 100 : 0}%`;
  return el('div', { class: 'meter', 'aria-hidden': 'true' }, fill);
};
const wrong = code => CHECKS[code]?.[2] || code;

/** `open` is called with the id of an invoice. */
export function dashboard(summary, { demo, open, back }) {
  const { stopped, checked, passed, waiting, problems, suppliers, largest } = summary;
  const fact = (value, label) => el('div', {}, el('dd', {}, value), el('dt', {}, label));
  const most = Math.max(0, ...problems.map(p => p.count));
  return [
    el('button', { type: 'button', class: 'back', onclick: back }, 'Back to the inbox'),
    el('header', { class: 'dash-top' },
      el('div', { class: `sum ${stopped.count ? 'stop' : 'none'}` }, el('p', { class: 'big' }, el('small', {}, 'AED '), number(stopped.amount, 0)),
        el('h2', {}, `stopped before payment, on ${count(stopped.count, 'invoice')}`)),
      el('dl', { class: 'facts-row' }, fact(checked.toLocaleString('en'), 'invoices checked'),
        fact(checked ? `${Math.round((passed / checked) * 100)}%` : '–', 'passed every check'),
        fact(waiting.toLocaleString('en'), 'waiting for a decision'))),
    weekly(summary),
    el('div', { class: 'halves' },
      el('section', {}, el('h3', {}, 'What goes wrong most'),
        problems.length ? el('ol', { class: 'ranked' }, problems.slice(0, 8).map(p => el('li', {}, el('span', {}, wrong(p.code)), el('b', { class: 'num' }, p.count), bar(p.count, most)))) : el('p', { class: 'none-yet' }, 'No problems yet.'),
        problems.length ? el('p', { class: 'fine' }, 'Number of invoices. One invoice can have more than one problem.') : null),
      el('section', {}, el('h3', {}, 'Suppliers'),
        suppliers.length ? el('div', { class: 'scroll' }, el('table', {},
          el('thead', {}, el('tr', {}, el('th', {}, 'Supplier'), el('th', { class: 'end' }, 'With problems'), el('th', { class: 'end' }, 'Stopped, AED'))),
          el('tbody', {}, suppliers.slice(0, 8).map(s => el('tr', {}, el('td', { dir: 'auto' }, s.name),
            el('td', { class: 'end num' }, `${s.with_problems} of ${s.checked}`), el('td', { class: 'end num' }, number(s.stopped, 0))))))) : el('p', { class: 'none-yet' }, 'No invoices yet.'))),
    largest.length ? el('section', { class: 'largest' }, el('h3', {}, 'Largest invoices stopped'),
      el('ul', {}, largest.map(r => {
        const inside = [el('strong', { dir: 'auto' }, r.supplier), el('span', { class: 'num' }, `AED ${number(r.total)}`), el('small', {}, r.problems.length ? r.problems.map(wrong).join('. ') : 'Rejected by a person'), el('time', { class: 'num' }, day(r.day))];
        return el('li', {}, r.id ? el('button', { type: 'button', onclick: () => open(r.id) }, inside) : el('div', {}, inside));
      }))) : null,
    el('p', { class: 'fine about' }, `${day(summary.from, { day: 'numeric', month: 'long', year: 'numeric' })} to ${day(summary.to, { day: 'numeric', month: 'long', year: 'numeric' })}. Amounts include VAT and count invoices in dirhams only. “Stopped” means a person rejected it, or it says “Don’t pay” and nobody has cleared it.${demo ? ' The earlier weeks are invented. Invoices you check here are added to this week.' : ''}`),
  ].filter(Boolean);
}
