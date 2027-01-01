// The twelve checks as tiles, and a replay that is slow enough to follow.
import { calm, el, pause } from './dom.js';

// code: [tile, the part of the invoice it looks at, its name when something is wrong]
export const CHECKS = {
  reading: ['Reading', null, 'A value could not be confirmed'],
  required_fields: ['Details', null, 'Details are missing'],
  trn: ['Tax numbers', 'supplier_trn', 'Tax number is wrong or missing'],
  supplier: ['Supplier', 'supplier_name', 'Supplier is not confirmed'],
  maths: ['Maths', 'total', 'Numbers don’t add up'],
  vat: ['VAT', 'vat_total', 'VAT is wrong or unclear'],
  currency: ['Currency', 'total', 'Not in dirhams'],
  bank: ['Bank account', 'iban', 'Bank account changed or invalid'],
  duplicate: ['Sent before', 'invoice_number', 'Sent more than once'],
  purchase_order: ['Order', 'po_number', 'Doesn’t match the order'],
  dates: ['Date', 'invoice_date', 'Old or future date'],
  instructions: ['Hidden notes', 'quote', 'Tries to give instructions'],
  ai_unavailable: ['AI', null, 'The AI was not available'],
};
const RESULT = { pass: ['good', 'OK'], review: ['look', 'Check'], block: ['stop', 'Problem'] };

export const toneOf = check => RESULT[check.level][0];
export const placeOf = check => (check.code === 'trn' && check.title.includes('another company') ? 'buyer_trn' : CHECKS[check.code]?.[1]);

export function board(passed = false) {
  const tiles = Object.entries(CHECKS).filter(([code]) => code !== 'ai_unavailable');
  return el('ol', { class: 'board', 'aria-label': 'The 12 checks' }, tiles.map(([code, [name]]) =>
    el('li', { 'data-code': code, class: passed ? 'good' : null }, el('strong', {}, name), el('span', {}, passed ? 'OK' : 'Waiting'))));
}

/** Goes through finished checks one at a time. `find` returns the part of the invoice for a check, or a list. Returns false when `stale()`. */
export async function replay(tiles, checks, { find, stale, pace = 90 }) {
  const wait = calm() ? 0 : pace;
  for (const tile of tiles.children) {
    tile.className = '';
    tile.lastChild.textContent = 'Waiting';
  }
  for (const check of checks) {
    const tile = [...tiles.children].find(t => t.dataset.code === check.code);
    const spots = [find(check)].flat().filter(Boolean);
    const [tone, word] = RESULT[check.level];
    for (const spot of spots) spot.classList.add('looking');
    tile?.classList.add('now');
    if (wait) await pause(wait);
    for (const spot of spots) spot.classList.remove('looking');
    if (stale()) return false;
    if (tile) {
      tile.className = tone;
      tile.lastChild.textContent = word;
    }
    if (check.level !== 'pass') {
      for (const spot of spots) spot.classList.add('found', tone);
      if (wait) await pause(wait * 3); // long enough to see it
      if (stale()) return false;
    }
  }
  return true;
}
