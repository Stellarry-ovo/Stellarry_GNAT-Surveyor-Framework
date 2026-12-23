from contextlib import closing
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
import sqlite3

from Stellarry_GNAT.framework.runtime_field_plan import compact_runtime_result
from Stellarry_GNAT.framework.template_registry import FrameworkRegistry, score_flag_bit
from Stellarry_GNAT.user_data import archive
from Stellarry_GNAT.user_data.database import SurveyDatabase
from Stellarry_GNAT.web.server_core import State


def seed(db, galaxy=0, **fields):
    db.reserve(galaxy, "000100000001")
    db.commit(galaxy, "000100000001", [dict(
        portal="100100000001", slot=0, planet_size=2, position=dict(x=1,y=2,z=3),
        generation=dict(planet_name="=1+1<&", **fields))])
    return db.recent(galaxy_index=galaxy)[0]


def test_favorite_and_excel(tmp_path):
    with closing(SurveyDatabase(tmp_path/"a.db")) as db:
        for galaxy in (0,7):
            row=seed(db,galaxy,grade="S",score=94)
            assert archive.favorites(db,dict(action="add",row=row))["favorite"]
    with closing(SurveyDatabase(tmp_path/"a.db")) as db:
        assert [r["galaxy"] for r in archive.favorites(db,{})]==[1,8]
        with ZipFile(BytesIO(archive.export(db,dict(favorites=True)))) as z:
            sheet=ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            assert not sheet.findall(".//{*}f")
            values=list(sheet.itertext())
            assert values.count("100100000001")==2 and "=1+1<&" in values
        assert not archive.favorites(db,dict(action="remove",row=row))["favorite"]
        assert len(archive.favorites(db,{}))==1


def test_merge_and_rollback(tmp_path):
    settings=dict(scoring_profile="v2.0",search_filter="all")
    with closing(SurveyDatabase(tmp_path/"a.db")) as src, closing(SurveyDatabase(tmp_path/"b.db")) as db:
        seed(src,**settings)
        seed(src,7,**settings)
        src._connection.execute("UPDATE planets SET slot=4 WHERE galaxy_index=7")
        src._connection.commit()
        with pytest.raises(ValueError):
            archive.merge(db,src.path,settings)
        assert not db.recent()
        assert not (tmp_path/"导入原库").exists()
        src._connection.execute("UPDATE planets SET slot=0")
        src._connection.commit()
        first=archive.merge(db,src.path,settings)
        assert (first["added"],first["skipped"])==(2,0)
        assert archive.merge(db,src.path,settings)==dict(first,added=0,skipped=2)
        assert db.stats(7)["planets"]==1


def test_import_directly_into_current_database(tmp_path):
    settings=dict(scoring_profile="v2.0",search_filter="all")
    with closing(SurveyDatabase(tmp_path/"new"/"finder.sqlite3")) as db:
        db._connection.execute("PRAGMA wal_autocheckpoint=0")
        with closing(SurveyDatabase(tmp_path/"old.db")) as src:
            src._connection.execute("PRAGMA wal_autocheckpoint=0")
            row=seed(src,**settings)
            archive.favorites(src,dict(action="add",row=row))
            assert Path(str(src.path)+"-wal").stat().st_size>0
            updates=[]
            result=archive.merge(db,src.path,settings,lambda p,s:updates.append(p))
            assert updates==sorted(updates) and {2,5,10,94,97,99}<=set(updates)
            assert "source_copy" not in result and Path(result["destination"])==db.path
            assert result["favorites"]==1
            assert archive.merge(db,src.path,settings)["favorites"]==0
            seed(src,7,**settings)
            updated=archive.merge(db,src.path,settings)
            assert (updated["added"],updated["skipped"])==(1,1)
            assert not (db.path.parent/"导入原库").exists()
            assert list(db.path.parent.rglob("*.sqlite3"))==[db.path]
        src.path.rename(tmp_path/"moved.db")
        with closing(sqlite3.connect(db.path.as_uri()+"?mode=ro&immutable=1",uri=True)) as snapshot:
            assert snapshot.execute("SELECT COUNT(*) FROM planets").fetchone()==(2,)
            assert snapshot.execute("SELECT COUNT(*) FROM coordinate_favorites").fetchone()==(1,)
        assert db._connection.execute("SELECT COUNT(*) FROM generated_systems").fetchone()[0]==0
        assert len(archive.favorites(db,{}))==1


def test_switch_score(tmp_path):
    framework=FrameworkRegistry(Path(__file__).resolve().parents[1]/"framework",tmp_path/"templates")
    data=framework.get("scoring","v2.0").data
    settings=dict(scoring_profile="v2.0",grade_scheme=data["grades"])
    flags=sum(score_flag_bit(x) for x in "stormless sentinel_low sea water_8 terrain_5 normal_fauna day_fog_full no_evil_swarm no_titan_worm".split())
    with closing(SurveyDatabase(tmp_path/"v.db")) as db:
        state=SimpleNamespace(database=db,framework=framework,settings=settings,present_result=lambda r:r)
        state.score_runtime_planet=lambda *a:State.score_runtime_planet(state,*a)
        item=state.score_runtime_planet(dict(category="标A",score_flags=flags,score_flags_known_mask=(1<<63)-1,
            moon_count=0,space_sky_colour_set_raw=0,space_sky_colour_index=0,system_sun_count=1,
            conflict_level=1,has_rings=False,grass_colour_family="Green",leaf_colour_family="Green",
            sea_level=30,underwater_decoration_display="CRYSTALS"))
        assert item["scoring_tag"]=="R" and item["scoring_system"]=="earth"
        row=seed(db,**compact_runtime_result(item,data["required_fields"]))
        assert len(row["generation"]["available_scoring_systems"])==2
        result=archive.switch_score(state,dict(row=row,system="paradise"))
        assert not result["generation"]["scoring_tag"]
        assert db.recent()[0]["generation"]["scoring_system"]=="paradise"
        assert archive.switch_score(state,dict(row=result,system="earth"))["generation"]["score"]==item["score"]
