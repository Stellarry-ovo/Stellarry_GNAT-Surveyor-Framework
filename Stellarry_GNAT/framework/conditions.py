"""Shared three-valued conditions. Only syntax is cached across planets."""
from functools import lru_cache
import json

from .predicate_simplification import simplify_predicate
from .template_registry import evaluate_rule, score_flag_bit


class MissingFacts(ValueError):
    def __init__(self, fields):
        self.fields = frozenset(fields)
        super().__init__("缺少评分字段：" + "、".join(sorted(self.fields)))


@lru_cache(maxsize=2048)
def _compile(text):
    return simplify_predicate(json.loads(text))


def normalized(rule):
    if isinstance(rule, list):
        rule = {"all":rule}
    return _compile(json.dumps(rule, sort_keys=True, ensure_ascii=False))


class Conditions:
    def __init__(self, context):
        self.context = context
        self.memo = {}

    def check(self, rule):
        return self._eval(normalized(rule))

    def check_normalized(self, node):
        return self._eval(node)

    def require(self, rule):
        result, missing = self.check(rule)
        if missing:
            raise MissingFacts(missing)
        return result

    def require_gates(self, gates):
        # Gates are already simplified and sorted by the intersection planner.
        result, missing = self._eval({"all": [gate.rule for gate in gates]})
        if missing:
            raise MissingFacts(missing)
        return result

    def _eval(self, node):
        if node.get("always"):
            return True, frozenset()
        if "not" in node:
            value, missing = self._eval(node["not"])
            return (None if value is None else not value), missing
        for key, decisive in (("all", False), ("any", True)):
            if key in node:
                pending = set()
                for child in node[key]:
                    value, missing = self._eval(child)
                    if value is decisive:
                        return value, frozenset()
                    pending.update(missing)
                return (None if pending else not decisive), frozenset(pending)
        field, op = node["field"], node["op"]
        inverse = {"falsy":"truthy", "ne":"eq", "not_in":"in"}
        base = inverse.get(op, op)
        operand = node.get("value")
        if isinstance(operand, (list, dict)):
            operand = json.dumps(operand, sort_keys=True)
        key = field, base, type(node.get("value")), operand
        if key not in self.memo:
            ctx = self.context
            flag = "grass" if field == "score_with_grass" else field.removeprefix("flags.")
            if field.startswith("flags.") or field == "score_with_grass":
                known = ctx.get("score_flags_known_mask")
                available = ctx.get("score_flags") is not None and (
                    known is None or bool(int(known) & score_flag_bit(flag)))
                if field == "score_with_grass":
                    available = available and ctx.get("score") is not None
            else:
                available = ctx.get(field) is not None
            self.memo[key] = evaluate_rule({**node,"op":base}, ctx) if available else None
        value = self.memo[key]
        if value is None:
            return None, frozenset((field,))
        return (not value if op in inverse else value), frozenset()
