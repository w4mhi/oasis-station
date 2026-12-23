/*
 * print-pdf.js — send generated PDF bytes to the printer.
 *
 * The ICS forms each fill the OFFICIAL FEMA PDF with pdf-lib and offer it as a
 * download. Printing used to be a different artifact entirely: window.print()
 * on the HTML page, styled by an @media print block into a careful imitation of
 * the form. This is what lets the Print button emit the real thing, so what
 * comes out of the printer is the document an incident commander expects rather
 * than a lookalike.
 *
 * IT LIVES HERE BECAUSE OF THE TWO TRAPS BELOW. Four forms would otherwise
 * carry four copies of a mechanism whose failure modes are both silent, and a
 * copy that drifts is a form that prints blank with nothing in the console.
 *
 * TRAP ONE — THE FRAME MUST NOT BE `display: none`.
 * Chromium will not instantiate its PDF viewer in a hidden frame. print() then
 * fires on an empty document and produces a blank sheet, with no error anywhere
 * and nothing to notice until somebody picks the paper up. Off-screen with real
 * dimensions is the shape that works, which is why the style string below is a
 * named export a test can assert on rather than a literal in four files.
 *
 * TRAP TWO — THE FRAME MUST OUTLIVE THE DIALOG.
 * print() does not block in Chromium. Removing the iframe on the next line -
 * the obvious place - cancels the job while the operator is still looking at
 * the dialog. Cleanup is on a timer, and the timer is a ceiling on how long
 * somebody might leave that dialog open, not a guess about the printer.
 *
 * A THIRD THING THAT IS NOT THIS FILE'S JOB: whether pdf-lib and the template
 * are present at all. The caller knows that - every ICS page already reports it
 * in its .lib-status line - and the caller owns the fallback to window.print().
 * A print button that silently does nothing is worse than one that prints the
 * old thing.
 *
 * An ES module. The pure parts (FRAME_STYLE, CLEANUP_MS) import under node --test.
 */

// Off-screen, NOT hidden. See trap one. 1px is enough for the plugin to
// instantiate; the frame is never seen either way.
export const FRAME_STYLE = 'position:fixed;left:-10000px;top:0;width:1px;height:1px;border:0';

// See trap two. Sixty seconds is how long a person might reasonably leave a
// print dialog open, not an estimate of how long printing takes.
export const CLEANUP_MS = 60000;

/* Print a PDF held in memory.
   bytes  — Uint8Array from pdf-lib's doc.save()
   opts   — { onError(err), cleanupMs, document }
   Returns the iframe, or null if it could not be created. Never throws: a
   failure calls opts.onError so the caller can fall back. */
export function printBytes(bytes, opts) {
  const o = opts || {};
  const doc = o.document || (typeof document !== 'undefined' ? document : null);
  if (!doc || typeof URL === 'undefined' || !URL.createObjectURL) {
    if (o.onError) o.onError(new Error('no document or object URLs available'));
    return null;
  }

  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
  const frame = doc.createElement('iframe');
  let done = false;

  function cleanup() {
    if (done) return;
    done = true;
    try { URL.revokeObjectURL(url); } catch (e) { /* already gone */ }
    if (frame.parentNode) frame.parentNode.removeChild(frame);
  }

  frame.setAttribute('aria-hidden', 'true');
  frame.style.cssText = FRAME_STYLE;
  frame.addEventListener('load', () => {
    try {
      frame.contentWindow.focus();
      frame.contentWindow.print();
    } catch (e) {
      cleanup();
      if (o.onError) o.onError(e);
      return;
    }
    setTimeout(cleanup, o.cleanupMs || CLEANUP_MS);
  });
  frame.src = url;
  doc.body.appendChild(frame);
  return frame;
}
