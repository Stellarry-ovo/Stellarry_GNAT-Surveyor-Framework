"""Batch only after the existing early filters. Commit no partial results."""
from .conditions import Conditions, normalized
from .parallel_rules import RuleDevice, LANES
from .scoring_systems import finish_score, select_system
from .template_registry import score_flag_bit, score_flag_mask
from ..integrations.calibration_progress import compatible_device


def _compile(system):
    required, encoded, composite = 0, [], []
    for index, rule in enumerate(system["rules"]):
        node = normalized(rule["when"])
        if node.get("op") in ("truthy", "falsy") and node.get("field", "").startswith("flags."):
            mask = score_flag_bit(node["field"][6:])
            required |= mask
            encoded.append((mask, mask if node["op"] == "truthy" else 0, rule["points"]))
        else:
            composite.append((index, node, rule["points"]))
            encoded.append(None)
    return required, encoded, composite


class BatchScorer:
    def __init__(self, session):
        self.session = session
        self.device = None
        self.disabled = False
        self.completed = 0
        self.profile = None

    def close(self):
        if self.device is not None:
            self.device.close()
            self.device = None

    def score(self, data, items, bands, minimum):
        """None requests exact scalar replay, including missing-field errors."""
        if self.disabled or not items:
            return None
        if self.profile is not data:
            systems = data.get("scoring_systems") or (data,)
            fields = data.get("required_fields", ())
            # Flat profiles use the entire declared mask, even when a
            # composite predicate could short-circuit with a missing fact.
            self.strict_mask = (score_flag_mask(fields) if not data.get("scoring_systems")
                                and all(f.startswith("flags.") or f == "category" for f in fields)
                                else 0)
            self.supported = all(len(s["rules"]) <= LANES for s in systems)
            self.plans = {s["id"]: _compile(s) for s in systems} if self.supported else {}
            self.profile = data
        base = int(data.get("base_score", 0))
        if not self.supported or not -(2**31) <= minimum < 2**31:
            return None
        # A singleton costs more to transfer than to evaluate locally.
        parallel = len(items) > 1
        if parallel and self.device is None:
            try:
                ordinal = getattr(self.session, "compute_device", ...)
                if ordinal is ...:
                    ordinal = compatible_device()
                if ordinal is None:
                    self.disabled = True
                    return None
                self.device = RuleDevice(ordinal)
            except Exception:
                self.disabled = True
                return None
        rows, selected = [], []
        for item in items:
            conditions = Conditions(item)
            system = select_system(data, conditions)
            flags = item.get("score_flags")
            if flags is None or not 0 <= int(flags) < 2**64:
                return None
            known = item.get("score_flags_known_mask")
            if self.strict_mask and (known is None or self.strict_mask & ~int(known)):
                return None
            required, encoded, composite = self.plans[(system or data)["id"]]
            if known is not None and required & ~int(known):
                return None
            rules = encoded.copy()
            for index, node, points in composite:
                match, pending = conditions.check_normalized(node)
                if pending:
                    return None
                rules[index] = (0, int(not match), points)
            rows.append((int(flags), minimum, base, rules))
            selected.append((conditions, system))
        if parallel:
            try:
                results = self.device.execute(rows)
            except Exception:
                self.disabled = True
                self.close()
                return None
        else:
            flags, _, _, rules = rows[0]
            matches = [(flags & mask) == expected for mask, expected, _ in rules]
            score = base + sum(rule[2] for rule, match in zip(rules, matches) if match)
            results = [(score, score >= minimum, matches)]
        batch = []
        for item, (conditions, system), (score, passed, matches) in zip(items, selected, results):
            details = [{"label": "起始分", "points": base}] if base else []
            details.extend({"label": rule.get("name") or "未命名评分项", "points": rule["points"]}
                           for rule, match in zip((system or data)["rules"], matches) if match)
            batch.append((finish_score(data, item, bands, conditions, system, details, score), passed))
        if parallel:
            self.completed += len(batch)
        return batch
