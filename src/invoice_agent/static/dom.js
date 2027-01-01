/** el('p', { class: 'x' }, 'text', child, …). Text is always added as text, never as HTML. */
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, '');
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  node.append(...children.flat().filter(c => c != null && c !== false));
  return node;
}

export const number = (value, digits = 2) => Number(value).toLocaleString('en', { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
export const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
export const took = ms => (ms < 1 ? 'less than 1 ms' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} seconds`);
