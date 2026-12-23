from unittest.mock import patch
from Stellarry_GNAT.integrations.version_calibration import game_version_identity


def test_version_uses_own_steam_installation(tmp_path):
    executable = tmp_path / 'steamapps/common/No Mans Sky/Binaries/NMS.exe'
    executable.parent.mkdir(parents=True)
    executable.touch()
    manifest = tmp_path / 'steamapps/appmanifest_275850.acf'
    manifest.write_text('"installdir" "No Mans Sky" "buildid" "26540391"')
    with patch('Stellarry_GNAT.integrations.version_calibration._file_version', return_value='185034'):
        identity = game_version_identity(executable)
        assert identity['product_version'] == '185034'
        assert identity['steam_build_id'] == '26540391'
        assert '185034' in identity['version_label']
        manifest.write_text('"installdir" "Other Game" "buildid" "123"')
        assert game_version_identity(executable)['steam_build_id'] == ''


def test_version_without_steam_manifest(tmp_path):
    with patch('Stellarry_GNAT.integrations.version_calibration._file_version', return_value=''):
        identity = game_version_identity(tmp_path / 'NMS.exe')
        assert identity['version_label'] == '游戏版本未标注'
        assert identity['steam_build_id'] == ''
