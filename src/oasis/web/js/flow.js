// A service's flow (the plugin's provider) in words: the lead (left of a card's
// bar) and the reading (right of it), joined for a surface with no bar.
export function flowText(flow, t) {
  if (!flow) return '';
  return [flow.lead, flow.reading].filter((x) => x && x.key).map((x) => t(x.key, x.vars)).join(' · ');
}
