// The on-screen keyboard's model (web/js/osk-model.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { LAYERS, back, insert, isCommand, shifted, takes } from '../../src/oasis/web/js/osk-model.js';

test('a key types at the caret, over a selection, within the field\'s length', () => {
  assert.deepEqual(insert('abd', 2, 2, 'c'), { value: 'abcd', caret: 3 });
  assert.deepEqual(insert('abXYd', 2, 4, 'c'), { value: 'abcd', caret: 3 });
  assert.deepEqual(insert('abcd', 4, 4, 'e', 4), { value: 'abcd', caret: 4 });   // full: nothing typed
});

test('backspace takes the selection, else the character before the caret', () => {
  assert.deepEqual(back('abcd', 2, 2), { value: 'acd', caret: 1 });
  assert.deepEqual(back('abcd', 1, 3), { value: 'ad', caret: 1 });
  assert.deepEqual(back('abcd', 0, 0), { value: 'abcd', caret: 0 });
});

test('shift capitalises letters only', () => {
  assert.equal(shifted('a', true), 'A');
  assert.equal(shifted('1', true), '1');
  assert.equal(shifted('a', false), 'a');
});

test('every layer can type, erase, finish and switch back', () => {
  for (const [name, rows] of Object.entries(LAYERS)) {
    const keys = rows.flat();
    for (const cmd of ['{back}', '{space}', '{ok}', '{hide}']) assert.ok(keys.includes(cmd), `${name} ${cmd}`);
    assert.ok(keys.some((k) => !isCommand(k)), name);
  }
  assert.ok(LAYERS.abc.flat().includes('{123}') && LAYERS.num.flat().includes('{abc}') && LAYERS.sym.flat().includes('{abc}'));
  assert.equal(isCommand('{'), false);                       // a brace is a character
});

test('text fields take the keyboard; buttons, checkboxes and disabled ones do not', () => {
  const input = (type, more = {}) => ({ tagName: 'INPUT', getAttribute: () => type, ...more });
  assert.ok(takes(input('password')) && takes(input('search')) && takes(input(null)));
  assert.ok(!takes(input('checkbox')) && !takes(input('range')) && !takes(input('text', { disabled: true })));
  assert.ok(takes({ tagName: 'TEXTAREA' }) && !takes({ tagName: 'BUTTON' }) && !takes(null));
});
