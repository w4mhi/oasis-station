// Where the SOUND drawer opens (drawer.js), pure.

/** Under the speaker, its right edge on the speaker's, but never past the screen's
 *  edges (the kiosk's speaker is 230 px from the left of a drawer 320 px wide);
 *  above it when there is no room below. */
export function placement(r, w, h, vw, vh, gap = 4, edge = 8) {
  const left = Math.min(Math.max(edge, r.right - w), Math.max(edge, vw - w - edge));
  const below = r.bottom + gap;
  const top = below + h <= vh - edge || r.top - gap - h < edge ? below : r.top - gap - h;
  return { left, top, maxHeight: vh - top - edge };
}
