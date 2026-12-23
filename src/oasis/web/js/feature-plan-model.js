// What a feature plan says (feature-plan.js draws it): pure, so it is tested
// without a page. A plan is /api/setup/plan's reply.

const others = (list, feature) => list.filter((f) => f.id !== feature);

// A plain install with nothing else to say runs at once; anything more is shown.
export function needsConfirm(p) {
  return !p.selected || p.choose.length > 0 || others(p.install, p.feature).length > 0;
}

// The plan's lines: [text key, values], in the order they are read.
export function lines(p) {
  const self = (p.install.concat(p.remove).find((f) => f.id === p.feature) || {}).title || p.feature;
  const names = (list) => list.map((f) => f.title).join(', ');
  const moreIn = others(p.install, p.feature);
  const moreOut = others(p.remove, p.feature);
  const out = [];
  if (p.refused_by.length) out.push(['setup.plan.refused', { feature: self, names: names(p.refused_by) }]);
  if (moreIn.length) out.push(['setup.plan.also_install', { feature: self, names: names(moreIn) }]);
  if (moreOut.length) out.push(['setup.plan.also_remove', { feature: self, names: names(moreOut) }]);
  if (!p.selected && !moreOut.length && !p.refused_by.length) out.push(['setup.plan.remove_one', { feature: self }]);
  return { self, out };
}
