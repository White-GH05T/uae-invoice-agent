// The good and bad example at the top of the homepage.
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
