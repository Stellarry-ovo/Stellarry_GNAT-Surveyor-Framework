"""Reduce repeated scalar set conditions without changing unknown semantics.

Finite/cofinite set algebra does not assume a closed list of future categories.
Empty/universal sets remain field predicates: an absent fact stays unknown.
"""
from __future__ import annotations

import json


def simplify_predicate(node):
    if "field" in node or "always" in node:
        return dict(node)
    if "not" in node:
        child = simplify_predicate(node["not"])
        if "not" in child:
            return child["not"]
        leaf = _set(child)
        if leaf:
            return _leaf(leaf[0], not leaf[1], leaf[2])
        for operator, inverse in (("all", "any"), ("any", "all")):
            if operator in child:
                return simplify_predicate({inverse: [{"not": c} for c in child[operator]]})
        return {"not": child}
    operator = "all" if "all" in node else "any"
    children = []
    for raw in node[operator]:
        child = simplify_predicate(raw)
        children.extend(child[operator] if operator in child else [child])
    groups = {}
    rest = []
    for child in children:
        leaf = _set(child)
        if leaf is None:
            rest.append(child)
            continue
        field, complement, values = leaf
        if field not in groups:
            groups[field] = (complement, values)
        else:
            groups[field] = _combine(groups[field], (complement, values), operator)
    rest.extend(_leaf(field, complement, values)
                for field, (complement, values) in groups.items())
    unique = {json.dumps(c, sort_keys=True, ensure_ascii=False): c for c in rest}
    children = list(unique.values())
    # Distributivity and absorption are valid in Kleene's three-valued logic;
    # unlike excluded-middle simplification they preserve unknown facts.
    opposite = "any" if operator == "all" else "all"
    if len(children) > 1:
        groups = [c.get(opposite, [c]) for c in children]
        keyed = [{json.dumps(c, sort_keys=True, ensure_ascii=False): c for c in group}
                 for group in groups]
        common = set.intersection(*(set(group) for group in keyed))
        if common:
            shared = [keyed[0][key] for key in sorted(common)]
            remainder = [[c for key, c in group.items() if key not in common] for group in keyed]
            if all(remainder):
                residual = {operator: [
                    values[0] if len(values) == 1 else {opposite: values}
                    for values in remainder]}
                shared.append(residual)
            return simplify_predicate(shared[0] if len(shared) == 1 else {opposite: shared})
    return children[0] if len(children) == 1 else {operator: children}


def _set(node):
    # Only scalar enums; resource-array "in" means something different.
    field = node.get("field", "")
    if field != "category":
        return None
    op = node.get("op")
    value = node.get("value")
    if op in ("eq", "ne"):
        values = [value]
    elif op in ("in", "not_in") and isinstance(value, list):
        values = value
    else:
        return None
    if any(not isinstance(v, str) for v in values):
        return None
    return field, op in ("ne", "not_in"), frozenset(values)


def _leaf(field, complement, values):
    values = sorted(values)
    if len(values) == 1:
        return {"field": field, "op": "ne" if complement else "eq", "value": values[0]}
    return {"field": field, "op": "not_in" if complement else "in", "value": values}


def _combine(a, b, operator):
    ca, va = a
    cb, vb = b
    if operator == "any":
        c, v = _combine((not ca, va), (not cb, vb), "all")
        return not c, v
    if ca and cb:
        return True, va | vb
    if ca:
        return False, vb - va
    if cb:
        return False, va - vb
    return False, va & vb
