"""The feature graph, from the manifests: what each feature needs, and what
provides it (decided 2026-10-05). Nothing here depends on the order of any
list: each feature declares only its own edges, and an install order is
computed from them.

A need (manifest "needs") names one of:
  - a feature id ("traffic");
  - a capability ("sdr"), provided by every feature listing it under
    "capabilities" (an RTL-SDR or the Pluto);
  - a country pack ("country:us").
When several features could provide a need and none is installed, the
operator chooses; this never guesses.
"""
from oasis.common import features


def _manifests(ms):
    return features.nodes() if ms is None else ms


def providers(need, ms=None):
    """The features that meet a need, sorted."""
    ms = _manifests(ms)
    if need.startswith("country:"):
        cc = need.partition(":")[2]
        return [cc] if ms.get(cc, {}).get("kind") == "country" else []
    return sorted(pid for pid, m in ms.items() if pid == need or need in m.get("capabilities", []))


def needs(feature, ms=None):
    return list(_manifests(ms).get(feature, {}).get("needs", []))


def met(need, have, ms=None):
    return any(p in have for p in providers(need, ms))


def plan_install(feature, have=(), choices=None, ms=None, ticked=()):
    """{"order": [features to install first, then `feature`], "choose": [{need,
    for, providers}]}. A need already met by `have` adds nothing; one provider
    is pulled in (and what it needs, first); several are a choice, unless
    `choices` ({need: feature}) names one or one of them is `ticked` (the
    operator's queue). Raises ValueError on a loop."""
    ms = _manifests(ms)
    have, choices, ticked = set(have), choices or {}, set(ticked)
    order, choose = [], []

    def visit(fid, path):
        for need in needs(fid, ms):
            if met(need, have | set(order), ms):
                continue
            provs = providers(need, ms)
            if choices.get(need) in provs:
                provs = [choices[need]]
            elif any(p in ticked for p in provs):
                provs = [next(p for p in provs if p in ticked)]
            if len(provs) != 1:
                choose.append({"need": need, "for": fid, "providers": provs})
                continue
            p = provs[0]
            if p in path:
                raise ValueError(f"{feature}: needs loop through {p}")
            visit(p, path | {p})
            if p not in have and p not in order:
                order.append(p)
    visit(feature, {feature})
    return {"order": order + ([feature] if feature not in have else []), "choose": choose}


def dependents(feature, have, ms=None):
    """The features in `have` that would lose a need if `feature` went: each
    need `feature` provides that no other installed feature provides."""
    ms = _manifests(ms)
    rest = set(have) - {feature}
    return sorted(fid for fid in rest
                  if any(feature in providers(n, ms) and not met(n, rest, ms) for n in needs(fid, ms)))


def plan_remove(feature, have, pulled=(), ms=None):
    """{"remove": [its options, feature, then what was pulled in only for it],
    "refused_by": [features that still need it]}. The cascade takes only pulled
    features this removal leaves unneeded, never one the operator chose."""
    ms = _manifests(ms)
    have = set(have)
    own = sorted(o for o in have if ms.get(o, {}).get("parent") == feature)      # its options go with it
    still = dependents(feature, have - set(own), ms)
    if still:
        return {"remove": [], "refused_by": still}
    gone, left = [*own, feature], have - set(own) - {feature}
    candidates = set(pulled) & set().union(closure(feature, ms), *(closure(o, ms) for o in own))
    changed = True
    while changed:
        changed = False
        for f in sorted(candidates & left):
            if not dependents(f, left, ms):
                gone.append(f)
                left.discard(f)
                changed = True
    return {"remove": gone, "refused_by": []}


def conflicts(feature, ms=None):
    """The features `feature` cannot be installed beside (manifest "conflicts",
    read both ways)."""
    ms = _manifests(ms)
    mine = set(ms.get(feature, {}).get("conflicts", []))
    return mine | {f for f, m in ms.items() if feature in m.get("conflicts", [])}


def plan_queue(install, remove, have, pulled=(), choices=None, ms=None):
    """Setup's queue: what the operator switched on (`install`) and off
    (`remove`), as one plan: {"remove": [...], "install": [...], "why": {id:
    {"for": feature} | {"with": feature} | {"unneeded": True}}, "choose": [...],
    "refused": [{"feature", "by"}], "conflicts": [{"feature", "with"}]} (an
    install beside what it cannot share the station with is left out). A need a
    ticked feature provides is that one's, whatever the list's order. Removals come first (each by plan_remove,
    retried while one frees another: Winlink before AX.25), then installs
    against what is left, each with what it needs before it."""
    ms = _manifests(ms)
    have, pulled = set(have), set(pulled)
    wanted_on = [f for f in dict.fromkeys(install) if f in ms]
    todo = [f for f in dict.fromkeys(remove) if f in have and f not in wanted_on]
    out_rm, out_in, why, choose = [], [], {}, []
    progress = True
    while todo and progress:
        progress = False
        for f in list(todo):
            p = plan_remove(f, have, pulled, ms)
            if p["refused_by"]:
                continue
            for g in p["remove"]:
                if g not in out_rm:
                    out_rm.append(g)
                if g != f and g not in remove:
                    why[g] = {"with": f} if ms.get(g, {}).get("parent") == f else {"unneeded": True}
            have -= set(p["remove"])
            todo.remove(f)
            progress = True
    refused = [{"feature": f, "by": dependents(f, have, ms)} for f in todo]
    clashes = []
    for f in wanted_on:
        if f in have or f in out_in:
            continue
        p = plan_install(f, have | set(out_in), choices, ms, ticked=wanted_on)
        clash = sorted(c for g in p["order"] for c in conflicts(g, ms) if c in have or c in out_in)
        if clash:
            clashes.append({"feature": f, "with": clash})
            continue
        choose += [c for c in p["choose"] if c["need"] not in {d["need"] for d in choose}]    # one question per need
        for g in p["order"]:
            if g not in out_in and g not in have:
                out_in.append(g)
                if g != f and g not in wanted_on:
                    why[g] = {"for": f}
    return {"remove": out_rm, "install": out_in, "why": why, "choose": choose, "refused": refused,
            "conflicts": clashes}


def _reach(feature, ms):
    """Every feature reachable through needs, through any provider; it holds
    `feature` itself only when a need loops back."""
    seen, todo = set(), [feature]
    while todo:
        for need in needs(todo.pop(), ms):
            for p in providers(need, ms):
                if p not in seen:
                    seen.add(p)
                    todo.append(p)
    return seen


def options_of(feature, ms=None):
    return sorted(oid for oid, n in _manifests(ms).items() if n.get("parent") == feature)


def closure(feature, ms=None):
    """Every feature `feature` may need (for the import rule: a plugin
    imports only what it may need)."""
    return _reach(feature, _manifests(ms)) - {feature}


def problems(ms=None):
    """What is wrong with the shipped graph: a need nothing provides, or a
    loop through providers."""
    ms = _manifests(ms)
    out = []
    for fid in sorted(ms):
        for need in needs(fid, ms):
            if not providers(need, ms):
                out.append(f"{fid}: nothing provides {need!r}")
        if fid in _reach(fid, ms):
            out.append(f"{fid}: needs loop back to itself")
    return out
