from unittest.mock import Mock, patch

import pytest

from Stellarry_GNAT.integrations import calibration_progress as progress


def test_progress_only_advances_and_resets_on_failure():
    session = Mock()
    status = {"percent": 0}
    def run():
        assert session.compute_device is None
        progress.advance(40)
        progress.advance(10)
        assert status["percent"] == 40
        raise RuntimeError("interrupted")
    session.calibrate_current_version.side_effect = run
    with patch.object(progress, "compatible_device", return_value=None):
        with pytest.raises(RuntimeError, match="interrupted"):
            progress.run_calibration(session, status)
    progress.advance(100)
    assert status == {"percent": 40}


def test_driver_absent():
    with patch.object(progress.ctypes, "WinDLL", create=True, side_effect=OSError):
        assert progress.compatible_device() is None


@pytest.mark.parametrize("versions, expected", [([], None), ([(6, 1)], None),
                                                ([(7, 0), (8, 9)], 1), ([(12, 0)], 0)])
def test_compatible_device(versions, expected):
    driver = Mock()
    driver.cuInit.return_value = 0
    def count(output):
        output._obj.value = len(versions)
        return 0
    def device(output, ordinal):
        output._obj.value = ordinal
        return 0
    def capability(major, minor, ordinal):
        major._obj.value, minor._obj.value = versions[ordinal.value]
        return 0
    driver.cuDeviceGetCount.side_effect = count
    driver.cuDeviceGet.side_effect = device
    driver.cuDeviceComputeCapability.side_effect = capability
    with patch.object(progress.sys, "platform", "win32"), \
         patch.object(progress.ctypes, "WinDLL", create=True, return_value=driver):
        assert progress.compatible_device() == expected
