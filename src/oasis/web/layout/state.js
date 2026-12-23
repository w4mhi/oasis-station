// One state class per masthead card (css/cards.css, CARD STATES): up, warn,
// down or absent; null clears it, because no answer is never coloured.
const CARD_STATES = ['up', 'warn', 'down', 'absent'];

export function cardState(card, state) {
  CARD_STATES.forEach((s) => card.classList.toggle(s, s === state));
}
