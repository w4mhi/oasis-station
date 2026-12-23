// The on-screen keyboard's model, pure (osk.js draws and wires it): its layers,
// and what a key does to a field's text and caret.

// Each layer: rows of keys. A key is a character, or a command in braces:
// {shift} {back} {123} {abc} {sym} {space} {ok} {hide}.
export const LAYERS = {
  abc: [
    ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'],
    ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l'],
    ['{shift}', 'z', 'x', 'c', 'v', 'b', 'n', 'm', '{back}'],
    ['{123}', ',', '{space}', '.', '-', '{ok}', '{hide}'],
  ],
  num: [
    ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'],
    ['@', '#', '$', '&', '*', '(', ')', "'", '"'],
    ['{sym}', '%', '-', '+', '=', '/', ';', ':', '{back}'],
    ['{abc}', ',', '{space}', '.', '?', '{ok}', '{hide}'],
  ],
  sym: [
    ['~', '`', '|', '^', '_', '<', '>', '[', ']', '\\'],
    ['{', '}', '!', '€', '£', '¥', '°', '·', '§'],
    ['{123}', '‹', '›', '«', '»', '¡', '¿', '±', '{back}'],
    ['{abc}', ',', '{space}', '.', '!', '{ok}', '{hide}'],
  ],
};

export const isCommand = (key) => key.length > 2 && key.startsWith('{') && key.endsWith('}');

/** A character typed at the selection: {value, caret}. maxLength (or -1) is kept. */
export function insert(value, start, end, ch, maxLength = -1) {
  const next = value.slice(0, start) + ch + value.slice(end);
  if (maxLength >= 0 && next.length > maxLength) return { value, caret: start };
  return { value: next, caret: start + ch.length };
}

/** Backspace: the selection, else the character before the caret. */
export function back(value, start, end) {
  if (start !== end) return { value: value.slice(0, start) + value.slice(end), caret: start };
  if (start === 0) return { value, caret: 0 };
  return { value: value.slice(0, start - 1) + value.slice(start), caret: start - 1 };
}

/** The character a letter key types: upper case while shifted. */
export const shifted = (key, shift) => (shift && /^[a-z]$/.test(key) ? key.toUpperCase() : key);

/** Whether a field takes the keyboard: text-like inputs and textareas, enabled and writable. */
export function takes(el) {
  if (!el || el.disabled || el.readOnly) return false;
  if (el.tagName === 'TEXTAREA') return true;
  if (el.tagName !== 'INPUT') return false;
  return ['text', 'search', 'password', 'email', 'url', 'tel', 'number', ''].includes((el.getAttribute('type') || '').toLowerCase());
}
