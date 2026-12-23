// A message's text into the player's parts (speech/web/message.js), and Morse's keying.
import test from 'node:test';
import assert from 'node:assert/strict';
import { parse, partsOf } from '../../src/oasis/plugins/speech/web/message.js';
import { keying } from '../../src/oasis/plugins/speech/web/tones.js';

test('plain words are one sentence', () => {
  assert.deepEqual(parse('  The time is ten hundred Zulu. '), [{ text: 'The time is ten hundred Zulu.' }]);
  assert.deepEqual(parse(''), []);
});

test('Morse, the chime and a pause are sounds between the words, in order', () => {
  assert.deepEqual(parse('<morse hz=780>VVV</morse>ISS, in ten minutes.'),
    [{ tone: 'morse', args: ['VVV', 780] }, { text: 'ISS, in ten minutes.' }]);
  assert.deepEqual(parse('<chime/>Zulu.<pause ms=1000/>Local.'),
    [{ tone: 'chime' }, { text: 'Zulu.' }, { pause: 1000 }, { text: 'Local.' }]);
  assert.deepEqual(parse('Hello <morse>CQ CQ</morse> again'),
    [{ text: 'Hello' }, { tone: 'morse', args: ['CQ CQ', 620] }, { text: 'again' }]);
  assert.deepEqual(parse('<morse hz=780>VVV</morse>'), [{ tone: 'morse', args: ['VVV', 780] }]);
});

test('a tag it does not know is never read aloud, and Morse left open says nothing more', () => {
  assert.deepEqual(parse('One <b>two</b> three'), [{ text: 'One' }, { text: 'two' }, { text: 'three' }]);
  assert.deepEqual(parse('Start <morse>SOS'), [{ text: 'Start' }]);
});

test('a rule\'s message is its key rendered, each sentence under its cache tag', () => {
  const say = (key, vars) => `<chime/>${key} ${vars.utc}.<pause ms=1000/>${vars.local}.`;
  assert.deepEqual(partsOf({ say: 'speech.say.hour', tag: 'TIME' }, say, { utc: 'ten', local: 'three' }),
    [{ tone: 'chime' }, { text: 'speech.say.hour ten.', tag: 'TIME' }, { pause: 1000 }, { text: 'three.', tag: 'TIME' }]);
  assert.deepEqual(partsOf({ say: 'k' }, () => 'Hi.'), [{ text: 'Hi.' }]);
});

test('Morse keying: one dit between elements, three between letters, seven between words', () => {
  assert.deepEqual(keying('V'), [[1, 1], [1, 1], [1, 1], [3, 7]]);
  assert.deepEqual(keying('et a'), [[1, 3], [3, 7], [1, 1], [3, 7]]);
  assert.deepEqual(keying('~'), []);                              // no code: left out
  assert.equal(keying('VVV').length, 12);
});

test('the station\'s own words for a message replace the language key\'s', async () => {
  const { fill } = await import('../../src/oasis/plugins/speech/web/message.js');
  assert.equal(fill('{name} in {minutes}. {other}', { name: 'ISS', minutes: 'ten' }), 'ISS in ten. {other}');
  assert.deepEqual(partsOf({ say: 'k', text: '<chime/>{name} is up.', tag: 'T' }, () => 'never asked', { name: 'ISS' }),
    [{ tone: 'chime' }, { text: 'ISS is up.', tag: 'T' }]);
});
