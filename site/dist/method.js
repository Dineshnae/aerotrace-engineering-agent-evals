/* AEROTRACE page, file 5 of 5: the Method page.
   Its text is complete without this file, which adds the way to a part, the mark in the table of contents, the copy buttons and
   the size of the archive. app.js calls Method.show(part) for #protocol/<part>: scope, architecture, formulas, grading, tests,
   reproduce, limits, sources. */
(() => {
  'use strict';
  const { esc } = globalThis.Aero, { $, all, current, copy, goTo } = globalThis.Page, view = $('view-protocol');
  const parts = all('.text section', view), links = all('.contents a', view);

  /* ---- the part that is being read, in the table of contents ---- */

  let waiting = false;
  function markPart() {
    waiting = false;
    if (view.hidden) return;
    const atEnd = scrollY + innerHeight >= document.documentElement.scrollHeight - 4;
    const read = atEnd ? parts.at(-1) : parts.filter((part) => part.getBoundingClientRect().top <= innerHeight / 3).at(-1);
    for (const a of links) current(a, a.hash === `#${read?.id}`, 'true');
  }
  addEventListener('scroll', () => {
    if (waiting) return;
    waiting = true;
    requestAnimationFrame(markPart);
  }, { passive: true });

  /* ---- a button beside every command, and line breaks between its words only, never after a hyphen ---- */

  for (const box of all('.command', view)) {
    const [code] = all('code', box), text = code.textContent, button = document.createElement('button');
    code.innerHTML = text.split(/(\s+)/).map((word) => (word.trim() ? `<span>${esc(word)}</span>` : word)).join('');
    button.type = 'button';
    button.className = 'link';
    button.textContent = 'Copy';
    button.title = `Copy ${text.split('\n')[0]}`;
    button.addEventListener('click', () => copy(text, button, code));
    box.append(button);
  }

  /* ---- size and checksum of the archive, from the file that is published with it ---- */

  let asked = false;
  async function describeArchive() {
    if (asked) return;
    asked = true;
    const release = await fetch('downloads/release.json').then((r) => (r.ok ? r.json() : null)).catch(() => null);
    if (!Number.isFinite(release?.bytes) || !/^[0-9a-f]{64}$/.test(release.sha256)) return;
    $('m-release').innerHTML = `The archive is ${Math.round(release.bytes / 1000)} kB. Its SHA-256 is <code>${release.sha256}</code>.`;
  }

  function show(id) {
    const part = parts.find((p) => p.id === `protocol/${id}`);
    describeArchive();
    if (part) goTo(part);
    markPart();
  }

  globalThis.Method = { show };
})();
