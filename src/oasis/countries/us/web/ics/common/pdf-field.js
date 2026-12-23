// One field of a FEMA PDF, filled. Pure but for the global PDFLib: imports under node --test.

// A value too wide for its field is drawn smaller instead of clipped (a long call/name, a full
// date). Measured in Helvetica, the font pdf-lib draws flattened fields in.
const FIT_MIN_PT = 5;

function pageOf(doc, widget) {
  const pages = doc.getPages();
  const ref = widget.P();
  const byRef = ref && pages.find((p) => p.ref === ref);
  if (byRef) return byRef;
  const own = doc.context.getObjectRef(widget.dict);
  return pages.find((p) => (p.node.Annots()?.asArray() || []).includes(own)) || null;
}

// FEMA's signature boxes are signature fields, which pdf-lib cannot fill: the
// typed words are drawn in the box.
function drawInBox(form, field, font, text) {
  const widget = field.acroField.getWidgets()[0];
  const page = widget && pageOf(form.doc, widget);
  if (!page) throw new Error('signature box not on a page');
  const r = widget.getRectangle();
  let size = Math.min(10, Math.max(FIT_MIN_PT, r.height - 3));
  const wide = font.widthOfTextAtSize(text, size);
  if (wide > r.width - 4) size = Math.max(FIT_MIN_PT, (size * (r.width - 4)) / wide);
  page.drawText(text, { x: r.x + 2, y: r.y + Math.max(1, (r.height - size) / 2), size, font });
}

/** Throws when the template has no such field, so callers keep their own handling. */
export function fillField(form, font, name, value) {
  const text = value || '';
  const any = form.getField(name);
  if (any instanceof globalThis.PDFLib.PDFSignature) {
    if (text) drawInBox(form, any, font, text);
    return;
  }
  const field = form.getTextField(name);
  field.setText(text);
  if (!text || field.isMultiline()) return;
  const widget = field.acroField.getWidgets()[0];
  if (!widget) return;
  const room = widget.getRectangle().width - 4;
  const da = field.acroField.getDefaultAppearance() || '';
  const m = da.match(/([\d.]+)\s+Tf/);
  const size = m && Number(m[1]) > 0 ? Number(m[1]) : 10;
  const wide = font.widthOfTextAtSize(text, size);
  if (wide > room) field.setFontSize(Math.max(FIT_MIN_PT, Math.floor((size * room / wide) * 10) / 10));
}
