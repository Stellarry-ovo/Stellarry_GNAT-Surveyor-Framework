"""Lower version-owned grade names to score intervals before device compilation."""


def lower_grade_predicates(node, grades):
    if isinstance(node, list):
        return [lower_grade_predicates(child, grades) for child in node]
    for key in ("all", "any"):
        if key in node:
            return {key: [lower_grade_predicates(child, grades) for child in node[key]]}
    if "not" in node:
        return {"not": lower_grade_predicates(node["not"], grades)}
    if node.get("field") != "grade":
        return node
    op = node["op"]
    if op in {"gt", "gte", "lt", "lte"}:
        ordered = [b["name"] for b in grades]
        if node["value"] not in ordered:
            raise ValueError("筛选器使用了评分版本中不存在的评级")
        index = ordered.index(node["value"])
        values = {"gt": ordered[:index], "gte": ordered[:index+1],
                  "lt": ordered[index+1:], "lte": ordered[index:]}[op]
        return lower_grade_predicates({"field":"grade", "op":"in", "value":values}, grades)
    if op not in {"eq", "ne", "in", "not_in"}:
        raise ValueError("评级筛选只支持相等或集合成员判断")
    names = node["value"] if op in {"in", "not_in"} else [node["value"]]
    allowed = {band["name"] for band in grades}
    if set(names) - allowed:
        raise ValueError("筛选器使用了评分版本中不存在的评级")
    ranges = []
    for index, band in enumerate(grades):
        if band["name"] not in names:
            continue
        clauses = []
        if index != len(grades) - 1:
            clauses.append({"field": "score", "op": "gte", "value": band["minimum"]})
        if index:
            clauses.append({"field": "score", "op": "lt", "value": grades[index - 1]["minimum"]})
        ranges.append(clauses[0] if len(clauses) == 1 else {"all": clauses})
    rule = ({"any": ranges} if ranges else
            {"all": [{"field": "score", "op": "lt", "value": 0},
                     {"field": "score", "op": "gte", "value": 0}]})
    return {"not": rule} if op in {"ne", "not_in"} else rule
