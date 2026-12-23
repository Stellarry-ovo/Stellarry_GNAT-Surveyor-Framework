from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import struct
import pytest
from Stellarry_GNAT.integrations import nms_save_codec as codec
from Stellarry_GNAT.integrations import restore_point_service as service
from Stellarry_GNAT.web.server_core import State


def make_save(root, slot, name, name_fields=None):
    value = {"<h0": {"Pk4": name}, codec.KEY_BASE_CONTEXT: {
        codec.KEY_PLAYER_STATE: {codec.KEY_UNIVERSE_ADDRESS: {
            codec.KEY_REALITY_INDEX: 0, codec.KEY_GALACTIC_ADDRESS: {
                codec.KEY_VOXEL_X: 0, codec.KEY_VOXEL_Y: 0, codec.KEY_VOXEL_Z: 0,
                codec.KEY_SYSTEM_INDEX: 1, codec.KEY_PLANET_INDEX: 0}}},
        codec.KEY_SPAWN_STATE: {codec.KEY_PLAYER_POSITION: [1.,2.,3.,1.]}}}
    if name_fields is not None:
        value.pop("<h0")
        value.update(name_fields)
    plain=codec.serialize_save_json(value); data=codec.compress_save(plain)
    meta=bytearray(0x1B0);struct.pack_into("<II",meta,0,codec.META_HEADER,2004)
    struct.pack_into("<II",meta,56,len(plain),len(data))
    data_name,meta_name=service.restore_names(slot)
    (root/data_name).write_bytes(data)
    (root/meta_name).write_bytes(codec._encrypt_meta_words(bytes(meta),slot*2+1))


def test_named_slot_write_commit_and_rollback_leave_other_slots_untouched(tmp_path):
    make_save(tmp_path,1,"日常存档");make_save(tmp_path,3,"远征之后")
    (tmp_path/"save5.hg").write_bytes(b"automatic save must stay unchanged")
    original={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    rows=service.list_restore_slots(tmp_path)
    assert [(r["slot"],r["name"]) for r in rows]==[(1,"日常存档"),(3,"远征之后")]
    selected=service.RestoreSelection(tmp_path,3)
    mutation=service.rewrite_restore_point("2108FE3B35A2",0,(10.,20.,30.),selected)
    assert service.wait_for_restore_point_commit(mutation,selected,settle_seconds=0).portal=="2108FE3B35A2"
    for name in ("save2.hg","mf_save2.hg","save5.hg"):
        assert (tmp_path/name).read_bytes()==original[name]
    service.rollback_restore_point(mutation,selected)
    assert (tmp_path/"save6.hg").read_bytes()==original["save6.hg"]


def test_no_selection_blocks_before_game_or_save_access(tmp_path):
    state=SimpleNamespace(settings={"save_directory":str(tmp_path),"save_slot":0})
    with pytest.raises(ValueError,match="选择"):
        State._runtime_save_directory(state)


@pytest.mark.parametrize("name_fields, expected", [
    ({"CommonStateData": {"SaveName": "English save"}}, "English save"),
    ({"Pk4": "旧格式"}, "旧格式"),
    ({"<h0": {"Pk4": "  新名称  "}, "Pk4": "旧名称"}, "新名称"),
    ({"<h0": {"Pk4": 123}, "SaveName": "有效名称"}, "有效名称"),
])
def test_save_name_formats(tmp_path, name_fields, expected):
    make_save(tmp_path, 1, "original", name_fields)
    assert service.list_restore_slots(tmp_path)[0]["name"] == expected


def test_wrong_slot_key_is_rejected(tmp_path):
    make_save(tmp_path,1,"test")
    (tmp_path/"save4.hg").write_bytes((tmp_path/"save2.hg").read_bytes())
    (tmp_path/"mf_save4.hg").write_bytes((tmp_path/"mf_save2.hg").read_bytes())
    rows=service.list_restore_slots(tmp_path)
    assert rows[0]["available"] and not rows[1]["available"]
    with pytest.raises(codec.SaveCodecError,match="密钥"):
        service.inspect_restore_point(service.RestoreSelection(tmp_path,2))


@pytest.mark.parametrize("consumed", [True, False])
def test_reload_timeout_rolls_back_only_unconsumed_requests(tmp_path, consumed):
    from Stellarry_GNAT.integrations import native_coordinate_jump as jump
    from Stellarry_GNAT.integrations.game_session import RestoreReloadTimeout
    session = Mock()
    session.survey_system.return_value = {"positions": [
        {"slot": 0, "planet_size": 2, "x": 0, "y": 0, "z": 0}]}
    session.request_restore_reload.side_effect = RestoreReloadTimeout("timeout", request_consumed=consumed)
    selection = service.RestoreSelection(tmp_path, 3)
    with patch.object(jump, "rewrite_restore_point") as write, \
         patch.object(jump, "wait_for_restore_point_commit"), \
         patch.object(jump, "rollback_restore_point") as rollback:
        with pytest.raises(RestoreReloadTimeout):
            jump.jump_to_planet_native(session, "1092FC199985", 0, selection)
        if consumed:
            rollback.assert_not_called()
        else:
            rollback.assert_called_once_with(write.return_value, selection)
