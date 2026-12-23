import json
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from Stellarry_GNAT.framework.conditions import Conditions, MissingFacts, normalized
from Stellarry_GNAT.framework.grade_predicates import lower_grade_predicates
from Stellarry_GNAT.framework.intersection_plan import compile_intersection_plan
from Stellarry_GNAT.framework.secondary_filters import supplement
from Stellarry_GNAT.framework.template_registry import FrameworkRegistry, score_flag_bit
from Stellarry_GNAT.user_data.archive import switch_score
from Stellarry_GNAT.user_data.database import SurveyDatabase
from Stellarry_GNAT.web.server_core import State


BANDS = [{"name":"EX","minimum":90},{"name":"珍藏","minimum":50},{"name":"普通","minimum":0}]


def setup_profile(tmp_path):
    registry = FrameworkRegistry(Path("framework/game_runtime"),tmp_path/"profiles")
    source = tmp_path/"custom.json"
    data = dict(schema="stellarry-gnat-scoring-v1", id="multi", label="测试多体系", grades=BANDS,
                scoring_items=[dict(id="start",name="基础",when={"always":True},points_by_system={"one":91,"two":51}),
                               dict(id="rings",name="无环",when={"field":"has_rings","op":"falsy"},points_by_system={"three":7})],
                scoring_systems=[dict(id=name,label=name,scan_when={"always":True},applicable_when={"always":True},
                                      rule_items=["rings" if name=="three" else "start"]) for name in ("one","two","three")])
    source.write_text(json.dumps(data),encoding="utf-8")
    registry.import_file(source,"scoring")
    return registry


def test_custom_system_cache_and_rollback(tmp_path):
    framework = setup_profile(tmp_path)
    calls = []
    with closing(SurveyDatabase(tmp_path/"test.db")) as db:
        state = SimpleNamespace(database=db, framework=framework, settings=dict(scoring_profile="multi",grade_scheme=BANDS),
                                present_result=lambda r:r)
        state.score_runtime_planet = lambda *args:State.score_runtime_planet(state,*args)
        initial = state.score_runtime_planet({"category":"浮花"})
        assert initial["score"]==91 and len(initial["available_scoring_systems"])==3
        for galaxy in (0,5):
            db.reserve(galaxy,"000100000001")
            db.commit(galaxy,"000100000001",[dict(portal="100100000001",slot=0,planet_size=1,
                      position=dict(x=1,y=2,z=3),generation=initial)])
        def preview(query, *, requested):
            calls.append(query)
            return {"row":dict(query,generation=state.score_runtime_planet({"has_rings":False},requested))}
        state.preview_coordinate = preview
        def switch(system):
            return switch_score(state,dict(system=system,row=db.recent(galaxy_index=5)[0]))["generation"]
        assert switch("three")["score"]==7
        assert switch("two")["grade"]=="珍藏"
        assert switch("one")["grade"]=="EX"
        assert switch("three")["score"]==7
        assert calls==[dict(galaxy=6,portal="100100000001")]
        assert db.recent(galaxy_index=0)[0]["generation"]["score"]==91
        assert "_system_cache" not in State.present_result_summary(db.recent(galaxy_index=5)[0])["generation"]
        switch("one")
        profile = framework.get("scoring","multi")
        payload = json.loads(profile.path.read_text(encoding="utf-8"))
        payload["scoring_items"][1]["points_by_system"]["three"]=12
        payload.pop("rules")
        for system in payload["scoring_systems"]:
            system.pop("rules")
        profile.path.write_text(json.dumps(payload),encoding="utf-8")
        framework.reload()
        state.preview_coordinate=lambda query, **kw:preview(dict(query,galaxy=1),**kw)
        with pytest.raises(ValueError,match="不匹配"):
            switch("three")
        assert db.recent(galaxy_index=5)[0]["generation"]["score"]==91
        state.preview_coordinate=preview
        assert switch("three")["score"]==12
        assert len(calls)==3


@pytest.mark.parametrize("op,name,expected",[
    ("gte","珍藏",[False,False,True,True,True]),("eq","珍藏",[False,False,True,True,False]),
    ("lt","普通",[False]*5),("gt","EX",[False]*5),("ne","EX",[True,True,True,True,False])])
def test_grade_boundaries(op,name,expected):
    rule=lower_grade_predicates(dict(field="grade",op=op,value=name),BANDS)
    assert [Conditions(dict(score=n)).require(rule) for n in (-10,49,50,89,90)]==expected


def test_missing_and_shared_conditions(tmp_path):
    registry=setup_profile(tmp_path)
    with pytest.raises(MissingFacts):
        registry.score("multi",context={},requested="three")
    flag=score_flag_bit("grass")
    context=dict(score_flags=flag,score_flags_known_mask=flag,score=70)
    leaf=dict(field="flags.rings",op="falsy")
    assert Conditions(context).check(leaf)[0] is None
    supplement(context,dict(score_flags=0,score_flags_known_mask=score_flag_bit("rings")),{"flags.rings"})
    checks=Conditions(context)
    assert checks.require(leaf) and not checks.require(dict(leaf,op="truthy"))
    assert len(checks.memo)==1 and context["score_flags"]==flag
    assert normalized({"any":[leaf,{"all":[leaf,dict(field="moon_count",op="eq",value=1)]}]})==leaf
    assert checks.check({"any":[leaf,dict(field="moon_count",op="eq",value=1)]})==(True,frozenset())


def test_txt_plan_and_custom_threshold(tmp_path):
    registry=setup_profile(tmp_path)
    path=tmp_path/"example.txt"
    path.write_text("类型=筛选器\n编号=test.new\n名称=新字段\n评分版本=multi\n[条件]\n主草色=白\n恒星数量=1\n评级>=珍藏",encoding="utf-8")
    item=registry.import_file(path,"filter")
    profile=registry.get("scoring","multi")
    plan=compile_intersection_plan(profile,item,BANDS)
    assert plan.accepts_before_score(dict(grass_primary_colour_family="White",native_system_sun_count=1))
    assert plan.accepts_after_score({"score":50})
    bands=[BANDS[0],dict(name="珍藏",minimum=51),BANDS[2]]
    other=compile_intersection_plan(profile,item,bands)
    assert not other.accepts_after_score({"score":50}) and other.sha256!=plan.sha256
    path.write_text("类型=评分版本\n编号=stars\n名称=恒星\n[评分项]\n恒星数量=1+8\n主草色=白+7\n[等级]\n优>=10\n普>=0",encoding="utf-8")
    registry.import_file(path,"scoring")
    assert registry.score("stars",context=dict(system_sun_count=1,grass_colour_family="White / pale neutral"))==(15,"优")


def test_secondary_reuses_score_and_requests_only_missing_facts(tmp_path):
    source = tmp_path/"source.db"
    with closing(SurveyDatabase(source)) as db:
        db.reserve(5,"000100000001")
        db.commit(5,"000100000001",[
            dict(portal=f"{slot+1}00100000001",slot=slot,planet_size=1,position=dict(x=0,y=0,z=0),
                 generation=dict(score=score,grade="旧",score_flags=0,score_flags_known_mask=0))
            for slot,score in enumerate((12,51))])
    calls=[]
    def survey(portal,galaxy,*,cancel,execution_plan):
        calls.append((portal,galaxy,execution_plan))
        return {"positions":[dict(slot=1,system_sun_count=1,score=999,score_flags=0,
                                  score_flags_known_mask=score_flag_bit("rings"))]}
    rule={"all":[dict(field="grade",op="gte",value="珍藏"),dict(field="flags.rings",op="falsy"),
                 dict(field="native_system_sun_count",op="eq",value=1)]}
    with closing(SurveyDatabase(tmp_path/"secondary.db")) as db:
        state=SimpleNamespace(settings=dict(galaxy=6,grade_scheme=BANDS),_secondary_stop=threading.Event(),
                              secondary_progress=dict(processed=0,accepted=0,error=""),database=db,
                              session=SimpleNamespace(survey_system=survey))
        State._run_secondary_filter(state,SimpleNamespace(rule=rule),source)
        assert not state.secondary_progress["error"]
        assert len(calls)==1 and calls[0][1]==5
        assert set(calls[0][2]["required_fields"])=={"flags.rings","native_system_sun_count","system_sun_count"}
        result=db.recent(galaxy_index=5)[0]["generation"]
        assert result["score"]==51 and result["native_system_sun_count"]==1
        assert result["score_flags_known_mask"]==score_flag_bit("rings")
