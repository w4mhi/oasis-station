// A feature's settings, as Setup shows them (manifest "setup": its setup.html,
// setup.js exporting mount(root, options), setup.css): mounted by the Setup panel
// and by a page's SETTINGS drawer (js/settings-drawer.js), one copy of each. Its
// password fields get the eye that shows what was typed (js/password-reveal.js).

import { initAll as revealPasswords } from '/js/password-reveal.js';
import { apply as applyTexts, t } from '/js/texts.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

/** f: a row of /api/setup/features ({id, setup: its base URL}); options go to its mount. */
export async function mountSettings(f, body, options = {}) {
  try {
    if (!document.querySelector(`link[data-plugin="${CSS.escape(f.id)}"]`)) {
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = `${f.setup}.css`;
      css.dataset.plugin = f.id;
      document.head.append(css);
    }
    const [html, mod] = await Promise.all([
      fetch(`${f.setup}.html`, { cache: 'no-cache' }).then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.text();
      }),
      import(`${f.setup}.js`),
    ]);
    body.innerHTML = html;
    applyTexts(body);
    await mod.mount(body, options);
    revealPasswords(body);                  // every secret a section asks for has its eye (a key, a password)
  } catch (err) {
    body.innerHTML = `<p class="setup-msg err">${esc(t('setup.section.failed', { error: err.message }))}</p>`;
  }
}
