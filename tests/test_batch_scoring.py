from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from Stellarry_GNAT.framework import batch_scoring as batch
from Stellarry_GNAT.framework.conditions import MissingFacts
from Stellarry_GNAT.framework.scoring_systems import project_fields, score_system
from Stellarry_GNAT.framework.template_registry import FrameworkRegistry, score_flag_bit
from Stellarry_GNAT.web.server_core import State


BANDS = [{"name": "A", "minimum": 8}, {"name": "B", "minimum": -100}]
DATA = {"id": "sample", "base_score": 3, "scoring_systems": [{
    "id": "main", "label": "主", "scan_when": {"always": True},
    "applicable_when": {"always": True}, "rules": [
        {"name": "草", "points": 5, "when": {"field": "flags.grass", "op": "truthy"}},
        {"name": "扣分", "points": -30, "when": {"field": "flags.sea", "op": "falsy"}},
        {"name": "类别", "points": 1, "when": {"field": "category", "op": "eq", "value": "浮花"}},
    ],
}]}


def sample():
    return [{"biome": 0, "category": "标A" if i % 2 else "浮花",
             "score_flags": (score_flag_bit("grass") if i & 1 else 0) |
                            (score_flag_bit("sea") if i & 2 else 0)} for i in range(8)]


def test_real_device_parity():
    ordinal = batch.compatible_device()
    if ordinal is None:
        pytest.skip("No compatible device")
    scorer = batch.BatchScorer(SimpleNamespace(compute_device=ordinal))
    try:
        for n in (8, 1, 3):
            items = sample()[:n]
            expected = [score_system(DATA, dict(x), BANDS) for x in items]
            for item in items:
                project_fields(item)
            actual = scorer.score(DATA, items, BANDS, 8)
            assert actual == [(x, x["score"] >= 8) for x in expected]
        assert scorer.completed == 11
    finally:
        scorer.close()


@pytest.mark.parametrize("failure", ["absent", "init", "execute", "missing"])
def test_scalar_replay(monkeypatch, failure):
    device = Mock()
    device.execute.side_effect = OSError("test")
    constructor = Mock(return_value=device)
    if failure == "init":
        constructor.side_effect = OSError("test")
    monkeypatch.setattr(batch, "RuleDevice", constructor)
    state = State.__new__(State)
    state.settings = dict(categories=["标A", "浮花"], minimum_score=8,
                          grade_scheme=BANDS, scoring_profile="sample", search_filter="any")
    state.framework = Mock()
    state.framework.get.return_value.data = DATA
    state.intersection_plan = Mock(sha256="sample")
    state.intersection_plan.accepts_after_score.side_effect = lambda ctx: ctx["score"] == 8
    scorer = batch.BatchScorer(SimpleNamespace(compute_device=None if failure == "absent" else 0))
    items = sample()
    if failure == "missing":
        items[0]["score_flags_known_mask"] = 0
        with pytest.raises(MissingFacts):
            state.evaluate_runtime_batch(items, scorer)
        device.execute.assert_not_called()
    else:
        expected = [state.evaluate_runtime_planet(dict(x)) for x in items]
        for _ in range(2):
            assert state.evaluate_runtime_batch([{"biome": 2}, *map(dict, items)], scorer) == expected
        assert constructor.call_count == int(failure != "absent")
        assert device.execute.call_count == int(failure == "execute")
    scorer.close()
    assert scorer.completed == 0


@pytest.mark.parametrize("version", ["V1.6.7", "V1.6.8"])
def test_import_flat_profile_and_reload(tmp_path, version):
    source = Path(__file__).resolve().parents[1] / "framework" / "scoring" / f"{version}.txt"
    if not source.exists():
        pytest.skip("Legacy fixtures are not bundled")
    paths = tmp_path / "empty", tmp_path / "user"
    registry = FrameworkRegistry(*paths)
    imported = registry.import_file(source, "scoring")
    registry = FrameworkRegistry(*paths)
    profile = registry.get("scoring", imported.id)
    mask = registry.required_score_flag_mask(profile.id)
    items = [{"score_flags_known_mask": mask, "score_flags": flags, "category": "标A"}
             for flags in (0, mask, score_flag_bit("base"),
                           score_flag_bit("base") | score_flag_bit("flying_worm"))]
    for item in items:
        project_fields(item)
    bands = profile.data["grades"]
    expected = [score_system(profile.data, dict(item), bands) for item in items]
    scorer = batch.BatchScorer(SimpleNamespace(compute_device=batch.compatible_device()))
    try:
        for item, result in zip(items, expected):
            assert scorer.score(profile.data, [dict(item)], bands, 25) == [(result, result["score"] >= 25)]
        for known in (None, mask ^ score_flag_bit("base")):
            incomplete = dict(items[0], score_flags_known_mask=known)
            if known is None:
                incomplete.pop("score_flags_known_mask")
            assert scorer.score(profile.data, [incomplete], bands, 25) is None
        if scorer.session.compute_device is not None:
            actual = scorer.score(profile.data, items, bands, 25)
            assert actual == [(x, x["score"] >= 25) for x in expected]
            assert scorer.completed == len(items)
    finally:
        scorer.close()
