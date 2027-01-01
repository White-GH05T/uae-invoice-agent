// The good and bad example at the top of the homepage, and the copy button.
const hero = document.querySelector('#hero');
for (const button of hero.querySelectorAll('[data-show]')) {
  button.addEventListener('click', () => {
    const show = button.dataset.show;
    for (const b of hero.querySelectorAll('[data-show]')) b.setAttribute('aria-pressed', String(b === button));
    for (const id of ['good', 'bad']) hero.querySelector(`#${id}`).hidden = id !== show;
    hero.classList.toggle('good', show === 'good');
    hero.classList.toggle('stop', show === 'bad');
  });
}

const copy = document.querySelector('#copy');
copy.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(document.querySelector('#snippet').textContent);
    copy.textContent = 'Copied';
  } catch {
    copy.textContent = 'Select the code to copy it';
  }
  setTimeout(() => { copy.textContent = 'Copy'; }, 2000);
});
