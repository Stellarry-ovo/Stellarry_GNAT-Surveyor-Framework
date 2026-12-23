import copy

from Stellarry_GNAT.integrations import nms_save_codec as codec


def test_ground_jump_clears_vessel_spawn_mode_without_moving_ship():
    spawn = {
        codec.KEY_PLAYER_POSITION: [1.0, 2.0, 3.0, 1.0],
        codec.KEY_LAST_KNOWN_PLAYER_STATE: "OnFootInCorvetteLanded",
        "tnP": [7.0, 8.0, 9.0, 1.0],
        "NGn": [10.0, 11.0, 12.0, 1.0],
    }
    save = {codec.KEY_BASE_CONTEXT: {codec.KEY_SPAWN_STATE: spawn}}
    before = copy.deepcopy(spawn)
    assert codec.set_restore_player_position(save, [4.0, 5.0, 6.0]) == 1
    assert spawn[codec.KEY_LAST_KNOWN_PLAYER_STATE] == "OnFoot"
    assert spawn[codec.KEY_PLAYER_POSITION] == [4.0, 5.0, 6.0, 1.0]
    assert spawn["tnP"] == before["tnP"]
    assert spawn["NGn"] == before["NGn"]
